"""Season-scoped, local-only match reads. Run --refresh separately between matches."""

import json
import sqlite3
import argparse
from functools import lru_cache
from datetime import datetime
from pathlib import Path
import kb
from .engine import UNITS
from .strategy_refs import VERSION, verified

POOL = Path(kb.DB).with_name("live_pool.json")


def refresh(folder=None):
    from data.meta import collect

    if folder is None:
        folder = Path("work") / "meta" / datetime.now().strftime("%Y%m%d_%H%M%S")
        collect.save(folder)
    collect.read(folder)
    d = json.loads((folder / "comps.json").read_text(encoding="utf-8"))
    rows = sorted(
        (r for r in d["comps"] if r["source"] == "tftez"),
        key=lambda r: r["source_order"],
    )
    if (
        d["patch"] != VERSION
        or d["set"] != 19
        or len(rows) < 20
        or len({r["id"] for r in rows}) != len(rows)
        or any(
            not r["units"]
            or set(r["units"]) - UNITS.keys()
            or not r["sample_count"]
            or r["source_order"] != i
            for i, r in enumerate(rows, 1)
        )
    ):
        raise ValueError("版本、名单、样本或顺序不匹配，保留上次可用的本地版本")
    boards = json.loads((folder / "boards.json").read_text(encoding="utf-8"))
    if boards.get("patch") != VERSION:
        raise ValueError("站位版本不同")
    for r in rows:
        refs = {}
        for board in boards["boards"]:
            if not set(r.get("named_units") or ()) & set(board["units"]):
                continue
            a, b = set(r["units"]), set(board["units"])
            overlap = len(a & b) / len(a | b)
            if overlap < 0.65:
                continue
            lv = str(board["population"])
            if lv in refs and refs[lv]["overlap"] >= overlap:
                continue
            refs[lv] = dict(
                url=board["url"],
                name=board["name"],
                overlap=round(overlap, 3),
                positions={
                    p["unit"]: f"r{p['row']}c{p['column']}"
                    for p in board["positions"]
                    if p["unit"] in a
                },
            )
        r["formation_refs"] = refs
    payload = dict(
        patch=VERSION,
        source=d["sources"][0],
        saved=datetime.fromtimestamp((folder / "comps.json").stat().st_mtime)
        .astimezone()
        .isoformat(),
        rows=rows,
    )
    tmp = POOL.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    tmp.replace(POOL)
    book.cache_clear()
    hot.cache_clear()
    from .level_book import _cached

    _cached.cache_clear()


@lru_cache(maxsize=1)
def book():
    with sqlite3.connect(Path(kb.DB).resolve().as_uri() + "?mode=ro", uri=True) as db:
        rows = {
            rid: json.loads(p)
            for rid, p in db.execute(
                "select id,payload from route where source in ('tftez','pivot')"
            )
        }
        for rid, lv, p in db.execute(
            "select route_id,level,payload from board where route_id like 'pivot:%'"
        ):
            rows[rid].setdefault("boards", {})[lv] = json.loads(p)
        for rid, term, p in db.execute(
            "select route_id,term,payload from relation where kind='augment' and route_id like 'pivot:%'"
        ):
            rows[rid].setdefault("hexes", []).append(dict(id=term, **json.loads(p)))
    db.close()
    saved = None
    try:
        fresh = json.loads(POOL.read_text(encoding="utf-8"))
        if fresh["patch"] == VERSION and len(fresh["rows"]) >= 20:
            new = {
                r["id"]: r
                for r in fresh["rows"]
                if r["source"] == "tftez"
                and r["units"]
                and set(r["units"]) <= UNITS.keys()
            }
            if len(new) == len(fresh["rows"]):
                saved = dict(date=fresh["source"]["date"], saved=fresh["saved"])
                rows = {
                    **{k: r for k, r in rows.items() if r["source"] == "pivot"},
                    **new,
                }
    except (ValueError, KeyError, OSError, TypeError):
        pass
    return rows, saved


def affinity(r, other):
    a, b = set(r["units"]), set(other["units"])
    if not set(r.get("carries") or r.get("named_units") or []) & set(
        other.get("carries") or other.get("named_units") or []
    ):
        return 0
    return len(a & b) / max(len(a | b), 1)


