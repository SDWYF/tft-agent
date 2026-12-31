"""Bounded local trial director. Plan the next group as current inputs run.

One future at a time. The worker owns no window or input, projects on a copy
and publishes immutable proposals. Only the frame thread attaches a proposal.
"""

from copy import deepcopy
from time import perf_counter
from collections import Counter
from .action_batch import compile_batch, signature
from .rolling_plan import transition
from .engine import BENCH, CELLS, UNITS, ITEMS, shop_ok

REMOVER = "金制装备拆卸器"


def check_goal(goal):
    if (
        not isinstance(goal, dict)
        or not goal
        or set(goal)
        - {"buy", "sell", "field", "items", "reserve", "exercise", "max_steps"}
    ):
        raise ValueError("需要明确的试炼目标")
    if (
        type(goal.get("max_steps", 18)) is not int
        or not 1 <= goal.get("max_steps", 18) <= 36
    ):
        raise ValueError("滚动计划须有明确步数上限")
    if type(goal.get("reserve", 0)) is not int or goal.get("reserve", 0) < 0:
        raise ValueError("留金无效")
    if goal.get("exercise") not in (None, "market", "formation", "gear", "mixed"):
        raise ValueError("测试项目无效")
    if any(not isinstance(goal.get(key, {}), dict) for key in ("field", "items")):
        raise ValueError("缺少目标映射")
    for key in ("buy", "sell"):
        if not isinstance(goal.get(key, []), list) or any(
            n not in UNITS for n in goal.get(key, [])
        ):
            raise ValueError("请求中的棋子未识别")
    if set(goal.get("sell", ())) & set(goal.get("buy", ())):
        raise ValueError("买卖目标冲突")
    for pos, name in goal.get("field", {}).items():
        if pos not in CELLS or name not in UNITS:
            raise ValueError("站位目标无效")
    for name, item in goal.get("items", {}).items():
        if item not in ITEMS or name not in UNITS:
            raise ValueError("配装目标无效")
    if set(goal.get("sell", ())) & (
        set(goal.get("field", {}).values()) | set(goal.get("items", {}))
    ):
        raise ValueError("目标棋子不能出售")
    return deepcopy(goal)


def valid_trial(s):
    return (
        s.get("mode") == "trial"
        and s.get("verify_arrival")
        and s.get("button")
        and s.get("stage")
        and s.get("phase") == "prepare"
        and s.get("own_board") is True
        and s.get("roster_verified")
        and s.get("focused") is not False
        and not any(
            s.get(k)
            for k in (
                "paused",
                "stop_requested",
                "user_takeover",
                "pending_merge",
                "selected",
                "dragging",
                "offers",
                "menu",
                "stale",
                "needs_recheck",
                "blocked_cells",
            )
        )
        and type(s.get("gold")) is int
        and type(s.get("level")) is int
        and (s.get("health") or 0) > 0
        and shop_ok(s.get("shop"))
    )


def sale(s, k):
    p = s["roster"][k]
    return dict(kind="sell", src=k, name=p["name"])


def wear(s, k, item):
    return dict(kind="equip", pos=k, name=s["roster"][k]["name"], item=item)


def shift(s, k, dst):
    return dict(kind="move", src=k, dst=dst, name=s["roster"][k]["name"])


def objectives(s, goal):
    """Candidates are derived from the latest confirmed facts and the stated goals."""
    roster = s["roster"]
    empty = next(
        (k for k in BENCH if k not in roster and k not in s.get("trial_objects", ())),
        None,
    )
    targets = goal.get("field", {})
    owned = {p["name"] for p in roster.values()}
    for k, p in roster.items():
        if (
            k in BENCH
            and p["name"] in goal.get("sell", ())
            and UNITS[p["name"]]["cost"] == 1
        ):
            yield [sale(s, k)]
    for name in goal.get("buy", ()):
        if name not in owned and name in s["shop"] and empty:
            yield [dict(kind="buy", name=name, slot=s["shop"].index(name) + 1)]
    for dst, name in targets.items():
        if roster.get(dst, {}).get("name") == name:
            continue
        src = next(
            (
                k
                for k, p in roster.items()
                if p["name"] == name and targets.get(k) != name
            ),
            None,
        )
        if not src:
            continue
        if dst in roster and empty:
            yield [shift(s, dst, empty), shift(s, src, dst)]
        elif dst not in roster:
            if src in BENCH and sum(k in CELLS for k in roster) >= s["level"] and empty:
                for out in roster:
                    if out in CELLS and out not in targets:
                        yield [shift(s, out, empty), shift(s, src, dst)]
            else:
                yield [shift(s, src, dst)]
    for name, item in goal.get("items", {}).items():
        dst = next(
            (
                k
                for k, p in roster.items()
                if k in CELLS and p["name"] == name and p["gear"] == []
            ),
            None,
        )
        if not dst:
            continue
        if item in s["items"]:
            yield [wear(s, dst, item)]
        elif REMOVER in s["items"]:
            for k, p in roster.items():
                if (
                    k in CELLS
                    and p["gear"] == [item]
                    and p["name"] not in goal["items"]
                ):
                    yield [wear(s, k, REMOVER), wear(s, dst, item)]


