"""Offline HUD reader for reviewed 852x480 S19 captures.

The inference path receives only BGR pixels. Timestamps index the frozen
calibration set, never a tape of answers indexed by playback time.
"""

from __future__ import annotations

from collections import Counter
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from vision.frames import DIR, ROOT, get, load, read, save

from .engine import NEED

CONFIG = Path(__file__).with_name("hud_anchors.json")


def _vector(region):
    flat = region.astype(np.float32).ravel()
    flat -= flat.mean()
    return flat / max(1e-6, cv2.norm(flat))


class _Bank:
    def __init__(self, samples):
        self.labels = [x for x, _ in samples]
        self.library = np.array([_vector(region) for _, region in samples])

    def compare(self, region):
        scores = cv2.gemm(self.library, _vector(region).reshape(-1, 1), 1, None, 0).ravel()
        return scores

    def top(self, region, threshold, margin):
        values = {}
        for name, v in zip(self.labels, self.compare(region), strict=True):
            values[name] = max(values.get(name, -1.0), float(v))
        best, other = sorted(values, key=values.get, reverse=True)[:2]
        score = values[best]
        gap = score - values[other]
        value = best if score >= threshold and gap >= margin else None
        return value, round(score, 4), round(gap, 4)


def _middle(g):
    # Local contrast attenuates arena texture and the broad light/dark gradient.
    raw = g[97:142, 392:508].astype(np.float32)
    detail = raw - cv2.GaussianBlur(raw, (19, 19), 4)
    return np.clip(detail[5:40, 9:109], -22, 22)


def _stage(g, first):
    x = 365 if first else 340
    return g[3:13, x : x + 16]


@lru_cache(maxsize=1)
def _extra_fractions():
    # Shape only. Ternary contrast samples from normal03 at 227s and 248s.
    # No changes to the primary level, population or phase classifier.
    import json
    bank = json.loads(CONFIG.with_name("population_extra.json").read_text(encoding="utf-8"))
    values = {"+": 1, "-": -1, ".": 0}
    return [(tuple(map(int, name.split("/"))),
             np.asarray([[values[c] for c in row] for row in shape], np.float32))
            for name, shape in bank.items()]


def _combat_clue(f, g):
    # Secondary hint only. Ambiguous absence of the large board count abstains.
    region = f[137:307, 190:665]
    b, green, r = cv2.split(region.astype(np.int16))
    red = cv2.boxFilter(np.minimum(r - green, r - b).astype(np.float32), -1, (12, 1))
    light = cv2.boxFilter(g[137:307, 190:665].astype(np.float32), -1, (15, 1))
    below = np.minimum.reduce([np.roll(light, -i, axis=0) for i in (2, 3, 4)])
    mask = ((red > 58) & (below < 49))[13:159, 20:-25]
    return bool(np.any(mask))


