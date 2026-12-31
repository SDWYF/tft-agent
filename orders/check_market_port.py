"""Offline cold starts through the regular image reader, scheduler and selector."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
import json
import cv2
from collections import Counter
from .recordings import open_recording
from . import field_session as fs, standard_port as sp
from .round_timer import read_seconds
from .replay_trade10 import D, OUT, ROOT, read


def check():
    game = read(D / "game.json")
    assert game["closed"] and read(D / "one_game.json")["closed"]
    cv2.setNumThreads(2)
    cap = open_recording(
        D / "game.mkv", cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 2]
    )
    anchors = [1157, 1190, 1452, 1586, 1757]
    results = []
    with (D / "director.jsonl").open(encoding="utf-8") as stream:
        commands = [json.loads(line) for line in stream if line.strip()]
    commands.sort(key=lambda c: c["at"])
    strategy = {}
    wanted = []
    device = Mock()
    with (
        TemporaryDirectory(dir=ROOT / "work", prefix="market10_") as folder,
        patch.object(fs, "D", Path(folder)),
        patch.object(sp, "D", Path(folder)),
        patch.object(sp, "TrialWindow", side_effect=AssertionError("离线")),
        patch.object(sp, "emit"),
        fs.Reviewer() as reader,
    ):
        p = reader.standard = sp.StandardPort(device)
        p.enabled = {
            "buy",
            "want",
            "sell",
            "roll",
            "equip",
            "level",
            "position",
            "move",
        }
        try:
            with (D / "events.jsonl").open(encoding="utf-8") as events:
                for line in events:
                    e = json.loads(line)
                    t = round(int(e["token"]) / 1000 - game["start"], 3)
                    if t > anchors[-1] + 2:
                        break
                    if not any(0 <= t - a < 2 for a in anchors):
                        continue
                    target = round(t * game["fps"])
                    cursor = round(cap.get(cv2.CAP_PROP_POS_FRAMES))
                    if not 0 <= target - cursor < 24:
                        cap.set(cv2.CAP_PROP_POS_FRAMES, target)
                    else:
                        for _ in range(target - cursor):
                            cap.grab()
                    ok, frame = cap.read()
                    assert ok
                    f = cv2.resize(frame, (2048, 1152), interpolation=cv2.INTER_AREA)
                    # Media time lets the ordinary selector run, but never reaches the wall clock device.
                    while commands and commands[0]["at"] <= game["start"] + t:
                        c = commands.pop(0)
                        strategy.update(
                            {
                                k: v
                                for k, v in c.get("set", {}).items()
                                if k in ("confirmed_route", "augments")
                            }
                        )
                        p.floor = c.get("floor", p.floor)
                        if "want" in c:
                            wanted = c["want"].split()
                    p.wanted = list(wanted)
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
                                **strategy,
                            ),
                        ),
                    )
                    m = p.market_decision
                    h = p.hint or {}
                    results.append(
                        dict(
                            t=t,
                            stage=reply.get("stage"),
                            phase=reply.get("phase"),
                            shop=reply.get("shop"),
                            current=m.get("current"),
                            market=m.get("job"),
                            protected=m.get("protected"),
                            job=h.get("kind"),
                            item=h.get("item"),
                            redistribution=h.get("redistribute"),
                            rotations=[
                                o["steps"] for o in p.gear_jobs if o.get("rotation")
                            ],
                            evidence={
                                k: p.last.get(k)
                                for k in (
                                    "board_complete",
                                    "roster_verified",
                                    "verified_donors",
                                    "conflicts",
                                    "uncertain",
                                    "remover_charges",
                                    "seconds_left",
                                )
                            },
                            name=h.get("name"),
                            block=m.get("block"),
                            hold=reply.get("hold"),
                            error=reply.get("error"),
                            ms=reply.get("timings", {}).get("local_ms"),
                        )
                    )
        finally:
            cap.release()
            p.close()
    print(
        len(results),
        Counter(
            (
                r["stage"],
                r["phase"],
                r["current"],
                r["job"],
                r["name"],
                r["hold"],
                r["block"],
            )
            for r in results
        ),
    )
    assert not device.send.called and not any(x["error"] for x in results)
    assert all(
        any(a <= r["t"] < a + 2 and r["current"] for r in results) for a in anchors
    )
    assert all(
        any(
            r["stage"] == "4-3" and r["phase"] == phase and r["job"] == "roll"
            for r in results
        )
        for phase in ("prepare", "combat")
    )
    assert any(
        r["stage"] == "5-1" and r["job"] == "buy" and r["name"] == "崔斯特"
        for r in results
    )
    assert any(
        r["stage"] == "5-3"
        and r["name"] == "卡莎"
        and [step["name"] for step in r.get("redistribution") or ()] == ["薇恩", "薇恩"]
        for r in results
    )
    assert not any(r["job"] == "roll" and r["protected"] for r in results)
    (OUT / "端口抽测.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8"
    )


if __name__ == "__main__":
    check()
