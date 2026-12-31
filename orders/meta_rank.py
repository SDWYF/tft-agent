"""Local, source-separated lineup evidence. Does not issue any game commands."""

from __future__ import annotations

from collections import Counter, defaultdict
from copy import deepcopy
from dataclasses import dataclass
from functools import lru_cache
import json
from pathlib import Path
import sqlite3

import kb
from .engine import AUGS, BENCH, CELLS, ITEMS, UNITS
from .strategy_refs import VERSION, verified
from .meta_future import profile, snapshot, strategy, plan_shape


# Do not blend providers' rates, membership lists or placement denominators.
# Pivot has same-level transitions and explicit carries. TFTez is an independent
# endpoint comparison. Both prior scores shrink towards a neutral 50% / 4.5.
def _prior(stats):
    n = stats["sample_count"]
    delta = (stats["top4_pct"] - 50) * 0.36 + (4.5 - stats["avg_place"]) * 4
    return round(max(-6, min(6, delta * n / (n + 50000))), 2)


@dataclass(frozen=True)
class Route:
    id: str
    label: str
    style: str
    tier: str
    stats: dict
    prior: float
    board: dict
    units: frozenset
    carries: tuple
    augments: frozenset
    traits: frozenset
    items: dict
    chase: frozenset


@lru_cache(maxsize=2)
def catalog(path, stamp):
    """Materialise both sources only on DB replacement, never per frame."""
    result = {"pivot": [], "tftez": []}
    boards = defaultdict(dict)
    augments = defaultdict(set)
    db = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        meta = json.loads(db.execute("SELECT * FROM manifest").fetchone()[0])
        if meta["set"] != 19 or meta["patch"] != VERSION:
            raise ValueError("阵容库快照不匹配")
        for rid, level, data in db.execute(
            "SELECT route_id,level,payload FROM board WHERE route_id LIKE 'pivot:%'"
        ):
            boards[rid][level] = frozenset(json.loads(data)["units"])
        for rid, term, data in db.execute(
            "SELECT route_id,term,payload FROM relation WHERE kind='augment' AND route_id LIKE 'pivot:%'"
        ):
            name = json.loads(data)["name"]
            augments[rid].add(term)
            if AUGS.get(name) == 1:
                augments[rid].add(name)
        for src, row in db.execute(
            "SELECT source,payload FROM route WHERE source IN ('pivot','tftez') ORDER BY id"
        ):
            d = json.loads(row)
            if src == "tftez" and Path(path).resolve() == Path(kb.DB).resolve():
                from .route_guide import book

                d = book()[0].get(d["id"], d)
            rid = d["id"]
            units = frozenset(d["units"])
            stats = d.get("stats") or d
            keys = ("avg_place", "top4_pct", "sample_count", "win_pct")
            stats = {k: stats[k] for k in keys if k in stats}
            if not stats.get("sample_count") or not units <= UNITS.keys():
                continue
            counts = Counter(t for n in units for t in UNITS[n]["traits"])
            result[src].append(
                Route(
                    rid,
                    d["name"],
                    d["style"],
                    d["tier"],
                    stats,
                    _prior(stats),
                    boards[rid],
                    units,
                    tuple(d["carries"] or d.get("named_units", [])),
                    frozenset(augments[rid]),
                    frozenset(t for t, n in counts.items() if n >= 3),
                    d["items"],
                    frozenset(n for n, v in d["target_stars"].items() if v == 3),
                )
            )
    finally:
        db.close()
    return result


def _names(seq):
    return tuple(sorted({n for n in seq or () if isinstance(n, str) and n in UNITS}))


def _augments(s):
    rows = s.get("active_augments") or s.get("augments") or ()
    if isinstance(rows, (str, dict)):
        rows = [rows]
    return tuple(
        sorted(
            {
                a
                for row in rows
                if isinstance(
                    a := (
                        row.get("id") or row.get("name")
                        if isinstance(row, dict)
                        else row
                    ),
                    str,
                )
            }
        )
    )