def drills(s, goal, used, remaining):
    """Single-player QA only. Never manufacture actions for a tactical goal."""
    mode = goal.get("exercise")
    if not mode:
        return
    roster = s["roster"]
    field = [k for k in roster if k in CELLS]
    free = [k for k in BENCH if k not in roster and k not in s.get("trial_objects", ())]
    held = Counter(p["name"] for p in roster.values())
    if mode in ("mixed", "market") and free and remaining >= 2:
        for i, name in enumerate(s["shop"], 1):
            if (
                name != "-"
                and not held[name]
                and UNITS[name]["cost"] == 1
                and s["shop"].count(name) == 1
            ):
                yield [
                    dict(kind="buy", slot=i, name=name),
                    dict(kind="sell", src=free[0], name=name),
                ]
    if mode in ("mixed", "gear") and REMOVER in s["items"] and remaining >= 2:
        for k in sorted(field, key=lambda k: used[("equip", roster[k]["name"])]):
            p = roster[k]
            if p.get("gear") and len(p["gear"]) == 1 and p["gear"][0] not in s["items"]:
                yield [wear(s, k, REMOVER), wear(s, k, p["gear"][0])]
    if mode in ("mixed", "formation", "market") and free:
        # Reversible two-action bench round trips, avoiding occupied squares.
        for k in sorted(field, key=lambda k: used[("move", roster[k]["name"])]):
            p = roster[k]
            if not p["gear"] and remaining >= 2:
                yield [
                    shift(s, k, free[0]),
                    dict(kind="move", src=free[0], dst=k, name=p["name"]),
                ]
        if len(field) < s["level"] and remaining >= 2:
            for k in sorted(roster, key=lambda k: used[("move", roster[k]["name"])]):
                if k in BENCH and roster[k]["gear"] == []:
                    dst = next(
                        (
                            x
                            for x in ("r1c4", "r4c4", "r1c3", "r4c3")
                            if x not in roster
                        ),
                        None,
                    )
                    if dst:
                        yield [
                            shift(s, k, dst),
                            dict(kind="move", src=dst, dst=k, name=roster[k]["name"]),
                        ]


def choose(s, goal, bid, prior, limit):
    """Short horizon. Only permit whole, independently preflighted subgoals."""
    if not valid_trial(s):
        return []
    result = []
    used = Counter((j["kind"], j["name"]) for j in prior)
    state = deepcopy(s)
    state["reserve"] = max(state.get("reserve", 0), goal.get("reserve", 0))
    while len(result) < limit:
        room = limit - len(result)
        best = None
        for source in (objectives(state, goal), drills(state, goal, used, room)):
            for commands in source:
                if len(commands) > room:
                    continue
                try:
                    branch = deepcopy(state)
                    for _, j in compile_batch(branch, dict(id=bid, steps=commands)):
                        if j.get("merge") or j.get("other"):
                            raise ValueError("状态变化需重新规划")
                        branch = transition(branch, j)
                except (ValueError, TypeError, KeyError):
                    continue
                first = commands[0]
                score = used[(first["kind"], first["name"])]
                if not best or score < best[0]:
                    best = (score, commands, branch)
                if score == 0:
                    break
            if best:
                break
        if not best:
            break
        _, commands, state = best
        used.update((j["kind"], j["name"]) for j in commands)
        result.extend(commands)
    return result


