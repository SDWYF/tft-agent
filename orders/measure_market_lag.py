"""Measure duplicated waits on observed events. Every output device is disconnected."""

import json
from statistics import median
from threading import Event
from time import perf_counter
from unittest.mock import Mock
from .flow_lane import FrameLane
from .round_flow import RoundFlow
from .replay_trade10 import D, OUT, read
from .receipt_lane import decisive
from .standard_port import StandardPort
from .test_market_lane import setup_market, piece


def refreshes():
    game = read(D / "game.json")
    assert game["closed"] and read(D / "one_game.json")["closed"]
    stamps = {}
    with (D / "device.jsonl").open(encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            n = r.get("ticket")
            if r["event"] == "accepted" and r["job"]["kind"] == "roll":
                stamps[n] = dict(
                    ticket=n,
                    t=r["at"],
                    frame_t=r["at"] - r["obs_to_submit_ms"] / 1000,
                    job=r["job"],
                    gold=r["gold"],
                )
            elif n in stamps:
                stamps[n][r["event"]] = r["at"]
    frames = []
    with (D / "events.jsonl").open(encoding="utf-8") as f:
        for line in f:
            e = json.loads(line)
            o = e["obs"]
            frames.append(
                dict(
                    t=int(e["token"]) / 1000,
                    stage=o.get("stage"),
                    phase=e["phase"],
                    shop=o.get("shop"),
                    gold=o.get("g"),
                    health=o.get("health"),
                    own_board=True,
                    geometry_verified=True,
                    normal_coordination=True,
                    choice=o.get("menu"),
                    dragging=o.get("selling"),
                    blocked_view=o.get("hold"),
                    can_buy=(o.get("channels") or {}).get("buy"),
                )
            )
    rows = []
    for q in stamps.values():
        if not q.get("press") or not q.get("confirmed"):
            continue
        a = min(frames, key=lambda r: abs(r["t"] - q["frame_t"]))
        if abs(a["t"] - q["frame_t"]) > 0.01 or a["gold"] != q["gold"]:
            continue
        candidates = [r for r in frames if q["press"] < r["t"] < q["confirmed"] + 0.55]
        b = next(
            (
                r
                for r in candidates
                if r["t"] <= q["confirmed"]
                and decisive(a, r, q["job"], "new_shop", None)
            ),
            None,
        )
        row = dict(
            ticket=q["ticket"], stage=a["stage"], phase=a["phase"], strong=bool(b)
        )
        if b and not b.get("can_buy"):
            # Only compare the identical shop and wallet, never count a transition.
            for r in candidates:
                if r["t"] <= b["t"]:
                    continue
                if any(r[k] != b[k] for k in ("stage", "shop", "gold", "phase")):
                    break
                if r.get("can_buy"):
                    row["redundant_ms"] = round(1000 * (r["t"] - b["t"]), 1)
                    break
        rows.append(row)
    return rows


def concurrency(workers):
    lane = FrameLane(
        flow=RoundFlow(workers=workers, live_view=True) if workers == 2 else None
    )
    p = StandardPort(Mock())
    p.enabled = {"roll", "buy"}
    release = Event()
    waiting = [Event(), Event()]

    def slow(index):
        def task(_):
            waiting[index].set()
            release.wait(10)
            return {}

        return task

    lane.flow.jobs.update(formation=slow(0), gear=slow(1))
    s, b = setup_market()
    s.update(
        phase="prepare",
        xp=4,
        route_id=None,
        roster={
            k: piece(v)
            for k, v in zip(
                ["r4c1", "r4c4", "r4c7", "r1c1", "r1c2", "r1c4", "r1c5"],
                ["卡莎", "德莱文", "薇恩", "布隆", "斯维因", "奥拉夫", "俄洛伊"],
            )
        },
        plan=dict(core=b["core"], reroll=True, target_level=7),
    )
    try:
        lane.observe(s, now_ms=10)
        assert all(e.wait(1) for e in waiting)
        start = perf_counter()
        ms = []
        ok = 0
        for i in range(32):
            s["shop"] = ["凯南" if i % 2 else "奎桑提"] * 5
            t = perf_counter()
            view = lane.observe(s, now_ms=100 + i * 133)
            pick = p.select(s, view)[0]
            ms.append(round((perf_counter() - t) * 1000, 3))
            ok += int(bool(pick and pick[0]["kind"] == "roll"))
        assert not p.device.send.called
        return dict(
            workers=workers,
            iterations=len(ms),
            ready=ok,
            p50_ms=median(ms),
            p95_ms=sorted(ms)[30],
            total_ms=round((perf_counter() - start) * 1000, 1),
        )
    finally:
        release.set()
        lane.close()
        p.close()


def run():
    rows = refreshes()
    delays = [x["redundant_ms"] for x in rows if "redundant_ms" in x]
    res = dict(
        confirmed=len(rows),
        strong=sum(r["strong"] for r in rows),
        compared=len(delays),
        p50_ms=median(delays) if delays else None,
        lag_sum_ms=round(sum(delays), 1),
        simulation=[concurrency(i) for i in (2, 3)],
    )
    print(res)
    (OUT / "刷新与并发.json").write_text(
        json.dumps(dict(res, rows=rows), ensure_ascii=False, indent=1), encoding="utf-8"
    )


if __name__ == "__main__":
    run()
