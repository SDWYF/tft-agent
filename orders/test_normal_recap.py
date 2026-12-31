"""Offline regression cases. No recordings, desktop, credentials or client needed."""

import unittest
from unittest.mock import Mock
import numpy as np
from .hud_reader import HudReader
from .field_session import roster_delta, GearCheck
from .round_timer import read_seconds, RoundTimer, consensus
from .round_memory import RoundMemory, Pace
from .tempo import purchase_issue, reconcile, schedule
from .round_flow import RoundFlow
from .choice_ahead import prepare


class NormalReview(unittest.TestCase):
    def setUp(self):
        self.s = dict(
            mode="normal",
            stage="3-2",
            phase="prepare",
            level=6,
            xp=0,
            shop=["安妮", "佐伊", "瑟提", "布隆", "悠米"],
            health=45,
            gold=28,
            roster={"r1c4": dict(name="艾克", stars=2, gear=["锁子甲"])},
            items=["无用大棒"],
            clock_required=True,
            seconds_left=20,
            equip_steps=3,
            step_ms=5900,
        )
        self.buy = dict(slot=4, name="布隆", action="buy", cost=3)
        self.proposal = reconcile(self.s, dict(shop=[self.buy]))[0]

    def test_action_time_separate_from_frames(self):
        p = Pace()
        for t in range(0, 24001, 250):
            p.observe(t, has_action=t % 6000 == 0)
        self.assertEqual(p.step_ms(), 6000)
        self.assertEqual(list(p.samples), [6000] * 4)
        p.observe(25000, same_scene=False, has_action=False)
        p.observe(26000)
        p.observe(25500)
        p.observe(48000)
        self.assertEqual(list(p.samples), [6000] * 4)

    def test_countdown_continuity(self):
        timer = RoundTimer()

        def read(stage, x, t, phase="prepare"):
            return timer.observe(stage, phase, x, t)

        self.assertIsNone(read("3-2", 20, 10))
        self.assertEqual(read("3-2", 19, 270), 18)
        self.assertIsNone(read("3-2", 34, 500))
        self.assertIsNone(read("3-3", 33, 750))
        self.assertIsNone(read("3-3", 33, 1800))
        self.assertIsNone(read("3-3", 32, 2000, "unknown"))
        self.assertEqual(read("3-3", 1, 2300), 0)
        self.assertEqual(read("3-3", 0, 2560), 0)
        self.assertIsNone(read("3-3", None, 2600))

    def test_bad_display(self):
        for h, w in [(40, 80), (1080, 1920), (1152, 2048), (1440, 2560)]:
            self.assertIsNone(read_seconds(np.zeros((h, w, 3), np.uint8)))
        self.assertEqual(consensus(0, None), 0)
        self.assertEqual(consensus(None, 30), 30)
        self.assertIsNone(consensus(10, 19))

    def test_fraction_requires_independent_level(self):
        hud = HudReader.__new__(HudReader)
        hud.population_scores = Mock(return_value=(0.78, 0.22, 7, 8, 0.75, 0.78, 0.71))
        frame = np.zeros((1152, 2048, 3), np.uint8)
        self.assertIsNone(hud.preparation_evidence(frame, None))
        self.assertIsNone(hud.preparation_evidence(frame, 7))
        self.assertEqual(hud.preparation_evidence(frame, 8), 7)
        hud.population_scores.return_value = (0.78, 0.22, 7, 8, 0.75, 0.78, 0.32)
        self.assertIsNone(hud.preparation_evidence(frame, 8))
        self.assertIsNone(hud.preparation_evidence(frame, 3))
        self.assertIsNone(hud.preparation_evidence(frame, 4))

    def test_reject_stale_intent(self):
        j = self.proposal
        self.assertIsNone(purchase_issue(self.s, j))
        for change in (
            dict(stage="3-3"),
            dict(gold=27),
            dict(level=7),
            dict(health=0),
            dict(phase="unknown"),
            dict(age_ms=361),
            dict(seconds_left=7),
            dict(seconds_left=None),
            dict(shop=["?"] * 5),
        ):
            self.assertTrue(purchase_issue(dict(self.s, **change), j))
        self.s["shop"][0] = "妮蔻"
        self.assertTrue(purchase_issue(self.s, j))
        self.assertEqual(j["window"]["shop"][0], "安妮")
        self.assertFalse(schedule(self.s, [j]))
        self.assertTrue(purchase_issue(self.s, dict(j, slot=-1)))

    def test_missing_or_short_clock(self):
        for left in (None, 0, 5):
            self.assertFalse(
                reconcile(dict(self.s, seconds_left=left), dict(shop=[self.buy]))
            )
        self.assertEqual(self.proposal["steps"], 1)

    def test_guard_on_receipt(self):
        with RoundFlow(
            jobs={"market": lambda s: dict(shop=[self.buy])}, workers=1
        ) as flow:
            flow.observe(self.s, pts_ms=1)
            self.assertTrue(flow.drain())
            snap = flow.snapshot()
            job = snap["queue"][0]
            for candidate in (
                dict(op="buy", slot=4),
                dict(job, window={}),
                dict(job, op="buy", slot=3),
            ):
                self.assertFalse(flow.expect(candidate, 2, snap["version"]))
            self.assertTrue(flow.expect(job, 3, snap["version"]))

    def test_preserve_version_and_roster(self):
        change = dict(patch="19.1", roster_patch={"b3": "凯南"})
        self.assertEqual(roster_delta(change), {"b3": "凯南"})
        self.assertEqual(change, {"patch": "19.1"})
        legacy = dict(patch={"r1c4": "艾克"})
        self.assertEqual(roster_delta(legacy), {"r1c4": "艾克"})
        self.assertEqual(legacy, {})

    def test_occluded_slots_do_not_reset_age(self):
        memory = RoundMemory()
        memory.update("3-1", ["巨人腰带"], {})
        self.assertFalse(memory.update("3-2", ["?"], {})["item_age_rounds"])
        self.assertEqual(
            memory.update("3-3", ["巨人腰带"], {})["item_age_rounds"], {"1": 2}
        )

    def test_item_check_not_a_receipt(self):
        g = GearCheck()
        f = np.full((1080, 1920, 3), 17, dtype=np.uint8)
        self.assertIn("待核对", g.observe(f, [36, 640, 600, 700], "5-1", 10))
        self.assertIn("源装备", g.observe(f, [], "5-1", 320))
        self.assertIsNone(g.observe(f, [600, 700], "5-1", 400))
        self.assertIsNone(g.observe(f, ["f"], "5-1", 600))
        g.observe(f, [36, 640, 600, 700], "5-1", 1000)
        self.assertIsNone(g.observe(f, [], "5-2", 1100))

    def test_partial_plan_only_on_short_urgent_window(self):
        state = dict(
            self.s,
            items=["锁子甲", "巨人腰带"],
            health=6,
            roster={"r1c4": dict(name="艾克", stars=2, gear=[])},
        )
        job = dict(
            kind="equip",
            slots=[2, 1],
            use=["巨人腰带", "锁子甲"],
            expected_gear=[],
            stars=2,
            target="艾克",
            pos="r1c4",
            name="日炎斗篷",
        )
        first = schedule(state, [job], step_ms=5900)[0]
        self.assertEqual(
            (first["steps"], first["slots"], first["planned_item"]),
            (3, [2], "日炎斗篷"),
        )
        self.assertEqual(job["slots"], [2, 1])
        self.assertFalse(schedule(dict(state, health=65), [job], step_ms=5900))
        self.assertFalse(schedule(dict(state, seconds_left=17), [job], step_ms=5900))
        self.assertEqual(
            schedule(dict(state, seconds_left=39), [job], step_ms=5900)[0]["steps"], 6
        )

    def test_late_fight_finish_over_start(self):
        state = dict(
            self.s,
            items=[
                "装备拆卸器",
                "无用大棒",
                "锁子甲",
                "巨人腰带",
                "负极斗篷",
                "锁子甲",
                "无用大棒",
            ],
            stage="5-2",
            health=6,
            level=8,
            gold=27,
        )
        state["roster"]["r2c2"] = dict(name="芮尔", stars=1, gear=[])
        jobs = prepare(state)["jobs"]
        chosen = schedule(state, jobs, step_ms=5900)[0]
        self.assertEqual(chosen["target"], "艾克")
        self.assertEqual(chosen["expected_gear"], ["锁子甲"])
        self.assertEqual(chosen["steps"], 3)
        self.assertNotIn("planned_item", chosen)
