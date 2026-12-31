"""Offline trial screenshots. No window interaction."""

import importlib.util
import unittest
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / "data" / "vision_s19" / "practice"
READY = all(importlib.util.find_spec(x) is not None for x in ("cv2", "numpy")) and all(
    (PATH / f"trial{i:02d}.jpg").is_file() for i in range(1, 15)
)


@unittest.skipUnless(READY, "Requires local practice screenshots, OpenCV and NumPy")
class TrialHUDChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from .trial_hud import TrialHUD, load

        cls.reader = TrialHUD()
        cls.fixture = load(PATH / "trial05.jpg")

    def test_visible_panel(self):
        from .trial_hud import load

        for i in (3, 4, 5, 6, 7, 8):
            path = PATH / f"trial{i:02d}.jpg"
            a = self.reader.read(load(path))
            self.assertEqual(
                (a["round"], a["level"], a["xp"], a["count"], a["phase"]),
                ("1-1", 1, 0, 0, "prepare"),
                path.name,
            )
            self.assertTrue(a["battle_button"])
            self.assertIs(a["locked"], False)

    def test_dragging_freezes_count(self):
        from .trial_hud import load

        for i in (9, 10):
            o = self.reader.read(load(PATH / f"trial{i:02d}.jpg"))
            self.assertTrue(o["dragging"])
            self.assertEqual(o["phase"], "unknown")
            self.assertIsNone(o["count"])

    def test_occupied(self):
        from .trial_hud import load

        for i in (11, 12, 13, 14):
            o = self.reader.read(load(PATH / f"trial{i:02d}.jpg"))
            self.assertFalse(o["dragging"])
            self.assertEqual(o["phase"], "prepare")
            self.assertEqual(o["count"], 1)
            self.assertTrue(o["battle_button"])

    def test_conflicting_count_halves(self):
        from .trial_hud import REGIONS, load

        x, y, u, v = REGIONS["right"]
        f = self.fixture.copy()
        f[y:v, x:u] = load(PATH / "trial12.jpg")[y:v, x:u]
        o = self.reader.read(f)
        self.assertIsNone(o["count"])
        self.assertEqual(o["phase"], "unknown")

    def test_unavailable(self):
        from .trial_hud import load

        for i in (1, 2):
            o = self.reader.read(load(PATH / f"trial{i:02d}.jpg"))
            self.assertEqual(o["phase"], "unknown")
            self.assertIsNone(o["xp"])
            self.assertIsNone(o["count"])

    def test_masks(self):
        from .trial_hud import REGIONS

        for k, (x, y, u, v) in REGIONS.items():
            f = self.fixture.copy()
            f[y:v, x:u] = 0
            o = self.reader.read(f)
            if k == "lock":
                self.assertIsNone(o["locked"])
            else:
                self.assertEqual(o["phase"], "unknown", k)

    def test_image_dimensions(self):
        with self.assertRaises(ValueError):
            self.reader.read(self.fixture[:480, :852])
