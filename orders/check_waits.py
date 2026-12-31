"""Replay gaps in normal09, retaining the original video clock with a disconnected port."""

from pathlib import Path
from collections import Counter
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import Mock, patch
import json
import sys
import cv2
from .recordings import open_recording
from .session_paths import session_path, BASE
from . import standard_port as sp, field_session as field
from .round_timer import read_seconds

OUT = BASE.parent / "outputs" / "跨指令等待优化"
D = session_path("normal09")


def read(file):
    return json.loads(file.read_text(encoding="utf-8"))


def rows(name):
    with (D / (name + ".jsonl")).open(encoding="utf-8") as f:
        for line in f:
            yield json.loads(line)


def gaps():
    data = read(D / "game.json")
    assert data["closed"] and data["encode_exit"] == 0
    a = {}
    b = {}
    paid = {}
    for x in rows("device"):
        i = x.get("ticket")
        if x["event"] == "accepted":
            a[i] = x
        elif x["event"] == "press":
            b.setdefault(i, x["at"])
        elif i in a and x["event"] in ("confirmed", "unresolved", "failed", "sent"):
            a[i]["end"] = x["at"]
            if x.get("why") == "paid_only":
                paid[i] = x["at"]
    cfg = {}
    directives = {}
    for x in rows("director"):
        for k in ("floor", "want", "auto"):
            if k in x:
                cfg[k] = x[k]
        if x.get("set", {}).get("confirmed_route"):
            cfg["route"] = x["set"]["confirmed_route"]
        directives[str(x["id"])] = dict(cfg)
    prep = [
        i
        for i in a
        if i in b
        and a[i]["phase"] == "prepare"
        and a[i]["job"]["kind"] in ("roll", "level", "buy", "sell", "move", "equip")
    ]
    trials = {}
    for i, j in zip(prep, prep[1:]):
        if a[i]["stage"] != a[j]["stage"] or b[j] - b[i] <= 5:
            continue
        trials[i] = dict(
            stage=a[i]["stage"],
            old=round(b[j] - b[i], 3),
            cross=a[i]["directive_id"] != a[j]["directive_id"],
            start=b[i],
            end=b[j],
            receipt=a[i]["end"],
            cfg=directives.get(str(a[i]["directive_id"]), {}),
            sample=[],
            unknown=0,
            holds=Counter(),
            n=0,
            intervening=[
                (a[k]["job"]["kind"], round(b[k] - b[i], 3))
                for k in a
                if i < k < j and k in b
            ],
        )
    prior = None
    for e in rows("events"):
        t = int(e["token"]) / 1000
        for i, q in trials.items():
            if not q["receipt"] < t < q["end"]:
                continue
            o = e["obs"]
            q["n"] += 1
            q["unknown"] += int("?" in (o.get("shop") or ()))
            if o.get("hold"):
                q["holds"][o["hold"]] += 1
            if t - q["receipt"] <= 2.55:
                q["sample"].append(
                    (round(t - data["start"], 3), t, e["roster"], o, prior)
                )
        prior = e["roster"]
    return trials, a, paid, data["start"]


def test(tag, focus=()):
    cv2.setNumThreads(2)
    OUT.mkdir(exist_ok=True)
    trials, a, paid, zero = gaps()
    cap = open_recording(
        D / "game.mkv", cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 3]
    )
    results = {}
    try:
        for i, q in trials.items():
            if focus and i not in focus:
                continue
            samples = q.pop("sample")
            cfg = q["cfg"]
            with (
                TemporaryDirectory(dir=BASE, prefix="wait_") as temp,
                patch.object(field, "D", Path(temp)),
                patch.object(sp, "D", Path(temp)),
                field.Reviewer() as reader,
            ):
                device = Mock()
                p = reader.standard = sp.StandardPort(device)
                p.stable = 0
                p.floor = cfg.get("floor", 0)
                p.wanted = (cfg.get("want") or "").split()
                p.enabled = set(
                    cfg.get(
                        "auto",
                        "buy want sell roll level move position equip loot last_fight probe",
                    ).split()
                )
                q["replay"] = []
                done = set()
                try:
                    for sec, ts, roster, o, prior in samples:
                        if (
                            o.get("phase") != "prepare"
                            or o.get("input_pending")
                            or o.get("menu")
                        ):
                            continue
                        pos = round(sec * cap.get(cv2.CAP_PROP_FPS))
                        offset = pos - int(cap.get(cv2.CAP_PROP_POS_FRAMES))
                        if offset < 0 or offset > 25:
                            cap.set(cv2.CAP_PROP_POS_FRAMES, pos)
                        else:
                            for _ in range(offset):
                                cap.grab()
                        ok, frame = cap.read()
                        assert ok
                        f = cv2.resize(
                            frame, (2048, 1152), interpolation=cv2.INTER_AREA
                        )
                        for ticket, stamp in paid.items():
                            if (
                                ticket not in done
                                and q["start"] < stamp <= ts
                                and stamp - q["start"] < 3
                            ):
                                done.add(ticket)
                                if hasattr(p, "merge_watch"):
                                    p.merge_watch.arm(
                                        dict(
                                            stage=q["stage"],
                                            roster=roster,
                                            roster_verified=a[ticket].get("verified"),
                                            own_board=True,
                                            normal_coordination=True,
                                        ),
                                        a[ticket]["job"],
                                        stamp,
                                    )
                        setting = dict(
                            own_board=True,
                            geometry_verified=True,
                            set=19,
                            roster=roster,
                        )
                        if cfg.get("route"):
                            setting["confirmed_route"] = cfg["route"]
                        t0 = perf_counter()
                        reply = reader.read(
                            f,
                            dict(
                                token=str(int(ts * 1000)),
                                observed_ms=ts * 1000,
                                native_frame=frame,
                                native_seconds=read_seconds(frame),
                                width=0,
                                set=setting,
                            ),
                        )
                        s = p.last
                        job = p.hint or {}
                        brief = dict(
                            t=round(ts - q["start"], 3),
                            ms=round((perf_counter() - t0) * 1000, 1),
                            phase=reply.get("phase"),
                            hp=reply.get("health"),
                            shop=reply.get("shop"),
                            seconds=reply.get("seconds_left"),
                            rv=s.get("roster_verified"),
                            fv=s.get("field_verified"),
                            absent=s.get("absent_bench"),
                            hold=reply.get("hold"),
                            kind=job.get("kind"),
                            name=job.get("name"),
                            src=job.get("src"),
                            dst=job.get("dst"),
                            reason=job.get("reason"),
                            error=reply.get("error"),
                        )
                        q["replay"].append(brief)
                        if job.get("kind") in (
                            "roll",
                            "level",
                            "buy",
                            "move",
                            "sell",
                            "equip",
                        ):
                            q["first"] = brief
                            break
                    assert not device.send.called
                finally:
                    p.close()
            last = (q["replay"] or [{}])[-1]
            print(
                i,
                q["stage"],
                q["old"],
                last.get("t"),
                last.get("kind"),
                last.get("name"),
                last.get("rv"),
                last.get("absent"),
                last.get("hold"),
                flush=True,
            )
            results[i] = q
            (OUT / (tag + ".json")).write_text(
                json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
            )
    finally:
        cap.release()


if __name__ == "__main__":
    test(sys.argv[1] if len(sys.argv) > 1 else "replay", [int(x) for x in sys.argv[2:]])
