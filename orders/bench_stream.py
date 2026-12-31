"""Repeatable offline integrated benchmark. This module only reads stored inputs."""

from __future__ import annotations

import json
from time import perf_counter as now
import subprocess
import sys

from vision.frames import DIR, ROOT, SOURCES, load, read, save
from .stream import Resident, ms
from .video_stream import STATES

OUT = ROOT / "outputs" / "离线常驻"
PRACTICE = DIR / "practice"
VIDEO = DIR / "sources" / (SOURCES["E"] + ".mp4")
JOURNAL = ROOT / "work" / "trial_actions.jsonl"
ROSTER = {
    "r1c3": "伊莉丝",
    "r1c4": "瑟提",
    "r4c4": "辛德拉",
    "b2": "艾克",
    "b3": "纳尔",
    "b4": "妮蔻",
    "b5": "瑟提",
    "b6": "纳尔",
    "b7": "辛德拉",
    "b8": "卡蜜尔",
    "b9": "伊莉丝",
}


def journal():
    rows = [
        json.loads(row) for row in JOURNAL.read_text(encoding="utf-8").splitlines()[:50]
    ]
    assert len(rows) == 50 and rows[28]["file"] == "live_947326076683.jpg"
    return rows


def incident(r):
    rows = journal()

    def photo(i, **kw):
        return r.process(load(PRACTICE / rows[i]["file"]), **kw)

    r.reset()
    pre = photo(
        28,
        roster={
            k: dict(name=n, stars=1, gear=[] if k == "b4" else None)
            for k, n in ROSTER.items()
        },
        selected="b4",
        blocked=["b1"],
    )
    s = r.state
    choices = {}
    for label, change in [
        ("屏幕可见金币", {}),
        ("假设拾取后有1金", {"drops": [], "gold": 1}),
        ("假设无掉落且仍为0金", {"drops": []}),
        ("假设剩余1秒", {"drops": [], "remaining_ms": 1000}),
    ]:
        res = r.planner.decide(dict(s, **change))
        choices[label] = dict(
            actions=[x["action"] for x in res["actions"]],
            reason=res["accepted"],
            predicted_ms=res["estimated_ms"],
        )
    events = [pre]
    # These are recorded orders from the previous session, not this planner's
    # recommended sequence while gold is still visible.
    for idx, act in [
        (29, dict(op="sell", src="b4", name="妮蔻", stars=1)),
        (30, dict(op="buy", slot=3, name="瑟提")),
    ]:
        r.request(
            dict(
                cmd="expect", game_id=r.state["game_id"], rev=r.state["rev"], action=act
            )
        )
        events.append(photo(idx))
    events.append(photo(31, selected="r1c4"))
    return dict(
        seed=ROSTER,
        known_gear="仅 b4 已确认空装；b1 为特殊物体",
        cases=choices,
        files=[row["file"] for row in rows[28:32]],
        observations=events,
        receipts=[x["receipt"] for x in events[1:]],
        committed=r.ledger.commits,
        result=r.state["pieces"]["r1c4"],
    )


def pickup_score(r):
    # Presence labels by manual review, not exact coin counts. Repeated photos
    # from the same encounter are correlated. Trial set includes calibration frames.
    samples = [PRACTICE / f"trial{i:02d}.jpg" for i in range(1, 35)]
    rows = journal()
    cases = [
        ("校准与同局截图", samples, 1, {18, 29}, {19, 20, 25, 26, 30, 31, 32, 33, 34}),
        (
            "同局动作截图",
            [PRACTICE / x["file"] for x in rows],
            0,
            {8, 27},
            {21, 22, 23, *range(28, 50)},
        ),
    ]
    scores = {}
    for label, paths, base, blues, gold in cases:
        observed = []
        perf = r.replay(paths, on_frame=observed.append)
        stats = {}
        for kind, ref in [("blue", blues), ("coin", gold)]:
            seen = {
                i
                for i, row in enumerate(observed, base)
                if any(d["kind"] == kind for d in row["drops"])
            }
            stats[kind] = dict(
                positive=len(ref),
                tp=len(seen & ref),
                fn=sorted(ref - seen),
                fp=sorted(seen - ref),
                tn=len(paths) - len(seen | ref),
            )
        names = (
            [
                (row["name"], (obs["detail"] or {}).get("name"))
                for row, obs in zip(rows, observed)
                if row["action"] == "inspect"
            ]
            if base == 0
            else []
        )
        hits = [
            dict(file=p.name, **row) for p, row in zip(paths, observed) if row["drops"]
        ]
        stats["route_n"] = sum(bool(h["ops"]) for h in hits)
        stats["ready_hits"] = sum(h["ready"] for h in hits)
        scores[label] = dict(
            n=len(observed),
            scores=stats,
            perf=perf,
            detected=hits,
            panel_vs_journal=dict(
                total=len(names), agree=sum(a == b for a, b in names)
            ),
        )
    return scores


