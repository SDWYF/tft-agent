"""Read calibrated appearance from native 1080p and repeat the frozen 480p test."""

from __future__ import annotations

import argparse
import statistics
import time
from collections import Counter
from functools import lru_cache

import cv2
import numpy as np

from vision.frames import ROOT, get, save
from vision.hd_frames import get_hd, paired

from .board_vision import CENTERS, SAMPLES, detect, layout, texture
from .engine import BENCH
from .piece_reader import EXTRA, PieceReader, evaluation_cases

PARTS = "ABCE"
SIDE = 70
PAD = 9
DEST = ROOT / "outputs" / "第五轮" / "弈子"


def hd_detect(frame):
    # Retain the existing 37-cell layout. A four-pixel green bar may shrink
    # to only one bright row when resampled. Check each missed bench bar at source scale.
    loc, off = detect(layout(frame))
    strip = frame[678:764, 340:1480]
    b, g, r = cv2.split(strip.astype(np.int16))
    mask = ((g > 105) & (g > r + 42) & (g > b + 28)).astype(np.uint8)
    for x, y, w, h, n in cv2.connectedComponentsWithStats(mask)[2][1:]:
        if not (56 <= w <= 68 and 3 <= h <= 7 and n >= w * 2.6):
            continue
        u = round((340 + int(x) + int(w) / 2) * 852 / 1920)
        v = round((678 + int(y)) * 480 / 1080)
        k = min(BENCH, key=lambda k: abs(CENTERS[k][0] - u))
        if abs(CENTERS[k][0] - u) <= 12 and abs(CENTERS[k][1] - v) <= 11:
            loc.setdefault(k, (u, v))
    return loc, off


def native_texture(f, x, y, pad):
    # Same 31 x 31 pixel field of view in 852 x 480 coordinates. Every
    # colour sample comes from the original BGR frame, not an enlarged crop.
    x0 = round((x - 15) * 1920 / 852)
    y0 = round((y + 5) * 1080 / 480)
    m = 9 + pad
    raw = f[y0 - m : y0 + SIDE + m, x0 - m : x0 + SIDE + m].astype(np.float32)
    edge = raw - 0.84 * cv2.GaussianBlur(raw, (19, 19), 2.3 * 2.25)
    return raw[9:-9, 9:-9].copy(), edge[9:-9, 9:-9].copy()


def unit(pixels, side=SIDE):
    a = pixels.reshape(-1, side * side, 3)
    a = a - a.mean(axis=1, keepdims=True)
    a = a.reshape(len(a), -1)
    return a / np.maximum(np.sqrt((a * a).sum(axis=1, keepdims=True)), 1e-8)


def as_feature(patch):
    return np.hstack([unit(a) for a in patch])


def alignments(patch):
    # Same five offsets per axis used in the 480p reader, rounded to native pixels.
    steps = (0, 5, 9, 13, 18)
    return as_feature(
        [np.stack([a[j : j + SIDE, i : i + SIDE] for i in steps for j in steps]) for a in patch]
    )


@lru_cache(maxsize=4)
def _hd_anchors(code):
    samples = [(t, names) for c, t, names in [*SAMPLES, *EXTRA] if c == code]
    templates = []
    for (t, names), (requested, pos, hd) in zip(
        samples, get_hd(code, [s[0] for s in samples]), strict=True
    ):
        if abs(t - pos) > 0.18 or requested != t:
            raise ValueError((code, t, pos))
        loc, _ = hd_detect(hd)
        for k, n in names.items():
            if k not in loc:
                raise ValueError(("高清模板未见预期血条", code, t, k, n))
            x, y = loc[k]
            patch = native_texture(hd, x, y, 0)
            templates.append((code, round(pos, 6), k, n, y, as_feature(patch)[0], patch))
    return templates


def smooth(patch, side=SIDE):
    # Slightly suppress stream-specific shimmer. Match at native resolution.
    size = 13 if side == SIDE else 7
    return tuple(cv2.GaussianBlur(channel, (size, size), 2.0 * side / SIDE) for channel in patch)


