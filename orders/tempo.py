"""One read-only schedule for the decision queue, first task and dashboard."""

from __future__ import annotations
from math import isfinite
from .loot_ahead import arbitrate

OWNERS = {
    "buy": "shop",
    "roll": "shop",
    "level": "level",
    "move": "formation",
    "sell": "bench",
    "equip": "gear",
    "reforge": "gear",
    "choose": "choice",
    "refresh": "choice",
    "loot": "loot",
    "scout": "scout",
    "carousel": "carousel",
}


def blocked_reason(s, gate=None):
    gate = gate or {}
    for key, why in (
        ("stop_requested", "已停止"),
        ("paused", "已暂停"),
        ("busy", "已有任务在处理"),
    ):
        if gate.get(key) or s.get(key):
            return why
    if s.get("stale") or (s.get("age_ms") or 0) > 360:
        return "观测已过期"
    if s.get("health") == 0 or s.get("phase") == "result":
        return "已结算"
    if s.get("pending_merge") or s.get("pending_changes"):
        return "等待合星或变动确认"
    if s.get("dragging") or s.get("selected"):
        return "等待当前选择结束"
    if s.get("detail_open") or (
        isinstance(s.get("detail"), dict)
        and (s["detail"].get("name") or s["detail"].get("open"))
    ):
        return "详情遮挡，等待复核"
    if any(s.get(k) for k in ("occluded", "blocked_view", "pending_read")):
        return "局面待复核"
    if s.get("own_board") is False and not s.get("carousel"):
        return "非己方棋盘"
    if (
        s.get("mode") == "normal"
        and str(s.get("stage", "")).endswith("-4")
        and not s.get("carousel")
    ):
        import tft

        if tft.tab()["schedule"].get(s.get("stage")) == "Carousel":
            return "选秀中，等待放行与装备观测"
    return None


def cost_steps(j, equip_steps=2):
    k = j["kind"]
    if k == "equip":
        return max(1, len(j.get("slots") or [])) * max(2, equip_steps)
    return {"move": 2, "sell": 2, "reforge": 2, "scout": 2}.get(k, 1)


def _bench_full(s):
    if type(s.get("bench_clear_slots")) is int and s["bench_clear_slots"] == 0:
        return True
    cells = set(s.get("roster", {})) | set(s.get("blocked_cells", ()))
    return all("b" + str(i) in cells for i in range(1, 10))


def purchase_window(s, j):
    """Serializable evidence attached to a proposed shop slot, never a command."""
    return dict(
        stage=s.get("stage"),
        slot=j.get("slot"),
        name=j.get("name"),
        shop=list(s.get("shop") or []),
        gold=s.get("gold"),
        level=s.get("level"),
        cost=j.get("cost"),
    )


def purchase_issue(s, j):
    """Recheck a proposal against a *new* observation, including shop rerolls."""
    window = j.get("window")
    if not window or not s.get("stage") or window.get("stage") != s["stage"]:
        return "回合已变或未知"
    i = j.get("slot")
    shop = s.get("shop") or []
    if (
        len(shop) != 5
        or type(i) is not int
        or not 1 <= i <= 5
        or shop[i - 1] in (None, "?", "-", "")
        or shop[i - 1] != j.get("name")
    ):
        return "卡槽或卡名已变"
    if window != purchase_window(s, j):
        return "商店、等级或余额已变"
    if s.get("phase") != "prepare" or blocked_reason(s):
        return "当前画面不可购牌"
    cost = j.get("cost")
    if (
        type(cost) is not int
        or cost < 0
        or type(s.get("gold")) is not int
        or s["gold"] < cost
    ):
        return "价格或余额待核"
    if _bench_full(s) and not j.get("merge"):
        return "备战席已满"
    left = s.get("seconds_left")
    if left is None:
        if s.get("clock_required"):
            return "回合计时未确认"
    elif left < s.get("step_ms", 5300) / 1000 + 1.2:
        return "回合时间不足"
    return None


