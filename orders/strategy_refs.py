"""Read-only, source-specific evidence for S19 standard replay.

The strategy layer ranks advice, never creates commands. Cache keys exclude
the countdown and the current shop, but include the database generation.
"""

from __future__ import annotations

from collections import Counter
from copy import deepcopy
from functools import lru_cache
import sqlite3
import kb
from .engine import UNITS

VERSION = "19.2b"


def verified(s):
    return (
        s.get("mode") == "normal"
        and s.get("set") in (19, "S19", "19")
        and s.get("patch") == VERSION
    )


@lru_cache(maxsize=128)
def _fit(stamp, lv, names):
    return kb.query("fit", level=lv, units=names, limit=6, db_path=kb.DB)["results"]


@lru_cache(maxsize=128)
def _query(stamp, kind, rid, lv=None):
    rows = kb.query(kind, rid, level=lv, limit=20, db_path=kb.DB)["results"]
    return [
        r
        for r in rows
        if r.get("id") == rid or (kind == "board" and r.get("route_id") == rid)
    ]


def _variant(route, boards, names, gear):
    """A Notes group may contain different lineups at the same population."""

    def key(b):
        pairs = Counter(
            (p["unit"], i) for p in b["positions"] for i in p.get("items", [])
        )
        return (
            len(names.intersection(b["units"])),
            sum((pairs & gear).values()),
            bool(b.get("primary")),
        )

    row = max(boards, key=key)
    coords = {p["unit"]: f"r{p['row']}c{p['column']}" for p in row["positions"]}
    items = {p["unit"]: p["items"] for p in row["positions"] if p.get("items")}
    roles = row.get("roles") or {}
    carries = [
        u["unit"]
        for u in roles.get("roles", [])
        if u.get("role") == "主C" and u["unit"] in coords
    ]
    local = dict(
        route, units=row["units"], url=row["url"], items=items, carries=carries
    )
    return local, dict(row, board_id=row["id"], positions=coords)


def _traits(units):
    t = Counter(a for n in set(units) if n in UNITS for a in UNITS[n]["traits"])
    return {a: c for a, c in sorted(t.items()) if c >= 3}


def rivals_for(traits, rivals):
    """A recent, living, identified opponent is evidence of overlap, not copies."""
    seen = {}
    for r in rivals or ():
        if not isinstance(r, dict) or not r.get("id") or not (r.get("health") or 0) > 0:
            continue
        age = r.get("age_ms")
        if type(age) not in (int, float) or not 0 <= age <= 90000:
            continue
        common = sorted(
            t
            for t, c in traits.items()
            if c >= 3 and (r.get("traits") or {}).get(t, 0) >= 3
        )
        if common:
            seen[r["id"]] = common
    return seen


def _route(stamp, rid):
    rows = _query(stamp, "route", rid)
    return rows[0] if len(rows) == 1 else {}


def _alternatives(stamp, rid, names, gear):
    if not rid.startswith("tftez:"):
        return []
    rows = _query(stamp, "switch", rid)
    pool = rows[0]["nearest"] if rows else []
    result = []
    for p in pool:
        keep = Counter(tuple(x) for x in p.get("same_gear", [])) & gear
        result.append(
            dict(
                id=p["id"],
                name=p["name"],
                retained=sorted(names.intersection(p["common"])),
                retained_gear=sum(keep.values()),
                need=[n for n in p["only_target"] if n not in names],
            )
        )
    result.sort(
        key=lambda p: (-p["retained_gear"], -len(p["retained"]), len(p["need"]))
    )
    return result[:2]


