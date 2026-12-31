"""10 Hz playback of four continuous sections, tracking switches without timestamp lookahead."""

from __future__ import annotations
from collections import Counter
from time import perf_counter
import numpy as np
from vision.hd_frames import capture
from .session import Session
from .verify import OUT, write

WINDOWS = [("A", 2195, 15), ("B", 1527, 15), ("C", 2119, 15), ("E", 1845, 15)]


def run(code, t, duration):
    v = capture(code)
    s = Session()
    events = []
    stats = Counter()
    last = None
    costs = []
    cache = {}
    try:
        v.set(0, t * 1000)
        for i in range(duration * 60):
            if not v.grab():
                raise RuntimeError("录像提前结束")
            if i % 6:
                continue
            _, f = v.retrieve()
            stamp = v.get(0)
            before = perf_counter()
            r = s.observe(f, stamp, target_traits={"K/DA": 7}, core=["阿狸"])
            costs.append((perf_counter() - before) * 1000)
            stats["sampled"] += 1
            if r["confirmed"]:
                stats["board_confirmed"] += 1
            obs = r["scout"]
            if obs:
                stats["candidate_frames"] += 1
            if obs and obs["confirmed"]:
                assert obs["rank"] == r["scout_rank"] and obs["id"]
                assert last and last[0] == obs["id"] and last[1] == obs["traits"]
                stats["logged_frames"] += 1
                cache[obs["id"]] = stamp
            last = (obs["id"], obs["traits"]) if obs else None
            for rival in (r["competition"] or {}).get("rivals", []):
                assert rival["age_ms"] == stamp - cache[rival["id"]]
            key = (
                r["patch"].get("health"),
                r["patch"].get("rank"),
                r["scout_rank"],
                last,
                bool(obs and obs["confirmed"]),
            )
            if not events or events[-1]["key"] != key:
                events.append(dict(time_s=round(stamp / 1000, 3), key=key))
        stats["distinct_logged"] = len(cache)
        return dict(
            clip=code,
            start=t,
            duration=duration,
            stats=stats,
            ms_p50_p95=np.round(np.percentile(costs, [50, 95]), 3).tolist(),
            events=events,
        )
    finally:
        v.release()


def main():
    OUT.mkdir(exist_ok=True, parents=True)
    results = [run(*window) for window in WINDOWS]
    write("连续回放.json", results)
    for r in results:
        print(r["clip"], r["stats"], r["ms_p50_p95"])
        for e in r["events"]:
            if e["key"][-1]:
                print(e["time_s"], e["key"][2], e["key"][3])


if __name__ == "__main__":
    main()
