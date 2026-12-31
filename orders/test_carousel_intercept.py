"""No window/input access. Static and clipped recording checks."""

from unittest import TestCase
from unittest.mock import patch
from math import dist
import cv2
import numpy as np
from .recordings import indexed, open_recording
from .carousel_intercept import (
    DraftTracker,
    preferences,
    intercept,
    floor,
    route,
    travel,
)
from .session_paths import session_path


class Interception(TestCase):
    def test_aim(self):
        avatar = (1024, 875)
        pick = dict(x=1260, y=386)
        for omega in (0.34, -0.34):
            point, ms = intercept(avatar, pick, omega)
            self.assertLess(dist(point, floor(pick, omega, ms / 1000)), 1)
            self.assertLessEqual(travel(avatar, point), ms / 1000 - 0.14)
            self.assertGreater(dist(point, floor(pick, omega, 0)), 65)
        self.assertEqual(
            route(avatar, dict(x=1031, y=238), [dict(x=1031, y=535)], 0, 165)[2],
            "绕开近侧目标",
        )

    def test_plan(self):
        s = dict(
            mode="normal",
            health=33,
            items=["反曲之弓"],
            roster={
                "b1": dict(name="安妮", stars=1, gear=[]),
                "b3": dict(name="安妮", stars=1, gear=[]),
            },
            lineup_focus=["安妮"],
            plan=dict(gear={"凯尔": ["鬼索的狂暴之刃"]}),
        )
        q = preferences(s, dict(top_items=[dict(name="无尽之刃")]))
        self.assertEqual(q["policy"]["安妮"]["owned"], 2)
        self.assertEqual(q["top_items"], ["鬼索的狂暴之刃", "无尽之刃"])
        self.assertEqual(q["items"], ["反曲之弓"])

    def test_gates_and_replan(self):
        img = np.zeros((1152, 2048, 3), np.uint8)

        def points(t):
            return [
                dict(
                    x=1031 + 225 * float(np.cos(a + 0.345 * t)),
                    y=386 + 146 * float(np.sin(a + 0.345 * t)),
                    score=0.93,
                    margin=0.22,
                    item=item,
                )
                for a, item in zip(
                    np.arange(6) * 1.04,
                    [
                        "无用大棒",
                        "反曲之弓",
                        "锁子甲",
                        "巨人腰带",
                        "暴风大剑",
                        "女神之泪",
                    ],
                )
            ]

        tr = DraftTracker()
        s = dict(mode="normal", stage="2-4", health=90)
        tr.prime(s, dict(top_items=["无用大棒", "女神之泪"]))
        with (
            patch("orders.carousel_intercept.bar", return_value=(1024, 745)),
            patch("orders.carousel_intercept.icons") as reader,
        ):
            for i in range(12):
                reader.return_value = points(0.15 * i)
                img[892:964, 962:1086] = 178 if i <= 9 else 0
                q = tr.observe(img, s, i * 150)
                if i < 11:
                    self.assertFalse(q["move"])
            self.assertEqual(q["primary"]["item"], "无用大棒")
            self.assertTrue(q["move"])
            tr.issued(q["move"], 1650)
            reader.return_value = points(1.8)[1:]
            self.assertFalse(tr.observe(img, s, 1800)["move"])
            reader.return_value = points(1.95)[1:]
            self.assertEqual(tr.observe(img, s, 1950)["primary"]["item"], "女神之泪")
            for kw in [
                dict(picked=True),
                dict(health=0),
                dict(paused=True),
                dict(age_ms=450),
                dict(scout_rank=1),
                dict(own_board=False),
                dict(input_busy=True),
                dict(stage="3-3"),
            ]:
                self.assertIsNone(tr.observe(img, dict(s, **kw), 2200)["move"])
            reader.return_value = points(2.5)
            self.assertIsNone(tr.observe(img, dict(s, stage="3-4"), 2500)["move"])

    def test_real_eye_and_barrier(self):
        file = session_path("normal08") / "game.mkv"
        if not file.exists() and not indexed(file):
            self.skipTest("无本局回放")
        v = open_recording(file)
        tr = DraftTracker()
        tr.prime(
            dict(mode="normal", health=95, items=["反曲之弓"]),
            dict(top_items=["鬼索的狂暴之刃", "珠光护手"]),
        )
        try:
            v.set(cv2.CAP_PROP_POS_MSEC, 922700)
            outputs = []
            for i in range(27):
                ok, f = v.read()
                self.assertTrue(ok)
                a = tr.observe(
                    cv2.resize(f, (2048, 1152), interpolation=cv2.INTER_CUBIC),
                    dict(mode="normal", stage="3-4", health=95),
                    i * 1000 / 6,
                )
                outputs.append(a)
                for _ in range(4):
                    v.grab()
            self.assertFalse(any(d["move"] for d in outputs[:16]))
            self.assertTrue(any(d["move"] for d in outputs[18:]))
        finally:
            v.release()
