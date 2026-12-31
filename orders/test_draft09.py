"""Camera, routing and input-arbitration invariants. Only virtual motion."""

from unittest import TestCase
from unittest.mock import patch
import numpy as np
from .carousel_intercept import DraftTracker, geometric_rate, route, intercept
from .draft09_replay import OUT, read, trajectory, demo


class DraftRegression(TestCase):
    def test_delay_and_outer_blocker(self):
        target = dict(x=1302, y=390, item="负极斗篷")
        near = dict(x=1246, y=504, item="女神之泪")
        start = (1021, 899)
        early = intercept(start, target, 0.34, 145)
        late = intercept(start, target, 0.34, 300)
        self.assertNotEqual(early, late)
        self.assertEqual(
            route(start, target, [target, near], 0.34, 300)[2], "绕开近侧目标"
        )

    def test_rotation_without_item_identity(self):
        def eyes(t):
            return [
                dict(
                    x=1031 + 233 * np.cos(a + 0.34 * t),
                    y=386 + 151 * np.sin(a + 0.34 * t),
                )
                for a in (0, 1.4, 2.7, 4.1)
            ]

        self.assertAlmostEqual(
            geometric_rate(eyes(0.7), [dict(tracks=eyes(0), t_ms=0)], 700),
            0.34,
            places=2,
        )
        self.assertIsNone(geometric_rate(eyes(0), [dict(tracks=eyes(0), t_ms=0)], 700))

    def test_unreadable_items_and_occlusion(self):
        f = np.zeros((1152, 2048, 3), np.uint8)
        tr = DraftTracker()
        s = dict(mode="normal", health=81, stage="5-4")

        def eyes(t):
            return [
                dict(
                    x=1031 + 232 * float(np.cos(a + 0.34 * t)),
                    y=386 + 151 * float(np.sin(a + 0.34 * t)),
                    score=0.4,
                    margin=0.01,
                    item="拳套",
                )
                for a in np.arange(6) * 1.04
            ]

        with (
            patch("orders.carousel_intercept.bar", return_value=(1024, 758)),
            patch("orders.carousel_intercept.icons") as seen,
        ):
            for i in range(16):
                seen.return_value = eyes(i * 0.15)
                f[892:964, 962:1086] = 211 if 5 <= i <= 11 or i in (0, 2) else 0
                v = tr.observe(f, s, i * 150)
                if i <= 12:
                    self.assertFalse(v["move"])
            self.assertEqual(v["primary"]["item"], "未辨认装备")
            self.assertTrue(v["move"])
            self.assertIsNone(tr.observe(f, dict(s, input_busy=True), 2600)["move"])

    def test_cached_previous_matches(self):
        if not (OUT / "normal09_轨迹.json").exists():
            self.skipTest("无离线选秀特征")
        for run in ("normal07", "normal08", "normal09"):
            for tag, d in read(OUT / (run + "_轨迹.json")).items():
                result = demo(d, ["纳什之牙", "鬼索的狂暴之刃"])
                if result["lag"] is not None:
                    self.assertGreaterEqual(result["lag"], 0)
                if run == "normal09":
                    self.assertIsNotNone(result["lag"])

    def test_detour_completion_and_stolen_item(self):
        if not (OUT / "normal09_轨迹.json").exists():
            self.skipTest("无离线选秀特征")
        rows = read(OUT / "normal09_轨迹.json")
        for stage, goal in [("2-4", "巨人腰带"), ("4-4", "负极斗篷")]:
            result = trajectory(rows[stage], [goal])
            self.assertEqual(result["hit"]["item"], goal)
            self.assertNotEqual(
                result["commands"][0]["aim"], result["commands"][-1]["aim"]
            )
            stolen = trajectory(rows[stage], [goal], steal=True)
            self.assertNotEqual(stolen["commands"][1]["item"], goal)
        fallback = trajectory(rows["5-4"], ["荆棘背心"])
        self.assertEqual(fallback["commands"][0]["item"], "纳什之牙")
