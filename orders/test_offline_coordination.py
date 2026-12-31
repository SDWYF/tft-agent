"""Integration tests on fictional boards plus immutable local telemetry."""

from copy import deepcopy
import unittest
import json
from .round_memory import Pace, RoundMemory
from .round_hub import RoundHub
from .field_session import confirmed
from .tempo import schedule, shortlist, OWNERS
from .story_panel import render, render_right


def unit(name, stars=1, gear=()):
    return dict(name=name, stars=stars, gear=list(gear))


class Coordination(unittest.TestCase):
    def setUp(self):
        self.h = RoundHub()
        self.addCleanup(self.h.close)
        self.s = dict(
            mode="normal",
            phase="prepare",
            level=5,
            xp=6,
            stage="3-2",
            health=85,
            gold=42,
            roster={
                f"r1c{i}": unit(n)
                for i, n in enumerate(["安妮", "伊莉丝", "吉格斯", "可酷伯", "佐伊"], 1)
            },
            shop=["安妮", "安妮", "吉格斯", "可酷伯", "妮蔻"],
            items=["巨人腰带", "锁子甲", "女神之泪", "拳套"],
        )

    def test_single_authority(self):
        state = deepcopy(self.s)
        for s in (
            state,
            dict(state, seconds_left=8),
            dict(state, seconds_left=23),
            dict(state, health=11, rank=8, seconds_left=14),
        ):
            a = self.h.evaluate(s)
            self.assertTrue(a["queue"])
            self.assertEqual(a["owner"]["owner"], OWNERS[a["queue"][0]["kind"]])
            self.assertTrue(all(x["requires_recheck"] for x in a["queue"]))
            self.assertEqual(sum(not x["preview"] for x in a["queue"]), 1)
            self.assertLessEqual(
                sum(x["steps"] for x in a["queue"]) * 5.3 + 1.2,
                s.get("seconds_left", 24),
            )
        self.assertEqual(state, self.s)

    def test_cutoff_and_exclusion(self):
        for patch in (
            dict(seconds_left=1),
            dict(own_board=False),
            dict(paused=True),
            dict(pending_changes=True),
            dict(detail_open=True),
            dict(menu=True),
            dict(pending_merge=True),
            dict(dragging=True),
            dict(phase="unknown"),
            dict(health=0),
            dict(age_ms=400),
            dict(phase="result"),
            dict(occluded=True),
        ):
            with self.subTest(patch=patch):
                a = self.h.evaluate(self.s | patch)
                self.assertIsNone(a["owner"])
                self.assertEqual(a["queue"], [])
        for gate in (
            dict(busy=True),
            dict(paused=True),
            dict(owner="other"),
            dict(requests=[dict(owner="other", priority=400)]),
        ):
            a = self.h.evaluate(self.s, gate=gate)
            self.assertIsNone(a["owner"])
            self.assertEqual(a["queue"], [])

    def test_reserve_and_receipt_changes_refresh(self):
        first = self.h.evaluate(self.s)
        first["book"]["routes"][0]["name"] = "过期"
        ready = self.h.evaluate(self.s)
        self.assertTrue(ready["cache_hit"])
        self.assertNotEqual(ready["book"]["routes"][0]["name"], "过期")
        for patch in (
            dict(reserve=40),
            dict(blocked_cells=["b1"]),
            dict(protect=["安妮"]),
            dict(emblems=["法师纹章"]),
            dict(pending_merge=True),
        ):
            a = self.h.evaluate(self.s | patch)
            self.assertFalse(a["cache_hit"])

    def test_unknown_cash_does_not_hide_items(self):
        a = self.h.evaluate(self.s | dict(gold=None))
        self.assertTrue(a["gear_jobs"])
        self.assertIsNone(a["owner"])
        self.assertFalse(a["queue"])

    def test_clock(self):
        self.h.evaluate(self.s, now_ms=900)
        self.assertIn("乱序", self.h.evaluate(self.s, now_ms=899)["hold"])
        self.assertTrue(self.h.evaluate(self.s, now_ms=901)["queue"])

    def test_sell_does_not_outrank_source(self):
        state = self.s | dict(roster={**self.s["roster"], "b1": unit("塔里克")})
        sales = dict(kind="sell", name="卢锡安", stars=1, src="b1", priority=120)
        self.assertFalse(schedule(state, [sales]))
        move = dict(
            kind="move",
            src="b1",
            dst="r1c1",
            stars=1,
            name="塔里克",
            other="安妮",
            priority=90,
        )
        proposal = dict(formation=dict(jobs=[move, dict(sales, name="安妮")]))
        self.assertEqual([x["kind"] for x in shortlist(state, proposal)], ["move"])

    def test_reserve_time_for_cross_row_replacement(self):
        state = self.s | dict(roster={**self.s["roster"], "b1": unit("烈娜塔")})
        swap = dict(
            kind="move",
            src="b1",
            dst="r1c1",
            stars=1,
            name="烈娜塔",
            other="安妮",
            priority=90,
        )
        back = dict(swap, src="r1c1", dst="r4c2", other=None)
        plan = dict(formation=dict(target={"r4c2": {"src": "b1"}}, jobs=[swap, back]))
        self.assertFalse(shortlist(dict(state, seconds_left=15), plan))
        q = shortlist(dict(state, seconds_left=24), plan)
        self.assertEqual([(x["steps"], x["reserve_dst"]) for x in q], [(4, "r4c2")])
        self.assertNotIn("reserve_dst", swap)

    def test_full_bench_and_unknown_gear(self):
        units = [
            "凯隐",
            "塔里克",
            "霞",
            "卢锡安",
            "卡尔萨斯",
            "烬",
            "纳尔",
            "蕾欧娜",
            "布隆",
        ]
        bench = {f"b{i}": unit(n) for i, n in enumerate(units, 1)}
        s = self.s | dict(roster=self.s["roster"] | bench)
        j = dict(kind="sell", stars=1, name="纳尔", src="b7")
        self.assertEqual(schedule(s, [j, dict(kind="roll")])[0]["kind"], "sell")
        self.assertFalse(schedule(s | dict(protect=["纳尔"]), [j]))
        bench["b7"]["gear"] = None
        self.assertFalse(schedule(s, [j]))
        self.assertIsNone(confirmed({"b1": "塔里克"})["b1"]["gear"])

    def test_gear_requires_all_steps_and_actual_tray(self):
        j = dict(
            kind="equip",
            name="振奋盔甲",
            stars=1,
            pos="r1c1",
            target="安妮",
            slots=[3, 1],
            use=["女神之泪", "巨人腰带"],
            expected_gear=[],
        )
        self.assertEqual(schedule(self.s, [j])[0]["steps"], 4)
        self.assertEqual(schedule(self.s | dict(seconds_left=13), [j]), [])
        self.assertFalse(
            schedule(self.s | dict(items=["锁子甲", "巨人腰带", "女神之泪"]), [j])
        )
        self.assertFalse(schedule(self.s | dict(failed_gear={"r1c1": 2}), [j]))
        self.assertEqual(
            len(
                schedule(self.s, [j, dict(j, pos="r1c2", target="伊莉丝")], step_ms=800)
            ),
            1,
        )

    def test_choice_and_carousel(self):
        s = self.s | dict(
            phase="choice",
            offers=["珠光莲花", "假人祭品", "浓缩咖啡"],
            can_refresh=[True] * 3,
        )
        a = self.h.evaluate(s)
        self.assertEqual(a["owner"]["owner"], "choice")
        self.assertFalse(self.h.evaluate(s | dict(seconds_left=0.4))["owner"])
        carousel = dict(
            avatar=[400, 380],
            center=[400, 200],
            released=True,
            candidates=[dict(id="a", name="安妮", item="女神之泪", x=410, y=250)],
        )
        draft = self.s | dict(stage="3-4", phase="carousel", carousel=carousel, rank=6)
        for gate in (dict(busy=True), dict(owner="gear"), dict(paused=True)):
            held = self.h.evaluate(draft, gate=gate)
            self.assertFalse(held["owner"])
            self.assertFalse(held.get("carousel", {}).get("input_request"))
        self.assertEqual(self.h.evaluate(draft)["owner"]["owner"], "carousel")

    def test_loot_held_does_not_count_as_movement(self):
        seed = dict(
            self.s,
            mode="trial",
            phase="prepare",
            button=True,
            avatar=[780, 410],
            drops=[dict(kind="blue", x=980, y=410)],
            waypoints=[[1336, 410], [660, 410]],
            seconds_left=1,
        )
        q = self.h.evaluate(seed, now_ms=100)
        self.assertFalse(q["owner"])
        self.assertIsNone(q["loot"]["input_request"])
        n = self.h.evaluate(
            dict(seed, shop=["-"] * 5, items=[], seconds_left=7), now_ms=200
        )
        self.assertEqual(n["loot"]["reason"], "fresh")
        self.assertEqual(n["owner"]["owner"], "loot")

    def test_named_augment_and_right_panel(self):
        aug = [dict(name="值得等待 II", target="内瑟斯"), "古典乐之环", "珠光莲花 II"]
        a = self.h.evaluate(dict(self.s, rank=3, active_augments=aug))
        self.assertIn("古典乐之环", a["panel"]["perks"])
        self.assertTrue(a["panel"]["watch"])
        for f in (render, render_right):
            self.assertEqual(f(a["panel"]).size, (606, 246))
        self.assertEqual(json.loads(json.dumps(a, ensure_ascii=False)), a)