class HudReader:
    """Read the public HUD. Values outside supported examples can be None."""

    def __init__(self, *, exclude_a2=False):
        cfg = read(CONFIG)
        if exclude_a2:
            # Evaluation-only option. Exclude later Rain game A from all sample banks.
            for k in ("count", "xp", "extra_round"):
                cfg[k] = [row for row in cfg[k] if row[0] != "A" or row[1] < 1800]
        self._rounds = {}

        @lru_cache(maxsize=40)
        def sample(c, t=None):
            if t is None:
                f = load(DIR / "frames" / (c + ".png"))
            else:
                f = next(get(c, [t]))[2]
            return cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)

        labels = {r["id"]: r for r in read(ROOT / "vision" / "reference.json")}
        for first in (True, False):
            self._rounds[first] = _Bank(
                [
                    (labels[k]["round"], _stage(sample(k), first))
                    for k in cfg["round"]
                    if labels[k]["round"].startswith("1-") == first
                ]
                + [
                    (rnd, _stage(sample(c, t), first))
                    for c, t, rnd in cfg["extra_round"]
                    if rnd.startswith("1-") == first
                ]
            )
        levs = []
        xp = []
        presence = []
        locks = []
        for c, t, level, value in cfg["xp"]:
            g = sample(c, t)
            if value >= NEED[level]:
                raise ValueError("经验标注越界")
            levs.append((level, g[393:404, 122:130].copy()))
            xp.append(((NEED[level], value), g[394:402, 175:195].copy()))
            presence.append((True, g[393:404, 130:142].copy()))
            locks.append((False, g[396:406, 641:651].copy()))
        self._levels = _Bank(levs)
        self._xp = _Bank(xp)
        self._earned = _Bank([(n, p[:, :10]) for (d, n), p in xp if d >= 10])
        self._needed = _Bank([(d, p[:, 9:]) for (d, _), p in xp if d >= 10])
        self._presence = _Bank(presence)
        self._locks = _Bank(locks)
        self._count_labels = [(n, d) for c, t, n, d in cfg["count"]]
        counts = [_middle(sample(c, t)) for c, t, _, _ in cfg["count"]]
        self._digits = [
            _Bank([(i, reg[:, a:b]) for i, reg in enumerate(counts)])
            for a, b in ((0, 38), (39, 60), (60, 100))
        ]
        sample.cache_clear()

    def population_scores(self, g):
        """Evaluate the board fraction independently of the shop and stage text."""
        surface = _middle(g)
        left, slash, right = [
            bank.compare(surface[:, a:b])
            for bank, (a, b) in zip(self._digits, ((0, 38), (39, 60), (60, 100)), strict=True)
        ]
        pairs = {}
        for i, label in enumerate(self._count_labels):
            # A digit may be partially covered. Check both halves separately.
            scores = (float(left[i]), float(right[i]), float(slash[i]))
            old = pairs.get(label, (-1, -1, -1))
            pairs[label] = tuple(max(a, b) for a, b in zip(old, scores, strict=True))
        ranked = sorted(
            (
                (0.52 * a + 0.38 * b + 0.10 * s, n, d, a, b, s)
                for (n, d), (a, b, s) in pairs.items()
            ),
            reverse=True,
        )
        best, n, d, a, b, s = ranked[0]
        lead = best - ranked[1][0]
        return best, lead, n, d, a, b, s

    def preparation_evidence(self, frame, level):
        """Strict secondary cue when the normal HUD's small level glyph is unclear."""
        if not level or frame.shape[:2] not in ((1080, 1920), (1152, 2048), (1440, 2560)):
            return None
        # Evaluate only the board area, with the same scale as the 852x480 bank.
        h, w = frame.shape[:2]
        y, x = h // 6, w // 4
        patch = cv2.resize(frame[y : 2*y, x : 3*x], (426, 80), interpolation=cv2.INTER_AREA)
        g = np.zeros((142, 508), np.uint8)
        g[97:142, 392:508] = cv2.cvtColor(patch[17:62, 179:295], cv2.COLOR_BGR2GRAY)
        best, lead, n, d, a, b, slash = self.population_scores(g)
        if d == level and best > .57 and lead > .09 and a > .47 and b > .40 and slash > .46:
            return n
        for (count, denominator), shape in _extra_fractions():
            if denominator != level:
                continue
            tile = _middle(g)
            if all(float(_vector(tile[:, i:j]) @ _vector(shape[:, i:j])) > threshold
                   for i,j,threshold in ((0,38,.58),(39,60,.55),(60,100,.58),(0,100,.66))):
                return count
        return None

    def read_hd(self, frame):
        """Adapt native 1920x1080 BGR capture to the same calibration.

        Keep area resampling for the large regions. The fine XP glyphs benefit
        from an antialiased Lanczos filter on a grid-aligned 480x216 HUD crop.
        This is not a second set of learned anchors.
        """
        if (
            not isinstance(frame, np.ndarray)
            or frame.shape != (1080, 1920, 3)
            or frame.dtype != np.uint8
        ):
            raise ValueError("高清入口仅接收 1920x1080 BGR uint8 帧")
        from PIL import Image

        projected = cv2.resize(frame, (852, 480), interpolation=cv2.INTER_AREA)
        panel = Image.fromarray(frame[864:, :480]).resize((213, 96), Image.Resampling.LANCZOS)
        projected[384:, :213] = np.asarray(panel)
        return self.read(projected)

    def read(self, frame):
        if (
            not isinstance(frame, np.ndarray)
            or frame.shape != (480, 852, 3)
            or frame.dtype != np.uint8
        ):
            raise ValueError("仅接收原布局 852x480 的 BGR uint8 帧")
        g = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        ev = {}
        matches = [bank.top(_stage(g, first), 0.94, 0.014) for first, bank in self._rounds.items()]
        top = max(matches, key=lambda t: t[1])
        rnd = top[0]
        ev["round_ncc"] = top[1]
        ev["round_lead"] = top[2]
        presence = float(self._presence.compare(g[393:404, 130:142]).max())
        ev["panel_ncc"] = round(presence, 4)
        level = xp = count = locked = None
        phase = "unknown"
        if presence > 0.95:
            level, score, lead = self._levels.top(g[393:404, 122:130], 0.952, 0.012)
            ev["level_ncc"] = score
            ev["level_lead"] = lead
            pair, score, lead = self._xp.top(g[394:402, 175:195], 0.975, 0.014)
            ev["xp_ncc"] = score
            ev["xp_lead"] = lead
            # At 8 and 9 the denominator is identical. Compare the fraction,
            # then cross-check the observed level instead of guessing by level.
            if pair is not None and level is not None and pair[0] == NEED[level]:
                xp = pair[1]
                ev["xp_method"] = "fraction"
            elif pair is None and level is not None and NEED[level] >= 10:
                # Right-aligned two-digit denominators keep the slash at a fixed x.
                # Match both parts independently, retaining the stricter thresholds.
                n, nv, nl = self._earned.top(g[394:402, 175:185], 0.985, 0.04)
                d, dv, dl = self._needed.top(g[394:402, 184:195], 0.985, 0.04)
                ev.update(earned_ncc=nv, earned_lead=nl, needed_ncc=dv, needed_lead=dl)
                if n is not None and d == NEED[level] and n < d:
                    xp = n
                    ev["xp_method"] = "digits"
            value = float(self._locks.compare(g[396:406, 641:651]).max())
            ev["unlocked_ncc"] = round(value, 4)
            if value > 0.98:
                locked = False
            best, lead, n, d, a, b, s = self.population_scores(g)
            ev.update(
                count_ncc=round(best, 4),
                count_lead=round(lead, 4),
                left=round(a, 4),
                right=round(b, 4),
                slash=round(s, 4),
            )
            if best > 0.54 and lead > 0.09 and a > 0.47 and b > 0.36 and d == level and rnd:
                count = n
                phase = "prepare"
            elif (
                best < 0.29
                and rnd
                and xp is not None
                and locked is False
                and _combat_clue(frame, g)
            ):
                phase = "combat"
        return dict(
            round=rnd, phase=phase, level=level, xp=xp, count=count, locked=locked, evidence=ev
        )


