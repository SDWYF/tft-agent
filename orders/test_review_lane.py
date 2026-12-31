"""No game, input, or network. The fake clock is advanced by the test."""

import unittest
from .review_lane import ReviewLane
from .observation_clock import StableShop


class StrategyTests(unittest.TestCase):
    def setUp(self):
        self.lane = ReviewLane(ttl_ms=200)
        self.addCleanup(self.lane.close)
        self.s = dict(
            mode="normal",
            stage="3-2",
            phase="combat",
            level=5,
            gold=46,
            health=75,
            xp=12,
            roster={"r1c4": dict(name="安妮", stars=1, gear=[])},
            items=["锁子甲", "巨人腰带"],
            shop=["-"] * 5,
        )

    def test_no_wait_or_multiple_requests(self):
        r = self.lane.observe(self.s, now_ms=10)
        self.assertTrue(r["ask"])
        note = self.lane.ticket()
        self.assertTrue(note["advisory_only"])
        self.assertFalse(r["timing"]["requires_strategy_reply"])
        for i in range(11, 16):
            self.assertFalse(
                self.lane.observe(dict(self.s, seconds_left=42 - i), now_ms=i)["ask"]
            )
        other = dict(
            self.s, phase="prepare", shop=["安妮", "安妮", "艾克", "凯隐", "纳尔"]
        )
        a = self.lane.observe(other, now_ms=17)
        self.assertIsNotNone(a["owner"])
        self.assertFalse(self.lane.submit(dict(id=note["id"], text="过期"), now_ms=18))
        self.assertEqual(self.lane.observe(other, now_ms=19)["event"], "same_proposal")

    def test_valid_note_is_never_a_command(self):
        a = self.lane.observe(self.s, now_ms=10)
        q = dict(id=self.lane.ticket()["id"], text="只作复盘", queue=["invalid"])
        self.assertTrue(self.lane.submit(q, now_ms=90))
        self.assertFalse(self.lane.submit(q, now_ms=92))
        b = self.lane.observe(self.s, now_ms=99)
        self.assertEqual(b["strategy_note"]["text"], "只作复盘")
        self.assertEqual(a["queue"], b["queue"])
        self.assertNotIn("strategy_note", self.lane.observe(self.s, now_ms=240))

    def test_out_of_order_and_expired(self):
        self.lane.observe(self.s, now_ms=200)
        note = self.lane.ticket()
        self.assertEqual(self.lane.observe(self.s, now_ms=195)["event"], "discard")
        self.assertFalse(self.lane.submit(dict(id=note["id"], text="延迟"), now_ms=410))

    def test_pause_cancels_old_request(self):
        self.lane.observe(self.s, now_ms=5)
        n = self.lane.ticket()
        a = self.lane.observe(self.s, now_ms=9, gate=dict(paused=True))
        self.assertFalse(a["queue"])
        self.assertIsNone(self.lane.ticket())
        self.assertFalse(self.lane.submit(dict(id=n["id"], text="延迟"), now_ms=15))

    def test_resident_batch_returns_only_current_proposal(self):
        from .stream import Resident
        import json

        x = Resident()
        self.addCleanup(x.close)
        req = dict(cmd="review", game_id="a", states=[self.s] * 3)
        a = x.request(req)
        self.assertEqual(a["events"], {"forecast": 3})
        reply = dict(
            cmd="review_reply",
            game_id="a",
            answer=dict(id=a["review_request"]["id"], text="核实后排"),
        )
        self.assertFalse(x.request(dict(reply, game_id="b"))["accepted"])
        self.assertTrue(x.request(reply)["accepted"])
        self.assertEqual(x.request(req)["note"]["text"], "核实后排")
        b = x.request(
            dict(req, states=[dict(self.s, phase="prepare"), dict(self.s, paused=True)])
        )
        self.assertEqual(b["queue"], [])
        self.assertIsNone(b["note"])
        self.assertIsNone(b["review_request"])
        self.assertNotIn("book", json.dumps(b))
        with self.assertRaises(ValueError):
            x.request(dict(req, game_id="b"))
        x.request({"cmd": "reset"})
        self.assertFalse(x.request(reply)["accepted"])
        self.assertIsNotNone(x.request(dict(req, game_id="b"))["review_request"])


