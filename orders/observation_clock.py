"""Run recognition at video time, only publishing confirmed changes to the observer."""

from __future__ import annotations
import json
import time
from concurrent.futures import ThreadPoolExecutor
from .engine import UNITS
from .review_lane import ReviewLane
from .stream_vision import StreamReader, iter_frames
from .verify_offline import ROOT, OUT, dump, stats


class StableShop:
    """Read-only. A change needs two consecutive readings, never a stale fallback."""

    def __init__(self):
        self.last = None
        self.candidate = None
        self.observed_at = None
        self.start = None
        self.changed_at = None
        self.suspect_at = None

    @property
    def awaiting_confirmation(self):
        return self.suspect_at is not None or (
            self.candidate is not None and self.candidate != self.last
        )

    def consume(self, s, ms, *, market_only=False):
        if self.observed_at is not None and ms <= self.observed_at:
            return None
        if self.observed_at is not None and ms - self.observed_at > 350:
            self.candidate = None
            self.changed_at = None
            self.suspect_at = None
        self.observed_at = ms
        shop = tuple(s.get("shop") or ())
        if (
            not s.get("round")
            or (
                s.get("phase") != "prepare"
                and not (market_only and s.get("phase") in ("combat", "unknown"))
            )
            or not s.get("level")
            or s.get("gold") is None
            or len(shop) != 5
            or any(v != "-" and v not in UNITS for v in shop)
            or any(
                s.get(x)
                for x in (
                    "menu",
                    "dragging",
                    "stale",
                    "selected",
                    "occluded",
                    "paused",
                    "stop_requested",
                    "pending_merge",
                    "detail_open",
                )
            )
            or s.get("own_board") is False
            or (s.get("age_ms") or 0) > 360
        ):
            self.candidate = None
            self.changed_at = None
            self.suspect_at = None
            return None
        state = (s["round"], s["level"], s["gold"], shop)
        # Do not stop extra sampling on the first flicker back to the old
        # tile. Include that interval in the time from the original suspicion.
        if self.suspect_at is not None and (
            self.last[0] != state[0]
            or (self.last == state and ms - self.suspect_at >= 180)
        ):
            self.suspect_at = None
        if self.last == state:
            self.changed_at = None
        elif self.changed_at is None or (
            self.candidate and self.candidate[0] != state[0]
        ):
            self.changed_at = ms
        if self.candidate != state:
            self.candidate = state
            self.start = ms
            return None
        if self.last == state:
            return None
        old = self.last
        same = old and old[0] == state[0]
        slots = (
            [i + 1 for i, (x, y) in enumerate(zip(old[-1], shop)) if x != y]
            if same
            else []
        )
        likely = None
        # A sold tile can render before the money changes or vice versa.
        # Keep sampling, but don't block indefinitely on a free purchase.
        partial = (
            same
            and old[1] == state[1]
            and (
                (not slots and old[2] > state[2])
                or (
                    len(slots) == 1 and shop[slots[0] - 1] == "-" and old[2] == state[2]
                )
            )
        )
        if partial and self.suspect_at is None:
            self.suspect_at = self.changed_at
        elapsed = ms - (
            self.suspect_at if self.suspect_at is not None else self.changed_at
        )
        if partial and elapsed < 180:
            return None
        self.last = state
        self.changed_at = None
        self.suspect_at = None
        if len(slots) == 1 and old[1] == state[1]:
            idx = slots[0] - 1
            name = old[-1][idx]
            if (
                shop[idx] == "-"
                and name in UNITS
                and old[2] - state[2] == UNITS[name]["cost"]
            ):
                likely = name
        return dict(
            round=state[0],
            level=state[1],
            gold=state[2],
            shop=list(shop),
            changed=slots,
            possible_purchase=likely,
            gold_delta=state[2] - old[2] if same else None,
            needs_recheck=bool(partial),
            stable_ms=round(ms - self.start, 2),
            elapsed_ms=round(elapsed, 2),
            read_only=True,
        )


