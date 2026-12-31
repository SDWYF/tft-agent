"""Pure offline gear-rotation tests. No game window, IO hooks or fixtures required."""

from collections import Counter
from copy import deepcopy
import json
import random
import unittest

from .gear_rotation import SUPPORTED, GOLD, SINGLE, plan_rotation, receipt_ok, next_step

from .engine import CELLS, UNITS


def unit(name, stars=2, *gear):
    return {"name": name, "stars": stars, "gear": list(gear)}


def state(**pieces):
    return dict(
        set=19,
        mode="trial",
        round="3-6",
        phase="prepare",
        ready=True,
        own_board=True,
        match_id="offline",
        pieces=pieces,
        items=[GOLD],
    )


def trial():
    s = state(
        r1c2=unit("伊莉丝", 2, "日炎斗篷"),
        r1c4=unit("阿木木", 2, "狂徒铠甲", "薄暮法袍", "适应性头盔"),
        r2c3=unit("希瓦娜"),
        r1c6=unit("格温", 1),
        r3c2=unit("拉克丝", 2, "莫雷洛秘典", "朔极之矛", "海克斯科技枪刃"),
        r4c3=unit("阿萝拉", 2, "朔极之矛", "珠光护手"),
        r4c6=unit("金克丝", 2, "无尽之刃", "鬼索的狂暴之刃", "投机者之刃"),
        r3c5=unit("巴德"),
        r4c1=unit("芸阿娜"),
    )
    return s


def apply_step(s, action):
    """Independent receipt simulator. Reverse the tray to force slot re-resolution."""
    bag = s["items"]
    item = action["item"]
    assert bag[action["slot"] - 1] == item
    if action["op"] == "remove_all":
        p = s["pieces"][action["src"]]
        if item == SINGLE:
            bag.remove(item)
        bag.extend(p["gear"])
        p["gear"] = []
    else:
        p = s["pieces"][action["dst"]]
        bag.remove(item)
        p["gear"].append(item)
    assert p["name"] == action["name"] and p["stars"] == action["stars"]
    assert len(bag) <= 10 and len(p["gear"]) <= 3
    bag.reverse()


def owned(s):
    return Counter(s["items"] + [g for p in s["pieces"].values() for g in p["gear"]])


