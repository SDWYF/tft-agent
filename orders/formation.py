"""Pure offline placement forecasts. Every move/sale requires a new local receipt.

Cells are roster identities within a snapshot. A target retains the original
source ID even when a prior swap has changed the current coordinates.
"""

from collections import Counter
from itertools import combinations
from math import comb

from .econ_comp import (
    BENCH,
    FIELD,
    UNITS,
    TRAITS,
    trait_counts,
    tier,
    plan as economic_plan,
)


def _bonuses(state):
    priority = {}
    for rec in state.get("top_items") or []:
        if isinstance(rec, dict) and rec.get("target") in UNITS:
            n = rec["target"]
            priority[n] = max(
                priority.get(n, 0), min(1.5, (rec.get("score") or 0) / 80)
            )
    return priority


def _power(c, p, core, bonus, policy):
    name = p["name"]
    u = UNITS[name]
    stars = p["stars"]
    # A confirmed two-star upgrade has a much larger health pool than one
    # extra tier of cost. Value each physical copy, but not a second trait.
    return (
        u["cost"] * 1.75
        + (0, 0, 8, 21)[stars]
        + min(3, len(p.get("gear") or [])) * 3
        + 1.4 * (name in core)
        + 0.45 * (c in FIELD)
        + bonus.get(name, 0)
        + 0.4 * (policy.get(name, {}).get("action") == "buy")
    )


def _select(roster, capacity, points):
    keys = sorted(roster)
    slots = {k: UNITS[p["name"]]["slots"] for k, p in roster.items()}
    tanks = {k for k, p in roster.items() if "坦克" in UNITS[p["name"]]["role"]}
    back = {k for k, p in roster.items() if UNITS[p["name"]]["stats"]["range"] >= 3}
    names = {k: p["name"] for k, p in roster.items()}

    # Within one board, compile each unit to its contributions once. Repeated
    # copies share bits; a star-count trait uses one bit per earned star,
    # so multiple copies give the maximum, never the sum. Holds for emblems too.
    tokens = {}
    bits = {}
    identity = {n: 1 << i for i, n in enumerate(dict.fromkeys(names.values()))}
    identities = {}
    groups = {}
    for k in keys:
        name = names[k]
        person = roster[k]
        identities[k] = identity[name]
        mask = 0
        for t in sorted(trait_counts([person])):
            for star in range(person["stars"] if "星级" in TRAITS[t]["unit"] else 1):
                flag = 1 << tokens.setdefault((t, name, star), len(tokens))
                groups[t] = groups.get(t, 0) | flag
                mask |= flag
        bits[k] = mask
    bonuses = []
    for t, mask in groups.items():
        limits = [b for b in TRAITS[t]["breakpoints"] if 1 < b <= mask.bit_count()]
        if limits:
            bonuses.append(
                (
                    mask,
                    tuple(
                        sum(50 + min(6, b) * 13 for b in limits if b <= i)
                        for i in range(mask.bit_count() + 1)
                    ),
                )
            )

    def quality(group):
        mask = duplicate_mask = 0
        value = 0.0
        for k in group:
            value += points[k]
            mask |= bits[k]
            duplicate_mask |= identities[k]
        value += sum(values[(mask & sub).bit_count()] for sub, values in bonuses) / 20
        value -= 1.25 * (len(group) - duplicate_mask.bit_count())
        value += 7 * (not tanks.isdisjoint(group)) + 6 * (not back.isdisjoint(group))
        return value

    if not keys:
        return (), 0.0, "empty"
    if sum(slots.values()) <= capacity:
        return tuple(keys), quality(keys), "all"
    size = min(len(keys), capacity)
    if all(v == 1 for v in slots.values()) and comb(len(keys), size) <= 2500:
        chosen = max(combinations(keys, size), key=quality)
        return chosen, quality(chosen), "exhaustive"
    # Bounded expansion for crowded late boards; keep alternatives per population.
    best = {0: [(0.0, ())]}
    for k in sorted(keys, key=lambda x: -points[x]):
        for used in sorted(best, reverse=True):
            n = used + slots[k]
            if n > capacity:
                continue
            rows = best.setdefault(n, [])
            rows.extend((quality(g + (k,)), g + (k,)) for _, g in best[used])
            if len(rows) > 48:
                best[n] = sorted(rows, reverse=True)[:48]
    value, chosen = max(best[max(best)])
    return chosen, value, "bounded"


