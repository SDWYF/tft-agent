"""Synthetic roster checks for usable gain and competing XP budgets."""

from types import SimpleNamespace
import unittest

from .meta_future import _coverage, _expansion
from .test_meta_rank import demo, leader
from .meta_rank import shortlist


class ExpansionTests(unittest.TestCase):
    def setUp(self):
        self.field = {"德莱文", "卡莎", "奇亚娜", "伊芙琳"}
        self.goal = self.field | {"凯南"}
        self.owned = self.goal
        self.route = SimpleNamespace(
            board={5: self.goal}, carries=("德莱文",), chase=set()
        )
        self.s = dict(
            mode="normal",
            set=19,
            level=4,
            gold=12,
            xp=0,
            shop=["-"] * 5,
            roster={
                **{
                    "r1c" + str(i + 1): dict(name=n, stars=1)
                    for i, n in enumerate(sorted(self.field))
                },
                "b1": dict(name="凯南", stars=1),
            },
        )

    def branch(self, budget=12, **changes):
        return _expansion(
            dict(self.s, **changes),
            self.route,
            self.field,
            self.field,
            self.owned,
            budget,
        )

    def test_bench_is_not_a_deployed_duplicate(self):
        self.assertEqual(_coverage(self.goal, self.field, self.owned), 0.9)
        self.assertGreater(self.branch()["seat"], 0)
        roster = self.s["roster"].copy()
        roster.pop("r1c1")
        self.assertEqual(self.branch(roster=roster)["seat"], 0)

    def test_unknown_xp_requires_affordability(self):
        self.assertEqual(self.branch(xp=None, budget=8)["gain"], 0)
        limit = self.branch(xp=None)
        self.assertIsNone(limit["immediate_cost"])
        self.assertEqual(limit["max_cost"], 12)
        self.assertAlmostEqual(limit["gain"], limit["seat"] * 0.5)

    def test_upgrade_spends_once_and_allows_natural_growth(self):
        immediate = self.branch()
        self.assertEqual(immediate["quoted_xp"], 12)
        self.assertEqual(immediate["purchase_reserve"] + immediate["rolls"], 0)
        natural = self.branch(xp=6)
        self.assertTrue(natural["natural"])
        self.assertEqual(natural["quoted_xp"], 0)
        self.assertLessEqual(natural["purchase_reserve"] + natural["rolls"] * 2, 12)

    def test_level_one_to_three_has_no_same_level_board(self):
        s = dict(demo(), stage="2-1", level=3)
        self.assertIsNone(leader(s)["comparison_level"])

    def test_complete_template_gets_real_not_hypothetical_value(self):
        row = leader(demo())
        self.assertEqual(row["deployed"], 8)
        self.assertGreater(row["continuity"], 0)
        future = row["future"]
        self.assertEqual(
            future["effective_gain"],
            max(future["usable_gain"], future["expansion"]["gain"]),
        )
        self.assertEqual(shortlist(dict(demo(), mode="trial")), {})
