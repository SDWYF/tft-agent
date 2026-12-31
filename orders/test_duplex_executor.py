"""Isolated observations and in-memory ports only."""

from copy import deepcopy
from threading import Event
from unittest import TestCase

from .duplex_executor import DuplexExecutor, ReplayPort
from .equip_motion import compile_motion
from .fast_dispatch import FastDispatch
from .tempo import OWNERS, purchase_window


class DuplexTests(TestCase):
    def setUp(self):
        self.s = dict(
            mode="normal",
            stage="3-2",
            phase="prepare",
            own_board=True,
            level=6,
            gold=20,
            health=60,
            xp=32,
            step_ms=400,
            seconds_left=25,
            shop=["安妮", "凯南", "艾克", "妮蔻", "塔里克"],
            roster={"r1c4": dict(name="艾克", stars=2, gear=["锁子甲"])},
            roster_verified=True,
            items=["无用大棒"],
            target_points={"r1c4": [840, 430]},
        )
        self.buy = dict(kind="buy", name="安妮", slot=1, cost=2, steps=1)
        self.buy["window"] = purchase_window(self.s, self.buy)
        self.done = dict(self.s, gold=18, shop=["-", *self.s["shop"][1:]])
        self.equip = dict(
            kind="equip",
            pos="r1c4",
            target="艾克",
            stars=2,
            expected_gear=["锁子甲"],
            slots=[1],
            use=["无用大棒"],
            name="冕卫",
        )
        self.d = FastDispatch()
        self.start()

    def start(self, port=None, **options):
        self.x = DuplexExecutor(self.d, port, **options)
        self.addCleanup(self.x.close)

    def packet(self, t, state, job=None):
        disp = dict(queue=[])
        if job:
            disp.update(queue=[job], owner=dict(owner=OWNERS[job["kind"]]))
            if job["kind"] == "equip":
                disp["motion"] = compile_motion(state, job)
        return self.d.observe(state, disp, now_ms=t)

    def push(self, t, state=None, job=None, **kw):
        s = state or self.s
        return self.x.observe(s, self.packet(t, s, job), now_ms=t, **kw)

    def test_replay_target_needs_visible_debit_and_two_reads(self):
        self.start(
            ReplayPort(
                expected=[dict(kind="buy", slot=1, name="安妮", not_before_ms=50)]
            )
        )
        self.assertFalse(self.push(0, job=self.buy)["events"])
        self.assertEqual(
            self.push(100, job=self.buy)["counts"], {"accepted": 1, "sent": 1}
        )
        self.assertEqual(self.push(130, job=self.buy)["status"], "waiting")
        self.assertEqual(self.push(150, dict(self.done, gold=20))["status"], "waiting")
        self.assertEqual(self.push(200, self.done)["status"], "waiting")
        res = self.push(350, self.done)
        self.assertEqual(res["events"][0]["scope"], "shop_gold")
        self.assertFalse(res["events"][0]["target_verified"])
        self.assertEqual(res["counts"]["confirmed"], 1)
        self.assertEqual(len(self.x.port.records), 1)
        self.assertFalse(self.push(500, self.done)["events"])

    def test_stale_tampered_late_duplicate(self):
        p = self.packet(30, self.s, self.buy)
        q = deepcopy(p)
        q["head"]["cost"] = 0
        self.assertEqual(self.x.observe(self.s, q, now_ms=31)["status"], "blocked")
        self.assertFalse(self.x.observe(self.done, p, now_ms=32)["events"])
        p = self.packet(33, self.s, self.buy)
        self.assertEqual(self.x.observe(self.done, p, now_ms=34)["status"], "blocked")
        p = self.packet(36, self.s, self.buy)
        self.assertEqual(self.x.observe(self.s, p, now_ms=397)["status"], "blocked")
        self.assertFalse(self.x.port.records)

    def test_unstable_obscured_and_changed_shop(self):
        self.push(0, job=self.buy)
        self.push(100, self.done)
        self.push(120, dict(self.s, occluded=True))
        self.assertEqual(self.push(200, self.done)["status"], "waiting")
        wrong = dict(self.done, shop=["安妮", "-", *self.s["shop"][2:]])
        self.push(320, wrong)
        self.assertEqual(self.push(420, wrong)["status"], "mismatch")

    def test_round_change_and_stopped(self):
        self.push(0, job=self.buy)
        self.assertEqual(
            self.push(100, dict(self.done, stage="3-3"))["status"], "cancelled"
        )
        self.push(200, job=dict(kind="roll", cost=2))
        r = self.push(250, gate=dict(paused=True))
        self.assertEqual(r["counts"]["paused"], 1)
        self.assertFalse(r["pending"])

    def test_unknown_board_and_timeout(self):
        for ms, s in enumerate(
            (
                dict(self.s, own_board=None),
                dict(self.s, focused=False),
                dict(self.s, bench_clear_slots=0),
                dict(self.s, blocked=["buy"]),
            )
        ):
            self.push(ms, s, self.buy)
        self.assertFalse(self.x.port.records)
        self.push(100, job=self.buy)
        self.assertEqual(self.push(4600)["status"], "timeout")
        self.assertFalse(self.push(4700, job=self.buy)["pending"])

    def test_equip_only_tray_does_not_imply_recipient(self):
        self.push(0, job=self.equip)
        self.push(100, dict(self.s, items=[]))
        r = self.push(280, dict(self.s, items=[]))
        self.assertTrue(r["pending"][0]["tray_seen"])
        self.assertFalse(r["events"][0]["target_verified"])
        after = dict(
            self.s, items=[], roster={"r1c4": dict(name="艾克", stars=2, gear=["冕卫"])}
        )
        self.push(600, after)
        r = self.push(780, after)
        self.assertEqual(r["status"], "confirmed")
        self.assertTrue(r["events"][0]["target_verified"])

    def test_source_rejected_and_other_target(self):
        self.push(0, job=self.equip)
        cue = dict(slot=1, item="无用大棒", status="source_only")
        self.push(100, equip_feedback=cue)
        self.assertEqual(self.push(210, equip_feedback=cue)["status"], "mismatch")

    def test_wrong_equipment_holder(self):
        self.push(0, job=self.equip)
        after = dict(
            self.s, items=[], roster={"r1c4": dict(name="芮尔", stars=2, gear=["冕卫"])}
        )
        self.push(100, after)
        self.assertEqual(self.push(210, after)["status"], "mismatch")

    def test_reject_unverified_motion(self):
        for i, extra in enumerate(
            (dict(target_points={}), dict(roster_verified=False))
        ):
            self.assertEqual(
                self.push(i, dict(self.s, **extra), self.equip)["status"], "blocked"
            )

    def test_roll_and_level(self):
        self.push(0, job=dict(kind="roll", cost=2))
        changed = dict(self.s, shop=list(reversed(self.s["shop"])), gold=18)
        self.push(100, changed)
        self.assertEqual(self.push(250, changed)["status"], "confirmed")
        self.push(400, changed, dict(kind="level", cost=4, deploy="凯南"))
        after = dict(changed, level=7, xp=0, gold=14)
        self.push(500, after)
        self.assertEqual(self.push(600, after)["status"], "confirmed")

    def test_move_and_sale(self):
        p = dict(name="芮尔", stars=1, gear=[])
        s = dict(self.s, roster=dict(self.s["roster"], b1=p))
        self.push(0, s, dict(kind="move", name="芮尔", stars=1, src="b1", dst="b2"))
        moved = dict(s, roster=dict(self.s["roster"], b2=p))
        self.push(150, moved)
        self.assertEqual(self.push(280, moved)["status"], "confirmed")
        self.push(300, moved, dict(kind="sell", src="b2", name="芮尔", stars=1))
        sold = dict(self.s, gold=25)
        self.push(400, sold)
        self.assertEqual(self.push(510, sold)["status"], "confirmed")

    def test_walking_releases_pointer_but_no_unverified_pickup(self):
        walking = dict(
            self.s, drops=[dict(kind="blue", x=1120, y=540)], geometry_verified=True
        )
        self.push(0, walking, dict(kind="loot", point=[1300, 480]))
        r = self.push(100, walking, self.buy)
        self.assertEqual([q["kind"] for q in r["pending"]], ["loot", "buy"])
        self.push(200, dict(self.done, drops=[]))
        r = self.push(300, dict(self.done, drops=[]))
        self.assertEqual(r["events"][0]["kind"], "buy")
        self.assertEqual(len(r["pending"]), 1)
        after = dict(self.done, drops=[], drops_verified=True)
        self.push(400, after)
        r = self.push(500, after)
        self.assertEqual(r["events"][0]["scope"], "drops_disappeared")
        self.assertEqual(r["counts"]["confirmed"], 2)

    def test_slow_sender_cannot_block_observation_or_double_send(self):
        entered, release, returned = Event(), Event(), Event()
        checks = []

        class Port:
            def send(_, packet, guard):
                checks.append(guard())
                entered.set()
                release.wait(2)
                checks.append(guard())
                returned.set()
                return checks[-1]

        self.start(Port(), clock=lambda: self.x._ms)
        try:
            self.push(0, job=self.buy)
            self.assertTrue(entered.wait(1))
            r = self.push(150, job=dict(kind="roll", cost=2))
            self.assertTrue(r["busy"])
            self.assertEqual(r["counts"], {"accepted": 1})
            self.assertEqual(self.push(170, gate={"paused": True})["status"], "paused")
        finally:
            release.set()
        self.assertTrue(returned.wait(1))
        self.assertEqual(checks, [True, False])

    def test_conflicting_roll_fences_subsequent_spending(self):
        roll = dict(kind="roll", cost=2)
        self.push(0, job=roll)
        wrong = dict(self.s, gold=16)
        self.push(100, wrong, roll)
        r = self.push(200, wrong, roll)
        self.assertEqual(r["status"], "mismatch")
        self.assertEqual(r["counts"]["accepted"], 1)
        self.assertTrue(r["market_recheck"])
        self.assertFalse(self.push(300, wrong, roll)["pending"])
        changed = dict(wrong, gold=17)
        self.assertFalse(self.push(400, changed, roll)["pending"])
        self.assertFalse(self.push(500, dict(changed, occluded=True))["pending"])
        self.assertFalse(self.push(600, changed, roll)["pending"])
        r = self.push(700, changed, roll)
        self.assertEqual(r["counts"]["accepted"], 2)
        self.assertFalse(r["market_recheck"])

    def test_timeout_requires_two_clean_reads(self):
        roll = dict(kind="roll", cost=2)
        self.push(0, job=self.buy)
        r = self.push(4500, job=roll)
        self.assertEqual(r["status"], "timeout")
        self.assertTrue(r["market_recheck"])
        p = self.packet(4600, self.s, roll)
        self.assertFalse(self.x.observe(self.s, p, now_ms=4600)["pending"])
        self.assertFalse(self.x.observe(self.s, p, now_ms=4650)["pending"])
        self.assertFalse(self.push(5500, job=roll)["pending"])
        self.assertEqual(self.push(5600, job=roll)["counts"]["accepted"], 2)

    def test_consumed_head_does_not_cancel_active_drag(self):
        entered, updated, ready, changed, done = [Event() for _ in range(5)]
        checks = []

        class Port:
            def send(_, packet, guard):
                checks.append(guard(0))
                entered.set()
                updated.wait(2)
                checks.append(guard(3))
                ready.set()
                changed.wait(2)
                checks.append(guard(5))
                done.set()
                return False

        self.start(Port(), clock=lambda: self.x._ms)
        try:
            self.push(0, job=self.equip)
            self.assertTrue(entered.wait(1))
            r = self.push(240)
            self.assertTrue(r["motion_active"])
            self.assertIsNone(self.d.snapshot(now_ms=240)["head"])
            self.push(410)
            updated.set()
            self.assertTrue(ready.wait(1))
            self.push(500, dict(self.s, target_points={"r1c4": [970, 430]}))
        finally:
            updated.set()
            changed.set()
        self.assertTrue(done.wait(1))
        self.assertEqual(checks, [True, True, False])

    def test_refresh_and_actual_choice(self):
        choice = dict(
            self.s,
            phase="choice",
            offers=["甲", "乙", "丙"],
            active_augments=[],
            can_refresh=[True, True, True],
        )
        self.push(0, choice, dict(kind="refresh", slot=2))
        changed = dict(choice, offers=["甲", "丁", "丙"])
        self.push(100, changed)
        self.assertEqual(self.push(200, changed)["events"][0]["scope"], "offer_changed")
        self.push(300, changed, dict(kind="choose", slot=2))
        self.push(400, self.s)
        self.assertEqual(self.push(500, self.s)["status"], "waiting")
        got = dict(self.s, active_augments=["丁"])
        self.push(600, got)
        self.assertEqual(self.push(700, got)["events"][0]["scope"], "active_augments")

    def test_carousel_does_not_invent_reward(self):
        s = dict(self.s, own_board=False, phase="carousel", carousel={"released": True})
        self.push(0, s, dict(kind="carousel", point=[805, 400]))
        got = dict(s, carousel={"picked": True})
        self.push(100, got)
        r = self.push(200, got)
        self.assertEqual(r["events"][0]["scope"], "picked_flag_only")
        self.assertFalse(r["events"][0]["target_verified"])

    def test_scout_requires_away_and_home(self):
        s = dict(self.s, phase="combat", allow_scout=True, rank=3)
        self.push(0, s, dict(kind="scout"))
        self.push(100, s)
        self.assertEqual(self.push(200, s)["status"], "waiting")
        away = dict(s, own_board=False, scout_rank=6)
        self.push(300, away)
        self.push(400, away)
        self.push(500, s)
        self.assertEqual(self.push(600, s)["events"][0]["scope"], "scout_returned")
