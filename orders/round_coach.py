"""Ordinary-board priorities. Rebuild the shopping list on material state changes, not on D."""

from collections import Counter
from functools import lru_cache
from .engine import UNITS, ITEMS, CELLS, BENCH
from .gear_rotation import _fit


def stage(s):
    n = (s.get("stage") or "").partition("-")[0]
    return int(n) if n.isdigit() else 0


def high_route(s):
    m = s.get("macro_control") or {}
    plan = s.get("plan") or {}
    return not (plan.get("reroll") or m.get("focus") or m.get("early")) and (
        m.get("profile") in (8, 9, 10)
        or (plan.get("target_level") or 0) >= 8
        or (s.get("level") or 0) >= 8
    )


def core(s):
    return set(s.get("lineup_focus") or ()) | set(
        (s.get("plan") or {}).get("core") or ()
    )


def roles(s):
    return {n for n in core(s) if n in UNITS and UNITS[n]["cost"] >= 4}


@lru_cache(maxsize=256)
def _book(targets, primary, chase, owned, expensive, late, explicit=None):
    copies = Counter()
    for n, stars in owned:
        copies[n] += 3 ** (stars - 1)
    rows = {}
    goals = dict(explicit) if explicit is not None else None
    for n, u in UNITS.items():
        amount = copies[n]
        if goals is not None:
            goal = goals.get(n, 0)
        elif n in chase:
            goal = 9
        elif n in primary:
            goal = 3
        elif n in targets:
            goal = 1 if expensive and late and u["cost"] <= 2 else 3
        else:
            goal = 0
        priority = (
            0
            if amount >= goal
            else (
                120
                if amount % 3 == 2
                else 95
                if n in primary
                else 80
                if not amount
                else 55
            )
        )
        rows[n] = dict(goal=goal, owned=amount, cost=u["cost"], priority=priority)
    return rows


def purchase_table(s, wanted):
    owned = tuple(
        sorted(
            [(p["name"], p["stars"]) for p in s["roster"].values()]
            + [
                (name, 1)
                for name, count in (s.get("paid_reserve") or {}).items()
                for _ in range(count)
            ]
        )
    )
    unavailable = {w["name"] for w in s.get("unlock_windows") or () if w["expired"]}
    contract = (s.get("active_strategy") or {}).get("shop")
    if contract is not None:
        goals = tuple(
            sorted(
                (n, 3 ** (stars - 1))
                for n, stars in contract["target_stars"].items()
                if n not in unavailable
            )
        )
        return _book(
            frozenset(),
            frozenset(contract["must_buy"]),
            frozenset(),
            owned,
            False,
            False,
            goals,
        )
    limits = s.get("macro_control") or s.get("market_limits") or {}
    chase = set(s.get("chase") or ()) | set(limits.get("chase_names") or ())
    chase.update(s.get("guide_chase") or ())
    if (s.get("plan") or {}).get("reroll") and not chase:
        chase |= core(s)
    if limits.get("stop_chase"):
        chase.clear()
    targets = core(s) | set(wanted)
    if not s.get("guide_units") and stage(s) in (1, 2):
        targets.update(
            n
            for n in (s.get("popular_carries") or [])
            if n in UNITS
            and UNITS[n]["cost"] <= 2
            and any(p.get("name") == n for p in s["roster"].values())
        )
    if stage(s) >= 3:
        targets.update(s.get("guide_units") or ())
    if s.get("guide_units") and stage(s) >= 4 and high_route(s):
        # Do not return to early filler when a stronger replacement now fills its seat.
        field = {p["name"] for k, p in s["roster"].items() if k in CELLS}
        if len(field) >= min(7, s.get("level") or 7):
            targets = {
                n
                for n in targets
                if n in field
                or n in wanted
                or n in core(s)
                or UNITS.get(n, {}).get("cost", 0) >= 4
            }
    primary = {n for n in targets if n in UNITS and UNITS[n]["cost"] >= 4} | set(
        s.get("guide_carries") or ()
    )
    return _book(
        frozenset(targets - unavailable),
        frozenset(primary - unavailable),
        frozenset(chase - unavailable),
        owned,
        high_route(s),
        stage(s) >= 3,
    )


def priorities(s):
    """Guide-derived item requests. Explicit plans win over route estimates."""
    requests = s.get("item_goals") or (s.get("plan") or {}).get("gear") or {}
    return {
        n: [x for x in gs if x in ITEMS]
        for n, gs in requests.items()
        if n in UNITS and isinstance(gs, (list, tuple))
    }


