"""Stable offline observations only. No input adapters or recordings are created."""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from pathlib import Path
import unittest

from .reaction_feedback import FeedbackLedger


def unit(name="安妮", stars=1, gear=()):
    return dict(name=name, stars=stars, gear=list(gear))


class ReactionTests(unittest.TestCase):
    def setUp(self):
        self.s = dict(
            mode="normal",
            stage="2-2",
            phase="prepare",
            gold=16,
            level=4,
            xp=6,
            shop=["安妮", "佐伊", "妮蔻", "塔里克", "伊莉丝"],
        )
        self.buy = dict(op="buy", slot=1, name="安妮")
        self.after = dict(self.s, gold=14, shop=["-", *self.s["shop"][1:]])
        self.ledger = FeedbackLedger()

    def bind(self, before, action):
        ledger = FeedbackLedger()
        self.assertEqual(ledger.observe(before, 0), [])
        self.assertTrue(ledger.expect(action, 25))
        self.assertTrue(ledger.pending)
        return ledger

    def test_visible_purchase_without_action_is_only_possible(self):
        self.ledger.observe(self.s, 0)
        (row,) = self.ledger.observe(self.after, 120)
        self.assertEqual(
            (row["kind"], row["slot"], row["name"], row["status"]),
            ("buy", 1, "安妮", "possible"),
        )
        self.assertEqual(row["source"], "inferred")
        self.assertFalse(row["evidence"]["roster_available"])
        self.assertFalse(row["evidence"]["action_recorded"])
        self.assertEqual(self.ledger.observe(self.after, 200), [])

    def test_partial_debit_and_tile_recheck(self):
        for first in (dict(self.s, gold=14), dict(self.s, shop=self.after["shop"])):
            for bound in (True, False):
                ledger = FeedbackLedger()
                ledger.observe(self.s, 0)
                if bound:
                    self.assertTrue(ledger.expect(self.buy, 20))
                self.assertEqual(
                    ledger.observe(dict(first, needs_recheck=True), 120), []
                )
                self.assertFalse(ledger.expect(self.buy, 150))
                (r,) = ledger.observe(self.after, 230)
                self.assertEqual(r["status"], "confirmed" if bound else "possible")
                self.assertFalse(r["evidence"]["roster_verified"])
                self.assertEqual(r["evidence"]["scope"], "shop_gold")
        ledger = self.bind(self.s, self.buy)
        self.assertEqual(ledger.observe(dict(self.s, gold=14), 100), [])
        self.assertEqual(ledger.observe(self.after, 160)[0]["status"], "confirmed")

    def test_purchase_merge_or_conflicting_roster(self):
        before = dict(self.s, roster={"r1c1": unit(), "b1": unit()})
        after = dict(self.after, roster={"r1c1": unit(stars=2)})
        ledger = self.bind(before, self.buy)
        self.assertEqual(
            ledger.observe(dict(self.after, roster=before["roster"]), 100), []
        )
        (row,) = ledger.observe(after, 190)
        self.assertTrue(row["evidence"]["roster_verified"])
        self.assertEqual(row["status"], "confirmed")
        ledger = self.bind(before, self.buy)
        wrong = dict(self.after, roster={"b1": unit("佐伊")})
        self.assertEqual(ledger.observe(wrong, 160)[0]["status"], "rejected")
        ledger = FeedbackLedger()
        ledger.observe(before, 0)
        (r,) = ledger.observe(after, 140)
        self.assertEqual(r["status"], "possible")
        self.assertTrue(r["evidence"]["roster_verified"])

    def test_incomplete_or_ambiguous_shop_is_not_a_buy(self):
        invalid = [
            dict(self.s, gold=17),
            dict(self.after, gold=13),
            dict(self.after, gold=16),
            dict(self.after, shop=["-", "-", *self.s["shop"][2:]]),
            dict(self.after, shop=["-", "?", *self.s["shop"][2:]]),
            dict(self.after, level=5, xp=0),
            dict(self.after, stale=True),
            dict(self.after, phase="combat"),
            dict(self.after, stage="2-3"),
        ]
        for obs in invalid:
            ledger = FeedbackLedger()
            ledger.observe(self.s, 0)
            self.assertEqual(ledger.observe(obs, 120), [], obs)
        ledger = self.bind(self.s, self.buy)
        self.assertEqual(
            ledger.observe(dict(self.after, gold=13), 120)[0]["status"], "rejected"
        )

    def test_never_bind_second_command_or_reuse_id(self):
        action = dict(self.buy, id="不记录原始编号", reason="不输出备注")
        before = deepcopy(self.s)
        before["account"] = "不输出账号"
        ledger = self.bind(before, action)
        self.assertFalse(ledger.expect(dict(op="roll"), 40))
        before["shop"][0] = "?"
        action["name"] = "佐伊"
        (row,) = ledger.observe(self.after, 130)
        encoded = json.dumps(row, ensure_ascii=False, allow_nan=False)
        self.assertEqual(row["name"], "安妮")
        for text in ("不记录原始编号", "不输出备注", "不输出账号"):
            self.assertNotIn(text, encoded)
        self.assertFalse(ledger.expect(dict(op="roll", id=action["id"]), 140))

    def test_timeout_round_and_backward_clock(self):
        for t, frame, reason in (
            (2600, self.after, "timeout"),
            (100, dict(self.after, stage="2-3"), "stage_changed"),
            (100, dict(self.after, phase="combat"), "phase_changed"),
            (100, dict(self.after, stop_requested=True), "stopped"),
            (100, dict(self.after, mode="trial"), "mode_changed"),
        ):
            ledger = self.bind(self.s, self.buy)
            self.assertEqual(ledger.observe(self.after, 10), [])
            (row,) = ledger.observe(frame, t)
            self.assertEqual(
                (row["status"], row["evidence"]["reason"]), ("uncertain", reason)
            )
            self.assertFalse(ledger.pending)
            self.assertEqual(ledger.observe(frame, t + 1), [])
        ledger = self.bind(self.s, self.buy)
        self.assertEqual(ledger.observe(self.s, 2400), [])
        self.assertEqual(ledger.observe(None, 2600)[0]["status"], "uncertain")

    def test_one_star_sell_needs_roster_and_price(self):
        before = dict(self.s, roster={"b1": unit(gear=["女神之泪"])}, items=[])
        after = dict(self.s, roster={}, items=["女神之泪"], gold=18)
        ledger = self.bind(before, dict(kind="sell", src="b1"))
        (row,) = ledger.observe(after, 110)
        self.assertEqual(
            (row["kind"], row["name"], row["status"]), ("sell", "安妮", "confirmed")
        )
        self.assertTrue(row["evidence"]["roster_verified"])
        ledger = self.bind(before, dict(kind="sell", src="b1"))
        self.assertEqual(
            ledger.observe(dict(after, gold=17), 140)[0]["status"], "rejected"
        )
        ledger = self.bind(self.s, dict(kind="sell", name="安妮", src="b1"))
        self.assertEqual(ledger.observe(dict(self.s, gold=18), 130), [])
        self.assertEqual(ledger.observe(None, 3000)[0]["status"], "uncertain")

    def test_move_swap_and_equip(self):
        before = dict(self.s, roster={"b1": unit(), "r1c4": unit("佐伊")})
        moved = dict(self.s, roster={"r2c3": unit(), "r1c4": unit("佐伊")})
        swapped = dict(self.s, roster={"b1": unit("佐伊"), "r1c4": unit()})
        for op, dst, after in (("move", "r2c3", moved), ("swap", "r1c4", swapped)):
            ledger = self.bind(before, dict(kind=op, src="b1", dst=dst))
            self.assertEqual(ledger.observe(after, 150)[0]["status"], "confirmed")
            ledger = FeedbackLedger()
            ledger.observe(before, 0)
            (row,) = ledger.observe(after, 150)
            self.assertEqual((row["kind"], row["status"]), (op, "possible"))
        for existing, final in (([], ["暴风大剑"]), (["女神之泪"], ["朔极之矛"])):
            before = dict(
                self.s, roster={"b1": unit(gear=existing)}, items=["暴风大剑"]
            )
            after = dict(self.s, roster={"b1": unit(gear=final)}, items=[])
            ledger = self.bind(before, dict(kind="equip", item="暴风大剑", dst="b1"))
            (row,) = ledger.observe(after, 150)
            self.assertEqual((row["kind"], row["status"]), ("equip", "confirmed"))

    def test_paid_roll_xp_and_level(self):
        for kind, before, after in (
            (
                "roll",
                self.s,
                dict(self.s, gold=14, shop=list(reversed(self.s["shop"]))),
            ),
            ("level", self.s, dict(self.s, gold=12, level=5, xp=0)),
            ("xp", dict(self.s, xp=2), dict(self.s, gold=12, xp=6)),
        ):
            ledger = self.bind(before, dict(op=kind))
            (row,) = ledger.observe(after, 200)
            self.assertEqual((row["kind"], row["status"]), (kind, "confirmed"))
            ledger = FeedbackLedger()
            ledger.observe(before, 0)
            (row,) = ledger.observe(after, 200)
            self.assertEqual((row["kind"], row["status"]), (kind, "possible"))

    def test_bad_data_and_concurrent_duplicates(self):
        ledger = FeedbackLedger()
        self.assertFalse(ledger.expect(self.buy, 1))
        for t, v in enumerate(
            (
                None,
                [],
                {},
                dict(self.s, shop=[{}] * 5),
                dict(self.s, roster={"b1": {}}),
                dict(self.s, gold=False),
                dict(self.s, xp=999),
            )
        ):
            self.assertEqual(ledger.observe(v, t), [])
        ledger.observe(self.s, 100)
        for cmd in (
            None,
            dict(op="buy", slot=0),
            dict(op="buy", slot=True),
            dict(op="buy", slot=1, name="佐伊"),
            dict(op="attack"),
        ):
            self.assertFalse(ledger.expect(cmd, 105))
        self.assertEqual(ledger.observe(self.after, float("nan")), [])
        with ThreadPoolExecutor(max_workers=3) as pool:
            rows = list(pool.map(lambda t: ledger.observe(self.after, t), [200] * 6))
        self.assertEqual(sum(map(len, rows)), 1)

    def test_market_only_preserves_actual_phase_and_never_binds(self):
        for before, after in (
            ("combat", "unknown"),
            ("prepare", "unknown"),
            ("unknown", "unknown"),
            ("unknown", "combat"),
            ("unknown", "prepare"),
        ):
            with self.subTest(before=before, after=after):
                ledger = FeedbackLedger()
                a = dict(
                    self.s,
                    phase=before,
                    market_only=before == "unknown",
                    roster={"b1": unit()},
                )
                b = dict(
                    self.after,
                    phase=after,
                    market_only=after == "unknown",
                    roster={"b1": unit(), "b2": unit()},
                )
                self.assertEqual(ledger.observe(a, 10), [])
                if before == "unknown":
                    self.assertFalse(ledger.expect(self.buy, 15))
                (r,) = ledger.observe(b, 100)
                self.assertEqual(
                    (r["kind"], r["source"], r["status"]),
                    ("buy", "inferred", "possible"),
                )
                self.assertTrue(r["read_only"])
                self.assertTrue(r["evidence"]["market_only"])
                self.assertFalse(r["evidence"]["roster_verified"])
                self.assertEqual(
                    (r["evidence"]["phase_before"], r["evidence"]["phase_after"]),
                    (before, after),
                )
                if after == "unknown":
                    self.assertFalse(ledger.expect(dict(op="roll"), 125))
                self.assertEqual(ledger.observe(b, 160), [])

    def test_market_only_never_confirms_action_or_infers_other_changes(self):
        partial = dict(self.s, phase="unknown", market_only=True, level=None, xp=None)
        ledger = self.bind(self.s, self.buy)
        self.assertEqual(
            ledger.observe(dict(self.after, phase="unknown", market_only=True), 90), []
        )
        self.assertTrue(ledger.pending)
        self.assertEqual(ledger.observe(self.after, 120)[0]["source"], "recorded")
        for update in (
            dict(gold=12),
            dict(gold=14, shop=list(reversed(self.s["shop"]))),
            dict(gold=14, stage="2-3", shop=self.after["shop"]),
            dict(gold=14, needs_recheck=True, shop=self.after["shop"]),
            dict(gold=14, market_only=False, shop=self.after["shop"]),
        ):
            ledger = FeedbackLedger()
            ledger.observe(partial, 0)
            self.assertEqual(ledger.observe(partial | update, 150), [])
        ledger = FeedbackLedger()
        ledger.observe(partial, 0)
        (r,) = ledger.observe(self.after, 200)
        self.assertEqual(r["status"], "possible")
        self.assertTrue(r["evidence"]["market_only"])

    def test_real_preplan_pair_stability(self):
        """Read only adjacent equal public HUD fields from recorded observations."""
        root = Path(__file__).resolve().parents[1] / "work" / "preplan"
        for clip in ("R1", "T1"):
            path = root / (clip + ".jsonl")
            if not path.is_file():
                self.skipTest(f"未保留本机录像读数 {clip}")
            ledger = FeedbackLedger()
            public_market = FeedbackLedger()
            prior = None
            counts = Counter()
            extra = []
            with path.open(encoding="utf-8") as file:
                for line in file:
                    packet = json.loads(line)
                    s = packet["s"]
                    key = tuple(
                        s.get(k)
                        for k in (
                            "round",
                            "level",
                            "xp",
                            "gold",
                            "shop",
                            "phase",
                            "dragging",
                        )
                    )
                    if prior == key:
                        t = round(packet["t"] * 1000)
                        for row in ledger.observe(s, t):
                            self.assertEqual(row["status"], "possible")
                            self.assertFalse(row["evidence"]["roster_verified"])
                            counts[row["kind"]] += 1
                        obs = dict(s, market_only=s.get("phase") == "unknown")
                        for row in public_market.observe(obs, t):
                            self.assertEqual(row["status"], "possible")
                            if row["evidence"]["market_only"]:
                                self.assertEqual(row["kind"], "buy")
                                self.assertEqual(row["source"], "inferred")
                                extra.append((t, row["name"]))
                    prior = key
            self.assertGreater(counts["buy"], 0, clip)
            self.assertTrue(extra, clip)
