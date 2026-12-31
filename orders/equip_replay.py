"""Replay equipment-only windows of two recorded matches. No Windows API or game input."""

from __future__ import annotations

from collections import Counter
from math import dist
from pathlib import Path
from time import perf_counter_ns
import json

import cv2
import numpy as np

from .recordings import open_recording
from .equip_feedback import EquipFeedback, cue, slot_of
from .tray_feedback import TrayEvidence
from .equip_motion import trajectory, compile_motion, checkpoint

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs/双局对照复盘"
# Index within the local director log. Labels are for reporting only. No
# identifiers or examples are passed to the live-frame classifier.
CHECKS = {
    "normal03": dict(
        target_preview={52, 60, 136, 145, 170, 173, 208, 264, 274},
        uncertain={49, 141, 168, 269},
        moved={52, 60, 136, 145, 170, 173, 208, 264, 274},
    ),
    "normal04": dict(
        target_preview={60, 77, 98, 105, 160, 180, 209, 231, 288, 350},
        uncertain={170, 229, 235, 300, 340},
        moved={60, 77, 98, 105, 160, 170, 209, 231, 235, 288, 350},
    ),
}


def load_lines(path):
    with path.open(encoding="utf-8") as f:
        return [json.loads(row) for row in f]


def stats(v):
    return (
        {
            "n": len(v),
            **{
                k: round(float(np.percentile(v, q)), 3)
                for k, q in (("p50", 50), ("p95", 95))
            },
        }
        if v
        else {"n": 0}
    )


def prev_action(a, prev):
    same = (
        isinstance(prev, list)
        and len(prev) >= 2
        and prev[0] < 69
        and abs(prev[1] - a[1]) <= 20
    )
    if same and len(prev) == 3 and prev[-1] == "H":
        return "hover"
    if same and len(prev) == 2:
        return "click"
    return "other"


def follow(a, b):
    return (
        isinstance(b, list)
        and len(b) == 2
        and all(abs(x - y) <= 40 for x, y in zip(a[2:], b))
    )


def by(rows, key):
    return {
        k: {
            "total": len(sub),
            "stable": sum(bool(r["receipt"]) for r in sub),
            "preview": sum(r["cue"] == "target_preview" for r in sub),
        }
        for k in sorted(set(r[key] for r in rows))
        if (sub := [r for r in rows if r[key] == k])
    }


