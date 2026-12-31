"""Pure decision checks. No game input, capture or client state."""

from collections import Counter
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from .choice_ahead import prepare, decide
from .engine import ITEMS


def u(name, stars=2, gear=None):
    return dict(name=name, stars=stars, gear=gear or [])


def state():
    return dict(
        mode="trial",
        stage="2-1",
        level=6,
        xp=14,
        gold=12,
        health=2,
        shop=["安妮", "佐伊", "?", "扎克", "-"],
        roster={
            "r1c4": u("安妮"),
            "r1c3": u("塔里克"),
            "r2c5": u("斯维因"),
            "r4c1": u("佐伊"),
            "r4c3": u("吉格斯"),
            "r4c5": u("辛德拉"),
        },
        items=[
            "金制装备拆卸器",
            "装备重铸器",
            "锁子甲",
            "巨人腰带",
            "无用大棒",
            "拳套",
        ],
    )


class AheadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cache = prepare(state())

    def test_full_precomputation_and_roundtrip(self):
        s = state()
        before = deepcopy(s)
        c = prepare(s)
        self.assertEqual(s, before)
        self.assertEqual(c, json.loads(json.dumps(c, ensure_ascii=False)))
        self.assertEqual(len(c["top_items"]), 10)
        self.assertGreaterEqual(len(c["augments"]), 350)
        self.assertGreater(len(c["items"]), 100)
        self.assertTrue(any(x["role"].endswith("坦克") for x in c["top_items"]))
        self.assertTrue(any(not x["role"].endswith("坦克") for x in c["top_items"]))
        self.assertTrue(
            all(x["target"] == s["roster"][x["pos"]]["name"] for x in c["top_items"])
        )
        self.assertIn(c["reforge"]["reason"], c["gear_summary"])

    def test_only_lookup_and_choose_strong(self):
        with (
            patch("orders.choice_ahead._augments", side_effect=AssertionError),
            patch("orders.choice_ahead._paths", side_effect=AssertionError),
            patch("orders.choice_ahead._fit", side_effect=AssertionError),
        ):
            result = decide(
                self.cache, ["法师之冕", "存心失利", "清晰头脑"], "augment", [True] * 3
            )
            self.assertEqual((result["action"], result["slot"]), ("choose", 1))
            self.assertIn(1, result["keep_slots"])
            self.assertEqual(
                decide(self.cache, ["死亡之刃", "石像鬼石板甲", "珠光护手"], "item")[
                    "action"
                ],
                "choose",
            )

    def test_refresh_only_confirmed_weak_slot(self):
        noms = ["小小福袋", "存心失利", "清晰头脑"]
        x = decide(self.cache, noms, "augment", [True, False, True])
        self.assertEqual((x["action"], x["slot"]), ("refresh", 3))
        self.assertIn(1, x["keep_slots"])
        self.assertNotIn(3, x["keep_slots"])
        self.assertEqual(decide(self.cache, noms, "augment", None)["action"], "wait")
        x = decide(self.cache, noms, "augment", [True, False, False])
        self.assertEqual((x["action"], x["slot"]), ("choose", 1))
        x = decide(self.cache, noms, "augment", [False] * 3)
        self.assertEqual((x["action"], x["slot"]), ("choose", 1))

    def test_no_guessing_unknown_or_ambiguous(self):
        for names, flags in [
            (["盲盒", "星界赐福", "清晰头脑"], None),
            (["?", "星界赐福", "清晰头脑"], [True] * 3),
            (["存心失利", "星界赐福", "清晰头脑"], [True, None, False]),
            (["星界赐福", "星界赐福", "清晰头脑"], None),
            (["星界赐福", "存心失利"], None),
        ]:
            r = decide(self.cache, names, "augment", flags)
            self.assertEqual((r["action"], r["slot"]), ("wait", None))

    def test_unknown_bag_disables_risky_actions(self):
        s = state()
        s["items"].append("?")
        c = prepare(s)
        self.assertFalse(c["crafts"])
        self.assertEqual(c["reforge"]["action"], "hold")
        self.assertEqual(
            decide(c, ["锁子甲", "反曲之弓", "巨人腰带"], "item")["action"], "wait"
        )
        self.assertEqual(
            decide(c, ["存心失利", "星界赐福", "清晰头脑"], "augment")["action"],
            "choose",
        )

    def test_components_counted_once(self):
        c = self.cache
        spent = Counter(k for row in c["crafts"] for k in row["use"])
        self.assertTrue(spent <= Counter(state()["items"]))
        self.assertTrue(c["crafts"])
        for row in c["crafts"]:
            self.assertCountEqual(row["use"], ITEMS[row["name"]]["components"])
        s = state()
        s["items"] = ["女神之泪"]
        s["roster"] = {"r4c3": u("辛德拉", 2, ["女神之泪"])}
        c = prepare(s)
        self.assertEqual(c["crafts"][0]["name"], "蓝霸符")
        self.assertEqual(c["crafts"][0]["use"], ["女神之泪"])

    def test_held_components_and_armor(self):
        s = state()
        s["items"] = ["锁子甲"]
        c = prepare(s)
        self.assertEqual(c["holds"][0]["name"], "锁子甲")
        self.assertEqual(c["items"]["巨人腰带"]["makes"], "日炎斗篷")
        self.assertFalse(c["crafts"])

    def test_normal_mode_and_different_team(self):
        s = state()
        s.update(mode="normal", stage="3-2", health=63)
        s["roster"] = {"r4c2": u("金克丝"), "r1c5": u("希瓦娜")}
        c = prepare(s)
        self.assertEqual(c["items"]["无尽之刃"]["target"], "金克丝")
        self.assertEqual(c["items"]["狂徒铠甲"]["target"], "希瓦娜")
        self.assertGreater(
            c["augments"]["清晰头脑"]["score"],
            self.cache["augments"]["清晰头脑"]["score"],
        )

    def test_reforge_review_only_on_isolated_wrong_item(self):
        s = state()
        s["roster"] = {"r4c3": u("辛德拉", 2, ["死亡之刃"])}
        c = prepare(s)
        self.assertEqual(c["reforge"]["action"], "review")
        s["roster"]["r4c5"] = u("金克丝")
        self.assertEqual(prepare(s)["reforge"]["action"], "hold")
        s["roster"].pop("r4c5")
        s["roster"]["r4c3"]["gear"].append("珠光护手")
        self.assertEqual(prepare(s)["reforge"]["action"], "hold")

    def test_late_trial_no_risky_reset(self):
        s = state()
        s.update(stage="3-10", health=1)
        c = prepare(s)
        self.assertTrue(c["augments"]["假人化"]["review"])
        self.assertTrue(c["augments"]["金蛋"]["review"])
        self.assertEqual(
            decide(c, ["金蛋", "假人化", "应急护盾"], "augment", [False] * 3)["slot"], 3
        )

    def test_xp_bonus_only_for_normal_mode(self):
        s = state()
        s.update(mode="normal", xp=33)
        c = prepare(s)
        self.assertIn("还差3经验", c["augments"]["知识下载"]["reason"])
        s["mode"] = "trial"
        self.assertNotIn("普通模式", prepare(s)["augments"]["知识下载"]["reason"])

    def test_no_available_hosts(self):
        s = state()
        s["roster"] = {"r4c3": u("辛德拉", 2, ["朔极之矛", "珠光护手", "莫雷洛秘典"])}
        c = prepare(s)
        self.assertEqual(c["top_items"], [])
        self.assertEqual(
            decide(c, ["朔极之矛", "无尽之刃", "莫雷洛秘典"], "item", [False] * 3)[
                "action"
            ],
            "wait",
        )
        self.assertEqual(c["crafts"], [])
        s["roster"] = {}
        self.assertEqual(
            decide(prepare(s), ["黎明圣盾", "无尽之刃", "日炎斗篷"], "item")["action"],
            "wait",
        )