@lru_cache(maxsize=1)
def hot():
    rows, _ = book()
    pool = sorted(
        (r for r in rows.values() if r["source"] == "tftez"),
        key=lambda r: r["source_order"],
    )[:20]
    ranks = {r["id"]: (r["source_order"], 1.0) for r in pool}
    for r in rows.values():
        if r["source"] != "pivot":
            continue
        hit = max(pool, key=lambda t: affinity(r, t), default=None)
        if hit and affinity(r, hit) >= 0.55:
            ranks[r["id"]] = (hit["source_order"], round(affinity(r, hit), 2))
    return ranks


def preference(rid, stage, urgent):
    try:
        rank, fit = hot()[rid]
    except (KeyError, OSError, sqlite3.Error, ValueError):
        return 0
    return round(
        (8 - 0.27 * (rank - 1))
        * fit
        * (0.25 if urgent else 1 if stage <= 2 else 0.72 if stage == 3 else 0.35),
        3,
    )


@lru_cache(maxsize=1)
def academy():
    with sqlite3.connect(Path(kb.DB).resolve().as_uri() + "?mode=ro", uri=True) as db:
        guides = {
            rid: json.loads(p)
            for rid, p in db.execute(
                "select id,payload from route where source='academy'"
            )
        }
        for rid, term, p in db.execute(
            "select route_id,term,payload from relation where kind='augment' and route_id like 'academy:%'"
        ):
            guides[rid].setdefault("hexes", []).append(dict(id=term, **json.loads(p)))
    db.close()
    return guides


def guide(rid, lv):
    from .macro_plan import style_level, itinerary

    rows, saved = book()
    r = rows[rid]
    source = r["source"]
    carry = r.get("carries") or r.get("named_units") or []
    chase = [n for n, v in r.get("target_stars", {}).items() if v == 3]
    style = style_level(r["style"], chase)
    similar = None
    base = r
    if source == "tftez":
        other = max(
            (v for v in rows.values() if v["source"] == "pivot"),
            key=lambda v: affinity(r, v),
            default=None,
        )
        if (
            other
            and affinity(r, other) >= 0.55
            and style
            == style_level(
                other["style"],
                [n for n, v in other.get("target_stars", {}).items() if v == 3],
            )
        ):
            base = other
            similar = dict(
                id=base["id"],
                name=base["name"],
                url=base["url"],
                overlap=round(affinity(r, base), 2),
            )
    if base is r and not r.get("hexes"):
        alternatives = [
            v for v in academy().values() if style_level(v.get("style")) == style
        ]
        alt = max(alternatives, key=lambda v: affinity(r, v), default=None)
        if alt and affinity(r, alt) >= 0.55:
            base = alt
            similar = dict(
                id=base["id"],
                name=base["name"],
                url=base["url"],
                overlap=round(affinity(r, base), 2),
            )
    boards = base.get("boards", {})
    board = boards.get(lv) or {}
    positions = {
        n: k
        for n, k in board.get("positions", {}).items()
        if not similar or n in r["units"]
    }
    placement = (r.get("formation_refs") or {}).get(str(lv)) if not positions else None
    if placement:
        positions = placement["positions"]
    from .level_book import get_level

    template = get_level(rid, lv)
    stats = r.get("stats") or r
    return dict(
        id=rid,
        source=source,
        url=r["url"],
        patch=VERSION,
        updated=saved if source == "tftez" else None,
        name=r["name"],
        units=r["units"],
        tier=r["tier"],
        carries=carry,
        items=r["items"],
        order=r.get("order", []),
        target_stars=r.get("target_stars", {}),
        chase=chase,
        profile=style,
        style=r["style"],
        stats={
            k: stats.get(k)
            for k in ("avg_place", "top4_pct", "play_rate_pct", "sample_count")
        },
        milestones=itinerary(style) if style else [],
        level=lv,
        positions=template.get("positions", positions),
        level_plan=template,
        placement_reference=placement,
        boards=boards,
        openers=base.get("openers") or base.get("early_units", []),
        carousel=base.get("carousel", []),
        augments=base.get("hexes", []),
        transition_reference=similar,
        keep=list(dict.fromkeys(carry + chase + board.get("units", []) + r["units"])),
        release="先留主力和追三星目标，散搭低费只留羁绊所需，保护带装、对子、转职与高费卡",
    )


