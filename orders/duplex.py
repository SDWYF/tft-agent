"""Common input-neutral decision, dispatch and feedback loop, one per game.

A caller may inject an execution port. No port means advisory operation only.
Video timestamps are for replay. A live producer passes perf_counter milliseconds
and shared_clock=True so vision and planning consume the same freshness budget.
"""

from copy import deepcopy
from .flow_lane import FrameLane
from .round_flow import clock_ms
from .fast_dispatch import FastDispatch
from .equip_motion import compile_motion
from .lineup_track import apply_intent
from .rolling_plan import Lookahead
from .action_batch import Batch
from .macro_plan import StageDirector
from .commander_bridge import Advice


class DuplexSession:
    def __init__(self, *, port=None, lane=None):
        self.lane = lane if lane is not None else FrameLane()
        self.dispatch = FastDispatch()
        self.previous_route = None
        from .route_guide import RouteDesk

        self.desk = RouteDesk()
        self.director = StageDirector()
        self.adviser = Advice()
        self.planner = Lookahead(self.lane.flow)
        self.batch = Batch()
        self.executor = None
        if port is not None:
            from .duplex_executor import DuplexExecutor

            self.executor = DuplexExecutor(self.dispatch, port)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        self.adviser.close()
        self.planner.close()
        if self.executor is not None:
            self.executor.close()
        self.lane.close()

    def intent(self, state):
        # Sticky only within this game. Never turn a historical comparison
        # into an order or carry a prediction across game instances.
        if state.get("mode") == "normal" and self.previous_route:
            state.setdefault("previous_route", self.previous_route)
        requested = state.get("confirmed_route")
        if state.get("normal_coordination") and (
            isinstance(requested, str)
            and requested
            or (self.desk.lock and requested is None and not state.get("route_id"))
        ):
            state["route_id"] = requested or self.desk.lock
        result = apply_intent(state)
        self.desk.update(state, result)
        from .match_rules import rules

        if state.get("normal_coordination"):
            state["augment_rules"] = rules(state)
        strategy = self.director.observe(state, result)
        if strategy:
            result["macro"] = strategy
        if state.get("active_strategy"):
            from .rolling_strategy import project

            project(state, result)
        if state.get("mode") == "normal" and state.get("own_board") is True:
            selected = (result.get("meta") or {}).get("adopted")
            if selected:
                self.previous_route = selected
            elif (
                state.get("route_id")
                and state.get("patch")
                and result.get("reference") == "matched"
            ):
                self.previous_route = state["route_id"]
        self.adviser.observe(state, result)
        return result

    def tick(
        self,
        state,
        *,
        observed_ms=None,
        shared_clock=False,
        gate=None,
        action=None,
        receipt=None,
        equip_feedback=None,
        timing=None,
        points=None,
        lineup=None,
        batch=None,
    ):
        now = clock_ms() if observed_ms is None else observed_ms
        raw = deepcopy(state)
        if lineup is None:
            lineup = self.intent(raw)
        if shared_clock:
            raw["age_ms"] = max(raw.get("age_ms") or 0, clock_ms() - now)
        active = False
        if self.executor is not None:
            # Never let an unverified high-priority move starve a verified shop
            # proposal, and do not infer a fresh roster from an old action log.
            status = self.executor.snapshot()
            if not status["simulated"]:
                raw.setdefault("step_ms", status["device_step_ms"])
            active = status.get("motion_active", False)
            if not raw.get("roster_verified"):
                blocked = set(raw.get("blocked") or ()) | {"move", "reforge", "sell"}
                # Only an in-flight trial gesture may use independent holder
                # evidence. Starting a new gesture still needs a full roster.
                if not (
                    active and raw.get("mode") == "trial" and raw.get("stable_holder")
                ):
                    blocked.add("equip")
                raw["blocked"] = sorted(blocked)
            if any(x["kind"] == "loot" for x in status["pending"]):
                raw["moving"] = True
        try:
            view = self.lane.observe(raw, now_ms=now, gate=gate)
        except (ValueError, KeyError, TypeError) as exc:
            self.lane.flow.suspend("局面字段错误")
            view = dict(error=str(exc), read_only=True, queue=[], owner=None, panel={})
        view["lineup"] = lineup
        if batch is not None and self.executor is None:
            raise ValueError("本场为只读建议，不接受执行批次")
        if self.executor is not None:
            self.batch.prepare(raw, view, batch, gate, now, status)
        head = (view.get("queue") or [None])[0]
        equip = head and head.get("kind") == "equip"
        if (equip or active) and points and not raw.get("target_points"):
            raw["target_points"] = points(raw)
        if equip:
            view["motion"] = compile_motion(raw, head)
        dispatched = clock_ms() if shared_clock else now
        if shared_clock:
            raw["age_ms"] = max(raw.get("age_ms") or 0, dispatched - now)
        packet = self.dispatch.observe(
            raw,
            view,
            now_ms=dispatched,
            feedback=receipt,
            action=action,
            gate=gate,
            timing=timing,
        )
        view["fast"] = packet
        if self.executor is not None:
            view["execution"] = self.executor.observe(
                raw,
                packet,
                now_ms=dispatched,
                gate=gate,
                equip_feedback=equip_feedback,
            )
        execution = view.get("execution") or {}
        if self.batch.id is not None:
            view["batch"] = self.batch.finish(execution)
        events = {e["status"] for e in execution.get("events", [])}
        if (
            view.get("hold")
            or view.get("error")
            or view.get("batch", {}).get("status") == "cancelled"
            or events.intersection(
                {"mismatch", "failed", "cancelled", "paused", "timeout"}
            )
        ):
            self.planner.invalidate()
        elif (packet.get("head") or {}).get("kind") in (
            "buy",
            "move",
            "sell",
            "level",
        ) or (
            (packet.get("head") or {}).get("kind") == "equip"
            and packet["head"].get("batch_id")
            and raw.get("mode") == "trial"
        ):
            if "accepted" in events or (
                self.executor is None and packet["event"] == "proposal"
            ):
                tail = None
                if packet["head"].get("batch_id") is not None:
                    index = packet["head"]["batch_step"] + 1
                    tail = [
                        j
                        for _, j in self.batch.plan[index : index + self.planner.depth]
                    ]
                self.planner.start(
                    raw, packet["head"], busy=execution.get("busy", False), tail=tail
                )
        view["lookahead"] = self.planner.snapshot()
        seq = view.get("batch")
        if seq and seq["status"] in ("running", "waiting"):
            panel = view.setdefault("panel", {})
            panel["headline"] = (
                f"已确认 {seq['confirmed']}/{seq['total']} · 等待当前画面回执"
                if seq["status"] == "waiting"
                else "按新画面继续"
            )
            panel["adapt"] = "剩余步骤  " + " → ".join(
                j.get("name") or j["kind"] for j in seq["next_steps"][:4]
            )
        elif seq and seq["status"] in ("done", "cancelled"):
            view.setdefault("panel", {})["headline"] = (
                seq["reason"] or "本批操作已经全部确认"
            )
        return view