def _opposition(s):
    opponents = {}
    for r in s.get("rivals") or ():
        if not isinstance(r, dict) or not r.get("id") or not (r.get("health") or 0) > 0:
            continue
        age = r.get("age_ms")
        if type(age) in (int, float) and 0 <= age <= 90000:
            opponents[r["id"]] = tuple(
                sorted(
                    t
                    for t, v in (r.get("traits") or {}).items()
                    if type(v) is int and v >= 3
                )
            )
    return tuple(sorted(opponents.values()))


def _roster(s):
    for cell, p in (s.get("roster") or {}).items():
        if cell in (s.get("blocked_cells") or ()):
            continue
        if (
            cell not in CELLS
            and cell not in BENCH
            or not isinstance(p, dict)
            or p.get("name") not in UNITS
            or type(p.get("stars")) is not int
            or not 1 <= p["stars"] <= 3
            or not p.get("confirmed", True)
        ):
            raise ValueError("持有名单待核")
        gear = tuple(sorted(i for i in p.get("gear") or () if i in ITEMS))
        yield cell in CELLS, p["name"], p["stars"], gear


def _equipment(route, sources, tray):
    # A loose item or basic component may contribute at most once per route.
    support = 0
    worn = 0
    pool = tray.copy()
    for name, builds in route.items.items():
        actual = list(sources.get(name, ()))
        for item in builds:
            if item in actual:
                worn += 1
                actual.remove(item)
            elif pool.get(item):
                support += 1
                pool[item] -= 1
            elif pool and item in ITEMS:
                recipe = ITEMS[item]["components"]
                if len(recipe) == 2:
                    a, b = recipe
                    if pool.get(a, 0) > 0 and pool.get(b, 0) > int(a == b):
                        support += 1
                        pool[a] -= 1
                        pool[b] -= 1
    return worn, support


