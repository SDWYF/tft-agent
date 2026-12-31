"""Historical drag/receipt regression and exploratory cell-icon comparisons.

Run independently from the controller. Reads both full game MKVs and their
event logs. Does not replace or edit previous reports.
"""

from __future__ import annotations
import json
from math import dist
import cv2

from .recordings import open_recording
from .equip_replay import CHECKS, ROOT, load_lines, replay, test_motion as review_motion
from .equip_target import CENTRES, icon_presence
from .gear_trial_replay import read_timed
from .tray_feedback import known


def icons(run, rows):
    """Approximate target cell by the old endpoint, never infer champion ID.

    Historical source names come from matching shifts or from the recorded
    inventory on attempted drops with no visible change. Only reports a
    correlation with a newly visible icon, not a recipient verification.
    """
    folder = ROOT / "work/trials" / run
    notes = load_lines(folder / "director.jsonl")
    meta = json.loads((folder / "game.json").read_text(encoding="utf-8"))
    cap = open_recording(
        folder / "game.mkv", cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 4]
    )
    out = []
    try:
        for row in rows:
            idx = row["index"]
            note = notes[idx]
            dest = note["action"][2:]
            nearest = {key: dist((x, y + 65), dest) for key, (x, y) in CENTRES.items()}
            pos = min(nearest, key=nearest.get)
            if nearest[pos] > 40:
                continue
            elapsed = note["at"] - meta["start"]
            slot = row["source"]
            tray = note["feedback"].get("gear", [])
            receipt = row["receipt"] or {}
            item = receipt.get("item") or (
                tray[slot - 1] if slot <= len(tray) else None
            )
            if not known(item):
                continue
            when = elapsed + receipt.get("elapsed_ms", 700) / 1000
            indices = [
                round(t * meta["fps"])
                for t in (elapsed - 1.15, when - 0.13, when + 0.05)
            ]
            pictures = [read_timed(cap, i) for i in indices]
            delta = icon_presence(
                pictures[0], slot, pos, pictures[1:], confirmed_item=item
            )
            out.append(
                dict(
                    index=idx,
                    phase=row["phase"],
                    frames=indices,
                    position=pos,
                    item=item,
                    receipt=bool(receipt),
                    **delta,
                )
            )
    finally:
        cap.release()
    return out


def main():
    cv2.setNumThreads(2)
    output = ROOT / "work/gear_review"
    output.mkdir(exist_ok=True, parents=True)
    data = {}
    for run in CHECKS:
        report = replay(run)
        rows = report.pop("rows")
        report["gates"] = review_motion(run, rows)["gates"]
        icon_rows = icons(run, rows)
        report["icon_trials"] = len(icon_rows)
        report["icon_support"] = sum(x["receipt"] and x["supported"] for x in icon_rows)
        report["icon_controls"] = sum(not x["receipt"] for x in icon_rows)
        report["icon_control_hits"] = sum(
            not x["receipt"] and x["supported"] for x in icon_rows
        )
        report["cooldown_hits_with_receipts"] = sum(
            bool(x["receipt"]) and x["previous_hold"] for x in rows
        )
        print(
            run,
            {
                k: report[k]
                for k in (
                    "drags",
                    "snapshots",
                    "receipt_count",
                    "held_previous",
                    "icon_trials",
                    "icon_support",
                    "icon_controls",
                    "icon_control_hits",
                    "cooldown_hits_with_receipts",
                )
            },
            flush=True,
        )
        data[run] = dict(result=report, rows=rows, icons=icon_rows)
        if (
            report["disagreement"]
            or report["receipt_mismatch"]
            or report["missed_clicks"]
        ):
            raise AssertionError("装备回放与原始复核标签不符")
    (output / "normal_review.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
