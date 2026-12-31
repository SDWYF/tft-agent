"""Continuous local-file vision, feedback and read-only tactics. No UI adapters."""

from __future__ import annotations
from collections import Counter, deque
from threading import Event
from time import perf_counter
from .observation_clock import StableShop
from .round_flow import RoundFlow
from .stream_vision import iter_frames, StreamReader
from .engine import UNITS
from .tempo import blocked_reason
from .standings_feed import StandingsFeed, FIELDS


class ReactionStream:
    """Single reader. Any uncertain transition immediately revokes old proposals."""

    def __init__(self, flow):
        self.flow = flow
        self.clock = StableShop()
        self.last = None
        self.phase = None
        self.phase_count = 0
        self.uncertain = False
        self.recheck_after = None
        self.was_stable = False

    def push(self, raw, pts_ms, *, fixture=None):
        if self.last is not None and pts_ms <= self.last:
            return None
        self.last = pts_ms
        if raw.get("own_board") is False or raw.get("health") == 0:
            self.clock = StableShop()
            self.phase = None
            self.phase_count = 0
            self.was_stable = False
            self.flow.suspend(
                "已结算" if raw.get("health") == 0 else "对手视角，等待己方棋盘确认"
            )
            return None
        phase = raw.get("phase")
        if raw.get("mode") not in ("standard", "normal") or phase not in (
            "prepare",
            "combat",
            "unknown",
        ):
            self.clock = StableShop()
            self.phase = None
            self.phase_count = 0
            self.uncertain = False
            self.was_stable = False
            self.flow.suspend("等待普通局稳定视角")
            return None
        if phase != self.phase:
            self.phase = phase
            self.phase_count = 0
            self.was_stable = False
        self.phase_count += 1
        c = self.clock
        if self._cursor_gap(raw, pts_ms):
            self.flow.suspend("等待光标移开")
            self.was_stable = False
            return None
        evt = c.consume(raw, pts_ms, market_only=True)
        if evt is not None:
            self.uncertain = evt["needs_recheck"]
            self.recheck_after = pts_ms + 180 if self.uncertain else None
        if c.candidate is None or c.awaiting_confirmation or c.start == pts_ms:
            self.was_stable = False
            self.flow.suspend()
            return None
        if self.uncertain:
            # Re-read from scratch on the same stable plateau. A non-shop
            # expense must not freeze the rest of the round indefinitely.
            if pts_ms < self.recheck_after or pts_ms - c.start < 100:
                self.flow.suspend("扣款和商店变化未对齐")
                self.was_stable = False
                return None
            self.uncertain = False
        first = not self.was_stable
        self.was_stable = self.phase_count >= 2
        state = dict(
            mode="normal",
            stage=raw["round"],
            level=raw["level"],
            shop=raw["shop"],
            gold=raw["gold"],
            phase=phase,
            xp=raw.get("xp"),
            locked=raw.get("locked", False),
        )
        if phase == "unknown" or self.phase_count < 2:
            state.update(market_only=True, phase="unknown")
        for k in FIELDS:
            if k in raw:
                state[k] = raw[k]
        ans = self.flow.observe(state, pts_ms=pts_ms, fixture=fixture)
        if not first and evt is None and not ans["receipts"]:
            return None
        return dict(
            time_s=round(pts_ms / 1000, 4),
            revision=ans["revision"],
            stage=state["stage"],
            phase=phase,
            health=raw.get("health"),
            rank=raw.get("rank"),
            gold=state["gold"],
            level=state["level"],
            changed=evt["changed"] if evt else [],
            shop=state["shop"],
            stable_ms=evt["elapsed_ms"] if evt else round(pts_ms - c.start, 3),
            receipts=ans["receipts"],
            hold=ans["hold"],
        )

    def _cursor_gap(self, raw, pts_ms):
        """A masked neighbour may interrupt two otherwise identical frames.

        Never publish the masked frame, never interpolate a name, never bridge
        over the target slot or changes in price, stage, or another visible slot.
        """
        c = self.clock
        shop = tuple(raw.get("shop") or ())
        if (
            not c.candidate
            or not c.last
            or not c.awaiting_confirmation
            or len(shop) != 5
            or shop.count("?") != 1
            or raw.get("menu")
            or blocked_reason(raw)
            or pts_ms - c.start > 140
        ):
            return False
        stage, level, gold, seen = c.candidate
        if (stage, level, gold) != (
            raw.get("round"),
            raw.get("level"),
            raw.get("gold"),
        ) or c.last[:2] != (stage, level):
            return False
        old = c.last[-1]
        changed = [i for i, v in enumerate(old) if v != seen[i]]
        if len(changed) != 1:
            return False
        i = changed[0]
        return (
            old[i] in UNITS
            and seen[i] == shop[i] == "-"
            and c.last[2] - gold == UNITS[old[i]]["cost"]
            and all(v == "?" or v == seen[j] for j, v in enumerate(shop))
        )


