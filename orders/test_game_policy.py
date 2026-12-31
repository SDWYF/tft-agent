"""Replay strategy decisions without a window, cursor, or game process."""

import unittest
from copy import deepcopy

import cv2
from vision.frames import load, ROOT
from .game_policy import review, lineup, scan_shop, resolve_shop, tank_plan


def p(name, stars=2, *gear):
    return dict(name=name, stars=stars, gear=list(gear))


def snapshot():
    return dict(
        level=9,
        gold=50,
        shop=["永恩", "布隆", "古拉加斯", "卡尔萨斯", "盖伦"],
        confirmed=True,
        phase="prepare",
        unlocked=["格温", "金克丝"],
        blocked_cells=["r4c5", "b3"],
        items=["金制装备拆卸器", "微型英雄复制器"],
        pieces={
            "r1c2": p("伊莉丝", 2, "日炎斗篷"),
            "r1c4": p("阿木木", 2, "狂徒铠甲", "薄暮法袍", "适应性头盔"),
            "r1c6": p("希瓦娜"),
            "r2c3": p("贝蕾亚"),
            "r3c2": p("拉克丝", 2, "朔极之矛"),
            "r3c5": p("巴德"),
            "r4c1": p("芸阿娜"),
            "r4c3": p("阿萝拉", 2, "珠光护手"),
            "r4c6": p("金克丝", 2, "无尽之刃"),
            "b1": p("安妮"),
            "b2": p("格温", 1),
            "b7": p("佐伊"),
        },
    )


class PolicyTest(unittest.TestCase):
    def test_unlock_last_slot_not_on_hunt_list(self):
        s = snapshot()
        del s["pieces"]["b2"]
        s.update(
            shop=["阿木木", "?", "-", "-", "格温"], targets=["阿木木"], unlocked=[]
        )
        result = scan_shop(s)
        self.assertEqual(result["buy"]["slot"], 5)
        self.assertIn("格温", result["unlocked"])
        self.assertTrue(result["hold_shop"])
        self.assertEqual(result["unknown_slots"], [2])
        s.update(gold=4, reserve=4)
        self.assertIsNone(scan_shop(s)["buy"])

    def test_no_unconfirmed_purchase_or_forced_reroll(self):
        s = snapshot()
        s.update(shop=["-", "-", "?", "-", "-"])
        self.assertTrue(scan_shop(s)["hold_shop"])
        s.update(shop=["-", "-", "格温", "-", "-"], gold=None)
        self.assertIsNone(scan_shop(s)["buy"])
        s.update(gold=20, blocked_cells=["b3", "b4", "b5", "b6", "b8", "b9"])
        self.assertIsNone(scan_shop(s)["buy"])

    def test_full_board_promotes_gwen_without_losing_traits(self):
        s = snapshot()
        old = deepcopy(s)
        action = review(s)["lineup"]["promotion"]
        self.assertEqual((action["src"], action["dst"]), ("b2", "r2c3"))
        for trait, n in [("离子火花", 7), ("迅击鼓手", 2), ("主唱", 2)]:
            self.assertEqual(action["active_after"][trait], n)
        self.assertEqual(s, old)

    def test_no_displacing_equipped_or_protected_piece(self):
        s = snapshot()
        s["pieces"]["r2c3"]["gear"] = ["饮血剑"]
        self.assertIsNone(lineup(s)["promotion"])
        s["pieces"]["r2c3"]["gear"] = []
        s["protect"] = ["贝蕾亚"]
        self.assertIsNone(lineup(s)["promotion"])

    def test_open_capacity_uses_real_slot(self):
        s = snapshot()
        s["level"] = 10
        s["blocked_cells"].append("r2c5")
        choice = lineup(s)["promotion"]
        self.assertEqual(choice["name"], "格温")
        self.assertNotIn(choice["dst"], s["blocked_cells"])
        self.assertNotIn(choice["dst"], s["pieces"])
        self.assertIsNone(choice["outgoing"])

    def test_split_armor_and_retain_mana_item(self):
        plan = tank_plan(snapshot())
        self.assertEqual(plan["primary"]["name"], "希瓦娜")
        self.assertEqual(plan["planned"], ["狂徒铠甲", "薄暮法袍", "日炎斗篷"])
        self.assertEqual(plan["transfers"][0]["return_to_source"], ["适应性头盔"])
        self.assertEqual([t["src"] for t in plan["transfers"]], ["r1c4", "r1c2"])

    def test_no_low_star_handoff_or_missing_remover(self):
        s = snapshot()
        s["pieces"]["r1c6"]["stars"] = 1
        self.assertEqual(tank_plan(s)["primary"]["name"], "阿木木")
        s["pieces"]["r1c6"]["stars"] = 2
        s["items"] = []
        self.assertFalse(tank_plan(s)["transfers"])

    def test_pause_stops_dependent_decisions(self):
        for change in [
            dict(phase="combat"),
            dict(confirmed=False),
            dict(stale=True),
            dict(dragging=True),
        ]:
            s = {**snapshot(), **change, "shop": ["格温"] * 5}
            response = review(s)
            self.assertTrue(response["paused"])
            self.assertIsNone(response["shop"]["buy"])
            self.assertIsNone(response["lineup"])
            self.assertIsNone(response["tank"])

    def test_zeri_replaces_lower_cost_shooter_when_eighth_ionic(self):
        s = snapshot()
        s["level"] = 10
        s["pieces"]["r2c5"] = s["pieces"].pop("b2")
        s["pieces"]["b1"] = p("泽丽")
        s["pieces"]["r1c6"]["gear"] = ["日炎斗篷"]
        promoted = lineup(s)["promotion"]
        self.assertEqual(promoted["outgoing"], "芸阿娜")
        self.assertEqual(promoted["active_after"]["离子火花"], 7)
        self.assertEqual(promoted["active_after"]["迅击鼓手"], 2)

    def test_bag_full_or_unknown_equipment_does_not_trigger_strip(self):
        s = snapshot()
        s["items"] += ["反曲之弓"] * 9
        self.assertFalse(tank_plan(s)["transfers"])
        s["items"] = ["金制装备拆卸器"]
        s["pieces"]["r1c6"]["gear"] = ["?"]
        self.assertFalse(tank_plan(s)["transfers"])

    def test_focus_and_dummy_conflicts_are_not_actionable(self):
        for patch in (dict(foreground=False), dict(blocked_cells=["r1c2"])):
            self.assertTrue(review({**snapshot(), **patch})["paused"])

    def test_locked_art_only_resolves_unread_cards(self):
        root = ROOT / "work" / "match"
        files = [
            ("947329756544.jpg", 5, "格温"),
            ("947328856352.jpg", 5, "金克丝"),
            ("947330068484.jpg", 3, "芮尔"),
            ("947330617761.jpg", 5, "崔斯特"),
            ("947330445743.jpg", 1, "泽丽"),
            ("947330982367.jpg", 1, "格温"),
        ]
        if not all((root / file).is_file() for file, _, _ in files):
            self.skipTest("同局回放图片未在工作目录")
        for file, slot, name in files:
            frame = load(root / file)
            self.assertEqual(resolve_shop(frame, ["?"] * 5)[slot - 1], name)
            self.assertEqual(resolve_shop(frame, ["-"] * 5), ["-"] * 5)
            scaled = cv2.resize(frame, (2048, 1152), interpolation=cv2.INTER_AREA)
            self.assertEqual(resolve_shop(scaled, ["?"] * 5)[slot - 1], name)


if __name__ == "__main__":
    unittest.main()
