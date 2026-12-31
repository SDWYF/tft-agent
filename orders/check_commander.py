"""Replay verified samples and optionally hold a mock reply for ten wall-clock seconds."""

from collections import Counter
from pathlib import Path
from time import perf_counter as clock, sleep
from unittest.mock import Mock, patch
import argparse
import json
from commander.replay import OUT as ORIGINAL, run
from .recordings import open_recording
from .commander_bridge import Advice, ReplyBox

OUT = Path(__file__).resolve().parents[1] / "outputs" / "军师合并验收"


def replay(game):
    rows = json.loads(
        ((OUT if game == "normal09" else ORIGINAL) / (game + ".json")).read_text(
            encoding="utf-8"
        )
    )
    data = rows["samples"]
    old, _ = run(rows)
    a = Advice(game)
    measurements = []
    for r in data:
        if r["status"] != "accepted":
            continue
        info = {
            k: dict(name=p[0], stars=p[1], complete=p[2]) for k, p in r["roles"].items()
        }
        info.update(target=r["targets"], needs=r.get("needs"))
        s = dict(
            mode="normal",
            normal_coordination=True,
            set=19,
            own_board=True,
            stage=r["stage"],
            phase=r["phase"],
            level=r["level"],
            gold=r["gold"],
            health=r["hp"],
            shop=r["shop"],
            items=r["tray"],
            pts=r["t"],
            seconds_left=r["seconds"],
            bench_clear_slots=r.get("seats"),
        )
        start = clock()
        a.observe(s, info)
        measurements.append((clock() - start) * 1000)
    a.close()
    assert not a.last_error and a.enabled is False
    for point in old.history:
        for role in point["roles"].values():
            if role[2]:
                role[2] = sorted(role[2])
    assert a.core.history == old.history and all(
        len(v) <= 2 for v in a.core.triggers.values()
    )
    assert a.core.triggers
    measurements.sort()
    return dict(
        game=game,
        samples=len(data),
        accepted=len(measurements),
        checks=len(a.core.history),
        original=Counter(e["kind"] for e in old.events),
        triggers=a.core.triggers,
        p50_ms=round(measurements[len(measurements) // 2], 4),
        p95_ms=round(measurements[int(len(measurements) * 0.95)], 4),
        max_ms=round(max(measurements), 4),
        events=a.core.events,
    )


def stall():
    # Exercise the ordinary submit path with a dummy device. No image capture or real input.
    from .test_commander_bridge import scenario
    from .standard_port import StandardPort, match_receipt

    s, info, _ = scenario()
    a = Advice("blocked-test")
    a.box = ReplyBox(None)
    p = StandardPort(Mock())
    p.device.send.side_effect = lambda *args: clock()
    p.enabled = {"roll", "buy"}
    p.stable = 4
    start = clock()
    for stage, hp, at in [("5-1", 57, start - 43), ("5-2", 35, start - 2)]:
        for step in [0, 1.2]:
            a.observe(dict(s, pts=at + step, stage=stage, health=hp), info)
    plan = a.core.plan
    assert plan

    def slow(_):
        sleep(10)
        return dict(
            game="blocked-test",
            id=plan["id"],
            at=start + 10,
            advice="复核现有前排",
            stop="有提升即停",
        )

    times = []
    n = 0
    try:
        with (
            patch("orders.commander_bridge.read_reply", side_effect=slow),
            patch("orders.standard_port.emit"),
            patch("orders.standard_port.D", OUT),
        ):
            s.update(stage="5-2", items=[], gold=85)
            while clock() - start < 11:
                now = clock()
                s.update(pts=now, seconds_left=24 - (now - start))
                a.observe(s, info)
                n += 1
                if plan.get("answer"):
                    break
                if len(times) < 10 and now - start >= len(times) * 1.0:
                    p.submit(s, {})
                    assert p.pending and p.pending["job"]["kind"] == "roll"
                    p.pending["future"].result(timeout=1)
                    before = p.pending["base"]
                    s["gold"] -= 2
                    s["shop"] = ["瑟提" if len(times) % 2 == 0 else "卡特琳娜"] * 5
                    rec = match_receipt(before, s, p.pending["job"], None)
                    assert rec and rec[0] == "new_shop"
                    p.last = s
                    p.finish("confirmed", rec[0])
                    times.append(round(clock() - start, 4))
                sleep(0.05)
            assert len(times) == 10 and plan["answer"] and times[-1] < 10
            return dict(
                feedback="synthetic",
                reply_s=round(clock() - start, 3),
                ticks=n,
                confirmed=times,
            )
    finally:
        p.close()
        a.close()


def port_replay():
    from . import field_session, standard_port
    from .round_timer import read_seconds
    from .session_paths import session_path
    from tempfile import TemporaryDirectory
    import cv2

    folder = session_path("normal09")
    metadata = json.loads((folder / "game.json").read_text(encoding="utf-8"))
    assert metadata["closed"] and metadata["encode_exit"] == 0
    selected = {
        (e["stage"], e["t"])
        for e in json.loads((OUT / "normal09.json").read_text(encoding="utf-8"))[
            "samples"
        ]
        if e["status"] == "accepted"
        and e["stage"] in ("3-1", "3-2", "3-3", "5-5", "5-6", "5-7")
        and e["phase"] == "prepare"
    }
    anchors = {
        stage: sorted(t for k, t in selected if k == stage)[1] for stage, _ in selected
    }
    cv2.setNumThreads(2)
    cap = open_recording(
        folder / "game.mkv", cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 3]
    )
    device = Mock()
    results = []
    with (
        TemporaryDirectory(
            dir=OUT.parents[1] / "work", prefix="commander_"
        ) as folder_temp,
        patch.object(field_session, "D", Path(folder_temp)),
        patch.object(standard_port, "D", Path(folder_temp)),
        field_session.Reviewer() as reader,
    ):
        p = reader.standard = standard_port.StandardPort(device)
        p.enabled = {"buy", "move", "equip", "sell", "roll", "position", "level"}
        try:
            with (folder / "events.jsonl").open(encoding="utf-8") as events:
                for line in events:
                    e = json.loads(line)
                    t = round(float(e["token"]) / 1000 - metadata["start"], 3)
                    anchor = anchors.get((e.get("obs") or {}).get("stage"))
                    if anchor is None or not 0 <= t - anchor <= 3.6:
                        continue
                    frame_no = round(t * metadata["fps"])
                    previous = int(cap.get(cv2.CAP_PROP_POS_FRAMES))
                    if frame_no - previous > 30:
                        cap.set(cv2.CAP_PROP_POS_FRAMES, frame_no)
                    else:
                        for _ in range(frame_no - previous):
                            cap.grab()
                    ok, frame = cap.read()
                    assert ok
                    f = cv2.resize(frame, (2048, 1152), interpolation=cv2.INTER_AREA)
                    reply = reader.read(
                        f,
                        dict(
                            token=str(round(t * 1000)),
                            observed_ms=t * 1000,
                            native_frame=frame,
                            native_seconds=read_seconds(frame),
                            width=0,
                            set=dict(
                                own_board=True,
                                geometry_verified=True,
                                set=19,
                                roster=e["roster"],
                            ),
                        ),
                    )
                    result = {
                        k: reply.get(k)
                        for k in (
                            "stage",
                            "phase",
                            "health",
                            "seconds_left",
                            "lv",
                            "error",
                        )
                    }
                    result["t"] = t
                    result["events"] = [
                        x["kind"]
                        for x in (reply.get("commander") or {}).get("events", [])
                    ]
                    result["voice"] = reader.panel["assistant"].get("voice")
                    results.append(result)
        finally:
            cap.release()
            p.close()
        report = dict(
            frames=len(results),
            triggers=reader.adviser.core.triggers,
            checks=len(reader.adviser.core.history),
            sends=device.send.call_count,
            samples=results,
        )
        (OUT / "port.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print({k: v for k, v in report.items() if k != "samples"})
        assert not device.send.called and not reader.adviser.last_error
        assert len(results) > len(anchors) * 5 and all(
            not row["error"] for row in results
        )
        assert any(row["voice"] and "军师" in row["voice"] for row in results)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--extract", action="store_true")
    parser.add_argument("--delay", action="store_true")
    parser.add_argument("--port", action="store_true")
    args = parser.parse_args()
    OUT.mkdir(exist_ok=True)
    if args.extract:
        from commander import extract
        from .session_paths import session_path

        extract.GAMES["normal09"] = session_path("normal09")
        extract.OUT = OUT
        extract.cv2.setNumThreads(1)
        extract.extract("normal09")
    for name in ("normal07", "normal08", "normal09"):
        result = replay(name)
        (OUT / (name + ".merged.json")).write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print({k: v for k, v in result.items() if k != "events"}, flush=True)
    if args.port:
        port_replay()
    if args.delay:
        result = stall()
        (OUT / "delay.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(result)


if __name__ == "__main__":
    main()
