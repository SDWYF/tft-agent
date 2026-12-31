"""Pixel-only regression checks on previously saved trial screenshots."""

import json
import unittest

import numpy as np

from vision.frames import ROOT, load
from .match_hud import MatchHUD, gold_of, read_round
from .trial_hud import BASE
from .trial_reader import resize, sample


class MatchHUDTests(unittest.TestCase):
    def setUp(self):
        self.reader = MatchHUD()

    def recorded(self, name):
        path = ROOT / "work" / "match" / f"{name}.jpg"
        if not path.is_file():
            self.skipTest(f"未保留此次试炼截图 {name}")
        return load(path)

    def test_later_trial_rounds(self):
        for name, rnd, level, gold in (
            ("947328265966", "1-5", 3, 4),
            ("947328401840", "1-6", 4, 13),
            ("947328450000", "1-7", 5, 8),
            ("947328496186", "1-8", 5, 14),
            ("947328573939", "1-9", 6, 0),
            ("947328634845", "1-10", 6, 6),
        ):
            f = self.recorded(name)
            self.assertEqual(read_round(f), rnd)
            s = self.reader.read(f)
            self.assertEqual((s["round"], s["level"], s["gold"]), (rnd, level, gold))
            self.assertEqual(s["phase"], "prepare")
            self.assertFalse(s["ready"])
        f = resize(f)
        f[7:31, 788:801] = 0
        self.assertIsNone(read_round(f))

    def test_choices_and_overlays(self):
        for name, kind in (
            ("post14", "augment"),
            ("choice947328237734", "equipment"),
            ("choice947328324446", "equipment"),
        ):
            s = self.reader.read(self.recorded(name))
            self.assertEqual(
                (s["round"], s["phase"], s["choice"]), ("1-5", "choice", kind)
            )
            self.assertFalse(s["ready"] or s["battle_button"])
            self.assertIsNone(s["gold"])
            self.assertEqual(s["shop"], ["?"] * 5)
        s = self.reader.read(self.recorded("947328584172"))
        self.assertTrue(s["dragging"])
        self.assertEqual(s["phase"], "unknown")
        s = self.reader.read(self.recorded("947328713012"))
        self.assertEqual((s["round"], s["choice"]), ("2-1", "equipment"))

    def test_night_arena_and_experience(self):
        for name, rnd, level, xp, gold in (
            ("947328697748", "2-1", 6, 8, 25),
            ("947328783768", "2-2", 6, 10, 28),
            ("947328813603", "2-2", 7, 2, 0),
            ("947328856352", "2-3", 7, 4, 12),
            ("947328957971", "2-4", 7, 6, 17),
            ("947329024944", "2-5", 7, 8, 29),
            ("947329096362", "2-6", 7, 10, 48),
            ("947329162658", "2-6", 8, 2, 4),
            ("947329205463", "2-7", 8, 4, 3),
            ("947329286030", "2-8", 8, 6, 21),
            ("947329370257", "2-9", 8, 8, 36),
            ("947329396729", "2-10", 8, 10, 42),
        ):
            f = self.recorded(name)
            s = self.reader.read(f)
            self.assertEqual(
                (s["round"], s["level"], s["xp"], s["gold"]), (rnd, level, xp, gold)
            )
            self.assertEqual(s["phase"], "prepare")
            self.assertGreaterEqual(s["hud_votes"], 3)
            self.assertFalse(s["ready"])
        f = resize(f)
        f[972:983, 290:510] = 0
        self.assertIsNone(self.reader.read(f)["xp"])

    def test_projected_jpeg_fraction(self):
        s = self.reader.read(self.recorded("hover2"))
        self.assertEqual((s["round"], s["level"], s["xp"]), ("2-3", 7, 4))

    def test_definite_shop_changes_survive_an_unknown_card(self):
        f = resize(self.recorded("947328856352"))
        f[990:1146, 1360:1570] = 0
        self.assertIsNone(self.reader.read(f)["shop_changed"])
        self.assertIsNone(self.reader.read(f)["shop_changed"])
        self.assertTrue(self.reader.read(sample(29))["shop_changed"])

    def test_gold_digits(self):
        for name, expected in (
            ("947328401840", 13),
            ("947328496186", 14),
            ("947328416449", 8),
            ("947328433780", 9),
            ("947329036363", 31),
            ("947329059210", 33),
            ("947329083112", 38),
            ("947329096362", 48),
            ("947329370257", 36),
        ):
            f = self.recorded(name)
            self.assertEqual(gold_of(f), expected)
            self.assertEqual(gold_of(resize(f)), expected)
        f = resize(self.recorded("947328401840"))
        f[946:970, 1015:1026] = 0
        self.assertIsNone(gold_of(f))
        f = sample(18)
        f[946:970, 992:1018] = 0
        self.assertIsNone(gold_of(f))

    def test_synthetic_balances(self):
        # These are recombinations of visible digits, not field observations.
        f = sample(18)
        coin = f[945:969, 993:1019].copy()
        refs = [f, sample(32), sample(14), sample(3)] + [
            resize(self.recorded(name))
            for name in (
                "947328265966",
                "947328115775",
                "947328283703",
                "947328282962",
                "947328416449",
                "947328433780",
            )
        ]
        shapes = [
            (62, 11, 12, 16),
            (64, 11, 7, 16),
            (62, 10, 12, 17),
            (62, 10, 12, 17),
            (62, 11, 13, 16),
            (62, 10, 12, 17),
            (63, 11, 11, 16),
            (63, 11, 12, 16),
            (62, 11, 13, 16),
            (62, 11, 12, 16),
        ]
        tiles = [
            frame[939 + y : 939 + y + h, 960 + x : 960 + x + w].copy()
            for frame, (x, y, w, h) in zip(refs, shapes, strict=True)
        ]
        surface = f[939:972, 960:1072]
        for value in range(1000):
            surface[6:30, 12:100] = (30, 32, 20)
            cx = 44 - len(str(value)) * 7
            surface[6:30, cx - 4 : cx + 22] = coin
            for j, char in enumerate(str(value)):
                tile = tiles[int(char)]
                h, w = tile.shape[:2]
                x, y = cx + 31 + 14 * j - w // 2, 11 - (h == 17)
                surface[y : y + h, x : x + w] = tile
            self.assertEqual(gold_of(f), value)

    def test_synthetic_native_balances(self):
        # Repeat before the 2560 -> 2048 projection. An offset of one
        # source pixel changes the area resampling of both 0 and 8.
        f = load(BASE / "trial18.jpg")
        surface = f[1170:1215, 1200:1340]
        coin = surface[12:41, 42:73].copy()
        digits = [
            f[1183:1212, 1277:1294].copy(),
            load(BASE / "trial32.jpg")[1183:1212, 1277:1294].copy(),
        ]
        for name in (
            "947328310853",
            "947328584172",
            "947328265966",
            "947328115775",
            "947328283703",
            "947328282962",
            "947328416449",
            "947328433780",
        ):
            digits.append(self.recorded(name)[1183:1212, 1277:1294].copy())
        for dx in (0, 1):
            for n in range(1000):
                x = 46 - (len(str(n)) - 1) * 9 + dx
                surface[:] = (30, 32, 20)
                surface[12:41, x - 4 : x + 27] = coin
                for j, char in enumerate(str(n)):
                    left = x + 31 + j * 17
                    surface[13:42, left : left + 17] = digits[int(char)]
                self.assertEqual(gold_of(f), n)

    def test_native_sizes_and_economy(self):
        for i, rnd, lv, xp, count, gold in (
            (3, "1-1", 1, 0, 0, 3),
            (18, "1-2", 2, 0, 1, 0),
            (25, "1-3", 3, 0, 2, 0),
            (34, "1-4", 3, 2, 3, 0),
        ):
            raw = load(BASE / f"trial{i:02d}.jpg")
            for frame in (raw, resize(raw)):
                s = self.reader.read(frame)
                json.dumps(s, allow_nan=False)
                self.assertEqual((s["round"], s["level"], s["xp"]), (rnd, lv, xp))
                self.assertEqual((s["phase"], s["battle_button"]), ("prepare", True))
                self.assertEqual(
                    (s["count"], s["board_bars"], s["gold"]), (count, count, gold)
                )
                self.assertTrue(s["ready"])
                self.assertNotIn("?", s["shop"])

    def test_combat_requires_disabled_swords(self):
        for i, name in enumerate(
            ("947325334855", "947325622903", "947326004411"), 1
        ):
            raw = load(BASE / f"live_{name}.jpg")
            s = self.reader.read(raw)
            self.assertEqual((s["phase"], s["level"]), ("combat", i))
            self.assertFalse(s["battle_button"] or s["ready"])
            self.assertIsNone(s["count"])
            frame = resize(raw)
            frame[1035:1068, 1685:1747] = 33
            self.assertEqual(self.reader.read(frame)["phase"], "unknown")

    def test_independent_level_and_round(self):
        f = sample(29)
        f[:36, 610:960] = 0
        a = self.reader.read(f)
        self.assertEqual((a["round"], a["level"], a["phase"]), (None, 3, "prepare"))
        self.assertFalse(a["ready"])
        f = sample(29)
        f[941:966, 295:332] = 0
        b = self.reader.read(f)
        self.assertEqual((b["round"], b["level"]), ("1-4", None))
        self.assertFalse(b["ready"])

    def test_unknown_overlays_and_invalid_input(self):
        for f in (None, np.zeros((1152, 2048, 3)), np.zeros((480, 852, 3), np.uint8)):
            with self.assertRaises(ValueError):
                self.reader.read(f)
        for f in (sample(1), sample(9), sample(31), np.zeros_like(sample(3))):
            s = self.reader.read(f)
            self.assertEqual(s["phase"], "unknown")
            self.assertFalse(s["ready"])
            self.assertIsNone(s["count"])

    def test_shop_uses_only_adjacent_known_observations(self):
        f = sample(29)
        a = self.reader.read(f)
        self.assertIsNone(a["shop_changed"])
        a["shop"][0] = "changed"
        self.assertFalse(self.reader.read(f)["shop_changed"])
        self.assertTrue(self.reader.read(sample(34))["shop_changed"])
        f[990:1150, 500:1580] = 0
        self.assertIsNone(self.reader.read(f)["shop_changed"])
        self.assertIsNone(self.reader.read(sample(29))["shop_changed"])
        self.reader.reset()
        self.assertIsNone(self.reader.read(sample(34))["shop_changed"])


if __name__ == "__main__":
    unittest.main()
