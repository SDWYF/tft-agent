"""Recover HUD layout from spatially separated, static interface glyphs.

The model maps pixel centers in a canonical 852x480 image to the incoming BGR
frame. No board content, uploader, current match, or timestamp is consulted.
"""

from __future__ import annotations

from itertools import combinations

import cv2
import numpy as np

from vision.frames import DIR, load

W, H = 852, 480
# The stage badge shifts horizontally after stage one. Match both possible
# placements and count only the one consistent with the rest of the layout.
ANCHORS = {
    "badge1": (348, 4, 365, 17),
    "badge2": (323, 4, 340, 17),
    "settings": (748, 4, 765, 17),
    "xp": (174, 415, 209, 443),
    "reroll": (176, 447, 208, 474),
    "lock": (634, 391, 659, 408),
    "shop": (570, 388, 617, 405),
    "tray": (1, 319, 32, 366),
}


def _extent(g):
    # Bounded dark bars. Interior all-black rows must not split the image.
    rows = np.flatnonzero(np.count_nonzero(g > 36, axis=1) > g.shape[1] * 0.018)
    cols = np.flatnonzero(np.count_nonzero(g > 36, axis=0) > g.shape[0] * 0.018)
    if not len(rows) or not len(cols):
        return None
    return int(cols[0]), int(rows[0]), int(cols[-1] + 1), int(rows[-1] + 1)


def _peak(surface, x, y):
    # Quadratic peak correction is useful on fractional-pixel shifts.
    def refine(a, b, c):
        d = a - 2 * b + c
        return float(np.clip(0.5 * (a - c) / d, -0.5, 0.5)) if d < -0.0001 else 0.0

    dx = refine(*surface[y, x - 1 : x + 2]) if 0 < x < surface.shape[1] - 1 else 0.0
    dy = refine(*surface[y - 1 : y + 2, x]) if 0 < y < surface.shape[0] - 1 else 0.0
    return x + dx, y + dy


def _fit(p, q):
    p = np.asarray(p, float)
    q = np.asarray(q, float)
    center = p.mean(axis=0)
    var = ((p - center) ** 2).sum(axis=0)
    if min(var) < 1:
        return None
    scale = ((p - center) * (q - q.mean(axis=0))).sum(axis=0) / var
    return scale, q.mean(axis=0) - scale * center


def _consensus(matches):
    if len(matches) < 4:
        return None
    keys = list(matches)
    src = np.array([matches[k][0] for k in keys], float)
    dst = np.array([matches[k][1] for k in keys], float)
    scores = np.array([matches[k][2] for k in keys])
    best = None
    for i, j in combinations(range(len(keys)), 2):
        delta = src[i] - src[j]
        if abs(delta[0]) < 180 or abs(delta[1]) < 180:
            continue
        s = (dst[i] - dst[j]) / delta
        if np.any((s < 0.79) | (s > 1.22)):
            continue
        offset = dst[i] - s * src[i]
        for _ in range(3):
            residual = np.linalg.norm(src * s + offset - dst, axis=1)
            use = residual < 2.0
            if use.sum() < 4:
                break
            fit = _fit(src[use], dst[use])
            if fit is None:
                break
            s, offset = fit
        else:
            selected = [k for k, v in zip(keys, use) if v]
            if not any(k in selected for k in ("settings", "badge1", "badge2")):
                continue
            if not any(k in selected for k in ("xp", "reroll", "tray")):
                continue
            if not any(k in selected for k in ("shop", "lock")):
                continue
            if np.ptp(src[use, 0]) < 350 or np.ptp(src[use, 1]) < 300:
                continue
            rmse = float(np.sqrt((residual[use] ** 2).mean()))
            rank = (len(selected), float(scores[use].mean()) - 0.1 * rmse)
            if best is None or rank > best[0]:
                best = (rank, s, offset, selected, rmse)
    return best


