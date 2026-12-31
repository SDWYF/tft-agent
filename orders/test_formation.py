"""Synthetic cases and a read-only replay of a documented ordinary board."""

import json
from copy import deepcopy
import unittest
import tft
from .formation import plan
from .econ_comp import FIELD


def p(n, s=1, *gear):
    return {"name": n, "stars": s, "gear": list(gear)}


def run(roster, level, **kw):
    return plan(dict(roster=roster, level=level, **kw))


class FormationTests(unittest.TestCase):
    def test_duplication_without_double_count(self):
        r = {
            "r1c4": p("内瑟斯", 2),
            "r1c6": p("艾克"),
            "b1": p("内瑟斯", 2),
            "r4c3": p("烬", 2),
        }
        s = run(r, 3)
        self.assertEqual(s["traits"]["古典乐"]["count"], 2)
        self.assertEqual(s["traits"]["护卫"]["count"], 1)
        self.assertNotIn("艾克", [x["name"] for x in s["target"].values()])
        self.assertEqual([x["name"] for x in s["target"].values()].count("内瑟斯"), 2)

    def test_active_breakpoints_can_outweigh_duplicate(self):
        r = {
            "r1c4": p("内瑟斯", 2),
            "r1c6": p("艾克"),
            "b1": p("内瑟斯", 2),
            "r4c1": p("拉克丝", 2),
            "r1c2": p("扎克", 2),
        }
        s = run(r, 4)
        self.assertIn("艾克", [x["name"] for x in s["target"].values()])
        self.assertEqual(s["traits"]["天才"]["active"], 2)
        self.assertEqual(s["traits"]["主宰"]["active"], 2)

    def test_early_three_plus_temporaries_and_position(self):
        r = {
            "r4c1": p("内瑟斯", 2),
            "r1c6": p("梅尔", 2),
            "b1": p("扎克", 2),
            "b2": p("凯隐"),
        }
        s = run(r, 3, blocked_cells=["r1c4", "r4c3"])
        self.assertEqual(len(s["target"]), 3)
        self.assertFalse({"r1c4", "r4c3"} & s["target"].keys())
        self.assertEqual(
            next(c[1] for c, a in s["target"].items() if a["name"] == "梅尔"), "4"
        )
        self.assertEqual(
            next(c[1] for c, a in s["target"].items() if a["name"] == "扎克"), "1"
        )

    def test_six_via_equipped_emblem(self):
        r = {
            "r1c1": p("内瑟斯", 2),
            "r1c2": p("卡特琳娜", 2),
            "r1c3": p("锤石"),
            "r4c1": p("莎弥拉"),
            "r4c3": p("烬"),
            "r4c5": p("佐伊", 2, "古典乐纹章"),
        }
        self.assertEqual(
            run(r, 6, augments=["古典乐之冕"])["traits"]["古典乐"]["active"], 6
        )
        r["r4c5"]["gear"] = []
        self.assertEqual(
            run(r, 6, items=["古典乐纹章"])["traits"]["古典乐"]["active"], 4
        )

    def test_kda_counts_unique_stars(self):
        r = {"r4c1": p("卡莎", 2), "r4c2": p("卡莎", 2), "r1c2": p("莉莉娅")}
        self.assertEqual(run(r, 3)["traits"]["K/DA"]["count"], 3)

    def test_full_bench_sell_one_spare_only(self):
        r = {
            "r1c1": p("塔里克", 3),
            "r4c1": p("烬", 3),
            "b1": p("纳尔"),
            "b2": p("纳尔"),
            "b3": p("凯隐", 1, "暴风大剑"),
            "b4": p("吉格斯"),
            "b5": p("吉格斯"),
            "b6": p("佐伊"),
            "b7": p("佐伊"),
            "b8": p("妮蔻"),
            "b9": p("奥拉夫"),
        }
        s = run(r, 2, plan={"core": ["妮蔻"]})
        sales = [x for x in s["jobs"] if x["kind"] == "sell"]
        self.assertEqual(len(sales), 1)
        self.assertEqual(sales[0]["src"], "b9")
        self.assertTrue(sales[0]["requires"])
        r["b9"]["gear"] = None
        self.assertFalse(
            any(x["kind"] == "sell" for x in run(r, 2, plan={"core": ["妮蔻"]})["jobs"])
        )

    def test_swaps_replay_to_exact_board(self):
        roster = {
            "r4c4": p("塔里克"),
            "r3c3": p("内瑟斯", 2),
            "r1c2": p("烬"),
            "b2": p("辛德拉", 2),
            "b3": p("泽丽", 2),
        }
        original = deepcopy(roster)
        s = run(roster, 4)
        self.assertEqual(roster, original)
        for j in s["jobs"]:
            self.assertEqual(j["name"], roster[j["src"]]["name"])
            moving = roster.pop(j["src"])
            if j["dst"] in roster:
                self.assertEqual(j["other"], roster[j["dst"]]["name"])
                roster[j["src"]] = roster.pop(j["dst"])
            roster[j["dst"]] = moving
        self.assertEqual(
            {k: v["name"] for k, v in roster.items() if k in FIELD},
            {k: v["name"] for k, v in s["target"].items()},
        )

    def test_unknown_and_paused_hold(self):
        self.assertEqual(run({"r1c4": p("?"), "b1": p("金克丝")}, 2)["jobs"], [])
        self.assertEqual(run({"b1": p("嘉文四世")}, 1, paused=True)["jobs"], [])

    def test_two_slot_limit(self):
        s = run({"b1": p("纳什男爵", 2), "b2": p("妮蔻")}, 1)
        self.assertEqual([x["name"] for x in s["target"].values()], ["妮蔻"])

    def test_saved_ordinary_round(self):
        file = tft.ROOT / "work" / "trials" / "normal01" / "events.jsonl"
        if not file.is_file():
            self.skipTest("本地记录不在当前工作区")
        row = next(
            json.loads(x)
            for x in file.read_text(encoding="utf-8").splitlines()
            if "947336136505" in x
        )
        s = run(row["roster"], row["obs"]["level"])
        self.assertEqual(sum(x["name"] == "内瑟斯" for x in s["target"].values()), 2)
        self.assertTrue(
            any(x["src"] == "b3" and x["other"] == "艾克" for x in s["jobs"])
        )
        self.assertEqual(json.loads(json.dumps(s, ensure_ascii=False)), s)


if __name__ == "__main__":
    unittest.main()
