"""Offline smoke tests. Source video replays are in work/shop_names/report.py."""

import unittest
import numpy as np
from .shop_names import BANK, read_names
from .shop_fallback import recover


def render(labels):
    frame = np.zeros((1080, 1920, 3), np.uint8)
    with np.load(BANK, allow_pickle=False) as data:
        names, tiles = data["names"].tolist(), data["green"]
        for i, name in enumerate(labels):
            x = 484 + round(202.5 * i)
            frame[1046:1068, x : x + 144, 1] = tiles[names.index(name)]
    return frame


class Names(unittest.TestCase):
    def test_same_initial(self):
        labels = ["卡莎", "卡蜜尔", "卡尔萨斯", "卡特琳娜", "崔斯特"]
        self.assertEqual(recover(render(labels), ["?"] * 5), labels)

    def test_extended_names(self):
        labels = ["崔丝塔娜", "崔斯特", "艾希", "锤石", "弗拉基米尔"]
        self.assertEqual(recover(render(labels), ["?"] * 5), labels)

    def test_keep_previous(self):
        f = render(["派克", "梅尔", "薇恩", "洛克", "洛"])
        self.assertEqual(
            recover(f, ["?", "?", "?", "-", "卡莎"]),
            ["派克", "梅尔", "薇恩", "-", "卡莎"],
        )
        self.assertEqual(read_names(f, [4, 5]), {4: "洛克", 5: "洛"})

    def test_only_initial(self):
        labels = ["卡莎", "卡蜜尔", "卡尔萨斯", "卡特琳娜", "崔斯特"]
        f = render(labels)
        for i in range(5):
            x = 484 + round(202.5 * i)
            f[:, x + 20 : x + 144] = 0
        self.assertEqual(recover(f, ["?"] * 5), ["?"] * 5)

    def test_unknown(self):
        for f in (
            np.zeros((1080, 1920, 3), np.uint8),
            np.random.default_rng(31).integers(0, 256, (1152, 2048, 3), dtype=np.uint8),
        ):
            self.assertEqual(recover(f, ["?"] * 5), ["?"] * 5)