def replay(
    source,
    *,
    start_s=0,
    duration_s=None,
    speed=1,
    workers=2,
    fixture=None,
    cancel=None,
    reader=None,
    flow=None,
    on_update=None,
    on_event=None,
):
    """Read all frames. Use media timestamps for evidence, wall clock for timings."""
    from .stream import FramePump, ms

    cancel = cancel or Event()
    reader = reader or StreamReader()
    reader.reset()
    own = flow is None
    flow = flow or RoundFlow(workers=workers)
    adapter = ReactionStream(flow)
    scoreboard = StandingsFeed()
    frames = iter_frames(source, start_s=start_s, duration_s=duration_s, step=1)
    feed = FramePump(
        frames, cancel, speed=speed, prepare=lambda _: reader.preload("standard")
    )
    events = deque(maxlen=512)
    costs = deque(maxlen=4096)
    frames_seen = 0
    violations = 0
    counts = Counter()
    start = perf_counter()
    try:
        for idx, pts, arrived, frame in feed:
            frames_seen += 1
            nominal = (
                (feed.origin[1] + (pts - feed.origin[0]) / speed) if speed else arrived
            )
            raw = reader.read(frame)
            raw.update(scoreboard.observe(frame, pts * 1000, **flow.scout_targets()))
            if speed and perf_counter() - nominal > 0.360:
                raw = dict(raw, stale=True)
            counts[raw.get("phase", "unknown")] += 1
            event = adapter.push(raw, pts * 1000, fixture=fixture)
            lag = round((perf_counter() - arrived) * 1000, 3)
            costs.append(lag)
            if event is not None:
                event.update(
                    read_ms=lag,
                    index=idx,
                    feedback_ms=round((perf_counter() - nominal) * 1000, 3),
                )
                events.append(event)
                if on_event is not None:
                    # Long demonstrations must also retain events before the
                    # bounded diagnostics buffer. No external input is sent.
                    from copy import deepcopy

                    on_event(deepcopy(event))
            if on_update is not None:
                on_update(
                    dict(
                        index=idx,
                        pts_s=round(pts, 4),
                        frames=frames_seen,
                        skipped=feed.skipped,
                        standings=scoreboard.patch,
                    )
                )
            if cancel.is_set():
                break
        if not frames_seen and not cancel.is_set():
            raise ValueError("选定时段无可用帧")
        if cancel.is_set():
            flow.suspend("复盘已取消")
        settled = flow.drain(timeout=0.5)
        with flow.cv:
            history = {r["revision"]: r for r in flow.history}
            for e in events:
                row = history.get(e["revision"])
                if row and abs(row["pts_ms"] - e["time_s"] * 1000) < 0.2:
                    e["timing"] = row
                    for key, dt in row["elapsed_ms"].items():
                        e[key + "_ms"] = round(
                            e["stable_ms"] + e["read_ms"] + dt - row["submit_ms"], 3
                        )
                violations += int(bool(e["hold"] and e.get("first_proposal_ms")))
            return dict(
                read_only=True,
                fixture=bool(fixture),
                source_frames=feed.produced,
                standings=dict(
                    samples=scoreboard.samples,
                    confirmed=scoreboard.confirmed,
                    last=scoreboard.patch,
                    away=scoreboard.away,
                ),
                frames=frames_seen,
                skipped=feed.skipped,
                phase_frames=dict(counts),
                elapsed_s=round(perf_counter() - start, 3),
                warm_ms=round(feed.warm_ms, 3),
                arrival_to_feedback_ms=ms(costs),
                counts=dict(flow.counts),
                drained=settled,
                cancelled=cancel.is_set(),
                hold_violations=violations,
                events=list(events),
                last=flow.snapshot(),
            )
    finally:
        if own:
            flow.close()
