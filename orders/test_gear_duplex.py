"""No screen access. Synthetic cue and tray transitions for the duplex reviewer."""

from unittest import TestCase
from unittest.mock import patch

import cv2
import numpy as np

from .equip_feedback import EquipFeedback
from .equip_motion import checkpoint, compile_motion
from .equip_target import icon_presence
from .gear_trial_replay import assess_transition, operations


class GearDuplexTest(TestCase):
    def setUp(self):
        self.reader = EquipFeedback()
        self.drag = [34, 359, 942, 428]
        self.before = ["金制装备拆卸器", "负极斗篷", "暴风大剑"]
        self.state = dict(
            mode="trial",
            own_board=True,
            button=True,
            phase="prepare",
            items=self.before,
            stage="1-5",
            target_points={"r1c4": [942, 428]},
            roster={"r1c4": dict(name="瑟提", stars=2, gear=[])},
        )
        self.job = dict(
            kind="equip",
            pos="r1c4",
            target="瑟提",
            stars=2,
            expected_gear=[],
            slots=[2],
            use=["负极斗篷"],
        )
        self.plan = compile_motion(self.state, self.job)

    def see(self, ms, cue="uncertain", *, tray=None, action=(), **kw):
        with patch("orders.equip_feedback.cue", return_value=cue):
            return self.reader.observe(
                None, action, "1-5", ms, self.before if tray is None else tray, **kw
            )

    def test_trial_profile(self):
        for fps in (15, 30, 60, 120):
            steps = compile_motion(self.state, self.job, fps=fps)["steps"]
            self.assertEqual(sum(x["kind"] in ("move", "land") for x in steps), 15)
            self.assertAlmostEqual(steps[-1]["at_ms"] - steps[1]["at_ms"], 440)
            self.assertAlmostEqual(steps[2]["at_ms"] - steps[1]["at_ms"], 110)
            self.assertTrue(
                all(p["at_ms"] < q["at_ms"] for p, q in zip(steps, steps[1:]))
            )
        for change in (
            dict(button=False),
            dict(own_board=None),
            dict(scout_rank=4),
            dict(blocked_cells=["r1c4"]),
            dict(mode="normal"),
        ):
            self.assertFalse(
                checkpoint(self.plan, dict(self.state, **change), 1)["proceed"]
            )

    def test_pause_is_scoped(self):
        failed = dict(status="source_only", slot=3, item="暴风大剑", rejected_slots=[3])
        self.assertTrue(
            checkpoint(self.plan, self.state, 1, feedback=failed)["proceed"]
        )
        for change in (dict(hold=True), dict(slot=2), dict(rejected_slots=[2, 3])):
            self.assertFalse(
                checkpoint(self.plan, self.state, 1, feedback=dict(failed, **change))[
                    "proceed"
                ]
            )

    def test_in_flight_source_does_not_fail(self):
        for t in (0, 100, 200, 300, 400):
            self.assertIsNone(
                self.see(t, "source_only", in_motion=True, action=self.drag)
            )
        self.see(500, "target_preview", action=self.drag)
        obs = self.see(600, "target_preview")
        self.assertEqual(obs["status"], "target_preview")
        self.assertEqual(obs["rejected_slots"], [])

    def test_flicker_waits_for_two_fresh_previews(self):
        self.see(1, "target_preview", action=self.drag)
        self.see(201, "target_preview")
        for t in (450, 700, 950, 1200, 1450):
            self.assertEqual(self.see(t, "target_preview")["status"], "target_preview")
        self.assertEqual(self.see(1550)["status"], "recheck")
        self.assertEqual(self.see(1650, "target_preview")["status"], "recheck")
        self.assertEqual(self.see(1750, "target_preview")["status"], "target_preview")

    def test_transient_overlay_retains_failure_fresh_item_resets(self):
        self.see(0, "source_only", action=self.drag)
        self.see(201, "source_only")
        self.assertIsNone(self.see(301, visible=False))
        self.assertEqual(self.see(401)["rejected_slots"], [2])
        self.assertIsNone(self.see(550, tray=["金制装备拆卸器", "拳套", "暴风大剑"]))
        self.see(700, "source_only", action=self.drag)
        self.assertEqual(self.see(901, "source_only")["attempts"], 1)

    def test_phase_specific_pause_ends_with_combat(self):
        items = ["金制装备拆卸器", "巴德的旅者号角"]
        self.assertEqual(
            self.see(0, action=self.drag, tray=items, phase="combat")["status"],
            "preparation_only",
        )
        self.assertIsNone(self.see(200, tray=items, phase="prepare"))

    def test_return_requires_same_tray_twice(self):
        self.see(0, action=self.drag)
        self.see(150, tray=self.before[:1] + self.before[2:])
        self.assertNotEqual(
            self.see(550, tray=self.before[:2] + ["拳套"])["status"], "returned"
        )
        self.assertEqual(self.see(650)["status"], "recheck")
        self.assertEqual(self.see(750)["status"], "returned")

    def test_tool_returns_do_not_count_as_equips(self):
        items = ["金制装备拆卸器", "装备重铸器"]
        self.see(0, action=self.drag, tray=items)
        self.assertTrue(self.see(1500, tray=items)["hold"])
        for t in (1600, 1650, 1750):
            obs = self.see(t, tray=items + ["石像鬼石板甲"])
        self.assertEqual(obs["status"], "tool_retained_tray_grew")
        self.assertFalse(obs["target_verified"])
        self.assertEqual(obs["added"], ["石像鬼石板甲"])
        self.assertEqual(assess_transition(items, items, items, 1), "unchanged")
        self.assertEqual(
            assess_transition(items, items + ["?"], items + ["?"], 1),
            "tool_retained_tray_grew",
        )
        self.assertEqual(
            assess_transition(["拳套", "?"], ["?"], ["?"], 1),
            "compacted_identity_uncertain",
        )

    def test_cancelled_batch_actions_are_never_counted(self):
        events = [
            dict(
                wall=1,
                kind="batch",
                order=dict(actions=["equip:2:r1c4", "equip:3:r1c4"]),
            ),
            dict(wall=2, kind="error", why="r1c4未定位"),
        ]
        rows = list(operations(events))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["slot"], 2)

    def test_only_new_stable_icon_supports_a_cell(self):
        f = np.zeros((1080, 1920, 3), np.uint8)
        tile = np.random.default_rng(100).integers(0, 256, (36, 36, 3), dtype=np.uint8)
        f[266:302, 13:49] = tile
        after = f.copy()
        x, y = round(401 * 1920 / 852), round(155 * 2.25)
        after[y + 13 : y + 37, x - 39 : x - 15] = cv2.resize(
            tile, (24, 24), interpolation=cv2.INTER_AREA
        )
        with patch(
            "orders.equip_target.detect", return_value=({"r1c4": (401, 155)}, [])
        ):
            pd = icon_presence(f, 1, "r1c4", [after, after.copy()])
            self.assertTrue(pd["supported"])
            self.assertFalse(pd["target_verified"])
            self.assertFalse(
                icon_presence(after, 1, "r1c4", [after, after.copy()])["supported"]
            )
            self.assertFalse(icon_presence(f, 1, "r1c4", [after, f])["supported"])
            self.assertFalse(icon_presence(f, 1, "r1c5", [after, after])["supported"])
