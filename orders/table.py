"""Conservative fusion of the calibrated S19 readers for local VODs.

Only pixels, an explicitly selected arena profile and the last accepted state
reach the visual gate. No video time, evaluation labels or upcoming shops.
"""

from __future__ import annotations

from collections import Counter

import cv2

from vision.frames import DIR, get, load

from .alignment import Aligner
from .board_vision import Eyes, bench_strip, layout, ncc, purchase_delta
from .engine import BENCH, CELLS, UNITS, shop_ok, validate
from .gear_reader import GearReader
from .hd_pieces import Refined480Reader
from .hud_reader import HudReader
from .video_stream import gray

REGIONS = (
    (115, 71),
    (150, 177),
    (625, 155),
    (633, 243),
    (102, 296),
    (570, 79),
    (40, 400),
    (684, 395),
)
PROFILES = {"green": "p9868", "pink": "p6875"}


def landmarks(f):
    g = gray(f)
    return [g[y : y + 48, x : x + 52].copy() for x, y in REGIONS]


class Arena:
    def __init__(self):
        self.fixed = {
            name: landmarks(load(DIR / "frames" / (key + ".png"))) for name, key in PROFILES.items()
        }

    def read(self, f, profile):
        # A different board or a scene cut must never borrow this player's state.
        # Matching art alone cannot identify two players using the same arena.
        values = [ncc(a, b) for a, b in zip(self.fixed[profile], landmarks(f), strict=True)]
        votes = sum(v >= 0.63 for v in values)
        return dict(
            profile=profile,
            match=votes >= 5 and sum(v >= 0.62 for v in values[:5]) >= 3,
            votes=votes,
            correlations=[round(v, 3) for v in values],
        )


def contextual_name(k, d, bars, previous, econ):
    if d["name"] is not None:
        return d["name"], "appearance"
    if not previous or d["crowded"]:
        return None, "unknown"
    a = previous["pieces"]
    add = bars - a.keys()
    gone = a.keys() - bars
    buys = purchase_delta(previous, econ)
    name = d["candidate"]
    agree = None
    if not gone and add == {k} and k in BENCH and buys == [name]:
        agree = "purchase"
    elif buys == [] and len(gone) == 1 and add == {k} and a[next(iter(gone))]["name"] == name:
        agree = "move"
    elif k in a and a[k]["name"] == name:
        agree = "continuity"
    if agree and d["score"] >= 0.44 and d["lead"] >= 0.10:
        return name, agree
    return None, "unknown"


def check_supply(pieces, record, econ):
    # This complements silhouette evidence. In particular, swapping two bench
    # cards cannot manufacture a third copy of an already fielded champion.
    if any(n >= 3 for n in Counter((p["name"], p["stars"]) for p in pieces.values()).values()):
        return False
    if record:
        purchased = purchase_delta(record, econ)
        if purchased is not None and purchased:
            before = Counter()
            after = Counter()
            for source, bag in ((record["pieces"], before), (pieces, after)):
                for p in source.values():
                    bag[p["name"]] += 3 ** (p["stars"] - 1)
            if before + Counter(purchased) != after:
                return False
    return True


