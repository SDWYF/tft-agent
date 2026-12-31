import unittest
from .second_trial import earned_xp
from .session_paths import ASSETS, session_path


class ReceiptTests(unittest.TestCase):
    def test_scope(self):
        self.assertNotEqual(session_path("new_trial"), ASSETS)
        self.assertNotEqual(session_path("one"), session_path("two"))
        with self.assertRaises(ValueError):
            session_path("../trial")

    def test_xp_when_gold_arrives(self):
        s = dict(button=True, level=9, xp=None, gold=6)
        self.assertTrue(earned_xp(s, dict(s, gold=8), 146, 158))
        self.assertFalse(earned_xp(s, dict(s, gold=8), 146, 146))
        self.assertFalse(earned_xp(s, dict(s, gold=2), 146, 146))
        self.assertFalse(earned_xp(s, dict(s, button=False), 146, 158))
        self.assertTrue(earned_xp(s, dict(s, gold=2, level=10), 193, 0))
        self.assertFalse(earned_xp(s, dict(s, gold=1, level=10), 193, 0))

    def test_text_overrides_bar(self):
        s = dict(button=True, level=7, xp=6, gold=8)
        self.assertTrue(earned_xp(s, dict(s, gold=12, xp=10), 18, 18))
        self.assertFalse(earned_xp(s, dict(s, gold=4), 18, 31))
