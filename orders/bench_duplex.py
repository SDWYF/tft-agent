"""Drive real decoding, tactical planning, local dry-run sends and visual receipts.

The demonstration input is intentionally not injected: the timestamps of the
operator markers select clips only. No shopping target or action is forced.
"""

from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
import json

import cv2
from .bench_dispatch import BASE, frames, rows, stats
from .session_paths import session_path
from .duplex_executor import ReplayPort

CASES = {
    "normal03": [160, 153, 215, 236, 245, 259],
    "normal04": [54, 89, 261, 329, 295, 304, 324, 338],
}
KNOWN = {
    ("normal03", 160): ("德莱文", 1),
    ("normal04", 54): ("芸阿娜", 2),
    ("normal04", 89): ("伊莉丝", 2),
    ("normal04", 261): ("巴德", 5),
    ("normal04", 329): ("芮尔", 5),
}
OUT = BASE / "outputs" / "全双工"
WORK = BASE / "work" / "duplex"


def run():
    cv2.setNumThreads(2)
    WORK.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    reports = []
    counts = Counter()
    found = 0
    for session, indices in CASES.items():
        folder = session_path(session)
        markers = rows(folder / "director.jsonl")
        history = rows(folder / "events.jsonl")
        for index in indices:
            with TemporaryDirectory(dir=WORK) as temp:
                result = frames(
                    session,
                    markers,
                    history,
                    index,
                    Path(temp),
                    port=ReplayPort(),
                    count=27,
                    tail=20,
                )
            events = [
                e for r in result["samples"] for e in r["execution"].get("events", [])
            ]
            confirmed = [
                (e.get("name"), e.get("slot"))
                for e in events
                if e["status"] == "confirmed" and e["kind"] == "buy"
            ]
            counter = Counter(e["status"] for e in events)
            counts.update(counter)
            target = KNOWN.get((session, index))
            if target and target in confirmed:
                found += 1
            result.update(
                check=target,
                confirmed=confirmed,
                status_counts=counter,
                final_pending=result["samples"][-1]["execution"].get("pending", []),
            )
            print(session, index, target, confirmed, dict(counter), flush=True)
            reports.append(result)
    samples = [p for r in reports for p in r["samples"]]
    summary = dict(
        offline=True,
        real_input=False,
        model_replies=0,
        action_prompts=0,
        clips=len(reports),
        frames=len(samples),
        feedback_only=sum(p["receipts_only"] for p in samples),
        known=len(KNOWN),
        matched=found,
        counts=counts,
        unresolved=sum(len(r["final_pending"]) for r in reports),
        errors=sum(bool(p["errors"]) for p in samples),
        frame_to_port_ms=stats(
            [p["frame_to_consumer_ms"] for p in samples if not p["receipts_only"]]
        ),
        sent_ms=stats([p["frame_to_consumer_ms"] for p in samples if p["taken"]]),
        local_ms=stats(
            [p["timing"]["local_ms"] for p in samples if "local_ms" in p["timing"]]
        ),
        waits_for_model=sum(
            bool(p["timing"].get("requires_strategy_reply")) for p in samples
        ),
        observed_during_pending=sum(
            bool(p["execution"].get("pending")) for p in samples
        ),
    )
    print(summary)
    (OUT / "执行与回执.json").write_text(
        json.dumps(dict(summary=summary, clips=reports), ensure_ascii=False, indent=2)
        + "\n",
        encoding="utf-8",
    )
    if summary["errors"] or summary["waits_for_model"] or found != len(KNOWN):
        raise RuntimeError("请核查逐帧错误、等待和未确认的交易")


if __name__ == "__main__":
    run()
