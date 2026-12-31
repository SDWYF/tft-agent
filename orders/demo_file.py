"""Analyse an existing local recording. No game connection or keyboard monitoring."""

import argparse
import json
import re
from pathlib import Path
from collections import Counter
from .recordings import indexed
from .demonstrations import GameReader, OUT
from .reaction_stream import replay


def analyse(path, label, *, start=0, duration=None):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,48}", label):
        raise ValueError("请使用独立场次编号")
    if not (Path(path).is_file() or indexed(path)) or Path(path).suffix.lower() not in (
        ".mp4",
        ".mkv",
        ".mov",
        ".avi",
        ".webm",
    ):
        raise ValueError("需要本地录像文件")
    folder = OUT / label
    folder.mkdir(parents=True, exist_ok=False)
    counts = Counter()
    previous = None
    last_trade = None
    with (
        (folder / "稳定观测.jsonl").open("x", encoding="utf-8") as journal,
        (folder / "交易线索.jsonl").open("x", encoding="utf-8") as decisions,
    ):

        def event(e):
            nonlocal previous, last_trade
            state = {
                k: e[k]
                for k in (
                    "time_s",
                    "stage",
                    "phase",
                    "gold",
                    "shop",
                    "level",
                    "health",
                    "rank",
                )
            }
            journal.write(json.dumps(state, ensure_ascii=False) + "\n")
            counts["observations"] += 1
            for r in e["receipts"]:
                if r.get("kind") != "buy" or r.get("status") != "possible":
                    continue
                gap = None
                if last_trade and last_trade["stage"] == state["stage"]:
                    gap = round(state["time_s"] - last_trade["time_s"], 4)
                clue = dict(
                    before=previous,
                    after=state,
                    action="possible_buy",
                    slot=r["slot"],
                    name=r["name"],
                    previous_gap_s=gap,
                )
                decisions.write(json.dumps(clue, ensure_ascii=False) + "\n")
                counts["possible_buy"] += 1
                last_trade = state
            previous = state

        result = replay(
            path,
            reader=GameReader(),
            start_s=start,
            duration_s=duration,
            speed=0,
            on_event=event,
        )
    summary = dict(
        frames=result["frames"],
        skipped=result["skipped"],
        start=start,
        duration=duration,
        counts=counts,
        read_only=result["read_only"],
    )
    (folder / "摘要.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source")
    parser.add_argument("label")
    parser.add_argument("--start", type=float, default=0)
    parser.add_argument("--duration", type=float)
    args = parser.parse_args()
    print(analyse(args.source, args.label, start=args.start, duration=args.duration))
