"""Three-shop S19 planning model. No live client, simulation inputs or predictions of wins.

The event is joint acquisition of target copies, not winning or successfully
deploying the units. Prices and reserves are shared across the whole team.
Unknown unlocks and unsupported special pools suppress the combined figure.
"""

from __future__ import annotations

from collections import Counter
from functools import lru_cache
from math import comb, prod

import tft
from .engine import NEED, RULE, UNITS

_TABLE = tft.tab()
_RATES = {int(k): tuple(v) for k, v in _TABLE["shop_pct"].items()}
_POOL = {int(k): v for k, v in _TABLE["pool"].items()}
_LIMIT = {name: _POOL[v["cost"]]["copies"] for name, v in UNITS.items()}
_STD = "三轮自然店，按当前可用金，不预支收入。近似抽样，非实测胜率。"


def _int(v, default=0, low=0):
    return v if type(v) is int and v >= low else default


def _empty(why):
    return dict(
        gain=0.0,
        probability=None,
        budget=0,
        level=None,
        natural_shops=0,
        rolls=0,
        purchase_reserve=0,
        targets=[],
        pending_unlock=[],
        caveats=[why],
    )


@lru_cache(maxsize=12288)
def _tail(levels, rolls, tier, left, pool, need):
    """Conservative last-copy share, averaged across the three shop levels."""
    if need <= 0:
        return 1.0
    if left < need:
        return 0.0
    shops = len(levels) + rolls
    n = shops * 5
    if n < need:
        return 0.0
    weight = (
        sum(_RATES[lv][tier - 1] for lv in levels)
        + rolls * _RATES[levels[-1]][tier - 1]
    )
    p = (weight / (100 * shops)) * (left - need + 1) / max(pool, left)
    if p <= 0:
        return 0.0
    # Small upper tails lose precision under subtraction. Keep very small
    # values as an interval in the public description rather than exact odds.
    if p >= 1:
        return 1.0
    q = 1 - sum(comb(n, k) * p**k * (1 - p) ** (n - k) for k in range(need))
    if q > 1e-7:
        return q
    # An attainable but rare event must not be labelled as impossible.
    return sum(comb(n, k) * p**k * (1 - p) ** (n - k) for k in range(need, n + 1))


def _levels(lv, xp, cap, gain, natural, clicks):
    if xp is None:
        return (lv,) * 3
    xp += clicks * gain
    out = []
    for _ in range(3):
        xp += natural
        while lv < 10 and xp >= cap:
            xp -= cap
            lv += 1
            cap = NEED[lv]
        out.append(lv)
    return tuple(out)


def _plan(specs, levels, cash, paid_xp, reroll_cost, freebies):
    funds = cash - paid_xp
    full_possible = True
    search = False
    allocated = []
    for name, have, goal, available, cost, left, pool, weight, blocked in specs:
        # Keep enough to pay for a useful intermediate star if the final
        # milestone is unaffordable. Incomplete milestones reserve no cash.
        steps = [g for g in (1, 3, 9) if have < g <= goal]
        target = next(
            (
                g
                for g in reversed(steps)
                if not blocked
                and g - have <= left + available
                and (g - have) * cost <= funds
            ),
            have,
        )
        funds -= (target - have) * cost
        allocated.append(target)
        full_possible &= target == goal
        search |= target > have + available and any(
            _RATES[lv][cost - 1] for lv in levels
        )
    rolls = funds // reroll_cost if search else 0
    gain = 0.0
    chances = []
    rows = []
    for spec, target in zip(specs, allocated):
        name, have, goal, available, cost, left, pool, weight, blocked = spec
        if goal <= have:
            continue
        chance = None if blocked else 0.0
        if target > have:
            q = _tail(
                levels, rolls + freebies, cost, left, pool, target - have - available
            )
            if target == goal:
                chance = q
            # First copy for an open slot, upgrading to two, then chasing
            # three are distinct improvements. Never credit the same hit twice.
            prev = 0.0
            for mark, importance in ((1, 0.45), (3, 1.0), (9, 1.6)):
                if have < mark <= target:
                    p = _tail(
                        levels,
                        rolls + freebies,
                        cost,
                        left,
                        pool,
                        mark - have - available,
                    )
                    gain += (importance - prev) * weight * p
                    prev = importance
        if chance is not None:
            chances.append(chance)
        rows.append(
            dict(
                name=name,
                owned=have,
                goal=goal,
                funded=target - have,
                visible=available,
                remaining=left,
                probability=None if chance is None else float(f"{chance:.2g}"),
            )
        )
    probability = prod(chances) if full_possible else 0.0
    return dict(
        level=levels[-1],
        shop_levels=levels,
        rolls=rolls,
        upgrade_cost=paid_xp,
        free_rolls=freebies if search else 0,
        purchase_reserve=cash - paid_xp - funds,
        gain=min(15.0, gain),
        probability=probability,
        targets=rows,
    )


