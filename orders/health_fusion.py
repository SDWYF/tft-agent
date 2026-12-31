"""Per-match standard HUD fusion. No extrapolation through a dark or missing badge."""

from .hud_2400 import HealthGate


class HealthFusion:
    def __init__(self):
        self.badge = HealthGate()
        self.source = "unknown"
        self.conflicts = 0
        self.last = None
        self.positive = None

    def read(self, frame, stamp, board, explicit=None):
        self.source = "unknown"
        if self.last is not None and stamp <= self.last:
            return None
        self.last = stamp
        seen = self.badge.observe(frame, stamp)
        table = board.get("health")
        if board.get("own_board") is False or board.get("scout_rank") is not None:
            self.positive = None
            self.source = "away"
            return None
        if table == 0 or seen == 0 or explicit == 0:
            self.source = "result"
            self.positive = None
            return 0
        if table is not None and seen is not None and seen != table:
            self.conflicts += 1
            self.positive = None
            self.source = "conflict"
            return None
        if type(table) is int and 0 < table <= 100:
            self.source = "table+badge" if seen == table else "table"
            self.positive = (stamp, table)
            return table
        if seen is not None:
            self.source = "badge"
            self.positive = (stamp, seen)
            return seen
        # On the first clear frame after a short obstruction require a new
        # positive glyph identical to a recent, independently confirmed read.
        if (
            self.positive
            and stamp - self.positive[0] <= 1800
            and self.badge.value == self.positive[1]
        ):
            self.source = "reacquired"
            return self.badge.value
        if type(explicit) is int and 0 < explicit <= 100:
            self.source = "operator"
            return explicit
        return None
