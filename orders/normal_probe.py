"""Chronological S19 recording probe. No UI access or future-frame lookahead."""

from pathlib import Path
from time import perf_counter
from collections import Counter
import json
import cv2
import numpy as np
from .stream_vision import StreamReader, iter_frames

ROOT = Path(__file__).resolve().parents[1]
D = ROOT / "work/preplan"
OUT = ROOT / "outputs/匹配预演"


def replay(name):
    D.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    path = ROOT / "data/vision_s19/games" / (name + ".mp4")
    cv2.setNumThreads(2)
    r = StreamReader().preload("standard")
    times = []
    counts = Counter()
    stages = set()
    with (D / (name + ".jsonl")).open("w", encoding="utf-8") as sink:
        for i, t, f in iter_frames(path, step=15):
            begin = perf_counter()
            s = r.read(f)
            ms = (perf_counter() - begin) * 1000
            times.append(ms)
            counts[s["phase"]] += 1
            if s["round"]:
                stages.add(s["round"])
            for k in ["round", "gold", "level", "xp", "count"]:
                if s[k] is not None:
                    counts[k] += 1
            if "?" not in s["shop"] and any(q != "-" for q in s["shop"]):
                counts["shop5"] += 1
            if s.get("ready"):
                counts["ready"] += 1
            if (
                s["gold"] is not None
                and s["level"]
                and s["round"]
                and "?" not in s["shop"]
            ):
                counts["combined"] += 1
            sink.write(
                json.dumps(
                    dict(t=round(t, 3), ms=round(ms, 3), s=s),
                    ensure_ascii=False,
                    default=int,
                )
                + "\n"
            )
    result = dict(
        source=str(path.relative_to(ROOT)),
        seconds=t,
        n=len(times),
        read_ms_p50_p95=np.round(np.percentile(times, [50, 95]), 2).tolist(),
        matched=dict(counts),
        rounds=sorted(stages),
    )
    (OUT / (name + "视觉回放.json")).write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    import sys

    replay(sys.argv[1])
