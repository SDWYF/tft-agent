import unittest
from .field_session import assign
from .tray_feedback import TrayEvidence, shifted


class TestTrayEvidence(unittest.TestCase):
    old = [
        "装备拆卸器",
        "暴风大剑",
        "女神之泪",
        "拳套",
        "锁子甲",
        "暴风大剑",
        "女神之泪",
        "暴风大剑",
        "?",
        "巨人腰带",
    ]
    new = old[:1] + old[2:] + ["日炎斗篷"]
    drag = [36, 360, 608, 684]

    def setUp(self):
        self.reader = TrayEvidence()

    def read(self, ms, items, action=(), **kwargs):
        return self.reader.observe("6-1", ms, items, action, **kwargs)

    def test_full_shift(self):
        self.assertEqual(shifted(self.old, self.new, 1), "refilled")
        self.assertEqual(shifted(self.old, self.old[:9] + ["反曲之弓"], 9), "refilled")
        self.assertIsNone(shifted(self.old, self.old, 1))
        self.assertIsNone(shifted(self.old, self.new, 8))
        self.assertIsNone(shifted(self.old, self.new, 3))

    def test_off_slot_or_unknown(self):
        self.assertIsNone(shifted(["a", "b", "c"], ["a", "c"], 0))
        self.assertIsNone(shifted(["a", "?", "c"], ["a", "c"], 1))
        self.assertIsNone(shifted(["a", "b"], ["a", "c"], 1))
        self.assertIsNone(shifted(self.old, self.new[:9] + ["?"], 1))

    def test_confirmation_delay_and_target(self):
        self.read(10, self.old)
        self.read(200, self.old, self.drag)
        self.read(3550, self.new)
        self.assertIsNone(self.read(3800, self.new, [608, 684]))
        r = self.read(4050, self.new)
        self.assertEqual((r["item"], r["slot"]), ("暴风大剑", 2))
        self.assertFalse(r["target_verified"])
        self.assertIsNone(self.read(4350, self.new))

    def test_reverted_horn(self):
        old = ["装备拆卸器", "巴德的旅者号角"]
        self.read(10, old)
        self.read(210, old, self.drag)
        for t, x in (
            (4000, old[:1]),
            (4200, old[:1]),
            (4400, old),
            (4600, old),
            (4800, old),
        ):
            self.assertIsNone(self.read(t, x))

    def test_already_changed_before_operator_note(self):
        self.read(10, ["a", "b", "c"])
        self.read(260, ["a", "c"])
        self.read(510, ["a", "c"], self.drag)
        self.assertIsNone(self.read(760, ["a", "c"]))
        self.assertEqual(self.read(1010, ["a", "c"])["status"], "removed")

    def test_no_cross_stage_or_occlusion(self):
        for stage, visible in (("6-2", True), ("6-1", False)):
            self.reader = TrayEvidence()
            self.read(10, self.old)
            self.read(200, self.old, self.drag)
            self.reader.observe(stage, 400, self.new, visible=visible)
            for t in range(600, 1800, 200):
                self.assertIsNone(self.read(t, self.new))

    def test_bad_swap_is_not_stored(self):
        board = {"r4c1": {"name": "泽丽"}}
        self.assertFalse(assign(board, "r4c1", "r4c1x"))
        self.assertEqual(board, {"r4c1": {"name": "泽丽"}})
        self.assertTrue(assign(board, "r4c1", "b1"))
        self.assertEqual(board, {"b1": {"name": "泽丽"}})
