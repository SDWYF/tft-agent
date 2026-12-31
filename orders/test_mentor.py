"""Checks for evidence-limited learning and independent standard game actions."""

from unittest import TestCase
from unittest.mock import Mock
from .adviser_gap import unit
from .tactic_jobs import market, job_key, gear
from .tempo import shortlist
from .standard_port import StandardPort, valid, match_receipt
from .rolling_plan import transition
from .mentor_events import candidate
from .positioning import _objective
from .round_flow import RoundFlow
from orders.macro_plan import StageDirector
from orders.econ_comp import plan


def economy(level=6, stage="3-3", gold=60, hp=70):
    names = ["布隆", "阿木木", "永恩", "伊泽瑞尔", "瑟提", "卢锡安", "凯隐", "烬"]
    roster = {
        f"r{1 if i < 4 else 4}c{i % 4 + 1}": unit(n, 1 if n in ("永恩", "烬") else 2)
        for i, n in enumerate(names[:level])
    }
    roster.update(b1=unit("蕾欧娜", 2))
    return dict(
        mode="normal",
        normal_coordination=True,
        own_board=True,
        set=19,
        phase="prepare",
        stage=stage,
        health=hp,
        level=level,
        gold=gold,
        xp=2,
        xp_needed=36 if level == 6 else 68,
        roster=roster,
        roster_verified=True,
        shop=["-"] * 5,
        items=[],
        plan=dict(core=["永恩", "烬", "蕾欧娜"], target_level=8),
        seconds_left=14,
        step_ms=600,
    )


def inspect(s):
    StageDirector().observe(s, {})
    return plan(s)["economy"]


class TestMentor(TestCase):
    def test_cash_surplus_bank_one_and_no_duplicate(self):
        s = economy()
        e = inspect(s)
        self.assertEqual(e["decision"], "bank_xp")
        self.assertEqual(e["after_level"], 56)
        action = shortlist(s, market(s))[0]
        self.assertTrue(valid(action, s))
        after = transition(s, action)
        self.assertEqual((after["gold"], after["level"], after["xp"]), (56, 6, 6))
        self.assertNotEqual(
            job_key("market", s), job_key("market", dict(s, xp_banked=True))
        )
        self.assertFalse(inspect(dict(s, xp_banked=True))["bank_xp"])
        self.assertEqual(
            match_receipt(s, dict(after, loc={}), action, None)[0], "banked_xp"
        )
        self.assertIsNone(match_receipt(s, dict(after, loc={}, gold=57), action, None))

    def test_protect_liquidity_and_early_reroll(self):
        for change in [
            dict(health=30),
            dict(reserve=59),
            dict(xp=34),
            dict(xp=None),
            dict(gold=57),
            dict(shop=["?"] * 5),
            dict(plan={"reroll": True, "core": ["伊泽瑞尔"]}),
        ]:
            self.assertFalse(inspect(dict(economy(), **change))["bank_xp"], change)

    def test_near_three_star_tighter_budget(self):
        s = economy(stage="4-2", gold=42)
        s["plan"] = dict(core=["伊泽瑞尔"], reroll=True)
        s["roster"].update(b2=unit("伊泽瑞尔", 2))
        self.assertEqual(inspect(s)["refresh_limit"], 0)
        s["roster"]["b3"] = unit("伊泽瑞尔")
        self.assertGreater(inspect(s)["refresh_limit"], 0)
        self.assertGreaterEqual(inspect(s)["reserve"], 30)
        self.assertEqual(inspect(dict(s, reserve=41))["refresh_limit"], 0)

    def test_fast_eight_spends_only_on_unfinished_cores(self):
        s = economy(8, "4-1", 34)
        self.assertTrue(inspect(s)["tempo"]["targeted_search"])
        self.assertEqual(inspect(s)["decision"], "roll")
        self.assertEqual(inspect(dict(s, gold=25))["refresh_limit"], 0)
        for p in s["roster"].values():
            p["stars"] = 2
        self.assertFalse(inspect(s)["tempo"]["targeted_search"])
        self.assertFalse(inspect(s)["refresh_limit"])

    def test_early_tank_and_backline_item(self):
        s = economy()
        s.update(
            roster={"r1c4": unit("布隆", 2, ["日炎斗篷"]), "r2c4": unit("阿木木", 2)},
            items=["锁子甲", "负极斗篷"],
        )
        best = gear(s)["allocations"][0]
        self.assertEqual(
            (best["steps"][0]["pos"], best["name"]), ("r1c4", "石像鬼石板甲")
        )
        s.update(
            roster={"r4c5": unit("伊泽瑞尔", 2, ["朔极之矛"])},
            items=["无用大棒", "反曲之弓"],
        )
        self.assertGreaterEqual(gear(s)["allocations"][0]["score"], 52)

    def test_screened_carry_and_no_pingpong(self):
        base = {"r1c4": unit("阿木木"), "r3c4": unit("艾希", 2, ["鬼索的狂暴之刃"])}
        self.assertLess(_objective(base, None, set()), 4)
        p = StandardPort(Mock())
        self.addCleanup(p.close)
        p.enabled = {"position"}
        p.stable = 3
        s = dict(economy(), roster=base, loc={"r1c4": (401, 150), "r3c4": (401, 215)})
        j = dict(kind="move", name="艾希", src="r3c4", dst="r3c6", gain=5)
        p.last_position = (s["stage"], dict(name="艾希", src="r3c6", dst="r3c4"), None)
        self.assertFalse(list(p.candidates(s, dict(position=j))))
        self.assertTrue(
            list(p.candidates(dict(s, threat_side="left"), dict(position=j)))
        )

    def test_economy_fallback_does_not_execute_preview(self):
        p = StandardPort(Mock())
        self.addCleanup(p.close)
        s = economy(7, "4-2", 52)
        s.update(
            xp=52,
            xp_needed=60,
            shop=["布隆", "阿木木", "伊泽瑞尔", "瑟提", "卢锡安"],
            pts=1,
            geometry_verified=True,
            loc={k: (300, 210) for k in s["roster"]},
        )
        inspect(s)
        with RoundFlow(live_view=True) as flow:
            flow.observe(s, pts_ms=1)
            self.assertTrue(flow.drain())
            v = flow.snapshot()
            self.assertFalse(v.get("errors"))
            self.assertEqual(v["queue"][0]["kind"], "move")
            self.assertEqual(v["independent_market"]["kind"], "level")
            self.assertIsNone(p.select(s, v)[0])
            p.enabled = {"level"}
            self.assertEqual(p.select(s, v)[0][0]["kind"], "level")
            blocked = dict(
                v, independent_market=dict(v["independent_market"], preview=True)
            )
            self.assertIsNone(p.select(s, blocked)[0])
            self.assertIsNone(p.select(dict(s, roster_verified=False), v)[0])

    def test_gold_alone_does_not_label_roll(self):
        b = dict(economy(), round="3-3")
        self.assertIsNone(candidate(b, dict(b, gold=58)))
        self.assertIsNone(candidate(b, dict(b, gold=58, round="3-5")))
        self.assertEqual(candidate(b, dict(b, gold=58, shop=["安妮"] * 5)), "roll")
