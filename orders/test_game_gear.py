"""Read-only regression cases for the item tray, including slot compression."""

from __future__ import annotations

import unittest

import numpy as np

from vision.frames import ROOT, load

from .game_gear import _library, inventory, read_gear
from .gear_reader import TRAY, crop
from vision.frames import DIR


class TrialGearTest(unittest.TestCase):
    def test_tooltip_confirmed_items_on_other_frames(self):
        root = ROOT / "work" / "run2"
        samples = {
            "947333578588": ["日炎斗篷", "石像鬼石板甲", "石像鬼石板甲"],
            "947334166789": ["窃贼手套"],
            "947334316951": ["光明版正义之手"],
            "947334389298": ["光明版圣盾使的誓约"],
        }
        for stem, expected in samples.items():
            with self.subTest(stem=stem):
                path = root / (stem + ".jpg")
                if not path.is_file():
                    self.skipTest("需要本地试炼录像对应的原始观测")
                self.assertEqual(inventory(load(path))[-len(expected):], expected)

    def test_rejected_input(self):
        with self.assertRaises(ValueError):
            inventory(np.zeros((306, 544, 3), np.uint8))

    def test_repeated_slots_unknown_and_hole(self):
        image = np.zeros((480, 852, 3), np.uint8)
        self.assertEqual(inventory(image), [])
        frame, slot, name = next(row for row in TRAY if row[2] == "拳套")
        tile = crop(load(DIR / "frames" / (frame + ".png")), slot)
        crop(image, 1)[:] = tile
        crop(image, 3)[:] = 115
        crop(image, 4)[:] = tile
        self.assertEqual(inventory(image), [name, "?", "?", name])
        self.assertEqual([r["slot"] for r in read_gear(image)], [1, 2, 3, 4])

    def test_saved_trial_compression(self):
        root = ROOT / "work" / "match"
        samples = {
            "open_unit.jpg": [],
            "place_a.jpg": [
                "金制装备拆卸器",
                "暴风大剑",
                "次级英雄复制器",
                "无用大棒",
                "负极斗篷",
                "反曲之弓",
                "拳套",
            ],
            "tip1.jpg": [
                "金制装备拆卸器",
                "次级英雄复制器",
                "无用大棒",
                "负极斗篷",
                "反曲之弓",
                "拳套",
            ],
            "947328183221.jpg": ["金制装备拆卸器", "次级英雄复制器", "负极斗篷"],
            "947328265966.jpg": [
                "金制装备拆卸器",
                "次级英雄复制器",
                "负极斗篷",
                "投机者之刃",
                "微型英雄复制器",
                "暴风大剑",
                "装备重铸器",
            ],
            "947328450000.jpg": [
                "金制装备拆卸器",
                "次级英雄复制器",
                "微型英雄复制器",
                "暴风大剑",
                "装备重铸器",
                "巨人腰带",
                "金铲铲",
                "暴风大剑",
                "巴德的旅者号角",
            ],
            "947328918992.jpg": [
                "金制装备拆卸器",
                "微型英雄复制器",
                "装备重铸器",
                "金铲铲",
                "暴风大剑",
                "巴德的旅者号角",
            ],
            "c947329139560.jpg": [
                "金制装备拆卸器",
                "微型英雄复制器",
                "装备重铸器",
                "金铲铲",
                "暴风大剑",
                "巴德的旅者号角",
                "拳套",
                "无用大棒",
                "锁子甲",
                "女神之泪",
            ],
            "c947329548562.jpg": [
                "金制装备拆卸器",
                "微型英雄复制器",
                "装备重铸器",
                "金铲铲",
                "巴德的旅者号角",
                "适应性头盔",
                "朔极之矛",
            ],
            "947329566552.jpg": [
                "金制装备拆卸器",
                "微型英雄复制器",
                "装备重铸器",
                "金铲铲",
                "巴德的旅者号角",
                "珠光护手",
            ],
            "947329798461.jpg": [
                "金制装备拆卸器",
                "微型英雄复制器",
                "装备重铸器",
                "金铲铲",
                "巴德的旅者号角",
                "元气护符",
            ],
            "947330744981.jpg": [
                "金制装备拆卸器",
                "微型英雄复制器",
                "装备重铸器",
                "金铲铲",
                "巴德的旅者号角",
                "次级英雄复制器",
                "次级英雄复制器",
                "光明版离子火花",
            ],
            "947330890814.jpg": [
                "金制装备拆卸器",
                "微型英雄复制器",
                "装备重铸器",
                "金铲铲",
                "巴德的旅者号角",
                "次级英雄复制器",
                "次级英雄复制器",
                "热情护符",
                "光明版朔极之矛",
            ],
            "947330550142.jpg": [
                "金制装备拆卸器",
                "微型英雄复制器",
                "装备重铸器",
                "金铲铲",
                "巴德的旅者号角",
                "次级英雄复制器",
                "次级英雄复制器",
                "英雄复制器",
            ],
        }
        if not all((root / f).is_file() for f in samples) or not {
            "金制装备拆卸器",
            "次级英雄复制器",
            "微型英雄复制器",
            "投机者之刃",
            "金铲铲",
            "巴德的旅者号角",
            "适应性头盔",
            "朔极之矛",
            "珠光护手",
            "元气护符",
            "热情护符",
            "光明版朔极之矛",
            "光明版离子火花",
            "英雄复制器",
        }.issubset(_library()[0]):
            self.skipTest("本次试炼原始截图未保留在工作目录")
        for file, expected in samples.items():
            with self.subTest(file=file):
                self.assertEqual(inventory(load(root / file)), expected)


if __name__ == "__main__":
    unittest.main()
