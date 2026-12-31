"""Read-only 852x480 S19 badge, equipped icon and tray reader.

No time or source identifier enters read(). All templates below are cropped from
fixed reviewed local frames. Unknown and empty are distinct, also for inventories.
"""

from __future__ import annotations

from functools import lru_cache

import cv2
import numpy as np

from vision.frames import DIR, SOURCES, get, load

from .board_vision import detect
from .engine import ITEMS

# (reviewed frame, cell, observed stars). Silver diamonds use the larger badge.
BADGES = [
    ("p6875", "r4c1", 1),
    ("p6875", "b1", 1),
    ("p6875", "b3", 1),
    ("p9868", "r4c1", 1),
    ("p5264", "b1", 1),
    ("p9137", "r1c5", 2),
    ("p3474", "r1c2", 2),
    ("p3474", "r1c4", 2),
    ("p9137", "r4c7", 2),
]
# Slots start at one. Include the symbols below slot 3, where the earlier
# reference stopped. Inventory order and duplicates are retained.
TRAY = [
    ("p6875", 1, "装备拆卸器"),
    ("p4429", 1, "装备拆卸器"),
    ("p9137", 2, "装备拆卸器"),
    ("p2242", 2, "负极斗篷"),
    ("p2242", 3, "无用大棒"),
    ("p3457", 2, "夜之锋刃"),
    ("p3457", 3, "巨人腰带"),
    ("p3989", 2, "女神之泪"),
    ("p4429", 2, "装备重铸器"),
    ("p4429", 3, "拳套"),
    ("p5120", 3, "暴风大剑"),
    ("p5120", 4, "反曲之弓"),
    ("p5120", 5, "锁子甲"),
    ("p9137", 1, "锁子甲"),
    ("p8742", 2, "无尽之刃"),
]
# Strongly textured tiny occupied regions that cannot be named from the tray
# library alone. None means positively observed equipment with unverified names.
WORN = [
    ("p5120", "r2c7", ["金币收集者"]),
    ("p5264", "r1c4", None),
    ("p5264", "r3c2", ["无尽之刃"]),
    ("p2108", "r4c7", None),
    ("p2108", "r4c6", None),
    ("p3474", "r1c4", None),
    ("p3474", "r1c5", None),
    ("p3474", "r4c6", None),
    ("p3474", "r4c7", None),
    ("p3457", "r4c7", None),
    ("p3989", "r3c3", None),
    ("p4429", "r1c4", None),
    ("p4429", "r4c1", None),
    ("p4790", "r1c5", None),
    ("p4790", "r4c7", None),
]
# A dark model can overlap the first icon position when nothing is equipped.
BARE = [
    ("p9137", "r1c4"),
    ("p9137", "r4c7"),
    ("p5120", "r1c5"),
    ("p6875", "b1"),
    ("p6875", "r4c1"),
    ("p6875", "b5"),
    ("p6875", "r4c2"),
    ("p5120", "r1c4"),
    ("p5120", "r1c6"),
]


def score(a, b):
    return float(cv2.matchTemplate(a, b, cv2.TM_CCOEFF_NORMED).max())


def crop(frame, i, pad=0):
    y = 118 + 24 * (i - 1)
    return frame[y - pad : y + 16 + pad, 6 - pad : 22 + pad]


def badge(frame, x, y):
    return frame[y - 3 : y + 6, x - 22 : x - 14].copy()


def first(frame, x, y):
    return frame[y + 5 : y + 15, x - 18 : x - 8].copy()


def choices(data):
    results = {}
    for n, v in data:
        results[n] = max(results.get(n, 0.0), round(v, 4))
    a, b = sorted(results, key=results.get, reverse=True)[:2]
    return a, results[a], round(results[a] - results[b], 4)