def protected_parts(s):
    if s.get("mode") != "normal" or not s.get("normal_coordination"):
        return set()
    if (s.get("health") or 0) <= 25 or s.get("pressure") or (s.get("rank") or 0) >= 7:
        return set()
    bag = Counter(s.get("items") or [])
    wants = priorities(s)
    holds = set()
    for n, needs in wants.items():
        people = [
            p for k, p in s["roster"].items() if p.get("name") == n and k in CELLS
        ]
        if not people and stage(s) > 3:
            continue
        worn = [g for p in people for g in (p.get("gear") or [])]
        for item in needs[:2]:
            if item in worn or bag[item]:
                continue
            parts = ITEMS[item].get("components") or []
            holds.update(g for g in parts if bag[g] and bag[g] <= parts.count(g))
    return holds


def budget_for_item(s, score, use, target, result):
    """Reserve an essential part longer, release it under rising board pressure."""
    if s.get("mode") != "normal" or not s.get("normal_coordination"):
        return score
    goals = priorities(s)
    if result in goals.get(target, []):
        return score + 14
    if not set(use) & protected_parts(s):
        return score
    age = s.get("item_age_rounds") or {}
    if isinstance(age, dict):
        waited = max(
            [
                age.get(str(i), age.get(i, 0)) or 0
                for i, n in enumerate(s.get("items") or [], 1)
                if n in use
            ]
            + [0]
        )
    else:
        waited = age if type(age) is int else 0
    # Age erodes only the reservation premium. Never turn an incompatible recipe into a good one.
    premium = 31 if (s.get("health") or 0) > 60 else 18
    if (s.get("augment_rules") or {}).get("needs_clear"):
        premium = max(0, premium - 12)
    premium += 6 if stage(s) <= 3 else 0
    return score - max(0, premium - 4 * waited)


def carry_bonus(state, people):
    needs = priorities(state)
    result = {}
    for pos, p in people.items():
        n = p["name"]
        if pos not in CELLS or n not in roles(state):
            continue
        u = UNITS[n]
        if u["role"].endswith(("战士", "刺客")) and not needs.get(n):
            continue
        good = [g for g in (p.get("gear") or ()) if _fit(g, u["role"]) > 0]
        if len(good) < 2:
            result[pos] = min(14, 4 + (p["stars"] - 1) * 4 + 2 * (2 - len(good)))
    return result


def surplus_sale(s, watched, keep=()):
    """Only release known, ungeared reserves. A higher-tier unit always gets a separate review."""
    if not (
        s.get("normal_coordination")
        and (high_route(s) or s.get("new_loot_seats"))
        and s.get("mode") == "normal"
        and type(s.get("gold")) is int
        and (s["gold"] < 50 or len(set(s["roster"]) & set(BENCH)) >= 8)
        and s.get("phase") in ("prepare", "combat")
        and not s.get("pending_merge")
        and s.get("own_board")
        and not s.get("conflicts")
        and not s.get("pending_changes")
        and s.get("health")
        and (s.get("seconds_left") or 0) > 3
    ):
        return
    roster = s["roster"]
    combat = s["phase"] == "combat"
    if not combat and not s.get("roster_verified"):
        return
    if combat and not (s.get("ops") or {}).get("sell"):
        return
    if sum(UNITS[p["name"]]["slots"] for k, p in roster.items() if k in CELLS) < (
        s.get("level") or 0
    ):
        return
    watch = (
        set(watched)
        | core(s)
        | set(s.get("guide_keep") or ())
        | set(s.get("protected") or ())
        | set(s.get("protect") or ())
        | set(s.get("chase") or ())
    )
    held = Counter(p["name"] for p in roster.values())
    field = [p["name"] for k, p in roster.items() if k in CELLS]
    traits = Counter(t for n in set(field) for t in UNITS[n]["traits"])
    bench = set(BENCH) & set(roster)
    spare = sum(UNITS[roster[k]["name"]]["cost"] <= 2 for k in bench)
    candidates = []
    for k in sorted(bench):
        p = roster[k]
        n = p["name"]
        u = UNITS[n]
        if (
            p["stars"] != 1
            or not p.get("confirmed", True)
            or p.get("gear") != []
            or p.get("protected")
            or k in keep
            or k in watch
            or n in watch
            or n in (s.get("shop") or ())
            or k not in s.get("loc", {})
            or k in (s.get("uncertain") or ())
            or k in (s.get("anvil_slots") or ())
            or u["cost"] >= 4
            or held[n] > 1
            or (combat and k not in s["ops"].get("seats", ()))
        ):
            continue
        fresh = k in (s.get("new_loot_seats") or ())
        if not high_route(s) and not fresh:
            continue
        threshold = s["gold"] < 50 and (s["gold"] + u["cost"]) // 10 > s["gold"] // 10
        if not (
            fresh
            or threshold
            or len(bench) >= 8
            or (stage(s) >= 3 and spare > 2 and u["cost"] <= 2)
        ):
            continue
        if u["cost"] >= 3 and not (fresh or threshold or len(bench) >= 8):
            continue
        from .econ_comp import tier

        if any(
            tier(t, traits[t] + 1) > max(1, tier(t, traits[t])) for t in u["traits"]
        ):
            continue
        candidates.append((not threshold, not fresh, u["cost"], n, k))
    if candidates:
        _, old, price, n, k = min(candidates)
        return dict(
            kind="sell",
            name=n,
            src=k,
            stars=1,
            expected_price=price,
            follow_purchase=True,
            reason="回收非体系掉落" if not old else "收回闲置资金和席位",
        )


