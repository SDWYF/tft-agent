"""Read-only S19 economy and composition planning, without any client adapters.

plan() accepts one snapshot. Policy is a watch list for all units. Only shop[]
makes an allocation against this snapshot; refresh and recompute on any change.
Scores order alternatives and do not estimate win or single-unit draw rates.
"""

from __future__ import annotations

from collections import Counter
from functools import lru_cache
import re

import tft
from .endgame_budget import danger_window, promotion

UNITS = {u["name"]: u for u in tft.season("champions")}
RULE = tft.guide()["economy"]
TABLES = tft.tab()
NORMAL_XP = {int(k): v for k, v in TABLES["xp_to_next"].items()}
# Observed solo HUD fractions, separately from the normal schedule. Only use for
# local cost comparisons. A supplied current denominator always takes precedence.
TRIAL_XP = {1: 2, 2: 2, 3: 6, 4: 10, 5: 20, 6: 36, 7: 60, 8: 68, 9: 68, 10: None}
BREAKS = {
    t["name"]: t["breakpoints"]
    for t in tft.season("traits")
    if t["unit"] == "不同弈子数"
}
BENCH = {f"b{i}" for i in range(1, 10)}
FIELD = {f"r{r}c{c}" for r in range(1, 5) for c in range(1, 8)}
SOURCES = {
    "normal": ["data/rules/knowledge.json", "data/rules/snapshot/tables.json"],
    "trial": [
        "outputs/真人经验速查.md",
        "work/对局决策.md",
        "outputs/第二局实录/通关与工程复盘.md",
    ],
}


def _int(value, name, minimum=0, maximum=None):
    if (
        type(value) is not int
        or value < minimum
        or (maximum is not None and value > maximum)
    ):
        raise ValueError("数值未核实或越界 " + name)
    return value


def _ordered(names):
    return list(dict.fromkeys(n for n in names if n in UNITS))


def _level(core, reroll):
    costs = [UNITS[n]["cost"] for n in core]
    cheap = [c for c in costs if c <= 3]
    if reroll and cheap:
        return 4 + cheap[0]
    return 9 if any(x >= 5 for x in costs) else 8


@lru_cache(maxsize=1)
def _catalog():
    rows = []
    for c in tft.read("meta/comps.json")["comps"]:
        units = _ordered(c["units"])
        style = c["style"]
        core = _ordered(
            c.get("carries", []) + c.get("named_units", []) + list(c.get("items", {}))
        )
        core = [n for n in core if n in units][:3]
        reroll = "追三" in style
        m = re.search(r"([567])级追三", style)
        level = (
            int(m[1])
            if m
            else (
                9 if "速9" in style else 8 if "速8" in style else _level(core, reroll)
            )
        )
        focus = [
            n
            for n in core
            if c.get("target_stars", {}).get(n) == 3 and UNITS[n]["cost"] <= 3
        ]
        if reroll and not focus:
            focus = [n for n in core if UNITS[n]["cost"] == level - 4]
        rows.append(
            (c, units, core, level, focus, "data/meta/comps.json", c.get("items", {}))
        )
    for b in tft.read("meta/boards.json")["boards"]:
        units = _ordered(b["units"])
        positions = b["positions"]
        focus = _ordered(
            p["unit"]
            for p in positions
            if p["stars"] == 3 and p["unit"] in UNITS and UNITS[p["unit"]]["cost"] <= 3
        )
        gear = {p["unit"]: p["items"] for p in positions if p["items"]}
        core = _ordered(focus + list(gear))[:3]
        target = _level(focus, True) if focus else b["population"]
        rows.append((b, units, core, target, focus, "data/meta/boards.json", gear))
    return rows


TRAITS = {t["name"]: t for t in tft.season("traits")}
AUGMENTS = {tft.norm(a["name"]): a for a in tft.season("augments")}
CHECKPOINTS = {
    "2-1": 4,
    "2-5": 5,
    "3-2": 6,
    "3-5": 7,
    "4-1": 7,
    "4-2": 8,
    "4-5": 8,
    "5-1": 8,
    "5-5": 9,
    "6-1": 9,
}


def trait_counts(pieces):
    """An emblem only contributes through an equipped, distinct carrier."""
    groups = {}
    for p in pieces:
        n = p["name"]
        tags = set(UNITS[n]["traits"])
        tags.update(
            g[:-2]
            for g in p.get("gear") or ()
            if isinstance(g, str) and g.endswith("纹章") and g[:-2] in TRAITS
        )
        for tag in tags:
            by_name = groups.setdefault(tag, {})
            by_name[n] = max(by_name.get(n, 0), p["stars"])
    return {
        t: sum(group.values()) if "星级" in TRAITS[t]["unit"] else len(group)
        for t, group in groups.items()
    }


def tier(tag, count):
    return max((v for v in TRAITS[tag]["breakpoints"] if v <= count), default=0)


