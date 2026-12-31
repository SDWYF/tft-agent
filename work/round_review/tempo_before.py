"""Offline time-budgeted shortlist. A proposal is discarded after a new observation."""

from __future__ import annotations


def schedule(state, jobs, *, step_ms=5300, margin=1.2):
    """Knapsack over small, mutually compatible tasks; only the first one is current."""
    if state.get("stale") or state.get("paused") or state.get("stop_requested"):
        return []
    left = state.get("seconds_left")
    budget = min(
        8,
        max(
            0,
            int(((left if left is not None else 24) - margin) * 1000 / max(step_ms, 1)),
        ),
    )
    if not budget:
        return []
    blocked = set(state.get("blocked", []))
    protected = state.get("protected", [])
    hp = state.get("health", 100)
    urgent = state.get("pressure") or (
        state.get("mode") == "normal"
        and (hp <= 30 or state.get("rank", 1) >= 7 and hp < 45)
    )
    used = len([q for q in state.get("roster", {}) if q.startswith("b")])
    free = max(0, 9 - used)
    cash = state.get("gold") or 0
    rows = []
    for raw in jobs:
        j = dict(raw)
        k = j["kind"]
        if k in blocked or j.get("name") in blocked:
            continue
        if k == "sell" and (j.get("name") in protected or not j.get("name")):
            continue
        if k == "buy" and free == 0 and not j.get("merge"):
            continue
        if k == "equip" and state.get("failed_gear", {}).get(str(j.get("pos")), 0) >= 2:
            continue
        calls = j.get("steps") or {
            "move": 2,
            "sell": 2,
            "equip": 2,
            "reforge": 2,
            "refresh": 1,
            "level": 1,
        }.get(k, 1)
        if calls > budget or not j.get("confirmed", True):
            continue
        value = min(88, max(1, int(j.get("priority", 40))))
        if k == "sell" and free == 0:
            value = 220
        if k == "buy" and j.get("merge"):
            value = 140
        if k in ("choose", "refresh"):
            value = 250
        if k == "equip":
            value += min(
                40,
                10
                * int(
                    state.get("item_age_rounds", 0)
                    if isinstance(state.get("item_age_rounds"), int)
                    else 0
                ),
            )
        if k == "level" and not j.get("deploy") and not j.get("power"):
            continue
        if urgent and k in ("equip", "buy", "move"):
            value += 18
        if k == "scout" and (
            state.get("phase") != "combat"
            or state.get("pending")
            or not state.get("own_board", True)
        ):
            continue
        rows.append(dict(j, steps=calls, value=value))
    rows.sort(key=lambda j: -j["value"])
    if not rows:
        return []
    # Allow just one task that mutates a given cell, inventory or shop.
    dp = {(0, 0, frozenset()): (0, [])}
    for j in rows[:12]:
        exc = {
            x for x in (j.get("src"), j.get("dst"), j.get("pos"), j.get("group")) if x
        }
        if j["kind"] in ("equip", "reforge"):
            exc.add("tray")
        if j["kind"] in ("buy", "roll", "level"):
            exc.add("market")
        cost = j.get("cost", 0) or 0
        for (t, c, keys), (val, path) in list(dp.items()):
            if t + j["steps"] > budget or c + cost > cash or keys.intersection(exc):
                continue
            new = (t + j["steps"], c + cost, keys.union(exc))
            if new not in dp or val + j["value"] > dp[new][0]:
                dp[new] = (val + j["value"], path + [j])
    best = max(dp.values(), key=lambda a: a[0])[1]
    if best and best[0]["kind"] == "scout" and any(j["kind"] != "scout" for j in best):
        best = [j for j in best if j["kind"] != "scout"]
    return best


def shortlist(s, result):
    jobs = []
    if result.get("choice"):
        choice = result["choice"]
        if choice["action"] in ("choose", "refresh"):
            jobs.append(
                dict(
                    kind=choice["action"],
                    slot=choice["slot"],
                    priority=150,
                    reason=choice["reason"],
                )
            )
        return schedule(s, jobs)
    if s.get("menu") or s.get("dragging") or not s.get("own_board", True):
        return []
    book = result.get("book", {})
    e = book.get("economy", {})
    if s.get("phase") == "prepare":
        for j in result.get("formation", {}).get("jobs", []):
            jobs.append(j)
        for j in result.get("shop", []):
            jobs.append(
                dict(j, kind="buy", priority=80 if j["action"] == "buy" else 50)
            )
        if e.get("level_now"):
            jobs.append(
                dict(
                    kind="level",
                    priority=74,
                    cost=e["level_cost"],
                    power=e.get("next_power"),
                    deploy=e.get("deploy"),
                    reason=e["reason"],
                )
            )
        if result.get("loot", {}).get("input_request"):
            jobs.append(
                dict(kind="loot", priority=73, point=result["loot"]["route"][0])
            )
        if e.get("decision") in ("free_roll", "roll") and not book.get("unknown_slots"):
            jobs.append(
                dict(
                    kind="roll",
                    cost=0 if e["decision"] == "free_roll" else e["reroll_cost"],
                    priority=48,
                    reason=e["reason"],
                )
            )
        jobs.extend(result.get("gear_jobs") or [])
    if (
        s.get("phase") == "combat"
        and s.get("allow_scout")
        and not jobs
        and not s.get("offers")
    ):
        jobs.append(
            dict(
                kind="scout",
                steps=2,
                priority=2,
                reason="查看一个已知竞争对手，再回己方棋盘",
            )
        )
    return schedule(s, jobs, step_ms=s.get("step_ms", 5300))