def _advice(s):
    level = s.get("level")
    if not verified(s):
        return {"status": "unverified", "reason": "待确认标准局赛季及补丁"}
    if type(level) is not int or level < 4 or level > 10:
        return {"status": "level", "reason": "当前人口缺少可靠同级模板"}
    held = [
        p
        for k, p in (s.get("roster") or {}).items()
        if k not in (s.get("blocked_cells") or ())
    ]
    if not held or any(
        not isinstance(p, dict)
        or not p.get("confirmed", True)
        or p.get("name") not in UNITS
        for p in held
    ):
        return {"status": "missing", "reason": "持有名单待核实"}
    names = {p["name"] for p in held}
    gear = Counter((p["name"], i) for p in held for i in p.get("gear") or ())
    if len(names) < 3:
        return {"status": "weak", "reason": "不同持牌少于三张"}
    stamp = (str(kb.DB), kb.DB.stat().st_mtime_ns)
    requested = s.get("route_id")
    active = s.get("active_augments") or s.get("augments") or ()
    if isinstance(active, (str, dict)):
        active = [active]
    perks = {v.get("name") if isinstance(v, dict) else v for v in active}
    if requested:
        c = _route(stamp, requested)
        if not c:
            return {"status": "not_found", "reason": "来源或路线编号未命中"}
        candidates = [c]
    else:
        candidates = _fit(stamp, level, tuple(sorted(names)))
    scored = []
    for hit in candidates:
        rid = hit["id"]
        if not requested and len(hit.get("shared", [])) < 3:
            continue
        route = _route(stamp, rid)
        if not route:
            continue
        b = {}
        if rid.startswith(("pivot:", "notes:")):
            boards = _query(stamp, "board", rid, level)
            if not boards:
                continue
            if rid.startswith("notes:"):
                route, b = _variant(route, boards, names, gear)
            elif len(boards) == 1:
                b = boards[0]
            else:
                continue
        units = b.get("units", route.get("units", []))
        shared = [n for n in units if n in names]
        if len(shared) < 3 or 2 * len(shared) < min(len(units), level):
            continue
        traits = _traits(route.get("units", []))
        rivals = rivals_for(traits, s.get("rivals"))
        aug = [
            q["name"]
            for q in route.get("augments") or []
            if isinstance(q, dict) and q.get("name")
        ]
        gear_matches = sum(
            (
                gear
                & Counter(
                    (n, i)
                    for n, items in (route.get("items") or {}).items()
                    for i in items
                )
            ).values()
        )
        score = (
            4 * len(shared)
            + min(3, gear_matches)
            + min(4, 2 * len(perks.intersection(aug)))
            - min(3, len(rivals))
        )
        scored.append(
            (
                score,
                dict(
                    id=rid,
                    source=route["source"],
                    name=route["name"],
                    url=route.get("url"),
                    shared=shared,
                    gear_matches=gear_matches,
                    traits=traits,
                    overlap=rivals,
                ),
                b,
                route,
                aug,
            )
        )
    if not scored:
        return {"status": "weak", "reason": "持牌与攻略重合不足"}
    scored.sort(key=lambda q: -q[0])
    _, primary, b, route, aug = scored[0]
    access = names | set(s.get("unlocked") or ()) | set(s.get("shop") or ())
    nxt = b.get("next") or {}
    required = {**b.get("check_unlock", {}), **nxt.get("check_unlock", {})}
    pending = {n: lock for n, lock in required.items() if n not in access}
    rid = primary["id"]
    carry = list(route.get("carries") or [])[:3]
    handoffs = []
    if rid.startswith("academy:"):
        for h in _query(stamp, "handoff", rid):
            n, item = h["early_holder"], h["item"]
            if gear[(n, item)] and not h["same_holder"]:
                handoffs.append(dict(holder=n, item=item, to=h["final_candidates"]))
                gear[(n, item)] -= 1
    return dict(
        primary,
        status="matched",
        level=level,
        patch=VERSION,
        board_id=b.get("board_id"),
        variant=b.get("variant"),
        carries=carry,
        items=route.get("items") or {},
        augments=aug,
        positions={n: pos for n, pos in b.get("positions", {}).items() if n in names},
        missing=[n for n in b.get("units", []) if n not in names],
        next_level=nxt.get("level"),
        next_add=[n for n in nxt.get("add", []) if n not in names],
        pending=pending,
        handoffs=handoffs[:3],
        switch=_alternatives(stamp, rid, names, gear),
        alternatives=[r[1] for r in scored[1:3]],
    )


def advise(s):
    try:
        return deepcopy(_advice(s))
    except (OSError, ValueError, LookupError, TypeError, sqlite3.Error) as e:
        return dict(status="unavailable", reason=f"知识库暂不可用 {type(e).__name__}")


def context(s):
    """Small discrete opponent facts, with no continuously ticking cache key."""
    rivals = []
    for r in s.get("rivals") or ():
        if (
            isinstance(r, dict)
            and type(r.get("age_ms")) in (int, float)
            and 0 <= r["age_ms"] <= 90000
        ):
            rivals.append(
                dict(
                    id=r.get("id"),
                    health=r.get("health"),
                    traits=r.get("traits", {}),
                    age_ms=0,
                )
            )
    data = dict(s)
    if "rivals" in data:
        data["rivals"] = rivals
    age = data.get("loss_age_ms")
    if type(age) in (int, float) and 0 <= age <= 45000:
        data["loss_age_ms"] = 0
    return data


