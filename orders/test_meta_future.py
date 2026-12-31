"""Synthetic phase checks only. No client, input, replay or network."""

import unittest
from .lineup_track import apply_intent
from .meta_rank import shortlist
from .test_meta_rank import demo


class FutureStages(unittest.TestCase):
    def test_phase_shape_opening_and_revision(self):
        s = demo()
        early = apply_intent(
            dict(s, stage="1-2", level=2, roster={}, active_augments=[])
        )
        self.assertGreater(early["meta"]["candidate_count"], 3)
        self.assertFalse(early["focus"])
        view = shortlist(dict(s, stage="2-2"))
        self.assertEqual(view["candidate_count"], 3)
        self.assertFalse(view.get("adopted"))
        self.assertIn(shortlist(dict(s, stage="3-2"))["candidate_count"], (1, 2))
        late = shortlist(dict(s, stage="5-1"))
        self.assertEqual(late["candidate_count"], 1)
        self.assertGreater(view["weights"]["prior"], late["weights"]["prior"])
        self.assertLess(view["weights"]["field"], late["weights"]["field"])

    def test_route_memory_is_a_bonus_not_a_lock(self):
        s = demo()
        s.update(stage="5-1", previous_route="pivot:swiftstriker-zeri")
        active = apply_intent(s)["meta"]
        self.assertGreater(active["pivot"][0]["inertia"], 0)
        self.assertFalse(active["switched"])
        s["previous_route"] = "pivot:true-damage-senna-reroll"
        changed = apply_intent(s)["meta"]
        self.assertTrue(changed["switched"])
        self.assertEqual(changed["adopted"], "pivot:swiftstriker-zeri")

    def test_budget_and_augment_interlock(self):
        s = demo()
        for p in s["roster"].values():
            p["stars"] = 1
        s.update(stage="3-2", gold=48)
        row = shortlist(s)["pivot"][0]
        self.assertEqual(row["future"]["budget"], 30)
        self.assertEqual(row["future"]["natural_shops"], 3)
        self.assertTrue(row["augment"]["reasons"])
        s["gold"] = 6
        self.assertLessEqual(shortlist(s)["pivot"][0]["future"]["budget"], 6)
        s.update(active_augments=["盗宗逆徒"], stage="2-5")
        self.assertFalse(any(r["style"] == "追三" for r in shortlist(s)["pivot"]))
