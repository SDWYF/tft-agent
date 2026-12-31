"""Cross-scene contracts, with no real device or desktop access."""

from unittest import TestCase
from unittest.mock import Mock
from . import match_rules as mr
from .standard_port import StandardPort, valid, match_receipt
from .round_coach import purchase_table, trade_plan
from .test_postgame07 import piece
from .test_postgame08 import board
from .route_guide import guide
from .local_relay import rotation, rotation_start
from .anvil_lane import Anvils
from .positioning import propose
from .tactic_jobs import gear


class Contracts(TestCase):
    def setUp(self):
        self.p = StandardPort(Mock())
        self.addCleanup(self.p.close)
        self.p.enabled = {"roll", "buy", "move", "sell", "equip", "position"}
        self.p.stable = 4

    def test_buy_continuation(self):
        for seat in ("b1", "b4", "b9"):
            s = dict(
                board(),
                roster={},
                loc={"r4c1": (250, 240)},
                stage="1-3",
                level=2,
                gold=2,
                shop=["瑟提", "瑟提", "瑟提", "佐伊", "凯隐"],
                opening_verified=True,
                roster_verified=False,
                seconds_left=3.2,
            )
            job = self.p.select(s, dict(hold="等待其余名单"))[0][0]
            self.assertEqual(job["name"], "瑟提")
            after = dict(
                s,
                gold=1,
                loc=dict(s["loc"], **{seat: (180, 315)}),
                shop=["-", *s["shop"][1:]],
            )
            outcome, roster = match_receipt(s, after, job, None)
            self.assertIn(outcome, ("new_seat", "arrival"))
            self.p.deploy_next = mr.arrival_deploy(s, job, roster)
            after["roster"] = roster
            step = self.p.select(after, dict(hold="等待其余名单"))[0][0]
            self.assertEqual((step["src"], step["kind"]), (seat, "move"))
            self.assertFalse(valid(step, dict(after, phase="combat")))
            self.assertIsNone(mr.arrival_deploy(s, job, {}))
            self.p.deploy_next = None

    def test_paid_reserve_expires_or_reconciles(self):
        s = dict(
            board(),
            level=9,
            guide_units=["悠米", "安妮"],
            lineup_focus=["悠米", "安妮"],
            roster={k: dict(name="悠米", stars=1) for k in ("r4c3", "b1")},
        )
        self.p.reconcile_paid(s, 11, ("悠米", s["roster"]))
        table = purchase_table(s, [])
        self.assertFalse(table["悠米"]["priority"])
        self.assertTrue(table["安妮"]["priority"])
        self.assertEqual(len(s["roster"]), 2)
        self.p.reconcile_paid(s, 24)
        self.assertTrue(purchase_table(s, [])["悠米"]["priority"])
        self.p.reconcile_paid(s, 25, ("悠米", s["roster"]))
        s["roster"] = {"r4c3": dict(name="悠米", stars=2)}
        self.p.reconcile_paid(s, 26)
        self.assertFalse(s.get("paid_reserve"))
        self.assertEqual(purchase_table(s, [])["悠米"]["owned"], 3)

    def test_free(self):
        s = dict(
            board(),
            active_augments=["投资++", "物尽其用+", "战时补给：反曲之弓"],
            gold=72,
            level=8,
            items=["女神之泪", "反曲之弓"],
            verified_free=True,
            free_rolls=1,
            shop=["瑟提"] * 5,
            lineup_focus=["梅尔"],
        )
        effect = mr.rules(s)
        self.assertEqual(
            (effect["save"], effect["expected_refresh"], effect["needs_clear"]),
            (70, 2, True),
        )
        self.assertTrue(all(a["effect"] for a in effect["contracts"]))
        s["macro_control"] = dict(paid=True, floor=70)
        table = purchase_table(s, [])
        job = trade_plan(s, table, 70, self.p.enabled)
        self.assertTrue(job["free"])
        other = dict(s, shop=["贾克斯"] * 5)
        self.assertEqual(match_receipt(s, other, job, None)[0], "new_shop")
        self.assertFalse(match_receipt(s, s, job, None))
        self.assertIsNone(
            trade_plan(dict(s, verified_free=False), table, 70, self.p.enabled)
        )
        self.assertEqual(mr.rules(dict(s, health=14))["save"], 0)
        self.assertFalse(mr.rules(dict(s, stage="4-7"))["needs_clear"])

    def test_tank_gear(self):
        g = guide("tftez:431014", 9)
        s = dict(
            board(),
            stage="5-7",
            lineup_focus=["希瓦娜"],
            item_goals=g["items"],
            board_complete=True,
            roster={
                "r1c2": piece("安妮", 2, "黎明圣盾", "振奋盔甲", "振奋盔甲"),
                "r1c4": piece("希瓦娜", 2),
            },
            loc={"r1c2": (301, 167), "r1c4": (420, 167)},
            remover_charges=4,
            roster_verified=False,
        )
        plan = rotation(s)
        self.assertTrue(plan)
        self.assertIsNone(rotation_start(s, plan, 4))
        s["verified_donors"] = ["r1c2"]
        self.assertTrue(rotation_start(s, plan, 4))
        noisy = dict(s, conflicts=["b2"], uncertain=["b5"])
        self.assertTrue(rotation_start(noisy, plan, 4))
        self.assertFalse(rotation_start(dict(noisy, uncertain=["r1c4"]), plan, 4))
        self.p.arrivals["b3"] = ("佐伊", 12, 7)
        self.p.stable = 0
        self.p.steady_board = 3
        self.assertEqual(
            self.p.select(noisy, dict(allocations=[plan]))[0][2], "redistribute"
        )
        self.assertIsNone(rotation(dict(s, remover_charges=0)))
        self.p.recent_worn["r1c2"] = ("5-7", 0)
        self.assertIsNone(self.p.select(s, dict(allocations=[plan]))[0])

    def test_recovered_recipe(self):
        p = piece("安妮", 2, "巨人腰带")
        icon = dict(name="振奋盔甲", score=0.94, slot=1)
        self.assertEqual(mr.recover_holder(p, [icon], ["振奋盔甲"]), ["振奋盔甲"])
        self.assertFalse(mr.recover_holder(p, [icon], ["无尽之刃"]))
        self.assertFalse(mr.recover_holder(p, [dict(icon, score=0.78)], ["振奋盔甲"]))

    def test_drop_sale(self):
        g = guide("tftez:431014", 9)
        roster = {
            f"r{1 + i // 7}c{1 + i % 7}": piece(n, 2) for i, n in enumerate(g["units"])
        }
        roster["b6"] = piece("奥拉夫", 2)
        s = dict(
            board(),
            level=9,
            roster=roster,
            guide_units=g["units"],
            loc={k: (1, 2) for k in roster},
        )
        offer = mr.release(s, [])
        self.assertEqual(offer["src"], "b6")
        self.assertTrue(valid(offer, s))
        self.assertFalse(mr.release(s, ["奥拉夫"]))
        self.assertFalse(mr.release(dict(s, roster_verified=False), []))
        roster["b6"]["gear"] = ["锁子甲"]
        self.assertFalse(mr.release(s, []))
        self.assertFalse(valid(offer, s))

    def test_transition(self):
        g = guide("tftez:431014", 5)
        roster = dict(
            r1c2=piece("安妮"),
            r1c4=piece("奥拉夫", 2),
            r1c3=piece("卡蜜尔"),
            r4c1=piece("佐伊", 1, "纳什之牙"),
            r3c3=piece("卢锡安", 1, "无尽之刃"),
            b2=piece("布隆"),
        )
        s = dict(
            board(),
            roster=roster,
            stage="2-7",
            level=5,
            gold=29,
            shop=["-"] * 5,
            guide_units=g["units"],
            guide_positions=g["positions"],
            lineup_focus=["布隆"],
            loc={k: (0, 1) for k in roster},
        )
        self.assertIsNone(mr.release(s, []))
        offer = propose(s, {})
        self.assertEqual(offer["name"], "卡蜜尔")
        for j in (offer, offer["promote"]):
            roster[j["dst"]] = roster.pop(j["src"])
        s["loc"] = {k: (0, 1) for k in roster}
        self.assertEqual(mr.release(s, [])["expected_price"], 2)
        self.assertTrue(propose(s, {})["dst"].startswith("r4"))

    def test_anvil_busy(self):
        a = Anvils()
        s = dict(board(), anvil_slots=["b4"])
        self.assertTrue(a.offer(s)["open_anvil"])
        self.assertFalse(a.offer(dict(s, paused=True)))
        self.assertFalse(a.offer(dict(s, seconds_left=2)))
        self.assertFalse(a.offer(dict(s, loc=dict(s["loc"], b4=(1, 2)))))

    def test_combat_alternative(self):
        s = dict(
            board(),
            phase="combat",
            items=["反曲之弓", "女神之泪"],
            active_augments=["物尽其用+"],
            ops=dict(equip=True, holders=["r4c2"]),
        )
        s["augment_rules"] = mr.rules(s)
        s["roster"]["r4c2"]["gear"] = ["红霸符"]
        result = self.p.select(s, gear(s))[0]
        self.assertTrue(result)
        self.assertEqual(result[0]["pos"], "r4c2")
        self.assertFalse(
            self.p.select(dict(s, ops=dict(equip=True, holders=[])), gear(s))[0]
        )
