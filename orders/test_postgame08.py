"""Closed-loop regression for the live adapter with no desktop input."""

from unittest import TestCase
from unittest.mock import Mock
from .test_postgame07 import snapshot, piece
from .standard_port import StandardPort, valid
from .route_guide import hot, preference
from .round_coach import (
    purchase_table,
    surplus_sale,
    protected_parts,
    budget_for_item,
    publish,
)
from .duplex import DuplexSession
from .tactic_jobs import gear
from .local_relay import rotation_start
from .positioning import _objective


def board():
    s = dict(
        snapshot(),
        mode="normal",
        stage="5-1",
        set=19,
        level=8,
        health=72,
        seconds_left=13,
        roster_verified=True,
        phase="prepare",
        geometry_verified=True,
        shop=["卡特琳娜"] * 5,
        gold=78,
        items=["装备拆卸器"],
        tray_visible=True,
        roster=dict(
            r4c4=piece("吉格斯", 2, "纳什之牙", "珠光护手"),
            r4c7=piece("凯尔", 2, "纳什之牙"),
            r4c2=piece("梅尔", 1, "朔极之矛"),
            r1c5=piece("希瓦娜", 1, "薄暮法袍", "振奋盔甲", "圣盾使的誓约"),
            r2c5=piece("洛克", 2, "夜之锋刃"),
            r1c3=piece("斯维因", 2, "振奋盔甲"),
            r4c6=piece("卡尔萨斯"),
            r1c4=piece("约里克", 2),
        ),
    )
    s["loc"] = {k: (1, 1) for k in s["roster"]}
    return s