def _rank_source(
    routes,
    level,
    roster,
    shop,
    budget,
    urgent,
    unlocked,
    tray,
    perks,
    opponents,
    emblems,
    data,
):
    from .route_guide import preference

    phase = profile(data.get("stage"), urgent)
    field = {n for live, n, _, _ in roster if live}
    owned = {n for _, n, _, _ in roster}
    stars = {n for live, n, v, _ in roster if live and v >= 2}
    visible = set(shop)
    affordable = {n for n in visible - owned if UNITS[n]["cost"] <= budget}
    access = owned | visible | set(unlocked)
    equipped = {n: g for live, n, _, g in roster if live and g}
    # Expensive, upgraded, or equipped pieces are costlier to replace. A failed
    # transition can eliminate a low-HP player before the target board exists.
    lost = defaultdict(float)
    for live, n, v, g in roster:
        if live:
            lost[n] += 0.55 + 0.4 * UNITS[n]["cost"] + 1.2 * (v - 1) + 0.5 * len(g)
    rows = []
    for route in routes:
        board = route.board.get(level) if route.board else route.units
        if not board and level < 4 and route.board:
            board = frozenset()
        elif not board:
            continue
        shared = board & owned
        if phase["stage"] >= 4 and len(shared) < 2:
            continue
        core = route.carries
        missing = board - owned
        on_sale = missing & affordable
        pending = {
            n for n in missing.union(core) if n not in access and UNITS[n].get("unlock")
        }
        locked_core = bool(pending.intersection(core))
        bonuses = route.augments.intersection(perks)
        traffic = sum(bool(route.traits.intersection(group)) for group in opponents)
        marks = route.traits.intersection(emblems)
        worn, builds = _equipment(route, equipped, tray)
        # Require retention of a unit on either the transition or final board.
        removed = field - board - route.units
        loss = sum(lost[n] for n in sorted(removed))
        price = sum(UNITS[n]["cost"] for n in missing)
        difficult = max(0, price - budget) if budget >= 0 else 0
        retained = len(owned.intersection(route.units))
        carry_present = any(n in owned for n in core)
        viable = not locked_core and (carry_present or len(shared) >= 3) and traffic < 2
        forecast, impact, inertia = strategy(data, route, board, phase, viable)
        if impact.get("conflicts"):
            continue
        field_score = phase["field"] * (
            5 * len(board & field)
            + 2.5 * len(shared - field)
            + 1.5 * len(board & stars)
            + 1.5 * retained
            + 4 * carry_present
            + min(3, 1.5 * len(on_sale))
            - (1.7 if urgent else 0.65) * loss
            - (0.9 if urgent else 0.25) * difficult
        )
        top_bonus = preference(route.id, phase["stage"], urgent)
        prior = round(phase["prior"] * route.prior + top_bonus, 3)
        future = phase["future"] * (
            forecast.get("effective_gain", forecast.get("gain")) or 0
        )
        # Reward a coherent current board only after it has reached a
        # majority. Unrelated speculative pickups cannot instantly replace a
        # deployed, upgraded lineup. Keep this separate from purchase gain.
        coverage = forecast.get("coverage")
        continuity = 0
        if coverage is not None:
            continuity = round(
                3 * max(0, 2 * coverage - 1) - min(2, 0.18 * loss) * (1 - coverage), 3
            )
        strength = (
            field_score
            + future
            + continuity
            + inertia
            + min(6, 2 * worn + builds)
            + min(3, 3 * len(bonuses))
            + (impact.get("bonus") or 0)
            + min(5, 3 * len(marks))
            - min(6, 2 * traffic)
            - 1.5 * len(pending)
            - 2 * locked_core
        )
        rows.append(
            dict(
                id=route.id,
                name=route.label,
                style=route.style,
                tier=route.tier,
                score=round(strength + prior, 3),
                prior=prior,
                raw_prior=route.prior,
                top_bonus=top_bonus,
                stats=route.stats,
                field_score=round(field_score, 3),
                continuity=continuity,
                future=forecast,
                augment=impact,
                inertia=inertia,
                held=len(shared),
                comparison_level=level if route.board and board else None,
                deployed=len(board & field),
                carry=list(core),
                missing=sorted(missing),
                on_sale=sorted(on_sale),
                pending=sorted(pending),
                perks=sorted(bonuses),
                rivals=traffic,
                emblems=sorted(marks),
                equipped=worn,
                builds=builds,
                changes=sorted(removed),
                missing_cost=price,
                owned_carry=carry_present,
                chase=sorted(route.chase.intersection(core)),
                goals={n: route.items[n] for n in core if n in route.items},
            )
        )
    rows.sort(key=lambda t: (-t["score"], t["id"]))
    if routes and routes[0].id.startswith("tftez:"):
        return rows
    result = rows[: phase["cap"] + 1]
    if result:
        # Same source, same candidates; change only the statistical prior.
        raw = min(rows, key=lambda t: (-round(t["score"] - t["prior"], 3), t["id"]))
        result[0]["without_prior"] = raw["id"]
    return result


@lru_cache(maxsize=192)
def _rank(path, stamp, *view):
    pools = catalog(path, stamp)
    (
        level,
        roster,
        shop,
        budget,
        urgent,
        unlocked,
        tray,
        perks,
        opponents,
        emblems,
        raw_state,
    ) = view
    data = json.loads(raw_state)
    return {
        src: _rank_source(
            routes,
            level,
            roster,
            shop,
            budget,
            urgent,
            unlocked,
            Counter(tray),
            perks,
            opponents,
            emblems,
            data,
        )
        for src, routes in pools.items()
    }