def replay(label, cap_size=(1920, 1080)):
    d = ROOT / "work/trials" / label
    meta = json.loads((d / "game.json").read_text(encoding="utf-8"))
    cut = json.loads(
        (
            ROOT
            / "outputs"
            / ("普通匹配第三局" if label == "normal04" else "普通匹配第二局")
            / "音画核验.json"
        ).read_text(encoding="utf-8")
    ).get("queue_trim_s", 0)
    notes = load_lines(d / "director.jsonl")
    indices = {round(m["at"] * 1000): i for i, m in enumerate(notes)}
    reader = EquipFeedback()
    tray = TrayEvidence()
    rows = []
    speed = []
    current = None
    cap = open_recording(d / "game.mkv")
    if not cap.isOpened():
        raise FileNotFoundError(d / "game.mkv")
    fps = meta["fps"]
    counts = Counter()
    pos = -1
    images = 0
    try:
        for e in load_lines(d / "events.jsonl"):
            t = int(e["token"])
            seq = indices.get(t)
            a = e.get("action") or []
            o = e["obs"]
            items = o.get("gear", [])
            scene = o.get("stage")
            available = not o.get("selling") and not o.get("menu")
            i = slot_of(a)
            if i is not None:
                if seq is None:
                    raise ValueError(t)
                next_note = notes[seq + 1]
                click = follow(a, next_note.get("action"))
                video_time = t / 1000 - meta["start"] - cut
                length = round(dist(a[0:2], a[2:4]) / 4, 1)
                current = dict(
                    index=seq,
                    stage=scene,
                    t=round(video_time, 3),
                    source=i + 1,
                    distance_512=length,
                    range="near"
                    if length < 220
                    else "middle"
                    if length < 285
                    else "far",
                    prior=prev_action(a, notes[seq - 1].get("action")),
                    target_click=click,
                    click_after_ms=round((next_note["at"] - notes[seq]["at"]) * 1000)
                    if click
                    else None,
                    cue=None,
                    first_hint_ms=None,
                    receipt=None,
                    states=[],
                    phase=o.get("phase"),
                    previous_hold=bool(
                        i + 1 in reader.rejected and reader.rejected[i + 1][1] > t
                    ),
                )
                rows.append(current)
                start = t
                source_y = a[1]
                pos = -1
                end = t + ((current["click_after_ms"] or 0) + 1800)
            frame = None
            if current and t <= end:
                wanted = round((t / 1000 - meta["start"]) * fps)
                if pos < 0 or pos > wanted:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, wanted)
                    pos = wanted
                while pos < wanted:
                    if not cap.grab():
                        raise RuntimeError(wanted)
                    pos += 1
                ok, frame = cap.read()
                if not ok:
                    raise RuntimeError(wanted)
                pos += 1
                images += 1
                if frame.shape[:2] != cap_size[::-1]:
                    frame = cv2.resize(frame, cap_size, interpolation=cv2.INTER_AREA)
                if current["cue"] is None and t - start >= 200:
                    current["cue"] = cue(frame, source_y)
            receipt = tray.observe(scene, t, items, a, visible=available)
            begin = perf_counter_ns()
            signal = reader.observe(
                frame,
                a,
                scene,
                t,
                items,
                receipt=receipt,
                visible=available,
                phase=o.get("phase"),
            )
            if frame is not None:
                speed.append((perf_counter_ns() - begin) / 1e6)
            if current and t <= end:
                if receipt:
                    current["receipt"] = receipt
                if signal:
                    k = signal["status"]
                    if k not in current["states"]:
                        current["states"].append(k)
                    if (
                        k in ("target_preview", "source_only", "pending_shift")
                        and current["first_hint_ms"] is None
                    ):
                        current["first_hint_ms"] = t - start
            if current and t > end:
                current = None
    finally:
        cap.release()
    checks = CHECKS[label]
    for row in rows:
        row["reviewed"] = next(
            (k for k in ("target_preview", "uncertain") if row["index"] in checks[k]),
            "source_only",
        )
        counts[row["cue"]] += 1
    return dict(
        snapshots=images,
        drags=len(rows),
        cue_counts=counts,
        disagreement=[row["index"] for row in rows if row["cue"] != row["reviewed"]],
        receipt_mismatch=sorted(
            {r["index"] for r in rows if r["receipt"]} ^ checks["moved"]
        ),
        receipt_count=sum(bool(r["receipt"]) for r in rows),
        refill_count=sum(
            (r.get("receipt") or {}).get("status") == "refilled" for r in rows
        ),
        recognized_returns=[r["index"] for r in rows if "returned" in r["states"]],
        target_click_count=sum(r["target_click"] for r in rows),
        missed_clicks=[
            r["index"]
            for r in rows
            if r["cue"] == "target_preview" and not r["target_click"]
        ],
        redundant_clicks=[
            r["index"] for r in rows if r["cue"] == "source_only" and r["target_click"]
        ],
        hints_ms=stats(
            [r["first_hint_ms"] for r in rows if r["first_hint_ms"] is not None]
        ),
        compute_ms=stats(speed),
        target_wait_ms=stats(
            [
                r["click_after_ms"]
                for r in rows
                if r["cue"] == "target_preview" and r["target_click"]
            ]
        ),
        held_previous=[r["index"] for r in rows if r["previous_hold"]],
        by_prior=by(rows, "prior"),
        by_distance=by(rows, "range"),
        rows=rows,
    )


