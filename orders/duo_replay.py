"""Offline end-to-end replay of two matches; no event injection or client calls."""

from pathlib import Path
import bisect
import json
import time
from tempfile import TemporaryDirectory
from unittest.mock import patch
import cv2
import numpy as np
from kb import query
from .recordings import open_recording
from . import field_session as session
from .shop_fallback import classify, features, BANK
from .round_timer import read_seconds
from .lineup_track import track
from .session_paths import session_path
from .choice_ahead import prepare

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs/双局对照复盘"
WORK = ROOT / "work/duo_review"
# Reference labels from the visible shop name strips. Times are in the raw recordings.
LABELS = {
    "normal03": [
        (628.3, 3, "赛娜"),
        (864.2, 3, "赛娜"),
        (1242.5, 5, "亚索"),
        (1388.1, 2, "赛娜"),
        (1472.8, 2, "赛娜"),
        (1489.7, 2, "赛娜"),
        (1533.5, 5, "阿利斯塔"),
        (1651.6, 1, "亚索"),
        (1682.7, 4, "阿利斯塔"),
    ],
    "normal04": [
        (1163, 5, "凯尔"),
        (1459.4, 2, "凯尔"),
        (1970.7, 5, "纳尔"),
        (1987.7, 5, "纳尔"),
        (1993.2, 5, "凯尔"),
        (2056.8, 2, "凯尔"),
    ],
}
CALIBRATION = {628.3, 1242.5, 1533.5, 1163, 1970.7}
CLIPS = {
    "normal03": [1225, 1636],
    "normal04": [1162, 1454, 1610 + 156, 1807 + 156, 1971 + 156],
}
GUIDES = {
    "normal03": ["pivot:true-damage-akali"],
    "normal04": ["pivot:swiftstriker-zeri", "pivot:rock-kayle"],
}


def read(d, f):
    return json.loads((d / f).read_text(encoding="utf-8"))


def frames(cap, t):
    if not cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000):
        raise RuntimeError(t)
    ok, f = cap.read()
    if not ok:
        raise RuntimeError(t)
    return f, cv2.resize(f, (2048, 1152), interpolation=cv2.INTER_AREA)


def rebuild_bank():
    samples = []
    for run, labels in LABELS.items():
        cap = open_recording(session_path(run) / "game.mkv")
        for t, k, n in labels:
            if t in CALIBRATION:
                samples.append((n, *features(frames(cap, t)[1], k)))
        cap.release()
    np.savez_compressed(
        BANK,
        names=[v[0] for v in samples],
        text=np.stack([v[1] for v in samples]),
        portraits=np.stack([v[2] for v in samples]),
    )