def shortlist(s):
    """Rank same-level guides and final boards separately. Never auto-upgrade a historical match."""
    if (
        s.get("mode") != "normal"
        or s.get("set") not in (19, "S19", "19")
        or s.get("own_board") is False
        or s.get("stale")
        or s.get("health") == 0
        or s.get("pending_merge")
        or s.get("phase") not in ("combat", "prepare", "choice")
        or type(s.get("level")) is not int
        or not 1 <= s["level"] <= 10
    ):
        return {}
    if s.get("patch") and not verified(s):
        return dict(status="mismatch")
    try:
        roster = tuple(sorted(_roster(s)))
        if (
            len({p[1] for p in roster}) < 3
            and profile(s.get("stage"), False)["stage"] >= 4
        ):
            return dict(status="weak")
        hp = s.get("health")
        loss = s.get("recent_loss") or 0
        age = s.get("loss_age_ms")
        if type(age) not in (int, float) or not 0 <= age <= 45000:
            loss = 0
        urgent = (
            type(hp) is int
            and 0 < hp <= max(24, 2 * loss)
            or bool(s.get("at_risk_of_repeat_loss"))
        )
        gold = s.get("gold")
        budget = max(0, gold - (s.get("reserve") or 0)) if type(gold) is int else -1
        tray = tuple(sorted(i for i in s.get("items") or () if i in ITEMS))
        marks = {
            i[:-2]
            for i in list(tray) + [item for _, _, _, gear in roster for item in gear]
            if i.endswith("纹章")
        }
        if isinstance(s.get("emblems"), dict):
            marks.update(
                t.removesuffix("纹章")
                for t, n in s["emblems"].items()
                if type(n) is int and n > 0
            )
        elif isinstance(s.get("emblems"), (list, tuple)):
            marks.update(
                x.removesuffix("纹章") for x in s["emblems"] if isinstance(x, str)
            )
        view = _rank(
            str(kb.DB),
            kb.DB.stat().st_mtime_ns,
            s["level"],
            roster,
            _names(s.get("shop")),
            budget,
            urgent,
            _names(s.get("unlocked")),
            tray,
            _augments(s),
            _opposition(s),
            tuple(sorted(marks)),
            snapshot(s),
        )
    except (sqlite3.Error, OSError, LookupError, ValueError, TypeError):
        return dict(status="unavailable")
    selection = plan_shape(s, view, urgent)
    from .route_guide import book, hot

    popular = []
    for v in view["tftez"]:
        if v["id"] not in hot():
            continue
        ref = book()[0][v["id"]]
        popular.append(
            dict(
                id=v["id"],
                name=v["name"],
                rank=hot()[v["id"]][0],
                style=v["style"],
                score=v["score"],
                carry=v["carry"],
                goals=ref["items"],
                held=v["held"],
                rivals=v["rivals"],
                perks=v["perks"],
                stats=v["stats"],
            )
        )
        if len(popular) >= 3:
            break
    candidates = view["pivot"]
    row = candidates[0] if candidates else None
    status = "historical" if not verified(s) else "weak"
    if (
        verified(s)
        and row
        and selection["stage"] >= 3
        and selection["candidate_count"] == 1
        and row["held"] >= max(3, (s["level"] + 1) // 2)
        and (row["owned_carry"] or set(row["carry"]).intersection(row["on_sale"]))
        # A weak historical result needs a second concrete reason to adopt.
        and (
            row["prior"] >= -1 or row["perks"] or row["emblems"] or row["equipped"] >= 2
        )
        and row["score"] > 0
        and s.get("own_board") is True
        and type(hp) is int
        and hp > 0
        and budget >= 0
        and s.get("stage")
        and not (s.get("pending_changes") or s.get("blocked_view") or s.get("occluded"))
        and (not urgent or not row["changes"])
        and (len(candidates) < 2 or row["score"] - candidates[1]["score"] >= 1.5)
    ):
        status = "supported"
    return dict(
        status=status,
        patch=VERSION,
        urgent=urgent,
        **deepcopy(selection),
        popular=deepcopy(popular),
        tftez=deepcopy(view["tftez"][:1]),
    )
