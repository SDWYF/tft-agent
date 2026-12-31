"""Deterministic dispatch regressions. No UI, files or model calls."""

from __future__ import annotations
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from .fast_dispatch import FastDispatch, segments
from .tempo import purchase_window


class HotPathTests(unittest.TestCase):
    def setUp(self):
        self.s = dict(
            mode="normal",
            stage="3-2",
            phase="prepare",
            health=60,
            level=6,
            gold=20,
            xp=10,
            seconds_left=25,
            step_ms=5300,
            shop=["安妮", "凯南", "艾克", "妮蔻", "塔里克"],
            roster={"r1c4": dict(name="艾克", stars=2, gear=["锁子甲"])},
            items=["无用大棒"],
        )
        self.j = dict(kind="buy", name="安妮", slot=1, cost=2, steps=1)
        self.j["window"] = purchase_window(self.s, self.j)
        self.display = dict(
            queue=[self.j, dict(kind="move", dst="r1c4", name="妮蔻", preview=True)],
            owner=dict(owner="shop", slot=1),
        )
        self.d = FastDispatch()

    def observe(self, t, state=None, display=None, **kwargs):
        return self.d.observe(
            state or self.s, display or self.display, now_ms=t, **kwargs
        )

    def test_consume_once_and_preview_only(self):
        f = self.observe(100)
        self.assertEqual(f["event"], "proposal")
        self.assertTrue(f["head"]["requires_recheck"])
        self.assertNotIn("dst", f["follow"][0])
        self.assertTrue(f["follow"][0]["preview"])
        f["head"]["window"]["shop"][0] = "篡改"
        self.assertEqual(
            self.d.take(f["revision"], now_ms=150)["head"]["window"]["shop"][0], "安妮"
        )
        self.assertIsNone(self.d.take(f["revision"], now_ms=155))
        self.assertIsNone(self.observe(250)["head"])
        self.assertIsNone(self.d.take(f["revision"], now_ms=260))

    def test_stage_change_and_stale(self):
        f = self.observe(1)
        self.assertIsNone(self.d.snapshot(now_ms=361)["head"])
        self.assertIsNone(self.d.take(f["revision"], now_ms=361))
        z = self.observe(450, dict(self.s, stage="3-3"))
        self.assertIsNone(z["head"])
        self.assertIsNone(self.d.take(f["revision"], now_ms=451))
        self.assertEqual(self.observe(320)["event"], "discard")
        self.assertEqual(self.d.snapshot(now_ms=452)["stage"], "3-3")

    def test_silent_adviser_and_nonblocking_subscription(self):
        started = Event()

        def consumer():
            started.set()
            return self.d.wait_for_update(0, timeout=1.0)

        with ThreadPoolExecutor(1) as pool:
            f = pool.submit(consumer)
            self.assertTrue(started.wait(timeout=1.0))
            packet = self.d.observe(
                self.s, dict(self.display, ask=True, pending_review=True)
            )
            self.assertEqual(packet["revision"], f.result(timeout=1.0)["revision"])
            self.assertEqual(packet["head"]["name"], "安妮")
            self.assertIsNone(self.d.wait_for_update(packet["revision"], timeout=0))
        with self.assertRaises(ValueError):
            self.d.wait_for_update(0, timeout=20)

    def test_partial_shop_or_cross_phase_never_rearms(self):
        q = self.observe(0)
        self.d.take(q["revision"], now_ms=10)
        for t, changed in enumerate(
            (
                dict(phase="unknown"),
                dict(health=0),
                dict(seconds_left=None),
                dict(seconds_left=3),
                dict(shop=["?"] * 5),
                dict(age_ms=361),
                dict(own_board=False),
                dict(level=7),
                dict(paused=True),
                dict(stale=True),
                dict(pending_changes=True),
                dict(gold=19),
                dict(choice=True),
            ),
            1,
        ):
            self.assertFalse(self.observe(t * 100, dict(self.s, **changed))["head"])
        self.assertFalse(self.observe(1600)["head"])

    def test_one_missing_tile_before_visible_change(self):
        self.observe(10)
        for t, n, g in ((250, "?", 20), (500, "-", 18)):
            s = dict(self.s, shop=[n] + self.s["shop"][1:], gold=g)
            f = self.observe(t, s)
        self.assertEqual(f["feedback"]["kind"], "slot_cleared")
        self.assertFalse(f["feedback"]["target_verified"])
        self.assertEqual(f["feedback"]["gold_delta"], -2)
        self.assertIsNone(self.observe(700, s)["feedback"])

    def test_cross_round_no_inferred_confirmation(self):
        self.observe(0)
        sold = dict(self.s, stage="3-3", shop=["-"] + self.s["shop"][1:], gold=18)
        self.assertFalse(self.observe(210, sold)["feedback"])
        self.assertFalse(self.observe(300, sold, gate={"busy": True})["head"])

    def test_unknown_counterparty_not_conflated(self):
        self.observe(10)
        self.observe(260, dict(self.s, shop=["凯南"] + self.s["shop"][1:], gold=19))
        sold = dict(self.s, shop=["-"] + self.s["shop"][1:], gold=18)
        f = self.observe(510, sold)
        self.assertEqual(f["feedback"]["name"], "凯南")
        self.assertNotEqual(f["feedback"]["name"], "安妮")

    def test_wrong_owner_and_preview_rejected(self):
        z = self.observe(1, display=dict(self.display, owner={"owner": "gear"}))
        self.assertIsNone(z["head"])
        z = self.observe(
            2, display=dict(self.display, queue=[dict(self.j, preview=True)])
        )
        self.assertIsNone(z["head"])
        z = self.observe(3, gate={"owner": "level"})
        self.assertIsNone(z["head"])

    def test_equipment_receipt_masks_replay(self):
        task = dict(
            kind="equip",
            target="艾克",
            name="冕卫",
            pos="r1c4",
            stars=2,
            steps=3,
            slots=[1],
            use=["无用大棒"],
            expected_gear=["锁子甲"],
        )
        r = dict(owner={"owner": "gear"}, queue=[task])
        self.assertTrue(self.observe(1, display=r)["head"])
        x = self.observe(
            201, display=r, feedback=dict(status="refilled", target_verified=False)
        )
        self.assertFalse(x["head"])
        self.assertEqual(x["event"], "feedback")
        self.assertIn("核对持有人", x["note"])

    def test_cross_thread_single_delivery(self):
        v = self.observe(1)["revision"]
        with ThreadPoolExecutor(3) as pool:
            result = list(pool.map(lambda _: self.d.take(v, now_ms=22), range(10)))
        self.assertEqual(sum(bool(r) for r in result), 1)

    def test_elapsed_spans_need_two_explicit_edges(self):
        t = dict(
            proposal_ready_ms=0,
            consumer_read_ms=15,
            input_start_ms=1800,
            input_end_ms=1820,
            refresh_end_ms=1940,
            marker_ms=1950,
            feedback_ready_ms=2340,
        )
        spans = segments(t)
        self.assertNotIn("model", spans)
        self.assertEqual(spans["marker_to_feedback"], 390)
        self.assertEqual(spans["ready_to_input"], 1800)
        self.assertEqual(
            segments(dict(t, model_start_ms=350, model_end_ms=1600))["model"], 1250
        )
        self.assertFalse(segments(dict(t, input_end_ms=0)))
        self.assertFalse(segments(None))
