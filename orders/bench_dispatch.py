"""Offline replay of two completed local sessions. Never captures or controls a client.

The operator's 'time' is the marker created AFTER the UI call returned.
It has no identified model-start or input-start edge. The sample ledgers
and replayed video are kept separate to avoid silently fitting the result.
"""

from __future__ import annotations
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from unittest.mock import patch
import json
import cv2
import numpy as np
from .recordings import open_recording
from . import field_session
from .fast_dispatch import FastDispatch
from .round_timer import read_seconds
from .session_paths import session_path

BASE = Path(__file__).resolve().parents[1]
OUT = BASE / "outputs" / "双局对照复盘"
WORK = BASE / "work" / "dispatch_compare"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def rows(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream]


def stats(series):
    return dict(
        n=len(series),
        **(
            {
                k: round(float(np.percentile(series, p)), 4)
                for k, p in (("p50", 50), ("p75", 75), ("p95", 95))
            }
            if len(series)
            else {}
        ),
    )


def label(a):
    if not isinstance(a, list):
        return "key"
    if len(a) == 4:
        return "gear_drag" if a[0] < 69 else "unit_drag"
    if len(a) == 3:
        return "hover" if a[2] == "H" else "right" if a[2] == "R" else "multi"
    if len(a) == 2 and a[0] < 69:
        return "tray_click"
    return "click"


def obs_state(e):
    o = e["obs"]
    return dict(
        mode="normal",
        stage=o.get("stage"),
        phase=o.get("phase"),
        health=o.get("health"),
        rank=o.get("rank"),
        roster=e.get("roster") or {},
        level=o.get("lv"),
        gold=o.get("g"),
        shop=o.get("shop") or [],
        items=o.get("gear"),
        seconds_left=o.get("seconds_left"),
        step_ms=o.get("step_ms"),
        xp=o.get("xp"),
        clock_required=True,
        dragging=o.get("selling"),
        choice=o.get("menu"),
    )