class RotationTest(unittest.TestCase):
    def play(self, s, plan):
        for i in range(len(plan["steps"])):
            action = next_step(plan, i, s)
            self.assertIsNotNone(action)
            self.assertFalse(receipt_ok(plan, i, s))
            apply_step(s, action)
            self.assertTrue(receipt_ok(plan, i, s))
            self.assertIsNone(next_step(plan, i, s))
        self.assertIsNone(next_step(plan, len(plan["steps"]), s))

    def test_trial_36_tank_first_and_replan(self):
        s = trial()
        before = deepcopy(s)
        plan = plan_rotation(s)
        self.assertEqual(s, before)
        self.assertEqual(plan, plan_rotation(deepcopy(s)))
        self.assertEqual(plan, json.loads(json.dumps(plan, ensure_ascii=False)))
        self.assertEqual(plan["status"], "planned")
        self.assertEqual(plan["steps"][0]["src"], "r1c4")
        self.assertGreater(plan["tank_gain"], 0)
        self.play(s, plan)
        self.assertCountEqual(s["pieces"]["r2c3"]["gear"], ["狂徒铠甲", "薄暮法袍"])
        self.assertEqual(s["pieces"]["r1c4"]["gear"], ["适应性头盔"])
        second = plan_rotation(s)
        self.assertEqual(second["steps"][0]["src"], "r1c2")
        self.play(s, second)
        self.assertIn("日炎斗篷", s["pieces"]["r2c3"]["gear"])
        self.assertEqual(s["pieces"]["r4c6"], before["pieces"]["r4c6"])
        self.assertEqual(owned(before), owned(s))
        self.assertEqual(s["items"], [GOLD])

    def test_gwen_on_bench_first(self):
        s = trial()
        s["pieces"]["b2"] = s["pieces"].pop("r1c6")
        s["pieces"]["r1c6"] = unit("贝蕾亚")
        plan = plan_rotation(s)
        self.assertEqual(plan["status"], "lineup")
        self.assertEqual(plan["lineup_required"]["src"], "b2")
        self.assertEqual(plan["steps"], [])
        del s["pieces"]["b2"]
        s["unlocked"] = ["格温"]
        self.assertEqual(plan_rotation(s)["lineup_required"]["name"], "格温")
        s["pieces"]["r1c6"] = unit("格温", 1)
        self.assertIsNone(plan_rotation(s)["lineup_required"])

    def test_lower_cost_frontline_tank_and_star_upgrade(self):
        s = state(r1c3=unit("伊莉丝", 3, "狂徒铠甲"), r1c4=unit("希瓦娜", 1))
        self.assertEqual(plan_rotation(s)["status"], "hold")
        s["pieces"]["r1c4"]["stars"] = 3
        plan = plan_rotation(s)
        self.assertEqual(plan["steps"][-1]["dst"], "r1c4")
        self.assertEqual(plan["steps"][-1]["stars"], 3)

    def test_same_grade_requires_real_gain(self):
        s = state(r4c1=unit("佐伊", 2, "朔极之矛"), r4c6=unit("妮蔻"))
        self.assertEqual(plan_rotation(s)["status"], "hold")
        s["goal"] = {"carries": ["妮蔻"], "gear": {"妮蔻": ["朔极之矛"]}}
        self.assertEqual(plan_rotation(s)["steps"][-1]["dst"], "r4c6")

    def test_preserve_strong_carry_against_wrong_role(self):
        s = state(
            r4c1=unit("金克丝", 2, "无尽之刃", "投机者之刃"),
            r4c2=unit("阿萝拉", 3),
            r2c3=unit("格温", 3),
        )
        self.assertEqual(plan_rotation(s)["status"], "hold")

    def test_new_carry_single_consumed_and_tray_reordered(self):
        s = state(
            r4c1=unit("芸阿娜", 2, "无尽之刃", "鬼索的狂暴之刃"),
            r4c6=unit("金克丝"),
            r4c2=unit("阿萝拉"),
        )
        s["items"] = ["金铲铲", SINGLE]
        before = owned(s)
        plan = plan_rotation(s)
        self.assertEqual(plan["steps"][0]["item"], SINGLE)
        s["items"].reverse()
        self.assertEqual(next_step(plan, 0, s)["slot"], 1)
        self.play(s, plan)
        self.assertEqual(owned(s), before - Counter([SINGLE]))
        self.assertEqual(len(s["pieces"]["r4c6"]["gear"]), 2)

    def test_bench_donor_distributes_to_two_roles(self):
        s = state(
            b8=unit("佐伊", 1, "饮血剑", "石像鬼石板甲"),
            r2c1=unit("格温"),
            r1c2=unit("希瓦娜"),
        )
        plan = plan_rotation(s)
        self.play(s, plan)
        self.assertEqual(s["pieces"]["r2c1"]["gear"], ["饮血剑"])
        self.assertEqual(s["pieces"]["r1c2"]["gear"], ["石像鬼石板甲"])

    def test_no_strip_without_tool_capacity_or_budget(self):
        for items, deadline in [
            ([], 50000),
            ([GOLD] + ["金铲铲"] * 8, 50000),
            ([GOLD], 3000),
        ]:
            s = state(
                r1c4=unit("希瓦娜"), b2=unit("妮蔻", 2, "石像鬼石板甲", "狂徒铠甲")
            )
            s.update(items=items, remaining_ms=deadline)
            self.assertEqual(plan_rotation(s)["steps"], [])

    def test_loose_item_without_tool(self):
        s = state(r1c1=unit("希瓦娜"), r4c1=unit("佐伊"))
        s["items"] = ["狂徒铠甲"]
        self.assertEqual(plan_rotation(s)["steps"][0]["op"], "equip")
        s["goal"] = {"hold_items": ["狂徒铠甲"]}
        self.assertEqual(plan_rotation(s)["steps"], [])

    def test_unmovable_gear_and_full_target(self):
        for g in ["窃贼手套", "主唱纹章", "金铲铲冠冕", "女神之泪", "巴德的旅者号角"]:
            s = state(r1c1=unit("希瓦娜"), b4=unit("伊莉丝", 1, "狂徒铠甲", g))
            self.assertEqual(plan_rotation(s)["steps"], [])
        s = state(
            r1c1=unit("希瓦娜", 2, "日炎斗篷", "巨龙之爪", "离子火花"),
            b3=unit("伊莉丝", 2, "狂徒铠甲"),
        )
        self.assertEqual(plan_rotation(s)["steps"], [])

    def test_locked_duplicate_and_unique_gear(self):
        s = state(
            r4c1=unit("金克丝", 2, "投机者之刃"), b3=unit("芸阿娜", 2, "投机者之刃")
        )
        self.assertEqual(plan_rotation(s)["steps"], [])
        s["pieces"]["r4c1"]["gear"] = ["投机者之刃", "投机者之刃"]
        self.assertEqual(plan_rotation(s)["status"], "blocked")
        s["pieces"]["r4c1"]["gear"] = []
        s["goal"] = {"gear_locked": ["b3"]}
        self.assertEqual(plan_rotation(s)["steps"], [])
        s["goal"] = {"gear_locked": ["r4c1"]}
        self.assertEqual(plan_rotation(s)["steps"], [])

    def test_bad_state_never_proposes_steps(self):
        for patch in [
            dict(phase="combat"),
            dict(mode="standard"),
            dict(own_board=False),
            dict(offers=["无尽之刃"]),
            dict(drops=[1]),
            dict(paused=True),
            dict(items=["?"]),
            dict(pending_merge=True),
            dict(pending_changes=True),
            dict(count=8),
            dict(set=18),
            dict(ready=False),
            dict(stale=True),
            dict(pieces={"b2": unit("格温")}),
            dict(goal={"gear": None}),
        ]:
            s = trial()
            s.update(patch)
            self.assertEqual(plan_rotation(s)["status"], "blocked", patch)
        s = trial()
        s["pieces"]["r1c2"]["gear"] = None
        self.assertEqual(plan_rotation(s)["status"], "blocked")

    def test_generated_rosters_conserve_items(self):
        rng = random.Random(19)
        used = 0
        for i in range(240):
            names = rng.sample(sorted(UNITS), 9)
            pieces = {
                k: unit(
                    n,
                    rng.randint(1, 3),
                    *rng.sample(sorted(SUPPORTED), rng.randint(0, 3)),
                )
                for k, n in zip(rng.sample(CELLS, 9), names)
            }
            s = state(**pieces)
            if i % 2:
                s["items"] = [SINGLE]
            before = owned(s)
            plan = plan_rotation(s)
            if plan["status"] != "planned":
                continue
            used += 1
            self.play(s, plan)
            self.assertEqual(owned(s), before - Counter([SINGLE]))
            self.assertTrue(all(len(p["gear"]) <= 3 for p in s["pieces"].values()))
        self.assertGreater(used, 100)

    def test_stale_receipts_and_identity_changes(self):
        s = trial()
        plan = plan_rotation(s)
        self.assertIsNone(next_step(plan, 1, s))
        apply_step(s, next_step(plan, 0, s))
        for patch in [
            dict(items=[GOLD]),
            dict(phase="combat"),
            dict(match_id="new"),
            dict(round="3-7"),
            dict(goal={"main_tank": "阿木木"}),
            dict(ready=False),
            dict(paused=True),
        ]:
            bad = deepcopy(s)
            bad.update(patch)
            self.assertFalse(receipt_ok(plan, 0, bad))
            self.assertIsNone(next_step(plan, 1, bad))
        for k, v in [("stars", 3), ("name", "格温"), ("gear", ["日炎斗篷"])]:
            bad = deepcopy(s)
            bad["pieces"]["r2c3"][k] = v
            self.assertIsNone(next_step(plan, 1, bad))
        s["remaining_ms"] = 25
        self.assertIsNone(next_step(plan, 1, s))


if __name__ == "__main__":
    unittest.main()