def _valid_job(s, j):
    k = j["kind"]
    if k not in OWNERS or not j.get("confirmed", True):
        return False
    roster = s.get("roster", {})
    if k in ("move", "sell"):
        p = roster.get(j.get("src"), {})
        if (
            not p.get("name")
            or p["name"] != j.get("name")
            or p.get("stars") != j.get("stars")
            or not p.get("confirmed", True)
        ):
            return False
        if k == "sell":
            protected = set(s.get("protected", ())) | set(s.get("protect", ()))
            if (
                not j["src"].startswith("b")
                or p["stars"] != 1
                or p.get("gear") != []
                or p.get("protected")
                or p.get("temporary")
                or p["name"] in protected
                or p["name"] in s.get("shop", ())
                or sum(q.get("name") == p["name"] for q in roster.values()) > 1
            ):
                return False
        elif (
            not j.get("dst")
            or j["dst"] == j.get("src")
            or (
                j["dst"] in roster
                and all(
                    p.get(k) == roster[j["dst"]].get(k)
                    for k in ("name", "stars", "gear")
                )
            )
            or j["dst"] in s.get("blocked_cells", ())
            or roster.get(j["dst"], {}).get("name") != j.get("other")
        ):
            return False
    if k in ("equip", "reforge"):
        p = roster.get(j.get("pos"), {})
        if (
            not p.get("name")
            or not p.get("confirmed", True)
            or p.get("name") != j.get("target")
            or p.get("stars") != j.get("stars")
            or p.get("gear") is None
            or p.get("gear") != j.get("expected_gear")
        ):
            return False
        slots = j.get("slots", [])
        items = s.get("items") or []
        if (
            not slots
            or any(i in (s.get("rejected_slots") or ()) for i in slots)
            or len(set(slots)) != len(slots)
            or any(
                type(i) is not int
                or not 1 <= i <= len(items)
                or items[i - 1] in ("?", None)
                for i in slots
            )
            or [items[i - 1] for i in slots] != j.get("use")
        ):
            return False
        if s.get("failed_gear", {}).get(j["pos"], 0) >= 2:
            return False
    if k == "buy":
        shop = s.get("shop", [])
        if "clear_slots_required" in j and (
            type(s.get("bench_clear_slots")) is not int
            or s["bench_clear_slots"] != j["clear_slots_required"]
        ):
            return False
        i = j.get("slot")
        if (
            type(i) is not int
            or not 1 <= i <= len(shop)
            or shop[i - 1] != j.get("name")
        ):
            return False
        if "window" in j and purchase_issue(s, j):
            return False
        if _bench_full(s) and not j.get("merge"):
            return False
    if k == "level" and not (j.get("deploy") or j.get("power")):
        return False
    if k == "scout" and (
        s.get("phase") != "combat" or s.get("pending") or not s.get("own_board", True)
    ):
        return False
    return True


