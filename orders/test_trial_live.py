"""Regression on local images only. No window or mouse is required."""

import unittest

from .trial_reader import TrialReader, sample, BASE, load
from .trial_run import receipt
from .trial_economy import Trade, sale_ok, merge_ok, threshold, funding
from .trial_auto import plan


class TrialTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reader = TrialReader()
        cls.trade = Trade()
        cls.before = load(BASE / "live_947326076683.jpg")
        cls.a = cls.reader.read(cls.before, True)
        cls.b = cls.reader.read(sample(32))
        cls.c = cls.reader.read(sample(34), True)
        cls.board = {
            "r1c3": "伊莉丝",
            "r1c4": "瑟提",
            "r4c4": "辛德拉",
            "b2": "艾克",
            "b3": "纳尔",
            "b4": "妮蔻",
            "b5": "瑟提",
            "b6": "纳尔",
            "b7": "辛德拉",
            "b8": "卡蜜尔",
            "b9": "伊莉丝",
        }
        cls.stars = dict.fromkeys(cls.board, 1)

    def test_portrait(self):
        for i, n in [(6, "妮蔻"), (16, "瑟提"), (17, "妮蔻"), (15, None), (34, "瑟提")]:
            self.assertEqual(self.reader.read(sample(i), True)["detail"]["name"], n)

    def test_bars(self):
        for i in [12, 13, 14, 15]:
            r = self.reader.read(sample(i))
            self.assertTrue(r["ready"])
            self.assertIn("b1", r["loc"])
            self.assertEqual(r["shop"][2], "-")
        self.assertIn("b4", self.reader.read(sample(20))["loc"])

    def test_stage(self):
        for i, stage, n in [
            (3, "1-1", 0),
            (15, "1-1", 1),
            (18, "1-2", 1),
            (23, "1-2", 2),
            (25, "1-3", 2),
            (28, "1-3", 3),
            (29, "1-4", 3),
        ]:
            s = self.reader.read(sample(i))
            self.assertEqual((s["round"], s["count"], s["ready"]), (stage, n, True), i)
        for i in [1, 2, 9, 10, 21, 31]:
            self.assertFalse(self.reader.read(sample(i))["ready"], i)

    def test_round_covered(self):
        f = sample(29)
        f[7:31, 760:792] = 0
        self.assertFalse(self.reader.read(f)["ready"])

    def test_buy_receipt(self):
        a, b = self.reader.read(sample(11)), self.reader.read(sample(14))
        self.assertEqual(receipt(a, b, 3, "瑟提"), "b1")
        self.assertIsNone(receipt(a, dict(b, gold=3), 3, "瑟提"))

    def test_upgrade_funded(self):
        want = [("upgrade", 3, "瑟提", "r1c4", "b5", "b4")]
        self.assertEqual(plan(self.a, self.board, stars=self.stars), want)
        self.assertIsNone(funding(self.a, self.board, self.stars, 1))
        self.assertIsNone(funding(self.a, self.board, dict(self.stars, b4=2)))
        self.assertIsNone(funding(self.a, self.board, dict(self.stars, r1c4=None)))
        self.assertIsNone(funding(self.a, dict(self.board, b4="纳尔"), self.stars))
        self.assertIsNone(funding(dict(self.a, ready=False), self.board, self.stars))
        self.assertIsNone(funding(dict(self.a, gold=1), self.board, self.stars)[-1])

    def test_evidence(self):
        self.assertTrue(self.trade.eligible(self.before, "b4"))
        self.assertTrue(self.trade.price_ok(sample(31)))
        self.assertFalse(self.trade.price_ok(sample(29)))
        self.assertEqual(self.trade.panel_star(sample(34)), 2)
        self.assertEqual(self.trade.panel_star(sample(15)), None)
        self.assertEqual(self.c["detail"]["name"], "瑟提")

    def test_sale(self):
        self.assertTrue(sale_ok(self.a, self.b, "b4"))
        self.assertFalse(sale_ok(self.a, self.b, "b5"))
        for patch in [
            dict(gold=0),
            dict(gold=2),
            dict(shop=self.c["shop"]),
            dict(ready=False),
            dict(loc=self.a["loc"]),
            dict(round="1-3"),
        ]:
            self.assertFalse(sale_ok(self.a, dict(self.b, **patch), "b4"))

    def test_merge(self):
        def accepted(s):
            return merge_ok(self.b, s, 3, "瑟提", "r1c4", "b5")

        self.assertTrue(accepted(self.c))
        for patch in [
            dict(gold=1),
            dict(ready=False),
            dict(loc=self.b["loc"]),
            dict(shop=self.b["shop"]),
            dict(loc={}),
            dict(round="1-3"),
        ]:
            self.assertFalse(accepted(dict(self.c, **patch)))

    def test_interest(self):
        self.assertEqual(
            [threshold(n) for n in [9, 10, 19, 20, 56, 65]], [0, 10, 10, 20, 50, 50]
        )
        b = {"r4c4": "妮蔻", "b1": "瑟提", "b2": "伊莉丝", "b3": "纳尔"}
        s = self.reader.read(sample(18))
        a = plan(dict(s, gold=12), b, stars=dict.fromkeys(b, 1))
        self.assertEqual(a[:2], [("buy", 4, "瑟提"), ("buy", 5, "纳尔")])
        self.assertEqual(a[-1][0], "move")
        self.assertEqual(
            [x[0] for x in plan(dict(s, gold=10), b, stars=dict.fromkeys(b, 1))],
            ["move"],
        )

    def test_bad_roster(self):
        self.assertFalse(plan(self.a, {}, fight=True))
        self.assertFalse(plan(self.a, dict(self.board, b2="?"), fight=True))
