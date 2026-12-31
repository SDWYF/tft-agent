"""Endgame scheduling without video capture, input or external access."""

import unittest
from copy import deepcopy
import numpy as np

from .econ_comp import plan
from .endgame_budget import (
    bench_clear_slots,
    danger_window,
    action_slots,
    review_spending,
)
from .tempo import shortlist


def unit(name, stars=1):
    return dict(name=name, stars=stars, gear=[])


class LateBudget(unittest.TestCase):
    def setUp(self):
        self.base = dict(
            mode="normal",
            stage="5-6",
            phase="prepare",
            gold=40,
            level=9,
            xp=8,
            health=23,
            rank=3,
            roster={
                "r1c1": unit("芮尔"),
                "b1": unit("芮尔"),
                "r4c2": unit("泽丽"),
                "b2": unit("泽丽"),
            },
            items=[],
            plan=dict(core=["泽丽", "芮尔"], target_level=10, reroll=False),
            shop=["-"] * 5,
            seconds_left=26,
            step_ms=5500,
            clock_required=True,
            bench_clear_slots=3,
        )

    def result(self, s):
        book = plan(s)
        return dict(
            book=book, panel={}, shop=[r for r in book["shop"] if r["action"] != "skip"]
        )

    def queue(self, **updates):
        s = dict(self.base, **updates)
        return shortlist(s, self.result(s))

    def test_start_before_elimination_without_flushing_healthy_gold(self):
        self.assertEqual(plan(self.base)["economy"]["reserve"], 0)
        self.assertEqual(plan(dict(self.base, health=54))["economy"]["reserve"], 40)
        self.assertEqual(plan(dict(self.base, stage="3-2"))["economy"]["reserve"], 40)
        self.assertFalse(danger_window(dict(self.base, mode="trial"), 10))
        self.assertEqual(danger_window(self.base, 10)["horizon"], 2)
        self.assertEqual(danger_window(dict(self.base, health=6), 12)["horizon"], 1)
        self.assertFalse(danger_window(dict(self.base, health=None), 10))

    def test_recent_loss_expiry(self):
        s = dict(self.base, recent_loss=22, loss_age_ms=200, health=41)
        self.assertTrue(danger_window(s, 10))
        self.assertFalse(danger_window(dict(s, loss_age_ms=46000), 10))

    def test_high_fee_pair_beats_generic_level_and_tweaks(self):
        s = dict(self.base, shop=["芮尔", "-", "-", "-", "-"])
        result = self.result(s)
        q = shortlist(s, result)
        self.assertEqual((q[0]["name"], q[0]["slot"], q[0]["kind"]), ("芮尔", 1, "buy"))
        self.assertTrue(q[0]["merge"])
        self.assertEqual(result["endgame"]["action"], "merge")
        self.assertIn("核星", result["panel"]["economy"])

    def test_avoid_spending_without_recent_verified_data(self):
        s = self.base
        result = self.result(s)
        jobs = [dict(kind="roll", cost=2)]
        for update in (
            dict(health=None),
            dict(health=0),
            dict(gold=None),
            dict(gold=6),
            dict(stage="6-1"),
            dict(level=8),
            dict(phase="unknown"),
            dict(phase="combat"),
            dict(bench_clear_slots=None),
            dict(bench_unknown=True),
            dict(seconds_left=None),
            dict(pending_merge=True),
            dict(pending_changes=True),
            dict(locked=True),
            dict(shop=["?"] * 5),
        ):
            self.assertFalse(
                review_spending(dict(s, **update), deepcopy(result), jobs), update
            )

    def test_cover_ticket_and_next_input(self):
        self.assertFalse(self.queue(seconds_left=11))
        self.assertFalse(self.queue(gold=6))
        self.assertFalse(self.queue(gold=20, reserve=14))
        self.assertFalse(self.queue(shop=["?"] * 5))
        self.assertFalse(self.queue(step_ms=0))
        self.assertEqual(action_slots(dict(self.base, seconds_left=26)), 4)
        s = dict(self.base, seconds_left=13, gold=7)
        result = self.result(s)
        q = shortlist(s, result)
        self.assertEqual((q[0]["kind"], q[0]["cost"], q[0]["steps"]), ("roll", 2, 2))
        self.assertEqual(result["endgame"]["cap"], 1)
        self.assertFalse(self.queue(gold=4, free_rolls=1))
        self.assertEqual(self.queue(gold=5, free_rolls=1)[0]["cost"], 0)

    def test_physical_bench_evidence_limits_virtual_space(self):
        s = dict(self.base, bench_clear_slots=0)
        self.assertFalse(shortlist(s, self.result(s)))
        s.update(health=75, shop=["阿狸", "-", "-", "-", "-"])
        jobs = [dict(kind="buy", name="阿狸", slot=1), dict(kind="roll", cost=2)]
        self.assertFalse(review_spending(s, self.result(s), jobs))
        self.assertIsNone(bench_clear_slots(np.zeros((720, 1280, 3), np.uint8)))
        self.assertIsNone(bench_clear_slots(np.zeros((1080, 1920, 3), np.uint8)))
        self.assertIsNone(bench_clear_slots(None))

    def test_keep_last_slot_for_actionable_upgrade(self):
        s = dict(
            self.base,
            level=8,
            roster={"r1c1": unit("希瓦娜")},
            bench_clear_slots=1,
            health=6,
            shop=["希瓦娜", "-", "-", "-", "-"],
            plan=dict(core=["希瓦娜"]),
        )
        result = self.result(s)
        self.assertFalse(shortlist(s, result))
        self.assertEqual(result["endgame"]["action"], "hold")
        s["bench_clear_slots"] = 2
        self.assertFalse(shortlist(s, self.result(s)))
        s["health"] = 23
        self.assertEqual(shortlist(s, self.result(s))[0]["kind"], "buy")

    def test_no_predicted_merge_before_first_receipt(self):
        s = dict(
            self.base,
            roster={"r1c1": unit("芮尔")},
            shop=["芮尔", "芮尔", "-", "-", "-"],
        )
        r = self.result(s)
        q = shortlist(s, r)
        self.assertFalse(any(j.get("merge") for j in q))
        self.assertEqual(q[0]["slot"], 1)

    def test_no_emergency_before_four_or_in_trial(self):
        for update in (dict(mode="trial"), dict(stage="3-3"), dict(health=56)):
            jobs = [dict(kind="level"), dict(kind="roll")]
            self.assertEqual(review_spending(dict(self.base, **update), {}, jobs), jobs)

    def test_unknown_or_wrong_stage_does_not_emit_buttons(self):
        for phase in ("combat", "unknown", "result", "choice"):
            self.assertFalse(self.queue(phase=phase))

    def test_non_core_field_pair_remains_visible(self):
        s = dict(
            self.base,
            roster={"r1c2": unit("芮尔"), "b1": unit("芮尔"), "r4c2": unit("泽丽", 2)},
            plan=dict(core=["泽丽"], target_level=10),
        )
        b = plan(s)["economy"]
        self.assertEqual(b["roll_targets"], ["芮尔"])
        self.assertFalse(b["level_now"])
        self.assertNotIn("泽丽", b["roll_targets"])

    def test_full_board_rejects_fake_gains_and_replacement_losses(self):
        from .endgame_budget import promotion

        # Removing Jax loses the two-guardian breakpoint even if a shop unit
        # keeps the swiftstriker count unchanged.
        s = dict(
            self.base,
            level=3,
            xp=0,
            health=6,
            roster={
                "r1c1": unit("贾克斯"),
                "r1c2": unit("蕾欧娜", 2),
                "r4c1": unit("芸阿娜", 2),
            },
            shop=["洛克", "-", "-", "-", "-"],
        )
        b = plan(s)
        self.assertIsNone(promotion(s, b, "洛克"))
        self.assertFalse(
            any(j.get("name") == "洛克" for j in shortlist(s, self.result(s)))
        )
        s.update(
            level=8,
            roster={
                f"r{1 + i // 5}c{1 + i % 5}": unit(n, 2 if i < 5 else 1)
                for i, n in enumerate(
                    [
                        "凯南",
                        "艾克",
                        "德莱文",
                        "赛娜",
                        "雷克顿",
                        "芮尔",
                        "永恩",
                        "蕾欧娜",
                    ]
                )
            },
            shop=["悠米", "亚索", "-", "-", "-"],
        )
        self.assertIsNone(promotion(s, plan(s), "悠米"))
        self.assertIsNone(promotion(s, plan(s), "亚索"))
        self.assertFalse(any(j["kind"] == "buy" for j in shortlist(s, self.result(s))))

    def test_legitimate_upgrade_reserves_buy_and_field_steps(self):
        s = dict(
            self.base,
            level=2,
            xp=0,
            health=6,
            roster={"r1c1": unit("凯南", 2), "r1c2": unit("安妮")},
            shop=["蕾欧娜", "-", "-", "-", "-"],
            plan=dict(core=["蕾欧娜"]),
        )
        q = shortlist(s, self.result(s))
        self.assertEqual(
            (q[0]["name"], q[0]["replace"], q[0]["steps"]), ("蕾欧娜", "r1c2", 3)
        )
        self.assertEqual(q[0]["losses"], [])
        self.assertIn("护卫", q[0]["gains"])
        self.assertFalse(
            any(
                j["kind"] == "buy"
                for j in shortlist(dict(s, seconds_left=10), self.result(s))
            )
        )

    def test_single_finish_precedes_speculative_roll(self):
        s = dict(self.base, health=6, items=["拳套"], equip_steps=3)
        s["roster"]["r4c2"]["gear"] = ["反曲之弓"]
        jobs = [
            dict(
                kind="equip",
                pos="r4c2",
                target="泽丽",
                name="最后的轻语",
                stars=1,
                expected_gear=["反曲之弓"],
                slots=[1],
                use=["拳套"],
                priority=88,
            )
        ]
        res = self.result(s)
        res["gear_jobs"] = jobs
        q = shortlist(s, res)
        self.assertEqual(q[0]["kind"], "equip")
        self.assertEqual(res["endgame"]["action"], "equip")
        self.assertFalse(any(j["kind"] == "roll" for j in q))
