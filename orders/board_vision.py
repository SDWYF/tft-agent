"""Offline S19 observations. Calibrated snapshots are deliberately narrower than detection.

The recognizer gets pixels only. Video IDs and timestamps below define a *fixed training
library*, not a lookup from the input frame to its expected state.
"""

from __future__ import annotations

from collections import Counter
from functools import lru_cache

import cv2
import numpy as np

from vision.frames import DIR, ROOT, get, load, read

from .engine import BENCH, CELLS, POS, UNITS, shop_ok, validate
from .shop_reader import ShopReader, normalize
from .video_stream import digits, gray

# Health-bar centers, not feet or mouse coordinates. Rows are staggered.
ROWS = [(241, 53.5, 155), (264, 54.5, 191), (229, 57, 227), (251, 59.4, 262)]
CENTERS = {
    f"r{i}c{j + 1}": (round(x + j * dx), y)
    for i, (x, dx, y) in enumerate(ROWS, 1)
    for j in range(7)
}
CENTERS.update({k: (184 + 54 * j, 319) for j, k in enumerate(BENCH)})
assert set(CENTERS) == set(POS)

# Reviewed silhouettes in a small one-star, unequipped library. Never learn from a guess.
SAMPLES = [
    ("E", 1095, {"r4c1": "佐伊"}),
    ("E", 1096, {"r4c1": "佐伊"}),
    ("E", 1114.3, {"r4c1": "佐伊", "b1": "贝蕾亚"}),
    ("B", 2132.9, {"r4c1": "凯隐"}),
    ("A", 1880, {"b1": "芸阿娜", "b2": "伊莉丝"}),
]
for sec in (1126, 1151):
    SAMPLES.append(
        (
            "E",
            sec,
            {
                "r4c1": "佐伊",
                "r4c2": "佐伊",
                "b1": "伊莉丝",
                "b2": "凯隐",
                "b3": "凯隐",
                "b4": "贝蕾亚",
                "b5": "卡特琳娜",
            },
        )
    )


def layout(frame):
    if (
        not isinstance(frame, np.ndarray)
        or frame.dtype != np.uint8
        or frame.ndim != 3
        or frame.shape[2] != 3
    ):
        raise ValueError("需要 BGR 画面")
    h, w = frame.shape[:2]
    if h < 480 or abs(w / h - 16 / 9) > 0.009:
        raise ValueError("画面低于480p或不是16:9，请先校准")
    return (
        frame
        if (w, h) == (852, 480)
        else cv2.resize(frame, (852, 480), interpolation=cv2.INTER_AREA)
    )


def ncc(src, template):
    if src.shape == template.shape:
        # A single zero-mean dot product avoids the sliding-window implementation.
        a = src.astype(np.float32)
        b = template.astype(np.float32)
        a -= a.mean()
        b -= b.mean()
        return float((a * b).sum() / max(1e-8, cv2.norm(a) * cv2.norm(b)))
    return float(cv2.matchTemplate(src, template, cv2.TM_CCOEFF_NORMED).max())


