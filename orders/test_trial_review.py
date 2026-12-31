"""Integration checks with recorded trial composition. Never instantiate a live window."""

from copy import deepcopy
from unittest import TestCase

from .stream import Resident
from .test_game_policy import snapshot
from .test_gear_rotation import trial, apply_step
from .trial_review import checkpoint


class ReviewChecks(TestCase):
    def setUp(self):
        self.r = Resident()
        self.addCleanup(self.r.close)

    def run_plan(self, s):
        return self.r.request(dict(cmd="decide", state=s))

    def test_unlock_to_lineup(self):
        s = dict(
            snapshot(), mode="trial", set=19, round="3-6", own_board=True, ready=True
        )
        buy = deepcopy(s)
        del buy["pieces"]["b2"]
        buy["shop"][-1] = "格温"
        self.assertEqual(
            self.run_plan(buy)["actions"][0]["action"],
            dict(op="buy", name="格温", slot=5),
        )
        buy["gold"] = 0
        self.assertEqual(self.run_plan(buy)["status"], "recheck_lineup")
        action = self.run_plan(s)["actions"][0]["action"]
        self.assertEqual(
            (action["name"], action["src"], action["dst"]), ("格温", "b2", "r2c3")
        )
        self.assertEqual(action["other"], "贝蕾亚")

    def test_receipts_and_tray(self):
        s = dict(trial(), confirmed=True, shop=["-"] * 5, level=9, gold=48)
        # Use the positions from this match rather than the generic test setup.
        s["pieces"]["r1c6"], s["pieces"]["r2c3"] = (
            s["pieces"]["r2c3"],
            s["pieces"]["r1c6"],
        )
        for name in ["阿木木", "伊莉丝"]:
            p = self.run_plan(s)
            self.assertEqual(p["status"], "rotation_pending")
            self.assertFalse(p["actions"])
            plan = p["trial_review"]["rotation"]
            self.assertEqual(plan["steps"][0]["name"], name)
            for idx in range(len(plan["steps"])):
                packet = dict(cmd="transfer", plan=plan, index=idx, state=s)
                step = self.r.request(packet)["step"]
                apply_step(s, step)
                self.assertIsNone(self.r.request(packet)["step"])
        self.assertEqual(
            set(s["pieces"]["r1c6"]["gear"]), {"狂徒铠甲", "薄暮法袍", "日炎斗篷"}
        )
        self.assertEqual(s["pieces"]["r1c4"]["gear"], ["适应性头盔"])

    def test_drops_or_wrong_board_do_not_strip(self):
        s = dict(trial(), confirmed=True, shop=["-"] * 5, level=9, gold=48)
        for patch in [
            dict(ready=False),
            dict(own_board=False),
            dict(drops=[{"x": 600, "y": 300, "id": "b", "kind": "blue"}]),
            dict(remaining_ms=200),
        ]:
            self.assertFalse(
                self.run_plan(dict(s, **patch))
                .get("trial_review", {})
                .get("next_transfer")
            )

    def test_unrelated_unlock_never_forces_pivot(self):
        s = dict(
            trial(), confirmed=True, shop=["格温", "-", "-", "-", "-"], level=3, gold=50
        )
        s["pieces"] = {
            k: dict(name=n, stars=2, gear=[])
            for k, n in [("r1c1", "雷克顿"), ("r1c4", "塔里克"), ("r4c1", "佐伊")]
        }
        self.assertNotIn("priority", checkpoint(s))
        self.assertNotIn("hold", checkpoint(s))
        s["pieces"]["b1"] = dict(name="格温", stars=1, gear=[])
        self.assertNotIn("priority", checkpoint(s))

    def test_other_team_unlock_is_evaluated(self):
        s = dict(
            trial(), confirmed=True, shop=["-", "-", "-", "-", "扎克"], level=3, gold=50
        )
        s["pieces"] = {
            k: dict(name=n, stars=2, gear=[])
            for k, n in [("r1c1", "雷克顿"), ("r1c4", "塔里克"), ("r4c1", "佐伊")]
        }
        self.assertEqual(checkpoint(s)["priority"]["steps"][0]["name"], "扎克")