def _positions(chosen, roster, points, blocked):
    result = {}
    used = set(blocked)
    groups = {1: [], 2: [], 4: []}
    for k in chosen:
        u = UNITS[roster[k]["name"]]
        row = 4 if u["stats"]["range"] >= 3 else 1 if "坦克" in u["role"] else 2
        groups[row].append(k)
    for row in (1, 4, 2):
        cols = (
            (4, 2, 6, 3, 5, 1, 7)
            if row == 1
            else (2, 6, 4, 1, 7, 3, 5)
            if row == 4
            else (3, 5, 2, 6, 4, 1, 7)
        )
        rows = (1, 2, 3, 4) if row == 1 else (4, 3, 2, 1) if row == 4 else (2, 1, 3, 4)
        for order, k in enumerate(sorted(groups[row], key=lambda x: (-points[x], x))):
            # Avoid unnecessary shifts of units already in the right row.
            keep = (
                k.startswith(f"r{row}")
                and k not in used
                and (row != 1 or order or k[3] in "345")
            )
            dst = (
                k
                if keep
                else next(
                    (
                        f"r{r}c{c}"
                        for r in rows
                        for c in cols
                        if f"r{r}c{c}" not in used
                    ),
                    None,
                )
            )
            if not dst:
                raise ValueError("没有足够的可用棋盘格")
            used.add(dst)
            p = roster[k]
            result[dst] = dict(
                src=k, name=p["name"], stars=p["stars"], gear=p.get("gear")
            )
    return result


def _jobs(roster, chosen, target, level, blocked):
    at = {k: k for k in roster}
    jobs = []

    def move(src, dst, priority, reason):
        cur = at[src]
        other = at.get(dst)
        p = roster[cur]
        jobs.append(
            dict(
                kind="move",
                src=src,
                dst=dst,
                name=p["name"],
                stars=p["stars"],
                priority=priority,
                other=roster[other]["name"] if other else None,
                reason=reason,
                requires=[
                    "确认己方备战、源弈子与目标格",
                    "换下前复核持装，移动后核对双方位置和人口",
                ],
            )
        )
        at[dst] = cur
        if other:
            at[src] = other
        else:
            del at[src]

    # Replace outgoing units first. The final permutation then contains field units only.
    initial = set(chosen)
    for key in sorted(initial & BENCH, key=lambda k: UNITS[roster[k]["name"]]["slots"]):
        old = [dst for dst, src in at.items() if dst in FIELD and src not in initial]
        pop = sum(
            UNITS[roster[src]["name"]]["slots"]
            for dst, src in at.items()
            if dst in FIELD
        )
        size = UNITS[roster[key]["name"]]["slots"]
        intended = next(c for c, p in target.items() if p["src"] == key)
        if old:
            acceptable = [
                c
                for c in old
                if pop + size - UNITS[roster[at[c]]["name"]]["slots"] <= level
            ]
            dst = intended if intended in acceptable else next(iter(acceptable), None)
        else:
            dst = (
                intended
                if intended not in at
                else next((c for c in sorted(FIELD - blocked) if c not in at), None)
            )
            if pop + size > level:
                dst = None
        if dst is None:
            return jobs, at, "多人口单位需先核实腾位，不能直接替换"
        move(key, dst, 92, "比较星级、装备和羁绊后补强上阵")
    for dst, p in target.items():
        if at.get(dst) == p["src"]:
            continue
        cur = next(c for c, x in at.items() if x == p["src"])
        move(cur, dst, 65, "主坦靠前，近战分侧，后排保留输出距离")
    return jobs, at, None


