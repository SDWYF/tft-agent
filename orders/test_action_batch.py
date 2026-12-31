"""Reproducible single-submission and concurrent planning checks."""

from copy import deepcopy
from unittest import TestCase
from threading import Event
from .action_batch import compile_batch
from .bench_rolling import setup, SelectingPort
from .duplex import DuplexSession
from .duplex_lab import obs, unit
from .duplex_executor import ReplayPort
from .rolling_plan import transition
from .stream import Resident


class Batches(TestCase):
    def setUp(self):
        w, self.request = setup()
        self.s = obs(w, {"move", "buy", "sell"})
        self.port = ReplayPort()
        self.session = DuplexSession(port=self.port)
        self.addCleanup(self.session.close)

    def push(self, s, t, b=None):
        return self.session.tick(s, observed_ms=t, batch=b)

    def test_single_order_six_deliveries(self):
        s = self.s
        q = self.push(s, 1, self.request)
        for i in range(6):
            self.assertEqual(len(self.port.records), i + 1)
            j = self.port.records[-1]["head"]
            self.assertEqual(j["batch_step"], i)
            s = transition(s, j)
            first = self.push(s, 100 + 200 * i)
            self.assertEqual(first["batch"]["confirmed"], i)
            self.assertEqual(len(self.port.records), i + 1)
            q = self.push(s, 200 + 200 * i)
            self.assertEqual(q["batch"]["confirmed"], i + 1)
            if i < 5:
                self.assertEqual(
                    [e["status"] for e in q["execution"]["events"]][:2],
                    ["confirmed", "accepted"],
                )
        self.assertEqual(q["batch"]["status"], "done")
        self.push(s, 1400, self.request)
        self.assertEqual(len(self.port.records), 6)

    def test_invalid_late_purchase_cannot_trigger_sale(self):
        x = deepcopy(self.request)
        x["steps"][3]["slot"] = 4
        self.assertEqual(self.push(self.s, 10, x)["batch"]["status"], "cancelled")
        self.assertFalse(self.port.records)

    def test_independent_shop_purchases_no_roster_roundtrip(self):
        q = dict(id="buys", steps=[self.request["steps"][i] for i in (1, 3, 4)])
        s = dict(self.s, roster_verified=False, bench_clear_slots=3)
        self.push(s, 10, q)
        for i in range(3):
            self.assertEqual(len(self.port.records), i + 1)
            s = transition(s, self.port.records[-1]["head"])
            self.assertEqual(s["bench_clear_slots"], 2 - i)
            self.push(s, 110 + 200 * i)
            r = self.push(s, 210 + 200 * i)
        self.assertEqual(r["batch"]["status"], "done")
        self.assertEqual(self.s["roster"], s["roster"])

    def test_shop_only_vacancy_mismatch_halts_remaining_buys(self):
        s = dict(self.s, roster_verified=False, bench_clear_slots=2)
        with self.assertRaises(ValueError):
            compile_batch(s, self.request)
        q = dict(id="buys", steps=[self.request["steps"][i] for i in (1, 3)])
        self.push(s, 10, q)
        s = transition(s, self.port.records[-1]["head"])
        s["bench_clear_slots"] = 0
        for t in [110, 210, 310]:
            r = self.push(s, t)
        self.assertEqual(r["batch"]["status"], "cancelled")
        self.assertEqual(len(self.port.records), 1)

    def test_different_shop_stops_tail(self):
        self.push(self.s, 10, self.request)
        s = transition(self.s, self.port.records[-1]["head"])
        s["shop"][3] = "凯南"
        self.push(s, 110)
        q = self.push(s, 210)
        self.assertEqual(q["batch"]["status"], "cancelled")
        self.assertEqual(len(self.port.records), 1)

    def test_late_or_unknown_roster_stops_auto_move(self):
        order = dict(id="m", steps=self.request["steps"][1:3])
        self.push(self.s, 5, order)
        s = transition(self.s, self.port.records[0]["head"])
        s["roster"]["b6"] = s["roster"].pop("b2")
        self.push(s, 105)
        self.push(s, 205)
        r = self.push(s, 305)
        self.assertEqual(r["batch"]["status"], "cancelled")
        self.assertEqual(len(self.port.records), 1)

    def test_abort_on_pause_and_change_of_round(self):
        for key in (dict(paused=True), dict(stage="2-3"), dict(own_board=False)):
            with DuplexSession(port=ReplayPort()) as d:
                d.tick(self.s, observed_ms=50, batch=self.request)
                r = d.tick(dict(self.s, **key), observed_ms=150)
                self.assertEqual(r["batch"]["status"], "cancelled")
                self.assertEqual(len(d.executor.port.records), 1)

    def test_sell_protects_unknown_equipment_and_pairs(self):
        for extras in (dict(gear=None), dict(stars=2), dict(gear=["锁子甲"])):
            s = deepcopy(self.s)
            s["roster"]["b1"].update(extras)
            with self.assertRaises(ValueError):
                compile_batch(s, self.request)
        for name in ("奥拉夫", "佐伊"):
            s = deepcopy(self.s)
            s["roster"]["b3"] = unit(name)
            s["roster"]["b4"] = unit(name)
            with self.assertRaises(ValueError):
                compile_batch(s, self.request)
        for change in (
            dict(reserve=26),
            dict(seconds_left=1),
            dict(bench_clear_slots=0),
        ):
            with self.assertRaises(ValueError):
                compile_batch(dict(self.s, **change), self.request)

    def test_swap_and_bench(self):
        s = deepcopy(self.s)
        s["roster"]["r4c1"] = unit("艾克")
        plan = compile_batch(
            s,
            dict(
                id="x",
                steps=[
                    dict(
                        kind="move", src="r4c1", dst="b1", name="艾克", other="奥拉夫"
                    ),
                    dict(kind="move", src="r1c2", dst="b2", name="安妮"),
                ],
            ),
        )
        for _, j in plan:
            s = transition(s, j)
        self.assertEqual(s["roster"]["b1"]["name"], "艾克")
        self.assertEqual(s["roster"]["b2"]["name"], "安妮")

    def test_plan_ahead_while_device_is_still_blocked(self):
        started, go = Event(), Event()

        class Held:
            def send(self, p, guard):
                started.set()
                go.wait(1.5)
                return guard()

        with DuplexSession(port=Held()) as d:
            try:
                d.tick(self.s, batch=self.request, shared_clock=True)
                self.assertTrue(started.wait(0.5))
                d.planner.future.result(timeout=1)
                self.assertTrue(d.executor.snapshot()["busy"])
                follow = d.planner.snapshot()["follow"]
                self.assertEqual(
                    [(j["kind"], j["name"]) for j in follow],
                    [("buy", "佐伊"), ("move", "佐伊"), ("buy", "安妮")],
                )
                projected = transition(self.s, d.executor._flight.job)
                before = deepcopy(projected)
                d.tick(projected, shared_clock=True)
                self.assertGreater(d.lane.flow.counts["precomputed"], 0)
                self.assertEqual(before, projected)
            finally:
                go.set()

    def test_wrong_selection_or_sale_price_never_finishes_sale(self):
        for change in (
            dict(selected_cell="b2"),
            dict(sale_price=8),
            dict(sale_price=None),
            dict(gold=0),
            dict(stage="2-3"),
        ):
            with self.subTest(change=change):
                world, plan = setup()
                picked = Event()

                class Signal(SelectingPort):
                    def pick(self, packet, guard):
                        result = super().pick(packet, guard)
                        picked.set()
                        return result

                port = Signal(world, {"buy", "sell", "move"})
                with DuplexSession(port=port) as d:
                    d.tick(port.observe(), batch=plan, shared_clock=True)
                    self.assertTrue(picked.wait(1))
                    bad = dict(port.observe(), **change)
                    d.tick(bad, shared_clock=True)
                    d.executor._pool.submit(lambda: None).result(timeout=2)
                    q = d.tick(port.observe(), shared_clock=True)
                    self.assertEqual(q["batch"]["status"], "cancelled")
                    self.assertFalse(port.audit)

    def test_local_port_budget_is_independent_of_operator_pace(self):
        w, plan = setup()
        port = SelectingPort(w, {"buy", "move", "sell"})
        with DuplexSession(port=port) as d:
            s = port.observe()
            s.pop("step_ms")
            q = d.tick(s, batch=plan, shared_clock=True)
            self.assertEqual(q["batch"]["status"], "waiting")
            self.assertEqual(q["execution"]["device_step_ms"], 1100)
            d.executor._device_gaps.extend([252, 260, 271, 302])
            self.assertEqual(d.executor.snapshot()["device_step_ms"], 450)
            d.executor._device_gaps.extend([1000, 1040, 1100, 1300])
            self.assertEqual(d.executor.snapshot()["device_step_ms"], 1300)

    def test_read_only_default_and_resident(self):
        with DuplexSession() as d:
            with self.assertRaises(ValueError):
                d.tick(self.s, observed_ms=1, batch=self.request)
        r = Resident()
        self.addCleanup(r.close)
        result = r.request(
            dict(
                cmd="flow_duplex",
                game_id="a",
                state=self.s,
                batch=self.request,
                pts_ms=1,
            )
        )
        self.assertEqual(result["batch"]["total"], 6)
        self.assertTrue(result["execution"]["simulated"])
        self.assertEqual(result["execution"]["counts"]["sent"], 1)