def analyze(session, notes, events):
    lookup = {int(e["token"]): n for n, e in enumerate(events)}
    markers = [m for m in notes if m.get("action")]
    offsets = []
    gates = []
    visible = []
    duplicate_steps = []
    repeats = Counter()
    sequence = []
    for i, m in enumerate(markers):
        k = lookup[round(m["at"] * 1000)]
        e = events[k]
        assert e["action"] == m["action"]
        mark_ms = m["time"] * 1000
        stamp = e["wall"] * 1000
        offsets.append(stamp - mark_ms)
        if i:
            prev = markers[i - 1]
            old = lookup[round(prev["at"] * 1000)]
            gap = mark_ms - prev["time"] * 1000
            before = events[old]
            after = before["wall"] * 1000
            assert mark_ms > after
            within = events[old + 1 : k]
            fields = ("stage", "g", "shop", "gear", "health", "lv", "phase")
            changed = next(
                (
                    x
                    for x in within
                    if any(
                        x["obs"].get(key) != before["obs"].get(key) for key in fields
                    )
                ),
                None,
            )
            known_shop = next(
                (
                    x
                    for x in within
                    if len(x["obs"].get("shop") or []) == 5
                    and "?" not in x["obs"]["shop"]
                    and all(
                        x["obs"].get(key) is not None for key in ("stage", "g", "lv")
                    )
                    and len(before["obs"].get("shop") or []) == 5
                    and "?" not in before["obs"]["shop"]
                    and before["obs"].get("g") is not None
                    and before["obs"].get("stage")
                    and (
                        before["obs"].get("stage") != x["obs"].get("stage")
                        or before["obs"]["shop"] != x["obs"]["shop"]
                    )
                ),
                None,
            )
            sequence.append(
                dict(
                    gap_ms=gap,
                    prev_marker_to_event_ms=after - prev["time"] * 1000,
                    event_to_next_marker_ms=mark_ms - after,
                    next_marker_before_new_scene=before["obs"].get("stage")
                    == e["obs"].get("stage"),
                    observed_changes=bool(changed),
                    known_shop_change=bool(known_shop),
                )
            )
            if known_shop:
                visible.append(mark_ms - known_shop["wall"] * 1000)
            if m["action"] == prev["action"]:
                repeats[label(m["action"])] += 1
        a = m["action"]
        if label(a) == "gear_drag":
            level = (m["feedback"].get("stage"), round((a[1] - 300) / 58))
            prior = next(
                (
                    old
                    for old in reversed(markers[:i])
                    if label(old["action"]) == "gear_drag"
                    and (
                        old["feedback"].get("stage"),
                        round((old["action"][1] - 300) / 58),
                    )
                    == level
                    and abs(old["action"][2] - a[2]) <= 48
                    and abs(old["action"][3] - a[3]) <= 48
                    and m["time"] - old["time"] <= 18
                ),
                None,
            )
            if prior:
                duplicate_steps.append((m["time"] - prior["time"]) * 1000)
        if (
            isinstance(a, list)
            and len(a) == 2
            and a[1] == 1052
            and a[0] in range(660, 1560, 216)
        ):
            slot = (a[0] - 660) // 216 + 1
            # A persistent two-observation transition with one matching cleared slot.
            for n in range(k, k - 8, -1):
                if n < 1 or n + 1 >= len(events):
                    continue
                prev, cur, nxt = [z["obs"] for z in events[n - 1 : n + 2]]
                if any(
                    len(x.get("shop") or []) != 5 or x.get("g") is None
                    for x in (prev, cur, nxt)
                ):
                    continue
                if (
                    not prev.get("stage")
                    or prev["stage"] != cur["stage"]
                    or cur["stage"] != nxt["stage"]
                ):
                    continue
                before = prev["shop"]
                if (
                    before[slot - 1] in ("?", "-")
                    or cur["shop"][slot - 1] != "-"
                    or cur["shop"] != nxt["shop"]
                ):
                    continue
                if (
                    sum(x != y for x, y in zip(before, cur["shop"])) != 1
                    or not 0 < prev["g"] - cur["g"] <= 10
                    or cur["g"] != nxt["g"]
                ):
                    continue
                lead = mark_ms - events[n]["wall"] * 1000
                gates.append(
                    dict(
                        stage=cur["stage"],
                        slot=slot,
                        name=before[slot - 1],
                        first_visible_event_to_marker_ms=round(lead, 3),
                    )
                )
                break

    packet_times = []
    dispatcher = FastDispatch()
    counts = Counter()
    takes = 0
    orphan = 0
    for e in events:
        state = obs_state(e)
        ms = int(e["token"])
        display = dict(
            queue=e["queue"],
            owner=e["owner"],
            error=e["obs"].get("error"),
            hold=e["obs"].get("hold"),
        )
        start = perf_counter_ns()
        f = dispatcher.observe(state, display, now_ms=ms, action=e["action"])
        packet_times.append((perf_counter_ns() - start) / 1e6)
        counts[f["event"]] += 1
        if f["head"] and dispatcher.take(f["revision"], now_ms=ms + 1):
            takes += 1
        if dispatcher.take(f["revision"], now_ms=ms + 361):
            orphan += 1
    gap = [x["gap_ms"] for x in sequence]
    return dict(
        session=session,
        markers=len(markers),
        action_types=Counter(label(x["action"]) for x in markers),
        frame_events=len(events),
        feedback_gap_ms=stats(np.diff([x["at"] for x in markers]) * 1000),
        marker_gap_ms=stats(gap),
        marker_to_event_ms=stats(offsets),
        event_to_next_marker_ms=stats([x["event_to_next_marker_ms"] for x in sequence]),
        marker_to_event_share_pct=round(
            100 * sum(x["prev_marker_to_event_ms"] for x in sequence) / sum(gap), 2
        ),
        total_prompt_model_ms=None,
        measured_model_intervals=sum(
            x.get("timing", {}).get("strategy_turnaround_ms") is not None
            for x in events
        ),
        vision_ms=stats([x["timing"]["vision_ms"] for x in events]),
        local_ms=stats(
            [x["timing"]["local_ms"] for x in events if "local_ms" in x["timing"]]
        ),
        scene_change_intervals=sum(x["observed_changes"] for x in sequence),
        complete_shop_change_count=len(visible),
        shop_changes_before_next_marker=sum(t > 0 for t in visible),
        cleared_slot_stats=stats(
            [z["first_visible_event_to_marker_ms"] for z in gates]
        ),
        before_marker_slots=[
            z for z in gates if z["first_visible_event_to_marker_ms"] > 0
        ],
        exact_adjacent_inputs=repeats,
        nearby_drag_repeats_ms=stats(duplicate_steps),
        packet_cpu_ms=stats(packet_times),
        packet_events=counts,
        recorded_queue_samples=sum(bool(x["queue"]) for x in events),
        lease_deliveries=takes,
        stale_deliveries=orphan,
    )