def forecast(s, *, core, goals, chase, budget=30):
    """Estimate a bounded three-round shopping opportunity, never issue an action.

    core wants two stars, chase three, other goals one copy. Pass only
    directly observed living-opponent counts via verified_enemy_copies.
    A trait overlap is not a holding. Unknown XP fixes the current level.
    """
    level, gold = s.get("level"), s.get("gold")
    if (
        s.get("mode", "normal") != "normal"
        or s.get("set", 19) not in (19, "19", "S19")
        or type(level) is not int
        or not 1 <= level <= 10
        or type(gold) is not int
        or gold < 0
        or type(budget) is not int
        or not 0 <= budget <= 200
        or not isinstance(s.get("roster"), dict)
    ):
        return _empty("模式、赛季、名单或预算信息不足")
    core, chase = set(core), set(chase)
    names = set(goals) | core | chase
    if not names or not names.issubset(UNITS):
        return _empty("无有效目标或存在未知弈子")
    own = Counter()
    for piece in s["roster"].values():
        if not isinstance(piece, dict) or piece.get("confirmed") is False:
            continue
        n, stars = piece.get("name"), piece.get("stars")
        if n in UNITS and type(stars) is int and 1 <= stars <= 3:
            own[n] += 3 ** (stars - 1)
    seen = Counter(n for n in s.get("shop") or () if n in UNITS)
    enemy = s.get("verified_enemy_copies")
    enemy = (
        {k: v for k, v in enemy.items() if k in UNITS and type(v) is int and v >= 0}
        if isinstance(enemy, dict)
        else {}
    )
    available = set(s.get("unlocked") or ()) | set(own) | set(seen)
    cash = min(budget, max(0, gold - _int(s.get("reserve"))))
    removed = Counter()
    for n in set(own) | set(enemy):
        removed[UNITS[n]["cost"]] += own[n] + enemy.get(n, 0)
    specs = []
    pending = []
    unsupported = []
    for n in sorted(names):
        u = UNITS[n]
        cost = u["cost"]
        goal = 9 if n in chase else 3 if n in core else 1
        have = own[n]
        if have >= goal:
            continue
        visible = min(goal - have, seen[n])
        left = _LIMIT[n] - have - enemy.get(n, 0) - visible
        locked = bool(u.get("unlock") and n not in available)
        special = left < 0 or (cost > 5 and visible < goal - have)
        if locked:
            pending.append(n)
        if special:
            unsupported.append(n)
        pool = _POOL[cost]["all"] - removed[cost] - visible
        primary = n in core or n in chase
        weight = (1.9 if primary else 1.0) * (0.9 + 0.35 * min(5, cost))
        specs.append(
            (
                n,
                have,
                goal,
                visible,
                cost,
                max(0, left),
                pool,
                weight,
                locked or special,
            )
        )
    # Reserve only eligible goals. Within role, near completions and visible
    # cards win ties, then higher impact. Lexical final tie keeps replays stable.
    primary_names = core | chase
    specs.sort(
        key=lambda v: (v[0] not in primary_names, -(v[3] > 0), v[2] - v[1], -v[7])
    )
    xp = s.get("xp")
    cap = _int(s.get("xp_needed"), NEED[level], 1)
    if level == 10 or type(xp) is not int or not 0 <= xp < cap:
        xp = None
    gain = _int(s.get("xp_gain"), RULE["buy_xp_gain"], 1)
    natural = _int(s.get("natural_xp"), RULE["natural_xp"])
    price = _int(s.get("xp_cost"), RULE["buy_xp_cost"], 1)
    reroll = _int(s.get("reroll_cost"), RULE["reroll_cost"], 1)
    free = min(30, _int(s.get("free_rolls")))
    plans = []
    for clicks in (0, (cap - xp + gain - 1) // gain if xp is not None else None):
        if clicks is None or clicks * price > cash:
            continue
        levels = _levels(level, xp, cap, gain, natural, clicks)
        plans.append(_plan(specs, levels, cash, clicks * price, reroll, free))
    best = max(plans, key=lambda q: (q["gain"], q["probability"], -q["upgrade_cost"]))
    notes = [_STD, "采用同费全池及已核实扣减，按单卡机会近似联合概率。"]
    if not enemy:
        notes.append("缺对手实持张数，未从同行羁绊推断。")
    if xp is None and level < 10:
        notes.append("当前经验未知，按原等级估计。")
    if pending or unsupported:
        best["probability"] = None
        notes.append("含未解锁、特殊费用或池数冲突，整阵概率留空。")
    else:
        p = best["probability"]
        best["probability"] = float(f"{p:.2g}")
        best["probability_band"] = (
            "预算、等级或卡池不可达"
            if p == 0
            else "低于1%"
            if p < 0.01
            else "1%至10%"
            if p < 0.1
            else "10%至30%"
            if p < 0.3
            else "30%至60%"
            if p < 0.6
            else "60%至90%"
            if p < 0.9
            else "90%以上"
        )
    best.update(
        gain=round(best["gain"], 3),
        budget=cash,
        current_level=level,
        natural_shops=3,
        pending_unlock=pending,
        unsupported=unsupported,
        caveats=notes,
    )
    return best