def _sale(state, roster, at, chosen, blocked, core, policy):
    if any(c not in at and c not in blocked for c in BENCH):
        return None
    seen = Counter(p["name"] for p in roster.values())
    shop = Counter(state.get("shop") or [])
    candidates = []
    for k, src in at.items():
        if k not in BENCH or src in chosen:
            continue
        p = roster[src]
        name = p["name"]
        row = policy.get(name, {})
        if (
            p["stars"] != 1
            or p.get("gear") != []
            or not p.get("confirmed", True)
            or p.get("protected")
            or name in core
            or seen[name] > 1
            or shop[name]
            or p.get("temporary")
            or row.get("action") == "buy"
            or row.get("gains")
        ):
            continue
        candidates.append((row.get("priority", 0), UNITS[name]["cost"], k, name))
    if not candidates:
        return None
    _, value, src, name = min(candidates)
    return dict(
        kind="sell",
        src=src,
        dst=None,
        name=name,
        stars=1,
        priority=88,
        expected_price=value,
        reason="备战席已满，清出一个非核心空装单张，保留对子",
        requires=[
            "先核格位身份、一星、无装备及非对子",
            "出售区金额与预期一致",
            "确认金币到账及格位消失后重算",
        ],
    )


def plan(state: dict) -> dict:
    """Return an ordered proposal, not an instruction to an input device."""
    level = state["level"]
    if type(level) is not int or not 1 <= level <= 10:
        raise ValueError("等级无效")
    blocked = set(state.get("blocked_cells", ()))
    roster = {}
    warnings = []
    for k, p in state.get("roster", {}).items():
        if k in blocked:
            continue
        if (
            k not in FIELD | BENCH
            or not isinstance(p, dict)
            or p.get("name") not in UNITS
            or p.get("stars") not in (1, 2, 3)
            or not p.get("confirmed", True)
        ):
            warnings.append(f"{k}身份或星级待核")
            blocked.add(k)
        else:
            roster[k] = p
    policy = state.get("policy") or {}
    routes = state.get("routes") or []
    core = set((state.get("plan") or {}).get("core", ()))
    if (
        not policy
        and not warnings
        and all(k in state for k in ("mode", "stage", "gold", "xp", "health", "shop"))
    ):
        econ = economic_plan(state)
        policy = econ["policy"]
        routes = econ["routes"]
        core = set(econ["core"])
    if routes:
        core.update(routes[0].get("core", ()))
    core.update(state.get("protect", ()))
    core.update(state.get("protected", ()))
    bonus = _bonuses(state)
    points = {k: _power(k, p, core, bonus, policy) for k, p in roster.items()}
    selected, score, method = _select(roster, level, points)
    chosen = set(selected)
    target = _positions(selected, roster, points, blocked)
    counts = trait_counts(roster[k] for k in selected)
    active = {
        t: dict(
            count=n,
            active=tier(t, n),
            next=min((x for x in TRAITS[t]["breakpoints"] if x > n), default=None),
        )
        for t, n in counts.items()
    }
    jobs, at, issue = _jobs(roster, chosen, target, level, blocked)
    if issue:
        warnings.append(issue)
    if not warnings:
        # Prefer a free slot that exists now. Never refer to the future
        # occupant of a bench cell as though a proposed swap already happened.
        current = {k: k for k in roster}
        sale = (
            _sale(state, roster, current, chosen, blocked, core, policy)
            if all(k in at or k in blocked for k in BENCH)
            else None
        )
        if sale:
            jobs.insert(0, sale)
        elif all(k in at or k in blocked for k in BENCH):
            warnings.append("满席但无明确闲牌，先复核备战席身份及持装")
    if (
        any(
            state.get(k) for k in ("stop_requested", "stale", "paused", "pending_merge")
        )
        or state.get("health") == 0
    ):
        warnings.append("局面已暂停或待核，停止后续动作")
        jobs = []
    if issue or len(roster) + len(
        set(state.get("roster", {})) & set(state.get("blocked_cells", ()))
    ) < len(state.get("roster", {})):
        jobs = []
    labels = "、".join(
        f"{v['active']}{t}" for t, v in sorted(active.items()) if v["active"] >= 2
    )
    return dict(
        advisory_only=True,
        forecast=state.get("phase") in ("combat", "battle"),
        target=target,
        traits=active,
        jobs=jobs,
        method=method,
        score=round(score, 2),
        warnings=warnings,
        summary=f"建议上场{len(target)}名，{labels or '按单卡和前后排补强'}。"
        + (warnings[0] if warnings else "逐步复核位置与持装。"),
    )
