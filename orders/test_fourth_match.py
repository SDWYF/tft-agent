"""Only synthetic controls. Never opens an app or a historical video."""

from unittest import TestCase
from .duplex_executor import _market
from .fast_dispatch import _scope
from .tempo import _bench_full, _valid_job
from .duplex import DuplexSession
from .test_meta_rank import demo


class FourthMatch(TestCase):
    def test_seat_preview_never_marks_unknown_as_open(self):
        from .field_session import reserve_hint

        a = dict(phase="prepare", stage="4-3", own_board=True, bench_clear_slots=1)
        self.assertIn("选秀", reserve_hint(a))
        self.assertIn("疑满", reserve_hint(dict(a, bench_clear_slots=0)))
        self.assertIsNone(reserve_hint(dict(a, own_board=False)))
        self.assertIsNone(reserve_hint(dict(a, bench_clear_slots=None)))

    def test_observed_threshold_and_rollover(self):
        a = dict(shop=["-"] * 5, gold=61, level=6, xp=6, xp_needed=34)
        b = dict(a, gold=37, xp=30)
        c = dict(a, gold=33, level=7, xp=0, xp_needed=58)
        self.assertEqual(
            _market(a, b, dict(kind="level", cost=24)), ("confirmed", "level_xp_gold")
        )
        self.assertEqual(
            _market(b, c, dict(kind="level", cost=4)), ("confirmed", "level_xp_gold")
        )
        self.assertNotEqual(
            _scope(b, dict(kind="level")),
            _scope(dict(b, xp_needed=36), dict(kind="level")),
        )
        self.assertIsNone(
            _market(a, dict(b, xp_needed=36), dict(kind="level", cost=24))
        )
        self.assertIsNone(_market(a, dict(b, gold=41), dict(kind="level", cost=24)))

    def test_budget_batch_only_confirms_when_complete(self):
        a = dict(shop=["-"] * 5, gold=57, level=7, xp=10, xp_needed=58)
        partial = dict(a, gold=17, xp=50)
        b = dict(a, gold=13, xp=54)
        job = dict(kind="level", cost=44)
        self.assertIsNone(_market(a, partial, job))
        self.assertEqual(_market(a, b, job), ("confirmed", "level_xp_gold"))

    def test_full_seats_with_partial_roster(self):
        a = dict(roster={}, bench_clear_slots=0, shop=["佐伊"] + ["-"] * 4)
        j = dict(kind="buy", name="佐伊", slot=1)
        self.assertTrue(_bench_full(a))
        self.assertFalse(_valid_job(a, j))
        self.assertTrue(_valid_job(a, dict(j, merge=True)))

    def test_no_historical_pin(self):
        with DuplexSession() as sess:
            state = demo()
            state.pop("patch")
            sess.intent(state)
            self.assertIsNone(sess.previous_route)
            self.assertNotIn("route_id", state)
