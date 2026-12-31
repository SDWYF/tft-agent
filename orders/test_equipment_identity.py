"""Offline snapshots only. No capture, network, or client actions."""

from copy import deepcopy
import unittest

from .choice_ahead import prepare
from .review_knowledge import equipment_needs


CARRY = "金克丝"
BLADE = "鬼索的狂暴之刃"
BOW = "反曲之弓"
ROD = "无用大棒"


def unit(stars, *gear, uid=None):
    return dict(name=CARRY, stars=stars, gear=list(gear), unit_id=uid)


def review(roster, goals=None, items=()):
    state = dict(roster=roster, items=list(items))
    before = deepcopy(state)
    report = equipment_needs(
        state, dict(warnings=[]), goals or {CARRY: [BLADE]}, [CARRY]
    )
    assert state == before
    return report


class EquipmentIdentityTests(unittest.TestCase):
    def test_star_priority_and_transfer_sources(self):
        result = review(
            {
                "r4c1": unit(1, BLADE, uid="low"),
                "r4c2": unit(2, uid="main"),
                "b1": unit(3, BLADE, uid="bench"),
            }
        )
        self.assertNotIn(CARRY, result["held"])
        self.assertEqual(result["primary"][CARRY]["missing"], [BLADE])
        (row,) = result["targets"]
        self.assertEqual((row["pos"], row["unit_id"]), ("r4c2", "main"))
        self.assertFalse(row["ready"])
        self.assertEqual(
            {
                (v["src"], v["src_unit_id"], v["src_zone"])
                for v in result["transfer_candidates"]
            },
            {("r4c1", "low", "board"), ("b1", "bench", "bench")},
        )
        self.assertTrue(
            all(v["requires_recheck"] for v in result["transfer_candidates"])
        )

    def test_same_star_swap_and_move(self):
        a, b = unit(2, BLADE, uid="A"), unit(2, "死亡之刃", uid="B")
        goals = {CARRY: [BLADE, "死亡之刃"]}
        for left, right in (("r4c1", "r4c2"), ("r4c2", "r4c1"), ("r3c7", "r4c1")):
            for roster in ({left: a, right: b}, {right: b, left: a}):
                result = review(roster, goals)
                self.assertEqual(result["held"][CARRY], {BLADE: 1})
                (row,) = result["targets"]
                self.assertEqual(
                    (row["pos"], row["unit_id"], row["name"]), (left, "A", "死亡之刃")
                )
                self.assertEqual(result["transfer_candidates"][0]["src"], right)

    def test_equal_star_best_matching_gear_then_position_fallback(self):
        result = review({"r4c1": unit(2), "r4c2": unit(2, BLADE), "b1": unit(3)})
        hero = result["primary"][CARRY]
        self.assertEqual(
            (hero["pos"], hero["unit_id"], hero["identity"]), ("r4c2", None, "position")
        )
        self.assertEqual(result["targets"], [])
        self.assertEqual(result["holders"]["b1"]["zone"], "bench")
        self.assertEqual(
            review({"r4c3": unit(2), "r4c1": unit(2)})["primary"][CARRY]["pos"], "r4c1"
        )

    def test_unknown_gear_cannot_be_spent_or_counted_as_empty(self):
        for bad in (None, ["?"], [BLADE, "?"]):
            result = review(
                {"r4c1": dict(unit(2), gear=bad), "b2": unit(1, BLADE)},
                items=[BOW, ROD],
            )
            self.assertTrue(result["unknown"])
            self.assertIsNone(result["primary"][CARRY]["missing"])
            self.assertEqual(result["targets"], [])
            self.assertEqual(result["transfer_candidates"], [])
            self.assertCountEqual(result["available_parts"], [BOW, ROD])

    def test_unverified_and_duplicate_ids(self):
        result = review({"r4c1": dict(unit(2), confirmed=False)}, items=[BOW, ROD])
        self.assertTrue(result["unknown"])
        self.assertFalse(result["targets"])
        self.assertCountEqual(result["available_parts"], [BOW, ROD])
        result = review(
            {"r4c1": unit(2, uid=0), "b2": dict(unit(1, BLADE), confirmed=False)}
        )
        self.assertTrue(result["unknown"])
        self.assertEqual(result["targets"][0]["unit_id"], 0)
        self.assertEqual(result["transfer_candidates"], [])
        result = review({"r4c1": unit(2, BLADE, uid=3), "b2": unit(1, BLADE, uid=3)})
        self.assertTrue(result["unknown"])
        self.assertNotIn(CARRY, result["held"])
        self.assertIsNone(result["primary"][CARRY]["missing"])

    def test_bench_only_is_a_future_goal(self):
        result = review({"b1": unit(2, BLADE)})
        self.assertNotIn(CARRY, result["primary"])
        self.assertEqual(result["targets"][0]["identity"], "future")
        self.assertIsNone(result["targets"][0]["pos"])
        self.assertFalse(result["transfer_candidates"])

    def test_finished_item_and_components_used_once(self):
        goals = {CARRY: [BLADE, BLADE], "凯尔": [BLADE, BLADE]}
        roster = {"r4c1": unit(2, BOW), "r4c2": unit(1, BOW), "b2": unit(2, BOW)}
        result = review(roster, goals, [BLADE, ROD, ROD, ROD])
        self.assertEqual(len(result["targets"]), 3)
        (ready,) = [row for row in result["targets"] if row["ready"]]
        self.assertEqual(
            (ready["pos"], ready["use_held"], ready["use"]), ("r4c1", [BOW], [ROD])
        )
        self.assertEqual(result["available_parts"], [ROD, ROD])
        result = review(roster, goals, [ROD, ROD])
        self.assertEqual(sum(row["ready"] for row in result["targets"]), 1)
        self.assertEqual(result["available_parts"], [ROD])

    def test_choice_bonus_ignores_other_copies(self):
        s = dict(
            mode="normal",
            level=6,
            gold=30,
            items=[],
            roster={"r4c2": unit(2), "r4c1": unit(1, BLADE), "b1": unit(3, BLADE)},
        )
        before = prepare(s)["items"][BLADE]
        after = prepare(dict(s, item_goals={CARRY: [BLADE]}))["items"][BLADE]
        self.assertEqual(after["pos"], "r4c2")
        self.assertEqual(after["score"], before["score"] + 14)
        s["roster"] = {"r4c2": unit(2, BLADE), "r4c1": unit(1)}
        next_pick = prepare(dict(s, item_goals={CARRY: [BLADE]}))["items"][BLADE]
        self.assertNotIn("已定阵容优先", next_pick["reason"])
