"""Offline regression checks on the reviewed trial HUD and annotated drops."""

import json
import unittest
from math import hypot

import numpy as np

from vision.frames import ROOT, load
from .stream_plans import _clearance
from .stream_vision import StreamReader
from .sweep import detect_loot, waypoints
from .trial_reader import resize


# Manually located orb centres in logical pixels, not inferred from filenames.
# The three reference crops for the question mark are tested separately.
ORB_CASES = (
    ("947328082038", [(1162, 643)]),
    ("947328372058", [(1195, 581)]),
    ("947328433780", [(1000, 409)]),
    ("947328468470", [(1000, 409), (1085, 547)]),
    ("947328535475", [(1432, 329)]),
    ("947328622834", [(768, 722)]),
    ("947328687546", [(977, 260)]),
    ("947328868157", [(1070, 685)]),
    ("947328941883", [(693, 491)]),
    ("947329024944", [(1006, 540)]),
    ("947329083112", [(999, 397)]),
    ("947329188193", [(1118, 385)]),
    ("947329265773", [(1219, 472)]),
    ("947329762649", [(1260, 512)]),
    ("947329881930", [(584, 290)]),
    ("947329911865", [(584, 290)]),
    ("947330159999", [(953, 617)]),
    ("947330388879", [(984, 418)]),
    ("947330716593", [(1175, 215)]),
    ("947330797839", [(1178, 676)]),
)
REFERENCES = (
    ("947328784131", [(1102, 576)]),
    ("947329348739", [(650, 332)]),
    ("947329487860", [(800, 196)]),
)
COINS = (
    "947328265966",
    "947328389295",
    "947328562201",
    "947328634581",
    "947329096362",
    "947329422568",
    "947329644375",
    "947329798461",
    "947329936607",
    "947330275404",
    "947330630583",
    "947330868564",
)
EMPTY = (
    "947328039868",
    "947328145383",
    "947328354936",
    "947329730133",
    "947330106345",
    "947330133989",
    "947330466577",
    "947330520918",
)
OVERLAYS = (
    "947328237122",
    "947328584172",
    "947328855978",
    "947328856352",
    "947328996830",
    "947329756544",
    "947329895322",
    "947330241685",
)


class SweepTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reader = StreamReader()

    def fixture(self, name):
        p = ROOT / "work" / "match" / (name + ".jpg")
        if not p.exists():
            self.skipTest(f"缺少本局回放图 {name}")
        f = load(p)
        return f, self.reader.read(f, panel=False)

    def confirm(self, frame, s):
        scan = detect_loot(frame, s)
        route = waypoints(frame, s)
        json.dumps([scan, route], allow_nan=False)
        self.assertTrue(2 <= len(route) <= 4, route)
        self.assertIsNotNone(scan["avatar"])
        self.assertEqual(len(scan["drops"]), len({d["id"] for d in scan["drops"]}))
        prev = scan["avatar"]
        for x, y in route:
            self.assertLessEqual(abs(x - 993), 393 + (y - 205) * 0.223)
            self.assertTrue(205 <= y <= 725)
            self.assertGreater(hypot(x - prev[0], y - prev[1]), 90)
            for u, v, r in scan["obstacles"]:
                self.assertGreater(hypot(x - u, y - v), r)
            for d in scan["drops"]:
                self.assertGreater(hypot(x - d["x"], y - d["y"]), 55)
            prev = (x, y)
        return scan, route

    def test_blue_near_units_including_edges(self):
        for name, expected in ORB_CASES + REFERENCES:
            with self.subTest(name=name):
                f, s = self.fixture(name)
                d, route = self.confirm(f, s)
                blue = [x for x in d["drops"] if x["kind"] == "blue"]
                self.assertEqual(len(blue), len(expected))
                for x, y in expected:
                    self.assertLess(
                        min(hypot(x - z["x"], y - z["y"]) for z in blue), 12
                    )
                    legs = zip([d["avatar"]] + route, route)
                    self.assertTrue(
                        any(_clearance(u, v, (x, y + 12)) <= 70 for u, v in legs)
                    )

    def test_coins_and_piles(self):
        for name in COINS:
            with self.subTest(name=name):
                f, s = self.fixture(name)
                d, _ = self.confirm(f, s)
                self.assertTrue(any(z["kind"] == "coin" for z in d["drops"]))

    def run2(self, tag):
        p = ROOT / "work" / "run2" / (tag + ".jpg")
        if not p.exists():
            self.skipTest(f"缺少第二局回放图 {tag}")
        frame = load(p)
        return frame, self.reader.read(frame, panel=False)

    def test_run2_coin_lanes_and_popup(self):
        for tag in ("947332890959", "947332987341", "947333025796"):
            with self.subTest(name=tag):
                frame, s = self.run2(tag)
                d, route = self.confirm(frame, s)
                self.assertGreaterEqual(len(d["drops"]), 3)
                self.assertTrue(all(t["kind"] == "coin" for t in d["drops"]))
                self.assertGreaterEqual(len(route), 3)
                for point, target in zip(route, [(687, 548), (1336, 419), (645, 313)]):
                    self.assertLess(
                        hypot(point[0] - target[0], point[1] - target[1]), 24
                    )
                self.assertTrue(all(x >= 630 for x, y in route))
        for tag in ("947332678244", "947333014003", "947332734851"):
            with self.subTest(name=tag):
                self.assertEqual(waypoints(*self.run2(tag)), [])

    def test_run2_upper_rail_and_partial_avatar(self):
        for tag in ("947332619502", "947332977156"):
            with self.subTest(name=tag):
                frame, s = self.run2(tag)
                d = detect_loot(frame, s)
                route = waypoints(frame, s)
                self.assertTrue(2 <= len(route) <= 4)
                self.assertTrue(all(y == 154 for x, y in route))
                self.assertTrue(
                    any(t["kind"] == "blue" and t["y"] < 166 for t in d["drops"])
                )
                for x, y in route:
                    self.assertTrue(
                        all(hypot(x - u, y - v) > r for u, v, r in d["obstacles"])
                    )
                    self.assertTrue(
                        all(hypot(x - t["x"], y - t["y"]) > 55 for t in d["drops"])
                    )
                for t in d["drops"]:
                    if t["kind"] == "blue" and t["y"] < 166:
                        self.assertLess(
                            _clearance(route[0], route[1], (t["x"], t["y"])), 30
                        )
        for tag in ("947332581882", "947332544036", "947333144774"):
            with self.subTest(name=tag):
                self.confirm(*self.run2(tag))

    def test_no_target_no_click(self):
        for name in EMPTY:
            with self.subTest(name=name):
                f, s = self.fixture(name)
                self.assertEqual(detect_loot(f, s)["drops"], [])
                self.assertEqual(waypoints(f, s), [])

    def test_overlays_and_drag(self):
        for name in OVERLAYS:
            with self.subTest(name=name):
                f, s = self.fixture(name)
                self.assertEqual(waypoints(f, s), [])

    def test_safety_guards(self):
        f, s = self.fixture(ORB_CASES[0][0])
        for opts in (
            dict(choice="equipment"),
            dict(phase="combat"),
            dict(stale=True),
            dict(button=False),
            dict(paused=True),
            dict(phase="choice"),
            dict(obstacles=[[1024, 422, 1500]]),
        ):
            self.assertEqual(waypoints(f, s | opts), [])
        self.assertEqual(waypoints(np.zeros_like(f), s), [])
        self.assertRaises(ValueError, detect_loot, np.zeros((300, 200, 3), np.uint8), s)

    def test_projection_and_replanning(self):
        f, s = self.fixture("947328784131")
        d, route = self.confirm(f, s)
        e, other = self.confirm(resize(f), s)
        self.assertLess(hypot(*(np.subtract(d["avatar"], e["avatar"]))), 6)
        self.assertGreaterEqual(len(other), 2)
        blocked = s | dict(obstacles=[[*route[0], 110]])
        _, new = self.confirm(f, blocked)
        self.assertNotIn(route[0], new)
        self.assertEqual(waypoints(f, s), route)


if __name__ == "__main__":
    unittest.main()
