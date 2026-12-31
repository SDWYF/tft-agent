"""Adapter from the frame reader to the common incremental scheduler.

No alternate planning pool. Frame timestamps may be recorded media PTS. Internal
worker deadlines and advisory tickets use the process monotonic clock.
"""

from .round_flow import RoundFlow, clock_ms


class FrameLane:
    def __init__(self, flow=None, *, budget_ms=8.0):
        # Three local jobs, with one slot each even when both other jobs stall.
        self.flow = flow if flow is not None else RoundFlow(workers=3, live_view=True)
        self.budget_ms = budget_ms
        self._ticket_id = None
        self._owner = None

    def close(self):
        self.flow.close()

    def ticket(self):
        return self.flow.strategy.ticket()

    @property
    def reply(self):
        return self.flow.strategy.reply

    def submit(self, answer):
        return self.flow.reply(answer)

    def observe(self, state, *, now_ms=None, gate=None):
        start = clock_ms()
        submitted = self.flow.observe(state, pts_ms=now_ms, gate=gate)
        view = self.flow.first(submitted, budget_ms=self.budget_ms)
        ticket = view.get("review_request") or {}
        ask = bool(ticket and ticket.get("id") != self._ticket_id)
        self._ticket_id = ticket.get("id")
        event = view.get("event")
        signature = (view.get("revision"), view.get("owner"))
        if view.get("owner"):
            event = "same_proposal" if signature == self._owner else "local"
        elif not view.get("hold") and state.get("phase") == "combat":
            event = "forecast"
        self._owner = signature
        errors = view.get("errors") or {}
        if errors and not view.get("ready"):
            view["error"] = str(errors)
        timing = view.get("timing") or {}
        view.update(
            event=event,
            ask=ask,
            pending_review=bool(ticket),
            rev=view.get("revision"),
            timing=dict(
                local_ms=round(clock_ms() - start, 3),
                workers_ms=timing.get("workers_ms", {}),
                requires_strategy_reply=False,
                first_proposal_ms=(timing.get("elapsed_ms") or {}).get(
                    "first_proposal"
                ),
                pending=view.get("pending", []),
                hits=timing.get("hits", []),
                precomputed=timing.get("precomputed", []),
            ),
        )
        return view