def frames(session, notes, events, index, folder, *, port=None, count=21, tail=0):
    d = session_path(session)
    video = read(d / "game.json")
    start = video["start"]
    operator = notes[index]
    marker = operator["at"] - start
    cap = open_recording(d / "game.mkv")
    if not cap.isOpened():
        raise RuntimeError("无法读取录像")
    samples = []
    times = np.array([int(e["token"]) for e in events])
    with patch.object(field_session, "D", folder):
        observer = field_session.Reviewer(port=port)
        local = observer.dispatch
        original = observer.lane.observe
        cache = {}

        def tap(state, **kwargs):
            display = original(state, **kwargs)
            cache["pending"] = bool(display.get("pending_review"))
            cache["ask"] = bool(display.get("ask"))
            cache["state"] = state
            cache["display"] = display
            return display

        observer.lane.observe = tap
        try:
            fps = cap.get(cv2.CAP_PROP_FPS)
            if fps <= 0:
                raise RuntimeError("帧率无效")
            first = round((marker - 3.5) * fps)
            cap.set(cv2.CAP_PROP_POS_FRAMES, first)
            prior = first - 1
            notified = False
            for i in range(count + tail):
                if i >= count:
                    if not observer.executor.snapshot()["pending"]:
                        break
                    # No more new actions. Continue watching until the last
                    # observed transition resolves or its guard times out.
                    port.expected = ()
                frame_no = first + round(i * 0.25 * fps)
                for _ in range(frame_no - prior):
                    if not cap.grab():
                        raise RuntimeError("录像采样中断")
                ok, f = cap.retrieve()
                if not ok:
                    raise RuntimeError("无法读取该采样帧")
                prior = frame_no
                media = frame_no / fps
                ms = round((start + media) * 1000)
                t0 = perf_counter_ns()
                # No future labels: only prior roster and measured pace are seeded.
                prior_event = events[
                    max(0, int(times.searchsorted(ms, side="right")) - 1)
                ]
                manual = dict(
                    set=19,
                    own_board=True,
                    roster=prior_event["roster"],
                    step_ms=prior_event["obs"].get("step_ms", 5300),
                    request_review=True,
                )
                action = []
                if port is None and not notified and media >= marker:
                    action = operator["action"]
                    notified = True
                req = dict(
                    token=str(ms),
                    observed_ms=ms,
                    native_seconds=read_seconds(f),
                    set=manual,
                    action=action,
                    width=0,
                )
                cache.clear()
                brief = observer.read(
                    cv2.resize(f, (2048, 1152), interpolation=cv2.INTER_AREA), req
                )
                if not cache:
                    raise RuntimeError(f"识别未产生输出 {brief.get('error')}")
                tick = perf_counter_ns()
                packet = brief["fast"]
                execution = brief.get("execution") or {}
                delivered = (
                    local.take(packet["revision"], now_ms=ms + 1)
                    if port is None
                    else any(
                        e["status"] == "accepted" for e in execution.get("events", [])
                    )
                )
                end = perf_counter_ns()
                if delivered and local.take(packet["revision"], now_ms=ms + 2):
                    raise RuntimeError("同一提议重复签收")
                if local.snapshot(now_ms=ms + 361).get("head"):
                    raise RuntimeError("过期后仍有提议")
                h = packet["head"] or {}
                samples.append(
                    dict(
                        t_s=round(media, 3),
                        receipts_only=i >= count,
                        relative_marker_ms=round((media - marker) * 1000),
                        stage=brief.get("stage"),
                        gold=brief.get("g"),
                        phase=brief.get("phase"),
                        clock=brief.get("seconds_left"),
                        head=h.get("kind"),
                        name=h.get("name"),
                        slot=h.get("slot"),
                        taken=bool(delivered),
                        feedback=packet["feedback"],
                        pending=cache["pending"],
                        execution=execution,
                        errors=brief.get("worker_errors") or brief.get("error"),
                        workers=brief.get("workers", []),
                        timing=brief.get("timings", {}),
                        strategy_requested=cache["ask"],
                        event=packet["event"],
                        packet_ms=round((end - tick) / 1e6, 4),
                        frame_to_consumer_ms=round((end - t0) / 1e6, 3),
                    )
                )
        finally:
            observer.close()
            cap.release()
    return dict(
        session=session,
        index=index,
        no_model_reply=True,
        strategies_requested=sum(r["strategy_requested"] for r in samples),
        proposals_during_pending=sum(r["pending"] and r["taken"] for r in samples),
        feedback_during_pending=sum(
            bool(r["pending"] and r["feedback"]) for r in samples
        ),
        accepted=[
            (r["t_s"], r["name"], r["slot"])
            for r in samples
            if r["taken"] and r["head"] == "buy"
        ],
        visible=[
            (r["t_s"], r["feedback"]["name"], r["feedback"]["slot"])
            for r in samples
            if r["feedback"]
        ],
        elapsed_ms=stats([r["frame_to_consumer_ms"] for r in samples]),
        samples=samples,
    )


def main():
    cv2.setNumThreads(2)
    OUT.mkdir(parents=True, exist_ok=True)
    WORK.mkdir(parents=True, exist_ok=True)
    summaries = []
    windows = []
    for session, indices in [("normal03", (160,)), ("normal04", (54, 89, 261, 329))]:
        d = session_path(session)
        notes = rows(d / "director.jsonl")
        events = rows(d / "events.jsonl")
        summaries.append(analyze(session, notes, events))
        print(
            session,
            {k: v for k, v in summaries[-1].items() if k != "before_marker_slots"},
        )
        for index in indices:
            with TemporaryDirectory(prefix="replay_", dir=WORK) as folder:
                report = frames(session, notes, events, index, Path(folder))
                print(
                    session, index, {k: v for k, v in report.items() if k != "samples"}
                )
                windows.append(report)
    values = [x for w in windows for x in w["samples"]]
    results = dict(
        offline_only=True,
        unit="ms",
        summaries=summaries,
        windows=windows,
        frame_to_consumer_ms=stats([r["frame_to_consumer_ms"] for r in values]),
        packet_ms=stats([r["packet_ms"] for r in values]),
    )
    (OUT / "时延拆分.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    assert not any(s["stale_deliveries"] for s in summaries)
    assert any(
        w["accepted"] and w["visible"] and w["proposals_during_pending"]
        for w in windows
    )


if __name__ == "__main__":
    main()
