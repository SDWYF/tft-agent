"""One versioned market decision per observation, independent of the formation worker."""

from .engine import UNITS
from .round_coach import purchase_table, stage


def stamp(s):
    return (
        s.get("stage"),
        s.get("phase"),
        s.get("route_id"),
        s.get("level"),
        s.get("gold"),
        s.get("health"),
        tuple(s.get("shop") or ()),
        tuple(
            sorted(
                (p.get("name") or "", p.get("stars") or 0)
                for p in (s.get("roster") or {}).values()
            )
        ),
        tuple(sorted((s.get("paid_reserve") or {}).items())),
    )


def snapshot(s, book):
    """Compact view delivered in the same revision as the market worker output."""
    paths = book.get("routes") or []
    return dict(
        key=stamp(s),
        economy=book.get("economy") or {},
        shop=book.get("shop") or [],
        core=book.get("core") or [],
        options=(paths[0].get("missing") or [])[:3] if paths else [],
        planned=[
            n
            for n in s.get("shop", [])
            if ((book.get("policy") or {}).get(n) or {}).get("action") == "buy"
        ],
    )


def resolve(s, view, wanted, floor, allowed):
    """Return one actionable trade, its protected slots and a reason for waiting.
    The equipment, board and scout workers are not prerequisites for this decision.
    """
    contract = (s.get("active_strategy") or {}).get("shop")
    frame = view.get("market_frame")
    # A complete policy can be evaluated from current evidence even before
    # the advisory market worker returns. Never use an old worker snapshot.
    if contract is not None:
        frame = snapshot(s, {})
    current = frame is not None and frame.get("key") == stamp(s)
    reasons = []
    result = dict(
        current=current,
        protected=[],
        watch=[],
        conditional=[],
        block="",
        job=None,
        skips=reasons,
    )
    if not current:
        result["block"] = "商店结果更新中"
        return result
    shop = s.get("shop") or []
    econ = frame["economy"]
    ops = s.get("ops") or {}
    cash = s.get("gold")
    phase = s.get("phase")
    limits = s.get("macro_control") or s.get("market_limits") or {}
    hard = max(floor, s.get("reserve") or 0, limits.get("invest_floor") or 0)
    target = list(
        dict.fromkeys(
            [
                *wanted,
                *frame["core"],
                *(s.get("lineup_focus") or []),
                *(econ.get("roll_targets") or []),
            ]
        )
    )
    table = purchase_table(s, target)
    watch = [n for n in target if n in table and table[n]["priority"]]
    result["watch"] = watch
    # The displayed conditional list and the final veto use the same shop recommendations.
    conditional = list(
        dict.fromkeys(
            [
                *frame["options"],
                *(
                    j.get("name")
                    for j in frame["shop"]
                    if j.get("action") == "buy"
                    and (j.get("merge") or j.get("cost", 0) >= 3)
                ),
            ]
        )
    )
    result["conditional"] = [n for n in conditional if n not in watch and n in UNITS]
    if (
        phase not in ("prepare", "combat", "unknown")
        or len(shop) != 5
        or type(cash) is not int
        or not s.get("level")
        or not s.get("health")
        or not s.get("own_board")
        or not s.get("geometry_verified")
        or s.get("dragging")
        or s.get("paused")
        or s.get("user_takeover")
        or s.get("stop_requested")
        or s.get("stale")
        or s.get("locked")
        or view.get("hold")
        or view.get("error")
    ):
        result["block"] = "商店不可用或局面已切换"
        return result
    space = (
        (s.get("bench_clear_slots") or 0)
        if phase == "prepare"
        else len(s.get("free_seats") or ())
    )
    result["usable"] = True
    if contract is not None:
        from .rolling_strategy import contract_trade

        return contract_trade(s, table, result, hard, allowed, space)
    frame_rows = {j.get("slot"): j for j in frame["shop"]}
    picks = []
    for i, name in enumerate(shop, 1):
        if name not in table:
            continue
        item = table[name]
        row = frame_rows.get(i, {})
        if row.get("name") != name:
            row = {}
        priority = item["priority"]
        # The candidate branch may introduce a unit outside the fixed guide.
        # A single missing five-cost at the end of a mature route may
        # complete it now. Never break an explicit cash or augment floor.
        closer = s["level"] >= 9 and stage(s) >= 5 and frame["options"] == [name]
        flex = (
            name in frame.get("planned", ())
            and name in frame["options"]
            and item["cost"] == 5
            and not item["owned"]
            and s["level"] >= 8
            and (closer or (s.get("health") or 100) <= 40)
            and not econ.get("level_now")
            and cash - item["cost"] >= max(hard, (econ.get("reserve") or 0) - 5)
        )
        optional = bool(
            (row.get("action") == "buy" or flex)
            and not priority
            and item["goal"] == 0
            and name in result["conditional"]
        )
        if not (priority or optional):
            if name in result["conditional"] or name in target:
                reasons.append(
                    [
                        name,
                        row.get("reason")
                        or ("已满足持有目标" if item["goal"] else "未满足候选条件"),
                    ]
                )
            continue
        cost = item["cost"]
        merge = item["owned"] % 3 == 2 and not (s.get("paid_reserve") or {}).get(name)
        reserve = hard
        if optional:
            if not flex:
                reserve = max(reserve, econ.get("reserve") or 0)
        elif name not in wanted and priority < 95 and not merge:
            reserve = max(reserve, limits.get("floor") or 0)
        if cash - cost < reserve:
            reasons.append([name, f"购买后低于{reserve}金"])
            if (priority >= 95 or name in wanted) and cash >= cost:
                result["protected"].append(i)
            continue
        if (s.get("paid_reserve") or {}).get(name):
            if priority:
                result["protected"].append(i)
            reasons.append([name, "同名刚成交，等待落位"])
            continue
        if priority >= 80 or name in wanted or optional or row.get("action") == "buy":
            result["protected"].append(i)
        if not (
            (
                space > 0
                and (
                    phase != "prepare"
                    or s.get("roster_verified")
                    or space >= 2
                    or (optional and not flex)
                    or priority >= 95
                )
            )
            or (phase == "prepare" and merge and s.get("roster_verified"))
        ):
            reasons.append([name, "无已确认空位"])
            continue
        if "?" in shop and (priority < 95 or space < 2 or phase != "prepare"):
            continue
        if "buy" not in allowed and not ("want" in allowed and name in wanted):
            continue
        if row.get("action") == "skip" and not (
            priority >= 95 or name in wanted or merge or flex
        ):
            continue
        picks.append(
            (
                priority or 60,
                -i,
                dict(
                    kind="buy",
                    name=name,
                    slot=i,
                    cost=cost,
                    merge=bool(merge),
                    follow_purchase=True,
                    reason=row.get("reason")
                    if row.get("action") == "buy"
                    else "低血补强或补齐阵容，最多让一档利息"
                    if flex
                    else "按本店预排目标补牌",
                ),
            )
        )
    if picks and ops.get("buy"):
        result["job"] = max(picks)[2]
        return result
    if result["protected"]:
        result["block"] = (
            "保留本店 "
            + "、".join(shop[i - 1] for i in result["protected"])
            + "，等待成交条件"
        )
        return result
    if "?" in shop or not all(n in UNITS or n == "-" for n in shop):
        result["block"] = "商店有未确认格，仅处理已识别的关键牌"
        return result
    if "roll" not in allowed or phase not in ("combat", "prepare"):
        result["block"] = "当前未开放刷新"
        return result
    deadline = next(
        (
            w
            for w in s.get("unlock_windows") or ()
            if w["last_round"] and w["remaining"] and w["client_verified"]
        ),
        None,
    )
    if (
        not (ops.get("roll") if phase == "combat" else ops.get("buy"))
        or (s.get("seconds_left") or 0) <= 4
    ):
        result["block"] = "等待商店稳定或剩余时间不足"
        return result
    if deadline and s.get("confirmed_route") == s.get("route_id") and s.get("route_id"):
        free = bool(s.get("verified_free"))
        # Spend only for a verified unlock count, never on community text alone.
        reserve = max(hard, limits.get("floor") or 0)
        cost = 2 * (deadline["remaining"] - int(free))
        if space and cash >= reserve + cost and (s.get("roll_price") == 2 or free):
            result["job"] = dict(
                kind="roll",
                planned=True,
                cost=0 if free else 2,
                free=free,
                screen_free=free,
                reason=deadline["notice"],
                targets=[deadline["name"]],
            )
            return result
        result["block"] = deadline["notice"] + "，先核实空位、价格与预算"
        return result
    if econ.get("decision") not in ("roll", "free_roll"):
        result["block"] = econ.get("reason") or "本轮无刷新预算"
        return result
    goals = [
        n for n in econ.get("roll_targets") or () if n in table and table[n]["priority"]
    ]
    if not goals:
        result["block"] = "搜牌目标已满足或已变更"
        return result
    if phase == "combat" and not space:
        result["block"] = "战斗中没有确认空位"
        return result
    if (
        phase == "prepare"
        and not space
        and not any(table[n]["owned"] % 3 == 2 for n in goals)
    ):
        result["block"] = "先腾出备战席"
        return result
    free = bool(s.get("verified_free"))
    ticket = max(UNITS[n]["cost"] for n in goals)
    reserve = max(hard, econ.get("reserve") or 0)
    if not free and (
        (econ.get("roll_budget") or 0) < 2
        or cash - 2 < reserve + ticket
        or (limits.get("paid") is False and not econ.get("pressure"))
    ):
        result["block"] = "保留经济底线及目标购入金"
        return result
    if cash < ticket + hard:
        result["block"] = "保留目标购入金"
        return result
    result["job"] = dict(
        kind="roll",
        planned=True,
        cost=0 if free else 2,
        free=free,
        screen_free=free,
        reason=econ.get("reason") or "按经济预算刷新",
        targets=goals,
    )
    return result