class EquipmentPressureTest(unittest.TestCase):
    def test_partial_visibility_32(self):
        s = state()
        s.update(
            mode="normal",
            stage="3-2",
            health=73,
            rank=4,
            level=5,
            items=[
                "装备拆卸器",
                "反曲之弓",
                "负极斗篷",
                "巨人腰带",
                "拳套",
                "?",
                "女神之泪",
            ],
            active_augments=[{"name": "值得等待 II", "target": "内瑟斯"}, "古典乐之环"],
        )
        s["roster"] = {
            "r1c3": u("内瑟斯", 3),
            "r1c4": dict(name="凯隐", stars=1, gear=None),
            "r1c2": u("卡特琳娜"),
        }
        c = prepare(s)
        self.assertTrue(c["jobs"])
        used = []
        for j in c["jobs"]:
            self.assertNotEqual(j["pos"], "r1c4")
            self.assertEqual([s["items"][slot - 1] for slot in j["slots"]], j["use"])
            used += j["slots"]
        self.assertNotIn(6, used)
        self.assertEqual(len(used), len(set(used)))
        self.assertEqual(c["item_policy"]["limit"], 0)
        self.assertIn("已到三星", str(c["augment_plan"]["reroll"]))
        self.assertIn("古典乐", c["augment_plan"]["traits"])

    def test_single_timeout_and_pressure(self):
        s = state()
        s.update(mode="normal", stage="2-3", rank=3, health=85, items=["负极斗篷"])
        self.assertFalse(prepare(s)["jobs"])
        for flag in [
            dict(item_age_rounds=2),
            dict(item_age_rounds={"1": 2}),
            dict(item_age_rounds=[2]),
            dict(rank=8),
            dict(health=24),
            dict(augments=["潘朵拉的装备 III"]),
        ]:
            jobs = prepare(dict(s, **flag))["jobs"]
            self.assertTrue(jobs)
            self.assertEqual(jobs[0]["slots"], [1])
        self.assertFalse(prepare(dict(s, rank=8, stale=True))["jobs"])
        self.assertFalse(prepare(dict(s, rank=8, own_board=False))["jobs"])

    def test_crit_cost_and_routes(self):
        s = state()
        base = prepare(s)
        modified = prepare(
            dict(s, augments=["珠光莲花 II", "古典乐之环", "值得等待 II"])
        )
        self.assertLess(
            modified["items"]["珠光护手"]["score"], base["items"]["珠光护手"]["score"]
        )
        self.assertIn("待实物确认", str(modified["augment_plan"]["reroll"]))
        self.assertIn("古典乐", modified["augment_plan"]["traits"])
        self.assertEqual(modified["augments"]["珠光莲花 II"]["external_grade"], "B")
        self.assertIsNone(modified["augments"]["古典乐之环"]["external_grade"])
        self.assertEqual(modified["augment_plan"]["targets"], [])
        s.update(
            mode="normal", health=66, rank=3, active_augments=["升级咯！", "棱彩门票"]
        )
        s["roster"]["b2"] = u("金克丝", 1)
        s["roster"]["b3"] = u("金克丝", 1)
        plan = prepare(s)["augment_plan"]
        self.assertEqual(plan["target_level"], 8)
        self.assertEqual(plan["roll_level"], 8)
        self.assertTrue(prepare(s)["augments"]["棱彩门票"]["route"]["reroll"])

    def test_transfer_only_if_net_positive(self):
        s = state()
        s.update(
            items=["装备拆卸器"],
            roster={"r1c2": u("希瓦娜"), "b5": u("佐伊", 1, ["狂徒铠甲"])},
        )
        c = prepare(s)
        self.assertGreater(c["transfer"]["gain"], 0)
        self.assertEqual(c["transfer"]["pos"], "r1c2")
        s["roster"]["b5"]["gear"].append("蓝霸符")
        self.assertIsNone(prepare(s)["transfer"])

    def test_reforge_needs_evidence(self):
        s = state()
        s.update(items=["装备重铸器"], roster={"r4c1": u("辛德拉", 2, ["死亡之刃"])})
        self.assertFalse(prepare(s)["jobs"])
        s.update(
            reforge_outcomes_verified=True, reforge_outcomes=["珠光护手", "死亡之刃"]
        )
        self.assertFalse(prepare(s)["jobs"])
        s.update(reforge_outcomes=["珠光护手", "蓝霸符"])
        self.assertEqual(prepare(s)["jobs"][0]["kind"], "reforge")
        self.assertFalse(prepare(dict(s, items=["装备重铸器", "?"]))["jobs"])

    def test_cross_team_targets_and_gear(self):
        for tank, carry, item in [
            ("希瓦娜", "金克丝", "无尽之刃"),
            ("古拉加斯", "阿狸", "珠光护手"),
            ("蕾欧娜", "烬", "死亡之刃"),
        ]:
            s = state()
            s.update(
                items=["狂徒铠甲", item],
                roster={"r1c4": u(tank, 3), "r4c4": u(carry, 3)},
            )
            c = prepare(s)
            self.assertEqual({j["target"] for j in c["jobs"]}, {tank, carry})
            self.assertEqual(c["jobs"][0]["kind"], "equip")


if __name__ == "__main__":
    unittest.main()
