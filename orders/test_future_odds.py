"""Offline scenario checks for the three-round S19 budget model."""

from unittest import TestCase

from .future_odds import forecast


class FutureOddsTests(TestCase):
    def setUp(self):
        self.s = dict(
            mode="normal",
            set=19,
            level=8,
            gold=50,
            xp=0,
            roster={
                "r1c3": dict(name="芮尔", stars=1),
                "b1": dict(name="芮尔", stars=1),
            },
        )

    def evaluate(self, **patch):
        return forecast(dict(self.s, **patch), core=["芮尔"], goals=["芮尔"], chase=[])

    def test_shop_odds_shared_budget(self):
        a = self.evaluate()
        self.assertEqual((a["budget"], a["purchase_reserve"], a["rolls"]), (30, 5, 12))
        self.assertEqual(a["natural_shops"], 3)
        # One more copy of 7 remaining, 3% five-cost rate, 15 shops.
        self.assertAlmostEqual(
            a["probability"], 1 - (1 - 0.03 * 7 / 169) ** 75, delta=0.001
        )
        b = self.evaluate(reserve=45)
        self.assertEqual(b["rolls"], 0)
        self.assertLess(b["probability"], a["probability"])
        c = self.evaluate(gold=4)
        self.assertEqual(c["probability"], 0)
        self.assertEqual(c["gain"], 0)

    def test_verified_pool_counts_and_no_trait_guess(self):
        a = self.evaluate()
        self.assertEqual(
            a["probability"], self.evaluate(rivals=[{"name": "芮尔"}])["probability"]
        )
        self.assertLess(
            self.evaluate(verified_enemy_copies={"芮尔": 5})["probability"],
            a["probability"],
        )
        self.assertEqual(
            self.evaluate(verified_enemy_copies={"芮尔": 7})["probability"], 0
        )
        self.assertIsNone(
            self.evaluate(verified_enemy_copies={"芮尔": 10})["probability"]
        )

    def test_natural_and_paid_level(self):
        self.assertEqual(self.evaluate(xp=66)["shop_levels"], (9, 9, 9))
        self.assertEqual(self.evaluate(xp=66)["upgrade_cost"], 0)
        self.assertEqual(self.evaluate(xp=60)["upgrade_cost"], 8)
        self.assertEqual(self.evaluate(xp=None)["level"], 8)
        self.assertEqual(self.evaluate(level=5, xp=0, gold=5)["probability"], 0)
        self.assertGreater(
            self.evaluate(free_rolls=4)["probability"], self.evaluate()["probability"]
        )

    def test_visible_and_completed_no_roll(self):
        for a in [
            self.evaluate(shop=["芮尔", "-", "-", "-", "-"]),
            self.evaluate(roster={"r1c3": dict(name="芮尔", stars=2)}),
        ]:
            self.assertEqual(a["probability"], 1)
            self.assertEqual(a["rolls"], 0)

    def test_unsupported_pool_and_unlock(self):
        for name in ("洛", "格温"):
            args = dict(core=[name], goals=[name], chase=[])
            self.assertIsNone(forecast(self.s, **args)["probability"])
            seen = forecast(dict(self.s, unlocked=[name]), **args)
            if name == "洛":
                self.assertIsNone(seen["probability"])
            else:
                self.assertGreater(seen["probability"], 0)

    def test_partial_gain_and_shared_reserve(self):
        a = forecast(
            dict(self.s, shop=["芮尔", "泽丽", "-", "-", "-"]),
            core=["芮尔", "泽丽"],
            goals=["芮尔", "泽丽"],
            chase=[],
            budget=5,
        )
        self.assertEqual(a["purchase_reserve"], 5)
        self.assertEqual(a["targets"][0]["name"], "芮尔")
        self.assertEqual(a["probability"], 0)
        self.assertGreater(a["gain"], 0)

    def test_chase_counts_stars(self):
        s = dict(
            self.s,
            level=5,
            roster={
                f"b{i}": dict(name="凯南", stars=k)
                for i, k in enumerate([2, 2, 1, 1], 1)
            },
        )
        a = forecast(s, core=["凯南"], goals=[], chase=["凯南"])
        self.assertEqual(a["targets"][0]["goal"], 9)
        self.assertEqual(a["targets"][0]["owned"], 8)
        self.assertEqual(a["purchase_reserve"], 1)
        self.assertGreater(a["probability"], 0)

    def test_unknown_inputs(self):
        for patch in (
            dict(level=None),
            dict(gold=None),
            dict(mode="trial"),
            dict(set=18),
        ):
            a = self.evaluate(**patch)
            self.assertIsNone(a["probability"])
            self.assertEqual(a["gain"], 0)