def shortlist_feature(patch, search=False, side=SIDE):
    # A strided 18x18 preview only selects plausible candidates. Reported
    # similarities come from the dense 70x70 search below.
    steps = ((0, 5, 9, 13, 18) if side == SIDE else (0, 2, 4, 6, 8)) if search else (0,)
    stride = 4 if side == SIDE else 2
    length = (side + stride - 1) // stride
    return np.hstack(
        [
            unit(
                np.stack(
                    [a[j : j + side : stride, i : i + side : stride] for i in steps for j in steps]
                ),
                length,
            )
            for a in patch
        ]
    )


class HDPieceReader:
    side = SIDE

    def __init__(self, parts=None, exclude=None, refine=True):
        parts = parts or PARTS
        if exclude is not None and exclude not in PARTS:
            raise ValueError("未知分 P")
        if not (set(parts) <= set(PARTS)) or not set(parts) - {exclude}:
            raise ValueError("缺少来源")
        entries = [v for c in sorted(set(parts) - {exclude}) for v in _hd_anchors(c)]
        self.sources = [r[:5] for r in entries]
        self.refine = refine
        if refine:
            self.patches = [smooth(r[6]) for r in entries]
            self.bank = np.vstack([shortlist_feature(patch) for patch in self.patches])
        else:
            self.bank = np.stack([r[5] for r in entries])
        self.names = sorted({s[3] for s in self.sources})

    def read(self, frame):
        if (
            not isinstance(frame, np.ndarray)
            or frame.dtype != np.uint8
            or frame.shape != (1080, 1920, 3)
        ):
            raise ValueError("需要原生 1920×1080 BGR")
        return self._read(frame, hd_detect(frame))

    def _read(self, frame, positions):
        loc, off = positions
        out = {}
        for key, (x, y) in loc.items():
            patch = (
                native_texture(frame, x, y, PAD) if self.side == SIDE else texture(frame, x, y, 4)
            )
            if self.refine:
                raw, edge = smooth(patch, self.side)
                coarse = (self.bank @ shortlist_feature((raw, edge), True, self.side).T).max(axis=1)
                values = np.zeros(len(coarse), np.float32)
                # Keep the best distinct exemplars, retaining more than one
                # pose per class only when they are strong coarse matches.
                selected = []
                seen = set()
                for index in np.argsort(-coarse):
                    _, _, k, n, h = self.sources[index]
                    if key in BENCH and k in BENCH and abs(y - h) > 4:
                        continue
                    if n in seen and len(selected) >= 4:
                        continue
                    seen.add(n)
                    selected.append(index)
                    if len(seen) >= 4:
                        break
                for i in selected:
                    a, b = self.patches[i]
                    rgb = cv2.matchTemplate(raw, a, cv2.TM_CCOEFF_NORMED)
                    texture_match = cv2.matchTemplate(edge, b, cv2.TM_CCOEFF_NORMED)
                    values[i] = 0.5 * (rgb + texture_match).max()
            else:
                values = (self.bank @ alignments(patch).T).max(axis=1) * 0.5
            by_name = {}
            for i, v in enumerate(values):
                c, t, k, n, h = self.sources[i]
                if key in BENCH and k in BENCH and abs(y - h) > 4:
                    continue
                if n not in by_name or v > by_name[n][0]:
                    by_name[n] = (float(v), i)
            first, other = sorted(by_name, key=by_name.get, reverse=True)[:2]
            score, i = by_name[first]
            lead = score - by_name[other][0]
            crowded = any(abs(u - x) < 28 and abs(v - y) < 24 for u, v in off)
            ok = score >= 0.58 and lead >= 0.10 and not crowded
            c, t, k, _, _ = self.sources[i]
            out[key] = dict(
                name=first if ok else None,
                score=round(max(0.0, min(1.0, score)), 4),
                candidate=first,
                lead=round(lead, 4),
                runner_up=other,
                crowded=crowded,
                template=[c, t, k],
            )
        return out


@lru_cache(maxsize=4)
def _low_anchors(code):
    entries = []
    samples = [(t, names) for c, t, names in [*SAMPLES, *EXTRA] if c == code]
    for (t, names), (_, pos, f) in zip(samples, get(code, [s[0] for s in samples]), strict=True):
        loc, _ = detect(f)
        for k, n in names.items():
            x, y = loc[k]
            entries.append((code, round(pos, 6), k, n, y, smooth(texture(f, x, y), 31)))
    return entries


