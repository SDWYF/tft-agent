"""Compare observed timing to the first eligible proposal with the same targets pre-selected."""

from .audit_fifth import read, start, take, video
from .demonstrations import agent_data
from .study_shop_speed import OUT
from .standard_port import StandardPort
from .board_vision import layout, detect
from .endgame_budget import bench_clear_slots
from unittest.mock import Mock
import time
from .review_lane import AdvisoryInbox
from unittest.mock import patch
import cv2
import json


def main():
    cv2.setNumThreads(2)
    buys = [b for b in agent_data() if b["stage"] == "1-3"]
    first, second = buys[:2]
    log = [
        e
        for e in read("device")
        if first["accepted"] - 0.2 <= e["at"] <= second["confirmed"]
    ]
    blocks = [e for e in log if e["event"] == "directive"]
    moves = [e for e in log if e["event"] == "confirmed" and e["kind"] == "move"]
    gap = second["observed"] - first["observed"]
    cuts = [
        first["observed"],
        first["confirmed"],
        moves[0]["at"],
        blocks[1]["at"],
        moves[1]["at"],
        second["observed"],
    ]
    segments = dict(
        zip(
            (
                "first_ack",
                "first_move",
                "no_new_batch",
                "second_move",
                "second_payment",
            ),
            [round(b - a, 5) for a, b in zip(cuts, cuts[1:])],
        )
    )
    t0 = blocks[0]["at"]
    rows = [r for r in read("events") if t0 - 1 < int(r["token"]) / 1000 < t0 + 0.8]
    plan = dict(
        id="replay",
        stage=first["stage"],
        shop=first["before"][3],
        gold=first["gold"],
        buy_slots=[first["slot"], second["slot"]],
    )
    frames = []
    selected = []
    c = video()
    p = StandardPort(Mock())
    press = next(r for r in log if r["event"] == "press" and r["kind"] == "buy")
    p.device.send.return_value = press["at"] + 0.04
    p.enabled = {"buy", "move", "position"}
    started = False
    try:
        for row in rows:
            ts = int(row["token"]) / 1000
            o = row["obs"]
            f = take(c, ts - start)
            loc, off = detect(layout(f))
            s = dict(
                mode="normal",
                stage=o["stage"],
                phase=o["phase"],
                shop=o["shop"],
                health=o["health"],
                level=o["lv"],
                gold=o["g"],
                items=o["gear"],
                roster=row["roster"],
                seconds_left=o["seconds_left"],
                dragging=bool(o.get("selling")),
                geometry_verified=True,
                own_board=True,
                tray_visible=True,
                bench_clear_slots=bench_clear_slots(f),
            )
            now = (
                first["accepted"]
                if t0 - 0.04 <= ts <= first["accepted"]
                else max(ts, first["confirmed"])
                if first["observed"] < ts < first["confirmed"]
                else ts
            )
            with (
                patch("orders.standard_port.clock", return_value=now),
                patch("orders.standard_port.emit"),
            ):
                p.reconcile(s, dict(loc=loc, off=off), f, ts)
                if ts < t0 - 0.04:
                    continue
                if not started:
                    p.request(dict(plan, time=time.time()))
                    started = True
                last = p.serial
                p.submit(s, dict(hold=o["hold"]))
                job = None
                if p.serial > last:
                    p.pending["future"].result(timeout=1)
                    job = p.pending["job"]
                    selected.append((now, job))
                frames.append(
                    dict(
                        frame=round(ts - start, 4),
                        evaluated=round(now - start, 4),
                        gold=s["gold"],
                        shop=s["shop"],
                        clear=s["bench_clear_slots"],
                        held=o["hold"],
                        eligible=job["name"] if job else None,
                        confirmed=p.count["confirmed"],
                    )
                )
                if len(selected) == 2:
                    break
    finally:
        c.release()
        p.worker.shutdown()
        p.reader.close()
    # This is a deterministic adviser TTL check, not a live model request.
    s = dict(
        mode="normal",
        normal_coordination=True,
        phase="combat",
        stage="2-1",
        level=4,
        gold=20,
        health=92,
        shop=plan["shop"],
        request_review=True,
        roster=rows[-1]["roster"],
        items=rows[-1]["obs"]["gear"],
    )
    inbox = AdvisoryInbox()
    for k in range(51):
        at = 100 * k
        state = dict(
            s,
            pts=at / 1000,
            pickup_ms=at - 100,
            clock_raw=30 - k // 10,
            loc={"b1": [50 + k, 5]},
        )
        inbox.begin(state, at)
        inbox.publish(state, {}, at)
        if not k:
            ticket = inbox.ticket()
    accepted = inbox.submit(dict(id=ticket["id"], text="测试建议"), now_ms=5001)

    def size(x):
        return len(
            json.dumps(x, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        )

    summary = dict(
        observed_gap=round(gap, 4),
        split_s=segments,
        share_pct=round(100 * segments["no_new_batch"] / gap, 2),
        proposals=[round(t - start, 4) for t, j in selected],
        first_payment_to_second_eligible_s=round(selected[1][0] - first["observed"], 4)
        if len(selected) == 2
        else None,
        adviser=dict(
            ticks=51,
            requests=inbox.requested,
            accepted=accepted,
            context_bytes=size(ticket["context"]),
            brief_bytes=size(ticket["brief"]),
        ),
    )
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "响应时间拆解.json").write_text(
        json.dumps(
            dict(
                summary=summary,
                assumption="targets supplied from historical actions",
                plan=plan,
                frames=frames,
            ),
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(summary)
    print(frames)


if __name__ == "__main__":
    main()
