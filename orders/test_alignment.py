"""Geometric checks on local, non-template S19 samples."""

import importlib.util
import json
import unittest

ENABLED = all(importlib.util.find_spec(x) is not None for x in ("cv2", "numpy"))
if ENABLED:
    import cv2
    import numpy as np

    from .alignment import ANCHORS, DIR, Aligner, _cases, _error, _negative_cases


@unittest.skipUnless(ENABLED, "Requires NumPy and OpenCV")
class AlignmentChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.aligner = Aligner()
        cls.f = load_frame("q3981")

    def test_input_contract(self):
        for bad in (None, self.f[:, :, 0], self.f.astype(np.float32), self.f[:300]):
            a, m = self.aligner.align(bad)
            self.assertIsNone(a)
            self.assertFalse(m["ok"])
            self.assertFalse(m["native"])
            json.dumps(m, allow_nan=False)

    def test_native_preserves_all_pixels(self):
        for frame in (self.f, load_frame("q7452"), load_frame("q1792")):
            a, m = self.aligner.align(frame)
            self.assertTrue(m["native"])
            self.assertTrue(np.array_equal(a, frame))
            self.assertEqual(m["matrix"], [[1, 0, 0], [0, 1, 0]])

    def test_known_geometry(self):
        for label, f, truth in _cases(self.f):
            with self.subTest(case=label):
                a, m = self.aligner.align(f)
                self.assertTrue(m["ok"])
                self.assertEqual(a.shape, (480, 852, 3))
                self.assertLess(_error(truth, m["matrix"]), 0.55)
                json.dumps(m, allow_nan=False)
                if label == "border":
                    self.assertTrue(m["crop"])
                    self.assertTrue(np.array_equal(a, self.f))
                if label == "translate":
                    self.assertTrue(np.array_equal(a[12:-12, 12:-12], self.f[12:-12, 12:-12]))

    def test_static_borders_only(self):
        blank = self.f.copy()
        blank[49:310, 49:680] = 0
        a, m = self.aligner.align(blank)
        self.assertTrue(m["ok"])
        self.assertTrue(np.array_equal(a, blank))

    def test_cannot_accept_single_anchor(self):
        f = np.full_like(self.f, 80)
        x, y, u, v = ANCHORS["xp"]
        f[y:v, x:u] = self.f[y:v, x:u]
        self.assertIsNone(self.aligner.align(f)[0])

    def test_insufficient_support(self):
        for name, f in _negative_cases(self.f):
            with self.subTest(case=name):
                z, m = self.aligner.align(f)
                self.assertIsNone(z)
                self.assertFalse(m["native"])

    def test_full_hd_native_routing(self):
        frame = cv2.resize(self.f, (1920, 1080))
        normal, n = self.aligner.align(frame)
        recropped, b = self.aligner.align(
            cv2.copyMakeBorder(frame, 19, 51, 63, 37, cv2.BORDER_CONSTANT)
        )
        self.assertTrue(n["native"])
        self.assertFalse(b["native"])
        self.assertTrue(b["crop"])
        self.assertEqual(b["bounds"], (63, 19, 1983, 1099))
        self.assertTrue(np.array_equal(normal, recropped))


def load_frame(label):
    from vision.frames import load

    return load(DIR / "holdout" / (label + ".png"))
