"""Wall-clock stalled-controller acceptance, disconnected normal execution port.

Run only as a standalone process: python -B -X utf8 -m orders.verify_rolling30
All frames, clicks and game feedback are synthetic. No game or desktop capture.
"""

from collections import Counter
from contextlib import ExitStack
from copy import deepcopy
import json
from pathlib import Path
import random
from tempfile import TemporaryDirectory
import threading
import time
from unittest.mock import Mock, patch

import cv2
import numpy as np
from . import standard_port as sp
from .duplex import DuplexSession
from .engine import BENCH, UNITS
from .relay_preflight import BASE, VirtualDevice, apply, case, layout

OUT = BASE.parent / "outputs" / "滚动主控验收"
TARGET = "金克丝"
FLOOR = 10
CLOCK = time.perf_counter
DELAY = 0.65


def policy():
    return dict(
        version=1,
        until_stage="5-7",
        ttl_s=55,
        floor=FLOOR,
        allow_level=False,
        shop=dict(
            must_buy=[TARGET],
            optional_buy=[],
            target_stars={TARGET: 2},
            roll_level=8,
            roll_limit=50,
        ),
    )


class Shop:
    """Only this fixture knows future cards. Settle one completed gesture at a time."""

    def __init__(self, money, hits):
        self.state = case("search")
        self.state["gold"] = money
        self.state["round"] = self.state["stage"]
        self.world = deepcopy(self.state["roster"])
        self.hits = hits
        self.deals = 0
        self.random = random.Random(903)
        self.buys = []
        self.pool = self.state["shop"] + [
            "纳尔",
            "安妮",
            "莉莉娅",
            "盖伦",
            "瑟提",
            "安妮",
        ]

    def render(self, device):
        # Distinct tile fingerprints allow real pre-click freshness checks.
        # These geometric placeholders are not OCR accuracy evidence.
        for index, name in enumerate(self.state["shop"]):
            x = 612 + 216 * index
            tile = device.frame[1008:1090, x - 34 : x + 73]
            if name == "-":
                tile[:] = 0
            else:
                rng = np.random.default_rng(1 + sum(map(ord, name)))
                tile[:] = rng.integers(15, 210, tile.shape, dtype=np.uint8)

    def settled(self, job):
        s = self.state
        if job["kind"] == "roll":
            if TARGET in s["shop"]:
                raise AssertionError("刷新跳过目标")
            self.deals += 1
            s["gold"] -= 2
            old = s["shop"]
            while True:
                draw = self.random.sample(self.pool, 5)
                if sum(a != b for a, b in zip(draw, old)) >= 4:
                    break
            if self.deals in self.hits:
                draw[self.random.randrange(5)] = TARGET
            s["shop"] = draw
        elif job["kind"] == "buy":
            slot = job["slot"] - 1
            if s["shop"][slot] != TARGET or job["name"] != TARGET:
                raise AssertionError("模拟商店与购牌指令不符")
            self.buys.append(self.deals)
            # The third copy consumes the duplicate, leaving the field two-star.
            matching = [k for k, v in self.world.items() if v["name"] == TARGET]
            if len(matching) == 2:
                s["shop"][slot] = "-"
                s["gold"] -= UNITS[TARGET]["cost"]
                self.world.pop(next(k for k in matching if k in BENCH))
                self.world[next(k for k in matching if k not in BENCH)]["stars"] = 2
            else:
                apply(s, job, self.world)
        elif job["kind"] == "move":
            apply(s, job, self.world)
        else:
            raise AssertionError(f"不应触发的操作 {job['kind']}")
        if s["gold"] < FLOOR:
            raise AssertionError("突破保留金")


