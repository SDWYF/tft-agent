"""Read-only comparison of an existing trial_b-style MKV and its action log.

No live capture, window, keyboard or controller imports. Command timestamps are
log times, not physical press/release events. Two stable samples are independent
of the trial controller's original one-slot pixel test.
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import re
from statistics import median

import cv2

from .recordings import open_recording
from .equip_target import icon_presence
from .equip_feedback import RETURN_TOOLS, retained_growth
from .game_gear import inventory
from .session_paths import session_path
from .tray_feedback import known, shifted


def assess_transition(before, a, b, slot):
    """Separate permanent tools, consumption, unknown items and unstable rows."""
    if type(slot) is not int or not 1 <= slot <= len(before) <= 10 or a != b:
        return "uncertain"
    if before == a:
        return "unchanged"
    if retained_growth(before, a, slot - 1):
        return "tool_retained_tray_grew"
    if before[slot - 1] == "金制装备拆卸器":
        return "uncertain"
    transition = shifted(before, a, slot - 1)
    if transition:
        return transition
    if len(a) == len(before) - 1 and a == before[: slot - 1] + before[slot:]:
        return "compacted_identity_uncertain"
    return "uncertain"


def operations(events):
    """Only count dispatched commands. An error cancels the rest of that batch."""
    pending = []
    last = 0
    for i, row in enumerate(events):
        typ = row.get("kind")
        if typ == "batch":
            pending = list(row["order"].get("actions", []))
            last = row["wall"]
        if typ not in ("result", "error"):
            continue
        op = row.get("op") or (pending[0] if pending else "")
        if typ == "error":
            pending.clear()
        elif pending and op == pending[0]:
            pending.pop(0)
        else:
            pending.clear()
        start = row["wall"] - row["ms"] / 1000 if "ms" in row else last
        last = row["wall"]
        if not op.startswith("equip:"):
            continue
        _, slot, target = op.split(":")
        yield dict(
            index=i,
            stage=row.get("stage"),
            slot=int(slot),
            position=target,
            start=start,
            end=last,
            ms=row.get("ms"),
            error=row.get("why"),
        )


def read_timed(cap, index):
    current = round(cap.get(cv2.CAP_PROP_POS_FRAMES))
    if index < current or index - current > 120:
        if not cap.set(cv2.CAP_PROP_POS_FRAMES, index):
            raise ValueError(f"未能定位帧 {index}")
        current = round(cap.get(cv2.CAP_PROP_POS_FRAMES))
    for _ in range(current, index):
        if not cap.grab():
            raise ValueError("轨迹中断")
    ok, image = cap.read()
    if not ok or abs(cap.get(cv2.CAP_PROP_POS_FRAMES) - index - 1) > 0.5:
        raise ValueError(f"帧 {index} 不可读或错位")
    return image


def names(image):
    if image.shape[:2] == (1080, 1920):
        image = cv2.resize(image, (2048, 1152), interpolation=cv2.INTER_AREA)
    return inventory(image)


def audit(run="run2", movie="trial_b"):
    d = session_path(run)
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,60}", movie):
        raise ValueError("请提供普通录像名")
    events = [
        json.loads(x)
        for x in (d / "actions.jsonl").read_text(encoding="utf-8").splitlines()
        if x
    ]
    meta = json.loads((d / (movie + ".json")).read_text(encoding="utf-8"))
    if not meta.get("closed") or meta.get("tag", movie) != movie:
        raise ValueError("请使用本次已关闭的试炼录像")
    cap = open_recording(
        d / (movie + ".mkv"), cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 4]
    )
    rows = []
    elapsed = []
    try:
        fps = cap.get(cv2.CAP_PROP_FPS)
        if not cap.isOpened() or fps < 15 or abs(fps - meta["fps"]) > 0.1:
            raise ValueError("录像或帧率不符")
        for r in operations(events):
            start = r.pop("start") - meta["wall"]
            end = r.pop("end") - meta["wall"]
            r.update(t=round(end, 3), target_verified=False)
            rows.append(r)
            if start < 0 or end > cap.get(cv2.CAP_PROP_FRAME_COUNT) / fps:
                r["outcome"] = "outside_recording"
                continue
            if r["error"] and r["error"] != "装备栏未变化":
                r["outcome"] = (
                    "not_located" if "未定位" in r["error"] else "other_error"
                )
                continue
            if r["ms"] is not None:
                elapsed.append(r["ms"])
            # End samples are inside this command. Never borrow a later action's
            # outcome as evidence of success. Frames need not see the press.
            indices = [round(t * fps) for t in (start, end - 0.14, end - 0.018)]
            if not indices[0] < indices[1] < indices[2]:
                r["outcome"] = "insufficient_frames"
                continue
            pictures = [read_timed(cap, i) for i in indices]
            before, after1, after2 = map(names, pictures)
            slot = r["slot"]
            result = assess_transition(before, after1, after2, slot)
            r.update(
                frames=indices,
                before=before,
                after=[after1, after2],
                outcome=result,
                item=before[slot - 1] if 1 <= slot <= len(before) else None,
            )
            if result in ("removed", "refilled") and known(r["item"]):
                r["target_icon"] = icon_presence(
                    pictures[0], slot, r["position"], pictures[1:]
                )
            if result in ("unchanged", "uncertain") and r.get("item") in RETURN_TOOLS:
                following = next(
                    (
                        x["wall"] - meta["wall"]
                        for x in events[r["index"] + 1 :]
                        if x["kind"] in ("batch", "result", "error")
                    ),
                    float("inf"),
                )
                offsets = (0.85, 1.25) if r.get("error") else (0.08, 0.22)
                if end + offsets[-1] < min(
                    following, cap.get(cv2.CAP_PROP_FRAME_COUNT) / fps
                ):
                    late = [
                        names(read_timed(cap, round((end + delta) * fps)))
                        for delta in offsets
                    ]
                    r.update(
                        late=late,
                        offsets_s=offsets,
                        late_status=assess_transition(before, *late, slot),
                    )
    finally:
        cap.release()
    return dict(
        run=run,
        movie=movie,
        offline=True,
        records=len(rows),
        completed_commands=len(elapsed),
        median_command_ms=median(elapsed) if elapsed else None,
        outcomes=dict(Counter(x["outcome"] for x in rows)),
        delayed_observations=dict(
            Counter(x["late_status"] for x in rows if "late_status" in x)
        ),
        target_icon_corroborated=sum(
            bool(x.get("target_icon", {}).get("supported")) for x in rows
        ),
        limits="命令完成和稳定离栏各自统计。目标格新增图标仅为辅助证据，不能证明英雄身份或合成结果。",
        rows=rows,
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run", default="run2")
    ap.add_argument("--movie", default="trial_b")
    args = ap.parse_args()
    cv2.setNumThreads(2)
    data = audit(args.run, args.movie)
    dest = Path(__file__).resolve().parents[1] / "work/gear_review"
    dest.mkdir(exist_ok=True, parents=True)
    path = dest / f"{args.run}_{args.movie}.json"
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print({k: v for k, v in data.items() if k != "rows"})


if __name__ == "__main__":
    main()