# Everything below this line is for replay evaluation only. The selected inputs
# are same-source calibration/diagnostic samples, not a blind benchmark.
REPORT = ROOT / "outputs" / "第五轮" / "HUD"
FIELDS = ("round", "phase", "level", "xp", "count", "locked")


def _summary(rows):
    counts = {}
    for key in FIELDS:
        hist = Counter()
        for row in rows:
            if key not in row["expected"]:
                continue
            expected = row["expected"][key]
            v = row["observed"][key]
            hist["total"] += 1
            if v is None or v == "unknown":
                hist["unknown"] += 1
            elif v == expected:
                hist["correct"] += 1
            else:
                hist["wrong"] += 1
        if hist:
            counts[key] = dict(hist)
    return counts


def _existing(reader, *, extra=False):
    source, folder = ("extra_direct", "holdout") if extra else ("reference", "frames")
    rows = []
    for label in read(ROOT / "vision" / (source + ".json")):
        sample = load(DIR / folder / (label["id"] + ".png"))
        obs = reader.read(sample)
        expected = {k: label[k] for k in ("round", "level") if label.get(k) is not None}
        if label.get("xp"):
            expected["xp"] = int(label["xp"].split("/")[0])
        if "/" in str(label.get("board")):
            expected["count"] = int(label["board"].split("/")[0])
        if label.get("kind") in ("战斗", "准备"):
            expected["phase"] = "prepare" if label["kind"] == "准备" else "combat"
        rows.append(dict(id=label["id"], kind=label.get("kind"), expected=expected, observed=obs))
    return dict(counts=_summary(rows), rows=rows)


def _stable_points(reader):
    # Integer seconds from visual review. The two transition periods with
    # unknown count have no forced answer. Single points cannot authorize actions.
    groups = [
        ("A", [310, 311, 312, 313], "1-4", 3, 0, 3),
        ("B", range(2133, 2138), "1-3", 2, 0, 1),
        ("B", range(2138, 2147), "1-3", 2, 0, 2),
        ("B", range(2179, 2187), "1-4", 3, 0, 3),
        ("B", range(2308, 2316), "2-2", 4, 2, 4),
        ("C", [868, 868.5, 869], "1-3", 2, 0, 1),
        ("C", [870, 871, 878, 880], "1-3", 2, 0, 2),
        ("E", [1114.7, 1115, 1115.5], "1-3", 2, 0, 1),
        ("E", [1116.2, 1117, 1118, 1119, 1120, 1121, 1122, 1123, 1124, 1125], "1-3", 2, 0, 2),
        ("E", [1598], "2-7", 4, 6, 4),
        ("E", range(1600, 1606), "2-7", 5, 0, 5),
    ]
    rows = []
    for code, times, rnd, level, xp, count in groups:
        expected = dict(round=rnd, level=level, xp=xp, count=count, locked=False, phase="prepare")
        for t, pts, f in get(code, times):
            obs = reader.read(f)
            rows.append(
                dict(
                    code=code,
                    time=t,
                    pts=round(pts, 6),
                    expected=expected,
                    joint=all(obs[k] == v for k, v in expected.items()),
                    observed=obs,
                )
            )
    return dict(
        correct=sum(row["joint"] for row in rows), n=len(rows), counts=_summary(rows), rows=rows
    )


