"""Normal05c only. Offline, chronological and CPU-bounded local evidence review."""

from __future__ import annotations

from collections import Counter
from bisect import bisect_left
from pathlib import Path
from statistics import median
import json

import cv2

from .recordings import open_recording
from .equip_feedback import EquipFeedback, cue, slot_of
from .sweep import detect_loot

ROOT = Path(__file__).resolve().parents[1]
INPUT = ROOT / "work/trials/normal05c"
OUTPUT = ROOT / "outputs/普通匹配第四局"

# Manually checked icon/slot changes, not inputs to the automatic feedback.
VISUAL = {
    45: (272.9, "佐伊血条下出现大剑"),
    48: (286.4, "佐伊大剑变为朔极之矛"),
    120: (807.7, "原目标佐伊，第1备战格俄洛伊后来出现大剑"),
    182: (1090.11, "佐伊新增无用大棒，保留朔极之矛"),
    205: (1221.68, "扎克新增锁子甲"),
    238: (1418.60, "佐伊大棒变为大天使之杖，随后阵亡"),
}


def lines(name, key):
    rows = {}
    duplicate = blank = 0
    with (INPUT / name).open(encoding="utf-8") as stream:
        for text in stream:
            if not text.strip():
                blank += 1
                continue
            row = json.loads(text)
            k = key(row)
            if k in rows:
                duplicate += 1
                if rows[k].get("action") != row.get("action"):
                    raise ValueError(f"{name} 同时刻有不同操作")
            rows[k] = row
    return [rows[k] for k in sorted(rows)], dict(
        kept=len(rows), duplicates=duplicate, blank=blank
    )


