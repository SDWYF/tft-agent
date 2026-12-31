"""Regression tests for the cross-session review. No client, credentials, or mouse."""

from collections import Counter
from copy import deepcopy
import json
import unittest
import numpy as np
from .choice_ahead import prepare
from .engine import equip
from .lineup_track import apply_intent, track
from .shop_fallback import recover
from .stream_plans import _recipe
from .tempo import schedule
from .round_hub import RoundHub
from .record_notes import sample_period


def unit(name, stars=2, gear=()):
    return dict(name=name, stars=stars, gear=list(gear))


def state():
    return dict(
        set=19,
        stage="5-2",
        mode="normal",
        phase="prepare",
        level=8,
        own_board=True,
        gold=27,
        health=6,
        items=["拳套", "暴风大剑"],
        roster={
            "r1c3": unit("凯南"),
            "r1c4": unit("艾克"),
            "r4c1": unit("赛娜", gear=["最后的轻语", "朔极之矛"]),
        },
        shop=["亚索", "洛克", "拉克丝", "辛德拉", "奎桑提"],
    )


class DuoTests(unittest.TestCase):
    def test_power_spike_without_spending_explicit_reserve(self):
        s = state()
        s.update(
            health=95,
            stage="3-6",
            level=7,
            xp=2,
            gold=53,
            shop=["烬", "塔里克", "卡莎", "卡特琳娜", "凯尔"],
            roster={
                k: unit(n, 1)
                for k, n in zip(
                    ("r1c2", "r1c3", "r1c4", "r4c1", "r4c2", "r4c3", "r4c4"),
                    ("伊莉丝", "瑟提", "贾克斯", "吉格斯", "芸阿娜", "巴德", "安妮"),
                )
            },
        )
        s.update(step_ms=5100, seconds_left=25, items=[])
        q = apply_intent(s)
        self.assertIn("凯尔", q["focus"])
        hub = RoundHub()
        self.addCleanup(hub.close)
        x = hub.evaluate(s, now_ms=1)
        self.assertEqual(x["queue"][0]["name"], "凯尔")
        y = hub.evaluate(dict(s, reserve=50), now_ms=2)
        self.assertNotIn("凯尔", [j["name"] for j in y["shop"]])

    def test_fast_feedback_sampling(self):
        self.assertEqual(sample_period({}, 4), 0.2)
        self.assertEqual(sample_period({}, 0.25), 0.1)
        self.assertEqual(sample_period({"phase": "prepare"}, 6), 0.1)

    def test_unlocked_not_owned(self):
        s = state()
        q = apply_intent(s)
        self.assertIn("亚索", q["focus"])
        self.assertEqual(q["reference"], "unverified")
        self.assertEqual(q["carry"]["name"], "赛娜")
        self.assertNotIn("亚索", [p["name"] for p in s["roster"].values()])
        self.assertIn("亚索", s["plan"]["core"])
        self.assertFalse(track(dict(s, own_board=False)))
        self.assertFalse(track(dict(s, mode="trial")))
        self.assertFalse(track(dict(s, health=0)))

    def test_caption_is_not_plan(self):
        s = state()
        s.update(route="泽丽和凯尔", shop=["?"] * 5)
        self.assertNotIn("泽丽", apply_intent(s)["focus"])
        s["plan"] = dict(core=["亚索", "赛娜"])
        q = apply_intent(s)
        self.assertIn("亚索", q["pending_unlock"])
        self.assertEqual(q["basis"], "explicit")
        self.assertNotIn("亚索", q["traits"])

    def test_finish_third_slot(self):
        s = state()
        p = unit("芸阿娜", gear=["无尽之刃", "鬼索的狂暴之刃", "反曲之弓"])
        s.update(roster={"r4c5": p}, items=["拳套"])
        jobs = prepare(s)["jobs"]
        self.assertEqual(jobs[0]["name"], "最后的轻语")
        self.assertEqual(jobs[0]["use"], ["拳套"])
        self.assertFalse(schedule(dict(s, rejected_slots=[1]), jobs))
        sim = dict(pieces={"r4c5": deepcopy(p)}, items=["拳套"])
        equip(sim, dict(dst="r4c5", item="拳套", name="芸阿娜"))
        self.assertEqual(sim["pieces"]["r4c5"]["gear"][-1], "最后的轻语")
        self.assertEqual(len(sim["pieces"]["r4c5"]["gear"]), 3)
        self.assertEqual(_recipe("最后的轻语", p["gear"], Counter(["拳套"])), ["拳套"])
        self.assertFalse(prepare(dict(s, items=["狂徒铠甲"]))["jobs"])
        self.assertFalse(prepare(dict(s, items=["最后的轻语"]))["jobs"])

    def test_rejected_slot_can_choose_duplicate(self):
        s = state()
        s.update(
            roster={"r1c2": unit("艾克", gear=["锁子甲"])},
            items=["负极斗篷", "负极斗篷"],
            rejected_slots=[2],
        )
        job = prepare(s)["jobs"][0]
        self.assertEqual(job["slots"], [1])
        self.assertEqual(job["name"], "石像鬼石板甲")

    def test_gear_gap_and_handoff(self):
        s = state()
        s["roster"]["r4c5"] = unit("泽丽", gear=["暴风大剑"])
        q = apply_intent(s)
        self.assertEqual(q["carry"]["name"], "泽丽")
        self.assertEqual(q["carry"]["needs"], 2)
        self.assertTrue(any("交接" in n for n in q["needs"]))
        json.dumps(prepare(s), ensure_ascii=False)

    def test_no_unknown_fallback_false_hit(self):
        shop = ["?", "-", "凯尔", "?", "亚索"]
        for img in [
            np.zeros((1152, 2048, 3), np.uint8),
            np.random.default_rng(17).integers(0, 256, (1080, 1920, 3), dtype=np.uint8),
        ]:
            self.assertEqual(recover(img, shop), shop)