class Coach(TestCase):
    def setUp(self):
        self.p = StandardPort(Mock())
        self.addCleanup(self.p.close)
        self.p.stable = 3
        self.p.enabled = {"buy", "sell", "roll", "equip", "loot"}

    def test_rank_and_patch(self):
        self.assertEqual(len([k for k in hot() if k.startswith("tftez:")]), 20)
        self.assertGreater(
            preference("tftez:431010", 2, False), preference("tftez:431010", 5, False)
        )
        with DuplexSession() as d:
            s = dict(board(), stage="1-2", level=2, roster={}, shop=["-"] * 5)
            v = d.intent(s)
            self.assertEqual(len(v["popular"]), 3)
            self.assertNotIn("guide", v)
            self.assertNotIn("popular_carries", s)
            s = dict(board(), confirmed_route="tftez:431007", patch="unrelated")
            self.assertNotIn("guide", d.intent(s))
            self.assertNotIn("guide_keep", s)

    def test_guide_delivery_and_unlock(self):
        with DuplexSession() as d:
            s = dict(board(), confirmed_route="tftez:431007")
            v = d.intent(s)
            self.assertIn("珠光护手", s["item_goals"]["凯尔"])
            self.assertEqual(s["guide_positions"]["凯尔"], "r4c1")
            self.assertTrue(s["guide_augments"])
            self.assertEqual(v["macro"]["control"]["profile"], 8)
            from pathlib import Path

            sink = {}
            for _ in range(2):
                publish(
                    self.p,
                    s,
                    v,
                    Path("."),
                    lambda path, z: sink.setdefault(path.name, []).append(z),
                )
            self.assertEqual(len(sink["shop_policy.json"]), 1)
            self.assertEqual(
                sink["lineup_guide.json"][0]["guide"]["id"], "tftez:431007"
            )
            self.assertTrue(sink["round_review.json"][0]["alerts"])
            self.assertNotIn("guide", d.intent(dict(board(), confirmed_route=False)))
            self.assertNotIn(
                "guide", d.intent(dict(board(), confirmed_route="unknown"))
            )

    def test_ziggs(self):
        s = dict(board(), confirmed_route="tftez:431007")
        with DuplexSession() as d:
            d.intent(s)
        rows = gear(s)["allocations"]
        v = next(v for v in rows if v.get("rotation"))
        self.assertEqual(
            {(j["name"], j["item"]) for j in v["steps"][1:]},
            {("凯尔", "珠光护手"), ("梅尔", "纳什之牙")},
        )
        self.assertTrue(rotation_start(s, v, 3))
        self.assertFalse(rotation_start(dict(s, conflicts=["r4c7"]), v, 3))
        offer = self.p.select(s, dict(allocations=rows))[0]
        self.assertEqual(offer[2], "redistribute")

    def test_shop(self):
        s = dict(
            board(),
            phase="combat",
            free_seats=["b2"],
            ops=dict(buy=True, roll=True),
            macro_control=dict(profile=8, paid=True),
            lineup_focus=["梅尔", "凯尔", "奥拉夫"],
        )
        table = purchase_table(s, [])
        self.assertIs(table, purchase_table(dict(s, shop=["-"] * 5), []))
        job = self.p.select(s, {})[0][0]
        self.assertEqual(job["kind"], "roll")
        self.assertFalse(valid(dict(kind="roll"), s))
        for change in [
            dict(ops={}),
            dict(shop=["?"] * 5),
            dict(free_seats=[]),
            dict(seconds_left=2),
            dict(gold=54),
            dict(locked=True),
        ]:
            self.assertIsNone(self.p.select(dict(s, **change), {})[0], change)
        s["shop"][3] = "梅尔"
        self.assertEqual(self.p.select(s, {})[0][0]["kind"], "buy")
        self.assertEqual(table["凯尔"]["priority"], 0)
        self.assertEqual(table["奥拉夫"]["goal"], 1)

    def test_duel(self):
        s = dict(
            board(),
            phase="combat",
            stage="5-6",
            health=51,
            gold=15,
            level=9,
            alive_count=2,
            free_seats=["b2"],
            ops=dict(buy=True, roll=True),
            macro_control=dict(profile=8, paid=True, floor=40),
            lineup_focus=["梅尔"],
        )
        s["roster"]["b1"] = piece("梅尔")
        self.assertEqual(self.p.select(s, {})[0][0]["kind"], "roll")
        self.assertIsNone(self.p.select(dict(s, alive_count=5), {})[0])
        self.p.floor = 13
        self.assertIsNone(self.p.select(s, {})[0])
        self.p.floor = 0
        s["ops"]["roll"] = False
        s["shop"][2] = "梅尔"
        self.assertEqual(self.p.select(s, {})[0][0]["kind"], "buy")

    def test_interest(self):
        s = dict(snapshot(), gold=39, shop=["-"] * 5)
        s["roster"]["b1"] = piece("卡特琳娜")
        self.assertEqual(surplus_sale(s, [])["src"], "b1")
        self.assertNotEqual((surplus_sale(s, ["卡特琳娜"]) or {}).get("src"), "b1")
        self.assertFalse(surplus_sale(dict(s, gold=41), []))
        self.assertEqual(
            surplus_sale(dict(s, gold=41, new_loot_seats=["b1"]), [])["name"],
            "卡特琳娜",
        )
        s["roster"]["b1"]["gear"] = ["日炎斗篷"]
        self.assertNotEqual((surplus_sale(s, []) or {}).get("src"), "b1")

    def test_parts(self):
        s = dict(board(), item_goals={"凯尔": ["鬼索的狂暴之刃"]}, items=["反曲之弓"])
        self.assertIn("反曲之弓", protected_parts(s))
        self.assertGreater(
            budget_for_item(s, 55, s["items"], "凯尔", "鬼索的狂暴之刃"), 55
        )
        self.assertLess(budget_for_item(s, 55, s["items"], "吉格斯", "纳什之牙"), 55)
        self.assertFalse(protected_parts(dict(s, health=11)))

    def test_positions(self):
        def score(t, c):
            return _objective(
                {t: piece("约里克", 2), c: piece("凯尔", 2)},
                None,
                {"凯尔", "约里克"},
                {"凯尔": "r4c1", "约里克": "r1c4"},
            )

        self.assertLess(score("r1c4", "r4c1"), score("r1c7", "r4c4"))

    def test_carousel_scope(self):
        s = dict(board(), stage="4-4", phase="unknown")
        self.p.draft.stage = "4-4"
        self.p.draft_view = dict(decision="move", move=[802, 560], reason="test")
        j = self.p.select(s, {})[0][0]
        self.assertEqual(j["kind"], "walk")
        self.assertFalse(valid(j, dict(s, stage="4-5")))
        self.assertFalse(valid(j, dict(s, user_takeover=True)))
