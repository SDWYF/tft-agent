"""Re-evaluate candidate clusters at source frame rate and identify old evaluation data."""

from .study_shop_speed import OUT, SOURCES
from .reaction_truth import clips, holdout
from .demonstrations import observe
from statistics import median
from collections import Counter
import cv2
import json


def follows(a, b):
    shelf = a["shop"].copy()
    shelf[a["slot"] - 1] = "-"
    return (
        0 < b["time"] - a["time"]
        and a["stage"] == b["stage"]
        and shelf == b["shop"]
        and a["after"] == b["gold"]
        and "?" not in shelf
    )


def known_windows():
    shifts = {"R1": ("BV14U1fzCEnx_p1", 182), "T1": ("BV1e91ZzHEHi_p2", 1002)}
    for clip in clips() + holdout():
        source, dt = shifts.get(clip["game"], (clip["game"], 0))
        yield source, dt + clip["start"] - 1, dt + clip["start"] + clip["duration"] + 1


def main():
    cv2.setNumThreads(1)
    old = list(known_windows())
    rows = []
    totals = Counter()
    for raw in sorted(OUT.glob("BV*.json")):
        data = json.loads(raw.read_text(encoding="utf-8"))
        seq = data["events"]
        totals.update(
            frames=data["frames"],
            sampled=data["sampled"],
            candidates=data["candidates"],
            possible=len(seq),
        )
        for a, b in zip(seq, seq[1:]):
            if not follows(a, b):
                continue
            dt = b["time"] - a["time"]
            r = dict(
                source=raw.stem,
                a=a,
                b=b,
                coarse_s=round(dt, 4),
                previous=any(
                    n == raw.stem and lo <= b["time"] and a["time"] <= hi
                    for n, lo, hi in old
                ),
            )
            rows.append(r)
            if dt > 10 or r["previous"]:
                continue
            events, _ = observe(SOURCES / data["file"], a["time"] - 0.92, dt + 1.74)

            def find(row):
                return next(
                    (
                        u
                        for u in events["trades"]
                        if abs(u["time_s"] - row["time"]) < 0.25
                        and (u["slot"], u["name"], u["gold"])
                        == (row["slot"], row["name"], row["after"])
                    ),
                    None,
                )

            x, y = find(a), find(b)
            if x and y:
                r["checked_s"] = round(y["time_s"] - x["time_s"], 4)
            print(
                raw.stem,
                a["stage"],
                a["time"],
                a["name"],
                b["name"],
                r.get("checked_s"),
                flush=True,
            )
    gaps = [q["checked_s"] for q in rows if "checked_s" in q]
    summary = dict(
        totals=totals,
        pairs=len(rows),
        older=sum(r["previous"] for r in rows),
        checked=len(gaps),
        median_s=median(gaps) if gaps else None,
    )
    print(summary)
    (OUT / "连续购买核验.json").write_text(
        json.dumps(dict(summary=summary, rows=rows), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
