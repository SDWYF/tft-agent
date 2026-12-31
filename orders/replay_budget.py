"""Offline two-session audit. No live capture, clicks, keystrokes or network."""

from __future__ import annotations
from collections import Counter
import json
from pathlib import Path
from time import perf_counter_ns

import cv2
import numpy as np

from .recordings import open_recording
from .endgame_budget import bench_clear_slots
from .lineup_track import apply_intent
from .round_hub import RoundHub
from .round_memory import Pace
from .round_timer import RoundTimer, read_seconds, consensus
from .shop_fallback import recover
from .stream_vision import _standard
from .session_paths import session_path

OUT = Path(__file__).resolve().parents[1] / "outputs/双局对照复盘"
# Seconds are in the delivered MP4 clock. Hand-count free bench seats in crops
# of both original videos; held-out times were picked after fixing thresholds.
CAL = {
    "normal03": {1384: 6, 1453: 6, 1511: 4, 1559: 3, 1581: 2, 1637: 1, 1672: 1},
    "normal04": {
        1490: 3,
        1605: 0,
        1663: 1,
        1716: 1,
        1807: 0,
        1881: 2,
        1930: 2,
        1971: 1,
    },
}
EXTRA = {
    "normal03": {1175: 6, 1294: 5, 1420: 6, 1485: 5, 1535: 4, 1596: 1, 1651: 1},
    "normal04": {
        1435: 0,
        1498: 2,
        1523: 2,
        1743: 0,
        1841: 0,
        1905: 1,
        1951: 3,
        1983: 1,
        2019: 1,
    },
}
CASES = {
    "normal03": [1559, 1581, 1637],
    "normal04": [1716, 1807, 1871, 1881, 1930, 1971],
}


def record(directory, stem):
    with (directory / (stem + ".jsonl")).open(encoding="utf-8") as src:
        return [json.loads(line) for line in src]


def frame_at(cap, t):
    cap.set(cv2.CAP_PROP_POS_MSEC, 1000 * t)
    ok, f = cap.read()
    if not ok or abs(cap.get(cv2.CAP_PROP_POS_MSEC) / 1000 - t) > 0.08:
        raise RuntimeError(f"无法定位第{t}秒")
    return f


def state(e, f, timer):
    o = e["obs"]
    raw = cv2.resize(f, (2048, 1152), interpolation=cv2.INTER_AREA)
    phase = o.get("phase", "unknown")
    sec = consensus(read_seconds(f), read_seconds(raw))
    shop = recover(raw, o["shop"])
    if (
        phase == "unknown"
        and sec is not None
        and o.get("health")
        and not o["selling"]
        and not o["menu"]
        and o["g"] is not None
        and sum(n != "?" for n in shop) >= 3
        and _standard().preparation_evidence(raw, o["lv"])
    ):
        phase = "prepare"
    left = timer.observe(o["stage"], phase, sec, e["ms"])
    data = dict(
        mode="normal",
        set=19,
        phase=phase,
        stage=o["stage"],
        gold=o["g"],
        health=o["health"],
        rank=o["rank"],
        level=o["lv"],
        xp=o["xp"],
        shop=shop,
        items=o["gear"],
        roster=e["roster"],
        seconds_left=left,
        clock_required=True,
        step_ms=e["pace"],
        equip_steps=3,
        bench_clear_slots=bench_clear_slots(raw),
        active_augments=e["augments"],
    )
    apply_intent(data)
    return data


def head(q):
    return [
        {
            k: j.get(k)
            for k in ("kind", "name", "target", "cost", "slot", "steps", "reason")
        }
        for j in q[:1]
    ]


