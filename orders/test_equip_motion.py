"""Trajectory is a pure offline proposal. No input APIs."""

import json
import unittest
from .equip_motion import compile_motion, checkpoint, trajectory


class EquipMotionTest(unittest.TestCase):
    def setUp(self):
        self.state = dict(
            mode="normal",
            stage="4-3",
            phase="prepare",
            health=36,
            items=["装备拆卸器", "锁子甲", "无用大棒"],
            seconds_left=10,
            own_board=True,
            target_points={"r1c3": [840, 430]},
            roster={"r1c3": dict(name="伊莉丝", stars=2, gear=[])},
        )
        self.job = dict(
            kind="equip",
            slots=[3, 2],
            use=["无用大棒", "锁子甲"],
            pos="r1c3",
            target="伊莉丝",
            stars=2,
            expected_gear=[],
        )
        self.plan = compile_motion(self.state, self.job)

    def test_trajectory_checkpoints(self):
        self.assertTrue(self.plan["ready"])
        self.assertEqual(self.plan["source"], [34, 416])
        self.assertEqual(self.plan["item"], "无用大棒")
        self.assertEqual(self.plan["duration_ms"], 600)
        for fps in (15, 24, 30, 60, 90, 120, 240):
            p = compile_motion(self.state, self.job, fps=fps)
            self.assertEqual(json.loads(json.dumps(p)), p)
            self.assertEqual(p, compile_motion(self.state, self.job, fps=fps))
            self.assertTrue(p["read_only"])
            points = p["steps"]
            self.assertEqual(
                [x["kind"] for x in points[:4]], ["source", "press", "hold", "cross"]
            )
            self.assertEqual(
                [x["kind"] for x in points[-3:]], ["land", "settle", "release"]
            )
            self.assertEqual(points[-1]["xy"], [840, 430])
            self.assertTrue(
                all(a["frame"] < b["frame"] for a, b in zip(points, points[1:]))
            )
            self.assertTrue(
                all(checkpoint(p, self.state, k)["proceed"] for k in range(len(points)))
            )

    def test_changed_observation(self):
        for diff in (
            dict(cancelled=True),
            dict(user_takeover=True),
            dict(age_ms=361),
            dict(phase="combat"),
            dict(stage="4-5"),
            dict(own_board=False),
            dict(roster={}),
            dict(items=["?"] * 3),
            dict(target_points={"r1c3": [900, 430]}),
            dict(seconds_left=0),
            dict(rejected_slots=[2]),
        ):
            self.assertEqual(
                checkpoint(self.plan, dict(self.state, **diff), 4)["status"], "abort"
            )
        self.state["roster"]["r1c3"]["stars"] = 3
        self.assertEqual(checkpoint(self.plan, self.state, 1)["status"], "abort")

    def test_missing_or_corrupt(self):
        for diff in (
            dict(target_points={}),
            dict(target_points={"r1c3": [-3, 456]}),
            dict(clock_required=True, seconds_left=None),
        ):
            self.assertFalse(
                compile_motion(dict(self.state, **diff), self.job)["ready"]
            )
        for slot in (0, 11, True):
            with self.assertRaises(ValueError):
                trajectory(slot, [600, 470])
        self.assertFalse(compile_motion(self.state, self.job, fps=-1)["ready"])
        self.assertFalse(checkpoint(self.plan, self.state, 99)["proceed"])

    def test_source_mismatch_never_click(self):
        for cue, status in [
            ("source_only", "abort"),
            ("returned", "abort"),
            ("target_preview", "verify_preview"),
        ]:
            q = checkpoint(self.plan, self.state, 3, feedback={"status": cue})
            self.assertEqual(q["status"], status)
            self.assertFalse(q["allow_followup_click"])
            self.assertFalse(q["proceed"])
        post = checkpoint(self.plan, self.state, 3, receipt=dict(status="refilled"))
        self.assertEqual(post["status"], "verify_recipient")
        self.assertFalse(post["proceed"])

    def test_no_stale_second_component(self):
        self.job["use"][1] = "变更"
        self.assertEqual(self.plan["job"]["use"][1], "锁子甲")
        self.assertFalse(
            checkpoint(self.plan, dict(self.state, items=["装备拆卸器", "锁子甲"]), 3)[
                "proceed"
            ]
        )
        self.assertEqual(sum(k["kind"] == "release" for k in self.plan["steps"]), 1)