class RouteDesk:
    def __init__(self):
        self.lock = None
        self.last = None
        self.last_id = None

    def update(self, s, info):
        from .route_windows import actionable_guide, windows

        s.pop("unlock_windows", None)
        if not (
            s.get("normal_coordination")
            and s.get("mode") == "normal"
            and s.get("set") in (19, "19", "S19")
            and s.get("own_board")
            and not s.get("stale")
            and s.get("health") != 0
        ):
            return
        try:
            rows, stamp = book()
        except (OSError, ValueError, sqlite3.Error, KeyError):
            return
        if s.get("patch") and not verified(s):
            self.lock = None
            info["guide_status"] = "版本不同，暂停推荐"
            return
        meta = info.get("meta") or {}
        choices = meta.get("popular") or []
        if choices:
            info["popular"] = []
            for candidate in choices:
                route = rows.get(candidate.get("id")) or {}
                checks = windows(s, route.get("units", ()))
                if not any(row["expired"] for row in checks):
                    info["popular"].append(
                        dict(candidate, unlock_windows=checks) if checks else candidate
                    )
            choices = info["popular"]
        if choices and verified(s):
            s["popular_carries"] = list(
                dict.fromkeys(n for row in choices for n in row["carry"])
            )
        explicit = s.get("confirmed_route")
        if explicit is False:
            self.lock = None
        elif explicit:
            if not isinstance(explicit, str) or explicit not in rows:
                self.lock = None
                info["guide_status"] = "指定编号不在阵容库"
                return
            self.lock = explicit
        elif s.get("route_id") in rows and not meta.get("adopted"):
            self.lock = s["route_id"]
        elif (
            verified(s)
            and meta.get("adopted") in rows
            and not self.lock
            and (meta.get("stage") or 0) >= 4
        ):
            self.lock = meta["adopted"]
        if not self.lock:
            return
        from .level_book import allowed, current_goals

        if not allowed(self.lock, s):
            info["guide_status"] = "缺少对应英雄强化，暂停该路线"
            return
        lv = s.get("level")
        key = (self.lock, lv)
        if self.last_id != key:
            self.last = guide(*key)
            self.last_id = key
        g = actionable_guide(s, self.last)
        if s.get("unlock_windows"):
            info["unlock_windows"] = s["unlock_windows"]
        info["guide"] = g
        info["guide_status"] = "已锁定" if verified(s) else "主控指定，版本待核"
        info["target"] = g["units"]
        if not verified(s) and not explicit:
            return
        s["route_id"] = self.lock
        s["guide_positions"] = g["positions"]
        s["guide_augments"] = [v["name"] for v in g["augments"]]
        s["guide_keep"] = g["keep"]
        s["guide_units"] = g["units"]
        s["guide_carries"] = g["carries"]
        s["guide_chase"] = g["chase"]
        stage = g.get("level_plan", {})
        goals = current_goals(stage, g["items"], s.get("roster") or {})
        # Auto-generated gear from last level must not overwrite an incoming hand-off.
        prior = s.get("plan") or {}
        override = (
            {}
            if prior == (s.get("_lineup_auto") or {}).get("plan")
            else prior.get("gear") or {}
        )
        s["item_goals"] = {**goals, **override}
        s["lineup_focus"] = list(
            dict.fromkeys(g["carries"] + g["chase"] + list(g["items"]))
        )
        info["focus"] = s["lineup_focus"]
        # An explicit lock supersedes inferred cores from the previous frame.
        s["plan"] = dict(
            s.get("plan") or {},
            core=list(s["lineup_focus"]),
            gear=s["item_goals"],
            reroll=bool(g["chase"]),
            target_level=g["profile"] or 8,
        )
        s.setdefault("_lineup_auto", {}).update(
            plan=s["plan"], lineup_focus=s["lineup_focus"]
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--from-cache", type=Path)
    args = parser.parse_args()
    if args.refresh or args.from_cache:
        refresh(args.from_cache)
    print(len(book()[0]), book()[1])