def audit(run):
    directory = session_path(run)
    cut = 156 if run == "normal04" else 0
    start = (
        json.loads((directory / "game.json").read_text(encoding="utf-8"))["start"] + cut
    )
    events = record(directory, "events")
    director = record(directory, "director")
    pace = Pace()
    last = None
    augments = []
    cursor = 0
    for e in events:
        ms = int(e["token"])
        while cursor < len(director) and director[cursor]["at"] * 1000 <= ms:
            augments = director[cursor].get("set", {}).get("active_augments", augments)
            cursor += 1
        k = e["obs"]["stage"]
        e.update(
            t=ms / 1000 - start,
            ms=ms,
            augments=augments,
            pace=pace.observe(
                ms, same_scene=bool(k and k == last), has_action=bool(e["action"])
            ),
        )
        if k:
            last = k
    final = "5-2" if run == "normal03" else "6-1"
    end = [e for e in events if e["obs"]["stage"] == final]
    actions = [
        dict(
            t=round(m["at"] - start, 2),
            label=m["set"].get("title", ""),
            action=m["action"],
        )
        for m in director
        if end[0]["t"] <= m["at"] - start <= end[-1]["t"] and m["action"]
    ]
    stats = dict(
        stage=final,
        observations=len(end),
        phases=Counter(e["obs"]["phase"] for e in end),
        owner=Counter((e.get("owner") or {}).get("owner", "none") for e in end),
        balances=Counter(e["obs"]["g"] for e in end if e["obs"]["g"] is not None),
        actions=actions,
    )
    cap = open_recording(directory / "game.mkv")
    rows = []
    clocks = []
    cases = []
    try:
        for label, split in [("calibration", CAL), ("additional", EXTRA)]:
            for t, y in split[run].items():
                f = frame_at(cap, t + cut)
                resized = cv2.resize(f, (2048, 1152), interpolation=cv2.INTER_AREA)
                counts = []
                for img in (f, resized):
                    start_ns = perf_counter_ns()
                    counts.append(bench_clear_slots(img))
                    clocks.append((perf_counter_ns() - start_ns) / 1e6)
                rows.append(
                    dict(t=t, label=label, empty=y, hd=counts[0], reviewer=counts[1])
                )
        hub = RoundHub()
        try:
            for t in CASES[run]:
                i = min(range(1, len(events)), key=lambda k: abs(events[k]["t"] - t))
                timer = RoundTimer()
                for e in events[i - 1 : i + 1]:
                    s = state(e, frame_at(cap, e["t"] + cut), timer)
                z = hub.evaluate(s, now_ms=e["ms"])
                b = z.get("book", {}).get("economy", {})
                cases.append(
                    dict(
                        second=t,
                        stage=s["stage"],
                        health=s["health"],
                        gold=s["gold"],
                        free=s["bench_clear_slots"],
                        ledger_free=b.get("free_bench"),
                        before_phase=e["obs"]["phase"],
                        phase=s["phase"],
                        shop_log=e["obs"]["shop"],
                        shop=s["shop"],
                        step_ms=s["step_ms"],
                        seconds_left=s["seconds_left"],
                        before=head(e["queue"]),
                        after=head(z.get("queue", [])),
                        budget=z.get("endgame"),
                        reserve=b.get("reserve"),
                        hold=z.get("hold"),
                    )
                )
        finally:
            hub.close()
    finally:
        cap.release()
    return dict(
        final=stats,
        bench=rows,
        cases=cases,
        bench_ms=dict(
            median=round(float(np.median(clocks)), 3),
            p95=round(float(np.percentile(clocks, 95)), 3),
        ),
    )


def main():
    cv2.setNumThreads(2)
    result = {run: audit(run) for run in CASES}
    for split in ("calibration", "additional"):
        rows = [r for run in CASES for r in result[run]["bench"] if r["label"] == split]
        result[split] = dict(
            total=len(rows),
            exact=sum(r["reviewer"] == r["empty"] for r in rows),
            overestimated=sum((r["reviewer"] or 0) > r["empty"] for r in rows),
            agree=sum(r["reviewer"] == r["hd"] for r in rows),
        )
        print(split, result[split])
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "经济回放.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    for run in CASES:
        for r in result[run]["cases"]:
            print(
                run,
                r["second"],
                r["phase"],
                r["seconds_left"],
                r["free"],
                r["reserve"],
                (r.get("budget") or {}).get("summary"),
                [(x["kind"], x.get("name")) for x in r["after"]],
            )
    assert not result["additional"]["overestimated"]


if __name__ == "__main__":
    main()