class ShopClockTests(unittest.TestCase):
    def test_coalesce_out_of_sync_gold_or_slot(self):
        s = dict(
            round="1-3",
            level=2,
            gold=4,
            phase="prepare",
            shop=["佐伊", "-", "-", "-", "-"],
        )
        final = dict(s, gold=3, shop=["-"] * 5)
        for midway in (dict(s, gold=3), dict(s, shop=final["shop"])):
            c = StableShop()
            c.consume(s, 0)
            c.consume(s, 33)
            self.assertIsNone(c.consume(midway, 100))
            self.assertIsNone(c.consume(midway, 133))
            self.assertTrue(c.awaiting_confirmation)
            self.assertIsNone(c.consume(final, 200))
            e = c.consume(final, 233)
            self.assertEqual(e["possible_purchase"], "佐伊")
            self.assertEqual(e["elapsed_ms"], 133)
            self.assertFalse(c.awaiting_confirmation)
        c = StableShop()
        c.consume(s, 0)
        c.consume(s, 33)
        c.consume(midway, 100)
        self.assertTrue(c.consume(midway, 300)["needs_recheck"])

    def test_single_slot_and_price_are_both_required(self):
        s = dict(
            round="1-3",
            level=2,
            gold=4,
            phase="prepare",
            shop=["佐伊", "凯隐", "-", "-", "-"],
        )
        for cash, mask, expected in (
            (3, ["-", "凯隐"], "佐伊"),
            (2, ["-", "凯隐"], None),
            (3, ["-", "-"], None),
        ):
            c = StableShop()
            c.consume(s, 0)
            c.consume(s, 100)
            new = dict(s, gold=cash, shop=mask + ["-"] * 3)
            c.consume(new, 200)
            self.assertIsNone(c.consume(dict(new, paused=True), 300))
            self.assertIsNone(c.consume(new, 400))
            self.assertEqual(c.consume(new, 500)["possible_purchase"], expected)

    def test_flicker_included_in_elapsed(self):
        c = StableShop()
        s = dict(
            round="4-1", level=7, gold=66, phase="prepare", shop=["加里奥"] + ["-"] * 4
        )
        half = dict(s, shop=["-"] * 5)
        final = dict(half, gold=63)
        for i, q in enumerate([s, s, half, half, s, s, final]):
            c.consume(q, i * 33)
        self.assertTrue(c.awaiting_confirmation)
        r = c.consume(final, 231)
        self.assertEqual(r["elapsed_ms"], 165)
        self.assertEqual(r["stable_ms"], 33)
        self.assertEqual(r["possible_purchase"], "加里奥")

    def test_receipt_must_be_stable(self):
        c = StableShop()
        s = dict(
            round="1-3",
            level=2,
            gold=3,
            shop=["烬", "安妮", "-", "-", "-"],
            phase="prepare",
        )
        self.assertIsNone(c.consume(s, 5))
        self.assertEqual(c.consume(s, 105)["gold"], 3)
        self.assertIsNone(c.consume(s, 205))
        a = dict(s, shop=["烬", "-", "-", "-", "-"], gold=1)
        self.assertIsNone(c.consume(a, 210))
        self.assertIsNone(c.consume(dict(a, phase="unknown"), 220))
        self.assertIsNone(c.consume(a, 310))
        self.assertIsNone(c.consume(a, 900))
        self.assertEqual(c.consume(a, 990)["changed"], [2])
        self.assertIsNone(c.consume(s, 890))
        self.assertIsNone(c.consume(dict(s, round="1-4"), 1100))
        self.assertIsNone(c.consume(dict(s, round="1-4"), 1200)["gold_delta"])