def forecast(state, goal, bid, all_jobs, offset, limit):
    start = perf_counter()
    s = deepcopy(state)
    for j in all_jobs[offset:]:
        s = transition(s, j)
    actions = choose(s, goal, bid, all_jobs, limit)
    plan = compile_batch(s, dict(id=bid, steps=actions)) if actions else []
    for i, (_, job) in enumerate(plan, len(all_jobs)):
        job.update(batch_step=i, reason=f"滚动第{i + 1}步 · {job['name']}")
    return dict(
        start=start,
        ready=perf_counter(),
        base=signature(s, bool(plan and "clear_slots_required" in plan[0][1])),
        steps=actions,
        plan=plan,
    )


class RollingDirector:
    """One group in flight, one independently planned continuation."""

    def __init__(self, goal, bid, emit, pool):
        self.goal = check_goal(goal)
        self.bid = bid
        self.emit = emit
        self.pool = pool
        self.future = None
        self.limit = self.goal.get("max_steps", 18)
        self.end = 0
        self.group_start = 0
        self.exhausted = False
        self.rev = 0
        self.seed = None
        self.replacement = False

    def start(self, batch, state):
        # Use the first real receipt from this group, not the last group's
        # projected state. Only project the unexecuted tail of this group.
        if (
            self.future
            or self.exhausted
            or batch.id != self.bid
            or batch.status not in ("running", "waiting")
            or (
                batch.index <= self.group_start
                and len(batch.plan) > self.group_start + 1
            )
            or len(batch.plan) >= self.limit
            or not valid_trial(state)
        ):
            return
        self.end = len(batch.plan)
        self.offset = batch.index
        self.stage = state["stage"]
        jobs = deepcopy([j for _, j in batch.plan])
        self.seed = (deepcopy(state), jobs, self.offset, min(6, self.limit - self.end))
        self.future = self._submit(self.goal)
        self.replacement = False
        self.emit("planning", after=self.end, confirmed=self.offset, stage=self.stage)

    def _submit(self, goal):
        state, jobs, offset, limit = self.seed
        return self.pool.submit(forecast, state, goal, self.bid, jobs, offset, limit)

    def revise(self, batch, req):
        """Replan only the untouched next group. Current work cannot be overwritten."""
        rev = req.get("revision")
        change = req.get("revise")
        if (
            not self.seed
            or not isinstance(change, dict)
            or not change
            or set(change) - {"field", "items"}
            or type(rev) is not int
            or rev <= self.rev
            or req.get("stage") != self.stage
            or req.get("batch_id") != self.bid
            or req.get("after") != self.end
            or batch.id != self.bid
            or batch.index >= self.end
            or batch.status not in ("waiting", "running")
            or self.exhausted
        ):
            return False
        try:
            revised = check_goal({**self.goal, **change})
        except (TypeError, ValueError, AttributeError):
            return False
        if self.future:
            self.future.cancel()
        self.future = self._submit(revised)
        self.replacement = True
        self.pending_goal = revised
        self.rev = rev
        self.emit(
            "revision_requested",
            after=self.end,
            revision=rev,
            confirmed=batch.index,
            change=change,
        )
        return True

    def take(self, batch):
        if not self.future or not self.future.done():
            return
        f, self.future = self.future, None
        if (
            batch.status not in ("waiting", "running")
            or batch.id != self.bid
            or (not self.replacement and self.end != len(batch.plan))
            or batch.index >= self.end
        ):
            self.exhausted = not self.replacement
            self.emit("discarded", after=self.end)
            return
        try:
            result = f.result()
            plan = result["plan"]
            if plan and (plan[0][0] != result["base"] or plan[0][0][1] != self.stage):
                raise ValueError("投影不一致")
        except Exception as exc:
            self.exhausted = not self.replacement
            self.emit("forecast_rejected", after=self.end, why=str(exc))
            return
        if not plan:
            self.exhausted = True
        if self.replacement:
            self.goal = self.pending_goal
        self.group_start = self.end
        batch.plan[self.end :] = plan
        self.emit(
            "prepared",
            after=self.end,
            confirmed=batch.index,
            start=result["start"],
            ready=result["ready"],
            steps=result["steps"],
            revision=self.rev,
            replacement=self.replacement,
        )
