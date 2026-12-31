"""Offline-only image/video checks with no window or keyboard dependencies."""

import json
import unittest

import numpy as np

from vision.frames import DIR, SOURCES, load
from .stream_vision import StreamReader, iter_frames
from .trial_reader import BASE, TrialReader


class StreamTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ref = TrialReader()
        cls.reader = StreamReader().preload("trial", "standard")

    def setUp(self):
        self.reader.reset()

    def test_reject_invalid_frames(self):
        for f in (
            None,
            np.zeros((480, 852), np.uint8),
            np.zeros((480, 852, 3), float),
            np.zeros((400, 852, 3), np.uint8),
        ):
            with self.assertRaises(ValueError):
                self.reader.read(f)

    def test_trial_regression(self):
        for i in range(1, 35):
            f = load(BASE / f"trial{i:02d}.jpg")
            ref = self.ref.read(f, True)
            s = self.reader.read(f)
            json.dumps(s, allow_nan=False)
            for k in ref:
                if k == "detail":
                    self.assertEqual(s[k]["name"], ref[k]["name"], i)
                else:
                    self.assertEqual(s[k], ref[k], (i, k))
        self.assertEqual(self.reader.stats()["frames"], 34)
        self.assertEqual(s["detail"]["stars"], 2)
        self.assertEqual(s["mode"], "trial")
        self.assertEqual(s["phase"], "prepare")

    def test_mutable_frames_and_outputs(self):
        f = load(BASE / "trial34.jpg")
        result = self.reader.read(f)
        result["shop"][0] = "mutated"
        result["detail"]["name"] = "mutated"
        result["loc"].clear()
        second = self.reader.read(f)
        self.assertEqual(second["shop"][0], "内瑟斯")
        self.assertEqual(second["detail"]["name"], "瑟提")
        self.assertTrue(second["loc"])
        self.assertEqual(self.reader.stats()["duplicates"], 1)
        f[:42] = 0
        s = self.reader.read(f)
        self.assertIsNone(s["round"])
        self.assertFalse(s["ready"])
        self.assertEqual(self.reader.stats()["duplicates"], 1)
        self.assertEqual(self.reader.stats()["cache_hits"]["bars"], 1)
        self.assertEqual(self.reader.stats()["cache_hits"]["economy"], 1)
        f[1160:] = 0
        s = self.reader.read(f)
        self.assertIsNone(s["gold"])
        self.assertEqual(s["shop"], ["?"] * 5)
        self.assertEqual(self.reader.stats()["computed"]["economy"], 2)
        self.assertIsNone(self.reader.read(f, panel=False)["detail"])

    def test_cache_invalidation(self):
        fresh = StreamReader(incremental=False)
        f = load(BASE / "trial34.jpg")
        masked = f.copy()
        masked[100:230, 325:475] = 0
        masked[60:210, 1580:1760] = 0
        self.assertTrue(self.reader.read(f)["ready"])
        self.assertFalse(self.reader.read(masked)["ready"])
        self.assertTrue(self.reader.read(f)["ready"])
        for x, y in [
            (1020, 8),
            (2065, 60),
            (2450, 268),
            (2330, 374),
            (1311, 1193),
            (770, 1314),
            (1470, 291),
            (430, 800),
        ]:
            f[y : y + 90, x : x + 90] = 0
            self.assertEqual(self.reader.read(f), fresh.read(f))
        self.reader.reset()
        self.assertEqual(self.reader.stats()["frames"], 0)

    def test_iter_sequence(self):
        paths = [BASE / f"trial{i:02d}.jpg" for i in (1, 2, 3, 4, 5)]
        out = list(iter_frames(paths, start_s=0.5, duration_s=1.5, step=2, image_fps=2))
        self.assertEqual([(i, t) for i, t, _ in out], [(1, 0.5), (3, 1.5)])
        self.assertTrue(np.array_equal(out[0][-1], load(paths[1])))

    def test_no_capture(self):
        for item in (
            0,
            [0],
            "https://example.org/some.mp4",
            "//example/test.mp4",
            DIR,
            __file__,
        ):
            with self.assertRaises((TypeError, ValueError)):
                list(iter_frames(item))
        for opts in [
            dict(step=0),
            dict(start_s=-1),
            dict(duration_s=0),
            dict(image_fps=0),
        ]:
            with self.assertRaises(ValueError):
                list(iter_frames(BASE / "trial01.jpg", **opts))

    def test_video_probes_and_no_input(self):
        p = DIR / "sources" / (SOURCES["E"] + ".mp4")
        rows = list(iter_frames(p, start_s=1114.6, duration_s=0.2, step=2))
        self.assertGreaterEqual(len(rows), 2)
        self.assertEqual(rows[1][0] - rows[0][0], 2)
        for i, t, f in rows:
            self.assertTrue(1114.6 <= t < 1114.8)
            s = self.reader.read(f)
            json.dumps(s, allow_nan=False)
            self.assertEqual((s["mode"], s["round"], s["gold"]), ("standard", "1-3", 5))
            self.assertFalse(s["ready"])
        p = DIR / "hd" / (SOURCES["E"] + "_1080p.mp4")
        f = next(iter_frames(p, start_s=1114.6))[2]
        self.assertEqual(f.shape, (1080, 1920, 3))
        s = self.reader.read(f)
        self.assertFalse(s["ready"])
        self.assertEqual(s["shop"], ["伊莉丝", "佐伊", "凯隐", "卡特琳娜", "凯隐"])
        self.assertFalse(self.reader.read(np.zeros((480, 852, 3), np.uint8))["ready"])
        self.assertTrue(self.reader.read(load(BASE / "trial34.jpg"))["ready"])


if __name__ == "__main__":
    unittest.main()