def compare(run):
    d = session_path(run)
    start = read(d, "game.json")["start"]
    with (d / "events.jsonl").open(encoding="utf-8") as stream:
        events = [json.loads(x) for x in stream]
    times = [int(e["token"]) / 1000 - start for e in events]
    with (d / "director.jsonl").open(encoding="utf-8") as stream:
        markers = [json.loads(x) for x in stream]
    cap = open_recording(d / "game.mkv")
    labels = []
    for t, k, n in LABELS[run]:
        f = frames(cap, t)[1]
        labels.append(
            dict(
                t=t,
                slot=k,
                expected=n,
                predicted=classify(f, k),
                calibration=t in CALIBRATION,
            )
        )
    clips = []
    # Replay known roster snapshots; all visual fields come from each decoded frame.
    # No strategy replies or operator input are supplied during the clip.
    with TemporaryDirectory(dir=WORK) as wd, patch.object(session, "D", Path(wd)):
        r = session.Reviewer()
        try:
            for start_s in CLIPS[run]:
                for t in [start_s + i * 0.25 for i in range(6)]:
                    e = events[max(0, bisect.bisect_right(times, t) - 1)]
                    original, f = frames(cap, t)
                    begin = time.perf_counter_ns()
                    state = dict(
                        set=19,
                        own_board=True,
                        roster=e["roster"],
                        step_ms=e["obs"]["step_ms"],
                    )
                    req = dict(
                        token=str(round(1000 * t)),
                        observed_ms=t * 1000,
                        width=0,
                        native_seconds=read_seconds(original),
                        set=state,
                    )
                    info = r.read(f, req)
                    elapsed = (time.perf_counter_ns() - begin) / 1e6
                    packet = info.get("fast") or {}
                    h = packet.get("head") or {}
                    clips.append(
                        dict(
                            t=t,
                            stage=info.get("stage"),
                            level=info.get("lv"),
                            health=info.get("health"),
                            gold=info.get("g"),
                            phase=info.get("phase"),
                            seconds=info.get("seconds_left"),
                            shop=info.get("shop"),
                            extra=info.get("recovered"),
                            tray=info.get("gear"),
                            old_phase=e["obs"].get("phase"),
                            pickup=info.get("blue"),
                            decision=h.get("kind"),
                            name=h.get("name"),
                            target=h.get("target"),
                            summary=(info.get("endgame") or {}).get("summary"),
                            focus=(info.get("lineup") or {}).get("focus"),
                            hold=info.get("hold"),
                            error=info.get("error"),
                            ms=round(elapsed, 3),
                        )
                    )
        finally:
            r.close()
    cap.release()
    e = next(x for x in reversed(events) if x["obs"].get("g") is not None)
    o = e["obs"]
    s = dict(
        set=19,
        mode="normal",
        own_board=True,
        health=6,
        stage=o["stage"],
        level=o["lv"],
        gold=o["g"],
        roster=e["roster"],
        items=o["gear"],
        phase="prepare",
        shop=o["shop"],
    )
    if run == "normal04":
        # The final scoreboard shows a one-star Leona. Never rewrite original logs.
        s["roster"]["r1c4"]["stars"] = 1
    names = {p["name"] for k, p in s["roster"].items() if k.startswith("r")}
    guides = []
    for rid in GUIDES[run]:
        guide = query("route", rid)["results"][0]
        board = query("board", rid, level=s["level"])["results"]
        units = board[0]["units"] if len(board) == 1 else guide["units"]
        guides.append(
            dict(
                id=rid,
                matched=sorted(names.intersection(units)),
                missing=sorted(set(units) - names),
                level=s["level"] if len(board) == 1 else guide["final_level"],
                goal=guide["items"],
            )
        )
    return dict(
        run=run,
        labels=labels,
        clips=clips,
        visible_roster=s["roster"],
        traits_and_roles=track(s),
        guides=guides,
        approximate_recipe_review=[
            (j["name"], j["target"], j["slots"]) for j in prepare(s)["jobs"]
        ],
        controls={
            key: sum(key in (m.get("set") or {}) for m in markers)
            for key in ("route", "route_id", "plan", "active_augments")
        },
        verified_version_sent=any(
            isinstance((m.get("set") or {}).get("patch"), str) for m in markers
        ),
    )


def main():
    cv2.setNumThreads(2)
    WORK.mkdir(exist_ok=True, parents=True)
    OUT.mkdir(exist_ok=True, parents=True)
    results = [compare(run) for run in LABELS]
    rows = [row for result in results for row in result["clips"]]
    unseen = [r for x in results for r in x["labels"] if not r["calibration"]]
    ms = [r["ms"] for r in rows]
    stats = dict(
        clips=sum(len(v) for v in CLIPS.values()),
        frames=len(rows),
        local_median_ms=round(float(np.median(ms)), 2),
        local_p95_ms=round(float(np.percentile(ms, 95)), 2),
        correct=sum(x["expected"] == x["predicted"] for x in unseen),
        checks=len(unseen),
        errors=sum(bool(r.get("error")) for r in rows),
    )
    (OUT / "联合回放.json").write_text(
        json.dumps(dict(stats=stats, results=results), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(stats)
    for r in rows[5::6]:
        print(
            r["stage"],
            r["phase"],
            r["decision"],
            r["name"],
            r["target"],
            r["summary"],
            r.get("error"),
        )
    if stats["errors"] or stats["correct"] != len(unseen):
        raise RuntimeError("检查分段识别")


if __name__ == "__main__":
    main()
