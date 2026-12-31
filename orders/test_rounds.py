"""A phase change is a new observation, never a continuation of pending orders."""

import unittest

from .rounds import play
from .test_orders import example


class RoundsTests(unittest.TestCase):
    def setUp(self):
        self.case = example("rounds")
        self.windows = self.case["windows"]

    def test_automatic_noncombat_windows(self):
        self.assertTrue(all("commands" not in w for w in self.windows))
        out = play(self.case)
        self.assertEqual(out["status"], "stopped")
        self.assertEqual(out["confirmed_steps"], 24)
        self.assertEqual([w["steps"] for w in out["windows"]], [1, 16, 0, 4, 0, 1, 2, 0])
        for w in out["windows"]:
            if w["phase"] == "combat":
                self.assertEqual(w["status"], "observe")
            else:
                self.assertGreaterEqual(w["state"]["gold"], 20)
                self.assertTrue(all(r["receipt"] == "confirmed" for r in w["log"]))

    def test_repeated_or_out_of_order_windows(self):
        for patch in [
            dict(rev=1),
            dict(round="2-2"),
            dict(phase="augment"),
            dict(confirmed=False),
            dict(stop_requested=True),
            dict(hp=0),
        ]:
            task = example("rounds")
            task["windows"][1]["state"].update(patch)
            out = play(task)
            self.assertEqual(out["status"], "blocked")
            self.assertEqual(out["confirmed_steps"], 1)

    def test_missed_receipt_aborts_following_windows(self):
        self.windows[1]["fault"] = dict(kind="no_effect", step=1)
        out = play(self.case)
        self.assertEqual(out["status"], "blocked")
        self.assertEqual(out["confirmed_steps"], 1)
        self.assertEqual(len(out["windows"]), 2)

    def test_no_choice_preference_stops_immediately(self):
        del self.case["goal"]["choice_priority"]
        out = play(self.case)
        self.assertEqual(out["status"], "stopped")
        self.assertEqual(out["confirmed_steps"], 0)
        self.assertEqual(len(out["windows"]), 1)
