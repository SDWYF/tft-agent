"""Replay-only checks for scoped decisions and advisory lifetimes."""

from unittest import TestCase
from unittest.mock import Mock, patch
from .test_coordination import data, unit
from .review_lane import AdvisoryInbox
from .standard_port import StandardPort
from .shop_intent import ShopIntent
from .study_shop_pairs import follows
from .study_shop_speed import verify
import time


class TestResponse(TestCase):
    def setUp(self):
        self.s = data()
        self.s.update(
            phase="prepare",
            shop=["佐伊", "凯隐", "纳尔", "凯隐", "-"],
            stage="1-3",
            gold=3,
            bench_clear_slots=4,
            roster={},
            ops={"buy": True},
            geometry_verified=True,
            seconds_left=12,
            pts=7,
        )
        self.req = dict(
            id="m",
            time=time.time(),
            stage="1-3",
            gold=3,
            shop=self.s["shop"],
            buy_slots=[4, 2],
        )
        self.p = ShopIntent(self.req, 7)

    def test_second_slot_after_receipt(self):
        j = self.p.offer(self.s, 7, 1)
        self.assertEqual(j["slot"], 4)
        self.p.settle(j, "confirmed", "new_seat")
        b = dict(self.s, shop=["佐伊", "凯隐", "纳尔", "-", "-"], gold=2)
        self.assertEqual(self.p.offer(b, 7.5, 1)["slot"], 2)
        self.assertIsNone(self.p.offer(b, 7.5, 2))

    def test_stale_intent_cannot_revive(self):
        for delta in (
            dict(stage="1-4"),
            dict(phase="combat"),
            dict(gold=4),
            dict(shop=["佐伊"] * 5),
            dict(seconds_left=3),
            dict(pending_merge=True),
        ):
            p = ShopIntent(self.req, 7)
            self.assertIsNone(p.offer(dict(self.s, **delta), 7, 0))
            self.assertIsNone(p.offer(self.s, 7.1, 0))

    def test_seats_and_identity(self):
        self.assertIsNone(self.p.offer(dict(self.s, bench_clear_slots=1), 7, 0))
        self.assertIsNone(self.p.offer(dict(self.s, geometry_verified=False), 7.2, 0))
        self.assertIsNone(
            self.p.offer(
                dict(self.s, roster={"b1": unit("凯隐"), "b2": unit("凯隐")}), 7.3, 0
            )
        )
        self.assertFalse(self.p.remaining)

    def test_failure_cancels(self):
        for status, why in (
            ("failed", "late"),
            ("confirmed", "merge"),
            ("confirmed", "paid_only"),
            ("unresolved", "gap"),
        ):
            p = ShopIntent(self.req, 7)
            p.settle(p.offer(self.s, 7, 0), status, why)
            self.assertFalse(p.remaining)

    def test_no_ambiguous_plan(self):
        for slots in [[0], [4, 4], [True], [5], ["2"], [6]]:
            self.assertFalse(ShopIntent(dict(self.req, buy_slots=slots), 7).remaining)
        self.assertFalse(ShopIntent(dict(self.req, jobs=["d"]), 7).remaining)
        self.assertIsNone(self.p.offer(self.s, 12, 0))

    @patch("orders.standard_port.emit")
    def test_never_dispatch_without_permissions_or_during_hold(self, _emit):
        p = StandardPort(Mock())
        self.addCleanup(p.close)
        p.request(self.req)
        self.assertIsNone(p.select(self.s, {})[0])
        p.enabled = {"buy"}
        p.request(dict(self.req, id="c"))
        self.assertIsNone(p.select(self.s, {"hold": "stale"})[0])
        self.assertEqual(p.select(self.s, {})[0][2], "shop_intent")

    def test_advice_ignores_visual_ticks_and_respects_real_changes(self):
        a = AdvisoryInbox()
        state = dict(self.s, request_review=True)
        for n in range(51):
            frame = dict(
                state,
                pts=n,
                pickup_ms=n * 100,
                phase_source="raw",
                clock_raw=40 - n // 10,
                loc={"b1": [n, 315]},
            )
            a.begin(frame, n * 100)
            a.publish(frame, {}, n * 100)
            if n == 0:
                ticket = a.ticket()
        self.assertEqual(a.ticket()["id"], ticket["id"])
        self.assertTrue(a.submit(dict(id=ticket["id"], text="建议"), now_ms=5005))
        self.assertTrue(a.reply)
        a.begin(dict(frame, gold=11), 5100)
        self.assertIsNone(a.reply)

    def test_shop_change_discards_reply(self):
        a = AdvisoryInbox()
        s = dict(self.s, request_review=True)
        a.begin(s, 1)
        a.publish(s, {}, 1)
        t = a.ticket()
        a.begin(dict(s, shop=["凯隐"] * 5), 2)
        self.assertFalse(a.submit(dict(id=t["id"], text="stale"), now_ms=4))

    def test_hold_and_safety_still_invalidate(self):
        a = AdvisoryInbox()
        s = dict(self.s, request_review=True)
        a.begin(s, 1)
        a.publish(s, {}, 1)
        a.begin(s, 2, dict(paused=True))
        self.assertIsNone(a.ticket())

    def test_no_inferred_trade_from_darkness_or_unrelated_shop(self):
        a = dict(shop=self.s["shop"], gold=3, round="1-3")
        b = dict(a, shop=["佐伊", "凯隐", "纳尔", "-", "-"])
        self.assertIsNone(verify([a, a, b, b], 3))
        b["gold"] = 2
        event = verify([a, a, b, b], 3)
        self.assertEqual(event["slot"], 4)
        event["time"] = 3
        self.assertFalse(follows(event, dict(event, time=4, gold=2)))
        self.assertTrue(follows(event, dict(event, shop=b["shop"], time=4, gold=2)))
