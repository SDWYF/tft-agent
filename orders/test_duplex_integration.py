"""Cross-layer tests. No process, desktop device or current game state."""

from copy import deepcopy
import json
from threading import Event
import unittest
from .duplex import DuplexSession
from .duplex_executor import ReplayPort
from .duplex_lab import initial, obs, exercise, loadout
from .flow_lane import FrameLane
from .round_flow import RoundFlow
from .stream import Resident
from .tempo import _valid_job


class Integrated(unittest.TestCase):
    def test_slow_formation_does_not_delay_market_or_feedback(self):
        entered, release = Event(), Event()

        def slow(s):
            entered.set()
            release.wait(2)
            return dict(formation={"jobs": []})

        def book(s):
            return dict(
                book={},
                shop=[dict(name="安妮", slot=1, cost=2, action="buy")]
                if s["shop"][0] == "安妮"
                else [],
            )

        flow = RoundFlow(jobs={"formation": slow, "market": book}, live_view=True)
        op = DuplexSession(lane=FrameLane(flow, budget_ms=15), port=ReplayPort())
        self.addCleanup(op.close)
        self.addCleanup(release.set)
        s = obs(initial(), {"buy"})
        before = deepcopy(s)
        r = op.tick(s, observed_ms=50)
        self.assertTrue(entered.wait(0.3))
        self.assertIn("formation", r["pending"])
        self.assertTrue(r["pending_review"])
        self.assertFalse(r["timing"]["requires_strategy_reply"])
        self.assertEqual(r["execution"]["counts"].get("sent"), 1)
        self.assertEqual(s, before)
        s["gold"] -= 2
        s["shop"][0] = "-"
        op.tick(s, observed_ms=150)
        r = op.tick(s, observed_ms=250)
        self.assertEqual(r["execution"]["counts"]["confirmed"], 1)
        self.assertIn("formation", r["pending"])
        self.assertFalse(release.is_set())

    def test_one_stream_one_clock(self):
        client = Resident()
        self.addCleanup(client.close)
        req = dict(
            game_id="case", cmd="flow_duplex", state=obs(initial(), {"buy"}), pts_ms=90
        )
        for i in range(3):
            result = client.request(dict(req, pts_ms=90 + i * 100))
        self.assertTrue(result["execution"]["simulated"])
        self.assertEqual(result["execution"]["counts"]["sent"], 1)
        self.assertFalse(client.request(req)["fast"]["head"])
        stat = client.request(dict(cmd="flow_status", game_id="case"))
        self.assertEqual(stat["execution"]["pending"][0]["name"], "安妮")
        json.dumps(stat)
        for change in (dict(cmd="flow_feed"), dict(game_id="other")):
            with self.assertRaises(ValueError):
                client.request(dict(req, **change))
        client.reset()
        self.assertIsNone(client.duplex)
        self.assertIsNone(client.flow)

    def test_same_visible_unit_does_not_consume_a_move(self):
        s = obs(initial(), {"move"})
        s["roster"]["r1c4"] = deepcopy(s["roster"]["r1c2"])
        job = dict(
            kind="move", src="r1c2", dst="r1c4", name="安妮", stars=1, other="安妮"
        )
        self.assertFalse(_valid_job(s, job))
        s["roster"]["r1c4"]["stars"] = 2
        self.assertTrue(_valid_job(s, job))

    def test_causal_commands_without_replies(self):
        r = exercise(initial(), {"buy", "move"})
        self.assertFalse(r["faults"])
        self.assertEqual(r["counts"]["confirmed"], len(r["actions"]))
        self.assertTrue({"move", "buy"} <= {e["action"]["op"] for e in r["actions"]})
        self.assertFalse(
            any(
                e["action"].get("other") == e["action"].get("name")
                for e in r["actions"]
                if e["action"]["op"] == "swap"
            )
        )

    def test_motion_while_observing(self):
        r = exercise(loadout(), {"equip"})
        self.assertFalse(r["faults"])
        self.assertGreater(r["frames_with_busy_port"], 5)
        self.assertEqual(r["counts"]["confirmed"], 2)
        self.assertEqual(r["final"]["pieces"]["r1c3"]["gear"], ["冕卫"])
        self.assertEqual(r["final"]["pieces"]["r4c1"]["gear"], ["最后的轻语"])

    def test_missing_roster_has_no_device_access(self):
        s = obs(initial(), {"buy", "move"})
        s["roster"] = {}
        s.pop("roster_verified")
        with DuplexSession(port=ReplayPort()) as d:
            r = d.tick(s, observed_ms=40)
            self.assertTrue(r["hold"])
            self.assertFalse(r["fast"]["head"])
            self.assertFalse(r["execution"]["pending"])

    def test_icon_is_only_secondary_evidence(self):
        from unittest.mock import patch
        from .gear_evidence import GearEvidence

        watch = GearEvidence()
        before = obs(loadout(), {"equip"})
        after = dict(before, items=["拳套"])
        packet = {
            "head": {"kind": "equip"},
            "motion": {
                "ready": True,
                "slot": 2,
                "item": "无用大棒",
                "job": {"pos": "r1c3", "target": "艾克", "stars": 2},
            },
        }
        begin = {"events": [{"status": "accepted"}]}
        with patch(
            "orders.gear_evidence.icon_presence",
            return_value={"supported": True, "target_verified": False},
        ) as check:
            watch.observe([], before, 1, packet, begin)
            watch.observe([], after, 100, {}, {"motion_active": True})
            watch.observe([], after, 220, {}, {})
            watch.observe([], after, 220, {}, {})
            self.assertFalse(check.called)
            signal = watch.observe([], after, 320, {}, {})
            self.assertTrue(signal["supported"])
            self.assertFalse(signal["target_verified"])
            self.assertEqual(signal["pos"], "r1c3")
            watch.observe([], before, 500, packet, begin)
            watch.observe([], after, 600, {}, {})
            self.assertIsNone(watch.observe([], dict(after, stage="4-5"), 700, {}, {}))
            self.assertEqual(check.call_count, 1)

    def test_replay_cannot_fake_a_released_gesture(self):
        with DuplexSession(port=ReplayPort()) as op:
            s = obs(loadout(), {"equip"})
            for stamp in (100, 200, 300):
                answer = op.tick(s, observed_ms=stamp)
            self.assertEqual(answer["execution"]["counts"]["sent"], 1)
            self.assertEqual(
                op.executor.gear_observation(s["stage"], 350), (False, None)
            )
            self.assertFalse(answer["execution"]["counts"].get("confirmed"))

    def test_feedback_keeps_observation_cadence(self):
        from .record_notes import sample_period

        self.assertEqual(
            sample_period({"execution": {"pending": [{"kind": "loot"}]}}, 10), 0.1
        )
        self.assertEqual(sample_period({"execution": {"pending": []}}, 10), 0.2)
