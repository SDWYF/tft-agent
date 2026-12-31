"""Synthetic, closed-session observations. No model, game or input dependency."""

from copy import deepcopy
from unittest import TestCase

from .forecast_ledger import ForecastLedger
from .state_bus import FrameStateBus, status_summary
from .test_state_bus import observation


def piece(name="凯南", stars=1, **kw):
    return dict(dict(name=name, stars=stars, gear=[]), **kw)


BUY = dict(kind="buy", name="凯南")
MOVE = dict(kind="move", src="b1", dst="b2")
SELL = dict(kind="sell", name="凯南", src="b1")
ROLL = dict(kind="roll")
XP = dict(kind="level", xp_clicks=1)


class LedgerTests(TestCase):
    def setUp(self):
        self.s = dict(observation(), roll_price=2)
        self.bus = FrameStateBus()
        self.book = ForecastLedger(self.bus)

    def obs(self, **kw):
        self.s["pts"] += 0.1
        self.s.update(kw)
        return self.book.observe(self.s)

    def status(self):
        return [e["status"] for e in self.book.snapshot()["events"]]

    def test_identity_projection_and_explicit_id_guard(self):
        a = self.obs(
            roster={"b1": piece(unit_id=0, sell_price=2), "b2": piece(unit_id="obs:1")}
        )
        self.assertEqual(a, self.bus.latest())
        self.assertEqual(status_summary(a)["bench"]["pieces"][0]["unit_id"], 0)
        self.assertEqual(a["roster"]["b1"]["sell_price"], 2)
        with self.assertRaises(ValueError):
            self.book.submit(dict(SELL, unit_id="obs:1"))
        self.book.submit(dict(MOVE, unit_id=0))
        self.obs(roster={"b2": piece(unit_id=0), "b1": piece(unit_id="obs:1")})
        self.assertEqual(self.status(), ["confirmed"])
        duplicate = self.obs(roster={"b2": piece(unit_id=8), "b1": piece(unit_id=8)})
        self.assertIn("roster", duplicate["unreliable"])
        with self.assertRaises(ValueError):
            self.book.submit(MOVE)

    def test_same_name_but_distinct_gear_moves_with_its_owner(self):
        self.s["roster"]["b2"] = piece(gear=["拳套"])
        actors = self.obs()["roster"]
        a, b = (actors[k]["unit_id"] for k in ("b1", "b2"))
        self.assertNotEqual(a, b)
        self.book.submit(MOVE)
        predicted = self.book.snapshot()["expected"]["roster"]
        self.assertEqual(predicted["b1"]["unit_id"], b)
        self.assertEqual(self.bus.latest()["roster"]["b1"]["unit_id"], a)
        moved = self.obs(roster={"b1": piece(gear=["拳套"]), "b2": piece()})
        self.assertEqual(moved["roster"]["b2"]["unit_id"], a)
        self.assertEqual(self.status(), ["confirmed"])

    def test_indistinguishable_swap_needs_evidence(self):
        self.obs(roster={"b1": piece(), "b2": piece()})
        self.book.submit(MOVE)
        self.obs()
        self.assertEqual(self.status(), [])
        self.obs(pts=2.1)
        self.assertEqual(self.status(), ["expired"])

    def test_scout_and_unknown_frames_do_not_replace_own_identities(self):
        uid = self.obs()["roster"]["b1"]["unit_id"]
        other = self.obs(own_board=False, roster={"b1": piece("薇恩", unit_id=99)})
        self.assertEqual(other["roster"], {})
        self.assertFalse(other["roster_verified"])
        self.obs(own_board=True, roster={}, roster_verified=False)
        self.assertEqual(self.book.snapshot()["expected"]["roster"], {})
        own = self.obs(roster={"b1": piece()}, roster_verified=True)
        self.assertEqual(own["roster"]["b1"]["unit_id"], uid)

    def test_lagging_arrival_held_once_and_detached(self):
        raw = deepcopy(self.s)
        base = self.obs()
        self.assertEqual(raw["roster"], self.s["roster"])
        self.book.preview(BUY)
        self.assertFalse(self.book.snapshot()["pending"])
        row = self.book.submit(BUY)
        effect = row["effect"]
        left = effect["gold_after"]
        forecast = self.book.snapshot()
        self.assertEqual(forecast["reserved"], 50 - left)
        self.assertEqual(forecast["expected"]["gold"], left)
        self.assertEqual(forecast["expected"]["shop"][0], "-")
        forecast["expected"]["roster"].clear()
        row["effect"]["cost"] = 1000
        self.assertEqual(self.bus.latest(), base)
        self.assertEqual(self.book.snapshot()["reserved"], 50 - left)
        with self.assertRaises(ValueError):
            self.book.submit(ROLL)
        with self.assertRaises(ValueError):
            self.book.preview(ROLL, floor=left - 1)
        self.s["shop"][0] = "-"
        self.obs(gold=left)
        self.assertEqual(self.book.snapshot()["reserved"], 0)
        self.assertEqual(self.book.snapshot()["expected"]["gold"], left)
        self.book.preview(ROLL, floor=left - 2)
        self.assertEqual(self.status(), [])
        arrived = self.obs(roster={"b1": piece(), "b2": piece()})
        self.assertEqual(self.status(), ["confirmed"])
        self.assertEqual(arrived["roster"]["b2"]["unit_id"], effect["unit_id"])
        self.assertFalse(self.book.snapshot()["pending"])
        self.obs()
        self.assertEqual(self.status(), [])

    def test_chained_upgrade_preserves_gear_and_consumes_all_copies(self):
        roster = dict(
            b1=piece(),
            b2=piece(),
            b3=piece(stars=2),
            r1c1=piece(stars=2, gear=["拳套"]),
        )
        start = self.obs(roster=roster)
        result = self.book.submit(BUY)["effect"]
        old = {p["unit_id"] for p in start["roster"].values()}
        self.assertEqual(set(result["consumed_ids"]), old)
        self.assertNotIn(result["unit_id"], old)
        self.assertEqual(result["stars"], 3)
        merged = self.book.snapshot()["expected"]["roster"]
        self.assertEqual(list(merged), ["r1c1"])
        self.assertEqual(merged["r1c1"]["gear"], ["拳套"])
        self.s["shop"][0] = "-"
        self.obs(
            roster={"r1c1": piece(stars=3, gear=["拳套"])}, gold=result["gold_after"]
        )
        self.assertEqual(self.status(), ["confirmed"])

    def test_sale_cash_and_equipment_need_observations(self):
        self.obs(roster={"b1": piece(stars=2, gear=["拳套"])})
        self.book.submit(SELL)
        self.assertIsNone(self.book.snapshot()["expected"]["gold"])
        self.assertEqual(self.book.snapshot()["reserved"], 0)
        with self.assertRaises(ValueError):
            self.book.preview(ROLL, floor=49)
        self.obs(roster={}, gold=53)
        self.assertEqual(self.status(), [])
        self.assertEqual(self.book.snapshot()["expected"]["gold"], 53)
        self.obs(items=["拳套", "拳套"])
        self.assertEqual(self.status(), ["confirmed"])
        self.assertEqual(self.bus.latest()["gold"], 53)

    def test_known_sale_is_prediction_only(self):
        self.obs(roster={"b1": piece(sell_price=3)})
        self.book.submit(SELL)
        self.assertEqual(self.book.snapshot()["expected"]["gold"], 53)
        self.assertEqual(self.bus.latest()["gold"], 50)
        self.obs(roster={}, gold=54)
        self.assertEqual(self.status(), ["conflict"])
        self.assertEqual(self.book.snapshot()["expected"]["gold"], 54)

    def test_moved_copy_does_not_prove_a_trade(self):
        self.obs()
        self.book.submit(SELL)
        self.obs(roster={"b2": piece()}, gold=51)
        self.assertEqual(self.status(), ["conflict"])
        self.obs(roster={"b1": piece()})
        gold = self.book.submit(BUY)["effect"]["gold_after"]
        self.s["shop"][0] = "-"
        self.obs(roster={"b2": piece()}, gold=gold)
        self.assertEqual(self.status(), ["conflict"])

    def test_free_reroll_and_frozen_views(self):
        self.obs(verified_free=True, gold=0)
        self.book.submit(ROLL)
        self.assertEqual(self.book.snapshot()["reserved"], 0)
        self.obs()
        self.assertEqual(self.status(), [])
        self.obs(verified_free=False, shop=["莉莉娅"] * 5)
        self.assertEqual(self.status(), ["confirmed"])
        self.obs(locked=True, gold=5)
        with self.assertRaises(ValueError):
            self.book.submit(ROLL)

    def test_stage_strategy_and_view_change_cancel_predictions(self):
        for kw in (
            dict(stage="4-1"),
            dict(active_strategy={"version": 9}),
            dict(own_board=False),
            dict(phase="choice"),
            dict(stale=True),
        ):
            with self.subTest(kw=kw):
                self.setUp()
                self.obs()
                self.book.submit(BUY)
                self.obs(**kw)
                self.assertEqual(self.status(), ["invalidated"])
                self.assertFalse(self.book.snapshot()["pending"])

    def test_independent_deltas_and_local_conflict(self):
        self.obs()
        self.book.submit(MOVE)
        self.book.submit(ROLL)
        self.obs(roster={"b1": piece("薇恩")})
        f = self.book.snapshot()
        self.assertEqual(self.status(), ["conflict"])
        self.assertEqual(f["pending"][0]["kind"], "roll")
        self.assertEqual(f["expected"]["roster"]["b1"]["name"], "薇恩")
        self.assertEqual(f["expected"]["shop"], ["?"] * 5)
        self.assertEqual(f["reserved"], 2)
        self.obs(gold=48, shop=["?"] * 5)
        self.assertEqual(self.status(), [])
        self.obs(shop=["莉莉娅"] * 5)
        self.assertEqual(self.status(), ["confirmed"])

    def test_xp_cost_and_new_denominator(self):
        self.obs(xp_cost=3, xp_gain=5, xp=34, xp_needed=36)
        self.book.submit(XP)
        p = self.book.snapshot()["expected"]
        self.assertEqual(
            (p["gold"], p["level"], p["xp"], p["xp_needed"]), (47, 7, 3, None)
        )
        self.obs(gold=47, level=7, xp=3, xp_needed=40)
        self.assertEqual(self.status(), ["confirmed"])
        self.obs(xp_cost=None)
        with self.assertRaises(ValueError):
            self.book.submit(XP)

    def test_equip_reconciles_both_sides(self):
        self.obs()
        self.book.submit(dict(kind="equip", pos="b1", item="拳套"))
        with self.assertRaises(ValueError):
            self.book.submit(MOVE)
        self.obs(items=[])
        self.assertEqual(self.status(), [])
        self.obs(roster={"b1": piece(gear=["拳套"])})
        self.assertEqual(self.status(), ["confirmed"])

    def test_stale_frames_takeover_and_ttl(self):
        self.obs()
        self.book.submit(ROLL, ttl=1)
        first = self.book.snapshot()
        self.assertTrue(
            self.book.observe(dict(self.s, user_takeover=True))["discarded"]
        )
        self.assertEqual(first, self.book.snapshot())
        self.obs(user_takeover=True)
        self.assertEqual(self.status(), ["invalidated"])
        self.assertEqual(self.book.snapshot()["reserved"], 0)
        with self.assertRaises(ValueError):
            self.book.submit(ROLL)
        self.obs(user_takeover=False)
        self.book.submit(ROLL)
        self.obs(pts=10, gold=48, shop=["莉莉娅"] * 5)
        self.assertEqual(self.status(), ["expired"])
        self.assertEqual(self.book.snapshot()["expected"]["gold"], 48)
