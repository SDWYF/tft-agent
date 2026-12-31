"""Offline regression of per-match state, timer retries and read-only route checks."""

from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase

from .commander_bridge import Advice


class Continuity(TestCase):
    def setUp(self):
        d = TemporaryDirectory(dir=Path(__file__).resolve().parents[1] / "work")
        self.addCleanup(d.cleanup)
        self.folder = Path(d.name)
        self.a = None
        self.reload()
        self.addCleanup(lambda: self.a.close())

    def reload(self, start=123):
        if self.a:
            self.a.close()
        self.a = Advice()
        self.a.bind_run(self.folder, start)

    def frame(self, stage, hp, t, seconds=28, info=None, **kw):
        s = dict(
            mode="normal",
            set=19,
            normal_coordination=True,
            own_board=True,
            stage=stage,
            phase="prepare",
            health=hp,
            level=7,
            gold=80,
            pts=t,
            seconds_left=seconds,
        )
        s.update(kw)
        self.a.observe(s, info or {})
        self.assertIsNone(self.a.last_error)
        return s

    def pair(self, stage, hp, t, seconds=28, **kw):
        self.frame(stage, hp, t, seconds, **kw)
        return self.frame(stage, hp, t + 1, seconds, **kw)

    def test_retry_baseline_reload_pending_and_quota(self):
        self.pair("4-2", 100, 1)
        self.reload()
        self.pair("4-3", 89, 16, None)
        self.assertFalse(self.a.core.triggers.get("4"))
        self.reload()
        req = self.frame("4-3", 89, 23)["commander"]["pending"]
        self.reload()
        self.assertEqual(self.frame("4-3", 89, 29)["commander"]["pending"], req)
        self.assertIn("waiting", self.pair("4-5", 79, 95, None)["commander"])
        self.reload()
        c = self.frame("4-5", 79, 104)["commander"]
        self.assertEqual(c["review"]["kind"], "稳场复核")
        self.assertEqual(c["events"][-1]["id"], req["id"])
        self.reload()
        self.assertNotIn("commander", self.frame("4-5", 79, 111))
        self.pair("4-6", 56, 146)
        self.assertEqual(self.a.core.triggers["4"], ["4-3", "4-5"])

    def test_changed_level_reconfirmed_when_timer_returns(self):
        self.pair("4-2", 100, 1)
        self.pair("4-3", 89, 16)
        self.pair("4-5", 79, 90, None)
        self.assertNotIn("review", self.frame("4-5", 79, 94, level=8)["commander"])
        c = self.frame("4-5", 79, 95, level=8)["commander"]
        self.assertEqual(c["events"][0]["kind"], "重算")
        self.assertEqual(len(self.a.core.history), 3)

    def test_old_run_and_damaged_file(self):
        self.pair("5-1", 80, 2)
        self.pair("5-2", 66, 36)
        previous = self.a.core.game
        self.reload(456)
        self.assertNotEqual(self.a.core.game, previous)
        self.assertIsNone(self.a.core.plan)
        self.assertFalse(self.a.core.history)
        p = self.folder / "commander_state.json"
        self.assertFalse(p.read_bytes().startswith(b"\xef\xbb\xbf"))
        p.write_text("{", encoding="utf-8")
        self.reload()
        self.assertFalse(self.a.core.history)
        self.pair("4-2", 100, 1)
        self.reload()
        self.assertEqual(len(self.a.core.history), 1)

    def test_pause_cancels_even_after_reload(self):
        self.pair("5-1", 80, 2)
        self.pair("5-2", 66, 36)
        self.frame("5-2", 66, 40, commander_paused=True)
        self.reload()
        self.assertIsNone(self.a.core.plan)

    def test_slow_storage_does_not_stall_observer(self):
        wait = Event()
        future = self.a.checkpoint.writer.submit(wait.wait, 2)
        try:
            self.pair("4-2", 100, 1)
            self.pair("4-3", 89, 16)
            self.assertFalse(future.done())
            self.assertTrue(self.a.core.plan)
        finally:
            wait.set()

    def test_warning_compares_carries_instead_of_tank(self):
        guide = dict(
            id="abc", profile=7, carries=["甲", "乙"], chase=["甲", "乙", "丙"]
        )
        roster = {
            str(i): dict(name=n, stars=v, confirmed=True)
            for i, (n, v) in enumerate([("甲", 1), ("乙", 1), ("乙", 1), ("丙", 2)])
        }
        options = dict(
            info=dict(guide=guide),
            route_id="abc",
            roster=roster,
            macro_control=dict(paid=False, floor=50, focus="丙"),
        )
        first = self.frame("4-3", 85, 1, **options)
        self.assertIn("甲1张、乙2张", first["commander"]["route_warning"])
        self.assertNotIn("notice", first["commander"])
        s = self.frame("4-3", 85, 2, commander_level_order=True, **options)
        self.assertIn("升人口", s["commander"]["notice"])
        self.assertNotIn("stabilize", s)
        self.assertFalse(s["macro_control"]["paid"])
        self.assertEqual(s["commander"]["used"], 0)
        self.assertNotIn(
            "commander", self.frame("4-3", 85, 3, conflicts=["乙"], **options)
        )
        roster["0"]["stars"] = roster["1"]["stars"] = 2
        self.assertNotIn("commander", self.frame("4-3", 85, 4, **options))
