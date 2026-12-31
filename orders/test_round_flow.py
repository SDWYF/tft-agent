"""Independent tasks with deterministic interleavings, no desktop or network."""

from copy import deepcopy
from threading import Event
import json
import unittest
from unittest.mock import Mock
import numpy as np

from .round_flow import RoundFlow
from .reaction_stream import ReactionStream
from .stream import Resident
from .standings_feed import StandingsFeed
from .stream_vision import split_balance, balance_parts, _video_bank


def market(s):
    return {
        "book": {"unknown_slots": False},
        "shop": [dict(name=s["shop"][0], slot=1, action="buy", cost=2)]
        if s["shop"][0] != "-"
        else [],
    }


def blank(s):
    return {}


class RoundTests(unittest.TestCase):
    def setUp(self):
        self.s = dict(
            mode="normal",
            stage="2-2",
            phase="prepare",
            health=84,
            gold=16,
            level=4,
            xp=6,
            shop=["安妮", "佐伊", "妮蔻", "塔里克", "伊莉丝"],
            roster={"r1c2": dict(name="安妮", stars=1, gear=[])},
            items=[],
        )
        self.raw = {k: self.s[k] for k in ("phase", "level", "gold", "shop", "xp")}
        self.raw.update(mode="standard", round="2-2")
        self.fixture = {k: self.s[k] for k in ("health", "roster")}

    def flow(self, **kwargs):
        f = RoundFlow(**kwargs)
        self.addCleanup(f.close)
        return f

    def test_wait_free_market_and_latest_wins(self):
        entered, release = Event(), Event()

        def delay(s):
            entered.set()
            release.wait(3)
            return dict(gear_summary=str(s["gold"]))

        flow = self.flow(jobs=dict(gear=delay, market=market))
        self.addCleanup(release.set)
        flow.observe(self.s, pts_ms=1)
        self.assertTrue(entered.wait(1))
        for i in range(2, 52):
            flow.observe(dict(self.s, gold=i), pts_ms=i)
        with flow.cv:
            self.assertTrue(flow.cv.wait_for(lambda: "market" in flow.parts, timeout=1))
        r = flow.snapshot()
        self.assertEqual(r["pending"], ["gear"])
        self.assertEqual(r["owner"]["owner"], "shop")
        self.assertLessEqual(flow.counts["peak_waiting"], 2)
        self.assertGreater(flow.counts["coalesced"], 0)
        release.set()
        self.assertTrue(flow.drain())
        self.assertGreaterEqual(flow.counts["obsolete"], 1)
        self.assertEqual(flow.snapshot()["panel"]["gear"], "51")

    def test_worker_fault_does_not_stop_other_lanes(self):
        def broken(s):
            raise KeyError("bad")

        f = self.flow(jobs=dict(gear=broken, market=market))
        f.observe(self.s)
        self.assertTrue(f.drain())
        self.assertIn("gear", f.snapshot()["errors"])
        self.assertEqual(f.snapshot()["owner"]["owner"], "shop")

    def test_only_one_confirmed_expectation_per_revision(self):
        f = self.flow(jobs=dict(market=market, gear=blank))
        f.observe(self.s, pts_ms=0)
        self.assertTrue(f.drain())
        r = f.snapshot()
        buy = dict(op="buy", slot=1, name="安妮")
        self.assertFalse(f.expect(buy, 5, r["version"] - 1))
        self.assertTrue(f.expect(buy, 6, r["version"]))
        self.assertFalse(f.expect(buy, 7, r["version"]))
        self.assertFalse(f.observe(self.s, pts_ms=100)["queue"])
        next_s = dict(
            self.s,
            gold=14,
            shop=["-", *self.s["shop"][1:]],
            roster={**self.s["roster"], "b1": dict(name="安妮", stars=1, gear=[])},
        )
        z = f.observe(next_s, pts_ms=200)
        self.assertEqual(z["receipts"][0]["status"], "confirmed")
        self.assertTrue(z["receipts"][0]["evidence"]["roster_verified"])
        x = f.snapshot(0)
        self.assertEqual(len(x["receipts"]), 1)
        self.assertFalse(f.snapshot(x["receipt_cursor"])["receipts"])
        self.assertFalse(f.observe(next_s, pts_ms=210)["receipts"])
        self.assertEqual(f.observe(self.s, pts_ms=205)["event"], "discard")

    def test_suspended_and_held_states_never_accept_stale_advice(self):
        f = self.flow(jobs=dict(market=market, gear=blank))
        f.observe(dict(self.s, request_review=True))
        f.drain()
        q = f.snapshot()["review_request"]
        f.suspend()
        self.assertFalse(f.reply(dict(id=q["id"], text="late")))
        for change in (
            dict(health=0),
            dict(health=None),
            dict(own_board=False),
            dict(paused=True),
            dict(phase="unknown"),
            dict(age_ms=500),
            dict(roster={}),
            dict(gold=None),
            dict(pending_merge=True),
        ):
            state = f.observe(dict(self.s, **change))
            self.assertFalse(state["queue"])
            self.assertIsNone(state["owner"])

    def test_unknown_phase_is_passive_and_fixture_excluded_from_evidence(self):
        f = self.flow(jobs=dict(gear=blank, market=market))
        feed = ReactionStream(f)
        raw = dict(self.raw, phase="unknown")
        for t in (0, 33):
            feed.push(raw, t, fixture=self.fixture)
        after = dict(raw, gold=14, shop=["-", *raw["shop"][1:]])
        self.assertIsNone(feed.push(after, 66, fixture=self.fixture))
        r = feed.push(after, 99, fixture=self.fixture)
        self.assertEqual(r["receipts"][0]["status"], "possible")
        self.assertTrue(r["receipts"][0]["evidence"]["market_only"])
        self.assertFalse(r["receipts"][0]["evidence"]["roster_available"])
        self.assertFalse(f.snapshot()["queue"])

    def test_cursor_gap_requires_second_unmasked_reading(self):
        for delay, success in [(100, True), (200, False)]:
            f = self.flow(jobs=dict(gear=blank, market=market))
            feed = ReactionStream(f)
            for t in (0, 33):
                feed.push(self.raw, t, fixture=self.fixture)
            after = dict(self.raw, gold=14, shop=["-", *self.raw["shop"][1:]])
            masked = dict(after, shop=["-", "?", *after["shop"][2:]])
            feed.push(after, 66)
            self.assertIsNone(feed.push(masked, 99))
            self.assertIsNone(feed.push(masked, 66 + delay - 1))
            self.assertFalse(f.snapshot()["queue"])
            out = feed.push(after, 66 + delay)
            self.assertEqual(bool(out and out["receipts"]), success)

    def test_missing_board_cannot_turn_into_a_command(self):
        f = self.flow()
        feed = ReactionStream(f)
        feed.push(self.raw, 0)
        self.assertTrue(feed.push(self.raw, 33)["hold"])
        self.assertFalse(f.snapshot()["queue"])
        self.assertFalse(f.snapshot()["receipts"])

    def test_non_shop_debit_does_not_lock_rest_of_round(self):
        f = self.flow(jobs=dict(gear=blank, market=market))
        feed = ReactionStream(f)
        for t in (0, 50):
            feed.push(self.raw, t, fixture=self.fixture)
        spent = dict(self.raw, gold=12, xp=8)
        for t in (100, 200, 300, 400):
            feed.push(spent, t, fixture=self.fixture)
        self.assertTrue(f.snapshot()["hold"])
        feed.push(spent, 510, fixture=self.fixture)
        self.assertIsNone(f.snapshot()["hold"])
        self.assertFalse(any(r["kind"] == "buy" for r in f.receipts))

    def test_expired_feedback_is_not_retried_in_same_frame(self):
        f = self.flow(jobs=dict(gear=blank, market=market))
        f.observe(self.s, pts_ms=0)
        f.drain()
        self.assertTrue(f.expect(dict(op="buy", slot=1), 10, f.snapshot()["version"]))
        expired = f.observe(self.s, pts_ms=3000)
        self.assertEqual(expired["receipts"][0]["status"], "uncertain")
        self.assertFalse(expired["queue"])
        self.assertTrue(expired["hold"])

    def test_resident_with_optional_strategy_reply(self):
        x = Resident()
        self.addCleanup(x.close)

        def req(cmd, **kw):
            return x.request(dict(cmd="flow_" + cmd, game_id="file1", **kw))

        req("feed", state=dict(self.s, request_review=True), pts_ms=0)
        x.flow.drain()
        a = req("status")
        self.assertFalse(a["errors"])
        note = dict(id=a["review_request"]["id"], text="复核候选")
        self.assertTrue(req("reply", answer=note)["accepted"])
        p = req("status")
        self.assertIn("复核候选", p["panel"]["adapt"])
        self.assertEqual(a["queue"], p["queue"])
        json.dumps(p, allow_nan=False)
        with self.assertRaises(ValueError):
            x.request(dict(cmd="flow_status", game_id="file2"))
        x.reset()
        self.assertFalse(req("reply", answer=note)["accepted"])

    def test_competing_jobs_do_not_overwrite_the_source(self):
        f = self.flow()
        s = deepcopy(self.s)
        f.observe(s, pts_ms=0)
        self.assertTrue(f.drain())
        r = f.snapshot()
        self.assertEqual(self.s, s)
        self.assertEqual(sum(not j["preview"] for j in r["queue"]), 1)
        version = r["version"]
        r["queue"].clear()
        same = f.observe(s, pts_ms=100)
        self.assertTrue(same["queue"])
        self.assertEqual(version, same["version"])
        f.observe(dict(s, seconds_left=0.2), pts_ms=200)
        self.assertFalse(f.snapshot()["queue"])

    def test_standings_unknown_zero_and_opponent(self):
        a = StandingsFeed()
        a.session = Mock()
        frame = np.zeros((1080, 1920, 3), np.uint8)
        a.session.observe.side_effect = [
            dict(patch={"health": 50, "rank": 6}, competition=None, scout_rank=2),
            dict(patch={}, competition=None, scout_rank=None),
            dict(patch={"health": 0}, competition=None, scout_rank=None),
        ]
        self.assertFalse(a.observe(frame, 0)["own_board"])
        self.assertEqual(a.observe(frame, 50)["health"], 50)
        self.assertIsNone(a.observe(frame, 120)["rank"])
        self.assertFalse(a.observe(frame, 122)["own_board"])
        zero = a.observe(frame, 245, own_board=True)
        self.assertEqual(zero["health"], 0)
        self.assertNotIn("own_board", zero)
        self.assertEqual(a.session.observe.call_count, 3)

    def test_held_out_whole_balance_read_as_digits(self):
        examples = _video_bank().shop.numbers
        for v, tile in examples:
            parts = balance_parts([(n, b) for n, b in examples if n != v])
            self.assertEqual(split_balance(tile, parts), v if v >= 10 else None)
        self.assertIsNone(split_balance(np.zeros((10, 14), np.uint8)))