class TableReader:
    def __init__(self, *, native_parts=None):
        self.aligner = Aligner()
        self.arena = Arena()
        self.hud = HudReader()
        self.faces = Refined480Reader()
        self.hd_faces = None
        if native_parts:
            from .hd_pieces import HDPieceReader

            self.hd_faces = HDPieceReader(parts=native_parts)
        self.gear = GearReader()
        self.eyes = Eyes()
        # Confirmed by the displayed choices and the emblem left on the arena.
        self.augments = {
            name: next(get(c, [t]))[2][102:116, 219:234].copy()
            for name, c, t in (("新纪元", "B", 2226), ("活体锻炉", "E", 1224))
        }
        self.empty = {"green": [], "pink": []}
        for key, c, t in (("green", "B", 2133), ("pink", "E", 1604), ("pink", "E", 1114.3)):
            f = gray(next(get(c, [t]))[2])
            self.empty[key].append(
                {k: bench_strip(f, k).copy() for k in BENCH if not (k == "b1" and t == 1114.3)}
            )

    def locate(self, raw, profile=None):
        f, meta = self.aligner.align(raw)
        if f is None:
            return (
                None,
                None,
                dict(
                    alignment=meta,
                    view=dict(match=False, votes=0),
                    hud=dict(phase="unknown", round=None),
                ),
            )
        if profile is None:
            profile = max(PROFILES, key=lambda name: self.arena.read(f, name)["votes"])
        original = raw
        if meta.get("crop"):
            x, y, u, v = meta["bounds"]
            original = raw[y:v, x:u]
        hd = (
            original
            if self.hd_faces is not None
            and original.shape == (1080, 1920, 3)
            and (meta.get("native") or meta.get("crop"))
            else None
        )
        return f, hd, dict(alignment=meta, **self.probe(f, profile, hd=hd))

    def probe(self, f, profile, hd=None):
        f = layout(f)
        view = self.arena.read(f, profile)
        hud = self.hud.read(f) if hd is None else self.hud.read_hd(hd)
        return dict(view=view, hud=hud)

    def read(self, f, probe, previous=None, *, chosen=None, hd=None):
        f = layout(f)
        hud = probe["hud"]
        view = probe["view"]
        if not view["match"] or hud["phase"] != "prepare":
            return dict(issues=["视角或阶段未确认"], candidate=None)
        if previous and previous["round"] != hud["round"]:
            previous = None
        g = gray(f)
        econ = self.eyes.economy(f, g)
        if hd is not None and self.hd_faces is None:
            raise ValueError("高清回放需要加载高清棋子模板")
        names = self.faces.read(f) if hd is None else self.hd_faces.read(hd)
        gear = self.gear.read(f)
        issues = []
        if any(hud.get(key) is None for key in ("round", "level", "xp", "count", "locked")):
            issues.append("回合或经济面板不全")
        if not shop_ok(econ["shop"]) or econ["gold"] is None:
            issues.append("商店或金币不明")
        if set(names) != set(gear["pieces"]) or gear["unplaced"]:
            issues.append("血条离格或重叠")
        if len(names.keys() & set(CELLS)) != hud["count"]:
            issues.append("场上人数不符")
        if gear["items"] is None:
            issues.append("道具栏未读全")
        units = {}
        detail = {}
        for k, d in names.items():
            name, source = contextual_name(k, d, set(names), previous, econ)
            q = gear["pieces"].get(k, {})
            stars, worn = q.get("stars"), q.get("gear")
            detail[k] = dict(
                name=name,
                via=source,
                best=d["candidate"],
                score=d["score"],
                lead=d["lead"],
                stars=stars,
                gear=worn,
                gear_status=q.get("gear_status"),
            )
            if name is None:
                issues.append(k + "身份未知")
            if stars is None:
                issues.append(k + "星级未知")
            if worn is None:
                issues.append(k + "装备未知")
            if name in UNITS and stars and worn is not None:
                units[k] = dict(name=name, stars=stars, gear=worn)
        for k in BENCH:
            if k in names:
                continue
            tile = bench_strip(g, k)
            delta = min(
                cv2.absdiff(tile, s[k]).mean() for s in self.empty[view["profile"]] if k in s
            )
            sharp = cv2.Laplacian(tile, cv2.CV_16S).std()
            if delta > 16 or sharp > 46:
                issues.append(k + "空位不明")
        if len(units) == len(names) and not check_supply(units, previous, econ):
            issues.append("张数待核对")
        emblem = {}
        if str(hud["round"]).startswith("2-"):
            emblem = {
                name: round(ncc(f[100:118, 217:236], tile), 4)
                for name, tile in self.augments.items()
            }
            name, other = sorted(emblem, key=emblem.get, reverse=True)
            observed = (
                [name] if emblem[name] > 0.91 and emblem[name] - emblem[other] > 0.2 else None
            )
            if chosen is not None and chosen != observed:
                issues.append("强化图标与历史冲突")
            chosen = observed
        if not str(hud["round"]).startswith("1-") and chosen is None:
            issues.append("强化历史未核对")
        candidate = None
        if not issues:
            candidate = dict(
                game="TFT",
                set=19,
                mode="Standard19",
                phase="prepare",
                **{k: hud[k] for k in ("round", "level", "xp", "locked")},
                **econ,
                pieces=units,
                items=gear["items"],
                offers=[],
                chosen=list(chosen or []),
                confirmed=False,
            )
            try:
                validate(dict(candidate, rev=0, rolls=0))
            except ValueError as exc:
                candidate = None
                issues.append(str(exc))
        return dict(
            issues=issues,
            candidate=candidate,
            details=detail,
            items=gear["items"],
            emblem=emblem,
            **econ,
        )
