"""Small local regression suite for independent tactical snapshots."""

from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
import unittest

from .briefing import combine
from .round_hub import panel_for
from .tactic_jobs import TACTICS, job_key
from .tempo import shortlist


def unit(name, stars=1):
    return dict(name=name, stars=stars, gear=[])


class TacticJobs(unittest.TestCase):
    def setUp(self):
        names = ["安妮", "伊莉丝", "吉格斯", "可酷伯", "佐伊"]
        self.s = dict(
            mode="normal",
            stage="3-2",
            level=5,
            xp=6,
            gold=42,
            health=85,
            phase="prepare",
            roster={f"r1c{i}": unit(n) for i, n in enumerate(names, 1)},
            items=["巨人腰带", "锁子甲", "女神之泪", "拳套"],
            shop=["安妮", "安妮", "吉格斯", "可酷伯", "妮蔻"],
        )

    def test_parallel_and_partial_results(self):
        s = deepcopy(self.s)
        result = {}
        with ThreadPoolExecutor(max_workers=3) as pool:
            futures = [pool.submit(fn, s) for fn in TACTICS.values()]
            for f in reversed(futures):
                part = f.result()
                self.assertFalse(result.keys() & part.keys())
                self.assertTrue(shortlist(s, part))
                result.update(part)
        result["panel"] = panel_for(s, result)
        combine(s, result)
        self.assertTrue(result["owner"])
        self.assertEqual(len(result["top_items"]), 10)
        self.assertLessEqual(sum(j["cost"] for j in result["shop"]), s["gold"])
        self.assertTrue(
            all(j["name"] == s["shop"][j["slot"] - 1] for j in result["shop"])
        )
        for p in result["formation"]["target"].values():
            p["gear"].append("修改返回值")
        self.assertEqual(s, self.s)

    def test_dependency_keys(self):
        s = self.s

        def changed(**patch):
            return {n for n in TACTICS if job_key(n, s) != job_key(n, s | patch)}

        self.assertEqual(changed(seconds_left=5, age_ms=75, drops=[1]), set())
        self.assertEqual(changed(shop=["-"] * 5), {"market"})
        self.assertEqual(changed(reserve=40), {"market"})
        self.assertEqual(changed(item_age_rounds=3), {"gear"})
        self.assertEqual(changed(protect=["安妮"]), {"formation"})
        self.assertEqual(changed(mode="trial"), set(TACTICS))
        self.assertEqual(changed(pending_merge=True), set(TACTICS))
        keys = {job_key(n, s) for n in TACTICS}
        s["roster"]["r1c1"]["gear"].append("日炎斗篷")
        self.assertTrue(all(job_key(n, s) not in keys for n in TACTICS))

    def test_choices_and_refresh_mask(self):
        s = self.s | dict(
            phase="choice",
            offers=["珠光莲花", "假人祭品", "浓缩咖啡"],
            can_refresh=[True] * 3,
        )
        result = TACTICS["gear"](s)
        self.assertIn(result["choice"]["action"], {"refresh", "choose"})
        self.assertEqual(shortlist(s, result)[0]["kind"], result["choice"]["action"])
        self.assertFalse(result["gear_jobs"])
        for patch in (
            dict(can_refresh=[False] * 3),
            dict(offers=["?"] * 3),
            dict(shop=["-"] * 5),
        ):
            self.assertNotEqual(job_key("gear", s), job_key("gear", s | patch))
        self.assertEqual(
            TACTICS["gear"](s | dict(offers=["?"] * 3))["choice"]["action"], "wait"
        )

    def test_formation_independent_full_bench(self):
        bench = [
            "纳尔",
            "纳尔",
            "凯隐",
            "吉格斯",
            "吉格斯",
            "佐伊",
            "佐伊",
            "妮蔻",
            "奥拉夫",
        ]
        roster = {f"b{i}": unit(n) for i, n in enumerate(bench, 1)}
        roster.update(r1c1=unit("塔里克", 3), r4c1=unit("烬", 3))
        s = self.s | dict(
            level=2,
            xp=None,
            roster=roster,
            plan=dict(core=["妮蔻", "纳尔"]),
            shop=["安妮"] * 5,
        )

        def sales(state):
            return [
                j
                for j in shortlist(state, TACTICS["formation"](state))
                if j["kind"] == "sell"
            ]

        self.assertEqual(len(sales(s)), 1)
        self.assertNotIn(sales(s)[0]["name"], {"妮蔻", "纳尔", "吉格斯", "佐伊"})
        for shop in (["纳尔"] * 5, ["安妮"] * 4 + ["?"], ["安妮"] * 4, ["-"] * 5):
            self.assertNotEqual(
                job_key("formation", s), job_key("formation", s | dict(shop=shop))
            )
            self.assertFalse(sales(s | dict(shop=shop)))

    def test_hidden_tray_does_not_block_market(self):
        s = self.s | dict(items=None)
        self.assertTrue(TACTICS["market"](s)["shop"])
        self.assertFalse(TACTICS["gear"](s)["gear_jobs"])
        self.assertFalse(TACTICS["market"](s | dict(roster=None))["shop"])

    def test_unknown_cash_and_pending_receipt(self):
        s = self.s | dict(gold=None)
        self.assertFalse(TACTICS["market"](s)["shop"])
        self.assertTrue(TACTICS["gear"](s)["gear_jobs"])
        self.assertFalse(TACTICS["formation"](s)["formation"]["jobs"])
        for f in TACTICS.values():
            partial = f(self.s | dict(pending_changes=True))
            self.assertFalse(shortlist(self.s, partial))