class Refined480Reader(HDPieceReader):
    """Compare equivalent smoothing and dense alignment at the old resolution."""

    side = 31

    def __init__(self, parts=PARTS, exclude=None):
        self.refine = True
        rows = [v for c in sorted(set(parts) - {exclude}) for v in _low_anchors(c)]
        self.sources = [row[:5] for row in rows]
        self.patches = [row[5] for row in rows]
        self.bank = np.vstack([shortlist_feature(patch, side=self.side) for patch in self.patches])
        self.names = sorted({s[3] for s in self.sources})

    def read(self, frame):
        if (
            not isinstance(frame, np.ndarray)
            or frame.dtype != np.uint8
            or frame.shape != (480, 852, 3)
        ):
            raise ValueError("需要852×480 BGR")
        return self._read(frame, detect(frame))


def restricted(parts, exclude=None):
    r = PieceReader(exclude=exclude)
    idx = [i for i, s in enumerate(r.sources) if s[0] in parts]
    r.bank = r.bank[idx]
    r.sources = [r.sources[i] for i in idx]
    r.names = sorted({s[3] for s in r.sources})
    return r


def metrics(out, label, model):
    named = {k: d["name"] for k, d in out.items() if d["name"] is not None}
    match = sum(label.get(k) == v for k, v in named.items())
    return dict(
        frames=1,
        cells=len(label),
        correct=match,
        named_wrong=len(named) - match,
        extra=len(named.keys() - label.keys()),
        unknown=len(label.keys() - named.keys()),
        full_match=int(named == label and set(out) == set(label)),
        same_occupancy=int(set(out) == set(label)),
        outside_library=sum(v not in model.names for v in label.values()),
    )


def evaluate(parts):
    parts = "".join(sorted(set(parts)))
    base = restricted(parts)
    native = HDPieceReader(parts, refine=False)
    variants = {
        "original": base,
        "refined_480": Refined480Reader(parts),
        "downscaled_hd": base,
        "native": native,
        "refined_native": HDPieceReader(parts),
    }
    per_source = {}
    totals = {}
    timings = {}
    rows = []
    for c in parts:
        models = dict(variants)
        if len(parts) > 1:
            models.update(
                without_part_original=restricted(parts, c),
                without_part_refined_480=Refined480Reader(parts, c),
                without_part_native=HDPieceReader(parts, exclude=c, refine=False),
                without_part_refined_native=HDPieceReader(parts, exclude=c),
            )
        per_source[c] = {k: Counter() for k in models}
        cases = {t: label for code, times, label in evaluation_cases() if code == c for t in times}
        for req, lpos, f, hpos, hd, mae in paired(c, sorted(cases)):
            label = cases[req]
            assert not any(s == c and abs(hpos - pt) < 0.009 for s, pt, *_ in native.sources)
            row = dict(
                part=c,
                t=req,
                reference=label,
                orig_pts=round(lpos, 6),
                hd_pts=round(hpos, 6),
                mae=round(mae, 3),
            )
            scaled = layout(hd)
            for k, model in models.items():
                frame = scaled if k == "downscaled_hd" else hd if k.endswith("native") else f
                t0 = time.perf_counter()
                out = model.read(frame)
                timings.setdefault(k, []).append((time.perf_counter() - t0) * 1000)
                m = metrics(out, label, model)
                per_source[c][k].update(m)
                totals.setdefault(k, Counter()).update(m)
                row[k] = dict(metrics=m, results=out)
            rows.append(row)
        print(
            c,
            {
                k: (d["correct"], d["named_wrong"], d["full_match"])
                for k, d in per_source[c].items()
            },
            flush=True,
        )
    output = dict(
        scope="同一组已冻结的外观标签、模板时点与阈值。原片、高清缩回原布局并沿用旧库、原生高清画面及原生模板。refined_480 和 refined_native 分别为两种分辨率下的平滑与逐像素定位优化，参数在 E 上开发。去除本分 P 模板的结果另列。",
        parts=parts,
        library=dict(count=len(native.bank), names=native.names, refs=native.sources),
        total=totals,
        by_part=per_source,
        timing_median_ms={k: round(statistics.median(vals), 2) for k, vals in timings.items()},
        rows=rows,
    )
    DEST.mkdir(parents=True, exist_ok=True)
    save(DEST / ("高清对照与校准" + parts + ".json"), output)
    print(output["timing_median_ms"], totals)
    return output


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--parts", default=PARTS)
    args = p.parse_args()
    evaluate(args.parts)
