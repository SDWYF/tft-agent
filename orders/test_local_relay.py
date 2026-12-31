"""Counterexamples for pre-match control, with no game or keyboard."""

from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch, Mock
from .local_relay import (
    rotation,
    rotation_start,
    Distribution,
    BenchProbe,
    funding_sale,
    readiness,
)
from .relay_preflight import case, layout
from .standard_port import StandardPort, enabled_for_match, valid, match_receipt, clock
from .tactic_jobs import board, gear
from .engine import UNITS


class Safety(TestCase):
    def setUp(self):
        self.p = StandardPort(Mock())
        self.addCleanup(self.p.close)
        self.p.enabled = enabled_for_match(dict(mode="normal", economy_auto=True))
        self.p.stable = 4

    def new(self, name):
        s = case(name)
        s.update(
            loc=layout(s["roster"]),
            board_complete=True,
            pts=clock(),
            field_verified=True,
        )
        return s

    def test_startup(self):
        check = readiness(self.p.enabled)
        self.assertEqual((check["restricted"], check["errors"]), ([], []))
        self.assertNotIn(
            "probe",
            enabled_for_match(dict(mode="normal", economy_auto=True, auto="buy sell")),
        )

    def test_redistribute(self):
        s = self.new("strip")
        plan = rotation(s)
        self.assertTrue(plan["rotation"])
        self.assertIn(plan, gear(s)["allocations"])
        first = rotation_start(s, plan, 3)
        self.assertEqual(len(first["redistribute"]), 3)
        self.assertEqual(first["redistribute"][0]["name"], "加里奥")
        for change in (
            dict(seconds_left=3),
            dict(phase="combat"),
            dict(drops=[1]),
            dict(roster_verified=False),
            dict(conflicts=["r1c4"]),
        ):
            self.assertIsNone(rotation_start(dict(s, **change), plan, 4))
        s["roster"]["r4c1"]["stars"] = 1
        self.assertIsNone(rotation_start(s, plan, 4))

    def test_never_strip_unaccounted(self):
        for item in ("?", "窃贼手套", "女神之泪"):
            s = self.new("strip")
            s["roster"]["r4c6"]["gear"][0] = item
            self.assertIsNone(rotation(s))
        s = self.new("strip")
        self.assertIsNone(rotation(dict(s, items=s["items"] + ["负极斗篷"] * 7)))
        self.assertIsNone(rotation(dict(s, items=s["items"] + ["?"])))
        with patch("orders.gear_steward.templates", return_value=[]):
            self.assertIsNone(rotation(s))

    def test_no_follow_if_return_missing(self):
        s = self.new("strip")
        first = rotation_start(s, rotation(s), 4)
        tx = Distribution()
        tx.settled(s, first, "unresolved", "missing")
        self.assertFalse(tx.pending)
        tx.settled(s, first, "confirmed", "returned")
        self.assertTrue(tx.pending)
        s["items"] += s["roster"]["r4c6"]["gear"][::-1]
        s["roster"]["r4c6"]["gear"] = []
        self.assertEqual(tx.offer(s)["item"], "狂徒铠甲")
        s["roster"]["r1c4"]["name"] = "安妮"
        self.assertIsNone(tx.offer(s))
        self.assertFalse(tx.pending)

    def test_funding(self):
        s = self.new("fund")
        sale = funding_sale(s, ["金克丝"], 0)
        self.assertEqual(sale["name"], "拉克丝")
        for change in (
            dict(phase="combat"),
            dict(roster_verified=False),
            dict(pending_merge=True),
            dict(shop=["?"] * 5),
            dict(seconds_left=1),
        ):
            self.assertIsNone(funding_sale(dict(s, **change), ["金克丝"], 0))
        for prop in (
            dict(confirmed=False),
            dict(protected=True),
            dict(stars=2),
            dict(gear=["朔极之矛"]),
        ):
            r = deepcopy(s)
            r["roster"][sale["src"]].update(prop)
            self.assertNotEqual(
                (funding_sale(r, ["金克丝"], 0) or {}).get("src"), sale["src"]
            )
        b = deepcopy(s)
        b["loc"].pop(sale["src"])
        b["gold"] += UNITS[sale["name"]]["cost"] + 1
        self.assertIsNone(match_receipt(s, b, sale, None))

    def test_recovery(self):
        s = self.new("switch")
        move = board(s)["position"]
        self.assertIn("promote", move)
        s["loc"][move["dst"]] = s["loc"].pop(move["src"])
        s["roster"][move["dst"]] = s["roster"].pop(move["src"])
        self.p.promoting = (s["stage"], move["promote"], move["restore"])
        s["roster"][move["promote"]["src"]]["name"] = "加里奥"
        selected = self.p.select(s, {})[0][0]
        self.assertTrue(selected["recovery"])
        self.assertEqual(selected["dst"], move["src"])

    def test_xp_partial_is_not_level(self):
        s = self.new("level")
        j = dict(kind="level", xp_clicks=3, cost=12, expected_cap=20, expected_level=6)
        self.assertIsNone(match_receipt(s, dict(s, xp=14, gold=49), j, None))
        self.assertIsNone(match_receipt(s, dict(s, level=6, gold=52), j, None))
        self.assertFalse(valid(j, dict(s, xp=16)))

    def test_stalled_head(self):
        s = self.new("level")
        self.p.jobs.extend(["e 女神之泪 r1c3", "d"])
        self.p.expiry = clock() + 10
        self.assertIsNone(self.p.select(s, {})[0])
        self.p.blocked_since = clock() - 1
        j = self.p.select(s, {})[0][0]
        self.assertEqual(j["kind"], "level")
        self.assertFalse(self.p.jobs)

    def test_probe(self):
        s = self.new("fund")
        del s["roster"]["b3"]
        p = BenchProbe()
        p.opened(s, "b3", 10)
        with patch(
            "orders.local_relay.read_bench_panel", return_value=("拉克丝", 1, True)
        ):
            p.observe(s, None, 10.2)
            self.assertNotIn("b3", s["roster"])
            p.observe(s, None, 10.3)
            self.assertEqual(s["roster"]["b3"]["name"], "拉克丝")
        del s["roster"]["b3"]
        p.opened(s, "b3", 11)
        with patch(
            "orders.local_relay.read_bench_panel", return_value=("拉克丝", 1, False)
        ):
            for t in (11.2, 11.3):
                p.observe(s, None, t)
            self.assertNotIn("b3", s["roster"])
        p.observe(s, None, 13)
        self.assertIsNone(p.active)

    def test_mask(self):
        s = self.new("strip")
        self.p.enabled = {"want"}
        self.assertIsNone(self.p.select(s, gear(s))[0])
        self.p.enabled = {"equip"}
        for attr in (
            "stale",
            "paused",
            "stop_requested",
            "pending_merge",
            "user_takeover",
        ):
            self.assertIsNone(self.p.select(dict(s, **{attr: True}), gear(s))[0])