def _context(state, field, roster, blocked):
    held = [p for k, p in roster.items() if k not in blocked]
    live = trait_counts(p for k, p in roster.items() if k in FIELD - blocked)
    all_counts = trait_counts(held)
    emblems = Counter(
        g[:-2]
        for p in held
        for g in p.get("gear") or ()
        if isinstance(g, str) and g.endswith("纹章")
    )
    bag = Counter(
        g[:-2]
        for g in list(state.get("items") or []) + list(state.get("emblems") or [])
        if isinstance(g, str) and g.endswith("纹章")
    )
    buffs = set()
    heroes = set()
    for raw in state.get("augments", ()):
        row = raw if isinstance(raw, dict) else {"name": raw}
        name = row.get("name", "")
        details = AUGMENTS.get(tft.norm(name), {})
        desc = row.get("description") or details.get("description", "")
        buffs.update(
            t
            for t in TRAITS
            if t in name or f"【{t}】" in desc or f"【{t}纹章】" in desc
        )
        if "Hero" in details.get("tags", ()):
            heroes.update(n for n in UNITS if f"【{n}】" in desc)
    forecast = all_counts.copy()
    available = {p["name"] for p in held}
    budget = max(0, state["gold"] - state.get("reserve", 0))
    remaining = Counter()
    for n in sorted(
        (set(state.get("shop", ())) & UNITS.keys()) - available,
        key=lambda u: UNITS[u]["cost"],
    ):
        for t in UNITS[n]["traits"]:
            if remaining[t] + UNITS[n]["cost"] <= budget:
                remaining[t] += UNITS[n]["cost"]
                forecast[t] = forecast.get(t, 0) + 1
    favored = set(emblems) | set(bag) | buffs
    return dict(
        live=live,
        held=all_counts,
        forecast=forecast,
        boost=favored,
        heroes=heroes,
        emblems=emblems,
        bag=bag,
        field=field,
        items=Counter(i for i in state.get("items", ()) if isinstance(i, str)),
    )


def _dynamic_routes(ctx, owned, level):
    answers = []
    for tag, n in sorted(ctx["held"].items()):
        if tag not in BREAKS:
            continue
        emphasis = tag in ctx["boost"]
        reachable = ctx["forecast"][tag]
        goal = tier(tag, reachable)
        if goal < 4 or (not emphasis and goal < 5) or n < goal - 1 or goal > level + 1:
            continue
        natives = [u for u in UNITS if tag in UNITS[u]["traits"]]
        present = sorted(
            (u for u in natives if owned[u]),
            key=lambda u: (-owned[u], -UNITS[u]["cost"], u),
        )
        if len(present) < 2:
            continue
        missing = [u for u in natives if not owned[u]]
        score = (
            sum((6 if u in ctx["field"] else 3) + min(3, owned[u] - 1) for u in present)
            + goal * 4
            + 8 * emphasis
        )
        answers.append(
            dict(
                name=f"{goal}{tag} · 现有牌转型",
                id=TRAITS[tag]["id"],
                source="data/season/normalized/traits.json",
                target_level=min(10, max(8, goal, level + 1)),
                reroll=False,
                core=present[:3],
                chase=[],
                shared=present,
                missing=missing if n < goal else [],
                locked=[u for u in missing if UNITS[u].get("unlock")],
                score=score,
                style="按实有转职与羁绊",
                gear_overlap=0,
                transition_cost=0,
                trait=tag,
                active=ctx["live"].get(tag, 0),
                reachable=goal,
                bonus=emphasis,
            )
        )
    return answers


def _next_power(roster, field, blocked, slots, policy, selected, core, live):
    options = []
    for k, p in list(roster.items()) + [
        (None, dict(name=r["name"], stars=1)) for r in selected
    ]:
        if k is not None and k not in BENCH - blocked:
            continue
        name = p["name"]
        if UNITS[name]["slots"] > slots + 1:
            continue
        after = trait_counts(
            [v for pos, v in roster.items() if pos in FIELD - blocked] + [p]
        )
        gains = [
            t for t, n in after.items() if tier(t, n) > max(1, tier(t, live.get(t, 0)))
        ]
        quality = (
            (p["stars"] - 1) * 5
            + UNITS[name]["cost"]
            + len(p.get("gear") or ()) * 2
            + len(gains) * 6
            + (name in core) * 2
        )
        options.append(
            dict(name=name, src=k, stars=p["stars"], gains=gains, score=quality)
        )
    return max(options, key=lambda p: p["score"], default=None)


@lru_cache(1)
def _prepared_catalog():
    return tuple(
        (
            *entry,
            frozenset(entry[1]),
            Counter(t for u in entry[1] for t in UNITS[u]["traits"]),
            {k: frozenset(v) for k, v in entry[-1].items()},
        )
        for entry in _catalog()
    )