def schedule(state, jobs, *, step_ms=5300, margin=1.2, gate=None):
    """Bounded knapsack on valid independent tasks. No credit for projected sale cash."""
    if blocked_reason(state, gate):
        return []
    left = state.get("seconds_left")
    if left is None:
        if state.get("clock_required"):
            return []
        left = 24
    if (
        not all(
            type(x) in (int, float) and isfinite(x) for x in (left, step_ms, margin)
        )
        or step_ms <= 0
        or margin < 0
    ):
        return []
    budget = min(8, int((left - margin) * 1000 / step_ms))
    if budget < 1:
        return []
    blocked = set(state.get("blocked", ()))
    hp = state.get("health") if state.get("health") is not None else 100
    urgent = state.get("pressure") or (
        state.get("mode") == "normal"
        and (hp <= 30 or (state.get("rank") or 1) >= 7 and hp < 45)
    )
    full = _bench_full(state)
    cash = state.get("gold") or 0
    rows = []
    for raw in jobs:
        j = dict(raw)
        k = j["kind"]
        if k in blocked or j.get("name") in blocked or not _valid_job(state, j):
            continue
        if (gate or {}).get("owner") not in (None, "", OWNERS[k]):
            continue
        calls = max(j.get("steps") or 1, cost_steps(j, state.get("equip_steps", 2)))
        if (
            calls > budget
            and k == "equip"
            and urgent
            and state.get("mode") == "normal"
            and state.get("equip_steps") == 3
            and budget >= 3
            and not j.get("steps")
            and len(j["slots"]) == 2
            and len(j["expected_gear"]) < 3
        ):
            from .choice_ahead import BASIC, REGULAR, RECIPES

            name = j.get("name")
            if (
                name in REGULAR
                and name != "窃贼手套"
                and sorted(j["use"]) == sorted(RECIPES[name])
                and not set(j["expected_gear"]).intersection(BASIC)
                and all(g in BASIC - {"金铲铲", "金锅锅"} for g in j["use"])
            ):
                first, other = j["use"]
                j.update(
                    name=first,
                    slots=j["slots"][:1],
                    use=[first],
                    planned_item=name,
                    reason=f"先给{first}，确认后重新定位{other}合{name}",
                )
                calls = 3
        if calls > budget:
            continue
        value = min(100, max(1, int(j.get("priority", 40))))
        if k == "sell" and full:
            value = 220
        if k == "buy" and j.get("merge"):
            value = 240 if full else 140
        if k == "buy" and j.get("breakpoint_pick"):
            value = max(value, 205)
        elif (
            k == "buy"
            and j.get("name") in (state.get("lineup_focus") or ())
            and (j.get("cost") or 0) >= 4
            and not urgent
        ):
            value = max(value, 110)
        if k in ("choose", "refresh", "carousel"):
            value = 250
        if k == "equip":
            old = state.get("item_age_rounds", 0)
            if isinstance(old, dict):
                old = max([old.get(str(i), old.get(i, 0)) for i in j["slots"]] + [0])
            if isinstance(old, int):
                value += min(40, 10 * old)
            # When one fight could end the run, distinguish completing an
            # equipped component from parking another loose component.
            if urgent and len(j["slots"]) == 1:
                from .choice_ahead import BASIC, RECIPES

                held = [g for g in j["expected_gear"] if g in BASIC]
                recipe = RECIPES.get(j.get("name"))
                if recipe and sorted(recipe) == sorted(held + j["use"]):
                    value += 45
                elif j.get("name") in BASIC:
                    value -= min(12, value - 1)
        if urgent and k in ("equip", "buy", "move"):
            value += 18
        if k in ("buy", "roll", "level") and j.get("urgent_market"):
            value = max(value, j["urgent_market"])
        rows.append(dict(j, steps=calls, value=value))
    rows.sort(key=lambda j: -j["value"])
    dp = {(0, 0, frozenset()): (0, [])}
    for j in rows[:12]:
        exc = {
            x
            for x in (
                j.get("src"),
                j.get("dst"),
                j.get("pos"),
                j.get("group"),
                j.get("reserve_dst"),
            )
            if x
        }
        if j["kind"] in ("equip", "reforge"):
            exc.add("tray")
        if j["kind"] in ("buy", "roll", "level", "sell"):
            exc.add("market")
        if j.get("merge"):
            exc.add("tray")
        cost = j.get("cost") or 0
        for (t, c, keys), (val, path) in list(dp.items()):
            if t + j["steps"] > budget or c + cost > cash or keys.intersection(exc):
                continue
            key = (t + j["steps"], c + cost, keys.union(exc))
            if key not in dp or val + j["value"] > dp[key][0]:
                dp[key] = (val + j["value"], path + [j])
    return max(dp.values(), key=lambda a: a[0])[1]


def _independent_moves(formation):
    # The formation engine simulates a sequence. A later swap cannot be ranked
    # independently if it depends on a cell touched by an earlier step.
    touched = set()
    destinations = {
        p["src"]: cell
        for cell, p in formation.get("target", {}).items()
        if p.get("src")
    }
    for j in formation.get("jobs", []):
        cells = {j.get("src"), j.get("dst")} - {None}
        final = destinations.get(j.get("src"))
        # A full board may require swapping onto the wrong side of the
        # formation first. Reserve time and space to finish the placement.
        # The second move still needs an observation of the first swap.
        if (
            j["kind"] == "move"
            and j["src"].startswith("b")
            and final
            and (j["dst"][:2] in ("r1", "r2")) != (final[:2] in ("r1", "r2"))
        ):
            cells.add(final)
            j = dict(
                j,
                reserve_dst=final,
                steps=max(4, j.get("steps", 0)),
                reason="换入后复核，预留调整到 " + final + " 的时间",
            )
        if not cells.intersection(touched):
            yield j
        touched.update(cells)


