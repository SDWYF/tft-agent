"""Re-test current selection gates on closed sessions only. No input adapter instance."""

from pathlib import Path
import json
from collections import Counter
import cv2
from .recordings import open_recording
from .session_paths import session_path
from .board_vision import layout, detect
from .standard_port import lifted, selection, selected_square

OUT = Path(__file__).resolve().parents[1] / "outputs" / "跨局协同复测"


def save(name, data):
    OUT.mkdir(exist_ok=True, parents=True)
    (OUT / name).write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def actions(run):
    d = session_path(run)
    game = json.loads((d / "game.json").read_text(encoding="utf-8"))
    assert game["closed"]
    rows = []
    for line in (d / "device.jsonl").open(encoding="utf-8"):
        v = json.loads(line)
        if v["event"] == "accepted" and v["job"]["kind"] in ("sell", "move"):
            rows.append(
                dict(
                    src=v["job"]["src"],
                    kind=v["job"]["kind"],
                    id=v["ticket"],
                    stage=v["stage"],
                    press=[],
                )
            )
        elif rows and rows[-1]["id"] == v.get("ticket"):
            if v["event"] == "press":
                rows[-1]["press"].append(v.get("ts", v["at"]) - game["start"])
            if v.get("why"):
                rows[-1]["result"] = v["why"]
    return [r for r in rows if r["press"]]


def replay(run):
    rows = actions(run)
    v = open_recording(session_path(run) / "game.mkv")
    fps = v.get(cv2.CAP_PROP_FPS)

    def read():
        ok, f = v.read()
        if not ok:
            raise ValueError("缺帧")
        return cv2.resize(f, (2048, 1152), interpolation=cv2.INTER_AREA)

    stats = Counter()
    for r in rows:
        first, *last = r["press"]
        v.set(0, 1000 * (first - 0.1))
        before = read()
        loc = detect(layout(before))[0]
        near = before
        near_loc = loc
        near_bar = set()
        previous_near = set()
        src = r["src"]
        raw = set()
        fallback = set()
        prev = set()
        for i in range(1, 19):
            dt = i / fps - 0.1
            if dt > min(0.5, last[0] - first if last else 0.5):
                break
            f = read()
            if -0.06 <= dt < -0.01:
                near = f
                near_loc = detect(layout(f))[0]
            if dt <= 0 or not selection(f):
                previous_near.clear()
                prev.clear()
                continue
            k = selected_square(f, set(loc))
            if k:
                raw.add(k)
            after = detect(layout(f))[0]
            near_now = {
                k for k in set(near_loc) - set(after) if lifted(near, f, k, near_loc[k])
            }
            near_bar.update(previous_near & near_now)
            previous_near = near_now
            diff = set(loc) - after.keys()
            lifted_now = {k for k in diff if lifted(before, f, k, loc[k])}
            fallback.update(prev & lifted_now)
            prev = lifted_now
        stats["tested"] += 1
        outcome = r.get("result") or "unknown"
        key = (
            "old_miss"
            if outcome == "选取待核"
            else "completed"
            if outcome in ("sold", "placed")
            else "uncertain"
        )
        stats[key] += 1
        stats[key + "_outline"] += int(src in raw)
        stats[key + "_bar"] += int(src in fallback)
        stats[key + "_any"] += int(src in fallback | raw)
        stats[key + "_near"] += int(src in near_bar)
        stats["wrong_near"] += len(near_bar - {src})
        stats["near_slots"] += len(set(near_loc) - {src})
        stats["wrong_bar"] += len(fallback - {src})
        stats["wrong_outline"] += len(raw - {src})
        stats["other_slots"] += len(set(loc) - {src})
        r.update(outline=sorted(raw), bar=sorted(fallback), near=sorted(near_bar))
    v.release()
    return dict(counts=stats, rows=rows)


if __name__ == "__main__":
    cv2.setNumThreads(2)
    for run in ("normal06", "normal07", "normal08"):
        result = replay(run)
        save(run + "_选取.json", result)
        print(run, result["counts"], flush=True)