def main():
    cv2.setNumThreads(1)
    meta = json.loads((INPUT / "game.json").read_text(encoding="utf-8"))

    def control_key(x):
        return round(1000 * x["time"])

    controls, nc = lines("controls.jsonl", control_key)
    notes, nd = lines("director.jsonl", control_key)
    events, ne = lines("events.jsonl", lambda x: int(x["token"]))
    if [(control_key(x), x["action"]) for x in controls] != [
        (control_key(x), x["action"]) for x in notes
    ]:
        raise ValueError("操作日志不一致")
    t = [int(o["token"]) for o in events]

    def sec(ms):
        return round(ms / 1000 - meta["start"], 3)

    marks = [round(x["at"] * 1000) for x in notes]
    drags = {
        i: slot_of(n.get("action"))
        for i, n in enumerate(notes)
        if slot_of(n.get("action")) is not None
    }
    rows = []
    requested = {}
    walk_ids = {}
    for i, idx in drags.items():
        x = notes[i]
        a = x["action"]
        start = bisect_left(t, marks[i])
        end = bisect_left(t, marks[i + 1])
        obs = events[start]["obs"]
        tray = obs["gear"]
        times = x["operator_timing"]
        statuses = []
        first = None
        for k in range(start, end):
            signal = events[k]["obs"].get("equip_feedback") or {}
            value = signal.get("status")
            if value and value not in statuses:
                statuses.append(value)
                if (
                    value in ("source_only", "target_preview", "uncertain")
                    and first is None
                ):
                    first = t[k] - marks[i]
        next_act = notes[i + 1]["action"]
        click = len(next_act) == 2 and all(
            isinstance(v, int) and abs(v - p) <= 40 for v, p in zip(next_act, a[2:])
        )
        receipts = [
            events[k]["obs"]["tray_change"]
            for k in range(
                start, bisect_left(t, marks[i + 2] if click else marks[i + 1])
            )
            if events[k]["obs"].get("tray_change")
        ]
        for k in range(start, end):
            if t[k] - marks[i] <= 550 or i == 120 and t[k] - marks[i] <= 1600:
                requested[k] = i
        status = next(
            (
                s
                for s in ("target_preview", "source_only", "uncertain")
                if s in statuses
            ),
            "unavailable",
        )
        rows.append(
            dict(
                index=i,
                stage=obs["stage"],
                phase=obs.get("phase"),
                second=sec(marks[i]),
                label=x["label"],
                action=a,
                slot=idx + 1,
                item=tray[idx] if idx < len(tray) else "空",
                input_ms=times["input_end_ms"] - times["input_start_ms"],
                cue=status,
                first_signal_ms=first,
                original_states=statuses,
                click=i + 1 if click else None,
                click_delay_ms=marks[i + 1] - marks[i] if click else None,
                shift=receipts[0] if receipts else None,
                manual=VISUAL.get(i),
                sampled_cues=[],
            )
        )
    for i in range(127, 141):
        if notes[i]["action"][-1:] != ["right"]:
            continue
        for k in range(bisect_left(t, marks[i]), bisect_left(t, marks[i] + 1100)):
            if t[k] - marks[i] < 150 or t[k] - marks[i] >= 650:
                requested[k] = None
                walk_ids[k] = i

    stream = open_recording(
        INPUT / "game.mkv", cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 1]
    )
    if not stream.isOpened():
        raise ValueError("原片不可用")
    reader = EquipFeedback()
    event_hits = []
    previously = False
    laststatus = None
    avatars = {}
    count = 0
    by_index = {r["index"]: r for r in rows}
    try:
        for k, ev in enumerate(events):
            obs = ev["obs"]
            image = avatar = None
            if k in requested:
                target = round((t[k] / 1000 - meta["start"]) * meta["fps"])
                curr = round(stream.get(cv2.CAP_PROP_POS_FRAMES))
                if target < curr or target - curr > 45:
                    if not stream.set(cv2.CAP_PROP_POS_FRAMES, target):
                        raise ValueError(target)
                    curr = round(stream.get(cv2.CAP_PROP_POS_FRAMES))
                for _ in range(curr, target):
                    if not stream.grab():
                        raise ValueError(target)
                ok, image = stream.read()
                if not ok:
                    raise ValueError(target)
                count += 1
                if k in walk_ids:
                    avatar = detect_loot(
                        cv2.resize(image, (2048, 1152), interpolation=cv2.INTER_AREA),
                        {},
                    )["avatar"]
                    avatars.setdefault(walk_ids[k], []).append((sec(t[k]), avatar))
                else:
                    row = by_index[requested[k]]
                    row["sampled_cues"].append(
                        (sec(t[k]), cue(image, row["action"][1]))
                    )
            if not (marks[120] - 1200 <= t[k] <= marks[141]):
                continue
            state = (
                reader.observe(
                    image,
                    ev.get("action") or [],
                    obs.get("stage"),
                    t[k],
                    obs.get("gear"),
                    receipt=obs.get("tray_change"),
                    phase=obs.get("phase"),
                    visible=not obs.get("selling") and not obs.get("menu"),
                    avatar=avatar,
                )
                or {}
            )
            if (state.get("input_hold") and not previously) or (
                state.get("status") == "delayed_shift" and laststatus != "delayed_shift"
            ):
                event_hits.append(
                    dict(t=sec(t[k]), status=state.get("status"), note=state["note"])
                )
            previously = state.get("input_hold")
            laststatus = state.get("status")
    finally:
        stream.release()
    summary = dict(
        samples=count,
        drags=len(rows),
        cues=Counter(r["cue"] for r in rows),
        input_median_ms=median(r["input_ms"] for r in rows),
        input_le_90=sum(r["input_ms"] <= 90 for r in rows),
        near_clicks=sum(r["click"] is not None for r in rows),
        stable=sum(bool(r["shift"]) for r in rows),
        preview_click_ms=median(
            r["click_delay_ms"] for r in rows if r["shift"] and r["click"]
        ),
        tray_taps=[
            i
            for i, x in enumerate(notes)
            if len(x["action"]) == 2
            and type(x["action"][0]) is int
            and x["action"][0] < 69
        ],
        tray_hovers=[i for i, x in enumerate(notes) if x["action"][:1] == ["hover"]],
    )
    detail = dict(
        source="normal05c",
        time_axis="game.mkv",
        offline=True,
        dedup=dict(controls=nc, director=nd, events=ne),
        summary=summary,
        review=event_hits,
        avatar=avatars,
        drags=rows,
    )
    OUTPUT.mkdir(parents=True, exist_ok=True)
    (OUTPUT / "装备复核.json").write_text(
        json.dumps(detail, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(summary, event_hits)
    print({k: v[0][1] for k, v in avatars.items()})
    print(
        "cue mismatch",
        [
            (r["index"], r["cue"], r["sampled_cues"])
            for r in rows
            if r["cue"] not in {q[1] for q in r["sampled_cues"]}
        ],
    )


if __name__ == "__main__":
    main()
