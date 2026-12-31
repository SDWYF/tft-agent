"""Offline checks. No model process or real input is used by these unit tests."""

from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import time, sleep, monotonic
from unittest import TestCase
from unittest.mock import Mock, patch
from .background_control import context, compile_plan, following, ready
from .relay_preflight import case, piece, BASE
from .specialists import POOL, cards
from . import standard_port as sp


def answer(b):
    return dict(
        now=b["可执行"][0],
        next="慢搜",
        route="沿用",
        core=(b["候选主力"] or ["沿用"])[0],
        floor=b["留金选项"][0],
    )


def sample(rid):
    lv, main, side, tank, _, bridge, *_ = POOL[rid]
    units = list(dict.fromkeys([main, side, tank, *bridge.split()]))
    s = case("search")
    s.update(
        stage="4-2",
        health=68,
        gold=75,
        level=lv,
        phase="combat",
        roster={f"r{i//7+1}c{i%7+1}": piece(n) for i, n in enumerate(units[:lv])},
    )
    return s


class BackgroundTests(TestCase):
    def setUp(self):
        td = TemporaryDirectory(dir=BASE)
        self.addCleanup(td.cleanup)
        ctx = patch.object(sp, "D", Path(td.name))
        ctx.start()
        self.addCleanup(ctx.stop)
        self.p = sp.StandardPort(Mock())
        self.addCleanup(self.p.close)
        self.s = case("search")
        self.s["phase"] = "combat"

    def start(self, model=answer):
        self.p.enable_background(model)
        self.b = self.p.background
        self.p.plan_ahead(self.s, {})

    def finish(self):
        until = monotonic() + 2
        while self.b.busy and monotonic() < until:
            self.b.poll(self.p, self.s)
            sleep(0.002)
        self.assertFalse(self.b.busy)

    def test_all_five_candidates_and_levels(self):
        for rid in (
            "tftez:431010",
            "tftez:431022",
            "tftez:431007",
            "tftez:431014",
            "tftez:431001",
        ):
            level, main, *_ = POOL[rid]
            s = sample(rid)
            b = context(s, {}, [])
            self.assertEqual(len(b["专精候选"]), 18)
            self.assertEqual((b["专精"], b["搜牌等级"]), (rid, level))
            self.assertIn(main, b["主装"])
            plan, _ = compile_plan(b, answer(b), s, 1)
            self.assertEqual(plan["route_id"], rid)
            self.assertIn(main, plan["shop"]["must_buy"])

    def test_openers_preserve_two_lines_without_reroll(self):
        s = sample("tftez:431014")
        s.update(
            stage="2-2",
            level=4,
            gold=13,
            roster={"b1": piece("安妮"), "r1c1": piece("安妮")},
        )
        b = context(s, {}, [])
        self.assertEqual(len(b["开局过渡"]), 2)
        plan, _ = compile_plan(b, answer(b), s, 1)
        self.assertNotIn("route_id", plan)
        self.assertEqual(plan["shop"]["target_stars"]["安妮"], 2)
        self.assertEqual(plan["shop"]["roll_limit"], 0)

    def test_unknown_patch_no_guide(self):
        self.assertFalse(cards(dict(self.s, patch="other")))
        self.assertFalse(cards(dict(self.s, set="S20")))
        self.assertFalse(ready(dict(self.s, health=0)))

    def test_close_to_three_at_seven(self):
        s = sample("tftez:431010")
        s.update(level=7, stage="4-6")
        k = next(k for k, p in s["roster"].items() if p["name"] == "伊芙琳")
        s["roster"].update(
            {k: piece("伊芙琳", 2), "b1": piece("伊芙琳", 2), "b2": piece("伊芙琳")}
        )
        b = context(s, {}, [])
        self.assertEqual(b["搜牌等级"], 7)
        self.assertEqual(b["目标星级"]["伊芙琳"], 3)
        self.assertEqual(b["候选主力"][0], "伊芙琳")

    def test_promote_next_then_resolve_again(self):
        self.start()
        self.finish()
        self.assertEqual(self.b.owned, 1)
        self.s.update(stage="5-6", phase="prepare")
        self.b.poll(self.p, self.s)
        self.assertEqual(self.b.counts["advance"], 1)
        self.assertEqual(self.p.strategy.plan["until_stage"], "5-6")
        self.assertEqual(following("1-4"), "2-1")
        self.assertEqual(following("4-7"), "5-1")

    def test_pending_calls_coalesce_and_drop_stale(self):
        go = Event()
        self.addCleanup(go.set)
        self.start(lambda b: (go.wait(2), answer(b))[1])
        for _ in range(200):
            self.p.plan_ahead(self.s, {})
        self.assertEqual(self.b.counts["request"], 1)
        self.s["level"] += 1
        go.set()
        self.finish()
        self.assertEqual(self.b.counts["discard"], 1)
        self.assertIsNone(self.p.strategy.plan)

    def test_late_reply_respects_manual_plan(self):
        self.start()
        self.p.request(
            dict(
                id="manual",
                time=time(),
                strategy=dict(version=7, until_stage="6-1", floor=44),
            )
        )
        self.finish()
        self.assertEqual(self.p.strategy.plan["floor"], 44)
        self.p.request(
            dict(id="stop", time=time(), strategy=dict(version=8, cancel=True))
        )
        self.assertFalse(self.b.allowed(self.p, self.s))

    def test_after_budget_no_refresh_reset(self):
        b = context(self.s, {}, [])
        p, mode = compile_plan(b, answer(b), self.s, 2, used=47)
        self.assertEqual((mode, p["shop"]["roll_limit"]), ("抢救", 3))
        p, _ = compile_plan(b, answer(b), self.s, 3, used=50)
        self.assertEqual(p["shop"]["roll_limit"], 0)

    def test_stale_next_falls_back_without_freezing(self):
        self.start()
        self.finish()
        self.s.update(stage="5-6", health=65)
        self.b.poll(self.p, self.s)
        self.assertEqual(self.b.counts["fallback"], 1)
        self.assertIsNone(self.p.strategy.plan)

    def test_block_untrusted_reply(self):
        self.start(lambda b: dict(answer(b), jobs=["f 10"]))
        self.finish()
        self.assertEqual(self.b.counts["error"], 1)
        self.assertIsNone(self.p.strategy.plan)

    def test_income_preserved_when_unlocking_xp(self):
        s = sample("tftez:431001")
        s.update(level=8, xp=64, xp_needed=68, gold=80)
        b = context(s, {}, [])
        reply = dict(answer(b), now="存钱")
        self.assertTrue(compile_plan(b, reply, s, 1)[0]["allow_level"])
        self.assertFalse(compile_plan(b, reply, dict(s, gold=49), 1)[0]["allow_level"])

    def test_bridge_does_not_bind_level_to_missing_carry(self):
        s = sample("tftez:431014")
        s["level"] = 7
        b = context(s, {}, [])
        p, _ = compile_plan(b, dict(answer(b), now="升级"), s, 1)
        self.assertTrue(p["allow_level"])
        self.assertFalse(p["shop"]["must_buy"])
        self.assertEqual(p["shop"]["roll_limit"], 0)
