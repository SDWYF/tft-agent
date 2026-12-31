"""No game window. Exercise the ordinary session and the disconnected standard port."""

import json
from unittest import TestCase
from unittest.mock import Mock, patch
from concurrent.futures import Future
from .commander_bridge import Advice, ReplyBox
from .duplex import DuplexSession
from .standard_port import StandardPort
from .test_postgame08 import board, piece


def scenario():
    s = board()
    s.update(
        gold=85,
        health=35,
        items=["石像鬼石板甲"],
        macro_control={"paid": True, "floor": 30},
        lineup_focus=["希瓦娜"],
        stage="5-3",
    )
    s["roster"]["r1c5"] = piece("希瓦娜")
    info = dict(
        tank=dict(pos="r1c5", name="希瓦娜", stars=1, complete=[]), target=["希瓦娜"]
    )
    view = dict(
        allocations=[
            dict(
                score=70,
                steps=[
                    dict(kind="equip", pos="r1c5", name="希瓦娜", item="石像鬼石板甲")
                ],
            )
        ]
    )
    return s, info, view


class Integration(TestCase):
    def setUp(self):
        self.s, self.info, self.view = scenario()
        self.a = Advice("test")
        self.addCleanup(self.a.close)
        self.p = StandardPort(Mock())
        self.addCleanup(self.p.close)
        self.p.enabled = {"roll", "equip", "buy"}
        self.p.stable = 3

    def feed(self, stage, hp, t, **kw):
        for i in range(12):
            s = dict(self.s, stage=stage, health=hp, pts=t + i / 10, **kw)
            self.a.observe(s, self.info)
        return s

    def pending(self):
        self.feed("5-1", 58, 1)
        state = self.feed("5-2", 46, 32)
        ticket = state["commander"]["pending"]
        return dict(
            game="test",
            id=ticket["id"],
            at=43,
            advice="先检查主坦",
            stop="条件变化就停",
        )

    def test_real_port_competition(self):
        self.pending()
        self.assertEqual(self.p.select(self.s, self.view)[0][0]["kind"], "roll")
        s = self.feed("5-3", 35, 65)
        self.assertEqual(s["commander"]["used"], 2)
        self.assertEqual(self.p.select(s, self.view)[0][0]["kind"], "equip")
        for change in [
            dict(verified_free=True),
            dict(items=[]),
            dict(conflicts=["r1c5"]),
        ]:
            self.assertEqual(
                self.p.select(dict(s, **change), self.view)[0][0]["kind"], "roll"
            )
        self.assertFalse(self.p.device.send.called)

    def test_director_budget_and_late_reply(self):
        ticket = self.pending()
        self.a.observe(dict(self.s, stage="5-2", pts=43), self.info, ticket)
        s = self.feed("5-3", 35, 62, commander_floor=83)
        self.assertEqual(s["commander"]["review"]["source"], "会话意见")
        self.assertEqual(s["commander"]["review"]["cap"], 2)
        self.assertEqual(s["macro_control"], self.s["macro_control"])
        self.assertFalse(self.a.core.reply(ticket, now=65))
        s["pts"] += 0.1
        s["gold"] -= 1
        self.a.observe(s, self.info)
        self.assertNotIn("stabilize", s)
        self.assertIn("notice", s["commander"])
        self.assertNotIn("review", s["commander"])

    def test_change_and_pause(self):
        ticket = self.pending()
        self.a.observe(dict(self.s, stage="5-2", pts=43), self.info, ticket)
        s = self.feed("5-3", 35, 62, items=["反曲之弓"])
        self.assertEqual(s["commander"]["review"]["source"], "本地规则")
        self.assertTrue(any(e["kind"] == "重算" for e in self.a.core.events))
        self.a.observe(dict(s, pts=65, commander_paused=True), self.info)
        self.assertIsNone(self.a.active)

    def test_dense_stream_limit_and_reset(self):
        for i, (stage, hp) in enumerate(
            zip(
                ["4-1", "4-2", "4-3", "4-5", "4-6", "4-7", "5-1", "5-2", "5-3"],
                [100, 88, 75, 63, 50, 39, 22, 15, 4],
            )
        ):
            self.feed(stage, hp, 30 * i)
        self.assertEqual(len(self.a.core.history), 9)
        self.assertEqual(
            self.a.core.triggers, {"4": ["4-2", "4-3"], "5": ["5-1", "5-2"]}
        )
        self.assertIsNone(self.a.core.plan)

    def test_cancelled_plan_retains_second_slot(self):
        self.pending()
        self.feed("5-3", 46, 62)
        self.assertEqual(self.a.core.triggers["5"], ["5-2"])
        self.assertNotIn("stabilize", self.feed("5-5", 42, 120))
        s = self.feed("5-6", 24, 165)
        self.assertEqual(s["commander"]["review"]["kind"], "低血预警")
        self.assertEqual(self.a.core.triggers["5"], ["5-2", "5-6"])

    def test_away_invalid_and_stopped(self):
        for c in [
            dict(own_board=False),
            dict(mode="trial"),
            dict(commander_busy=True),
            dict(stale=True),
            dict(choice=True),
        ]:
            self.feed("5-1", 20, 1, **c)
        self.assertFalse(self.a.core.history)
        ticket = self.pending()
        self.a.observe(dict(self.s, pts=44, paused=True), self.info)
        self.assertFalse(self.a.core.reply(ticket, now=45))
        self.assertIsNone(self.a.core.plan)

    def test_async_missing_reply(self):
        self.pending()
        self.a.box = ReplyBox(None)
        self.a.box.future = Future()
        s = self.feed("5-3", 35, 62)
        self.assertEqual(s["commander"]["review"]["source"], "本地规则")
        self.assertFalse(self.a.box.future.done())
        self.assertEqual(self.p.select(s, self.view)[0][0]["kind"], "equip")

    def test_actual_main_loop(self):
        with DuplexSession() as d:
            for i, hp in enumerate([65, 55, 35]):
                for j in range(2):
                    s = dict(
                        self.s, stage=f"5-{i + 1}", health=hp, pts=40 * i + j * 1.2
                    )
                    info = d.intent(s)
            self.assertIn("macro", info)
            self.assertEqual(d.adviser.core.triggers["5"], ["5-2", "5-3"])
            self.assertIn("review", s["commander"])
            json.dumps(s["commander"], ensure_ascii=False)

    def test_quiet_stage_one_note_only(self):
        for i in (1, 2, 3, 5, 6, 7):
            s = self.feed(f"2-{i}", 93, 40 * i)
            self.assertNotIn("stabilize", s)
        self.assertEqual(self.a.core.triggers["2"], ["2-6"])
        self.assertEqual([e["kind"] for e in self.a.core.events], ["阶段小结"])
        self.assertIsNone(self.a.core.plan)

    def test_off_switch(self):
        with patch.dict("os.environ", TFT_COMMANDER="0"):
            a = Advice()
            a.observe(self.s, self.info)
            self.assertIsNone(a.core.last)
            a.close()
