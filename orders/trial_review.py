"""Composition and full-team reassignment checkpoints for verified solo snapshots."""

from __future__ import annotations
from copy import deepcopy
from .game_policy import review
from .gear_rotation import plan_rotation, next_step, receipt_ok
from .engine import UNITS


def normalize(s):
    goal = s.get("goal", {})
    return dict(
        s,
        reserve=goal.get("floor", goal.get("reserve", s.get("reserve", 0))),
        match_id=s.get("game_id", s.get("match_id")),
        targets=goal.get("targets", s.get("targets", [])),
        protect=goal.get("protect", s.get("protect", [])),
        blocked_cells=s.get("blocked", s.get("blocked_cells", ())),
    )


def checkpoint(s):
    # Only explicitly verified trial data can result in a transfer. Incomplete
    # frame hypotheses must never be sufficient to remove equipment.
    if (
        s.get("mode") != "trial"
        or s.get("own_board") is not True
        or s.get("confirmed") is not True
        or not s.get("ready")
        or s.get("phase") != "prepare"
        or s.get("drops")
        or len(s.get("shop") or []) != 5
        or any(
            s.get(k)
            for k in (
                "selected",
                "dragging",
                "pending_read",
                "off",
                "pending_merge",
                "stale",
                "unknowns",
                "offers",
                "stop_requested",
                "paused",
                "obscured",
            )
        )
    ):
        return {}
    s = normalize(s)
    if not s.get("pieces") or not all(
        p.get("name") in UNITS and p.get("stars") in (1, 2, 3)
        for p in s["pieces"].values()
    ):
        return {}
    advice = review(s)
    if advice["paused"]:
        return {"hold": "阵容状态未确认"}
    offers = advice["shop"]
    result = dict(review=advice)
    buy = offers["buy"]
    promotion = advice["lineup"]["promotion"]
    # Re-evaluate a newly available, relevant high-cost unit. Irrelevant unlocks
    # cannot suppress existing gear plans or force a detour from the current team.
    if (
        promotion
        and promotion["name"] in offers["unlocked"]
        and UNITS[promotion["name"]]["cost"] >= 4
    ):
        step = dict(
            op="swap" if promotion["outgoing"] else "move",
            src=promotion["src"],
            dst=promotion["dst"],
            name=promotion["name"],
        )
        if promotion["outgoing"]:
            step["other"] = promotion["outgoing"]
        return dict(
            result,
            priority=dict(
                owner="lineup",
                reason=f"{promotion['name']}可以保留关键羁绊，确认换人后复核装备",
                priority=99,
                steps=[step],
            ),
        )
    candidate = next((row for row in offers["offers"] if row["unlock_priority"]), None)
    if candidate:
        if not buy or buy["slot"] != candidate["slot"] or offers["unknown_slots"]:
            return dict(
                result,
                hold=f"{candidate['name']}符合当前阵容，刷新前复核空位、未知卡与预算",
            )
        return dict(
            result,
            priority=dict(
                owner="economy",
                reason=f"{buy['name']}匹配当前羁绊或目标，购入后重新比较阵容",
                priority=99,
                steps=[dict(op="buy", slot=buy["slot"], name=buy["name"])],
            ),
        )
    plan = plan_rotation(s)
    result["rotation"] = plan
    if plan["status"] == "planned" and plan["steps"][0]["op"] == "remove_all":
        result["next_transfer"] = next_step(plan, 0, s)
    return result


def continue_transfer(plan, index, state):
    current = normalize(deepcopy(state))
    if type(index) is not int or not 0 <= index < len(plan["steps"]):
        raise ValueError("拆装步骤越界")
    if index and not receipt_ok(plan, index - 1, current):
        return dict(status="recheck", step=None)
    step = next_step(plan, index, current)
    return dict(status="pending" if step else "recheck", step=step)
