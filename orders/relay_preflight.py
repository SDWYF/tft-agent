"""Offline pre-match smoke test of the ordinary port. No game or desktop API."""

from contextlib import ExitStack
from copy import deepcopy
from pathlib import Path
import json
import time
import threading
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
import numpy as np
from . import standard_port as sp
from .duplex import DuplexSession
from .engine import UNITS, BENCH
from .session_paths import BASE
from .test_postgame07 import snapshot, piece

OUT = BASE.parent / "outputs" / "赛前协同验收"
clock = time.perf_counter


class VirtualDevice(sp.Device):
    """Run Device.send unchanged, with a fake window, input API and image evidence."""

    def __init__(self, feedback_delay=0.12):
        self.feedback_delay = feedback_delay
        self.stream = Mock()
        self.w = w = Mock()
        w.h, w.size, w.origin = 1, (2048, 1152), (0, 0)
        w.gui.GetClientRect.return_value = (0, 0, 2048, 1152)
        w.gui.ClientToScreen.return_value = w.origin
        w.gui.GetForegroundWindow.return_value = w.h
        w.gui.WindowFromPoint.return_value = w.h
        w.api.GetCursorPos.side_effect = lambda: w.prev
        w.api.GetAsyncKeyState.return_value = 0
        w.point.side_effect = lambda x, y: setattr(w, "prev", (x, y))
        w.clicks = []

        def click(*args):
            w.clicks.append(clock())
            time.sleep(0.095)

        w.click.side_effect = click
        self.frame = np.random.default_rng(31).integers(
            15, 210, (1152, 2048, 3), dtype=np.uint8
        )
        self.sent = []
        self.source = None

    def ensure(self):
        pass

    def live(self):
        return self.frame

    def send(self, j, s, ticket):
        self.sent.append((clock(), j))
        self.source = j.get("src")
        super().send(j, s, ticket)
        time.sleep(self.feedback_delay if j["kind"] != "equip" else 0.055)
        return clock()


def layout(roster):
    return {
        k: (round(sp.GRID[k][0] * 852 / 2048), round((sp.GRID[k][1] - 59) / 2.4))
        for k in roster
    }


def case(name):
    s = snapshot()
    s.update(
        set="S19",
        phase="prepare",
        geometry_verified=True,
        shop=["凯隐", "韦鲁斯", "卡蜜尔", "俄洛伊", "佛耶戈"],
        plan=dict(core=["阿萝拉", "金克丝", "希瓦娜", "安妮"]),
        seconds_left=26,
        round="3-2",
    )
    if name == "fund":
        s.update(gold=2, shop=["金克丝", "韦鲁斯", "卡蜜尔", "俄洛伊", "佛耶戈"])
        s["roster"]["b3"] = piece("拉克丝")
        s["roster"]["b7"] = piece("卡蜜尔")
        s["roster"]["b4"] = piece("盖伦")
    if name == "switch":
        s.update(level=5, stage="4-5", xp=2, gold=0)
        s["roster"] = dict(
            r1c3=piece("伊莉丝"),
            r1c4=piece("安妮"),
            r1c5=piece("贝蕾亚"),
            r4c2=piece("芸阿娜"),
            r4c6=piece("纳尔"),
            b2=piece("金克丝", 2),
        )
    if name == "strip":
        s.update(level=4, stage="4-5", gold=0, items=["装备拆卸器"])
        s["roster"] = dict(
            r1c4=piece("加里奥", 2),
            r4c1=piece("金克丝", 2),
            r4c4=piece("阿萝拉", 2),
            r4c6=piece("纳尔", 1, "狂徒铠甲", "鬼索的狂暴之刃", "朔极之矛"),
        )
    if name == "search":
        s.update(level=8, stage="5-5", health=9, gold=26, xp=18, xp_needed=68)
        s["roster"] = dict(
            r1c2=piece("希瓦娜", 2),
            r1c3=piece("伊莉丝", 2),
            r1c4=piece("加里奥", 2),
            r1c5=piece("安妮", 2),
            r1c6=piece("贝蕾亚", 2),
            r4c3=piece("金克丝"),
            r4c5=piece("阿萝拉", 2),
            r4c7=piece("芸阿娜", 2),
        )
    return s


def apply(s, j, world):
    k = j["kind"]
    if k == "level":
        cost = 4 * j["xp_clicks"]
        s["gold"] -= cost
        s["xp"] += cost
        if s["xp"] >= s["xp_needed"]:
            s["xp"] -= s["xp_needed"]
            s["level"] += 1
            s["xp_needed"] = 36
    elif k == "move":
        world[j["dst"]] = world.pop(j["src"])
    elif k == "sell":
        s["gold"] += UNITS[world.pop(j["src"])["name"]]["cost"]
    elif k == "buy":
        s["gold"] -= UNITS[j["name"]]["cost"]
        s["shop"][j["slot"] - 1] = "-"
        world[next(b for b in BENCH if b not in world)] = piece(j["name"])
    elif k == "roll":
        s["gold"] -= 2
        s["shop"] = s["shop"][1:] + s["shop"][:1]
        if s["gold"] == 4:
            s["shop"][0] = "金克丝"
    elif k == "equip":
        worn = world[j["pos"]]["gear"]
        if j["item"] == "装备拆卸器":
            s["items"] += worn[::-1]
            worn.clear()
        else:
            s["items"].remove(j["item"])
            worn.append(j["item"])
            s["items"].reverse()
    else:
        raise AssertionError(k)