class Aligner:
    def __init__(self):
        examples = {}
        for name in ("p9868", "p9137", "p6875", "p5120"):
            examples[name] = cv2.cvtColor(
                load(DIR / "frames" / (name + ".png")), cv2.COLOR_BGR2GRAY
            )
        self.bank = {}
        self.short = {}
        for key, (x, y, u, v) in ANCHORS.items():
            labels = ("p9137", "p5120") if key == "badge2" else ("p9868", "p6875")
            self.bank[key] = [examples[n][y:v, x:u].copy() for n in labels]
            if y < 10:
                self.short[key] = [examples[n][10:18, x:u].copy() for n in labels]

    def _find(self, g, scales=(1.0,), truncated=False):
        matches = {}
        for key, (x, y, u, v) in ANCHORS.items():
            patches = self.bank[key]
            if truncated and key in self.short:
                y, v = 10, 18
                patches = self.short[key]
            a, b = max(0, x - 85), max(0, y - 61)
            tile = g[b : min(H, v + 61), a : min(W, u + 85)]
            best = None
            for template in patches:
                for scale in scales:
                    patch = (
                        template
                        if scale == 1
                        else cv2.resize(
                            template, None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR
                        )
                    )
                    values = cv2.matchTemplate(tile, patch, cv2.TM_CCOEFF_NORMED)
                    _, score, _, (px, py) = cv2.minMaxLoc(values)
                    if key == "tray" and px == 0:
                        # A partly clipped side panel produces a biased peak
                        # at the border, even when its correlation is strong.
                        continue
                    if best is not None and score <= best[2]:
                        continue
                    xx, yy = _peak(values, px, py)
                    best = (
                        ((x + u) / 2, (y + v) / 2),
                        (a + xx + patch.shape[1] / 2, b + yy + patch.shape[0] / 2),
                        score,
                    )
            if best is not None and best[2] >= 0.72:
                matches[key] = best
        return matches

    def align(self, frame):
        def fail(reason, **details):
            return None, dict(ok=False, native=False, reason=reason, **details)

        if (
            not isinstance(frame, np.ndarray)
            or frame.ndim != 3
            or frame.shape[2] != 3
            or frame.dtype != np.uint8
        ):
            return fail("需要 BGR uint8 图像")
        h, w = frame.shape[:2]
        if w < 640 or h < 360:
            return fail("输入像素不足")
        g = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        ext = _extent(g)
        if not ext:
            return fail("没有可用画面")
        x, y, u, v = ext
        rw, rh = u - x, v - y
        if rw < 640 or rh < 360 or not 1.35 <= rw / rh <= 2.28:
            return fail("有效画面比例或尺寸超出校准范围", bounds=ext)
        roi = g[y:v, x:u]
        work = cv2.resize(roi, (W, H), interpolation=cv2.INTER_AREA)
        matches = self._find(work)
        fit = _consensus(matches)
        if fit is None:
            matches = self._find(work, (0.91, 1.0, 1.09), truncated=True)
            fit = _consensus(matches)
        if fit is None:
            return fail("缺少跨区域一致的界面锚点", bounds=ext, detected=sorted(matches))
        _, scale, offset, keys, err = fit
        dims = np.array([rw / W, rh / H])
        factor = scale * dims
        origin = np.array([x, y]) + offset * dims
        relative = abs(float(factor[0] / factor[1]) - 1)
        if relative > 0.055 or err > 1.20:
            return fail("锚点间几何冲突", bounds=ext, rmse=round(err, 4))
        edges = (
            origin[0] / factor[0],
            origin[1] / factor[1],
            (w - origin[0]) / factor[0] - W,
            (h - origin[1]) / factor[1] - H,
        )
        if min(edges) < -20:
            return fail("原始界面被过度裁切", bounds=ext)
        # Snap known full-frame geometry only for errors below half a pixel.
        native = max(abs(float(k)) for k in edges) < 0.53
        matrix = np.zeros((2, 3), np.float64)
        matrix[0, 0], matrix[1, 1] = factor
        matrix[:, 2] = origin + (factor - 1) / 2
        extent_matches = (
            max(abs(float(a)) for a in (*offset, *(offset + (scale - 1) * [W, H]))) < 0.45
        )
        if native or extent_matches:
            x0, y0, w0, h0 = (0, 0, w, h) if native else (x, y, rw, rh)
            matrix[0, 0], matrix[1, 1] = w0 / W, h0 / H
            matrix[:, 2] = (x0 + (w0 / W - 1) / 2, y0 + (h0 / H - 1) / 2)
            active = frame[y0 : y0 + h0, x0 : x0 + w0]
            normalized = (
                active
                if (w0, h0) == (W, H)
                else cv2.resize(active, (W, H), interpolation=cv2.INTER_AREA)
            )
        else:
            # Avoid a second interpolation when the input is an integral
            # screenshot translation. Require all four corners to agree.
            if (w, h) == (W, H):
                shift = origin.round()
                corner_error = np.abs(
                    np.concatenate((origin - shift, origin + (factor - 1) * [W, H] - shift))
                )
                if float(corner_error.max()) < 0.30:
                    matrix[:, :2] = np.eye(2)
                    matrix[:, 2] = shift
            normalized = cv2.warpAffine(
                frame, matrix, (W, H), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP
            )
        return normalized, dict(
            ok=True,
            native=native,
            reason="原始布局" if native else "已校正",
            bounds=ext,
            crop=bool(extent_matches and not native),
            rmse=round(err, 4),
            matrix=matrix.tolist(),
            anchors={k: round(matches[k][2], 4) for k in keys},
        )