def _placement(s, formation, guide):
    """Use an empty same-row template cell only for an existing legal move."""
    occupied = set(s.get("roster") or {}) | set(s.get("blocked_cells") or ())
    target = dict(formation.get("target") or {})
    jobs = list(formation.get("jobs") or [])
    touched = Counter(
        cell for j in jobs for cell in (j.get("src"), j.get("dst")) if cell
    )
    for i, job in enumerate(jobs):
        if (
            job.get("kind") != "move"
            or job.get("other")
            or not job["src"].startswith("b")
        ):
            continue
        old = job["dst"]
        proposed = guide["positions"].get(job["name"])
        if (
            not proposed
            or proposed[:2] != old[:2]
            or proposed in occupied
            or proposed in target
            or touched[proposed]
            or touched[old] != 1
            or target.get(old, {}).get("src") != job["src"]
        ):
            continue
        target[proposed] = target.pop(old)
        jobs[i] = dict(
            job, dst=proposed, guide_id=guide["id"], reason="同排空格按参考站位补位"
        )
    return dict(formation, target=target, jobs=jobs)


def enrich(s, r):
    """Adjust existing, checked candidates only. Never introduce a new action."""
    guide = r.get("book", {}).get("guide") or {}
    if guide.get("status") != "matched":
        return
    if r.get("formation") and guide["positions"]:
        r["formation"] = _placement(s, r["formation"], guide)

    def boost(j):
        target = j.get("target")
        if j.get("kind") != "equip" or j.get("name") not in guide["items"].get(
            target, []
        ):
            return j
        return dict(
            j,
            priority=min(110, j.get("priority", 0) + 4),
            guide_id=guide["id"],
            reason=(j.get("reason") or "") + "，与同路线出装一致",
        )

    r["gear_jobs"] = [boost(j) for j in r.get("gear_jobs", [])]
    ch = r.get("choice") or {}
    if (
        ch.get("action") == "choose"
        and s.get("offer_kind", "augment") == "augment"
        and len(ch.get("options", [])) == 3
        and all(o.get("score") is not None for o in ch["options"])
    ):
        safe = [o for o in ch["options"] if not o.get("review")]
        current = next((o for o in safe if o["slot"] == ch.get("slot")), None)
        preferred = [o for o in safe if o["name"] in guide["augments"]]
        if current and preferred and current["name"] not in guide["augments"]:
            other = max(preferred, key=lambda o: o["score"])
            if other["score"] >= max(
                76 if current["score"] >= 76 else 50, current["score"] - 3
            ):
                r["choice"] = dict(
                    ch,
                    name=other["name"],
                    slot=other["slot"],
                    route=other.get("route", {}),
                    reason="同级攻略支持，候选评分相近。" + other["reason"],
                    guide_id=guide["id"],
                    keep_slots=sorted(set(ch.get("keep_slots", []) + [other["slot"]])),
                )
    # Retain an evidence summary for the strategy reader, never the whole DB.
    r["reference"] = {
        k: guide[k]
        for k in (
            "id",
            "name",
            "source",
            "url",
            "board_id",
            "variant",
            "shared",
            "missing",
            "positions",
            "next_level",
            "next_add",
            "pending",
            "carries",
            "items",
            "traits",
            "overlap",
            "handoffs",
            "switch",
        )
    }
    r["reference"]["augment_matches"] = [
        n for n in s.get("offers") or () if n in guide["augments"]
    ]
    r["reference"]["alternatives"] = [
        dict(id=q["id"], name=q["name"]) for q in guide["alternatives"]
    ]


def annotate(s, r):
    info = r.get("reference")
    if not info:
        return
    panel = r["panel"]
    panel["route"] = (
        f"{info['name']}  ·  已有{len(info['shared'])}人  ·  {info['source']}"
    )
    if info["missing"] or info["next_add"]:
        soon = "本级缺" + "、".join(info["missing"]) if info["missing"] else ""
        later = "升一级看" + "、".join(info["next_add"]) if info["next_add"] else ""
        panel["watch"] = "  ".join(filter(None, [soon, later]))
    needs = [
        n + "·" + "、".join(info["items"][n][:3])
        for n in info["carries"]
        if info["items"].get(n)
    ]
    if needs:
        panel["needs"] = needs[0]
    notes = []
    if info["overlap"]:
        notes.append(f"已观察到{len(info['overlap'])}家羁绊重合")
    if info["pending"]:
        notes.append("核对解锁 " + "、".join(info["pending"]))
    if info["handoffs"]:
        h = info["handoffs"][0]
        notes.append(h["item"] + "可从" + h["holder"] + "转交" + "、".join(h["to"]))
    if info["switch"]:
        alt = info["switch"][0]
        notes.append(f"转{alt['name']}可留{len(alt['retained'])}人")
    if notes:
        panel["adapt"] = "  ".join(notes)
    if info["augment_matches"]:
        panel["perks"] = "攻略关联 " + "、".join(info["augment_matches"])