def simulation(*, single_board=False, perturb=None):
    device = VirtualDevice(0.55 if single_board else 0.12)
    log = []
    name = None

    def capture(event, **kw):
        if event in ("confirmed", "failed", "unresolved"):
            log.append(dict(at=round(clock() - start, 3), case=name, **kw))

    with TemporaryDirectory(dir=BASE) as td, ExitStack() as st:
        for attr, value in (
            ("D", Path(td)),
            ("emit", capture),
            ("selection", lambda f: True),
            ("selected_square", lambda f, loc: device.source),
            ("inventory", lambda f: s["items"]),
            ("icon_name", lambda f, loc, roster, pos: list(world[pos]["gear"])),
            ("TrialWindow", Mock(side_effect=AssertionError("offline"))),
        ):
            st.enter_context(patch.object(sp, attr, value))
        st.enter_context(
            patch("orders.board_vision.detect", lambda f: (layout(world), []))
        )
        st.enter_context(
            patch("orders.hud_2400.read", lambda f: dict(level=s["level"]))
        )
        # The synthetic frame has no round strip. Provide the simulated HUD
        # stage just like the simulated XP above. Real strips and stale shops
        # are tested separately on recorded frames through Device.send.
        st.enter_context(patch("orders.match_hud.read_round", lambda f: s["stage"]))
        with DuplexSession() as d:
            p = sp.StandardPort(device)
            st.callback(p.close)
            p.enabled = sp.enabled_for_match(dict(mode="normal", economy_auto=True))
            p.enabled.discard("loot")
            p.wanted = ["金克丝"]
            p.floor = 0
            p.stable = 0
            start = clock()
            # A concurrent ten-second advisory call delivers no jobs.
            sleeping = threading.Event()

            def think():
                time.sleep(10)
                sleeping.set()

            slow = threading.Thread(target=think, daemon=True)
            slow.start()
            trace = []
            frames = 0
            interruptions = []
            while True:
                t = clock() - start
                if t >= 10 and not p.pending:
                    break
                if t > 12:
                    raise RuntimeError("pending feedback timed out")
                current = next(
                    (
                        n
                        for end, n in [
                            (1.65, "level"),
                            (3.10, "fund"),
                            (4.55, "switch"),
                            (7.75, "strip"),
                            (12, "search"),
                        ]
                        if t < end
                    ),
                    "search",
                )
                if single_board:
                    current = "search"
                if (
                    (not trace or current != name)
                    and not p.pending
                    and not p.promoting
                    and not p.distribution.pending
                ):
                    name = current
                    s = case(name)
                    # Independent offline fixtures, including two different boards
                    # with the same round label. Invalidate the previous board.
                    p.stage = None
                    p.deploy_next = None
                    p.stable = 0
                    p.last = {}
                    d.director = type(d.director)()
                    world = deepcopy(s["roster"])
                    trace.append(dict(case=name, at=round(t, 3)))
                if (
                    p.pending
                    and p.pending["future"].done()
                    and not p.pending.get("virtual")
                ):
                    p.pending["future"].result()
                    apply(s, p.pending["job"], world)
                    p.pending["virtual"] = True
                s.update(
                    seconds_left=25 - t,
                    bench_clear_slots=9 - len(set(world) & set(BENCH)),
                )
                ts = clock()
                if perturb:
                    # One-frame overrides never mutate the simulated inventory or persist to the next frame.
                    s = dict(s)
                    for field in (
                        "stale",
                        "paused",
                        "user_takeover",
                        "choice",
                        "offers",
                        "occluded",
                    ):
                        s.pop(field, None)
                    s.update(phase="prepare", own_board=True)
                    label, change, delay = perturb(t)
                    device.feedback_delay = delay
                    s.update(change)
                p.reconcile(s, dict(loc=layout(world)), device.frame, ts)
                lineup = d.intent(s)
                view = d.tick(
                    s, observed_ms=ts * 1000, shared_clock=True, lineup=lineup
                )
                if view.get("error") or view.get("errors"):
                    raise ValueError((view.get("error"), view.get("errors")))
                if not sleeping.is_set() and clock() - start < 10:
                    serial = p.serial
                    p.submit(s, view)
                    if perturb:
                        interruptions.append(
                            dict(
                                t=round(t, 3),
                                state=label,
                                emitted=p.serial != serial,
                                pending=bool(p.pending),
                            )
                        )
                frames += 1
                time.sleep(0.05)
            slow.join()
            calls = [
                dict(
                    t=round(t - start, 3),
                    **{
                        k: v
                        for k, v in j.items()
                        if k
                        in ("kind", "src", "dst", "name", "item", "pos", "xp_clicks")
                    },
                )
                for t, j in device.sent
            ]
            stamps = [r["t"] for r in calls if r["t"] < 10]
            return dict(
                single_board=single_board,
                interruptions=interruptions,
                feedback_delay=device.feedback_delay,
                frames=frames,
                while_busy=p.busy_read,
                scenarios=trace,
                calls=calls,
                receipts=log,
                max_gap=round(max(np.diff([0] + stamps + [10])), 3),
                count=len(stamps),
                done=round(clock() - start, 3),
            )


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    result = simulation()
    (OUT / "主控停顿十秒.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(result["count"], result["max_gap"], result["while_busy"])
    for j in result["calls"]:
        print(*j.values())
    print([r["why"] for r in result["receipts"]])
