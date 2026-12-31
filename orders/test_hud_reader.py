"""Pixel-only checks against the frozen 480p local HUD examples."""

import importlib.util
import unittest
from pathlib import Path

ENABLED = (
    all(importlib.util.find_spec(x) is not None for x in ("cv2", "numpy"))
    and (Path(__file__).resolve().parents[1] / "data/vision_s19/sources").is_dir()
)


@unittest.skipUnless(ENABLED, "HUD regression requires local S19 sources, NumPy and OpenCV")
class HudTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from vision.frames import get

        from .hud_reader import HudReader

        cls.reader = HudReader()
        cls.frame = next(get("B", [2133]))[2]

    def test_round_changes(self):
        from vision.frames import get

        cases = [
            (2133, "1-3", 2, 0, 1),
            (2140, "1-3", 2, 0, 2),
            (2179, "1-4", 3, 0, 3),
            (2312, "2-2", 4, 2, 4),
        ]
        for (t, r, level, x, n), (_, _, f) in zip(
            cases, get("B", [a[0] for a in cases]), strict=True
        ):
            with self.subTest(t=t):
                a = self.reader.read(f)
                self.assertEqual(
                    (a["round"], a["phase"], a["level"], a["xp"], a["count"], a["locked"]),
                    (r, "prepare", level, x, n, False),
                )

    def test_view_change(self):
        from vision.frames import get

        for t, _, f in get("B", [2322, 2324, 2326, 2329]):
            a = self.reader.read(f)
            self.assertEqual(a["phase"], "unknown", t)
            self.assertTrue(all(a[k] is None for k in ("level", "xp", "count", "locked")))

    def test_masks(self):
        for field, (x, y, u, v) in {
            "round": (364, 2, 383, 14),
            "level": (122, 393, 130, 404),
            "xp": (175, 394, 195, 402),
            "count": (401, 102, 440, 137),
            "locked": (641, 396, 651, 406),
        }.items():
            f = self.frame.copy()
            f[y:v, x:u] = 0
            self.assertIsNone(self.reader.read(f)[field], field)

    def test_unsupported_lock(self):
        f = self.frame.copy()
        f[398:401, 647:648] = 145
        self.assertIsNone(self.reader.read(f)["locked"])

    def test_cannot_mix_layouts(self):
        with self.assertRaises(ValueError):
            self.reader.read(self.frame[3:])
        with self.assertRaises(ValueError):
            self.reader.read_hd(self.frame)

    def test_unknown_image(self):
        import numpy as np

        a = self.reader.read(np.zeros_like(self.frame))
        self.assertEqual(a["phase"], "unknown")
        self.assertTrue(all(a[k] is None for k in ("round", "level", "xp", "count", "locked")))
