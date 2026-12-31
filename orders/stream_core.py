"""Shared observation ledger and deadline-aware planning. No window or input backend."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, wait
from copy import deepcopy
import json
from time import perf_counter as now

from .engine import UNITS
from .stream_actions import compile_action, estimate_ms, simulate
from .stream_plans import PLANNERS

GUARD_MS = 250


def frozen(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def unknown():
    return {"name": None, "stars": None, "gear": None}


def visible(state):
    return {
        k: state.get(k)
        for k in ("mode", "round", "phase", "level", "count", "gold", "shop")
    }


def audit(predicted, observed, require_detail=None):
    """Partial receipts are never promoted to confirmed sales / merges."""
    if not observed.get("ready"):
        return "wait"
    if (
        visible(predicted) != visible(observed)
        or predicted["pieces"].keys() != observed["loc"].keys()
    ):
        return "conflict"
    if require_detail:
        cell, name, stars = require_detail
        if (
            observed.get("selected") != cell
            or (observed.get("detail") or {}).get("name") != name
            or observed.get("panel_stars") != stars
        ):
            return "wait"
    return "confirmed"


class Ledger:
    """Only observation evidence is committed. Simulated changes are held separately."""

    def __init__(self):
        self.reset()

    def reset(self, game_id="offline"):
        self.game_id = game_id
        self.rev = 0
        self.previous = None
        self.roster = {}
        self.heights = {}
        self.presence = {}
        self.commits = 0
        self.pending = None
        self.last_state = None
        self.items = None
        self.blocked = []
        self.stats = {"retained": 0, "new": 0, "local_checks": 0, "phase_holds": 0}

    def expect(self, projection, require_detail=None):
        if self.pending:
            raise ValueError("上一步仍在等待回读")
        self.pending = (
            deepcopy(projection),
            require_detail,
            deepcopy(self.previous),
            set(self.roster),
        )

    def update(
        self,
        obs,
        *,
        roster=None,
        selected=None,
        items=None,
        blocked=None,
        goal=None,
        remaining_ms=10000,
        own_board=None,
        unlocked=None,
    ):
        if self.previous and obs.get("mode") != self.previous.get("mode"):
            self.reset(self.game_id)
        sight = deepcopy(obs)
        sight["selected"] = selected
        stable = (
            bool(obs.get("ready"))
            and obs.get("phase") == "prepare"
            and not obs.get("off")
            and not obs.get("dragging")
        )
        receipt = None
        if stable and self.pending:
            if (
                self.pending[2] == visible(sight)
                and self.pending[3] == sight["loc"].keys()
            ):
                receipt = "wait"
            else:
                receipt = audit(self.pending[0], sight, self.pending[1])
            if receipt == "confirmed":
                self.roster = deepcopy(self.pending[0]["pieces"])
                self.heights = {}
                self.presence = {}
                self.pending = None
                self.commits += 1
            elif receipt == "conflict":
                self.pending = None
                self.roster = {}
        if stable and not self.pending:
            loc = obs["loc"]
            if roster is not None:
                if not isinstance(roster, dict) or not roster.keys() <= loc.keys():
                    raise ValueError("初始名单与观测格位不一致")
                self.roster = deepcopy(roster)
                self.heights = {}
                self.presence = {}
            if blocked is not None:
                self.blocked = list(blocked)
            if items is not None:
                self.items = list(items)
            if obs.get("inventory_changed"):
                self.items = None
            current = {}
            marks = obs.get("marks", {})
            for cell, (_, y) in loc.items():
                # Combat movement must never clear bench identities. During preparation
                # invalidate only cells whose signature changed or which appeared anew.
                moved = abs(self.heights.get(cell, y) - y) > 4
                mark = marks.get(cell)
                oldmark = self.presence.get(cell)
                changed = (
                    mark is not None
                    and oldmark is not None
                    and sum(abs(v - w) for v, w in zip(mark, oldmark)) > 56 * len(mark)
                )
                if cell in self.roster and not moved and not changed:
                    current[cell] = deepcopy(self.roster[cell])
                    self.stats["retained"] += 1
                else:
                    current[cell] = unknown()
                    self.stats["new"] += 1
            if selected:
                if selected not in loc:
                    raise ValueError("选中格没有血条")
                panel = (obs.get("detail") or {}).get("name")
                if panel in UNITS:
                    same = panel == current[selected]["name"]
                    current[selected] = {
                        "name": panel,
                        "stars": obs.get("panel_stars"),
                        "gear": obs.get(
                            "selected_gear",
                            current[selected].get("gear") if same else None,
                        ),
                    }
                    self.stats["local_checks"] += 1
            self.roster = current
            self.heights = {k: p[1] for k, p in loc.items()}
            self.presence = marks
            self.previous = visible(obs)
        else:
            self.stats["phase_holds"] += 1
        needed = sorted(
            k for k, p in self.roster.items() if not p.get("name") or not p.get("stars")
        )
        state = dict(
            game="TFT",
            game_id=self.game_id,
            set=19,
            **visible(obs),
            ready=stable and not self.pending and receipt != "conflict",
            loc=deepcopy(obs.get("loc", {})),
            pieces=deepcopy(self.roster),
            items=deepcopy(self.items),
            blocked=list(self.blocked),
            xp=obs.get("xp"),
            locked=obs.get("locked"),
            rolls=0,
            offers=[],
            chosen=[],
            avatar=obs.get("avatar"),
            drops=obs.get("drops", []),
            obstacles=obs.get("obstacles", []),
            goal=deepcopy(goal or {}),
            remaining_ms=remaining_ms,
        )
        state["button"] = obs.get("button", False)
        state["confirmed"] = state["ready"]
        if own_board is not None:
            state["own_board"] = own_board
        if unlocked is not None:
            state["unlocked"] = list(unlocked)
        # Revisions ignore sub-pixel bar jitter but change on all actionable evidence.
        fingerprint = frozen(
            {
                k: v
                for k, v in state.items()
                if k not in ("loc", "remaining_ms", "obstacles")
            }
        )
        if self.last_state != fingerprint:
            self.rev += 1
            self.last_state = fingerprint
        state["rev"] = self.rev
        return state, dict(
            receipt=receipt,
            needs_check=needed,
            revision=self.rev,
            phase_hold=not stable,
        )


def _call(fn, snapshot):
    start = now()
    rows = fn(snapshot)
    return rows, round((now() - start) * 1000, 3)


def touched(steps):
    result = set()
    for action in steps:
        for key in ("src", "dst"):
            if action.get(key):
                result.add(action[key])
    return result


def is_upgrade(proposal, state):
    """An imminent merge can remove a piece the lineup planner wants to move."""
    if proposal["owner"] != "economy":
        return False
    return any(
        action["op"] == "buy"
        and sum(
            piece["name"] == action["name"] and piece["stars"] == 1
            for piece in state["pieces"].values()
        )
        == 2
        for action in proposal["steps"]
    )


def digest(s):
    return dict(
        **visible(s),
        rev=s.get("rev"),
        pieces=deepcopy(s["pieces"]),
        xp=s.get("xp"),
        items=deepcopy(s.get("items")),
        pending_read=s.get("pending_read", []),
    )


class Coordinator:
    def __init__(self, planners=None):
        self.planners = PLANNERS if planners is None else planners
        self.pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="offline-plan")
        self._cached = None

    def close(self):
        self.pool.shutdown(wait=True, cancel_futures=True)

    def decide(self, s, *, origin=None, cancelled=None, deadline_ms=120, cache=True):
        started = now()
        origin = started if origin is None else origin
        budget = s.get("remaining_ms", 10000)
        result = dict(
            game_id=s.get("game_id"),
            rev=s.get("rev"),
            round=s.get("round"),
            candidates=[],
            accepted=[],
            rejected=[],
            actions=[],
            workers={},
            estimated_ms=0,
            cache_hit=False,
        )

        def stop(why):
            result.update(status=why, actions=[], accepted=[], estimated_ms=0)
            return result

        def interrupted():
            return cancelled is not None and cancelled.is_set()

        if (
            not s.get("ready")
            or s.get("phase") != "prepare"
            or s.get("stale")
            or s.get("stop_requested")
            or s.get("paused")
            or s.get("pending_read")
            or s.get("confirmed") is False
            or s.get("own_board") is False
        ):
            return stop("observe")
        if interrupted():
            return stop("cancelled")
        if s.get("mode") == "standard":
            return stop("observe")
        if type(budget) is not int or budget <= GUARD_MS + (now() - origin) * 1000:
            return stop("deadline")
        extra = {}
        if s.get("mode") == "trial" and s.get("own_board") is True:
            from .trial_review import checkpoint

            extra = checkpoint(s)
            if extra:
                result["trial_review"] = extra
            if extra.get("hold"):
                return stop("recheck_lineup")
            if extra.get("next_transfer"):
                if (
                    interrupted()
                    or (now() - origin) * 1000
                    + len(extra["rotation"]["steps"]) * 1250
                    + 500
                    > budget
                ):
                    extra.pop("next_transfer", None)
                    return stop("cancelled" if interrupted() else "deadline")
                return stop("rotation_pending")
        # Cache candidates only. Budget, conflicts and eligibility are rechecked on each call.
        token = frozen(s)
        if cache and self._cached and token == self._cached[0]:
            result["candidates"] = deepcopy(self._cached[1])
            result["cache_hit"] = True
        else:
            jobs = {
                self.pool.submit(_call, fn, deepcopy(s)): kind
                for kind, fn in self.planners.items()
            }
            timeout = min(
                deadline_ms / 1000, (budget - GUARD_MS) / 1000 - (now() - origin)
            )
            done, late = wait(jobs, timeout=max(0, timeout))
            for job in late:
                job.cancel()
                result["workers"][jobs[job]] = "timeout"
            ok = not late
            for job in done:
                kind = jobs[job]
                try:
                    rows, cost = job.result()
                    result["workers"][kind] = cost
                    for row in rows:
                        result["candidates"].append(dict(row, owner=kind))
                except Exception as exc:
                    ok = False
                    result["workers"][kind] = str(exc)
            result["candidates"].sort(
                key=lambda p: (
                    -max(p["priority"], 96 if is_upgrade(p, s) else 0),
                    p["owner"],
                )
            )
            if ok:
                self._cached = token, deepcopy(result["candidates"])
            else:
                return stop("worker_incomplete")
        if interrupted():
            return stop("cancelled")
        # A plan group is atomic for admission. No speculative sale if its purchase
        # cannot also fit. Projections do not mutate the confirmed observation ledger.
        projected = deepcopy(s)
        claimed = set()
        selected = set()
        recheck = False
        candidates = result["candidates"]
        if "priority" in extra:
            candidates = [extra["priority"]]
            result["candidates"] = candidates
        for p in candidates:
            k = p["owner"]
            if recheck and k in ("lineup", "gear"):
                replacement = self.planners[k](deepcopy(projected))
                if not replacement:
                    result["rejected"].append(dict(owner=k, why="升星后原方案已不适用"))
                    continue
                p = dict(max(replacement, key=lambda x: x["priority"]), owner=k)
                result.setdefault("replanned", []).append(p)
            steps = p["steps"]
            try:
                if not steps or k in selected:
                    raise ValueError("同一专项已有更优候选")
                if projected.get("pending_read") or not projected["ready"]:
                    raise ValueError("等待下一次画面回读")
                if claimed & touched(steps):
                    raise ValueError("格位已由其他方案占用")
                if s.get("drops") and k != "loot":
                    raise ValueError("先拾取并确认到账")
                group = deepcopy(projected)
                packet = []
                ms = 0
                for action in steps:
                    if interrupted():
                        return stop("cancelled")
                    if not group.get("ready") or group.get("pending_read"):
                        raise ValueError("该动作必须等前一步回读")
                    if action.get("rev", group.get("rev")) != group.get(
                        "rev"
                    ) or action.get("round", s.get("round")) != s.get("round"):
                        raise ValueError("动作版本或回合已经失效")
                    raw = compile_action(group, action)
                    ms += estimate_ms(action, group)
                    before = digest(group)
                    group = simulate(group, action)
                    packet.append(
                        dict(
                            owner=k,
                            action=action,
                            primitives=raw,
                            before=before,
                            expected=digest(group),
                        )
                    )
                if (now() - origin) * 1000 + result[
                    "estimated_ms"
                ] + ms + GUARD_MS > budget:
                    raise ValueError("整组操作超过时间预算")
                if group.get("gold") is not None and group["gold"] < min(
                    s.get("gold", 0), s.get("goal", {}).get("floor", 0)
                ):
                    raise ValueError("将突破留金线")
            except (ValueError, KeyError, TypeError) as exc:
                result["rejected"].append(dict(owner=k, why=str(exc)))
                continue
            projected = group
            recheck = recheck or is_upgrade(p, s)
            claimed.update(touched(steps))
            selected.add(k)
            result["accepted"].append(dict(owner=k, reason=p["reason"]))
            result["actions"].extend(packet)
            result["estimated_ms"] += ms
        if interrupted():
            return stop("cancelled")
        if (now() - origin) * 1000 + GUARD_MS + result["estimated_ms"] > budget:
            return stop("deadline")
        result["status"] = "projected" if result["actions"] else "hold"
        result["projection"] = digest(projected)
        result["plan_ms"] = round((now() - started) * 1000, 3)
        return result
