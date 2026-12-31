import unittest
from .round_hub import RoundHub
from .story_panel import render


class HubTests(unittest.TestCase):
    def setUp(self):
        self.h = RoundHub()
        self.addCleanup(self.h.close)
        names = ["雷克顿", "安妮", "斯维因", "吉格斯", "佐伊", "辛德拉"]
        self.s = dict(
            mode="normal",
            stage="3-2",
            level=6,
            xp=6,
            gold=47,
            health=77,
            phase="combat",
            roster={
                "r1c" + str(i + 1): dict(name=n, stars=1, gear=[])
                for i, n in enumerate(names)
            },
            items=["锁子甲", "巨人腰带"],
            shop=["-"] * 5,
        )

    def test_order(self):
        r = self.h.evaluate(self.s)
        self.assertFalse(r["owner"])
        self.assertTrue(len(r["book"]["policy"]) > 60)
        self.assertEqual(len(r["top_items"]), 10)
        self.assertEqual(render(r["panel"]).size, (606, 246))
        s = dict(
            self.s, phase="prepare", shop=["安妮", "安妮", "梅尔", "塔里克", "辛德拉"]
        )
        a = self.h.evaluate(s)
        self.assertTrue(a["cache_hit"])
        self.assertLessEqual(sum(x["cost"] for x in a["shop"]), s["gold"])
        self.assertIsNone(self.h.evaluate(s, gate=dict(busy=True))["owner"])
        self.assertFalse(self.h.evaluate(dict(s, gold=34))["cache_hit"])
        self.assertFalse(self.h.evaluate(dict(s, mode="trial"))["cache_hit"])

    def test_stale(self):
        for patch in [
            dict(age_ms=400),
            dict(gold=None),
            dict(health=None),
            dict(dragging=True),
            dict(stop_requested=True),
        ]:
            s = dict(self.s, phase="prepare", shop=["安妮"] * 5, **patch)
            self.assertIsNone(self.h.evaluate(s)["owner"])

    def test_refresh(self):
        self.h.preload(self.s)
        a = self.h.tasks[1].result()
        weak = [
            k
            for k, v in a["augments"].items()
            if v["score"] is not None and v["score"] < 50 and not v.get("review")
        ][:3]
        s = dict(
            self.s,
            phase="prepare",
            offer_kind="augment",
            offers=weak,
            can_refresh=[True] * 3,
        )
        r = self.h.evaluate(s)
        self.assertEqual(r["choice"]["action"], "refresh")
        slot = r["choice"]["slot"]
        self.h.confirm_refresh(s["stage"], slot)
        self.assertNotEqual(self.h.evaluate(s)["choice"]["slot"], slot)
        self.assertNotEqual(
            self.h.evaluate(dict(s, can_refresh=None))["choice"]["action"], "refresh"
        )
        self.assertEqual(
            self.h.evaluate(dict(s, offers=["?"] * 3))["choice"]["action"], "wait"
        )
