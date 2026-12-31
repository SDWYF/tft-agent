"""Normal tempo checks. No capture, desktop or execution port."""

from unittest import TestCase
from .macro_plan import StageDirector, style_level, itinerary
from .duplex import DuplexSession
from .test_meta_rank import demo
from .tactic_jobs import market, job_key
from .econ_comp import plan


def state(name="妮蔻", level=5, stage="3-2"):
    return dict(
        mode="normal",
        set=19,
        own_board=True,
        stage=stage,
        phase="prepare",
        health=80,
        rank=4,
        gold=59,
        level=level,
        xp=0,
        items=[],
        roster_verified=True,
        shop=["-"] * 5,
        roster={"r1c1": dict(name=name, stars=2, gear=[])},
        plan=dict(core=[name], reroll=True),
    )


class MacroTests(TestCase):
    def test_style_normalization(self):
        for n in (1, 2, 3):
            self.assertEqual(style_level(f"{n}费追三"), n + 4)
            self.assertEqual(style_level(f"{n + 4}级追三"), n + 4)
        self.assertEqual(style_level("4费速8"), 8)
        self.assertEqual(style_level("速9"), 9)
        for p in (0, 5, 6, 7, 8, 9):
            stages = [r["stage"] for r in itinerary(p)]
            self.assertEqual(stages[0], "1-1")
            self.assertIn("2-2", stages)
            self.assertIn("5-5", stages)

    def test_trial_and_scout_do_not_mutate(self):
        d = StageDirector()
        for patch in (
            dict(mode="trial"),
            dict(own_board=False),
            dict(stale=True),
            dict(health=0),
            dict(set=20),
        ):
            s = dict(state(), **patch)
            self.assertIsNone(d.observe(s, {}))
            self.assertNotIn("macro_control", s)
        self.assertEqual(d.revision, 0)

    def test_opening_before_any_units(self):
        s = dict(state(), stage="1-1", level=1, roster={}, plan={})
        with DuplexSession() as d:
            m = d.intent(s)["macro"]
            self.assertEqual(m["profile"], 0)
            self.assertEqual(m["next"]["stage"], "2-1")
            self.assertFalse(s["macro_control"]["paid"])

    def test_combat_and_revision(self):
        s = state("伊泽瑞尔", 6)
        with DuplexSession() as d:
            a = d.intent(s)["macro"]
            self.assertEqual(a["profile"], 6)
            s.update(seconds_left=5, phase="combat")
            b = d.intent(s)["macro"]
            self.assertEqual(a["revision"], b["revision"])
            old = job_key("market", s)
            s.update(plan=dict(core=["烬"], target_level=8), emblems=["K/DA纹章"])
            c = d.intent(s)["macro"]
            self.assertGreater(c["revision"], b["revision"])
            self.assertNotEqual(old, job_key("market", s))
            self.assertEqual(c["profile"], 8)
            self.assertEqual(c["facts"]["emblems"], s["emblems"])
            self.assertFalse(market(s)["shop"])
            s["stage"] = "2-2"
            self.assertNotIn("macro", d.intent(s))
            self.assertNotIn("macro_control", s)

    def test_slow_roll_holds_and_stops(self):
        for name, lv, stage in (
            ("妮蔻", 5, "3-2"),
            ("伊泽瑞尔", 6, "3-2"),
            ("德莱文", 7, "3-5"),
        ):
            d = StageDirector()
            s = state(name, lv, stage)
            a = d.observe(s, {})
            self.assertEqual(a["profile"], lv)
            book = market(s)["book"]
            self.assertEqual(book["economy"]["tempo"], s["macro_control"])
            self.assertGreater(book["economy"]["refresh_limit"], 0)
            self.assertGreaterEqual(book["economy"]["reserve"], 50)
            s["roster"]["r1c1"]["stars"] = 3
            b = d.observe(s, {})
            self.assertTrue(b["control"]["stop_chase"])
            self.assertFalse(plan(s)["economy"]["roll_targets"])

    def test_fast9_weak_stabilizes_at_eight(self):
        s = state("烬", 8, "4-5")
        s["plan"] = dict(core=["烬"], target_level=9)
        s["roster"]["r1c1"]["stars"] = 1
        d = StageDirector()
        d.observe(s, {})
        self.assertEqual(plan(s)["economy"]["refresh_limit"], 0)
        s.update(health=42, rank=7)
        d.observe(s, {})
        self.assertGreater(plan(s)["economy"]["refresh_limit"], 0)
        self.assertEqual(plan(s)["economy"]["reserve"], 30)
        s.update(health=15, reserve=13)
        d.observe(s, {})
        self.assertGreaterEqual(plan(s)["economy"]["reserve"], 13)

    def test_early_only_at_six_and_shop_blocks(self):
        s = state("妮蔻", 4, "3-1")
        d = StageDirector()
        self.assertFalse(d.observe(s, {})["control"]["paid"])
        s["roster"]["b1"] = dict(s["roster"]["r1c1"])
        self.assertTrue(d.observe(s, {})["control"]["early"])
        self.assertEqual(plan(s)["economy"]["refresh_limit"], 2)
        s["shop"][0] = "?"
        self.assertEqual(plan(s)["economy"]["refresh_limit"], 0)

    def test_streak_and_imperfect_read(self):
        s = state("伊泽瑞尔", 4, "2-5")
        s["streak"] = -3
        d = StageDirector()
        self.assertEqual(d.observe(s, {})["control"]["ceiling"], 0)
        s.update(streak=4, roster_verified=False)
        self.assertEqual(d.observe(s, {})["control"]["ceiling"], 5)
        self.assertNotIn("macro_control", s)

    def test_real_database_and_unverified_patch(self):
        s = dict(demo(), roster_verified=True)
        with DuplexSession() as d:
            m = d.intent(s)["macro"]
            self.assertEqual(m["source"], "已核版阵容")
            self.assertTrue(m["route"])
            s.pop("patch")
            m = d.intent(s)["macro"]
            self.assertEqual(m["source"], "场面运营")
            self.assertIsNone(m["route"])
            self.assertTrue(m["alternatives"])

    def test_unverified_route_needs_independent_support(self):
        s = state("伊泽瑞尔", 6)
        s.pop("plan")
        info = dict(
            carry=dict(name="伊泽瑞尔", matched=["朔极之矛"]),
            meta=dict(status="historical"),
        )
        d = StageDirector()
        self.assertEqual(d.observe(s, info)["profile"], 0)
        s["roster"]["b1"] = dict(s["roster"]["r1c1"])
        s["roster"]["r1c1"]["gear"] = ["朔极之矛"]
        m = d.observe(s, info)
        self.assertEqual(m["profile"], 6)
        self.assertIsNone(m["route"])
        self.assertEqual(m["source"], "来牌与持装")
