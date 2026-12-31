"""Local scheduler tests, no windows, mouse or keyboard."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import Event
from unittest import TestCase
from unittest.mock import patch
from .sequence_director import check_goal, choose, RollingDirector, forecast
from .trial_sequence_check import initial_case
from .action_batch import compile_batch
from .duplex import DuplexSession
from .duplex_executor import ReplayPort
from .rolling_plan import transition


class Continuous(TestCase):
    def setUp(self):
        _, self.s, _ = initial_case()
        self.s.update(seconds_left=60, step_ms=950)
        self.pool = ThreadPoolExecutor(1)
        self.addCleanup(self.pool.shutdown)
        self.d = DuplexSession(port=ReplayPort())
        self.addCleanup(self.d.close)
        self.msg = []
        self.goal = dict(exercise="mixed", max_steps=18)
        self.director = RollingDirector(
            self.goal, "abc", lambda k, **v: self.msg.append((k, v)), self.pool
        )

    def request(self):
        steps = choose(self.s, self.goal, "abc", [], 6)
        self.assertEqual(len(steps), 6)
        return dict(id="abc", steps=steps)

    def first(self):
        req = self.request()
        self.d.tick(self.s, batch=req, observed_ms=10)
        self.s = transition(self.s, self.d.executor.port.records[-1]["head"])
        self.d.tick(self.s, observed_ms=110)
        self.d.tick(self.s, observed_ms=210)
        self.assertEqual(self.d.batch.index, 1)
        self.director.start(self.d.batch, self.s)

    def attach(self):
        self.director.future.result(timeout=2)
        self.director.take(self.d.batch)

    def test_rolls_while_in_flight(self):
        self.first()
        for i in range(1, 18):
            if i in (1, 7):
                self.assertEqual(self.d.batch.status, "waiting")
                self.assertEqual(len(self.d.batch.plan), i + 5)
                self.attach()
                self.assertEqual(len(self.d.batch.plan), i + 11)
            j = self.d.executor.port.records[-1]["head"]
            self.assertEqual(j["batch_step"], i)
            self.s = transition(self.s, j)
            self.s["target_points"] = {k: [900, 570] for k in self.s["roster"]}
            self.d.tick(self.s, observed_ms=i * 200 + 110)
            r = self.d.tick(self.s, observed_ms=i * 200 + 210)
            self.director.start(self.d.batch, self.s)
            if i in (5, 11):
                self.assertEqual(
                    [x["status"] for x in r["execution"]["events"]][:2],
                    ["confirmed", "accepted"],
                )
        self.assertEqual(self.d.batch.status, "done")
        self.assertEqual(self.d.batch.index, 18)
        self.assertEqual(
            [x[1]["confirmed"] for x in self.msg if x[0] == "prepared"], [1, 7]
        )

    def test_no_input_while_forecast_is_late_or_cancelled(self):
        gate = Event()

        def delayed(*a):
            gate.wait(1)
            return forecast(*a)

        with patch("orders.sequence_director.forecast", side_effect=delayed):
            self.first()
            try:
                self.director.take(self.d.batch)
                self.assertEqual(len(self.d.batch.plan), 6)
                self.d.tick(dict(self.s, paused=True), observed_ms=310)
            finally:
                gate.set()
            self.attach()
        self.assertEqual(self.d.batch.status, "cancelled")
        self.assertEqual(len(self.d.batch.plan), 6)
        self.assertEqual(len(self.d.executor.port.records), 2)

    def test_update_changes_tail_only(self):
        self.first()
        self.attach()
        prefix = deepcopy(self.d.batch.plan[:6])
        req = dict(
            stage=self.s["stage"],
            batch_id="abc",
            after=6,
            revision=1,
            revise=dict(field={"r4c2": "佐伊"}),
        )
        for override in [
            dict(after=12),
            dict(stage="2-2"),
            dict(batch_id="xyz"),
            dict(revise=dict(sell=["佐伊"])),
        ]:
            self.assertFalse(self.director.revise(self.d.batch, dict(req, **override)))
        self.assertTrue(self.director.revise(self.d.batch, req))
        self.attach()
        self.assertEqual(prefix, self.d.batch.plan[:6])
        self.assertEqual(self.d.batch.plan[6][1]["dst"], "r4c2")
        self.assertFalse(self.director.revise(self.d.batch, req))
        self.d.batch.index = 6
        self.assertFalse(self.director.revise(self.d.batch, dict(req, revision=2)))

    def test_protect_budget_and_no_filler(self):
        before = deepcopy(self.s)
        self.assertFalse(
            choose(self.s, dict(buy=["纳尔"], reserve=self.s["gold"]), "test", [], 6)
        )
        self.assertEqual(self.s, before)
        cmd = choose(self.s, dict(buy=["纳尔"]), "test", [], 6)
        self.assertEqual(len(cmd), 1)
        self.assertEqual(cmd[0]["name"], "纳尔")
        self.assertFalse(choose(dict(self.s, phase="combat"), self.goal, "test", [], 6))

    def test_object_uses_real_vacancy(self):
        s = dict(self.s, trial_objects=["b2"])
        q = dict(id="vac", steps=[dict(kind="buy", slot=2, name="纳尔")])
        plan = compile_batch(s, q)
        self.assertIn("b5", transition(s, plan[0][1])["roster"])
        q["steps"] = [dict(kind="move", src="r4c4", dst="b2", name="佐伊")]
        with self.assertRaises(ValueError):
            compile_batch(s, q)

    def test_bounds(self):
        for arg in (
            dict(max_steps=1000),
            dict(exercise="wrong"),
            dict(buy=["佐伊"], sell=["佐伊"]),
            dict(reserve=-1),
        ):
            with self.assertRaises(ValueError):
                check_goal(arg)

    def test_changed_shop_does_not_execute_old_tail(self):
        self.first()
        self.attach()
        j = self.d.executor.port.records[-1]["head"]
        self.s = transition(self.s, j)
        self.s["shop"][0] = "佐伊"
        self.d.tick(self.s, observed_ms=310)
        self.d.tick(self.s, observed_ms=410)
        self.d.tick(self.s, observed_ms=510)
        self.assertEqual(self.d.batch.status, "cancelled")
        self.assertEqual(len(self.d.executor.port.records), 2)

    def test_parallel_utf8_writers(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        import json
        from . import trial_port
        from .session_paths import BASE

        with (
            TemporaryDirectory(dir=BASE) as path,
            patch.object(trial_port, "D", Path(path)),
        ):

            def task(i):
                trial_port.write_line(
                    "join.jsonl", dict(i=i, text="正在核对弈子和装备" * 45)
                )

            list(self.pool.map(task, range(200)))
            values = [
                json.loads(row)
                for row in (Path(path) / "join.jsonl")
                .read_text(encoding="utf-8")
                .splitlines()
            ]
            self.assertEqual(sorted(r["i"] for r in values), list(range(200)))

    def test_late_revision_cannot_replace_in_flight_group(self):
        self.first()
        self.attach()
        before = deepcopy(self.d.batch.plan)
        msg = dict(
            stage=self.s["stage"],
            batch_id="abc",
            after=6,
            revision=1,
            revise=dict(field={"r4c3": "佐伊"}),
        )
        self.assertTrue(self.director.revise(self.d.batch, msg))
        self.d.batch.index = 6
        self.attach()
        self.assertEqual(before, self.d.batch.plan)
        self.assertEqual(self.msg[-1][0], "discarded")