def videos(r):
    rows = []
    full = r.replay(VIDEO, start_s=2079, duration_s=3, on_frame=rows.append)
    compare = []
    for idx, gold, shop in STATES:
        t = 2079 + (idx - 1) / 30
        row = min(rows, key=lambda f: abs(f["pts_s"] - t))
        assert abs(row["pts_s"] - t) < 0.018
        compare.append(
            dict(
                pts=row["pts_s"],
                gold=gold,
                shop=shop,
                observed_gold=row["gold"],
                observed_shop=row["shop"],
                match=row["gold"] == gold and row["shop"] == shop,
            )
        )
    paced_rows = []
    paced = r.replay(
        VIDEO, start_s=2079, duration_s=3, speed=1, on_frame=paced_rows.append
    )

    def milestones(frames):
        return [[x["gold"], x["shop"]] for x in frames if x["new_market"]]

    expected = [[gold, shop] for _, gold, shop in STATES]
    return dict(
        source=VIDEO.name,
        full=full,
        paced=paced,
        anchors=compare,
        stable_full=milestones(rows),
        sequence_matches={
            "full": milestones(rows) == expected,
            "paced": milestones(paced_rows) == expected,
        },
        agree=sum(x["match"] for x in compare),
    )


def decisions(r):
    example = read(ROOT / "orders/examples/auto.json")
    state = dict(example["state"], goal=example["goal"], ready=True)
    samples = []
    for _ in range(200):
        t = now()
        plan = r.planner.decide(state, cache=False)
        samples.append(1000 * (now() - t))
    save(OUT / "多步方案.json", dict(input=state, result=plan))
    return dict(
        repetitions=len(samples),
        runtime_ms=ms(samples),
        commands=[p["action"] for p in plan["actions"]],
        estimated_ms=plan["estimated_ms"],
    )


def service():
    """Windows-compatible stdin smoke test. Never attach to another process."""
    timings = {}
    t = now()
    with subprocess.Popen(
        [sys.executable, "-X", "utf8", "-B", "-m", "orders.stream", "--serve"],
        cwd=ROOT,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        encoding="utf-8",
        text=True,
    ) as proc:

        def call(cmd, **data):
            t0 = now()
            proc.stdin.write(
                json.dumps(dict(cmd=cmd, **data), ensure_ascii=False) + "\n"
            )
            proc.stdin.flush()
            result = json.loads(proc.stdout.readline())
            if not result["ok"]:
                raise RuntimeError(result["error"])
            timings.setdefault(cmd, []).append(round(1000 * (now() - t0), 3))
            return result.get("result")

        call("warm", modes=["trial"])
        ready_ms = round((now() - t) * 1000, 2)
        for i in [18, 29, 20, 25] * 4:
            p = call("frame", path=str(PRACTICE / f"trial{i:02d}.jpg"), reset=True)
            assert p["ops"] and p["ops"][0]["op"] == "collect"
        call(
            "start",
            source=[str(PRACTICE / f"trial{i:02d}.jpg") for i in (18, 19, 20)],
            options={"speed": 0.05},
        )
        active = call("status")["running"]
        call("cancel")
        aborted = call("join")["cancelled"]
        call("reset")
        call("shutdown")
        proc.wait(timeout=10)
    return dict(
        launch_and_warm_ms=ready_ms,
        frames=len(timings["frame"]),
        roundtrip_ms=ms(timings["frame"]),
        running=active,
        cancelled=aborted,
        exit=proc.returncode,
    )


def main():
    OUT.mkdir(exist_ok=True, parents=True)
    r = Resident()
    try:
        v = {}
        for mode in ("trial", "standard"):
            v[mode] = r.request(dict(cmd="warm", modes=[mode]))["preload_ms"]
        print("warm", v, flush=True)
        photos = pickup_score(r)
        event = incident(r)
        decisions_log = decisions(r)
        print(
            "photographs",
            {n: v["scores"] for n, v in photos.items()},
            event["receipts"],
            flush=True,
        )
        video = videos(r)
        print(
            "video",
            video["agree"],
            video["full"]["counts"],
            video["paced"]["skipped"],
            flush=True,
        )
        cli = service()
        print("service", cli, flush=True)
        save(
            OUT / "联调实测.json",
            dict(
                preload_ms=v,
                photos=photos,
                video=video,
                incident=event,
                structured=decisions_log,
                jsonl=cli,
            ),
        )
        save(OUT / "卖牌与拾取对照.json", event)
    finally:
        r.close()


if __name__ == "__main__":
    main()