class GearReader:
    def __init__(self):
        @lru_cache(None)
        def source(q):
            f = load(DIR / "frames" / (q + ".png"))
            return f, detect(f)[0]

        def tile(q, k, fn):
            f, loc = source(q)
            return fn(f, *loc[k])

        self.badges = [(s, tile(q, k, badge)) for q, k, s in BADGES]
        self.tray = [(name, crop(source(q)[0], i).copy()) for q, i, name in TRAY]
        self.worn = [(names, tile(q, k, first)) for q, k, names in WORN]
        self.empty = [tile(q, k, first) for q, k in BARE]
        # The original source has a matching triple badge and a three-star
        # selected-unit panel at this point. No label comes from runtime timing.
        self.gold = None
        if (DIR / "sources" / (SOURCES["A"] + ".mp4")).exists():
            source_gold = next(get("A", [2954.5]))[2]
            self.gold = source_gold[128:139, 430:443].copy()
        for c, t, names in [
            ("B", 2136.8, ["b1"]),
            ("A", 1874.8, ["b1"]),
            ("E", 1599.5, ["r1c5", "r1c6"]),
            ("E", 1603, ["r1c5"]),
            ("B", 2311.5, ["r4c7"]),
            ("B", 2180, ["b9"]),
            ("B", 2181.5, ["b9"]),
        ]:
            if not (DIR / "sources" / (SOURCES[c] + ".mp4")).exists():
                continue
            example = next(get(c, [t]))[2]
            loc = detect(example)[0]
            self.empty.extend(first(example, *loc[k]) for k in names if k in loc)
        if (DIR / "sources" / (SOURCES["A"] + ".mp4")).exists():
            example = next(get("A", [3070]))[2]
            loc = detect(example)[0]
            self.worn.extend(
                (None, first(example, *loc[k])) for k in ("r1c4", "r4c1", "r4c2") if k in loc
            )
        if not all(n in ITEMS for n, _ in self.tray) or not all(
            n in ITEMS for names, _ in self.worn for n in names or []
        ):
            raise ValueError("道具不在本地赛季表")
        source.cache_clear()

    def inventory(self, f):
        slots = []
        items = []
        missing = False
        complete = True
        for i in range(1, 11):
            tile = crop(f, i)
            y = 118 + 24 * (i - 1)
            if tile.mean() < 6 and 0 < tile.max() < 55 and f[y - 2 : y + 18, 3:5].max() > 16:
                missing = True
                continue
            name, best, lead = choices((n, score(crop(f, i, 2), r)) for n, r in self.tray)
            accepted = not missing and best >= 0.76 and lead >= 0.12
            slots.append(dict(slot=i, name=name if accepted else None, score=best, lead=lead))
            if accepted:
                items.append(name)
            else:
                complete = False
        return (items if complete else None), slots

    def equipment(self, f, x, y):
        # Worn icons are *below* the green strip, with the first on the left.
        # Never assign an empty set just because the region above the bar is clear.
        region = f[y + 3 : y + 18, x - 21 : x - 5]
        icon = first(f, x, y)
        gray = cv2.cvtColor(icon, cv2.COLOR_BGR2GRAY)
        if gray.max() < 35 or gray.std() < 1:
            return None, "unknown", None
        i, s = max(
            ((i, score(region, r)) for i, (_, r) in enumerate(self.worn)), key=lambda p: p[1]
        )
        bare = max(score(region, r) for r in self.empty)
        if s >= 0.78 and s - bare > 0.10:
            names = self.worn[i][0]
            # Validate the remaining slots before accepting the one-item loadout.
            if (
                names
                and (cv2.cvtColor(f[y + 5 : y + 15, x - 6 : x + 4], cv2.COLOR_BGR2GRAY) < 70).mean()
                > 0.20
            ):
                names = None
            return names, "occupied", round(s, 4)
        if bare >= 0.79 and bare - s > 0.12:
            return [], "empty_match", round(bare, 4)
        # Flat background or very few dark pixels in the icon region. Reject vivid,
        # irregular or masked patches instead of backfilling an item from the shop.
        if (gray < 70).mean() <= 0.19 or (gray.std() < 22 and gray.mean() > 45):
            return [], "empty_background", None
        return None, "unknown", None

    def read(self, frame):
        if (
            not isinstance(frame, np.ndarray)
            or frame.shape != (480, 852, 3)
            or frame.dtype != np.uint8
        ):
            raise ValueError("仅接受 852×480 BGR uint8")
        cells, off = detect(frame)
        items, slots = self.inventory(frame)
        pieces = {}
        for k, (x, y) in cells.items():
            a = frame[y - 6 : y + 9, x - 25 : x - 11]
            s, v, lead = choices((n, score(a, r)) for n, r in self.badges)
            stars = s if v >= 0.60 and lead >= 0.19 else None
            if self.gold is not None:
                gold = round(score(frame[y - 7 : y + 10, x - 29 : x - 10], self.gold), 4)
                if gold >= 0.7 and gold - v >= 0.19:
                    stars, v, lead = 3, gold, round(gold - v, 4)
                elif gold >= 0.54 and gold >= v - 0.12:
                    stars = None
            gear, status, conf = self.equipment(frame, x, y)
            pieces[k] = dict(
                stars=stars,
                gear=gear,
                badge_score=v,
                badge_lead=lead,
                gear_status=status,
                gear_score=conf,
            )
        return dict(pieces=pieces, items=items, slots=slots, unplaced=off)
