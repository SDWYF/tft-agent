"""Non-sending scheduler and demonstration regressions."""

from unittest import TestCase
from unittest.mock import Mock
from .handoff import worker_order
from .standard_port import StandardPort
from .tempo import purchase_window
from .record_notes import sample_period
from .demonstrations import sampling, pairs
from .test_coordination import data, unit
from .duplex import DuplexSession


class TestHandoff(TestCase):
    def setUp(self):
        self.s = data()
        self.s.update(
            pts=7.2,
            shop=["-", "卡特琳娜", "凯南", "纳尔", "凯隐"],
            gold=2,
            stage="1-3",
            roster_verified=True,
            bench_clear_slots=6,
            ops={"buy": True},
            level=2,
            roster={"r1c4": unit("瑟提"), "b1": unit("凯隐")},
            loc={"r1c4": (383, 185), "b1": (200, 312)},
        )
        self.s.update(items=[])
        self.p = StandardPort(Mock())
        self.addCleanup(self.p.close)
        self.p.enabled = {"buy", "move", "equip", "position"}
        self.h = self.p.handoff
        self.buy = dict(kind="buy", name="卡特琳娜", slot=2, cost=1, action="buy")
        self.move = dict(kind="move", name="凯隐", src="b1", dst="r1c5")
        self.before = dict(self.s, shop=["佐伊"] + self.s["shop"][1:])
        self.h.record(dict(kind="buy", slot=1), self.before, "confirmed", "arrival", 7)
        self.view = dict(
            queue=[self.move],
            current_buys=[dict(self.buy, window=purchase_window(self.s, self.buy))],
        )

    def pick(self, s=None):
        result, n = self.p.select(s or self.s, self.view)
        return result[0]["kind"] if result else None

    def test_independent_buy_uses_exact_same_shop_only(self):
        self.assertEqual(self.pick(), "buy")
        for alt in (
            dict(pts=8.1),
            dict(seconds_left=3),
            dict(gold=3),
            dict(bench_clear_slots=1),
            dict(stage="1-4"),
            dict(geometry_verified=False),
            dict(shop=["-", "卡特琳娜", "凯南", "纳尔", "佐伊"]),
        ):
            self.assertEqual(self.pick(dict(self.s, **alt)), "move")
        self.p.floor = 2
        self.assertEqual(self.pick(), "move")

    def test_no_followup_after_unverified_receipt_or_merge(self):
        for why in ("paid_only", "merge", "field_merge"):
            self.h.record(dict(kind="buy", slot=1), self.before, "confirmed", why, 7)
            self.assertEqual(self.pick(), "move")

    def test_post_buy_market_worker_and_selector(self):
        with DuplexSession() as d:
            d.tick(self.s, observed_ms=7200)
            self.assertTrue(d.lane.flow.drain())
            view = d.lane.flow.snapshot()
            self.assertFalse(view.get("errors"))
            self.assertTrue(view.get("current_buys"))
            self.view = view
            self.assertEqual(self.pick(), "buy")

    def test_never_promote_preview(self):
        self.view["current_buys"][0]["preview"] = True
        self.assertEqual(self.pick(), "move")

    def test_explicit_jobs_and_recovery_keep_order(self):
        ops = [(self.buy, None, "watch"), (self.move, None, "directive")]
        self.assertEqual(self.h.pick(ops, self.s, 7.2), ops[1])
        ops[-1] = (dict(self.move, continuation=True), None, "formation")
        self.assertEqual(self.h.pick(ops, self.s, 7.2), ops[-1])

    def test_old_gear_gets_turn_over_repeated_buy(self):
        gear = (dict(kind="equip", item="暴风大剑", pos="r4c2"), None, "gear")
        for i in range(4):
            market = (dict(self.buy, slot=i + 1), None, "watch")
            got = self.h.pick([market, gear], self.s, 9 + i * 0.5)
            if not i:
                self.assertEqual(got, market)
        self.assertEqual(got, gear)

    def test_no_roll_over_valid_target(self):
        rows = [
            (dict(kind="roll"), None, "pressure_search"),
            (self.buy, None, "market"),
        ]
        self.assertEqual(self.h.pick(rows, self.s, 8), rows[1])

    def test_feedback_and_queue(self):
        self.assertEqual(sample_period({"input_pending": "buy"}, 0.2), 0.05)
        jobs = ["market", "gear", "formation"]
        self.assertEqual(tuple(worker_order(jobs, self.s))[:2], ("formation", "market"))
        self.assertEqual(
            worker_order(jobs, dict(self.s, normal_coordination=False)), jobs
        )

    def test_matching_only_by_ticket_would_corrupt_split_runs(self):
        logs = []
        for k in ["buy", "move"]:
            logs.extend(
                [
                    dict(event="accepted", ticket=1, job={"kind": k}),
                    dict(event="confirmed", ticket=1, kind=k),
                ]
            )
        self.assertEqual([b["kind"] for a, b in pairs(logs)], ["buy", "move"])

    def test_no_receipt_for_gold_alone(self):
        obs = [(0.1, 3, ["佐伊"] * 5), (0.2, 3, ["佐伊"] * 5)]
        self.assertEqual(
            sampling(obs, [dict(time_s=0.1, gold=3, slot=1)], 0.05), [None]
        )

    def test_uncertain_bench_does_not_block_known_fielding(self):
        self.s.update(field_verified=True, roster_verified=False)
        self.s["loc"].update(b2=(225, 309), b3=(270, 312))
        self.p.stable = 2
        self.assertEqual(self.pick(), "move")
        self.s["uncertain"] = ["b1"]
        self.assertIsNone(self.pick())
        self.s["uncertain"] = []
        self.s["roster"]["b1"]["confirmed"] = False
        self.assertIsNone(self.pick())

    def test_unseen_slot_cannot_create_merge_or_harm_interest(self):
        self.s.update(field_verified=True, roster_verified=False)
        self.s["loc"].update(b2=(225, 309))
        self.p.stable = 2
        self.assertEqual(self.pick(), "buy")
        self.s["roster"]["r1c4"]["name"] = "卡特琳娜"
        self.assertEqual(self.pick(), "move")
        self.s["roster"]["r1c4"]["name"] = "瑟提"
        self.s["gold"] = 10
        self.view["current_buys"][0]["window"] = purchase_window(self.s, self.buy)
        self.assertEqual(self.pick(), "move")

    def test_pure_reposition_only_retains_unexpired_shop(self):
        self.h.record(
            dict(kind="move", src="r1c4", dst="r1c2"),
            self.s,
            "confirmed",
            "placed",
            7.25,
        )
        self.assertTrue(self.h.same_shop(self.s, 7.5))
        self.assertFalse(self.h.same_shop(self.s, 8.1))
        self.h.record(self.move, self.s, "confirmed", "placed", 7.3)
        self.assertFalse(self.h.same_shop(self.s, 7.4))
