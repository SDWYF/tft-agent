"""Counterfactual tests with a fixed shop and unequal early-game rosters."""

from copy import deepcopy
import json
import unittest

from .match_advice import advise, traits, BOARDS, COMPS
from .game_policy import scan_shop, lineup
from .gear_rotation import plan_rotation


def team(*names):
    return {f"r1c{i}": dict(name=n, stars=1, gear=[]) for i, n in enumerate(names, 1)}


EMPTY = ["-"] * 5


class DynamicAdvice(unittest.TestCase):
    def test_identical_shop_changes_with_pair_without_history(self):
        shop = ["韦鲁斯", "佐伊", "凯隐", "凯南", "-"]
        a = team("韦鲁斯", "卡蜜尔", "奥拉夫")
        b = team("佐伊", "安妮", "塔里克")
        for r, n in [(a, "韦鲁斯"), (b, "佐伊")]:
            r["b1"] = dict(name=n, stars=1, gear=[])
        before = deepcopy(a)

        def run(r):
            return advise(r, shop, 3, 2)

        x = run(a)
        y = run(b)
        self.assertEqual((x["buy"]["slot"], y["buy"]["slot"]), (1, 2))
        self.assertNotEqual(x["paths"][0]["id"], y["paths"][0]["id"])
        self.assertEqual(run(a), x)
        self.assertEqual(a, before)
        self.assertEqual(json.loads(json.dumps(x, ensure_ascii=False)), x)

    def test_augment_trace_and_reversal(self):
        offers = ["摇滚恶魔之冕", "海之歌之冕", "星界赐福II"]
        rock = team("奥拉夫", "卡蜜尔", "韦鲁斯", "贝蕾亚")
        sea = team("佐伊", "塔里克", "雷克顿", "辛德拉")
        for r, n in [(rock, 1), (sea, 2)]:
            a = advise(r, EMPTY, 4, 12, offers=offers)
            self.assertEqual(a["priority"], "augment")
            self.assertEqual(a["choice"]["slot"], n)
            self.assertIn("纹章", a["choice"]["description"])
            self.assertTrue(a["choice"]["id"].startswith("DA_"))
            self.assertTrue(a["choice"]["reasons"])

    def test_unknown_or_ambiguous_augment_requires_review(self):
        for name in ["未见新强化", "盲盒"]:
            x = advise(team("芮尔"), EMPTY, 1, 0, offers=[name, "闪若金鳞"])
            self.assertEqual(x["priority"], "review_offers")
            self.assertIsNone(x["choice"])
        x = advise(
            team("芮尔"), EMPTY, 1, 0, offers=[dict(name="星界赐福 II", tier="黄金")]
        )
        self.assertEqual(x["choice"]["id"], "DA_CelestialBlessingII")

    def test_economy_nonnegative_and_explicit_xp_only(self):
        s = team("奇亚娜", "艾克", "凯南")
        x = advise(s, ["奇亚娜"] * 5, 3, 6, reserve=5)
        self.assertIsNone(x["buy"])
        self.assertNotIn("level_cost", x["economy"])
        y = advise(s, ["奇亚娜"] * 5, 3, 6, reserve=2, xp=4, xp_needed=6)
        self.assertEqual(y["economy"]["level_cost"], 4)
        self.assertTrue(y["economy"]["can_level"])
        self.assertEqual(y["buy"]["name"], "奇亚娜")

    def test_number_of_units_and_star_summed_trait(self):
        roster = team("妮蔻", "莉莉娅", "妮蔻")
        roster["r1c1"]["stars"] = 2
        roster["b1"] = dict(name="卡莎", stars=3, gear=[])
        self.assertEqual(traits(roster)["K/DA"]["count"], 3)
        self.assertEqual(traits(roster)["K/DA"]["active"], 3)
        self.assertEqual(traits(roster)["天才"]["count"], 1)

    def test_full_bench_and_dummies(self):
        s = team("奇亚娜")
        x = advise(
            s, ["奇亚娜"] * 5, 2, 40, blocked_cells=[f"b{i}" for i in range(1, 10)]
        )
        self.assertIsNone(x["buy"])
        self.assertEqual(x["economy"]["free_bench"], 0)
        x = advise(
            {**s, "r4c5": dict(name="训练假人")},
            ["?"] * 5,
            1,
            20,
            blocked_cells=["r4c5"],
        )
        self.assertEqual(x["economy"]["field"], 1)
        self.assertTrue(x["warnings"])
        self.assertFalse(x["paths"][0]["available_now"])

    def test_item_recipe_roles_and_locked_slots(self):
        r = team("佐伊", "安妮", "雷克顿")
        r["r1c1"]["gear"] = ["女神之泪"]
        a = advise(r, EMPTY, 3, 0, items=["暴风大剑"])
        self.assertEqual(a["gear"][0]["item"], "朔极之矛")
        self.assertEqual(a["gear"][0]["use"], ["暴风大剑"])
        self.assertTrue(a["gear"][0]["id"])
        r["r1c1"]["gear"] = None
        self.assertFalse(advise(r, EMPTY, 3, 0, items=["暴风大剑"])["gear"])

    def test_economic_offer_checked_against_horizon(self):
        a = advise(
            team("卡莎"), EMPTY, 2, 2, offers=["金蛋", "星界赐福"], remaining_rounds=3
        )
        self.assertEqual(a["choice"]["name"], "星界赐福")
        egg = next(r for r in a["augments"] if r["name"] == "金蛋")
        self.assertTrue(any("兑现" in m for m in egg["reasons"]))

    def test_level_candidate_recomputed_when_budget_changes(self):
        s = team("佐伊", "塔里克")
        s["b1"] = dict(name="雷克顿", stars=1, gear=[])
        x = advise(s, EMPTY, 2, 4, xp=2, xp_needed=6)
        self.assertEqual(x["priority"], "level")
        self.assertEqual(
            x["economy"]["after_level_promotion"]["active_after"]["海之歌"], 3
        )
        y = advise(s, EMPTY, 2, 4, xp=2, xp_needed=6, reserve=1)
        self.assertEqual(y["priority"], "hold")

    def test_shop_target_and_overlay_are_not_session_memory(self):
        s = team("霞", "孙悟空")
        a = advise(
            s, ["卡莎", "伊泽瑞尔", "凯南", "瑟提", "-"], 2, 3, targets=["伊泽瑞尔"]
        )
        b = advise(s, ["卡莎", "伊泽瑞尔", "凯南", "瑟提", "-"], 2, 3, targets=["凯南"])
        self.assertEqual(a["buy"]["name"], "伊泽瑞尔")
        self.assertEqual(b["buy"]["name"], "凯南")
        self.assertEqual(
            a["evidence"]["augments"], "data/season/normalized/augments.json"
        )

    def test_same_offers_reverse_between_casters_and_attackers(self):
        offered = ["潘朵拉的装备 II++", "浓缩咖啡", "珠光莲花"]
        spells = team("佐伊", "辛德拉", "卡尔萨斯", "梅尔", "安妮", "斯维因")
        spells["r1c2"]["gear"] = ["珠光护手"]
        ads = team("芸阿娜", "艾希", "卡莎", "纳尔", "吉格斯", "奥拉夫")
        for r in (spells, ads):
            for p in r.values():
                p["stars"] = 2
        a = advise(spells, EMPTY, 9, 1, offers=offered, remaining_rounds=6)
        b = advise(ads, EMPTY, 9, 1, offers=offered, remaining_rounds=6)
        self.assertEqual(a["choice"]["name"], "珠光莲花")
        self.assertEqual(b["choice"]["name"], "浓缩咖啡")
        self.assertEqual(a["choice"]["description"], a["choice"]["database_text"])
        self.assertIn("15%暴击几率", a["choice"]["description"])
        beneficiaries = a["choice"]["combat_evidence"]["skill_crit"]
        self.assertTrue(
            any(
                p["name"] == "辛德拉" and p["crit_items"] == ["珠光护手"]
                for p in beneficiaries
            )
        )
        self.assertTrue(all(p["unit_id"] for p in beneficiaries))

    def test_crit_support_reduced_after_prior_item_or_augment(self):
        team_state = team("拉克丝", "妮蔻", "阿狸")
        offered = ["珠光莲花 II"]

        def score(**kwargs):
            return advise(team_state, EMPTY, 7, 20, offers=offered, **kwargs)[
                "augments"
            ][0]["score"]

        old = score()
        team_state["r1c1"]["gear"] = ["光明版无尽之刃"]
        covered = score()
        self.assertLess(covered, old)
        self.assertLess(score(active_augments=["珠光莲花"]), covered)

    def test_real_offer_text_and_short_fight_sensitivity(self):
        units = team("卡莎", "艾希", "芸阿娜")
        offered = [
            dict(
                name="浓缩咖啡",
                description="获得1个【反曲之弓】。你的队伍获得10%攻击速度。战斗开始15秒后，加成提升至30%。",
            )
        ]
        short = advise(units, EMPTY, 5, 10, offers=offered, expected_fight_seconds=14)[
            "augments"
        ][0]
        long = advise(units, EMPTY, 5, 10, offers=offered, expected_fight_seconds=20)[
            "augments"
        ][0]
        self.assertLess(short["score"], long["score"])
        self.assertIn("15秒", short["description"])
        self.assertIn("12秒", short["database_text"])
        self.assertIn("初始", str(short["reasons"]))

    def test_not_counting_support_tanks_or_bench_as_spell_carries(self):
        r = team("塔里克")
        r["b1"] = dict(name="辛德拉", stars=2, gear=[])
        result = advise(r, EMPTY, 1, 10, offers=["珠光莲花"])
        self.assertEqual(result["augments"][0]["combat_evidence"]["skill_crit"], [])

    def test_reference_ids_and_unrelated_unlock(self):
        roster = team("塔里克", "雷克顿", "佐伊")
        s = dict(
            pieces=roster,
            shop=["格温", "-", "-", "-", "扎克"],
            level=3,
            gold=5,
            unlocked=["格温", "扎克"],
        )
        self.assertEqual(scan_shop(s)["buy"]["name"], "扎克")
        roster["b1"] = dict(name="格温", stars=1, gear=[])
        self.assertIsNone(lineup(s)["promotion"])
        rotation = plan_rotation(
            dict(
                s,
                set=19,
                mode="trial",
                phase="prepare",
                round="1-4",
                ready=True,
                own_board=True,
                items=[],
                shop=EMPTY,
                unlocked=["格温"],
            )
        )
        self.assertEqual(rotation["status"], "hold")
        self.assertIsNone(rotation["lineup_required"])
        a = advise(roster, EMPTY, 3, 5)
        ids = {b["id"] for b in BOARDS["boards"] + COMPS["comps"]}
        self.assertTrue(a["paths"])
        self.assertTrue(all(q["id"] in ids for q in a["paths"]))


if __name__ == "__main__":
    unittest.main()
