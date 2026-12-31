"""Regression on the saved 1-6 trial frames and actual inventory, no desktop."""

from unittest import TestCase
from pathlib import Path
import json
from copy import deepcopy
from .gear_steward import assess, inventory_report, proposals, icon_score, HolderMonitor
from .board_vision import detect, layout
from .game_gear import inventory
from .action_batch import compile_batch
from .rolling_plan import transition
from .transit import validate
from vision.frames import load

SRC = Path(__file__).resolve().parents[1] / "work/trials/port05"


class GearTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frame = load(SRC / "inventory_start.png")
        cls.loc = detect(layout(cls.frame))[0]
        with (SRC / "equipment.jsonl").open(encoding="utf-8") as f:
            cls.start = json.loads(next(f))

    def setUp(self):
        roster = {
            pos: {k: v[k] for k in ("name", "stars", "gear")}
            for pos, v in deepcopy(self.start["holders"]).items()
        }
        self.s = dict(
            mode="trial",
            own_board=True,
            roster_verified=True,
            phase="prepare",
            level=5,
            health=3,
            roster=roster,
            stage="1-6",
            shop=["-"] * 5,
            gold=3,
            seconds_left=35,
            items=inventory(self.frame),
        )

    def test_ten_slots_and_four_worn(self):
        r = assess(self.s, self.frame, self.loc)
        self.assertEqual(r["slots"], self.start["slots"])
        self.assertEqual(r["field"]["parts"], 4)
        self.assertEqual(r["tray"]["total"], 10)
        self.assertEqual(r["tray"]["by_name"]["反曲之弓"], 2)
        self.assertEqual(r["conflicts"], [])
        self.assertTrue(all(len(c["steps"]) == 1 for c in r["candidates"]))
        self.assertEqual(r["candidates"][0]["name"], "石像鬼石板甲")

    def test_two_tray_parts_plan_and_compile(self):
        self.s["items"] = ["锁子甲", "负极斗篷"]
        for p in self.s["roster"].values():
            p["gear"] = []
        job = proposals(self.s)[0][0]
        self.assertEqual(job["steps"][0]["name"], "布隆")
        plan = compile_batch(self.s, dict(id="compose", steps=job["steps"]))
        self.assertEqual(len(plan), 2)
        s = self.s
        for _, action in plan:
            s = transition(s, action)
        self.assertEqual(s["items"], [])
        self.assertEqual(s["roster"]["r1c5"]["gear"], ["石像鬼石板甲"])

    def test_icon_contradiction_is_not_a_delivery(self):
        self.s["roster"]["r1c5"]["gear"] = ["反曲之弓"]
        r = assess(self.s, self.frame, self.loc)
        self.assertIn("r1c5", r["conflicts"])
        self.assertEqual(r["candidates"], [])

    def test_unknown_is_not_empty(self):
        self.s.update(items=None)
        self.s["roster"]["b1"]["gear"] = None
        r = inventory_report(self.s)
        self.assertIsNone(r["tray"])
        self.assertIn("b1", r["unknown_holders"])

    def test_red_buff_tooltip_frame(self):
        f = load(SRC / "red_tooltip.png")
        pos = detect(layout(f))[0]["r4c6"]
        self.assertGreater(icon_score(f, pos, 0, "红霸符"), 0.80)
        self.assertLess(icon_score(f, pos, 0, "反曲之弓"), 0.80)

    def test_walk_handoff(self):
        validate(dict(transit=dict(tasks=[dict(op="xp")], finish_gear=2)))
        for value in (-1, 9, True):
            with self.assertRaises(ValueError):
                validate(dict(transit=dict(finish_gear=value)))

    def test_unrecorded_item_needs_two_independent_samples(self):
        m = HolderMonitor()
        self.s["roster"]["r1c5"]["gear"] = []
        self.assertFalse(m.observe(self.s, self.frame, self.loc, 10, True))
        self.assertFalse(m.observe(self.s, self.frame, self.loc, 100, True))
        self.assertEqual(m.observe(self.s, self.frame, self.loc, 270, True), ["r1c5"])
        self.assertEqual(m.seen["r1c5"][0]["name"], "锁子甲")
        self.assertFalse(m.observe(self.s, self.frame, self.loc, 280, False))

    def test_transit_to_field_to_gear_single_request(self):
        from unittest.mock import Mock, patch
        from .trial_port import Trial

        req = dict(
            id="join1",
            stage="1-6",
            transit=dict(
                tasks=[dict(op="buy", names=["布隆"])],
                follow=dict(field={"r1c5": "布隆"}),
                finish_gear=3,
            ),
        )
        result = dict(
            confirmed=1,
            unverified=[],
            remaining=[],
            drops=[],
            checks=dict(check=[], missing=[], hold=False),
        )
        machine = Mock()
        machine.roster = self.s["roster"]
        with (
            patch("orders.transit.transit", return_value=result),
            patch("orders.trial_port.run", return_value={"result": "done"}) as field,
            patch(
                "orders.trial_port.allocate", return_value={"allocations": []}
            ) as gear,
            patch("orders.trial_port.crop_preview"),
        ):
            Trial.perform(machine, req)
            self.assertEqual(field.call_args.args[1]["id"], "join1Next")
            self.assertEqual(gear.call_args.args[1]["allocate"], 3)
            field.return_value = {"result": "cancelled"}
            Trial.perform(machine, req)
            gear.assert_called_once()
            result["unverified"] = ["buy"]
            Trial.perform(machine, req)
            self.assertEqual(field.call_count, 2)
            gear.assert_called_once()
