"""Virtual-input round trips. Outbound normal06 and the C example are independent recordings."""

from time import perf_counter as clock
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
from threading import Event
from contextlib import ExitStack
import cv2
from vision.hd_frames import capture
from .recordings import open_recording
from . import standard_port as sp
from . import scout_lane as sl
from .scene_audit import save, session_path, OUT
from .standings_feed import StandingsFeed
from .relay_preflight import VirtualDevice


def frames():
    p = open_recording(session_path("normal06") / "game.mkv")
    p.set(0, 393396)
    ok, f = p.read()
    assert ok
    p.release()
    v = capture("C")
    arr = []
    for t in (2119, 2127, 2127.15):
        v.set(0, t * 1000)
        ok, g = v.read()
        assert ok
        arr.append(g)
    v.release()
    return cv2.resize(f, (2560, 1440)), arr


def exercise(home, away, mode):
    with ExitStack() as ctx:
        folder = Path(ctx.enter_context(TemporaryDirectory(dir=OUT)))
        device = VirtualDevice(0)
        sent = []
        ctx.enter_context(patch.object(sp, "D", folder))
        ctx.enter_context(
            patch.object(sp, "emit", lambda event, **kw: sent.append(kw.get("xy")))
        )
        ctx.enter_context(
            patch.object(
                sp, "TrialWindow", side_effect=AssertionError("desktop forbidden")
            )
        )
        port = sp.StandardPort(device)
        ctx.callback(port.close)
        port.enabled = {"scout"}
        port.stable = 10
        port.planning_busy = False
        lane = sl.ScoutLane(folder)
        ctx.callback(lane.close)
        gate = Event()
        analyze = sl.analyze

        def slow(*a):
            gate.wait(timeout=3)
            return analyze(*a)

        ctx.enter_context(patch.object(sl, "analyze", slow))
        ctx.callback(gate.set)
        feed = StandingsFeed()
        sl.read_round(cv2.resize(home, (2048, 1152)))
        sp.selection(cv2.resize(home, (2048, 1152)))
        start = clock()
        for i in range(6):
            t = start - 1.25 + 0.25 * i
            b = feed.observe(
                home, t * 1000, own_board=True, target_traits={"K/DA": 7}, core=["阿狸"]
            )
            port.last = dict(
                b,
                stage="2-3",
                mode="normal",
                phase="prepare",
                roster_verified=True,
                own_board=True,
                geometry_verified=True,
                seconds_left=21,
                pts=t,
                loc=sl.detect(sl.layout(home))[0],
            )
            device.frame = cv2.resize(home, (2048, 1152), interpolation=cv2.INTER_AREA)
            lane.offer(port, feed, home, t, t)
        assert lane.active
        lane.motion.result(timeout=2)
        if mode != "different_opponent":
            # Join two disjoint clips by substituting only the expected identity and row.
            # C2119 is an independent pre-view reading, not the target image.
            lane.rank = 3
            lane.ref = sl.identity(sl.strip(away[0]), 2, 3, False)
        device.frame = cv2.resize(away[1], (2048, 1152), interpolation=cv2.INTER_AREA)
        if mode == "pause":
            assert (
                lane.advance(port, feed, away[1], clock(), paused=True)
                and len(sent) == 1
            )
        assert lane.advance(port, feed, away[1], clock(), urgent=mode == "urgent")
        if mode in ("normal", "delay"):
            assert len(lane.pair) == 1
            assert lane.advance(port, feed, away[2], clock() + 0.1)
        assert lane.motion
        lane.motion.result(timeout=2)
        done = clock()
        if mode == "delay":
            black = home * 0
            assert lane.advance(port, feed, black, done + 2.4)
            assert lane.halt
            done += 2.5
        assert lane.advance(port, feed, home, done + 0.15)
        assert not lane.advance(port, feed, home, done + 0.26)
        assert len(sent) == 2 and not lane.active
        analyzing = bool(lane.pending and not lane.pending.done())
        assert analyzing == (mode in ("normal", "delay"))
        gate.set()
        if lane.pending:
            lane.pending.result(timeout=2)
        lane.poll(feed, done + 0.30)
        feed.observe(
            home,
            (done + 0.42) * 1000,
            own_board=True,
            target_traits={"K/DA": 7},
            core=["阿狸"],
        )
        feed.observe(
            home,
            (done + 0.57) * 1000,
            own_board=True,
            target_traits={"K/DA": 7},
            core=["阿狸"],
        )
        rival = feed.competition.get("rivals") or []
        assert bool(rival) == analyzing
        if rival:
            assert (
                rival[0]["traits"].get("K/DA") == 6
                and rival[0]["confirmed_copies"] is None
            )
        feed.observe(home, (done + 92) * 1000, own_board=True)
        feed.observe(home, (done + 92.2) * 1000, own_board=True)
        assert not feed.competition.get("rivals")
        return dict(
            mode=mode,
            clicks=sent,
            background_at_home=analyzing,
            halt_new_trips=lane.halt,
            expired=True,
            simulated_rivals=rival,
            returned=True,
        )


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    cv2.setNumThreads(2)
    f, a = frames()
    results = [
        exercise(f, a, m)
        for m in ("normal", "different_opponent", "urgent", "pause", "delay")
    ]
    save("侦察虚拟往返.json", results)
    print([(r["mode"], r["clicks"], r["background_at_home"]) for r in results])
