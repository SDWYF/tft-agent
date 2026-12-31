"""Offline same-state comparison using the historical opening and real bench crops."""

import json
import cv2
from .audit_fifth import video, take, read, start
from .board_vision import layout, detect
from .endgame_budget import bench_clear_slots
from .demonstrations import OUT, pairs
from .standard_port import StandardPort
from .duplex import DuplexSession


def main():
    cv2.setNumThreads(2)
    buys = [
        pair
        for pair in pairs(read("device"))
        if pair[0].get("stage") == "1-3" and pair[0]["job"]["kind"] == "buy"
    ]
    first, end = buys[0]
    rows = [
        e
        for e in read("events")
        if first["at"] - 0.24 <= int(e["token"]) / 1000 <= end["at"] + 1.3
    ]
    c = video()
    p = StandardPort(None)
    p.enabled = {"move", "buy", "position", "equip", "sell"}
    simulated = False
    results = []
    try:
        with DuplexSession() as d:
            for row in rows:
                ts = int(row["token"]) / 1000
                o = row["obs"]
                if o["stage"] != "1-3":
                    continue
                frame = take(c, ts - start)
                loc, off = detect(layout(frame))
                s = dict(
                    mode="normal",
                    set=19,
                    stage=o["stage"],
                    phase=o["phase"],
                    shop=o["shop"],
                    health=o["health"],
                    rank=o.get("rank"),
                    gold=o["g"],
                    level=o["lv"],
                    xp=o["xp"],
                    items=o["gear"],
                    roster=row["roster"],
                    seconds_left=o["seconds_left"],
                    bench_clear_slots=bench_clear_slots(frame),
                    geometry_verified=True,
                    own_board=True,
                    tray_visible=True,
                )
                p.reconcile(s, dict(loc=loc, off=off), frame, ts)
                if not simulated and ts >= end["at"] and len(s["shop"]) == 5:
                    previous = next(
                        e
                        for e in reversed(rows)
                        if int(e["token"]) / 1000 <= first["at"]
                        and e["obs"]["g"] == first["gold"]
                    )
                    base = dict(s, shop=list(previous["obs"]["shop"]))
                    p.handoff.record(
                        first["job"], base, end["event"], end["why"], end["at"]
                    )
                    simulated = True
                d.intent(s)
                d.lane.observe(s, now_ms=ts * 1000)
                d.lane.flow.drain()
                view = d.lane.flow.snapshot()
                sel, n = p.select(s, view)
                results.append(
                    dict(
                        t=round(ts - start, 3),
                        stage=o["stage"],
                        gold=s["gold"],
                        shop=s["shop"],
                        seats=s["bench_clear_slots"],
                        field_verified=s["field_verified"],
                        roster_verified=s["roster_verified"],
                        visible=list(loc),
                        book=list(s["roster"]),
                        options=n,
                        market=[j["name"] for j in view.get("current_buys", ())],
                        hold=view.get("hold"),
                        pick=[sel[2], sel[0]["kind"], sel[0].get("name")]
                        if sel
                        else None,
                    )
                )
    finally:
        p.worker.shutdown()
        p.reader.close()
        c.release()
    OUT.mkdir(exist_ok=True, parents=True)
    (OUT / "同局面复算.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    for x in results:
        print(
            x["t"],
            x["field_verified"],
            x["roster_verified"],
            x["market"],
            x["pick"],
            x["hold"],
        )


if __name__ == "__main__":
    main()