def detect(frame):
    """Assign each bar at most once. Missing in this map means unobserved."""
    b, g, r = cv2.split(frame[134:342, 145:671].astype(np.int16))
    mask = ((g > 105) & (g > r + 42) & (g > b + 28)).astype(np.uint8)
    hits, ambiguous = {}, []
    for x, y, w, h, n in cv2.connectedComponentsWithStats(mask)[2][1:]:
        if not (20 <= w <= 33 and 2 <= h <= 5 and n >= w * 1.45):
            continue
        x, y = 145 + int(x + w // 2), 134 + int(y)
        k = min(CENTERS, key=lambda k: (CENTERS[k][0] - x) ** 2 + (CENTERS[k][1] - y) ** 2)
        a, d = CENTERS[k]
        if abs(x - a) > 13 or abs(y - d) > (11 if k in BENCH else 19) or k in hits:
            ambiguous.append((x, y))
        else:
            hits[k] = (x, y)
    # A bar against a green arena may connect to the background, or be split by
    # compression. Look for a narrow horizontal green ridge above a dark mana row.
    # A player's avatar has a much thicker health bar. Exclude it here.
    region = frame[120:301, 170:680]
    cb, cg, cr = cv2.split(region.astype(np.int16))
    ridge = cv2.boxFilter(np.minimum(cg - cr, cg - cb).astype(np.float32), -1, (26, 1))
    light = cv2.boxFilter(cv2.cvtColor(region, cv2.COLOR_BGR2GRAY).astype(np.float32), -1, (26, 1))
    below = np.minimum.reduce([np.roll(light, -i, axis=0) for i in (2, 3, 4)])
    score = ridge - 0.5 * below
    peaks = (score == cv2.dilate(score, np.ones((11, 27), np.uint8))) & (score > 52) & (below < 62)
    for j, i in zip(*np.where(peaks[7:166, 20:-20])):
        j, i = int(j) + 7, int(i) + 20
        if min(light[j - 1, i], light[j + 1, i]) > 95:
            continue
        x, y = i + 170, j + 120
        k = min(CELLS, key=lambda k: (CENTERS[k][0] - x) ** 2 + (CENTERS[k][1] - y) ** 2)
        a, d = CENTERS[k]
        if abs(x - a) <= 12 and abs(y - d) <= 19 and k not in hits:
            hits[k] = (x, y)
    return hits, ambiguous


def texture(frame, x, y, p=0):
    a = frame[y + 1 - p : y + 40 + p, x - 19 - p : x + 20 + p].astype(np.float32)
    sharp = a - 0.84 * cv2.GaussianBlur(a, (9, 9), 2.3)
    return a[4:-4, 4:-4].copy(), sharp[4:-4, 4:-4].copy()


def bench_strip(g, k):
    x = CENTERS[k][0]
    return g[309:350, x - 19 : x + 20]


def purchase_delta(before, now):
    """Accept even several sales from the same shop only if every debit balances."""
    if not before or not shop_ok(now.get("shop")) or now.get("gold") is None:
        return None
    bought = []
    for a, b in zip(before["shop"], now["shop"], strict=True):
        if a == b:
            continue
        if a == "-" or b != "-":
            return None
        bought.append(a)
    return bought if sum(UNITS[n]["cost"] for n in bought) == before["gold"] - now["gold"] else None


def count_names(pieces):
    return Counter(p["name"] for p in pieces.values())


class Eyes:
    def __init__(self, *, early_only=False, shop=None):
        self.shop = shop if shop is not None else ShopReader()
        self.values = [v for v, _ in self.shop.numbers]
        self.numbers = normalize([a for _, a in self.shop.numbers])
        self.library = []
        self.badges = []

        @lru_cache(None)
        def sample(c, t):
            return next(get(c, [t]))[2]

        for c, t, names in SAMPLES:
            if early_only and c == "E" and t > 1114.3:
                continue
            f = sample(c, t)
            loc, _ = detect(f)
            for k, name in names.items():
                x, y = loc[k]
                self.library.append((name, y if k in BENCH else None, *texture(f, x, y)))
                self.badges.append(gray(f)[y - 1 : y + 6, x - 21 : x - 13].copy())
        a, b = gray(sample("E", 1114.3)), gray(sample("B", 2132.9))
        self.hud = [a, b]
        self.tray = a[118:134, 6:22].copy()
        self.empty = {k: [bench_strip(b, k)] for k in BENCH}
        for k in BENCH[1:]:
            self.empty[k].append(bench_strip(a, k))
        self.counts = [
            (1, a),
            (1, b),
            (2, gray(sample("A", 1880) if early_only else sample("E", 1126))),
            (2, gray(sample("B", 2145))),
        ]
        self.rounds = []
        self.stamps = []
        exclude = {
            x["id"] for x in read(DIR / "frames.json") if x["part"] == "E" and x["time_s"] > 1114.3
        }
        for row in read(ROOT / "vision" / "reference.json"):
            if early_only and row["id"] in exclude:
                continue
            if not row.get("round"):
                continue
            g = gray(load(DIR / "frames" / (row["id"] + ".png")))
            self.rounds.append((row["round"], g[2:15, 312:460].copy()))
            if row["kind"] == "准备" and "/" in str(row.get("board")):
                self.stamps.append(g[103:135, 405:440].copy())
        sample.cache_clear()

    def probe(self, frame):
        """Cheap phase hint. Only the separately cross-checked opening may produce a state."""
        g = gray(frame)
        by_round = {}
        for name, template in self.rounds:
            by_round[name] = max(by_round.get(name, 0), ncc(g[2:15, 312:460], template))
        best, alt = sorted(by_round, key=by_round.get, reverse=True)[:2]
        stage = best if by_round[best] > 0.91 and by_round[best] - by_round[alt] > 0.018 else None
        stage13 = max(ncc(g[3:14, 365:382], a[3:14, 365:382]) for a in self.hud) > 0.93
        level = max(ncc(g[393:404, 121:198], a[393:404, 121:198]) for a in self.hud) > 0.965
        unlocked = max(ncc(g[396:406, 641:651], a[396:406, 641:651]) for a in self.hud) > 0.93
        count = None
        if stage13 and level and stage == "1-3":
            # Both digits are needed. A static arena ornament resembles a 2 in combat.
            left = g[103:135, 406:438]
            right = g[104:134, 467:499]
            ranks = []
            for n in (1, 2):
                group = [a for i, a in self.counts if n == i]
                ranks.append(
                    (
                        min(
                            max(ncc(left, a[103:135, 406:438]) for a in group),
                            max(ncc(right, a[104:134, 467:499]) for a in group),
                        ),
                        n,
                    )
                )
            if max(ranks)[0] > 0.59:
                count = max(ranks)[1]
        if count is not None:
            phase = "prepare"
        elif stage == "1-3":
            phase = "combat_hint" if level and unlocked else "unknown"
        else:
            stamp = max(ncc(g[103:135, 405:440], a) for a in self.stamps)
            phase = (
                "prepare_hint"
                if stage and stamp > 0.70
                else "combat_hint"
                if stage and unlocked
                else "unknown"
            )
        return dict(round=stage, phase=phase, count=count, level2_xp0=level, unlocked=unlocked)

    def economy(self, frame, g):
        row, _ = self.shop.observe(frame)
        scores = {}
        for v, s in zip(self.values, (self.numbers @ normalize([digits(g)])[0]).tolist()):
            scores[v] = max(scores.get(v, 0), s)
        v, w = sorted(scores, key=scores.get, reverse=True)[:2]
        if scores[v] > 0.92 and scores[v] - scores[w] > 0.075 and row["gold"] in (None, v):
            row["gold"] = v
        else:
            row["gold"] = None
        return row

    def identify(self, f, g, x, y):
        raw, edge = texture(f, x, y, 5)
        scores = {}
        bench_scores = {}
        for name, height, a, b in self.library:
            r = ncc(raw, a)
            emap = cv2.matchTemplate(edge, b, cv2.TM_CCOEFF_NORMED)
            val = 0.5 * (r + float(emap.max()))
            scores[name] = max(scores.get(name, 0), val)
            if height is not None and abs(y - height) <= 3:
                # Bench-only secondary evidence, separate from the controller input.
                support = max(val, float(emap[3:-3].max()) - 0.015)
                bench_scores[name] = max(bench_scores.get(name, 0), round(support, 3))
        best, other = sorted(scores, key=scores.get, reverse=True)[:2]
        # Health-bar badge and clear space above it must be consistent with exemplars.
        badge = max(ncc(g[y - 4 : y + 10, x - 24 : x - 10], a) for a in self.badges)
        strip = g[y - 14 : y - 3, x - 16 : x + 16]
        clear = (strip < 60).mean() < 0.025 and strip.std() < 34
        return dict(
            candidate=best,
            match=round(scores[best], 3),
            lead=round(scores[best] - scores[other], 3),
            badge=round(badge, 3),
            clear=bool(clear),
            bench_scores=bench_scores,
        )

    def observe(self, frame, hint, previous=None):
        g = gray(frame)
        hits, unplaced = detect(frame)
        row = self.economy(frame, g)
        issues = []
        if hint["phase"] != "prepare" or not hint["level2_xp0"] or hint["round"] != "1-3":
            issues.append("回合或人口未校准")
        if not hint["unlocked"]:
            issues.append("锁店不明")
        if unplaced:
            issues.append("血条离格或重叠")
        if row["gold"] is None or not shop_ok(row["shop"]):
            issues.append("商店或金币不明")
        items = []
        for i in range(10):
            y = 118 + i * 24
            crop = g[y : y + 16, 6:22]
            if crop.mean() < 6 and 0 < crop.max() < 55 and g[y - 2 : y + 18, 3:5].max() > 16:
                continue
            if i == 0 and ncc(crop, self.tray) > 0.91:
                items.append("装备拆卸器")
            else:
                issues.append("道具未校准")
                break
        pieces, details = {}, {}
        bought = purchase_delta(previous, row)
        removed = set(previous["pieces"] if previous else {}) - hits.keys()
        added = set(hits) - set(previous["pieces"] if previous else {})
        # A unique debit can corroborate a weaker portrait, never replace it.
        for k, (x, y) in hits.items():
            d = self.identify(frame, g, x, y)
            name = d["candidate"]
            single_buy = bought == [name] and added == {k} and not removed and k in BENCH
            retained = previous is not None and previous["pieces"].get(k, {}).get("name") == name
            relocated = (
                bought == []
                and added == {k}
                and len(removed) == 1
                and previous["pieces"][next(iter(removed))]["name"] == name
            )
            corroborated = single_buy or retained or relocated
            good = d["match"] >= (0.44 if corroborated else 0.57) and d["lead"] >= (
                0.10 if corroborated else 0.12
            )
            if (single_buy or relocated) and d["match"] >= 0.40 and d["lead"] >= 0.20:
                good = True
            details[k] = dict(
                x=x,
                y=y,
                **d,
                corroborated=corroborated,
                accepted=good and d["clear"] and d["badge"] >= 0.73,
            )
            if not good or not d["clear"] or d["badge"] < 0.73:
                issues.append(k + "身份、星级或装备未确认")
                continue
            pieces[k] = dict(name=name, stars=1, gear=[])
        if sum(k in CELLS for k in hits) != hint["count"]:
            issues.append("人口与血条数量不符")
        for k in BENCH:
            if k in hits:
                continue
            patch = bench_strip(g, k)
            diff = min(cv2.absdiff(patch, a).mean() for a in self.empty[k])
            if diff > 16 or cv2.Laplacian(patch, cv2.CV_16S).std() > 46:
                issues.append(k + "遮挡或空位不明")
        if previous:
            if bought is None or count_names(previous["pieces"]) + Counter(bought) != count_names(
                pieces
            ):
                issues.append("与上次持牌或扣款不符")
            if previous["items"] != items:
                issues.append("道具变化待核对")
        # Only these early rounds have a calibrated initial inventory/XP and no choice history.
        # On first acquisition require a full shop. Never trust an arbitrary mid-transaction start.
        elif "-" in row["shop"]:
            issues.append("缺少初始商店")
        if any(n >= 3 for n in count_names(pieces).values()):
            issues.append("可能正在合星")
        state = None
        if not issues:
            state = dict(
                game="TFT",
                set=19,
                mode="Standard19",
                round="1-3",
                phase="prepare",
                level=2,
                xp=0,
                locked=False,
                items=items,
                chosen=[],
                offers=[],
                confirmed=True,
                pieces=pieces,
                **row,
            )
            validate(dict(state, rev=0, rolls=0))
        tentative = None
        if (
            previous
            and bought is not None
            and not state
            and not unplaced
            and items == previous["items"]
            and hint["phase"] == "prepare"
        ):
            if all("身份" in i or i == "与上次持牌或扣款不符" for i in issues):
                expected = count_names(previous["pieces"]) + Counter(bought)
                tentative = assign_bench(details, expected)
        return dict(
            **row,
            items=items,
            details=details,
            unplaced=unplaced,
            issues=issues,
            state=state,
            tentative=tentative,
        )


def assign_bench(details, expected):
    """Return an unambiguous, evidence-supported permutation for review only.

    Multiple copies are indistinguishable. A missing cell, weak match or second
    possible arrangement invalidates the whole hypothesis. Never use slot order.
    """
    if len(details) != expected.total() or any(n >= 3 for n in expected.values()):
        return None
    choices = {}
    for k, d in details.items():
        if not d["clear"] or d["badge"] < 0.73:
            return None
        if d["accepted"] and (k in CELLS or d["match"] >= 0.71):
            choices[k] = [d["candidate"]]
        elif k in BENCH:
            choices[k] = [n for n, v in d["bench_scores"].items() if v >= 0.39 and expected[n]]
        else:
            return None
        if not choices[k]:
            return None
    ordered = sorted(choices, key=lambda k: len(choices[k]))
    answers = []

    def visit(path, left):
        if len(answers) > 1:
            return
        if len(path) == len(ordered):
            answers.append(path.copy())
            return
        k = ordered[len(path)]
        for name in choices[k]:
            if left[name]:
                left[name] -= 1
                path[k] = name
                visit(path, left)
                del path[k]
                left[name] += 1

    visit({}, expected.copy())
    return answers[0] if len(answers) == 1 else None
