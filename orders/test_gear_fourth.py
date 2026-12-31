"""Synthetic regressions only. No client or external input."""

import unittest
from unittest.mock import patch

from .equip_feedback import EquipFeedback


class PendingCursorTest(unittest.TestCase):
    def setUp(self):
        self.reader = EquipFeedback()
        self.tray = ["负极斗篷", "暴风大剑"]
        self.walk = [544, 313, "right"]

    def see(self, t, action=(), tray=None, stage="3-1", **kw):
        return (
            self.reader.observe(
                None, action, stage, t, self.tray if tray is None else tray, **kw
            )
            or {}
        )

    def arm(self):
        self.see(0, [34, 359, 1440, 668])
        return self.see(1450)

    def test_unknown_drop_has_bounded_local_hold(self):
        r = self.arm()
        self.assertTrue(r["input_hold"])
        self.assertIn("move", r["blocked_actions"])
        self.assertNotIn("buy", r["blocked_actions"])
        self.assertFalse(self.see(3900).get("input_hold"))
        self.assertFalse(self.see(4000, stage="3-2").get("input_hold"))

    def test_recent_stationary_movement_and_delayed_drop(self):
        self.arm()
        self.see(10000, stage="3-2", visible=False)
        self.see(45000, self.walk, stage="3-2", avatar=[1144, 542])
        r = self.see(45800, stage="3-2", avatar=[1144, 542])
        self.assertTrue(r["input_hold"])
        self.assertIn("未位移", r["note"])
        self.assertFalse(self.see(50000, stage="3-2").get("input_hold"))
        self.see(115000, [441, 804], stage="3-3", tray=self.tray[:1])
        late = self.see(115450, stage="3-3", tray=self.tray[:1])
        self.assertEqual(late["status"], "delayed_shift")
        self.assertFalse(late["target_verified"])
        self.assertIsNone(self.reader.cursor_watch)

    def test_explicit_or_observed_release(self):
        for change in (
            dict(cursor_clear=True),
            dict(avatar=[930, 460]),
            dict(receipt={"status": "removed"}),
            dict(tray=["负极斗篷", "拳套"]),
        ):
            self.reader = EquipFeedback()
            self.arm()
            self.see(1600, self.walk, avatar=[1144, 542])
            self.assertFalse(self.see(2300, **change).get("input_hold"))
            self.assertIsNone(self.reader.cursor_watch)

    def test_no_watch_without_evidence(self):
        self.see(0, self.walk, avatar=[1144, 542])
        self.assertFalse(self.see(800, avatar=[1144, 542]).get("input_hold"))
        with patch("orders.equip_feedback.cue", return_value="source_only"):
            self.see(900, [34, 359, 1440, 668])
            self.assertFalse(self.see(1200).get("input_hold"))
        self.assertIsNone(self.reader.cursor_watch)

    def test_watch_expires_or_is_replaced(self):
        self.arm()
        self.see(129000)
        self.assertIsNone(self.reader.cursor_watch)
        self.reader = EquipFeedback()
        self.arm()
        self.see(1700, [34, 302, 900, 450])
        self.assertIsNone(self.reader.cursor_watch)
