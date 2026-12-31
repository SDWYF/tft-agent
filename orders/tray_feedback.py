"""Evidence from the ten visible tray slots. Never infers who received an item."""

from __future__ import annotations
from collections import deque

CAP = 10


def known(x):
    return isinstance(x, str) and x not in ("", "?", "-")


def shifted(before, after, slot):
    """A source was consumed or moved. Only a full tray can reveal an extra tail."""
    old = tuple(before)
    new = tuple(after)
    n = len(old)
    if not 0 <= slot < n <= CAP or not known(old[slot]):
        return None
    refill = n == CAP and len(new) == CAP
    if not refill and len(new) != n - 1:
        return None
    expected = old[:slot] + old[slot + 1 :]
    if new[: n - 1] != expected:
        return None
    if not all(known(x) for x in expected if x != "?"):
        return None
    if "?" in old and (not refill or old.count("?") > 1):
        return None
    if refill:
        if (
            not known(new[-1])
            or new == old
            or not any(
                known(x) and known(y) and x != y for x, y in zip(old[slot:], new[slot:])
            )
        ):
            return None
        return "refilled"
    return "removed"


class TrayEvidence:
    """Track one drag across its optional target click. Never modify a roster."""

    def __init__(self):
        self.last = None
        self.pending = None
        self.history = deque(maxlen=12)
        self.stamp = None

    def observe(self, stage, ms, items, action=(), visible=True):
        if self.stamp is not None and ms <= self.stamp:
            return None
        self.stamp = ms
        tray = tuple(items or ())
        if not visible or not stage:
            self.pending = self.last = None
            self.history.clear()
            return None
        while self.history and (
            self.history[0][0] != stage or ms - self.history[0][1] > 1200
        ):
            self.history.popleft()
        if self.last and (self.last[0] != stage or ms - self.last[1] > 12500):
            self.last = None
        if self.pending and (
            self.pending["stage"] != stage or ms - self.pending["t"] > 11000
        ):
            self.pending = None
        if action:
            pair = (
                isinstance(action, (list, tuple))
                and len(action) >= 2
                and all(type(v) is int for v in action[:2])
            )
            if (
                pair
                and len(action) == 4
                and 0 <= action[0] < 69
                and self.last
                and type(action[1]) is int
            ):
                i = round((action[1] - 300) / 58)
                prev = self.last[2]
                self.pending = None
                # The reader often sees an item leave the tray before the
                # operator finishes reporting the drag. Look back at most 1.2s.
                prev = next(
                    (q[2] for q in reversed(self.history) if shifted(q[2], tray, i)),
                    prev,
                )
                if (
                    0 <= i < len(prev)
                    and abs(action[1] - (300 + 58 * i)) <= 22
                    and known(prev[i])
                ):
                    self.pending = dict(
                        stage=stage,
                        t=ms,
                        slot=i,
                        old=prev,
                        xy=action[2:],
                        seen=None,
                        since=ms,
                        stamp=ms,
                    )
            elif self.pending:
                if (
                    not pair
                    or len(action) != 2
                    or any(
                        abs(x - y) > 40 for x, y in zip(self.pending["xy"], action[:2])
                    )
                ):
                    self.pending = None
        p = self.pending
        if p:
            change = shifted(p["old"], tray, p["slot"])
            if not change or p["seen"] != tray or ms - p["stamp"] > 600:
                p["since"] = ms
            p["stamp"] = ms
            if change and p["seen"] == tray and ms - p["since"] >= 500:
                self.pending = None
                self.last = (stage, ms, tray)
                self.history.clear()
                return dict(
                    status=change,
                    slot=p["slot"] + 1,
                    item=p["old"][p["slot"]],
                    elapsed_ms=round(ms - p["t"]),
                    target_verified=False,
                )
            p["seen"] = tray if change else None
        if tray and len(tray) <= CAP:
            # A cursor or tooltip can hide the selected source before the drag.
            # Keep its last identity only while every other visible slot agrees.
            if self.last and "?" in tray:
                prev = self.last[2]
                if len(prev) == len(tray) and all(
                    x == "?" or x == y for x, y in zip(tray, prev)
                ):
                    self.history.append((stage, ms, prev))
                    return None
            self.last = (stage, ms, tray)
            self.history.append(self.last)
        else:
            self.last = None
            self.history.clear()
        return None
