from unittest import TestCase
from unittest.mock import Mock
from .standard_port import StandardPort, enabled_for_match
from .scout_lane import safe_idle, anchor
from .route_matrix import scenarios
from .relay_preflight import case
from .local_relay import rotation, rotation_start
from .test_postgame08 import board


class MoreScenes(TestCase):
    def test_idle(self):
        p = StandardPort(Mock())
        self.addCleanup(p.close)
        p.enabled = enabled_for_match(dict(mode="normal", economy_auto=True))
        self.assertIn("scout", p.enabled)
        self.assertNotIn(
            "scout",
            enabled_for_match(dict(mode="normal", auto="buy", economy_auto=True)),
        )
        p.stable = 4
        p.planning_busy = False
        s = dict(board(), alive_count=6, pts=2, seconds_left=17)
        self.assertTrue(safe_idle(p, s, 2.12))
        for k, v in (
            ("drops", [1]),
            ("health", 19),
            ("stale", True),
            ("phase", "combat"),
            ("rank", None),
            ("stage", "4-4"),
            ("stage", "4-7"),
            ("seconds_left", 10),
            ("user_takeover", True),
            ("alive_count", 2),
            ("own_board", False),
            ("blocked", ["buy"]),
            ("pending_merge", True),
            ("choice", True),
            ("at_risk_of_repeat_loss", True),
            ("pts", 1.2),
            ("pts", 2.4),
        ):
            if k != "rank":
                self.assertFalse(safe_idle(p, dict(s, **{k: v}), 2.12), k)
        for k in (
            "hint",
            "pending",
            "jobs",
            "promoting",
            "anvils",
            "planning_busy",
            "walk_job",
            "arrivals",
        ):
            was = getattr(p, k)
            setattr(p, k, True)
            self.assertFalse(safe_idle(p, s, 2.12), k)
            setattr(p, k, was)

    def test_geometry(self):
        for me in range(1, 9):
            pts = [anchor(r, me) for r in range(1, 9)]
            self.assertEqual(len(set(y for x, y in pts)), 8)
            self.assertTrue(all(0 < x < 2048 and 0 < y < 1152 for x, y in pts))

    def test_equipment_in_other_cells(self):
        for s in (board(), case("strip")):
            s.update(
                normal_coordination=True,
                mode="normal",
                seconds_left=15,
                own_board=True,
                roster_verified=True,
            )
            if "吉格斯" in [p["name"] for p in s["roster"].values()]:
                s.update(lineup_focus=["凯尔", "梅尔"])
            for mirror in (False, True):
                people = {
                    k[:3] + str(8 - int(k[-1])) if mirror else k: p
                    for k, p in s["roster"].items()
                }
                x = dict(s, roster=people)
                plan = rotation(x)
                self.assertTrue(plan)
                self.assertTrue(rotation_start(x, plan, 3))
                for k, v in (
                    ("conflicts", [plan["steps"][1]["pos"]]),
                    ("phase", "combat"),
                    ("seconds_left", 1),
                    ("pending_merge", True),
                    ("drops", [1]),
                    ("items", []),
                ):
                    self.assertFalse(rotation_start(dict(x, **{k: v}), plan, 3))
                target = plan["steps"][1]["pos"]
                changed = dict(people)
                changed[target] = dict(people[target], stars=3)
                self.assertFalse(rotation_start(dict(x, roster=changed), plan, 3))

    def test_rivals(self):
        rows = scenarios()
        self.assertEqual(len(rows), 140)
        baseline = {r["id"]: r["goal"] for r in rows if r["case"] == "unknown"}
        for r in rows:
            if r["case"] in ("duplicate", "minor", "expired", "one", "out"):
                self.assertEqual(baseline[r["id"]], r["goal"])
            if r["case"] == "overlap" and baseline[r["id"]] == 9:
                self.assertFalse(r["buy"])
                self.assertEqual(r["goal"], 3)
