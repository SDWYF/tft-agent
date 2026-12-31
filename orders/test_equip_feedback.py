"""Synthetic cues and receipts. No client, recorder or desktop dependencies."""

import unittest
import cv2
import numpy as np
from .equip_feedback import EquipFeedback, cue, slot_of


class FeedbackTest(unittest.TestCase):
    def setUp(self):
        self.source = np.full((1080, 1920, 3), 138, np.uint8)
        self.source[298:302, 64:482] = (65, 110, 120)
        self.source[302:380, 64:482] = (22, 24, 6)
        self.preview = np.full_like(self.source, 138)
        self.preview[1:4, :419] = (65, 110, 120)
        self.preview[4:130, :419] = (22, 24, 6)
        self.reader = EquipFeedback()
        self.old = ["装备拆卸器", "负极斗篷", "巨人腰带"]
        self.drag = [36, 360, 900, 420]

    def step(self, t, frame=None, action=(), tray=None, **kwargs):
        return self.reader.observe(
            frame,
            action,
            kwargs.pop("stage", "3-2"),
            t,
            tray if tray is not None else self.old,
            **kwargs,
        )

    def test_cues_rescale_and_dark_negative(self):
        for size in ((1920, 1080), (2048, 1152), (2560, 1440)):
            self.assertEqual(cue(cv2.resize(self.source, size), 360), "source_only")
            self.assertEqual(cue(cv2.resize(self.preview, size), 360), "target_preview")
        self.assertEqual(cue(np.zeros_like(self.source), 360), "uncertain")
        self.assertEqual(cue(None, 360), "uncertain")

    def test_drag_bounds(self):
        self.assertEqual(slot_of(self.drag), 1)
        self.assertIsNone(slot_of([600, 620, 400, 105]))
        self.assertIsNone(slot_of("f"))
        self.assertIsNone(slot_of([1, 2, 3, 4]))
        self.assertIsNone(slot_of([36, 360, "H"]))

    def test_pause_source_never_reclick(self):
        self.assertTrue(self.step(0, self.source, self.drag)["hold"])
        r = self.step(266, self.source)
        self.assertFalse(r["hold"])
        self.assertEqual(r["status"], "source_only")
        self.assertEqual(r["rejected_slots"], [2])
        self.assertIsNone(self.step(267, self.source, stage="3-3"))

    def test_pause_repeated_then_release_on_inventory_change(self):
        self.step(0, self.source, self.drag)
        r = self.step(200, self.source)
        self.step(5000, self.source, self.drag)
        s = self.step(5200, self.source)
        self.assertGreater(s["until_ms"] - 5200, r["until_ms"] - 200)
        self.assertIsNone(self.step(5210, tray=["装备拆卸器", "拳套", "巨人腰带"]))

    def test_preview_waits_for_receipt(self):
        self.step(10, self.preview, self.drag)
        r = self.step(260, self.preview)
        self.assertEqual(r["status"], "target_preview")
        self.assertFalse(r["target_verified"])
        after = [self.old[0], self.old[2]]
        self.assertEqual(self.step(4100, tray=after)["status"], "pending_shift")
        self.assertIsNone(self.step(4740, tray=after, receipt={"status": "removed"}))

    def test_returned_item_is_not_success(self):
        self.step(0)
        self.step(350, self.preview, self.drag, tray=["?", "负极斗篷", "巨人腰带"])
        self.step(600, self.preview)
        self.step(4200, tray=[self.old[0], self.old[2]])
        self.step(4400, tray=[self.old[0], self.old[2]])
        self.step(4600)
        r = self.step(4880, action=[900, 420])
        self.assertEqual(r["status"], "returned")
        self.assertEqual(r["rejected_slot"], 2)
        self.assertFalse(r["target_verified"])

    def test_unknown_phase_is_not_combat(self):
        items = ["装备拆卸器", "巴德的旅者号角"]
        self.assertTrue(
            self.step(12, self.preview, self.drag, tray=items, phase="unknown")["hold"]
        )
        self.assertEqual(
            self.step(230, self.preview, tray=items, phase="combat")["status"],
            "preparation_only",
        )

    def test_hidden_cancel_stale(self):
        self.step(30, self.preview, self.drag)
        self.assertIsNone(self.step(20, self.preview))
        self.assertIsNone(self.step(50, self.preview, visible=False))
        self.assertIsNone(self.step(300, self.preview))
        self.step(400, self.preview, self.drag)
        self.assertIsNone(self.step(600, self.preview, action=[123, 344, "H"]))

    def test_direct_move_before_note(self):
        self.step(0)
        self.step(100, tray=["装备拆卸器", "?", "巨人腰带"])
        self.step(300, tray=["装备拆卸器", "巨人腰带"])
        r = self.step(700, None, self.drag, tray=["装备拆卸器", "巨人腰带"])
        self.assertEqual((r["item"], r["status"]), ("负极斗篷", "pending_shift"))


if __name__ == "__main__":
    unittest.main()
