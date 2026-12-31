"""Ordinary-port command contract tested without a capture or input device."""

from copy import deepcopy
from unittest import TestCase
from unittest.mock import Mock

from .atomic_ops import compile_command, to_command
from .engine import BENCH, CELLS
from .standard_port import compile_order, valid
from .test_postgame08 import board, piece


class AtomicOrders(TestCase):
    def setUp(self):
        self.s = dict(
            board(),
            shop=["佐伊", "凯南", "凯南", "-", "-"],
            roster={"r1c5": piece("布隆", 2, "锁子甲"), "b1": piece("凯南")},
            loc={"r1c5": (460, 160), "b1": (183, 315)},
            items=["负极斗篷"],
        )

    def test_six_kinds_round_trip_through_real_validator(self):
        steps = [
            (dict(kind="buy", name="凯南"), "b 凯南"),
            (dict(kind="move", src="b1", dst="r4c7"), "m b1 r4c7"),
            (dict(kind="move", src="r1c5", dst="b2", name="布隆"), "m r1c5 b2 布隆"),
            (dict(kind="sell", src="b1", name="凯南"), "s b1 凯南"),
            (dict(kind="roll"), "d"),
            (dict(kind="level", xp_clicks=3), "f 3"),
            (dict(kind="equip", pos="b1", item="负极斗篷"), "e 负极斗篷 b1"),
            (
                dict(kind="equip", pos="r1c5", item="负极斗篷", result="石像鬼石板甲"),
                "e 负极斗篷 r1c5 石像鬼石板甲",
            ),
        ]
        prior = deepcopy(self.s)
        for step, expected in steps:
            with self.subTest(step=step):
                raw = to_command(step)
                self.assertEqual(raw, expected)
                job = compile_order(raw, self.s)
                self.assertEqual(job, compile_command(raw, self.s))
                self.assertTrue(valid(job, self.s))
        self.assertEqual(self.s, prior)
        self.assertEqual(compile_command("f", self.s)["xp_clicks"], 1)
        for pos in CELLS + BENCH:
            self.assertEqual(
                to_command(dict(kind="equip", pos=pos, item="拳套")), f"e 拳套 {pos}"
            )

    def test_policy_rejects_unknown_fields_coordinates_and_code(self):
        for step in [
            None,
            [],
            {},
            "d",
            {"op": "roll"},
            {"kind": ["buy"]},
            dict(kind="roll", budget=50),
            dict(kind="choose", point=[110, 800]),
            dict(kind="walk", x=100, y=200),
            dict(kind="buy", slot=1, name="凯南"),
            dict(kind="buy", name="凯南\nd"),
            dict(kind="buy", name="不存在的卡牌"),
            dict(kind="buy", name={"name": "凯南"}),
            dict(kind="buy", name="凯南", code="import os"),
            dict(kind="move", src="r1c1", dst="r1c1"),
            dict(kind="move", src="b1", dst="r0c1"),
            dict(kind="move", src="b1", dst="r1c1", name="?"),
            dict(kind="sell", src="r3c4", name="布隆"),
            dict(kind="sell", src="b1"),
            dict(kind="sell", src="b1", name=None),
            dict(kind="equip", pos="b10", item="负极斗篷"),
            dict(kind="equip", pos="b1", item="未知物品"),
            dict(kind="equip", pos="b1", item="负极斗篷", result="无尽之刃"),
            dict(kind="level"),
            *[
                dict(kind="level", xp_clicks=x)
                for x in (-1, 0, 17, True, 1.0, "2", None)
            ],
        ]:
            with self.subTest(step=step), self.assertRaises(ValueError):
                to_command(step)

    def test_market_rebinds_after_refresh(self):
        raw = to_command(dict(kind="buy", name="凯南"))
        self.assertEqual(compile_command(raw, self.s)["slot"], 2)
        self.s["shop"] = ["-", "佐伊", "?", "-", "凯南"]
        self.assertEqual(compile_command(raw, self.s)["slot"], 5)
        self.s["shop"] = ["-"] * 5
        self.assertIsNone(compile_command(raw, self.s))

    def test_recheck_moves_and_sales_at_dispatch(self):
        move = compile_order("m b1 r4c7 凯南", self.s)
        sale = compile_order("s b1 凯南", self.s)
        self.assertTrue(valid(sale, self.s))
        self.assertTrue(valid(move, self.s))
        self.assertFalse(
            valid(move, dict(self.s, loc=dict(self.s["loc"], r4c7=(10, 20))))
        )
        self.s["roster"]["b1"] = piece("佐伊")
        self.assertFalse(valid(sale, self.s))
        self.assertFalse(valid(move, self.s))

    def test_compilation_rechecks_recipe_after_gear_change(self):
        raw = to_command(
            dict(kind="equip", pos="r1c5", item="负极斗篷", result="石像鬼石板甲")
        )
        self.assertEqual(compile_order(raw, self.s)["result"], "石像鬼石板甲")
        self.s["roster"]["r1c5"]["gear"] = ["巨人腰带"]
        emit = Mock()
        self.assertIsNone(compile_command(raw, self.s, emit=emit))
        emit.assert_called_once_with(
            "wrong_recipe", wanted="石像鬼石板甲", actual="薄暮法袍"
        )
        self.s["roster"]["r1c5"]["gear"] = []
        self.assertIsNone(compile_command(raw, self.s))

    def test_legacy_clicks_and_invalid_text(self):
        for op in ("choose", "inspect", "walk", "close", "lock"):
            job = compile_order(f"{op} 552 237", dict(self.s, stage="3-4"))
            self.assertEqual(job, dict(kind=op, point=[552, 237]))
        clear = Mock(return_value=[700, 303])
        job = compile_command("walk 552 237", self.s, clear_destination=clear)
        self.assertEqual(job["point"], [700, 303])
        clear.assert_called_once()
        for raw in [
            "",
            1,
            None,
            [],
            "s",
            "b",
            "e 拳套",
            "d d",
            "b 凯南;s b1 凯南",
            "m b1 b1",
            "m b10 r1c1",
            "e ? b1",
            "f nope",
            "f 0",
            "f 17",
            "choose 0 0",
            "inspect 1900",
            "walk x y",
            "close 9999 19999",
            "lock 500 400 1",
            "eval('anything')",
        ]:
            with self.subTest(raw=raw):
                self.assertIsNone(compile_order(raw, self.s))
