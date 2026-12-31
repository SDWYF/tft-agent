from unittest import TestCase
from unittest.mock import patch, Mock
from .test_postgame08 import board, piece
from .receipt_lane import MergeWatch, decisive
from .round_coach import trade_plan, purchase_table
from .match_rules import release
from .standard_port import StandardPort, valid
from .positioning import propose


class Local(TestCase):
    def test_fast_receipts(self):
        a = board()
        a.update(shop=["佐伊"] * 5, gold=40)
        after = dict(a, shop=["卡蜜尔"] * 5, gold=38)
        self.assertTrue(decisive(a, after, dict(kind="roll"), "new_shop", None))
        for delta in (
            dict(health=0, phase="result"),
            dict(gold=40),
            dict(paused=True),
            dict(shop=["佐伊"] * 4 + ["安妮"]),
            dict(shop=["?"] * 5),
        ):
            self.assertFalse(decisive(a, dict(after, **delta), {}, "new_shop", None))
        b = dict(a, shop=["-"] + ["佐伊"] * 4, gold=39, loc=dict(a["loc"], b2=(85, 77)))
        job = dict(kind="buy", name="佐伊", slot=1)
        self.assertTrue(decisive(a, b, job, "new_seat", None))
        self.assertFalse(decisive(a, dict(b, gold=38), job, "arrival", None))
        self.assertFalse(decisive(a, b, job, "paid_only", None))
        with patch("orders.receipt_lane.clear_seats", return_value=["b2"]):
            self.assertTrue(
                decisive(
                    b,
                    dict(a, shop=b["shop"]),
                    dict(src="b2", expected_price=1),
                    "sold",
                    1,
                )
            )
            self.assertFalse(
                decisive(b, a, dict(src="b2", expected_price=1), "sold", 1)
            )

    def pair(self):
        a = board()
        a["roster"]["r1c5"] = piece("希瓦娜", 1, "振奋盔甲")
        a["roster"]["b2"] = piece("希瓦娜")
        w = MergeWatch()
        w.arm(a, dict(kind="buy", name="希瓦娜"), 1)
        return a, w

    @patch("orders.receipt_lane.clear_seats", return_value=["b2"])
    def test_delayed_merge(self, _):
        s, w = self.pair()
        self.assertFalse(w.apply(s, 1, 1.5))
        self.assertTrue(w.apply(s, 1, 1.6))
        self.assertEqual(s["roster"]["r1c5"], piece("希瓦娜", 2, "振奋盔甲"))
        self.assertNotIn("b2", s["roster"])
        self.assertFalse(w.apply(s, 1, 1.9))

    @patch("orders.receipt_lane.clear_seats", return_value=["b2"])
    def test_do_not_credit_extra_arrival_or_changed_seat(self, _):
        for kw in (
            dict(stage="6-1"),
            dict(phase="combat"),
            dict(paused=True),
            dict(own_board=False),
            dict(uncertain=["b2"]),
            dict(anvil_slots=["b2"]),
        ):
            s, w = self.pair()
            s.update(kw)
            for now in (1.2, 1.35, 7.5):
                self.assertFalse(w.apply(s, 1, now))
        s, w = self.pair()
        s["loc"]["b7"] = (95, 80)
        for now in (1.2, 1.35):
            self.assertFalse(w.apply(s, 1, now))
        s, w = self.pair()
        s["roster"]["b2"] = piece("佐伊")
        for now in (1.2, 1.35):
            self.assertFalse(w.apply(s, 1, now))

    def test_partial_shop(self):
        s = dict(
            board(),
            shop=["?", "希瓦娜", "佐伊", "佐伊", "佐伊"],
            lineup_focus=["希瓦娜"],
            ops={"buy": True},
            bench_clear_slots=3,
        )

        def offer(v):
            return trade_plan(v, purchase_table(v, []), 0, {"buy", "roll"})

        self.assertTrue(offer(s)["follow_purchase"])
        self.assertIsNone(offer(dict(s, bench_clear_slots=1)))
        self.assertIsNone(offer(dict(s, shop=["?"] + ["佐伊"] * 4, verified_free=True)))

    def test_interest_package(self):
        s = dict(
            board(),
            gold=16,
            level=8,
            ops=dict(sell=True, seats=["b1", "b2"]),
            guide_units=[
                "安妮",
                "布隆",
                "金克丝",
                "加里奥",
                "希瓦娜",
                "梅尔",
                "卢锡安",
            ],
        )
        s["roster"].update(b1=piece("卡蜜尔"), b2=piece("贾克斯"))
        s["loc"].update(b1=(50, 100), b2=(123, 100))
        job = release(s, [])
        self.assertTrue(valid(job, s))
        self.assertFalse(release(s, ["贾克斯"]))
        s["roster"].pop(job["src"])
        s["loc"].pop(job["src"])
        s["gold"] += 2
        self.assertTrue(release(s, []))
        s["gold"] = 20
        self.assertFalse(release(s, []))

    def test_carry_swap(self):
        s = dict(
            board(),
            level=3,
            guide_carries=["金克丝"],
            guide_units=["金克丝", "卢锡安", "安妮"],
            lineup_focus=["金克丝"],
        )
        s["roster"] = dict(
            r1c4=piece("安妮", 2),
            r4c1=piece("卢锡安"),
            r4c5=piece("巴德"),
            b3=piece("金克丝"),
        )
        from .tactic_jobs import board as compute, job_key

        self.assertEqual(propose(s, {})["promote"]["name"], "金克丝")
        self.assertEqual(compute(s)["position"]["promote"]["name"], "金克丝")
        self.assertEqual(
            job_key("formation", s), job_key("formation", dict(s, seconds_left=9))
        )
        self.assertNotEqual(
            job_key("formation", s), job_key("formation", dict(s, seconds_left=3))
        )
        s["roster"]["r4c5"]["gear"] = ["纳什之牙"]
        self.assertFalse(propose(s, {}).get("promote"))

    def test_rolling_budget(self):
        s = dict(
            board(),
            health=21,
            gold=24,
            macro_control=dict(paid=True),
            ops=dict(buy=True),
        )
        p = StandardPort(Mock())
        self.addCleanup(p.close)
        p.stable = 3
        p.trade_count = 9
        p.enabled = {"roll"}
        q = {"queue": [dict(kind="roll", cost=2, urgent_market=160)]}
        self.assertEqual(p.select(s, q)[0][0]["kind"], "roll")
        p.floor = 23
        self.assertFalse(p.select(s, q)[0])
        p.floor = 0
        p.trade_count = 14
        self.assertFalse(p.select(s, q)[0])

    def test_no_temporary_without_slot(self):
        from .positioning import preview_purchase

        s = board()
        j = dict(kind="buy", name="永恩", action="temporary")
        self.assertFalse(preview_purchase(s, j, {"buy", "move"}))
        s["level"] = 9
        self.assertTrue(preview_purchase(s, j, {"buy", "move"}))
        self.assertFalse(preview_purchase(dict(s, seconds_left=2), j, {"buy", "move"}))

    def test_emergency_reserve(self):
        s = board()
        s.update(
            guide_units=[p["name"] for p in s["roster"].values()],
            health=20,
            gold=12,
            ops=dict(sell=True, seats=["b4"]),
        )
        s["roster"]["b4"] = piece("永恩")
        s["loc"]["b4"] = (45, 80)
        self.assertEqual(release(s, [])["src"], "b4")
        self.assertFalse(release(s, ["永恩"]))
        self.assertFalse(release(dict(s, gold=51), []))
        self.assertFalse(release(dict(s, ops={}), []))