def trade_plan(s, table, floor, allowed):
    """Index a fresh shop using a cached policy. Stop on ambiguity or an unaffordable priority card."""
    shop = s.get("shop") or []
    if not (
        s.get("mode") == "normal"
        and s.get("normal_coordination")
        and len(shop) == 5
        and type(s.get("gold")) is int
        and s.get("health")
        and not s.get("locked")
        and not s.get("pending_merge")
        and not s.get("pending_changes")
        and not s.get("stop_requested")
        and s.get("own_board")
        and not s.get("stale")
    ):
        return
    combat = s.get("phase") == "combat"
    if combat:
        if not (s.get("ops") or {}).get("buy"):
            return
    elif s.get("phase") != "prepare" or not s.get("roster_verified"):
        return
    if (s.get("seconds_left") or 0) < 4 or not any(v in UNITS for v in shop):
        return
    rows = [
        (table[n]["priority"], -i, n)
        for i, n in enumerate(shop, 1)
        if n in table and table[n]["priority"]
    ]
    partial = not all(v in UNITS or v == "-" for v in shop)
    if partial and not (
        not combat
        and "?" in shop
        and all(v in UNITS or v in ("-", "?") for v in shop)
        and rows
        and max(rows)[0] >= 95
        and (s.get("bench_clear_slots") or 0) >= 2
        and s.get("geometry_verified")
        and s.get("field_verified")
    ):
        return
    if rows:
        _, i, n = max(rows)
        if not combat and not (s.get("ops") or {}).get("buy"):
            return
        if (
            table[n]["owned"] % 3 != 2
            and n not in roles(s)
            and n not in (s.get("guide_chase") or ())
        ):
            floor = max(floor, (s.get("macro_control") or {}).get("floor") or 0)
        if (
            "buy" in allowed
            and s["gold"] - table[n]["cost"] >= floor
            and (not combat or (s.get("free_seats") and s["ops"].get("buy")))
        ):
            return dict(
                kind="buy",
                slot=-i,
                name=n,
                merge=table[n]["owned"] % 3 == 2,
                cost=table[n]["cost"],
                reason="按预排表补主力",
                **({"follow_purchase": True} if partial else {}),
            )
        return
    if not (
        "roll" in allowed
        and (not combat or s["ops"].get("roll"))
        and (
            (stage(s) >= 4 and s.get("level", 0) in (8, 9, 10))
            or (s.get("verified_free") and (s.get("level") or 0) >= 5)
        )
        and len(set(BENCH) & (set(s["roster"]) | set(s.get("anvil_slots") or ()))) < 8
    ):
        return
    m = s.get("macro_control") or {}
    if s.get("verified_free") and any(
        v["priority"] and v["cost"] <= s["gold"] and (n in core(s) or v["owned"] > 0)
        for n, v in table.items()
    ):
        return dict(
            kind="roll",
            cost=0,
            planned=True,
            screen_free=True,
            free=True,
            reason="确认零费，优先用投资刷新",
        )
    if not m.get("paid") and s["health"] > 20 and not s.get("verified_free"):
        return
    if m.get("focus") or m.get("early"):
        return
    # Preserve interest when winning; spend more only with a direct upgrade or immediate danger.
    key = [
        v
        for n, v in table.items()
        if v["priority"] and n in roles(s) and v["owned"] >= 1
    ]
    if (
        s.get("health", 100) > 40
        and (s.get("macro_control") or {}).get("profile") == 9
        and s["level"] < 9
        and not m.get("weak")
    ):
        return
    if not key and s.get("guide_carries"):
        key = [
            table[n]
            for n in s["guide_carries"]
            if n in table and table[n]["priority"] and table[n]["cost"] == 4
        ]
    if not key:
        return
    reserve = max(
        floor,
        m.get("floor") or 0,
        s.get("reserve") or 0,
        0
        if s["health"] <= 20
        else 10
        if s["health"] <= 40
        else 30
        if s["health"] <= 65
        else 50,
    )
    if (
        s.get("alive_count") == 2
        and stage(s) >= 5
        and any(v["owned"] == 2 for v in key)
    ):
        # In a duel a single missing carry can justify spending through interest.
        # Retain explicit directives and the full price of the target.
        reserve = max(floor, s.get("reserve") or 0, 0 if s["health"] <= 25 else 5)
    if s.get("verified_free") and s["gold"] >= max(v["cost"] for v in key):
        return dict(
            kind="roll",
            cost=0,
            planned=True,
            screen_free=True,
            free=True,
            reason="确认零费，优先用投资刷新",
        )
    if s["gold"] >= reserve + 2 + max(v["cost"] for v in key):
        return dict(
            kind="roll", cost=2, reason="预留主力购买金，按表滚动刷新", planned=True
        )