def _sample(r, game, start, duration, wait, lane, pool, burst):
    clock = StableShop()
    stream = iter_frames(
        ROOT / "data/vision_s19/games" / (game + ".mp4"),
        start_s=start,
        duration_s=duration,
        step=1 if burst else 3,
    )
    frame_delays = []
    events = []
    # Only the shop, stage, level and gold are read from these clips. Supply
    # fixed fixtures for the missing inputs and never edit a real game ledger.
    roster = {}
    future = None

    def delayed_reply(ticket):
        time.sleep(wait)
        return lane.submit(dict(id=ticket["id"], text="仅用于测试回放"))

    for index, (_, pts, f) in enumerate(stream):
        if burst and index % 3 and not clock.awaiting_confirmation:
            continue
        if not frame_delays:
            zero = time.perf_counter()
            first = pts
        deadline = zero + pts - first
        time.sleep(max(0, deadline - time.perf_counter()))
        a = r.read(f)
        event = clock.consume(a, pts * 1000)
        end = time.perf_counter()
        frame_delays.append(1000 * (end - deadline))
        if event:
            if future is None:
                names = [
                    "安妮",
                    "伊莉丝",
                    "吉格斯",
                    "布隆",
                    "塔里克",
                    "阿木木",
                    "金克丝",
                ]
                roster = {
                    f"r1c{i}": dict(name=n, stars=1, gear=[])
                    for i, n in enumerate(names[: event["level"]], 1)
                }
            elif event["possible_purchase"]:
                cell = next(
                    (f"b{i}" for i in range(1, 10) if f"b{i}" not in roster), None
                )
                if cell:
                    roster[cell] = dict(
                        name=event["possible_purchase"], stars=1, gear=[]
                    )
            state = dict(
                mode="normal",
                phase="prepare",
                stage=event["round"],
                level=event["level"],
                gold=event["gold"],
                shop=event["shop"],
                xp=None,
                roster=roster,
                health=70,
                items=[],
                request_review=future is None,
                pending_changes=event["needs_recheck"],
            )
            result = lane.observe(state)
            ready = time.perf_counter()
            if future is None:
                future = pool.submit(delayed_reply, lane.ticket())
            head = result["queue"][:1]
            event.update(
                time_s=round(pts, 3),
                ready_before_return=not future.done(),
                processed_s=round(end - zero, 3),
                plan_ms=round((ready - end) * 1000, 3),
                since_first_frame_ms=round(
                    event["elapsed_ms"] + (ready - deadline) * 1000, 3
                ),
                event=result["event"],
                proposal=[
                    {k: j.get(k) for k in ("kind", "slot", "name")} for j in head
                ],
            )
            events.append(event)
    received = future.result() if future is not None else None
    return dict(
        game=game,
        start_s=start,
        duration_s=duration,
        frames=len(frame_delays),
        lag_ms=stats(frame_delays),
        adviser_reply_accepted=received,
        events=events,
    )


def sample(r, game, start, duration, wait, *, burst=False):
    lane = ReviewLane()
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            return _sample(r, game, start, duration, wait, lane, pool, burst)
    finally:
        lane.close()


def main():
    from argparse import ArgumentParser

    parser = ArgumentParser()
    parser.add_argument("--burst", action="store_true", help="发现变化后加读相邻帧")
    burst = parser.parse_args().burst
    r = StreamReader().preload("standard")
    root = OUT / "等待时间核验.json"
    lag = json.loads(root.read_text(encoding="utf-8"))["gaps_seconds"]["median"]
    runs = []
    for name, t in [("R1", 83), ("R1", 1053), ("T1", 645)]:
        r.reset()
        a = sample(r, name, t, 6, lag, burst=burst)
        print(
            name,
            t,
            a["frames"],
            a["lag_ms"],
            [
                (e["changed"], e["gold_delta"], e["ready_before_return"])
                for e in a["events"]
            ],
            flush=True,
        )
        runs.append(a)
    report = dict(
        artificial_delay_s=lag,
        burst=burst,
        change_ms=stats(
            [
                e["since_first_frame_ms"]
                for run in runs
                for e in run["events"]
                if e["changed"]
            ]
        ),
        runs=runs,
        scope="录像原速读回合、等级、商店和金币。血量和名单用测试数据，单格消失且价格吻合时模拟入席。两帧稳定后重新规划，不产生输入。",
    )
    baseline = OUT / "原速回放.json"
    if burst and baseline.exists():

        def trace(data):
            return [
                [
                    (e["round"], e["level"], e["shop"], e["gold"], e["proposal"])
                    for e in run["events"]
                ]
                for run in data["runs"]
            ]

        report["matches_baseline"] = trace(report) == trace(
            json.loads(baseline.read_text(encoding="utf-8"))
        )
    dump(OUT / "变化加采.json" if burst else baseline, report)
    print(report["change_ms"], report.get("matches_baseline"))


if __name__ == "__main__":
    main()