def test_motion(label, rows):
    """Geometry for all recorded drags; guard probes only on reviewed preparation shots.
    The coordinates are historical endpoints, not observed cursor movement samples.
    """
    d = ROOT / "work/trials" / label
    notes = load_lines(d / "director.jsonl")
    events = {int(e["token"]): e for e in load_lines(d / "events.jsonl")}
    refs = {
        "normal03": {
            29: "r1c4",
            52: "r1c5",
            115: "r4c6",
            116: "r4c6",
            145: "r4c1",
            162: "r1c4",
            170: "r4c6",
            173: "r4c6",
            251: "r1c4",
        },
        "normal04": {
            57: "r4c5",
            71: "r4c5",
            73: "r4c5",
            105: "r4c5",
            121: "r4c5",
            125: "r4c5",
            126: "r4c5",
            144: "r4c5",
            170: "r1c3",
            185: "r4c6",
            209: "r4c6",
            231: "r4c3",
            251: "r1c3",
            260: "r1c3",
            294: "r1c4",
            318: "r1c4",
        },
    }[label]
    times = []
    outcomes = Counter()
    runs = []
    for r in rows:
        idx = r["index"]
        note = notes[idx]
        a = note["action"]
        slot = r["source"]
        xy = a[2:]
        begin = perf_counter_ns()
        variants = [trajectory(slot, xy, fps=n) for n in (30, 60, 120)]
        times.append((perf_counter_ns() - begin) / 1e6)
        assert all(v["steps"][-1]["xy"] == xy and v["read_only"] for v in variants)
        e = events[round(note["at"] * 1000)]
        o = e["obs"]
        if idx not in refs or o["phase"] != "prepare":
            outcomes["unverified_phase"] += 1
            continue
        pos = refs[idx]
        target = e["roster"].get(pos)
        if (
            not target
            or slot > len(o["gear"])
            or o["gear"][slot - 1] == "?"
            or r["receipt"]
            and r["receipt"]["elapsed_ms"] < 1200
        ):
            outcomes["unavailable_source_or_target"] += 1
            continue
        state = dict(
            mode="normal",
            stage=o["stage"],
            phase=o["phase"],
            roster=e["roster"],
            items=o["gear"],
            seconds_left=o.get("seconds_left"),
            clock_required=True,
            health=o.get("health"),
            target_points={pos: xy},
        )
        job = dict(
            kind="equip",
            pos=pos,
            target=target["name"],
            stars=target["stars"],
            expected_gear=target["gear"],
            slots=[slot],
            use=[o["gear"][slot - 1]],
        )
        plan = compile_motion(state, job)
        if not plan["ready"]:
            outcomes[plan["reason"]] += 1
            continue
        outcomes["guard_replayed"] += 1
        assert all(
            checkpoint(plan, state, j)["proceed"] for j in range(len(plan["steps"]))
        )
        for diff in (
            dict(stage="changed"),
            dict(cancelled=True),
            dict(roster={}),
            dict(target_points={}),
        ):
            assert not checkpoint(plan, dict(state, **diff), 2)["proceed"]
        result = checkpoint(plan, state, 2, feedback={"status": r["cue"]})
        if r["cue"] == "source_only":
            assert result["status"] == "abort" and not result["allow_followup_click"]
        runs.append(
            dict(
                index=idx,
                observed_endpoint=xy,
                source=plan["source"],
                feedback=r["cue"],
                status=result["status"],
                duration_ms=plan["duration_ms"],
            )
        )
    return dict(
        geometry=len(rows),
        compiled=len(rows) * 3,
        three_fps_compile_ms=stats(times),
        duration_ms={v["fps"]: v["duration_ms"] for v in variants},
        gates=outcomes,
        reviewed=runs,
        physical_input=False,
    )


def motion_report(report):
    results = {label: test_motion(label, r["rows"]) for label, r in report.items()}
    (OUT / "装备轨迹演算.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return results


def main():
    cv2.setNumThreads(1)
    OUT.mkdir(exist_ok=True, parents=True)
    report = {}
    for label in CHECKS:
        r = replay(label)
        print(
            label,
            json.dumps({k: v for k, v in r.items() if k != "rows"}, ensure_ascii=False),
            flush=True,
        )
        report[label] = r
    (OUT / "装备拖动复核.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    motion_report(report)
    scales = {k: replay(k, (2048, 1152)) for k in CHECKS}
    (OUT / "装备读帧尺寸复测.json").write_text(
        json.dumps(scales, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    for suite in (report, scales):
        for r in suite.values():
            if r["disagreement"] or r["receipt_mismatch"] or r["missed_clicks"]:
                raise AssertionError("装备回放标签或回执与复核表不一致")


if __name__ == "__main__":
    main()