def publish(port, s, info, folder, atomic):
    """Delta publication only. No model requests and no competing input queue."""
    if not (s.get("stage") and s.get("own_board") and not s.get("stale")):
        return
    guide = info.get("guide")
    if (
        not guide
        and not info.get("popular")
        and not info.get("guide_status")
        and s.get("phase") not in ("prepare", "combat")
    ):
        return
    snapshot = dict(
        status=info.get("guide_status", "候选"),
        unlock_windows=s.get("unlock_windows", []),
        guide=guide,
        top=info.get("popular", []) if not guide else [],
    )
    if snapshot != getattr(port, "published_route", None):
        atomic(folder / "lineup_guide.json", snapshot)
        port.published_route = snapshot
    if any(
        p.get("name") not in UNITS or p.get("stars") not in (1, 2, 3)
        for p in s["roster"].values()
    ):
        return
    market = getattr(port, "market_decision", None) or {}
    if not market.get("current"):
        market = {}
    watch = tuple(market.get("watch", ()))
    conditional = tuple(market.get("conditional", ()))
    table = purchase_table(s, [*port.wanted, *watch])
    key = (
        s["stage"],
        s.get("route_id"),
        port.floor,
        tuple(sorted(port.wanted)),
        watch,
        conditional,
    )
    if (
        getattr(port, "table_key", None) != key
        or getattr(port, "policy", None) is not table
    ):
        atomic(
            folder / "shop_policy.json",
            dict(
                stage=key[0],
                route=key[1],
                floor=key[2],
                table=table,
                watch=watch,
                conditional=conditional,
                must=[n for n, r in table.items() if r["priority"] >= 95],
                optional=[n for n, r in table.items() if 0 < r["priority"] < 95],
                pass_names=[
                    n
                    for n, r in table.items()
                    if not r["priority"] and n not in conditional
                ],
            ),
        )
        port.table_key = key
        port.policy = table
    if not (
        s.get("field_verified")
        and s.get("phase") == "prepare"
        and s.get("tray_visible")
    ):
        return
    holders = {
        k: [p["name"], p["stars"], p.get("gear")]
        for k, p in s["roster"].items()
        if k in CELLS
    }
    alerts = []
    for k in carry_bonus(s, s["roster"]):
        alerts.append(holders[k][0] + " 缺适配装备")
    if s.get("conflicts"):
        alerts.append("持装记录待复核")
    if s.get("anvil_slots"):
        alerts.append("备战席有未开的装备选择")
    if s.get("uncertain"):
        alerts.append("存在未确认格位")
    if len(set(s["roster"]) & set(BENCH)) >= 8:
        alerts.append("优先腾出备战席")
    report = dict(
        stage=key[0],
        holders=holders,
        items=s.get("items"),
        reserved=sorted(protected_parts(s)),
        alerts=alerts,
        augment_rules=s.get("augment_rules"),
        remover_charges=s.get("remover_charges"),
    )
    if report != getattr(port, "last_report", None):
        atomic(folder / "round_review.json", report)
        port.last_report = report
