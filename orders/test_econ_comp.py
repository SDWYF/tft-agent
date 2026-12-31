"""Offline budget, roster and route regressions. No input or recording modules."""

import copy
import json
import unittest
from .econ_comp import plan, UNITS


def p(name, stars=1):
    return {"name": name, "stars": stars, "gear": []}


def state(**kw):
    data = dict(
        mode="normal",
        stage="3-2",
        gold=50,
        level=6,
        xp=20,
        health=75,
        roster={
            "r1c1": p("奥拉夫"),
            "r1c3": p("布隆"),
            "r1c4": p("艾克"),
            "r2c4": p("凯南"),
            "r4c2": p("奇亚娜"),
            "r4c4": p("德莱文"),
            "b1": p("阿木木"),
        },
        shop=["-"] * 5,
        plan={"core": ["梅尔"], "target_level": 8, "reroll": False},
    )
    data.update(kw)
    return data


def eco(**kw):
    return plan(state(**kw))["economy"]


class Economy(unittest.TestCase):
    def test_schema_immutable(self):
        s = state(phase="combat")
        before = copy.deepcopy(s)
        out = plan(s)
        self.assertTrue(out["forecast"])
        self.assertEqual(out, json.loads(json.dumps(out, ensure_ascii=False)))
        self.assertEqual(s, before)
        self.assertEqual(set(out["policy"]), set(UNITS))
        self.assertIn("reason", out["policy"]["艾克"])
        self.assertEqual(len(out["shop"]), 5)
        self.assertEqual(len(out["routes"]), 3)

    def test_floor(self):
        for g, i in [(9, 0), (10, 1), (39, 3), (49, 4), (50, 5), (91, 5)]:
            row = eco(gold=g)
            self.assertEqual((row["interest"], row["interest_floor"]), (i, i * 10))

    def test_save_and_buy_whole_level(self):
        self.assertEqual(eco(gold=65)["xp_clicks"], 0)
        out = eco(gold=66)
        self.assertEqual(out["xp_clicks"], 4)
        self.assertEqual(out["after_level"], 50)
        self.assertEqual(out["decision"], "level")

    def test_natural_and_exceptions(self):
        self.assertFalse(eco(xp=34, gold=56)["level_now"])
        self.assertEqual(eco(xp=34, gold=56)["level_cost_next"], 0)
        self.assertEqual(eco(xp=34, gold=50, streak=5)["xp_clicks"], 1)
        self.assertFalse(eco(xp=34, gold=50, streak=-5)["level_now"])
        self.assertEqual(eco(streak=-5)["streak_income"], 2)
        self.assertTrue(eco(health=10)["level_now"])
        self.assertTrue(eco(pressure=True)["level_now"])
        self.assertFalse(eco(pressure=True, gold=15)["level_now"])

    def test_trial_separate_rules(self):
        s = eco(mode="trial", stage="1-10", gold=16, health=3, streak=7)
        for k in [
            "interest",
            "interest_after",
            "interest_floor",
            "save_target",
            "natural_xp",
            "streak_income",
            "level_cost_next",
        ]:
            self.assertIsNone(s[k], k)
        self.assertTrue(s["level_now"])
        self.assertFalse(s["pressure"])
        self.assertTrue(eco(mode="trial", health=1)["pressure"])
        self.assertEqual(eco(mode="trial", xp_needed=38, health=3)["level_cost"], 20)

    def test_early_late_no_fake_xp(self):
        self.assertFalse(eco(xp=None)["level_now"])
        self.assertIsNone(eco(level=10, xp=0)["level_cost"])
        self.assertTrue(eco(xp=30)["level_cost_next"] < eco(xp=30)["level_cost"])

    def test_low_reroll_floor_and_slots(self):
        for n, level in (("佐伊", 5), ("奇亚娜", 6), ("艾克", 7)):
            row = plan(
                state(
                    level=level,
                    roster={"r1c1": p(n, 2)},
                    gold=62,
                    xp=2,
                    plan={"core": [n], "reroll": True},
                )
            )
            self.assertEqual(row["target_level"], level)
            self.assertEqual(row["policy"][n]["goal_copies"], 9)
            self.assertGreater(row["economy"]["roll_budget"], 0)
            self.assertLessEqual(row["economy"]["roll_budget"] + UNITS[n]["cost"], 12)
            self.assertEqual(row["economy"]["decision"], "roll")

    def test_high_units_stop_at_two_stars(self):
        for n, lv in (("梅尔", 8), ("泽丽", 9)):
            cfg = {"core": [n]}
            a = plan(state(level=lv, plan=cfg, shop=[n] + ["-"] * 4, gold=60))
            self.assertEqual(a["target_level"], lv)
            self.assertEqual(a["policy"][n]["goal_copies"], 3)
            self.assertEqual(a["shop"][0]["action"], "buy")
            b = plan(state(level=lv, plan=cfg, roster={"r4c4": p(n, 2)}))
            self.assertEqual(b["policy"][n]["action"], "skip")
            self.assertNotIn(n, b["economy"]["roll_targets"])

    def test_purchase_and_roll_are_alternatives(self):
        a = eco(level=8, shop=["梅尔"] * 5, gold=62)
        self.assertEqual(a["shop_spend"], 12)
        self.assertEqual(a["roll_budget"], 0)
        self.assertEqual(a["after_shop"], 50)
        self.assertEqual(
            eco(level=8, gold=50, free_rolls=2, roster={"r1c1": p("艾克")})["decision"],
            "free_roll",
        )
        self.assertEqual(
            eco(level=8, gold=50, shop=["?"] * 5, free_rolls=2)["refresh_limit"], 0
        )

    def test_temporary_and_reserved_space(self):
        a = plan(state(level=7, gold=66, shop=["厄运小姐"] + ["-"] * 4))
        self.assertEqual(a["policy"]["厄运小姐"]["action"], "temporary")
        s = state(
            gold=66,
            shop=["厄运小姐"] + ["-"] * 4,
            blocked_cells=[f"b{i}" for i in range(2, 9)],
        )
        self.assertEqual(plan(s)["shop"][0]["action"], "skip")

    def test_pressure_cannot_spend_hard_reserve(self):
        self.assertFalse(eco(health=5, reserve=45)["level_now"])
        self.assertEqual(eco(health=5, reserve=48, shop=["梅尔"] * 5)["shop_spend"], 0)

    def test_explicit_goal_and_unlocked_pool(self):
        s = state(level=9, plan={"core": ["格温"]}, gold=80)
        self.assertTrue(plan(s)["policy"]["格温"]["locked"])
        self.assertNotIn("格温", plan(s)["economy"]["roll_targets"])
        self.assertIn(
            "格温", plan(dict(s, unlocked=["格温"]))["economy"]["roll_targets"]
        )

    def test_inference_from_local_sources(self):
        for names in [
            ("佐伊", "塔里克", "雷克顿", "安妮", "斯维因", "卡尔萨斯"),
            ("凯南", "古拉加斯", "奇亚娜", "艾克", "伊芙琳", "奎桑提"),
        ]:
            s = state(
                plan=None, roster={f"r1c{i}": p(n) for i, n in enumerate(names, 1)}
            )
            routes = plan(s)["routes"]
            self.assertGreaterEqual(len(routes[0]["shared"]), 5)
            self.assertIn(
                routes[0]["source"], ["data/meta/boards.json", "data/meta/comps.json"]
            )

    def test_rank_and_next_population(self):
        roster = state()["roster"]
        roster["b1"] = p("阿木木", 2)
        self.assertFalse(eco(roster=roster, health=41, rank=2)["level_now"])
        r = eco(roster=roster, health=41, rank=7)
        self.assertTrue(r["level_now"])
        self.assertEqual(r["interest_cost"], 2)
        self.assertEqual(r["next_power"]["name"], "阿木木")
        del roster["b1"]
        self.assertFalse(eco(roster=roster, health=41, rank=7)["level_now"])

    def test_stage_checkpoint(self):
        roster = state()["roster"]
        roster["b1"] = p("阿木木", 2)
        r = eco(roster=roster, stage="4-1", health=65, xp=28)
        self.assertEqual(r["level_check"], 7)
        self.assertTrue(r["level_now"])
        r = eco(roster=roster, stage="4-1", mode="trial", rank=7, health=2, xp=28)
        for k in ("level_check", "rank", "interest_cost"):
            self.assertIsNone(r[k])

    def test_crest_breaks_stale_plan(self):
        roster = {
            "r1c1": p("内瑟斯", 2),
            "r1c2": p("卡特琳娜", 2),
            "r1c3": p("锤石"),
            "r4c1": p("莎弥拉"),
            "r4c3": p("烬"),
            "r4c5": p("佐伊", 2),
        }
        s = state(
            roster=roster,
            plan={"core": ["纳尔"], "target_level": 5, "reroll": True},
            augments=["古典乐之冕"],
        )
        self.assertEqual(plan(s)["pivot"]["counts"]["古典乐"], 5)
        roster["r4c5"]["gear"] = ["古典乐纹章"]
        after = plan(s)
        self.assertEqual(after["routes"][0]["reachable"], 6)
        self.assertTrue(after["pivot"]["recommended"])
        self.assertNotIn("纳尔", after["chase"])
        self.assertGreater(after["target_level"], 5)

    def test_no_unaffordable_threshold(self):
        roster = {
            "r1c1": p("内瑟斯"),
            "r4c1": p("烬"),
            "r1c3": p("锤石"),
            "r4c4": p("莎弥拉"),
        }
        s = state(
            roster=roster, shop=["卡特琳娜", "烈娜塔·戈拉斯克", "-", "-", "-"], gold=2
        )
        self.assertEqual(plan(s)["pivot"]["reachable"]["古典乐"], 5)
        self.assertEqual(plan(dict(s, gold=3))["pivot"]["reachable"]["古典乐"], 6)

    def test_no_empty_slot_no_temporary(self):
        roster = state()["roster"]
        for v in roster.values():
            v["stars"] = 2
        self.assertEqual(
            plan(state(roster=roster))["policy"]["厄运小姐"]["action"], "skip"
        )

    def test_unknown_input_rejected(self):
        for patch in [
            dict(mode="rank"),
            dict(level=11),
            dict(shop=["-"]),
            dict(xp=40),
            dict(gold=-1),
        ]:
            with self.assertRaises(ValueError):
                plan(state(**patch))


if __name__ == "__main__":
    unittest.main()
