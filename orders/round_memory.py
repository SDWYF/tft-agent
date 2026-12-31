"""Temporal evidence for offline round reviews. No input or capture."""

from __future__ import annotations
from collections import defaultdict, deque
from math import ceil
from .choice_ahead import BASIC


class RoundMemory:
    """Preserve per-copy component ages. Retried work is keyed to unit and tray."""

    def __init__(self):
        self.stage = None
        self._copies = {}
        self._tray = ()
        self._fail = {}
        self._seen = set()
        self._round = 0

    def update(self, stage, items, roster, *, receipt=None, visible=True):
        """Call once per accepted observation. Receipts require an id and explicit outcome."""
        if stage and self.stage != stage:
            self.stage = stage
            self._round += 1
            self._fail.clear()
            self._seen.clear()
        current = tuple(items or ())
        # A partially obscured tray is not evidence of a consumed component.
        visible = (
            visible and items is not None and not any(x in ("?", None) for x in current)
        )
        ages = {}
        if visible and stage and items is not None:
            # Compression of the tray only changes positions. When indistinguishable
            # copies disappear, retain the younger ones to avoid overstating age.
            if current != self._tray:
                self._fail.clear()
            grouped = defaultdict(list)
            for i, gear in enumerate(current, 1):
                if gear in BASIC:
                    grouped[gear].append(i)
            copies = {}
            for gear, slots in grouped.items():
                born = self._copies.get(gear, [])[-len(slots) :]
                born += [self._round] * (len(slots) - len(born))
                copies[gear] = born
                for i, b in zip(slots, born):
                    ages[str(i)] = self._round - b
            self._copies = copies
            self._tray = current
        for pos, (identity, _) in list(self._fail.items()):
            if self.identity(roster.get(pos, {})) != identity:
                self._fail.pop(pos)
        if (
            receipt
            and visible
            and receipt.get("id")
            and receipt.get("kind") in ("equip", "reforge")
        ):
            ref = receipt["id"]
            pos = receipt.get("pos")
            person = roster.get(pos, {})
            same = (
                bool(person)
                and receipt.get("stage") == stage
                and receipt.get("name") == person.get("name")
                and self._tray == tuple(receipt.get("tray") or ())
            )
            if same and ref not in self._seen:
                self._seen.add(ref)
                if receipt.get("outcome") == "unchanged":
                    key = self.identity(person)
                    self._fail[pos] = (key, 1 + self._fail.get(pos, (key, 0))[1])
                elif receipt.get("outcome") == "confirmed":
                    self._fail.pop(pos, None)
        return dict(
            item_age_rounds=ages, failed_gear={k: v[1] for k, v in self._fail.items()}
        )

    @staticmethod
    def identity(person):
        return (
            person.get("name"),
            person.get("stars"),
            None if person.get("gear") is None else tuple(person["gear"]),
        )


class Pace:
    """Round-trip gaps, measured independently of the recognition kernel."""

    def __init__(self):
        self.samples = deque(maxlen=20)
        self.last = None
        self.observed = None

    def observe(self, ts_ms, *, same_scene=True, has_action=True):
        if self.observed is not None and ts_ms <= self.observed:
            return self.step_ms()
        self.observed = ts_ms
        if not same_scene:
            self.last = None
        if not has_action:
            return self.step_ms()
        if self.last is not None:
            gap = ts_ms - self.last
            if 0 < gap <= 15000:
                self.samples.append(gap)
        self.last = ts_ms
        return self.step_ms()

    def step_ms(self):
        if len(self.samples) < 4:
            return 5300
        times = sorted(self.samples)
        return max(100, round(times[ceil(0.75 * len(times)) - 1]))
