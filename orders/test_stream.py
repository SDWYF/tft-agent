"""Whole-loop tests. Fixtures, offline projections and bounded decode only."""

from threading import Barrier, Event
from time import sleep
from unittest import TestCase

from vision.frames import DIR, ROOT, load, read

from .bench_stream import incident
from .stream import Resident, FramePump
from .stream_core import Coordinator, Ledger


def example():
    return dict(
        read(ROOT / "orders/examples/auto.json")["state"],
        ready=True,
        remaining_ms=15000,
    )


def shot(i):
    return load(DIR / "practice" / f"trial{i:02d}.jpg")


class Wiring(TestCase):
    def test_cold_load_before_playback_clock(self):
        pump = FramePump(
            ((i, i / 25, i) for i in range(4)),
            Event(),
            speed=1,
            prepare=lambda _: sleep(0.19),
        )
        self.assertEqual([i for i, *_ in pump], [0, 1, 2, 3])
        self.assertEqual(pump.skipped, 0)
        self.assertGreaterEqual(pump.warm_ms, 180)

    def test_paced_source_drops_old_not_last(self):
        feed = FramePump(((i, i / 10000, i) for i in range(60)), Event(), speed=1)
        seen = []
        for idx, *_ in feed:
            seen.append(idx)
            sleep(0.015)
        self.assertEqual(seen[-1], 59)
        self.assertEqual(len(seen) + feed.skipped, 60)
        self.assertGreater(feed.skipped, 0)

    def test_no_drop_in_exact_mode_and_source_failure(self):
        def stream():
            for i in range(20):
                yield i, i / 10, i
            raise ValueError("损坏的素材")

        feed = FramePump(stream(), Event())
        seen = []
        with self.assertRaisesRegex(ValueError, "损坏"):
            for idx, *_ in feed:
                seen.append(idx)
        self.assertEqual(seen, list(range(20)))
        self.assertEqual(feed.skipped, 0)

    def test_planners_are_independent_and_run_concurrently(self):
        gate = Barrier(4, timeout=2)

        def one(copy):
            self.assertEqual(copy["gold"], 42)
            copy["gold"] = 0
            gate.wait()
            return []

        planner = Coordinator({k: one for k in "abcd"})
        self.addCleanup(planner.close)
        state = example()
        step = planner.decide(state, deadline_ms=2500)
        self.assertEqual(step["status"], "hold")
        self.assertEqual(state["gold"], 42)
        self.assertTrue(planner.decide(state)["cache_hit"])
        self.assertFalse(
            planner.decide(dict(state, gold=42, rev=2), deadline_ms=2500)["cache_hit"]
        )

    def test_guard_timeout_and_cancel(self):
        c = Coordinator({"late": lambda s: sleep(0.045) or []})
        self.addCleanup(c.close)
        s = example()
        self.assertEqual(c.decide(s, deadline_ms=1)["status"], "worker_incomplete")
        self.assertEqual(c.decide(dict(s, remaining_ms=10))["status"], "deadline")
        cancel = Event()
        cancel.set()
        self.assertEqual(c.decide(s, cancelled=cancel)["status"], "cancelled")
        for patch in [
            dict(mode="standard"),
            dict(ready=False),
            dict(phase="combat"),
            dict(own_board=False),
            dict(paused=True),
            dict(stale=True),
        ]:
            self.assertEqual(c.decide(dict(s, **patch))["status"], "observe")

    def test_no_double_booking(self):
        step = dict(op="move", src="b2", dst="r1c4", name="凯南")

        def propose(s):
            return [dict(priority=80, reason="占同一格", steps=[step])]

        c = Coordinator({"a": propose, "b": propose})
        self.addCleanup(c.close)
        result = c.decide(example())
        self.assertEqual(len(result["actions"]), 1)
        self.assertEqual(len(result["rejected"]), 1)

    def test_atomic_budget_and_version(self):
        step = dict(op="move", src="b2", dst="r1c4", name="凯南")
        c = Coordinator(
            {
                "moves": lambda s: [
                    dict(
                        priority=91,
                        reason="两步",
                        steps=[step, dict(step, src="r1c4", dst="r1c5")],
                    )
                ]
            }
        )
        self.addCleanup(c.close)
        self.assertFalse(c.decide(dict(example(), remaining_ms=1300))["actions"])
        self.assertEqual(len(c.decide(example())["actions"]), 2)
        step["rev"] = 999
        self.assertFalse(c.decide(example(), cache=False)["actions"])

    def test_projection_and_current_funds(self):
        r = Resident()
        self.addCleanup(r.close)
        inputs = example()
        plan = r.request(dict(cmd="decide", state=inputs))
        self.assertTrue(
            {"lineup", "economy", "gear"} <= set(p["owner"] for p in plan["accepted"])
        )
        self.assertEqual(inputs["gold"], 42)
        self.assertEqual(
            [c["action"]["op"] for c in plan["actions"]], ["buy", "move", "equip"]
        )
        self.assertEqual(plan["actions"][1]["action"]["name"], "凯南")
        self.assertEqual(plan["projection"]["pieces"]["r1c1"]["stars"], 2)
        self.assertEqual(plan["projection"]["pieces"]["r1c1"]["gear"], ["正义之手"])
        predicted = r.request(
            dict(
                cmd="fixed",
                state=inputs,
                actions=[p["action"] for p in plan["actions"]],
            )
        )
        self.assertEqual(predicted["steps"][-1]["prediction"], plan["projection"])
        with self.assertRaises(ValueError):
            r.request(
                dict(
                    cmd="fixed",
                    state=dict(inputs, remaining_ms=500),
                    actions=[x["action"] for x in plan["actions"]],
                )
            )

    def test_economy_counterfactuals(self):
        r = Resident()
        self.addCleanup(r.close)
        evidence = incident(r)
        self.assertEqual(evidence["receipts"], ["confirmed", "wait", "confirmed"])
        self.assertEqual(evidence["result"]["stars"], 2)
        self.assertEqual(evidence["committed"], 2)
        self.assertEqual(
            [[x["op"] for x in case["actions"]] for case in evidence["cases"].values()],
            [["collect"], ["buy"], ["sell", "buy"], []],
        )

    def test_blue_ball_and_not_player(self):
        r = Resident()
        self.addCleanup(r.close)
        for i in (18, 29):
            s = r.process(shot(i))
            self.assertEqual([d["kind"] for d in s["drops"]], ["blue"])
            self.assertEqual(s["ops"][0]["op"], "collect")
        for i in (3, 6, 15, 21, 28):
            self.assertEqual(r.process(shot(i))["drops"], [])

    def test_incremental_receipts(self):
        r = Resident()
        self.addCleanup(r.close)
        row = r.process(shot(6), selected="b1")
        self.assertEqual(r.state["pieces"]["b1"]["name"], "妮蔻")
        cmd = {
            "cmd": "expect",
            "game_id": r.state["game_id"],
            "rev": r.state["rev"],
            "action": row["ops"][0],
        }
        with self.assertRaises(ValueError):
            r.request(dict(cmd, rev=999))
        r.request(cmd)
        self.assertEqual(r.process(shot(6))["receipt"], "wait")
        self.assertFalse(r.process(shot(9))["ops"])
        self.assertIn("b1", r.state["pieces"])
        self.assertEqual(r.process(shot(11))["receipt"], "confirmed")
        r.request(
            dict(cmd, rev=r.state["rev"], action=dict(op="buy", slot=3, name="瑟提"))
        )
        self.assertEqual(r.process(shot(14))["receipt"], "confirmed")
        self.assertEqual(r.process(shot(15))["check"], [])
        self.assertEqual(r.state["pieces"]["r4c4"]["name"], "妮蔻")
        self.assertEqual(r.state["pieces"]["b1"]["name"], "瑟提")
        self.assertEqual(r.ledger.stats["local_checks"], 1)
        r.reset()
        self.assertEqual(r.ledger.commits, 0)
        self.assertEqual(r.process(shot(15))["check"], ["b1", "r4c4"])

    def test_combat_and_reappearance(self):
        s = example()
        loc = {k: (310, 150) for k in s["pieces"]}
        ledger = Ledger()
        ledger.update(dict(s, loc=loc), roster=s["pieces"])
        state, _ = ledger.update(dict(s, phase="combat", ready=False, loc={}))
        self.assertEqual(state["pieces"], s["pieces"])
        nxt, diag = ledger.update(dict(s, round="3-3", loc=loc))
        self.assertFalse(diag["needs_check"])
        self.assertEqual(nxt["pieces"], s["pieces"])
        loc["b2"] = (311, 162)
        _, diag = ledger.update(dict(s, loc=loc))
        self.assertEqual(diag["needs_check"], ["b2"])
