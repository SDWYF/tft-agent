"""Local shared-draft planning tests. Only static logs and recordings are read."""

from copy import deepcopy
import json
from math import dist
from statistics import median
import unittest

import cv2

from vision.frames import DIR, ROOT, get, load
from .carousel import plan
from .loot_ahead import LootAhead


class DraftTests(unittest.TestCase):
    def setUp(self):
        self.c = dict(
            avatar=[400, 380],
            center=[400, 200],
            released=False,
            candidates=[
                dict(id="a", name="安妮", item="女神之泪", x=410, y=250),
                dict(id="b", name="伊莉丝", item="锁子甲", x=350, y=190),
            ],
        )
        self.state = dict(
            mode="normal",
            phase="carousel",
            health=24,
            rank=8,
            items=["暴风大剑"],
            top_items=[dict(name="朔极之矛")],
            policy={"伊莉丝": {"priority": 90, "owned": 2}},
            carousel=self.c,
        )

    def test_wave_and_gate(self):
        for rank in range(1, 9):
            a = plan(self.state | dict(rank=rank))
            self.assertEqual(a["wave"], 1 + (8 - rank) // 2)
            self.assertEqual(a["decision"], "wait")
            self.assertIsNone(a["move"])
            self.assertIsNone(a["input_request"])
        self.c.update(released=True, barrier=True)
        self.assertEqual(plan(self.state)["decision"], "wait")

    def test_item_recipe_and_fallback(self):
        self.c.update(released=True)
        original = deepcopy(self.state)
        a = plan(self.state)
        self.assertEqual(a["primary"]["id"], "a")
        self.assertEqual(a["backup"]["id"], "b")
        self.assertIn("补齐朔极之矛", a["reason"])
        self.assertEqual(a["move"], [410, 250])
        a["primary"].clear()
        self.assertEqual(self.state, original)
        self.c["candidates"][0]["taken"] = True
        self.assertEqual(plan(self.state)["primary"]["id"], "b")

    def test_unsafe_or_unknown(self):
        self.c.update(released=True)
        for change in (
            dict(stale=True),
            dict(age_ms=380),
            dict(dragging=True),
            dict(phase="unknown"),
            dict(input_busy=True),
            dict(health=0),
            dict(phase="combat"),
            dict(mode="trial"),
        ):
            self.assertIsNone(plan(self.state | change)["input_request"])
        for change in (
            dict(avatar=None),
            dict(center=None),
            dict(candidates=[]),
            dict(picked=True),
        ):
            self.assertIsNone(plan(self.state | dict(carousel=self.c | change))["move"])

    def test_replay_tear_across_rotation(self):
        # Timestamped samples are all local 852x480 video pixels. This
        # validates motion extrapolation, not champion recognition or release.
        template = load(DIR / "frames" / "p9302.png")[213:230, 400:416]
        history = []
        for _, seconds, frame in get("B", range(2439, 2464)):
            m = cv2.matchTemplate(
                frame[72:279, 298:557], template, cv2.TM_CCOEFF_NORMED
            )
            _, score, _, (x, y) = cv2.minMaxLoc(m)
            self.assertGreater(score, 0.60)
            history.append(
                dict(
                    t_ms=round(seconds * 1000),
                    candidates=[dict(id="tear", item="女神之泪", x=x + 306, y=y + 80)],
                )
            )

        def point(i):
            c = history[i]["candidates"][0]
            return c["x"], c["y"]

        errors = []
        baseline = []
        for i in range(1, len(history) - 1):
            ring = dict(
                **history[i],
                center=[429, 160],
                axis_ratio=0.65,
                avatar=[426, 337],
                history=history[:i],
                released=True,
                latency_ms=1000,
            )
            a = plan(dict(carousel=ring, top_items=["女神之泪"]))
            self.assertTrue(0.30 < a["omega_rad_s"] < 0.40)
            errors.append(dist(a["move"], point(i + 1)))
            baseline.append(dist(point(i), point(i + 1)))
        self.assertEqual(len(errors), 23)
        self.assertLess(median(errors), 3)
        self.assertLess(median(errors), median(baseline))

    def test_real_carousel_entries_do_not_trigger_loot(self):
        path = ROOT / "work" / "trials" / "normal01" / "events.jsonl"
        if not path.exists():
            self.skipTest("未保留普通局观测")
        planner = LootAhead()
        reviewed = 0
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            obs = row["obs"]
            if obs["stage"] not in ("2-4", "3-4", "4-4") or not row["drops"]:
                continue
            s = dict(
                obs,
                mode="normal",
                button=True,
                drops=[dict(kind=k, x=x, y=y) for k, x, y in row["drops"]],
            )
            a = planner.observe(s, now_ms=round(row["wall"] * 1000))
            self.assertEqual(a["decision"], "release")
            self.assertFalse(a["pending"])
            self.assertIsNone(a["input_request"])
            reviewed += 1
        self.assertGreaterEqual(reviewed, 14)

    def test_detail_quarantines_point_even_after_position_changes(self):
        p = LootAhead()
        state = dict(
            round="2-1",
            phase="prepare",
            button=True,
            avatar=[760, 400],
            drops=[dict(kind="coin", x=1010, y=410)],
            waypoints=[[1400, 420], [614, 400]],
        )
        self.assertEqual(p.observe(state, now_ms=0)["decision"], "plan")
        covered = state | dict(detail={"name": "安妮"})
        self.assertEqual(p.observe(covered, now_ms=180)["reason"], "detail_open")
        self.assertEqual(p.observe(covered, now_ms=480)["decision"], "release")
        self.assertIsNone(
            p.observe(state | dict(avatar=[840, 390]), now_ms=4500)["input_request"]
        )
        self.assertEqual(p.status()["avoid"], [[1400, 420]])
        self.assertEqual(p.observe(state, now_ms=12500)["decision"], "plan")
