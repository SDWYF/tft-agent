"""Pure planning, arbitration and second-trial replay checks."""

import json
import unittest
from copy import deepcopy

from vision.frames import ROOT, load
from .loot_ahead import LootAhead, arbitrate


class LootAheadTests(unittest.TestCase):
    def setUp(self):
        self.p = LootAhead()
        self.s = dict(
            round="2-1",
            phase="prepare",
            button=True,
            avatar=[780, 410],
            drops=[dict(kind="blue", x=980, y=410)],
            waypoints=[[1336, 410], [660, 410]],
        )

    def test_combat_and_expired_observations_never_move(self):
        a = self.p.observe(self.s | dict(phase="combat", button=False), now_ms=0)
        self.assertTrue(a["pending"])
        self.assertIsNone(a["input_request"])
        b = self.p.observe(self.s | dict(drops=[]), now_ms=4000)
        self.assertEqual((b["reason"], b["pending"]), ("expired_hint", []))
        self.assertEqual(
            self.p.observe(self.s | dict(drops=[]), now_ms=4900)["decision"], "release"
        )

    def test_menu_and_bouncing_coins(self):
        self.p.observe(self.s, now_ms=0)
        a = self.p.observe(self.s | dict(menu=True), now_ms=300)
        self.assertEqual((a["decision"], a["route"]), ("release", []))
        self.assertEqual(
            self.p.observe(self.s | dict(drops=[]), now_ms=680)["decision"], "review"
        )
        b = self.p.observe(
            self.s | dict(drops=[dict(kind="coin", x=1099, y=413)]), now_ms=820
        )
        self.assertEqual(b["decision"], "plan")
        self.assertEqual(b["pending"][0]["kind"], "coin")

    def test_duplicate_moved_and_blocked_route(self):
        a = self.p.observe(self.s, now_ms=100)
        self.assertEqual(a["input_request"]["point"], [1336, 410])
        self.assertEqual(self.p.observe(self.s, now_ms=150)["reason"], "await_motion")
        self.assertEqual(
            self.p.observe(self.s, now_ms=1020)["reason"], "repeated_route"
        )
        alternate = self.s | dict(waypoints=[[1180, 412], [660, 410]])
        self.assertEqual(self.p.observe(alternate, now_ms=1100)["reason"], "alternate")
        self.assertEqual(
            self.p.observe(alternate, now_ms=2100)["reason"], "no_progress"
        )
        moved = self.s | dict(avatar=[1160, 412], waypoints=[[665, 410], [1336, 410]])
        self.assertEqual(self.p.observe(moved, now_ms=2200)["decision"], "plan")
        blocked = moved | dict(obstacles=[[665, 410, 80]], round="2-2")
        self.assertEqual(self.p.observe(blocked, now_ms=2300)["decision"], "review")

    def test_arbiter_read_only_and_snapshot_isolation(self):
        original = deepcopy(self.s)
        requests = [dict(owner="shop", priority=110), dict(owner="loot", priority=100)]
        self.assertEqual(arbitrate(requests)["owner"], "shop")
        self.assertEqual(arbitrate(requests, dict(owner="loot"))["owner"], "loot")
        for t, gate in enumerate(
            (
                dict(owner="shop"),
                dict(busy=True),
                dict(requests=requests),
                dict(paused=True),
            )
        ):
            a = self.p.observe(self.s, now_ms=t, arbiter=gate)
            self.assertTrue(a["read_only"])
            self.assertIsNone(a["input_request"])
        self.p.status()["pending"].clear()
        self.assertTrue(self.p.status()["pending"])
        self.assertEqual(self.s, original)
        self.assertEqual(self.p.observe(self.s, now_ms=2)["reason"], "out_of_order")
        self.assertEqual(self.p.status()["now_ms"], 3)

    def test_unverified_inputs(self):
        for t, update in enumerate(
            (
                dict(age_ms=650),
                dict(unit_occluded=True),
                dict(avatar=None),
                dict(dragging=True),
                dict(moving=True),
                dict(waypoints=[]),
                dict(phase="transition"),
                dict(waypoints=[[0, 0], [15, 100]]),
                dict(stop_requested=True),
            )
        ):
            self.assertIsNone(
                self.p.observe(self.s | update, now_ms=t)["input_request"]
            )

    def test_run2_delayed_loot_and_partial_bars(self):
        root = ROOT / "work" / "run2"
        path = root / "actions.jsonl"
        if not path.is_file():
            self.skipTest("未保留第二局日志")
        events = [
            json.loads(line)
            for line in path.read_text(encoding="utf-8").splitlines()
            if line
        ]
        tags = {"947332544036", "947332581882", "947332977156", "947333025796"}
        for e in sorted(events, key=lambda x: x["wall"]):
            tag = e.get("shot")
            if tag not in tags:
                continue
            a = self.p.observe(
                e["s"],
                now_ms=round(e["wall"] * 1000),
                frame=load(root / (tag + ".jpg")),
            )
            self.assertEqual(a["decision"], "plan", (tag, a))
            self.assertEqual(a["input_request"]["point"], a["route"][0])
            tags.remove(tag)
        self.assertFalse(tags)