class FeedbackTests(unittest.TestCase):
    def test_retry_requires_independent_same_target_observations(self):
        m = RoundMemory()
        p = {"r1c1": unit("安妮")}
        tray = ["锁子甲", "无用大棒"]
        rec = dict(
            id="a",
            kind="equip",
            stage="3-2",
            pos="r1c1",
            name="安妮",
            tray=tray,
            outcome="unchanged",
        )
        for entry in (rec, rec, dict(rec, id="b", name="纳尔")):
            self.assertEqual(
                m.update("3-2", tray, p, receipt=entry)["failed_gear"], {"r1c1": 1}
            )
        self.assertEqual(
            m.update("3-2", tray, p, receipt=dict(rec, id="c"))["failed_gear"],
            {"r1c1": 2},
        )
        self.assertFalse(m.update("3-2", tray, {"r1c1": unit("纳尔")})["failed_gear"])
        self.assertFalse(m.update("3-3", tray, p, receipt=rec)["failed_gear"])

    def test_component_age_moves_with_tray(self):
        m = RoundMemory()
        m.update("2-5", ["装备重铸器", "巨人腰带"], {})
        r = m.update("2-6", ["巨人腰带", "巨人腰带", "无用大棒"], {})
        self.assertEqual(r["item_age_rounds"], {"1": 1, "2": 0, "3": 0})
        m.update("2-6", [], {}, visible=False)
        r = m.update("2-7", ["无用大棒", "巨人腰带"], {})
        self.assertEqual(r["item_age_rounds"], {"1": 1, "2": 1})

    def test_pace_excludes_waits(self):
        p = Pace()
        for t in (0, 4500, 9000, 13500, 18000, 88000):
            p.observe(t)
        self.assertEqual(p.step_ms(), 4500)
        self.assertEqual(p.observe(89100, has_action=False), 4500)