def _routes(
    owned,
    field,
    equipment,
    shop,
    level,
    unlocked,
    explicit,
    ctx,
    guide=None,
    rivals=None,
):
    wanted = set(explicit.get("core", []))
    visible = set(shop) & UNITS.keys()
    ranked = []
    held_gear = {n: set(g) for n, g in equipment.items() if g}
    access = unlocked | visible
    use_guide = bool(guide and guide.get("status") == "matched")
    if use_guide:
        from .strategy_refs import rivals_for

        guide_carries = set(guide["carries"])
        guide_owned = set(guide["shared"])

        def adjust(units, core, traits):
            common = len(guide_owned.intersection(units))
            delta = (
                min(3, common)
                if guide_carries.intersection(core)
                else int(common >= 2 and not guide_carries.isdisjoint(units))
            )
            return delta - (min(2, len(rivals_for(traits, rivals))) if rivals else 0)

    for (
        row,
        units,
        core,
        target,
        focus,
        path,
        gear,
        members,
        support,
        rec_items,
    ) in _prepared_catalog():
        shared = [n for n in units if owned[n]]
        if not shared and not (
            wanted.intersection(units) or visible.intersection(units)
        ):
            continue
        missing = [n for n in units if not owned[n]]
        locks = [n for n in missing if UNITS[n].get("unlock") and n not in access]
        matches = sum(
            len(held_gear[n] & rec_items[n])
            for n in shared
            if n in held_gear and n in rec_items
        )
        score = (
            sum(
                (6 if n in field else 3)
                + min(3, owned[n] - 1)
                + (3 if n in core else 0)
                for n in shared
            )
            + 2 * len(wanted.intersection(core))
            + len(wanted.intersection(units))
            + 3 * matches
            + len(visible.intersection(missing))
            - len(locks)
            - 0.45 * len(missing)
            - 0.4 * abs(max(5, level) - target)
        )
        # Declared goals are a prior, not a veto. Compare real replacement cost
        # and reachability even if another route was supplied.
        lost = field - members
        transition = sum(
            1 + min(2, owned[u] // 3) + len(equipment.get(u, ())) for u in lost
        )
        bonus = sum(min(6, support[t] * 2) for t in ctx["boost"] if support[t] >= 2)
        bonus += 4 * len(ctx["heroes"].intersection(units))
        bonus += min(4, sum(ctx["items"][i] for u in shared for i in gear.get(u, ())))
        # Apply evidence before truncating. A fourth, uncontested candidate
        # must be allowed to displace a contested top-three entry.
        delta = adjust(members, core, support) if use_guide else 0
        score += bonus - 0.95 * transition + delta
        ranked.append(
            (
                score,
                dict(
                    name=row["name"],
                    id=row["id"],
                    source=path,
                    target_level=target,
                    reroll=bool(focus),
                    core=list(core),
                    chase=list(focus),
                    shared=shared,
                    missing=missing,
                    locked=locks,
                    score=round(score, 2),
                    style=row.get("style", row.get("variant")),
                    gear_overlap=matches,
                    guide_delta=delta,
                    transition_cost=transition,
                    bonus=bonus,
                ),
            )
        )
    for r in _dynamic_routes(ctx, owned, level):
        if use_guide:
            names = set(r["shared"] + r["missing"])
            traits = Counter(t for n in names for t in UNITS[n]["traits"])
            r["guide_delta"] = adjust(names, r["core"], traits)
            r["score"] = round(r["score"] + r["guide_delta"], 2)
        ranked.append((r["score"], r))
    result = []
    for _, r in sorted(ranked, key=lambda pair: -pair[0]):
        if any(r["name"] == p["name"] for p in result):
            continue
        result.append(r)
        if len(result) >= 3:
            break
    if not result:
        result = [
            dict(
                name="先补前后排，观察来牌",
                id=None,
                source=None,
                target_level=8,
                core=[],
                chase=[],
                shared=[],
                missing=[],
                locked=[],
                reroll=False,
                score=0,
            )
        ]
    return result


def _targets(routes, request, owned, level):
    route = routes[0]
    supplied = _ordered(request.get("core", []))
    # One loose card is insufficient to force an expensive reroll commitment.
    evidence = len(route["shared"]) >= 2 or any(owned[n] >= 2 for n in route["core"])
    core = supplied or (route["core"] if evidence else [])
    reroll = request.get("reroll", bool(not supplied and evidence and route["reroll"]))
    if type(reroll) is not bool:
        raise ValueError("reroll 必须是布尔值")
    cheap = [n for n in core if UNITS[n]["cost"] <= 3]
    chase = (cheap if supplied else route["chase"] or cheap) if reroll else []
    remaining = [n for n in chase if owned[n] < 9]
    default = (
        _level(core, reroll)
        if supplied or "reroll" in request
        else (route["target_level"] if evidence else 8)
    )
    target = _int(request.get("target_level", default), "target_level", 1, 10)
    if chase and not remaining and "target_level" not in request:
        target = min(10, max(8, level + 1))
    return core, remaining, target, evidence


def _xp(state, normal, level):
    rules = NORMAL_XP if normal else TRIAL_XP
    cap = state.get("xp_needed", rules[level]) if level < 10 else None
    gain = _int(
        state.get("xp_gain", RULE["buy_xp_gain"] if normal else 4), "xp_gain", 1
    )
    price = _int(
        state.get("xp_cost", RULE["buy_xp_cost"] if normal else 4), "xp_cost", 1
    )
    natural = state.get("natural_xp", RULE["natural_xp"] if normal else None)
    xp = state["xp"]
    if natural is not None:
        _int(natural, "natural_xp")
    if cap is None or xp is None:
        return cap, natural, None, None, 0
    _int(cap, "xp_needed", 1)
    _int(xp, "xp", 0, cap - 1)
    clicks = (cap - xp + gain - 1) // gain
    following = (
        None
        if natural is None
        else max(0, (cap - xp - natural + gain - 1) // gain) * price
    )
    return cap, natural, clicks * price, following, clicks


def _copy_count(roster, blocked):
    owned = Counter()
    field = set()
    equipped = {}
    occupied = 0
    for cell, piece in roster.items():
        if cell in blocked:
            continue
        if (
            cell not in BENCH | FIELD
            or not isinstance(piece, dict)
            or piece.get("name") not in UNITS
        ):
            raise ValueError("未知弈子或格位 " + str(cell))
        n = piece["name"]
        owned[n] += 3 ** (_int(piece["stars"], "stars", 1, 3) - 1)
        equipped.setdefault(n, []).extend(piece.get("gear") or [])
        if cell in FIELD:
            field.add(n)
            occupied += UNITS[n]["slots"]
    return owned, field, equipped, occupied


def _watch_list(
    owned,
    field,
    open_seats,
    route,
    core,
    chase,
    visible,
    unlocked,
    confirmed,
    level,
    live,
):
    # Use the same list during combat and preparation. Never infer that a locked
    # unit already appeared just because a planned board contains its name.
    active = Counter(live)
    needs_tank = not any(UNITS[n]["role"].endswith("坦克") for n in field)
    needs_carry = not any(UNITS[n]["stats"]["range"] >= 3 for n in field)
    desired = set(route["shared"] + route["missing"]) if confirmed else set()
    policy = {}
    for n, u in UNITS.items():
        cost = u["cost"]
        copies = owned[n]
        gains = [
            t
            for t in u["traits"]
            if n not in field and active[t] + 1 in BREAKS.get(t, ()) and active[t] > 0
        ]
        chase3 = n in chase
        goal = 9 if chase3 else (3 if n in core or n in field or n in desired else 1)
        action = "skip"
        priority = 0
        why = "与当前阵容、补位和升星目标无关"
        if copies >= 9:
            why = "已经三星"
        elif copies >= 3 and not chase3:
            why = "已有二星，未安排追三"
        elif copies % 3 == 2 and (n in field or n in core or n in desired or cost >= 4):
            action, priority, why = "buy", 100 + (n in core) * 5, "已有对子，买入可升星"
            goal = max(3, goal)
        elif chase3:
            action, priority, why = "buy", 85, "低费核心累计至九张追三星"
        elif n in core:
            action, priority = "buy", 82 if copies == 0 else 74
            why = "核心先拿一张上场" if copies == 0 else "核心留对子，目标二星"
        elif n in field and copies and copies < 3:
            action, priority, why = "buy", 58, "在场单位留对子"
        elif n in desired and (gains or cost >= 3 or copies):
            action, priority, why = "buy", 55, "候选阵容可用，先留一张或对子"
        elif not copies and (
            gains
            or (
                open_seats
                and (
                    (needs_tank and "坦克" in u["role"])
                    or (needs_carry and u["stats"]["range"] >= 3)
                )
            )
            or (cost >= 4 and (open_seats or level >= 5))
        ):
            action, priority = "temporary", 42 if gains else 35
            why = (
                "临时补羁绊或前后排"
                if gains or open_seats
                else "高费过渡，先比较替下空装弱位"
            )
        if gains and action != "skip":
            why += "，补档候选" + "、".join(gains)
        gated = bool(u.get("unlock") and not copies and n not in visible | unlocked)
        if gated:
            why = "尚未确认解锁，见牌再评估。" + why
        policy[n] = dict(
            action=action,
            reason=why,
            cost=cost,
            owned=copies,
            goal_copies=goal,
            priority=priority,
            locked=gated,
            gains=gains,
            slots=u["slots"],
        )
    return policy


def _allocate(
    shop,
    policy,
    owned,
    gold,
    free,
    reserve,
    hard,
    urgent,
    field,
    open_seats,
    pending,
    *,
    protected_targets=None,
    interest_floor=0,
    transient=False,
):
    # Only allocate verified slots. A second purchase can change the quality,
    # space requirement, or price of the remaining proposals.
    remaining = gold
    copies = owned.copy()
    result = []
    best = sorted(
        enumerate(shop, 1),
        key=lambda x: (-policy.get(x[1], {}).get("priority", 0), x[0]),
    )
    for slot, n in best:
        if n not in policy:
            result.append(
                dict(
                    slot=slot,
                    name=n,
                    action="skip",
                    reason="空槽" if n == "-" else "待识别",
                    cost=0,
                )
            )
            continue
        row = policy[n]
        action, reason = row["action"], row["reason"]
        cost = row["cost"]
        merge = copies[n] % 3 == 2
        required = (
            hard
            if urgent or merge or (open_seats and not copies[n] and action == "buy")
            else reserve
        )
        if row.get("breakpoint_pick") and not copies[n] and action == "buy":
            # One known core unit can be worth dropping one interest tier.
            # Never spend a caller's explicit reserve or apply the discount to a second copy.
            required = max(hard, reserve - 5)
        if (
            protected_targets is not None
            and n not in protected_targets
            and not urgent
            and not merge
        ):
            required = max(required, interest_floor)
        if action != "skip":
            if pending:
                action, reason = "skip", "先确认刚才的升星和装备归属"
            elif transient and action == "temporary":
                action, reason = "skip", "本轮已留一张过渡，复核后再买"
            elif copies[n] >= row["goal_copies"]:
                action, reason = "skip", "已达本轮目标"
            elif not free and not merge:
                action, reason = "skip", "备战席已满，未假设卖牌"
            elif free <= 1 and action == "temporary" and not open_seats:
                action, reason = "skip", "临时牌不占最后一个备战位"
            elif row["slots"] > 1 and open_seats < row["slots"]:
                action, reason = "skip", "需同时腾出多个上场位置"
            elif cost > remaining - required:
                action, reason = "skip", "余额或留金不足"
            else:
                transient |= action == "temporary"
                remaining -= cost
                copies[n] += 1
                if merge:
                    # Full-bench combination is a candidate only; recheck the client.
                    pending = True
                    reason = "凑齐升星，购买后核实星级与落点"
                else:
                    free -= 1
        result.append(
            dict(
                slot=slot,
                name=n,
                action=action,
                cost=cost,
                reason=reason,
                merge=bool(merge and action != "skip"),
            )
        )
    return result, remaining, free, pending


def plan(state: dict) -> dict:
    """Compute a single JSON-compatible forecast. Never act on a previous snapshot.

    Required: mode, stage, gold, level, xp (None allowed), health, roster and
    shop. Optional: plan={core,target_level,reroll}, streak (signed), pressure,
    free_rolls, reserve (hard minimum), blocked_cells, unlocked, natural_xp,
    xp_needed, xp_cost, xp_gain, reroll_cost and phase (combat is forecast-only).
    """
    mode = state["mode"]
    if mode not in ("normal", "trial"):
        raise ValueError("mode 必须是 normal 或 trial")
    normal = mode == "normal"
    stage = state["stage"]
    if not isinstance(stage, str) or not re.fullmatch(r"[1-9]\d*-[1-9]\d*", stage):
        raise ValueError("stage 需如 3-2")
    stage_no = int(stage.split("-")[0])
    level = _int(state["level"], "level", 1, 10)
    gold = _int(state["gold"], "gold")
    health = _int(state["health"], "health")
    streak = _int(state.get("streak", 0), "streak", -999, 999)
    hard = _int(state.get("reserve", 0), "reserve")
    freebies = _int(state.get("free_rolls", 0), "free_rolls")
    price = _int(
        state.get("reroll_cost", RULE["reroll_cost"] if normal else 2), "reroll_cost", 1
    )
    request = state.get("plan") or {}
    roster = state["roster"]
    shop = state["shop"]
    if (
        not isinstance(shop, (list, tuple))
        or len(shop) != 5
        or not all(isinstance(n, str) or n is None for n in shop)
    ):
        raise ValueError("须提供五格，空格用 -，未知用 ?")
    if (
        not isinstance(request, dict)
        or not isinstance(request.get("core", []), (tuple, list))
        or any(n not in UNITS for n in request.get("core", []))
    ):
        raise ValueError("核心名单不在本地弈子库")
    blocked = set(state.get("blocked_cells", ()))
    unlocked = set(state.get("unlocked", ()))
    owned, field, gear, occupied = _copy_count(roster, blocked)
    if occupied > level:
        raise ValueError("人口超限，先排除假人或误检")
    slots = level - occupied
    free = len(BENCH - set(roster) - blocked)
    ctx = _context(state, field, roster, blocked)
    guide = None
    if normal and (state.get("set") is not None or state.get("patch") is not None):
        from .strategy_refs import advise

        guide = advise(state)
    routes = _routes(
        owned,
        field,
        gear,
        shop,
        level,
        unlocked,
        request,
        ctx,
        guide,
        state.get("rivals"),
    )
    old = set(request.get("core", ()))
    top = routes[0]
    ready = len(top["shared"]) >= max(3, min(5, level - 1))
    supported = bool(top.get("bonus") or top.get("trait"))
    switch = bool(
        old
        and ready
        and supported
        and not old.intersection(top["shared"] + top["core"])
        and (
            not any(owned[n] >= 3 for n in old)
            or (top.get("reachable", 0) >= 6 and not old.intersection(field))
        )
    )
    pivot = dict(
        recommended=switch,
        previous=sorted(old),
        focus_traits=sorted(ctx["boost"]),
        counts=ctx["live"],
        reachable=ctx["forecast"],
        alternative=top["name"],
        reasons=["现有牌和强化、转职或装备更贴合新路线"]
        if switch
        else ["保留计划，同时比较候选"],
    )
    if switch:
        request = {}
    core, chase, target, confirmed = _targets(routes, request, owned, level)
    macro = state.get("macro_control") if normal else None
    if not macro or macro.get("stage") != stage or switch:
        macro = None
    if macro:
        focus = macro["focus"]
        if focus and focus in UNITS and owned[focus] < 9:
            core = list(dict.fromkeys([focus, *core]))
            chase = [focus]
            target = macro["profile"]
        elif macro["stop_chase"]:
            chase = []
            target = max(8, level)
        elif macro["profile"] in (8, 9):
            target = 8 if macro["weak"] else macro["profile"]
            chase = []
        elif chase and not macro["profile"]:
            # An incidental match to a historical reroll comp must not stall
            # both leveling and rolling without a committed carry.
            chase = []
            target = 8
    if request.get("core"):
        # Do not reinterpret a full user plan as a mandatory unrelated template.
        confirmed = bool(set(core).intersection(routes[0]["core"]))
    policy = _watch_list(
        owned,
        field,
        slots,
        routes[0],
        core,
        chase,
        set(shop),
        unlocked,
        confirmed,
        level,
        ctx["live"],
    )
    weak = [
        k
        for k, p in roster.items()
        if k in FIELD - blocked
        and p["stars"] == 1
        and p.get("gear") == []
        and p["name"] not in core
    ]
    for name, row in policy.items():
        if row["action"] == "temporary" and not slots:
            replaceable = next(
                (
                    k
                    for k in weak
                    if UNITS[roster[k]["name"]]["cost"] < row["cost"]
                    and ("坦克" in UNITS[roster[k]["name"]]["role"])
                    == ("坦克" in UNITS[name]["role"])
                ),
                None,
            )
            if replaceable:
                row.update(
                    replace=replaceable,
                    reason=row["reason"] + f"，可比较替下{replaceable}",
                )
            elif not row["gains"]:
                row.update(action="skip", priority=0, reason="没有能直接替换的空装弱位")
    if guide and guide["status"] == "matched":
        for name in set(guide["missing"] + guide["next_add"] + guide["carries"]):
            row = policy.get(name)
            # One speculative bench slot is allowed only for an actually
            # visible missing link with strong evidence and a second free seat.
            if (
                row
                and row["action"] == "skip"
                and not row["locked"]
                and not owned[name]
                and name in shop
                and name not in guide["pending"]
                and name in guide["missing"]
                and len(guide["shared"]) >= 4
                and row["gains"]
                and free >= 2
                and not request.get("core")
                and not guide["overlap"]
            ):
                row.update(
                    action="temporary",
                    priority=42,
                    goal_copies=1,
                    reason="同级缺牌且能补羁绊，复核即时战力",
                )
            if (
                row
                and row["action"] != "skip"
                and not row["locked"]
                and name not in guide["pending"]
                and row["priority"] < 95
            ):
                row["priority"] += 3
                row["reason"] += "，同级攻略也需要"
                row["guide_id"] = guide["id"]
    need, natural, level_cost, cost_next, clicks = _xp(state, normal, level)
    per = RULE["interest_per"]
    cap = RULE["interest_cap"]
    interest = min(gold // per, cap) if normal else None
    floor = interest * per if normal else None
    base = TABLES["base_player_damage"].get(str(stage_no), 0) if normal else None
    danger = health <= max(20, 2 * base) if normal else health <= 1
    standings_risk = bool(
        normal
        and state.get("at_risk_of_repeat_loss") is True
        and type(state.get("recent_loss")) is int
        and 0 < health <= state["recent_loss"]
        and type(state.get("loss_age_ms")) in (int, float)
        and 0 <= state["loss_age_ms"] <= 45000
    )
    endgame = danger_window(state, base)
    if endgame:
        snapshot = dict(policy=policy, core=core, economy=dict(open_seats=slots))
        for n in set(shop).intersection(policy):
            row = policy[n]
            if row["action"] == "skip":
                continue
            if not row["owned"] and not slots:
                change = promotion(state, snapshot, n)
                if not change:
                    row.update(
                        action="skip", priority=0, reason="未找到保留羁绊的有效替换"
                    )
                else:
                    row.update(
                        **change, reason=f"替下{change['replace_name']}，已有羁绊不降档"
                    )
            elif row["owned"] == 1 and endgame["horizon"] == 1 and shop.count(n) < 2:
                row.update(
                    action="skip", priority=0, reason="当前商店不能立即升星，不留孤对"
                )
    pressure = bool(state.get("pressure")) or danger or standings_risk or bool(endgame)
    if normal and state.get("normal_coordination") and not endgame:
        ready_bench = sum(
            UNITS[p["name"]]["slots"]
            for k, p in roster.items()
            if k in BENCH - blocked and p.get("confirmed", True)
        )
        for name in set(shop).intersection(policy):
            row = policy[name]
            if (
                row["action"] == "temporary"
                and not row.get("replace")
                and (not slots or ready_bench >= slots)
            ):
                row.update(
                    action="skip",
                    priority=0,
                    reason="已有可上场人选，不为纸面羁绊挤占备战席",
                )
    winning = normal and streak >= 4
    streak_income = (
        max(
            v
            for k, v in RULE["streak_extra_by_min_count"].items()
            if abs(streak) >= int(k)
        )
        if normal
        else None
    )
    reserve = max(hard, 0 if pressure or not normal else floor)
    if macro and not pressure:
        reserve = max(hard, min(reserve, macro["floor"]))
    if normal and not endgame and state.get("lineup_focus"):
        for name in set(shop).intersection(state["lineup_focus"]):
            row = policy.get(name)
            if (
                row
                and not row["locked"]
                and not row["owned"]
                and row["cost"] >= 4
                and row["action"] == "buy"
                and any(ctx["live"].get(tag, 0) >= 2 for tag in row["gains"])
            ):
                row["breakpoint_pick"] = True
                row["reason"] += "，新主力可补羁绊档位，最多让一档利息"
    unknown = [i for i, n in enumerate(shop, 1) if n not in UNITS and n != "-"]
    pending = bool(
        state.get("pending_merge") or state.get("stop_requested") or health == 0
    )
    picks, cash, remaining_slots, pending = _allocate(
        shop,
        policy,
        owned,
        gold,
        free,
        reserve,
        hard,
        pressure,
        field,
        slots,
        pending,
        protected_targets=set(core) if macro and macro.get("targeted_search") else None,
        interest_floor=floor,
        transient=bool(normal and state.get("temporary_bought")),
    )
    selected = [r for r in picks if r["action"] != "skip"]
    power = _next_power(
        roster, field, blocked, slots, policy, selected, core, ctx["live"]
    )
    deploy = power["name"] if power else None
    needs_level = level < target and level < 10
    roll_focus = bool(chase) and level >= target
    natural_soon = cost_next == 0
    # Compare a full upgrade first. Banking one click needs extra evidence below.
    wants_level = (
        needs_level or (pressure and deploy and not roll_focus)
    ) and not slots
    if endgame and (not power or power["score"] < 6 or power["name"] in field):
        # A generic route level alone cannot justify spending final-fight cash.
        wants_level = False
    kill_switch = bool(state.get("stop_requested") or health == 0)
    rank = state.get("rank") if normal else None
    if rank is not None:
        _int(rank, "rank", 1, 8)
    checkpoint = CHECKPOINTS.get(stage) if normal else None
    if macro and not pressure:
        checkpoint = macro["ceiling"] or None
        if not macro["weak"] and not winning and level >= macro["ceiling"]:
            wants_level = False
        if macro["early"] or (macro["focus"] and level >= target):
            wants_level = False
        if macro["bank_after_level"] and cash - (level_cost or 0) < max(
            hard, macro["bank_after_level"]
        ):
            wants_level = False
    trailing = normal and rank is not None and rank >= 6 and health <= 55
    impactful = bool(power and power["score"] >= 6)
    window = bool(checkpoint and level < checkpoint and impactful)
    lost_interest = (
        (min(cash // per, cap) - min(max(0, cash - (level_cost or 0)) // per, cap))
        if normal
        else None
    )
    flexible = (
        normal
        and impactful
        and (trailing or window or streak >= 3)
        and lost_interest <= (2 if trailing else 1)
    )
    exception = pressure or (winning and deploy is not None) or flexible
    can_level = bool(level_cost and cash - level_cost >= hard and not pending)
    level_now = bool(
        can_level
        and wants_level
        and (cash - level_cost >= reserve or exception)
        and (not natural_soon or exception)
    )
    after = cash - level_cost if level_now else cash
    roll_targets = []
    for n in core:
        row = policy[n]
        if row["locked"] or row["owned"] >= row["goal_copies"]:
            continue
        if normal and TABLES["shop_pct"][str(level)][UNITS[n]["shop_tier"] - 1] == 0:
            continue
        if n in chase or row["cost"] >= 4 or pressure:
            roll_targets.append(n)
    if endgame:
        # Prefer a fielded pair over a predicted carry from an unconfirmed route.
        # The late game can expose several high-cost pairs outside the template.
        pairs = sorted(
            (
                n
                for n in field
                if owned[n] % 3 == 2
                and owned[n] < 9
                and (n in core or UNITS[n]["cost"] >= 3)
                and not policy[n]["locked"]
                and TABLES["shop_pct"][str(level)][UNITS[n]["shop_tier"] - 1] > 0
            ),
            key=lambda n: (-UNITS[n]["cost"], n not in core, n),
        )
        field_targets = sorted(
            (
                n
                for n in field
                if owned[n] == 1
                and UNITS[n]["cost"] >= 4
                and TABLES["shop_pct"][str(level)][UNITS[n]["shop_tier"] - 1] > 0
            ),
            key=lambda n: (-UNITS[n]["cost"], n),
        )
        roll_targets = pairs or list(dict.fromkeys([*field_targets, *roll_targets]))
    if not roll_targets and pressure and not endgame:
        roll_targets = [n for n in sorted(field) if owned[n] % 3 == 2 and owned[n] < 9]
    # Budget only against the live cash remaining after earmarking a target.
    ticket = max((UNITS[n]["cost"] for n in roll_targets), default=0)
    roll_allowed = bool(
        roll_targets
        and not unknown
        and not pending
        and not selected
        and not level_now
        and (remaining_slots or any(owned[n] % 3 == 2 for n in roll_targets))
    )
    spare = max(0, after - reserve - ticket)
    paid = spare // price if roll_allowed and (level >= target or pressure) else 0
    if macro and not pressure:
        if not macro["paid"]:
            paid = 0
        elif macro["early"] and roll_allowed and macro["focus"] in roll_targets:
            paid = min(2, spare // price)
        elif macro["weak"] and roll_allowed:
            paid = spare // price
    free_use = bool(freebies and roll_allowed and after >= ticket + hard)
    refreshes = min(2, paid + freebies) if free_use or paid else 0
    prelevel = bool(
        macro
        and macro.get("surplus_xp")
        and state.get("normal_coordination")
        and not state.get("xp_banked")
        and not any(
            (
                kill_switch,
                selected,
                pending,
                slots,
                level_now,
                free_use,
                paid,
                unknown,
                pressure,
            )
        )
        and needs_level
        and deploy
        and impactful
        and state.get("xp_needed") == need
        and need
        and state.get("xp_gain", 4) == state.get("xp_cost", 4) == 4
        and state.get("xp") is not None
        and need - state["xp"] > 4
        and cash - 4 >= max(hard, 54)
        and not chase
    )
    if kill_switch:
        decision, why = "observe", "终局或已暂停，仅保留观察"
    elif selected:
        pick = selected[0]
        decision, why = (
            "buy",
            f"第{pick['slot']}格{pick['name']}，{pick['reason']}，确认后重算",
        )
    elif pending:
        decision, why = "observe", "等待升星回执，核对格位后重算"
    elif slots and deploy:
        decision, why = "fill", f"先用备战席{deploy}补空位"
    elif level_now:
        trigger = (
            "保命"
            if pressure
            else "保连胜"
            if winning and cash - level_cost < reserve
            else "排名靠后，下一人口有明确提升"
            if flexible and trailing
            else "关键回合补战力"
            if flexible
            else "达到预算"
        )
        decision, why = "level", f"{trigger}，一次用{level_cost}金升至{level + 1}级"
        if deploy:
            why += f"，补{deploy}"
    elif free_use:
        decision, why = "free_roll", "有免费刷新，先用一次并重读商店"
    elif paid:
        decision = "roll"
        why = (
            "低血或战力压力，允许越过利息档"
            if pressure
            else ("留息慢搜" if normal else "按已确认余额找牌")
        )
        why += f"，留{ticket}金购买目标"
        if macro and macro.get("targeted_search") and not pressure:
            why = f"定向补核心，保留{reserve}金底线和{ticket}金买牌，每刷重算"
    elif prelevel:
        decision, why = "bank_xp", "保住满息和买牌金，本轮只提前买一次经验"
        after -= 4
    elif unknown:
        decision, why = "observe", "先复核未知商店格，禁止盲刷"
    elif natural_soon and needs_level:
        decision, why = "hold", "下一次自然经验可升级，先不买经验"
    elif endgame:
        decision, why = "hold", "先核对已有主力和可用装备，不按目标等级盲目投入"
    elif needs_level and level_cost is not None:
        decision, why = "hold", f"还需一次支付{level_cost}金升级，先攒足所需金币与留金"
    elif level < 10 and need and state["xp"] is None:
        decision, why = "observe", "当前经验未知，核对后再判断升级"
    else:
        decision, why = "hold", "不占用最后的关键卡位，等自然来牌或明确提升"
    # A purchase/level is never followed by a forecast refresh on the same offer.
    summary = f"{stage} {level}级{gold}金，{why}。"
    return dict(
        mode=mode,
        stage=stage,
        level=level,
        advisory_only=True,
        guide=guide,
        standings_risk=standings_risk,
        forecast=state.get("phase") in ("combat", "battle"),
        routes=routes,
        pivot=pivot,
        target_level=target,
        core=core,
        chase=chase,
        policy=policy,
        shop=picks,
        economy=dict(
            gold=gold,
            health=health,
            interest=interest,
            interest_floor=floor,
            level_check=checkpoint,
            tempo=macro,
            next_power=power,
            interest_cost=lost_interest,
            rank=rank,
            flexible=bool(flexible),
            save_target=per * cap if normal else None,
            reserve=reserve,
            pressure=pressure,
            endgame=endgame,
            streak=streak if normal else None,
            streak_income=streak_income,
            level_cost=level_cost,
            level_cost_next=cost_next,
            can_level=can_level,
            level_now=level_now,
            bank_xp=prelevel,
            xp_clicks=clicks if level_now else 0,
            xp_needed=need,
            natural_xp=natural,
            open_seats=slots,
            free_bench=free,
            deploy=deploy,
            shop_spend=gold - cash,
            after_shop=cash,
            after_level=after,
            interest_after=min(cap, after // per) if normal else None,
            roll_budget=paid * price,
            free_rolls=freebies,
            reroll_cost=price,
            roll_targets=roll_targets,
            ticket=ticket,
            refresh_limit=refreshes,
            decision=decision,
            reason=why,
        ),
        unknown_slots=unknown,
        sources=SOURCES[mode].copy(),
        summary=summary,
    )