def simulate(*, seconds, money, hits, expected_rolls, delay=DELAY, model=None):
    board = Shop(money, hits)
    device = VirtualDevice(delay)
    board.render(device)
    events = []
    activity = Counter()
    stop_reasons = Counter()
    started = threading.Event()
    finished = threading.Event()
    timing = {}
    errors = []

    def capture(event, **kw):
        row = {k: kw[k] for k in ("ticket", "source", "why", "gold", "kind") if k in kw}
        if event.startswith("background_"):
            row.update(kw)
        if event == "accepted":
            row.update(
                kind=kw["job"]["kind"],
                name=kw["job"].get("name"),
                slot=kw["job"].get("slot"),
            )
        if event == "press":
            row["time"] = round(kw["ts"] - timing["issued"], 5)
        else:
            row["time"] = round(CLOCK() - timing["issued"], 5)
        events.append(dict(event=event, **row))

    with TemporaryDirectory(dir=BASE, prefix="rolling30_") as td, ExitStack() as stack:
        for name, v in (
            ("D", Path(td)),
            ("TrialWindow", Mock(side_effect=AssertionError("禁止连接真实窗口"))),
            ("Shared", Mock(side_effect=AssertionError("禁止连接实时帧"))),
            ("emit", capture),
            ("selection", lambda f: True),
            ("selected_square", lambda f, loc: device.source),
        ):
            stack.enter_context(patch.object(sp, name, v))
        stack.enter_context(
            patch("orders.match_hud.read_round", lambda f: board.state["stage"])
        )
        engine = stack.enter_context(DuplexSession())
        port = sp.StandardPort(device)
        stack.callback(port.close)
        port.enabled = sp.enabled_for_match(dict(mode="normal", economy_auto=True))

        requests = stack.enter_context(
            patch.object(port, "request", wraps=port.request)
        )

        def controller():
            try:
                timing["issued"] = CLOCK()
                port.request(dict(id="policy-1", time=time.time(), strategy=policy()))
                timing["start"] = CLOCK()
                started.set()
                time.sleep(seconds)
                timing["end"] = CLOCK()
            except Exception as ex:
                errors.append(repr(ex))
                started.set()
            finally:
                finished.set()

        if model is None:
            thread = threading.Thread(
                target=controller, name="offline-controller", daemon=True
            )
            thread.start()
            if not started.wait(2) or errors:
                raise RuntimeError(errors or "主控未提交策略")
        else:
            # Initial planning is a real model call on a combat observation.
            # Only the second inference is artificially delayed, during play.
            class SlowSecond:
                calls = 0

                def __call__(self, brief):
                    self.calls += 1
                    if self.calls == 2:
                        timing["pause"] = CLOCK()
                        try:
                            time.sleep(seconds)
                        finally:
                            timing["end"] = CLOCK()
                            finished.set()
                    return model(brief)

            timing["issued"] = CLOCK()
            port.enable_background(SlowSecond())
            initial = dict(board.state, phase="combat")
            port.plan_ahead(initial, engine.intent(initial))
            while port.strategy.version == 0:
                port.background.poll(port, initial)
                if port.background.error or CLOCK() - timing["issued"] > 40:
                    raise RuntimeError(port.background.status())
                time.sleep(0.02)
            timing["start"] = CLOCK()
        first_idle = None
        stall_start = None
        last_report = 0
        ledger = deepcopy(board.world)
        # Synthetic non-unit recognition: the noise frame has no readable refresh price.
        stack.enter_context(patch.object(sp.mr, "refresh", return_value=2))
        while True:
            now = CLOCK()
            elapsed = now - timing["start"]
            if elapsed > 49:
                raise TimeoutError("场景超时")
            pending = port.pending
            if pending and pending["future"].done() and not pending.get("virtual"):
                pending["future"].result()
                board.settled(pending["job"])
                board.render(device)
                pending["virtual"] = True
            # The vision side sees only occupied positions, cash and this draw.
            # Never inject the simulated merge into the port's own roster ledger.
            frame = dict(
                board.state,
                roster=ledger,
                shop=list(board.state["shop"]),
                seconds_left=round(54 - elapsed, 3),
                bench_clear_slots=9 - len(set(board.world) & set(BENCH)),
            )
            port.reconcile(frame, dict(loc=layout(board.world)), device.frame, now)
            ledger = frame["roster"]
            lineup = engine.intent(frame)
            view = engine.tick(
                frame, observed_ms=now * 1000, shared_clock=True, lineup=lineup
            )
            if view.get("error") or view.get("errors"):
                raise ValueError((view.get("error"), view.get("errors")))
            port.submit(frame, view)
            if model is not None:
                port.plan_ahead(frame, lineup)
            activity["frames"] += 1
            if not finished.is_set() and (model is None or "pause" in timing):
                activity["frames_during_delay"] += 1
            if port.pending:
                activity["in_flight_or_receipt"] += 1
                stall_start = None
                first_idle = None
            else:
                remaining = board.deals < expected_rolls or len(board.buys) < len(hits)
                block = port.market_decision.get("block") or "无提案"
                if remaining:
                    stall_start = now if stall_start is None else stall_start
                    if now - stall_start > 2.2:
                        raise AssertionError(
                            (
                                block,
                                port.strategy.status(),
                                board.deals,
                                board.buys,
                                frame.get("ops"),
                            )
                        )
                else:
                    first_idle = now if first_idle is None else first_idle
                    stop_reasons[block] += 1
                    if finished.is_set() and now - first_idle > 1:
                        break
            if elapsed - last_report >= 10:
                print(
                    "模拟已运行",
                    round(elapsed),
                    "秒，已刷新",
                    board.deals,
                    "次，已买",
                    len(board.buys),
                    "张",
                    flush=True,
                )
                last_report = elapsed
            time.sleep(0.05)
        if model is None:
            thread.join(1)
        else:
            if not all(
                call.kwargs.get("background") for call in requests.call_args_list
            ):
                raise AssertionError("出现非后台策略")
            activity["autonomous_versions"] = port.background.counts["install"]
        status = port.strategy.status()
        busy = port.busy_read
        activity["terminal_idle_s"] = round(CLOCK() - first_idle, 3)
    start = timing.get("pause", timing["start"]) - timing["issued"]
    end = timing["end"] - timing["issued"]
    clicks = [e for e in events if e["event"] == "press"]
    # A move has two clicks. Use the first click per ticket, as in match telemetry.
    first_click = {}
    for e in clicks:
        first_click.setdefault(e["ticket"], e)
    presses = list(first_click.values())
    during = [e["time"] for e in presses if start <= e["time"] < end]
    accepted = [e for e in events if e["event"] == "accepted"]
    confirmed = [e for e in events if e["event"] == "confirmed"]
    failures = [e for e in events if e["event"] in ("failed", "unresolved")]
    stamps = [e["time"] for e in presses]
    if not stamps:
        raise AssertionError(("未收到动作", status))
    gaps = np.diff(stamps)
    metrics = dict(
        accepted=len(accepted),
        presses=len(presses),
        raw_clicks=len(clicks),
        confirmed=len(confirmed),
        fails=len(failures),
        outcomes=Counter(x["why"] for x in confirmed),
        controller_requests=requests.call_count,
        delay_s=round(end - start, 5),
        during_delay_presses=len(during),
        during_delay_buckets=[
            sum(start + i <= t < start + i + 5 for t in during)
            for i in range(0, int(seconds), 5)
        ],
        during_delay_accepted=sum(start <= e["time"] < end for e in accepted),
        during_delay_confirmed=sum(start <= e["time"] < end for e in confirmed),
        busy_reads=busy,
        **activity,
        first_press_s=stamps[0],
        last_press_s=stamps[-1],
        gap_p50_s=round(float(np.percentile(gaps, 50)), 4) if len(gaps) else None,
        gap_p90_s=round(float(np.percentile(gaps, 90)), 4) if len(gaps) else None,
        gap_max_s=round(float(max(gaps)), 4) if len(gaps) else None,
        max_delay_window_gap_s=round(float(max(np.diff([start, *during, end]))), 4),
        gold=board.state["gold"],
        rolls=board.deals,
        buys_after=board.buys,
        known_stars=max(v["stars"] for v in ledger.values() if v["name"] == TARGET),
    )
    checks = dict(
        **(
            dict(one_request=requests.call_count == 1 and status.get("version") == 1)
            if model is None
            else dict(autonomous=activity["autonomous_versions"] >= 2)
        ),
        wall_clock=end - start >= seconds,
        receipt_identity=bool(accepted)
        and not failures
        and [e["ticket"] for e in accepted]
        == [e["ticket"] for e in presses]
        == [e["ticket"] for e in confirmed],
        spending=board.state["gold"]
        == money - 2 * expected_rolls - UNITS[TARGET]["cost"] * len(hits),
        hits=board.buys == list(hits),
        rolls=board.deals == expected_rolls,
        simultaneous=busy > 0,
        stop=activity["terminal_idle_s"] >= 1,
        target=(metrics["known_stars"] == 2) == (len(hits) == 2),
        continuous=seconds < 30
        or (
            stamps[-1] >= 30
            and metrics["max_delay_window_gap_s"] < 2
            and metrics["gap_max_s"] < 2
        ),
    )
    return dict(
        initial_gold=money,
        feedback_delay_s=delay,
        metrics=metrics,
        checks=checks,
        stopped=stop_reasons,
        policy=policy() if model is None else "本地模型自主生成",
        final_status=status,
        events=events,
    )


def run():
    cv2.setNumThreads(1)
    OUT.mkdir(parents=True, exist_ok=True)
    # First draw consumes exactly the disposable two gold. A second roll would
    # leave insufficient cash to buy the target without breaking the floor.
    budget = simulate(seconds=0.2, money=16, hits=(), expected_rolls=1, delay=0.12)
    long_run = simulate(seconds=30, money=110, hits=(12, 42), expected_rolls=42)
    result = dict(
        scope="仅离线合成局面，模拟主控线程等待和游戏反馈，未调用大模型或真实设备",
        budget=budget,
        rolling=long_run,
    )
    (OUT / "30秒停顿.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    for label, row in (("保留购牌预算", budget), ("主控停顿", long_run)):
        print(label, row["metrics"], row["checks"])
        if not all(row["checks"].values()):
            raise AssertionError(label)


if __name__ == "__main__":
    run()
