from unittest import TestCase
from types import SimpleNamespace
from .round_review import ReviewSession
from .test_round_review import scene
from .test_forecast_ledger import piece, BUY
from .test_state_bus import observation
from .forecast_ledger import ForecastLedger


class ForecastIntegration(TestCase):
    def test_gear_follows_primary_only_after_observation(self):
        h = ReviewSession()
        s = scene()
        s["roster"].update(
            r4c7=piece("金克丝", 2), b2=piece("金克丝", gear=["无尽之刃"])
        )
        h.set_strategy(version=1, route_id="tftez:431014")
        r = h.observe(s)
        uid = r["gear"]["primary"]["金克丝"]["unit_id"]
        self.assertEqual(r["strategy"]["level_plan"]["level"], 8)
        step = dict(kind="move", src="r4c7", dst="r4c4", unit_id=uid)
        h.preview(step)
        self.assertFalse(h.ledger.snapshot()["pending"])
        h.submit(step)
        f = h.ledger.snapshot()
        self.assertEqual(h.bus.latest()["roster"]["r4c7"]["unit_id"], uid)
        self.assertEqual(f["expected"]["roster"]["r4c4"]["unit_id"], uid)
        self.assertTrue(h.observe(s)["discarded"])
        s["pts"] += 0.2
        a = s["roster"]
        a["r4c7"], a["r4c4"] = a["r4c4"], a["r4c7"]
        r = h.observe(s)
        self.assertEqual(r["forecast"]["events"][0]["status"], "confirmed")
        self.assertEqual(r["status"]["revision"], r["forecast"]["revision"])
        self.assertEqual(r["gear"]["primary"]["金克丝"]["pos"], "r4c4")
        self.assertEqual(r["gear"]["primary"]["金克丝"]["unit_id"], uid)
        self.assertIn("无尽之刃", r["gear"]["primary"]["金克丝"]["missing"])
        with self.assertRaises(ValueError):
            h.submit(step)

    def test_strategy_invalidates_predictions(self):
        h = ReviewSession()
        h.observe(scene())
        h.submit({"kind": "roll"})
        h.set_strategy(version=1, route_id="tftez:431007")
        self.assertFalse(h.ledger.snapshot()["pending"])
        with self.assertRaises(ValueError):
            h.preview({"kind": "roll"})

    def test_mirror_device_rejection_and_incomplete_job(self):
        h = ForecastLedger()
        s = observation()
        p = SimpleNamespace(last_receipt=None, pending=None)
        h.observe(s, {}, p)
        h.track_job(dict(kind="level", xp_clicks=3), 10)
        self.assertFalse(h.snapshot()["pending"])
        h.track_job(dict(BUY, slot=1), 11)
        self.assertEqual(h.snapshot()["reserved"], 1)
        p.last_receipt = dict(ticket=11, status="failed")
        h.observe(dict(s, pts=0.5), {}, p)
        self.assertEqual(h.snapshot()["events"][0]["status"], "invalidated")
        self.assertFalse(h.snapshot()["pending"])

    def test_rebind_only_visible_new_seat_or_consumed_pair(self):
        for before, after, expected in [
            ({"b5": piece(), "b2": piece()}, {"b5": piece(stars=2)}, "b5"),
            ({}, {"b4": piece()}, "b4"),
        ]:
            h = ForecastLedger()
            s = dict(observation(), roster=before)
            h.observe(s)
            step = h.submit(BUY)
            self.assertNotEqual(step["effect"]["dst"], expected)
            h.observe(
                dict(s, pts=0.4, roster=after, shop=["-", *s["shop"][1:]], gold=49)
            )
            e = h.snapshot()["events"][0]
            self.assertEqual((e["status"], e["dst"]), ("confirmed", expected))
            self.assertEqual(e["predicted_dst"], step["effect"]["dst"])

    def test_anvil_and_clear_cells(self):
        h = ForecastLedger()
        h.observe(dict(observation(), anvil_slots=["b2"], free_seats=["b2", "b4"]))
        self.assertEqual(h.submit(BUY)["effect"]["dst"], "b4")

    def test_same_name_replacement_cancels_queued_second_drag(self):
        from .standard_port import StandardPort
        from .test_coordination import data
        from unittest.mock import Mock, patch
        from .gear_steward import key
        from copy import deepcopy

        p = StandardPort(Mock())
        self.addCleanup(p.close)
        s = data()
        pos = "r4c2"
        s["roster"][pos]["unit_id"] = "original"
        before = key(s)
        p.frame_state = dict(roster=deepcopy(s["roster"]))
        p.expiry = float("inf")
        p.jobs.append("e 女神之泪 r4c2")
        p._gear_binding = (p.jobs[0], pos, "original")
        s["roster"][pos]["unit_id"] = "replacement"
        p.frame_state["roster"][pos]["unit_id"] = "replacement"
        self.assertNotEqual(before, key(s))
        with patch(
            "orders.standard_port.compile_order",
            side_effect=AssertionError("不能重编旧指令"),
        ):
            list(p.candidates(s, {}))
        self.assertFalse(p.jobs)
        self.assertIn("目标变化", p.note)
