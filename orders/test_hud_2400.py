"""2400x1350 HUD regression. Pure unit tests; run this module for optional replay checks."""

from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import cv2
import numpy as np

from .recordings import open_recording
from . import hud_2400 as hud


class Hud2400Tests(TestCase):
    def panel(self, lv):
        f = np.zeros((1152, 2048, 3), np.uint8)
        f[945:967, 310:334] = hud._LABEL[:, :, None] * 240
        f[947:966, 296:311] = hud._MASKS[lv][:, :, None] * 240
        return f

    def test_bad_layout_and_covered(self):
        for f in (None, np.zeros((1080, 1920, 3), np.uint8), self.panel(8) // 4):
            self.assertTrue(all(v is None for v in hud.read(f).values()))
            self.assertIsNone(hud.own_health(f))

    def test_visible_denominator_required(self):
        f = self.panel(7)
        self.assertEqual(hud.read(f)["level"], 7)
        self.assertIsNone(hud.read(f)["xp_needed"])
        f[948:961, 434:442] = hud._ONES[4][:, :, None] * 200
        f[948:961, 442:466] = hud._DENOM[8][1][:, :, None] * 200
        self.assertIsNone(hud.read(f)["xp"])
        f[948:961, 442:466] = hud._DENOM[7][1][:, :, None] * 200
        r = hud.read(f)
        self.assertEqual((r["xp"], r["xp_needed"]), (4, 58))

    def test_no_phase_on_time_or_slash_alone(self):
        f = self.panel(8)
        f[251 + hud._ROWS, 1000 + hud._COLS[:, 8:37]] = 160
        self.assertIsNone(hud.read(f)["phase"])
        f[49:54, 1238:1253] = (211, 208, 92)
        self.assertEqual(hud.read(f)["phase"], "prepare")
        f[251:332] = 0
        self.assertIsNone(hud.read(f)["phase"])

    def test_recheck_after_cover_gap_and_zero(self):
        guard = hud.HealthGate()
        with patch.object(
            hud, "own_health", side_effect=[27, 27, None, 27, 27, 0, 0, 0]
        ):
            got = [
                guard.observe(None, t) for t in (0, 130, 240, 380, 500, 620, 790, 1500)
            ]
        self.assertEqual(got, [None, 27, None, None, 27, None, 0, None])
        self.assertIsNone(guard.observe(None, 1499))


# Ground truth on the first frame at each timestamp, from the visible level
# panel and own badge. None indicates an obscured panel or transition.
CLIPS = [
    (82, 2, 0, 2, None),
    (172, 3, 2, 4, 100),
    (245, 4, 2, 8, 94),
    (332, 4, 6, 8, 89),
    (439, 5, 2, 18, 84),
    (538, 5, 6, 18, 77),
    (592, 5, 8, 18, 77),
    (645, 5, 12, 18, 77),
    (711, None, None, None, None),
    (752, 5, 16, 18, 69),
    (806, 6, 2, 34, 57),
    (918, 6, 6, 34, 48),
    (934, 7, 0, 58, 48),
    (954, 7, 0, 58, None),
    (998, 7, 4, 58, 38),
    (1031, 7, 4, 58, 38),
    (1067, 7, 6, 58, 27),
    (1115, 7, 10, 58, 27),
    (1143, 7, 10, 58, 27),
    (1172, 7, 54, 58, 17),
    (1201, 8, 0, 66, 17),
    (1229, 8, 0, 66, 17),
    (1274, 8, 4, 66, 17),
    (1301, 8, 4, 66, 17),
    (1331, None, None, None, 3),  # Frames 39930/39935: own badge shows 3, level hidden.
    (1381, 8, 8, 66, 3),
    (1406, 8, 8, 66, 3),
    (1449, None, None, None, None),
]


def replay():
    from collections import Counter
    from time import perf_counter_ns
    from standings.reader import read_scoreboard

    cv2.setNumThreads(1)
    folder = Path(__file__).resolve().parents[1] / "work/trials/normal05c"
    cap = open_recording(
        folder / "game.mkv", cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 2]
    )
    if not cap.isOpened() or cap.get(cv2.CAP_PROP_FPS) != 30:
        raise ValueError("缺本场30帧录像")
    hits = Counter()
    elapsed = []
    try:
        for t, lv, xp, denom, hp in CLIPS:
            cap.set(cv2.CAP_PROP_POS_FRAMES, 30 * t)
            guard = hud.HealthGate()
            for n in range(6):
                if not cap.grab():
                    raise ValueError(t)
                if n not in (0, 5):
                    continue
                ok, raw = cap.retrieve()
                if not ok:
                    raise ValueError(t)
                f = cv2.resize(raw, (2048, 1152), interpolation=cv2.INTER_AREA)
                start = perf_counter_ns()
                r = hud.read(f)
                value = guard.observe(f, t * 1000 + n * 1000 / 30)
                elapsed.append((perf_counter_ns() - start) / 1e6)
                if (r["level"], r["xp"], r["xp_needed"]) != (lv, xp, denom):
                    raise AssertionError((t, n, r, lv, xp, denom))
                if n == 0:
                    hits["full_table_visible"] += (
                        read_scoreboard(f)["health"] is not None
                    )
                    hits["level_visible"] += lv is not None
                    hits[str(r["phase"])] += 1
                elif value != hp:
                    raise AssertionError((t, n, value, hp))
                else:
                    hits["health_visible"] += value is not None
    finally:
        cap.release()
    print(dict(hits), np.percentile(elapsed, [50, 95]).round(3).tolist())


if __name__ == "__main__":
    replay()