def shortlist(s, result, gate=None):
    opts = dict(step_ms=s.get("step_ms", 5300), gate=gate)
    if blocked_reason(s, gate):
        return []
    jobs = []
    if s.get("carousel"):
        request = (result.get("carousel") or {}).get("input_request")
        if request and not s.get("offers"):
            jobs.append(
                dict(
                    kind="carousel",
                    priority=100,
                    point=request.get("point"),
                    reason=result["carousel"]["reason"],
                )
            )
        return schedule(s, jobs, **opts)
    phase = s.get("phase")
    if s.get("offers") or result.get("choice"):
        q = result.get("choice") or {}
        if phase in ("choice", "prepare") and q.get("action") in ("choose", "refresh"):
            jobs.append(
                dict(kind=q["action"], slot=q["slot"], priority=100, reason=q["reason"])
            )
        return schedule(s, jobs, **opts)
    if s.get("menu") or s.get("choice"):
        return []
    book = result.get("book", {})
    e = book.get("economy", {})
    if phase == "prepare":
        if s.get("gold") is not None:
            for j in _independent_moves(result.get("formation", {})):
                if j["kind"] == "sell" and (
                    book.get("unknown_slots") or len(s.get("shop") or []) != 5
                ):
                    continue
                jobs.append(j)
            for j in result.get("shop", []):
                priority = 80 if j["action"] == "buy" else 50
                if (
                    j.get("name") in (s.get("lineup_focus") or ())
                    and j["action"] == "buy"
                ):
                    priority = 99
                pivot_card = bool(
                    book.get("policy", {}).get(j["name"], {}).get("breakpoint_pick")
                )
                jobs.append(
                    dict(j, kind="buy", priority=priority, breakpoint_pick=pivot_card)
                )
            if len(s.get("shop") or []) == 5 and not book.get("unknown_slots"):
                if (
                    e.get("decision") == "bank_xp"
                    and e.get("bank_xp")
                    and not result.get("shop")
                ):
                    jobs.append(
                        dict(
                            kind="level",
                            bank_xp=True,
                            xp_clicks=1,
                            expected_level=s["level"],
                            expected_cap=s.get("xp_needed"),
                            cost=4,
                            priority=45,
                            deploy=e["deploy"],
                            reason=e["reason"],
                        )
                    )
                if e.get("level_now") and not result.get("shop") and e.get("xp_clicks"):
                    jobs.append(
                        dict(
                            kind="level",
                            xp_clicks=e["xp_clicks"],
                            expected_level=s["level"] + 1,
                            expected_cap=s.get("xp_needed"),
                            priority=74,
                            cost=e["level_cost"],
                            power=e.get("next_power"),
                            deploy=e.get("deploy"),
                            reason=e["reason"],
                        )
                    )
                if (
                    e.get("decision") in ("free_roll", "roll")
                    and not s.get("locked")
                    and not _bench_full(s)
                ):
                    jobs.append(
                        dict(
                            kind="roll",
                            cost=0
                            if e["decision"] == "free_roll"
                            else e["reroll_cost"],
                            priority=48,
                            reason=e["reason"],
                        )
                    )
        if result.get("loot", {}).get("input_request"):
            jobs.append(
                dict(
                    kind="loot",
                    priority=73,
                    point=result["loot"]["route"][0],
                    reason="沿空地经过掉落，移动后复核",
                )
            )
        jobs.extend(result.get("gear_jobs") or [])
    if (
        phase == "combat"
        and s.get("allow_scout")
        and not s.get("pending")
        and not result.get("loot", {}).get("pending")
    ):
        jobs.append(
            dict(
                kind="scout",
                steps=2,
                priority=2,
                reason="查看一个竞争对手，再回己方棋盘",
            )
        )
    from .endgame_budget import review_spending

    jobs = review_spending(s, result, jobs)
    return schedule(s, jobs, **opts)


def reconcile(s, result, gate=None):
    q = shortlist(s, result, gate)
    for j in q:
        if j["kind"] == "buy":
            j.setdefault("window", purchase_window(s, j))
    if s.get("clock_required"):
        q = [j for j in q if j["kind"] != "buy" or not purchase_issue(s, j)]
    head = q[0] if q else None
    owner = None
    if head:
        request = dict(owner=OWNERS[head["kind"]], priority=head["value"])
        request.update(
            {
                k: head[k]
                for k in ("point", "slot", "pos", "src", "dst")
                if head.get(k) is not None
            }
        )
        winner = arbitrate([*((gate or {}).get("requests") or []), request], gate)
        if winner == request:
            owner = request
        else:
            q = []
    urgent = result.get("endgame") or {}
    if q and urgent.get("active") and q[0]["kind"] == "equip":
        # The optimizer can select a short completion instead of the economic
        # worker's alternative. Display the chosen task, never two first actions.
        urgent["market_alternative"] = urgent.get("summary")
        urgent["summary"] = (
            f"{s.get('health')}血 {s.get('gold')}金 · 先给{q[0]['target']}{q[0]['name']}，再复核"
        )
        if "panel" in result:
            result["panel"]["economy"] = urgent["summary"]
    result.update(queue=q, owner=owner, read_only=True)
    return q