def _cases(source):
    """Known transforms used only for geometric evaluation."""
    ident = np.eye(2, 3)
    yield "raw", source, ident
    yield (
        "border",
        cv2.copyMakeBorder(source, 29, 41, 63, 101, cv2.BORDER_CONSTANT),
        np.array([[1, 0, 63], [0, 1, 29]], float),
    )
    for label, dx, dy, s in (
        ("translate", 6, -4, 1.0),
        ("up_left", -8, -6, 1.0),
        ("fractional", -2.45, 3.65, 1.0),
        ("inset", 8.0, -5.0, 0.94),
        ("zoom", 0.0, 0.0, 1.03),
        ("offset_zoom", -4.0, -7.0, 1.01),
    ):
        model = np.array([[s, 0, dx + (W - 1) * (1 - s) / 2], [0, s, dy + (H - 1) * (1 - s) / 2]])
        yield label, cv2.warpAffine(source, model, (W, H)), model
    for w, h in ((1280, 720), (1920, 1080)):
        model = np.array([[w / W, 0, (w / W - 1) / 2], [0, h / H, (h / H - 1) / 2]])
        yield f"resize_{h}", cv2.resize(source, (w, h), interpolation=cv2.INTER_LINEAR), model


def _negative_cases(f):
    yield "empty", np.zeros_like(f)
    yield "noise", np.random.default_rng(1407).integers(0, 256, size=f.shape, dtype=np.uint8)
    blank = f.copy()
    blank[:100] = 0
    yield "covered_top", blank
    blank = f.copy()
    blank[370:] = 0
    yield "covered_bottom", blank
    blank = f.copy()
    blank[:22, 310:] = 44
    blank[383:420, 530:680] = 44
    yield "insufficient_regions", blank
    yield "distorted", cv2.resize(f, (750, 500))


def _error(reference, observed):
    # Per-axis canonical pixel units, independent of actual image resolution.
    pts = np.array([[x, y, 1] for x in (0, (W - 1) / 2, W - 1) for y in (0, (H - 1) / 2, H - 1)])
    delta = pts @ (np.asarray(observed) - reference).T
    scale = reference.diagonal()
    return float(np.linalg.norm(delta / scale, axis=1).max())


def main():
    from time import perf_counter

    from vision.frames import ROOT, save

    out = ROOT / "outputs" / "第五轮" / "校准"
    out.mkdir(parents=True, exist_ok=True)
    aligner = Aligner()
    rows = []
    rejected = []
    durations = []
    ids = ["q1792", "q3140", "q3621", "q3981", "q4385", "q5766", "q7452", "q7764", "q8003", "q9845"]
    for label in ids:
        f = load(DIR / "holdout" / (label + ".png"))
        for name, pixels, truth in _cases(f):
            begin = perf_counter()
            normalized, m = aligner.align(pixels)
            durations.append((perf_counter() - begin) * 1e3)
            delta = _error(truth, m["matrix"]) if m["ok"] else None
            same = bool(np.array_equal(f, normalized)) if name in ("raw", "border") else None
            rows.append(
                dict(
                    id=label,
                    case=name,
                    corner_error_max=delta,
                    pixel_equal=same,
                    expected=truth.tolist(),
                    meta=m,
                )
            )
        for name, corrupted in _negative_cases(f):
            result, m = aligner.align(corrupted)
            rejected.append(dict(id=label, case=name, rejected=result is None, meta=m))
    hd = []
    from vision.hd_frames import media, paired

    try:
        media("E")
    except FileNotFoundError:
        pass
    else:
        for t, _, _, pos, h, _ in paired("E", [1114.7, 1117, 1122, 1164, 1598, 1602, 1939, 2087]):
            p, m = aligner.align(h)
            cropped, other = aligner.align(
                cv2.copyMakeBorder(h, 41, 87, 59, 53, cv2.BORDER_CONSTANT)
            )
            hd.append(
                dict(
                    time_s=t,
                    pts_s=pos,
                    native=m,
                    border=other,
                    same=bool(p is not None and np.array_equal(p, cropped)),
                )
            )
    accepted = [row for row in rows if row["meta"]["ok"]]
    stats = dict(
        samples=len(rows),
        accepted=len(accepted),
        under_half_pixel=sum(row["corner_error_max"] < 0.5 for row in accepted),
        max_error=round(max(row["corner_error_max"] for row in accepted), 4),
        unchanged=sum(row["pixel_equal"] is True for row in rows),
        negatives=len(rejected),
        negative_rejected=sum(r["rejected"] for r in rejected),
        hd=len(hd),
        hd_native=sum(m["native"]["native"] for m in hd),
        hd_border_equal=sum(m["same"] for m in hd),
        median_ms=round(float(np.median(durations)), 3),
        p95_ms=round(float(np.percentile(durations, 95)), 3),
    )
    save(
        out / "校准复核.json",
        dict(
            scope="另局10张固定画面、每图10种变换及6种坏输入。每项投影9个参考点，按标准852×480像素报告最大误差。另查神超原生高清及其加边结果。计时不含解码与模板载入。",
            stats=stats,
            rows=rows,
            rejected=rejected,
            hd=hd,
        ),
    )
    print(stats)


if __name__ == "__main__":
    main()
