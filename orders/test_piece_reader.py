"""Offline checks for calibration, abstention and swapped named positions."""

from __future__ import annotations

import unittest
from importlib.util import find_spec

VISION = bool(find_spec("cv2") and find_spec("numpy"))
if VISION:
    import numpy as np

    from vision.frames import DIR, SOURCES, get

    from .engine import UNITS
    from .piece_reader import PieceReader, evaluation_cases


@unittest.skipUnless(
    VISION and all((DIR / "sources" / (s + ".mp4")).is_file() for s in SOURCES.values()),
    "需要本地四份原片和 OpenCV",
)
class PieceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reader = PieceReader()

    def read_at(self, c, t):
        f = next(get(c, [t]))[2]
        return self.reader.read(f)

    def test_bank_and_validation_media_distinct(self):
        self.assertTrue(set(self.reader.names) <= set(UNITS))
        self.assertGreaterEqual(len(self.reader.names), 23)
        for code, times, _ in evaluation_cases():
            self.assertTrue(
                all(
                    abs(t - pts) > 1 / 30
                    for t in times
                    for c, pts, *_ in self.reader.sources
                    if code == c
                )
            )

    def test_panel_and_moving_bench(self):
        p = self.read_at("B", 2141.2)
        self.assertEqual(
            {k: v["name"] for k, v in p.items()}, {"r4c1": "凯隐", "r4c2": "芸阿娜", "b1": "俄洛伊"}
        )
        p = self.read_at("B", 2182.7)
        self.assertEqual(p["r1c4"]["name"], "俄洛伊")
        self.assertEqual(p["r2c3"]["name"], "伊莉丝")
        self.assertNotIn("b1", p)
        self.assertEqual(p["b6"]["name"], "塔里克")

    def test_same_number_changed_heroes(self):
        before = self.read_at("B", 2308.7)
        after = self.read_at("B", 2312.3)
        self.assertEqual((before["r4c6"]["name"], before["r4c7"]["name"]), ("卡特琳娜", "卡蜜尔"))
        self.assertEqual(
            (after["r4c6"]["name"], after["r4c7"]["name"], after["b6"]["name"]),
            ("佛耶戈", "卡特琳娜", "卡蜜尔"),
        )
        self.assertNotIn("b6", before)

    def test_no_assignment_from_position(self):
        f = next(get("B", [2141.2]))[2]
        f[325:373, 162:207] = 0
        d = self.reader.read(f)
        self.assertIn("b1", d)
        self.assertIsNone(d["b1"]["name"])
        self.assertEqual(self.reader.read(np.zeros_like(f)), {})

    def test_unknown_shape(self):
        for frame in (
            None,
            np.zeros((480, 852), np.uint8),
            np.zeros((480, 852, 3), np.float32),
            np.zeros((360, 640, 3), np.uint8),
        ):
            with self.assertRaises(ValueError):
                self.reader.read(frame)

    def test_exclude_source(self):
        e = PieceReader(exclude="B")
        self.assertTrue(all(a[0] != "B" for a in e.sources))
        self.assertNotIn("俄洛伊", e.names)
        with self.assertRaises(ValueError):
            PieceReader(exclude="typo")
