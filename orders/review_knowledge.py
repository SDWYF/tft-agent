"""Static S19 evidence for closed-game review. No network or change to the knowledge base."""

from collections import defaultdict, Counter
from contextlib import closing
from functools import lru_cache
import json
from pathlib import Path
import sqlite3

import kb
import tft
from .choice_ahead import (
    BASIC,
    GRADE_S19,
    GRADE_SOURCE,
    REGULAR,
    _clean,
    _primary_positions,
)
from .engine import ITEMS, CELLS, UNITS
from .route_guide import guide, book
from .strategy_refs import VERSION


@lru_cache(maxsize=2)
def _index(path, modified):
    entities, names, links = {}, defaultdict(list), defaultdict(list)
    with closing(
        sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        for uid, name, payload in db.execute(
            "SELECT id,name,payload FROM entity WHERE kind='augments'"
        ):
            entities[uid] = json.loads(payload)
            names[tft.norm(name)].append(uid)
        for uid, rid, title, source, url, raw in db.execute(
            """SELECT l.term,r.id,r.name,r.source,r.url,l.payload FROM relation l
               JOIN route r ON r.id=l.route_id WHERE l.kind='augment' ORDER BY l.term,r.id"""
        ):
            links[uid].append(
                dict(
                    route=rid,
                    name=title,
                    source=source,
                    url=url,
                    focus=bool(json.loads(raw).get("focus")),
                )
            )
    return entities, dict(names), dict(links)


def index():
    path = Path(kb.DB)
    return _index(str(path), path.stat().st_mtime_ns)


@lru_cache(maxsize=4)
def _snapshot(path, modified):
    with closing(
        sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        names = dict(
            db.execute(
                "select uid,name from ez_entity where kind in ('setData.units','setData.items')"
            )
        )
        routes = {}
        for rid, rank, updated, samples, raw in db.execute(
            "select id,position,updated,samples,payload from comp_snapshot"
        ):
            if not updated.startswith(VERSION + "版本"):
                continue
            row = json.loads(raw)
            builds = {
                names.get(k): [names.get(g) for g in gs]
                for k, gs in row["builds"].items()
            }
            if all(
                n in UNITS and all(v in ITEMS for v in values)
                for n, values in builds.items()
            ):
                routes[rid] = dict(
                    items=builds,
                    source_rank=rank,
                    snapshot_date=updated,
                    samples=samples,
                    evidence_units={names.get(u) for u in row["units"]},
                )
        return routes


def route_evidence(s, rid):
    if (
        not rid
        or s.get("set") not in (19, "19", "S19")
        or s.get("patch") not in (None, "", VERSION)
    ):
        return {}
    if rid not in book()[0]:
        return {}
    local = guide(rid, s.get("level") or 1)
    path = Path(kb.DB).with_name("tft_local.sqlite")
    if path.is_file() and rid.startswith("tftez:"):
        snapshot = _snapshot(path, path.stat().st_mtime_ns).get(rid)
        if snapshot and snapshot["evidence_units"] == set(local["units"]):
            local.update(snapshot)
    return local


def rank_augments(offers, prepared, route, refreshable):
    entities, names, links = index()
    ref = (route.get("transition_reference") or {}).get("id")
    rows = []
    for i, label in enumerate(offers):
        ids = (
            [label]
            if isinstance(label, str) and label in entities
            else names.get(tft.norm(label), []) if isinstance(label, str) else []
        )
        row = dict(
            slot=i + 1,
            label=label,
            refreshable=refreshable[i] is True,
            score=None,
            local_rank=None,
            global_rank=None,
        )
        rows.append(row)
        if len(ids) != 1:
            row.update(reason="同名待消歧" if ids else "未收录", choices=list(ids))
            continue
        uid = ids[0]
        entry = entities[uid]
        name = entry["name"]
        matches = links.get(uid, [])
        exact = next((m for m in matches if m["route"] == route.get("id")), None)
        near = next((m for m in matches if m["route"] == ref), None)
        stats = prepared.get("augments", {}).get(name, {})
        if stats.get("id") != uid:
            stats = {}
        refs = kb.augment_sources(uid)
        grades = {x["grade"] for x in refs if x["grade"]}
        consensus = next(iter(grades)) if len(grades) == 1 else None
        row.update(
            id=uid,
            name=name,
            tier=entry.get("tier"),
            effect=entry.get("description"),
            links=len(matches),
            related=matches[:3],
            matched=exact or near,
            fit="直接推荐" if exact else "相似攻略" if near else "无明确关联",
            external=refs,
            grade=consensus if grades else GRADE_S19.get(name),
            conflict=len(grades) > 1,
            grade_source=GRADE_SOURCE if not grades and name in GRADE_S19 else None,
            score=stats.get("score"),
            reason=stats.get("reason", "缺少局面评分"),
            review=bool(stats.get("review")),
        )
    ranked = sorted(
        (r for r in rows if r["score"] is not None),
        key=lambda r: (
            -r["score"],
            {"S": -2, "A": -1, "C": 1, "D": 2}.get(r["grade"], 0),
            r["slot"],
        ),
    )
    for i, row in enumerate(ranked, 1):
        row["local_rank"] = i
    return rows


def equipment_needs(s, prepared, goals, priority):
    """Review a snapshot. Only the selected field copy satisfies a named build."""
    pieces, loose, warnings = _clean(s)
    warnings = list(dict.fromkeys([*prepared.get("warnings", []), *warnings]))
    stock = dict(loose)
    unverified = {
        p["name"]
        for pos, p in (s.get("roster") or {}).items()
        if pos in CELLS
        and pos not in pieces
        and isinstance(p, dict)
        and isinstance(p.get("name"), str)
    }
    holders = {
        pos: dict(
            piece,
            pos=pos,
            zone="board" if pos in CELLS else "bench",
            unit_id=piece.get("unit_id"),
            identity="unit_id" if piece.get("unit_id") is not None else "position",
        )
        for pos, piece in sorted(pieces.items())
    }
    primary = {}
    held = {}
    held_parts = defaultdict(Counter)
    for name, pos in _primary_positions(pieces, goals).items():
        holder = holders[pos]
        gear = holder["gear"]
        missing = None
        if gear is not None:
            missing = list((Counter(goals.get(name, ())) - Counter(gear)).elements())
            if gear:
                held[name] = dict(Counter(gear))
            held_parts[pos].update(g for g in gear if g in BASIC)
        primary[name] = dict(holder, missing=missing)

    rows = []
    demand = Counter()
    transfers = []
    order = dict.fromkeys([*priority, *goals])
    for name in order:
        hero = primary.get(name, {})
        pos = hero.get("pos")
        # Absent champions can have future goals. Unread gear cannot imply an empty slot.
        need = hero.get("missing", goals.get(name, ()))
        if not need or (not hero and name in unverified):
            continue
        if (
            hero
            and len(hero["gear"]) < 3
            and not any("窃贼手套" in g for g in hero["gear"])
        ):
            for src, donor in holders.items():
                if src == pos or donor["name"] != name or not donor["gear"]:
                    continue
                if any("窃贼手套" in g for g in donor["gear"]):
                    continue
                for slot, item in enumerate(donor["gear"], 1):
                    if item in need and item in REGULAR:
                        transfers.append(
                            dict(
                                name=item,
                                target=name,
                                pos=pos,
                                unit_id=hero["unit_id"],
                                src=src,
                                src_unit_id=donor["unit_id"],
                                src_zone=donor["zone"],
                                src_slot=slot,
                                requires_recheck=True,
                            )
                        )
        for item in need:
            if item not in ITEMS:
                continue
            if loose[item] > 0:
                loose[item] -= 1
                continue
            demand[item] += 1
            parts = Counter(ITEMS[item].get("components") or [])
            missing = list((parts - held_parts[pos] - loose).elements())
            score = prepared.get("items", {}).get(item, {}).get("score")
            rows.append(
                dict(
                    name=item,
                    target=name,
                    pos=pos,
                    unit_id=hero.get("unit_id"),
                    identity=hero.get("identity", "future"),
                    missing=missing,
                    ready=bool(parts) and not missing,
                    role="主力" if name in priority else "补位",
                    score=score,
                )
            )
    # Reserve components for an immediately possible craft exactly once.
    rows.sort(
        key=lambda r: (
            r["target"] not in priority,
            not r["ready"],
            len(r["missing"]),
            -float(r["score"] or 0),
        )
    )
    for row in rows:
        recipe = Counter(ITEMS[row["name"]].get("components") or [])
        worn = held_parts[row["pos"]]
        use = recipe - worn
        row["missing"] = list((use - loose).elements())
        row["ready"] = bool(recipe) and not row["missing"]
        row["use"] = list(use.elements()) if row["ready"] else []
        row["use_held"] = list((recipe & worn).elements()) if row["ready"] else []
        if row["ready"]:
            loose -= use
            worn -= recipe
    top = list(
        dict.fromkeys(
            [x["name"] for x in rows if not x["ready"] and x["name"] in REGULAR]
            + [
                x["name"]
                for x in prepared.get("top_items", [])
                if x["name"] not in demand
                and x["name"] not in goals.get(x["target"], ())
            ]
        )
    )
    return dict(
        targets=rows,
        available_parts=list(loose.elements()),
        priority=top[:10],
        held=held,
        holders=holders,
        primary=primary,
        transfer_candidates=transfers,
        loose=stock,
        unknown=bool(warnings),
        warnings=warnings,
    )
