"""Run the ordinary Python entry point with a closed recording and no live device.
Window/input bindings, shared capture, local mutex and session files are test doubles.
No client, queue, live HWND or live session is used.
"""

from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import runpy
import sys
import time
from unittest.mock import Mock, patch
import cv2
from .recordings import open_recording
from . import (
    session_paths as paths,
    trial_window,
    match_movie,
    field_session,
    record_notes,
)
from .trial_status import atomic, read_json

OUT = paths.BASE.parent / "outputs" / "第九局协同修复" / "端口核验"
SOURCE = paths.session_path("normal10")
SAMPLES = (1157.59, 1190.327, 1453.592, 1586.996)


def verify(raw, source, folder, t, settings):
    w = Mock()
    w.h, w.pid = -801, -802
    w.origin, w.size = (0, 0), (2048, 1152)
    w.gui.GetForegroundWindow.return_value = w.h
    w.gui.GetClientRect.return_value = (0, 0, *w.size)
    w.gui.ClientToScreen.return_value = w.origin
    w.gui.WindowFromPoint.return_value = w.h
    w.api.GetCursorPos.side_effect = lambda: w.prev
    w.api.GetAsyncKeyState.return_value = 0
    w.point.side_effect = lambda x, y: setattr(w, "prev", (x, y))
    w.clicks = []
    w.click.side_effect = lambda *a: w.clicks.append(time.perf_counter())
    now = time.perf_counter()
    atomic(folder / "game.json", dict(game=w.pid, hwnd=w.h, closed=False, start=now))
    atomic(
        folder / "one_game.json",
        dict(mode="normal", economy_auto=True, hwnd=w.h, pid=w.pid, until=now + 60,
             background_planner=settings.get("autonomous", False)),
    )
    pause = folder / "pause.flag"
    details = {}

    class Feed:
        def __init__(self):
            self.step = 0

        def pull(self):
            self.step += 1
            return raw, time.perf_counter(), w.h

        def close(self):
            pass

    class Observe(Feed):
        def pull(self):
            if self.step:
                # The ordinary observer samples combat at 200ms. Give each
                # policy update a full observation before advancing the fixture.
                time.sleep(0.215 if settings.get("strategies") else 0.105)
            if self.step == 0:
                pause.touch()
                atomic(
                    folder / "director.json",
                    dict(
                        id="test",
                        time=time.time(),
                        want=settings["want"],
                        floor=settings["floor"],
                        set=dict(roster=source["roster"], **settings["set"]),
                    ),
                )
            if self.step in (1, 2) and settings.get("strategies"):
                requests = settings["strategies"]
                if self.step <= len(requests):
                    from .control_plan import publish

                    publish(folder, requests[self.step - 1])
            if settings.get("autonomous"):
                # Freeze the video at this timestamp until a real model plan is installed.
                state = read_json(folder / "pilot.json")
                if pause.exists() and (state.get("background") or {}).get("version"):
                    pause.unlink()
            elif self.step == 3:
                pause.unlink()
            if (w.clicks or w.api.mouse_event.call_count >= 2
                or self.step >= (95 if settings.get("autonomous") else 9)):
                (folder / "notes.stop").touch()
                return raw, 0, w.h
            return super().pull()

    class Reader(field_session.Reviewer):
        def close(self):
            details.update(
                workers=len(self.lane.flow.threads),
                commander=bool(self.adviser.enabled and self.adviser.checkpoint),
                advice_error=self.adviser.last_error,
            )
            super().close()

    with ExitStack() as st:
        for obj, attr, value in (
            (paths, "D", folder),
            (field_session, "D", folder),
            (record_notes, "D", folder),
            (trial_window, "TrialWindow", lambda: w),
            (match_movie, "Shared", Feed),
            (record_notes, "Shared", Observe),
            (record_notes, "Reviewer", Reader),
        ):
            st.enter_context(patch.object(obj, attr, value))
        api = Mock()
        api.GetLastError.return_value = 0
        st.enter_context(patch.dict(sys.modules, win32event=Mock(), win32api=api))
        runpy.run_module("orders.standard_port", run_name="__main__")
    for name in ("port.fatal", "notes_error.txt"):
        if (folder / name).is_file():
            raise RuntimeError((folder / name).read_text(encoding="utf-8")[-1300:])
    events = [
        json.loads(line)
        for line in (folder / "device.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    accepted = next((e for e in events if e["event"] == "accepted"), {})
    job = accepted.get("job", {})
    pilot = read_json(folder / "pilot.json")
    out = dict(
        t=t,
        **details,
        stage=pilot.get("stage"),
        phase=pilot.get("phase"),
        auto=pilot.get("auto"),
        preflight=read_json(folder / "preflight.json"),
        market=pilot.get("market_decision"),
        strategy=pilot.get("control"),
        background=pilot.get("background"),
        planning=[e for e in events if e["event"].startswith("background_")],
        revision=pilot.get("frame_revision"),
        submitted_version=accepted.get("strategy_version"),
        versions_seen=[
            e["goals"]["strategy"]["version"]
            for e in events
            if e["event"] == "directive" and "strategy" in e["goals"]
        ],
        source=accepted.get("source"),
        action=job.get("kind"),
        target=job.get("name"),
        item=job.get("item"),
        follow=job.get("redistribute"),
        press=[e.get("kind") for e in events if e["event"] == "press"],
        failed=[e.get("why") for e in events if e["event"] == "failed"],
        fake_clicks=len(w.clicks),
        mock_mouse_events=w.api.mouse_event.call_count,
    )
    print(
        t,
        out["stage"],
        out["phase"],
        out["action"],
        out["target"],
        out["item"],
        out["press"],
        out["failed"],
        out["commander"],
        flush=True,
    )
    return out


def run():
    game = read_json(SOURCE / "game.json")
    assert game["closed"] and read_json(SOURCE / "one_game.json")["closed"]
    assert "orders.standard_port" not in sys.modules, "请单独运行此离线脚本"
    OUT.mkdir(parents=True, exist_ok=True)
    with (SOURCE / "director.jsonl").open(encoding="utf-8") as fh:
        directives = [json.loads(line) for line in fh]
    cap = open_recording(
        SOURCE / "game.mkv", cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 2]
    )
    rows = []
    settings = dict(want="", floor=0, set={})
    try:
        with (SOURCE / "events.jsonl").open(encoding="utf-8") as fh:
            for line in fh:
                e = json.loads(line)
                t = round(int(e["token"]) / 1000 - game["start"], 3)
                if t not in SAMPLES:
                    continue
                while directives and directives[0]["at"] <= game["start"] + t:
                    c = directives.pop(0)
                    settings.update({k: c[k] for k in ("want", "floor") if k in c})
                    settings["set"].update(
                        {
                            k: v
                            for k, v in c.get("set", {}).items()
                            if k in ("confirmed_route", "augments")
                        }
                    )
                cap.set(cv2.CAP_PROP_POS_FRAMES, round(t * game["fps"]))
                ok, raw = cap.read()
                assert ok
                with TemporaryDirectory(dir=paths.BASE, prefix="bound_check_") as td:
                    rows.append(verify(raw, e, Path(td), t, settings))
                if len(rows) == len(SAMPLES):
                    break
    finally:
        cap.release()
    (OUT / "启动入口核验.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    assert len(rows) == 4
    assert all(
        r["workers"] == 3
        and r["commander"]
        and not r["advice_error"]
        and not r["failed"]
        for r in rows
    )
    assert [r["press"] for r in rows] == [["roll"], ["roll"], ["buy"], ["equip"]]
    assert rows[2]["target"] == "崔斯特"
    assert rows[3]["target"] == "卡莎" and [j["name"] for j in rows[3]["follow"]] == [
        "薇恩",
        "薇恩",
    ]
    assert rows[3]["mock_mouse_events"] == 2


if __name__ == "__main__":
    run()
