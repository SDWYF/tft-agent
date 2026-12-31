"""Attach sampled scoreboards to recorded HD frames. Keep unknown fields empty."""

from __future__ import annotations
from standings import Session

FIELDS = (
    "health",
    "rank",
    "alive_count",
    "scout_rank",
    "tied",
    "rivals",
    "recent_loss",
    "loss_age_ms",
    "at_risk_of_repeat_loss",
    "margin_to_top4",
)


class StandingsFeed:
    def __init__(self):
        self.session = Session()
        self.last = None
        self.away = False
        self.patch = {}
        self.rows = []
        self.competition = {}
        self.samples = 0
        self.confirmed = 0

    def observe(self, frame, pts_ms, *, own_board=None, target_traits=None, core=None):
        if self.last is not None and pts_ms < self.last:
            return {}
        if frame.shape[:2] not in {(1080, 1920), (1152, 2048), (1440, 2560)}:
            self.patch = {}
            return {}
        if self.last is None or pts_ms - self.last >= 100:
            self.last = pts_ms
            self.samples += 1
            r = self.session.observe(
                frame, pts_ms, target_traits=target_traits, core=core
            )
            self.rows = r.get("rows") or []
            self.competition = r.get("competition") or {}
            patch = r["patch"]
            self.confirmed += int("health" in patch)
            # Clear each missing measurement on the next *sample*, not on each
            # video frame. A disappeared arrow alone cannot prove a return.
            self.patch = {
                k: patch.get(k) for k in ("health", "rank", "alive_count", "tied")
            }
            self.patch["scout_rank"] = r.get("scout_rank")
            self.patch["rivals"] = (r["competition"] or {}).get("rivals", [])
            situation = r.get("situation") or {}
            for k in (
                "recent_loss",
                "loss_age_ms",
                "at_risk_of_repeat_loss",
                "margin_to_top4",
            ):
                self.patch[k] = situation.get(k)
        if self.patch.get("scout_rank") is not None or own_board is False:
            self.away = True
        elif own_board is True:
            self.away = False
        result = dict(self.patch)
        if self.away:
            result["own_board"] = False
        return result