def _segments(reader, start, end):
    from vision.frames import SOURCES

    cap = cv2.VideoCapture(str(DIR / "sources" / (SOURCES["B"] + ".mp4")))
    runs = []
    try:
        if not cap.set(cv2.CAP_PROP_POS_MSEC, start * 1000):
            raise ValueError("录像定位失败")
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            t = round(cap.get(cv2.CAP_PROP_POS_MSEC) / 1000, 6)
            if t >= end:
                break
            if t < start - 0.0001:
                continue
            result = reader.read(frame)
            state = {k: result[k] for k in FIELDS}
            if not runs or runs[-1]["observed"] != state:
                runs.append(dict(first=t, observed=state, frames=0))
            runs[-1]["last"] = t
            runs[-1]["frames"] += 1
    finally:
        cap.release()
    return dict(start=start, end=end, frames=sum(r["frames"] for r in runs), runs=runs)


def _hd_diagnostic(reader):
    from vision.hd_frames import paired

    # XP values are labels, never derived from a predicted field. Include
    # leveling, combat, a non-shop frame and several later numeric values.
    values = {
        1114.7: 0,
        1115.5: 0,
        1116.2: 0,
        1118.8: 0,
        1121: 0,
        1123.5: 0,
        1125.5: 0,
        1136: 0,
        1161: 0,
        1170: 0,
        1390: 0,
        1435: None,
        1520: 4,
        1598: 6,
        1601: 0,
        1605: 0,
        1752: 0,
        1939: 0,
        2087: 2,
        2580: 14,
    }
    rows = []
    for t, orig, f, pos, h, mae in paired("E", values):
        orig_result = reader.read(f)
        area = reader.read(cv2.resize(h, (852, 480), interpolation=cv2.INTER_AREA))
        adapted = reader.read_hd(h)
        rows.append(
            dict(
                t=t,
                pts_480=orig,
                pts_1080=pos,
                thumbnail_mae=round(mae, 4),
                expected=values[t],
                native480=orig_result,
                area1080=area,
                adapted1080=adapted,
            )
        )
    counts = {}
    for q in ("native480", "area1080", "adapted1080"):
        valid = [r for r in rows if r["expected"] is not None]
        counts[q] = dict(
            n=len(valid),
            correct=sum(r[q]["xp"] == r["expected"] for r in valid),
            unknown=sum(r[q]["xp"] is None for r in valid),
            wrong=sum(r[q]["xp"] not in (None, r["expected"]) for r in valid),
            unsupported_frame_rejected=all(
                r[q]["xp"] is None for r in rows if r["expected"] is None
            ),
            all_fields_equal_to_480=sum(
                all(r[q][k] == r["native480"][k] for k in FIELDS) for r in rows
            ),
        )
    return dict(
        scope="神超同源两条原生视频。对照经验读数与480p字段一致性，后者不等于正确率。未以两个版本的一致输出做标签。",
        counts=counts,
        rows=rows,
    )


def main():
    REPORT.mkdir(parents=True, exist_ok=True)
    reader = HudReader()
    reference = _existing(reader)
    additional = _existing(HudReader(exclude_a2=True), extra=True)
    spots = _stable_points(reader)
    segments = {
        key: _segments(reader, a, b)
        for key, a, b in [("B换回合", 2170, 2187), ("B切视角", 2321, 2330)]
    }
    save(
        REPORT / "读数复核.json",
        dict(
            scope="固定画面用于调试，部分参考图参加校准。追加局移除 A 1800 秒以后的所有模板，调试时已看过画面。人口直接匹配面板数字，没有调用血条检测。未取得锁定商店正样本。",
            reference=reference,
            additional=additional,
            spots=spots,
            segments=segments,
        ),
    )
    print("reference", reference["counts"])
    print("additional", additional["counts"])
    print("joint", spots["correct"], spots["n"], spots["counts"])
    for key, s in segments.items():
        print(key, s["frames"], len(s["runs"]))
    from vision.hd_frames import media

    try:
        media("E")
    except FileNotFoundError:
        print("未发现 E 高清视频，跳过高清复核")
        return
    hd = _hd_diagnostic(reader)
    save(REPORT / "同源高清对照.json", hd)
    print("HD", hd["counts"])


if __name__ == "__main__":
    main()
