"""Offline guide identity, roster truth and integration boundaries."""

from __future__ import annotations
import unittest
from pathlib import Path
from unittest.mock import patch
import kb
from .strategy_refs import advise, enrich, rivals_for
from .econ_comp import plan
from .round_flow import RoundFlow
from .round_hub import RoundHub


def army(names):
    return {
        f"b{i}": {"name": n, "stars": 1, "gear": []} for i, n in enumerate(names, 1)
    }


def sample():
    return dict(
        mode="normal",
        set=19,
        patch="19.2b",
        stage="3-2",
        phase="prepare",
        gold=58,
        health=71,
        xp=2,
        level=5,
        shop=["-"] * 5,
        items=[],
        roster=army(
            [
                "凯隐",
                "内瑟斯",
                "加里奥",
                "卡特琳娜",
                "艾克",
                "卢锡安",
                "烈娜塔·戈拉斯克",
                "佐伊",
            ]
        ),
    )


class TestRefs(unittest.TestCase):
    def test_notes_variant_not_inferred_across_levels(self):
        rid = "notes:jazz-xayah"
        row = kb.query("board", rid, level=8)["results"][0]
        s = dict(sample(), route_id=rid, level=8, roster=army(row["units"]))
        ref = advise(s)
        self.assertEqual(ref["board_id"], row["id"])
        self.assertEqual(ref["url"], row["url"])
        self.assertEqual(ref["positions"]["孙悟空"], "r1c4")
        self.assertNotEqual(advise(dict(s, level=6))["status"], "matched")

    def test_do_not_leak_or_assume_version(self):
        s = sample()
        for bad in (
            dict(mode="trial"),
            dict(set=18),
            dict(patch=None),
            dict(patch="19.3"),
            dict(roster=army(["内瑟斯"] * 5)),
            dict(level=3),
        ):
            self.assertNotEqual(advise(dict(s, **bad))["status"], "matched")
        with patch.object(
            kb, "DB", Path(__file__).with_name("this_file_does_not_exist.sqlite")
        ):
            self.assertEqual(plan(s)["guide"]["status"], "unavailable")
            self.assertFalse(kb.DB.exists())

    def test_same_route_and_unlock_are_observation_dependent(self):
        s = sample()
        g = advise(s)
        self.assertEqual(g["id"], "pivot:classical-jhin")
        self.assertEqual(len(g["shared"]), 4)
        self.assertEqual(g["next_add"], ["锤石"])
        self.assertIn("莎弥拉", g["pending"])
        g["items"].clear()
        new = advise(dict(s, shop=["莎弥拉"] + ["-"] * 4))
        self.assertNotIn("莎弥拉", new["pending"])
        self.assertTrue(new["items"])
        self.assertNotIn("莎弥拉", new["shared"])
        self.assertTrue(plan(s)["policy"]["锤石"]["locked"])

    def test_contested_is_capped_and_expires(self):
        row = dict(id="p3", health=45, age_ms=18000, traits={"古典乐": 5})
        s = dict(
            sample(),
            rivals=[
                row,
                row,
                dict(row, id="p7", health=0),
                dict(row, id="p2", age_ms=90001),
            ],
        )
        self.assertEqual(rivals_for({"古典乐": 4}, s["rivals"]), {"p3": ["古典乐"]})
        self.assertEqual(advise(s)["overlap"], {"p3": ["古典乐"]})
        with RoundFlow() as f:
            f.observe(s)
            f.drain()
            p = f.snapshot()
            self.assertIn("古典乐", f.scout_targets()["target_traits"])
            self.assertEqual(p["reference"]["overlap"], {"p3": ["古典乐"]})
            q = f.observe(
                dict(
                    s,
                    rivals=[dict(row, age_ms=18100)] * 2
                    + [dict(row, id="p7", health=0)],
                )
            )
            self.assertEqual(p["revision"], q["revision"])
            f.observe(dict(s, rivals=[dict(row, age_ms=91000)]))
            f.drain()
            self.assertFalse(f.snapshot()["reference"]["overlap"])
            f.observe(dict(s, own_board=False))
            self.assertFalse(f.snapshot()["queue"])
            self.assertTrue(f.scout_targets()["core"])

    def test_pressure_requires_recent_evidence_and_hp(self):
        s = dict(
            sample(),
            health=24,
            recent_loss=27,
            at_risk_of_repeat_loss=True,
            loss_age_ms=4000,
        )
        self.assertTrue(plan(s)["standings_risk"])
        self.assertFalse(plan(dict(s, loss_age_ms=46000))["standings_risk"])
        self.assertFalse(plan(dict(s, health=60))["standings_risk"])

    def test_handoff_and_switch_require_actual_items(self):
        s = sample()
        s["level"] = 8
        s["route_id"] = "academy:set-19-jazz-pentakill"
        s["roster"] = army(["巴德", "斯维因", "奥拉夫", "加里奥", "吉格斯"])
        self.assertFalse(advise(s)["handoffs"])
        s["roster"]["b5"]["gear"] = ["珠光护手"]
        self.assertIn("凯尔", advise(s)["handoffs"][0]["to"])
        s["route_id"] = "tftez:431026"
        s["roster"] = army(["布隆", "薇恩", "奥拉夫", "纳尔", "扎克", "约里克"])
        self.assertTrue(all(x["retained_gear"] == 0 for x in advise(s)["switch"]))
        s["roster"]["b2"]["gear"] = ["海妖之怒"]
        self.assertEqual(advise(s)["switch"][0]["retained_gear"], 1)

    def test_enrichment_is_bounded_to_valid_choices_and_free_cells(self):
        s = sample()
        g = advise(s)
        a = dict(name="保留", slot=1, score=80, reason="当前")
        b = dict(name=g["augments"][0], slot=2, score=79, reason="相近")
        c = dict(name="待定", slot=3, score=90, review=True, reason="有歧义")

        def test_case(action="choose", state=s):
            r = dict(
                book={"guide": g},
                choice=dict(a, action=action, options=[a, b, c]),
                gear_jobs=[
                    dict(
                        kind="equip",
                        name="无尽之刃",
                        target="烬",
                        priority=65,
                        reason="已核对",
                    )
                ],
                formation=dict(
                    jobs=[dict(kind="move", src="b2", dst="r1c4", name="内瑟斯")],
                    target={"r1c4": {"src": "b2"}},
                ),
            )
            enrich(state, r)
            return r

        out = test_case()
        self.assertEqual(out["choice"]["slot"], 2)
        self.assertEqual(out["gear_jobs"][0]["priority"], 69)
        self.assertEqual(out["formation"]["jobs"][0]["dst"], "r1c2")
        self.assertEqual(
            test_case(state=dict(s, blocked_cells=["r1c2"]))["formation"]["jobs"][0][
                "dst"
            ],
            "r1c4",
        )
        self.assertEqual(test_case("refresh")["choice"]["slot"], 1)
        b["score"] = 60
        self.assertEqual(test_case()["choice"]["slot"], 1)

    def test_old_and_new_entries_and_reset(self):
        s = sample()
        hub = RoundHub()
        self.addCleanup(hub.close)
        first = hub.evaluate(s)
        self.assertEqual(first["reference"]["id"], "pivot:classical-jhin")
        self.assertNotIn("reference", hub.evaluate(dict(s, patch=None)))
        with RoundFlow() as f:
            f.observe(s)
            self.assertTrue(f.drain())
            self.assertEqual(f.snapshot()["reference"], first["reference"])
            f.observe(dict(s, patch=None))
            f.drain()
            self.assertIsNone(f.snapshot()["reference"])
            self.assertFalse(f.scout_targets()["core"])
