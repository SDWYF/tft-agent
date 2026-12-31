"""Regression checks for S19 augment mechanics independent of guide frequency."""

from unittest import TestCase
from .augment_impact import impact, _BY_NAME, _ROWS
from .engine import UNITS


class AugmentImpactTest(TestCase):
    def check(
        self,
        active,
        *,
        style="速8",
        hp=60,
        units=("凯尔", "泽丽", "巴德", "艾克"),
        traits=("迅击鼓手",),
        linked=(),
    ):
        return impact(
            dict(active_augments=active, health=hp),
            style=style,
            units=units,
            traits=traits,
            linked=linked,
        )

    def test_guide_counts_do_not_replace_effects(self):
        direction = self.check("迅击鼓手之冕")
        self.assertGreater(direction["bonus"], self.check("千刀万剐")["bonus"])
        self.assertEqual(self.check("迅击鼓手之冕", traits=("法师",))["bonus"], 0)
        self.assertLess(
            self.check("星界赐福 III", linked=("星界赐福 III",))["bonus"], 3
        )
        self.assertTrue(direction["reasons"])

    def test_disambiguates_id_and_deduplicates(self):
        name = "千刀万剐"
        duplicate = [name, {"id": _BY_NAME[name]}, {"name": name}]
        self.assertEqual(self.check(duplicate), self.check(name))
        self.assertEqual(self.check(["未见强化", "盲盒", None, {}])["bonus"], 0)
        self.assertEqual(
            impact(
                {"offers": [name]},
                style="速9",
                linked=[name],
                units=(),
                traits=["迅击鼓手"],
            )["bonus"],
            0,
        )

    def test_capped_independent_bonus_and_survival(self):
        self.assertEqual(
            self.check(["千刀万剐", "迅击鼓手之冕", "升级咯！"])["bonus"], 16
        )
        self.assertGreater(
            self.check("升级咯！")["bonus"], self.check("升级咯！", hp=15)["bonus"]
        )
        self.assertGreater(
            self.check("棱彩门票", style="6级追三")["bonus"],
            self.check("棱彩门票")["bonus"],
        )

    def test_impossible_style_and_hero(self):
        for style in ("追三", "6级追三"):
            row = self.check(["盗宗逆徒", "棱彩门票"], style=style)
            self.assertTrue(row["conflicts"])
            self.assertEqual(row["bonus"], 0)
        self.assertGreaterEqual(self.check("盗宗逆徒")["bonus"], 10)
        self.assertEqual(self.check("齿痕")["bonus"], 0)
        self.assertGreater(
            self.check("齿痕", units=["伊莉丝"], style="追三")["bonus"], 10
        )

    def test_quest_checks_final_native_count(self):
        group = [n for n, unit in UNITS.items() if "离子火花" in unit["traits"]]
        full = self.check("棱彩巡演：离子火花", traits=["离子火花"], units=group)
        limited = self.check("棱彩巡演：离子火花", traits=["离子火花"], units=group[:3])
        self.assertGreater(full["bonus"], limited["bonus"])
        self.assertIn("缺口", limited["reasons"][0])

    def test_all_rows_yield_bounded_values(self):
        for row in _ROWS:
            result = self.check({"id": row["id"]})
            self.assertTrue(0 <= result["bonus"] <= 16)
            self.assertIsInstance(result["reasons"], list)
