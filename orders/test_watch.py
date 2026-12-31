"""Deterministic tests. Media replay and masked-frame tests live in orders.check_watch."""

import unittest
from collections import Counter
from copy import deepcopy
from importlib.util import find_spec

from .engine import project
from .planner import decide
from .test_orders import example, piece

VISION = bool(find_spec("cv2") and find_spec("numpy"))
if VISION:
    import numpy as np

    from .board_vision import CENTERS, assign_bench, detect, layout, purchase_delta
    from .watch import Cadence, Timeline, VisibleChanges

PREP = dict(round="1-3", phase="prepare")


def opening():
    s = example()["state"]
    s.update(
        level=2,
        xp=0,
        gold=5,
        rolls=0,
        rev=0,
        pieces={"r4c1": piece("佐伊"), "b1": piece("贝蕾亚")},
        items=["装备拆卸器"],
        shop=["伊莉丝", "佐伊", "凯隐", "卡特琳娜", "凯隐"],
        **PREP,
    )
    return s


def observed(s):
    return dict(state={k: v for k, v in s.items() if k not in ("rolls", "rev")}, issues=[])


class OpeningPolicy(unittest.TestCase):
    def test_default_unchanged(self):
        self.assertEqual(decide(opening(), {})["name"], "凯隐")
        self.assertEqual(decide(opening(), {"opening_pairs": True})["name"], "佐伊")

    def test_opening_is_not_a_script(self):
        s = opening()
        s["pieces"] = {"r1c1": piece("纳尔"), "b3": piece("纳尔"), "r4c2": piece("佐伊")}
        s["shop"][3] = "纳尔"
        c = decide(s, {"opening_pairs": True})
        self.assertEqual((c["name"], c["slot"]), ("纳尔", 4))
        self.assertEqual(project(s, c)["pieces"]["r1c1"]["stars"], 2)

    def test_budget_and_unknowns(self):
        s = opening()
        self.assertNotEqual(decide(s, dict(opening_pairs=True, floor=5))["op"], "buy")
        with self.assertRaises(ValueError):
            decide(s, dict(opening_pairs=1))
        self.assertEqual(decide(dict(s, confirmed=False), dict(opening_pairs=True))["op"], "stop")

    def test_outside_opening(self):
        s = example("auto")["state"]
        self.assertEqual(decide(s, {}), decide(s, dict(opening_pairs=True)))


@unittest.skipUnless(VISION, "可选 OpenCV 和 NumPy 未安装")
class AdaptiveWatch(unittest.TestCase):
    def test_cells(self):
        f = np.zeros((480, 852, 3), np.uint8)
        for x, y in CENTERS.values():
            f[y : y + 3, x - 14 : x + 14, 1] = 230
        hits, off = detect(f)
        self.assertEqual(len(hits), 37)
        self.assertEqual(hits, CENTERS)
        self.assertEqual(off, [])

    def test_layout(self):
        for h, w in [(480, 852), (720, 1280), (1080, 1920)]:
            self.assertEqual(layout(np.zeros((h, w, 3), np.uint8)).shape, (480, 852, 3))
        for h, w in [(360, 640), (720, 1200)]:
            with self.assertRaises(ValueError):
                layout(np.zeros((h, w, 3), np.uint8))

    def test_trigger_and_idle(self):
        f = np.zeros((480, 852, 3), np.uint8)
        c = Cadence()
        self.assertTrue(c.inspect(0, f, PREP)[0])
        self.assertFalse(c.inspect(0.51, f, PREP)[0])
        f[420:474, 221:285] = 225
        self.assertTrue(c.inspect(0.7, f, PREP)[0])
        self.assertLess(c.due - 0.7, 0.1)
        self.assertFalse(c.inspect(0.8, f, dict(phase="combat_hint"))[0])
        self.assertGreater(c.due - 0.8, 0.8)
        with self.assertRaises(ValueError):
            c.inspect(0.8, f, PREP)

    def test_multi_debit(self):
        s = opening()
        a = deepcopy(s)
        a["shop"][2:] = ["-"] * 3
        a["gold"] = 2
        self.assertEqual(purchase_delta(s, a), ["凯隐", "卡特琳娜", "凯隐"])
        self.assertIsNone(purchase_delta(s, dict(a, gold=3)))
        a["shop"][2] = "?"
        self.assertIsNone(purchase_delta(s, a))

    def test_unresolved_permutation(self):
        d = dict(
            clear=True, badge=0.93, accepted=False, bench_scores={"凯隐": 0.75, "卡特琳娜": 0.53}
        )
        inventory = Counter(["凯隐", "卡特琳娜"])
        self.assertIsNone(assign_bench({"b3": d, "b5": d}, inventory))
        one = dict(d, bench_scores={"凯隐": 0.8})
        self.assertEqual(
            assign_bench({"b3": one, "b5": d}, inventory), {"b3": "凯隐", "b5": "卡特琳娜"}
        )
        self.assertIsNone(assign_bench({"b3": one, "b5": dict(d, clear=False)}, inventory))
        self.assertIsNone(assign_bench({"b3": one}, inventory))

    def test_same_name_no_instance_id(self):
        d = dict(clear=True, badge=0.99, accepted=False, bench_scores={"凯隐": 0.7})
        self.assertEqual(
            assign_bench({"b1": d, "b5": d}, Counter(["凯隐"] * 2)), {"b1": "凯隐", "b5": "凯隐"}
        )

    def test_two_samples_and_break(self):
        s = opening()
        stream = Timeline()
        stream.push(0, 1, PREP, observed(s))
        stream.push(0.4, 10, PREP, observed(s))
        self.assertFalse(stream.decisions)
        stream.push(0.47, 12, PREP, observed(s))
        self.assertEqual(len(stream.decisions), 1)
        with self.assertRaises(ValueError):
            stream.push(0.50, 12, PREP, observed(s))
        stream.push(0.54, 14, dict(round="1-3", phase="combat_hint"), None)
        stream.push(0.61, 16, PREP, observed(s))
        stream.push(0.68, 18, PREP, observed(s))
        self.assertEqual([x["status"] for x in stream.decisions], ["issue", "blocked"])

    def test_incomplete_frames_do_not_confirm(self):
        s = opening()
        stream = Timeline()
        for i in (1, 2):
            stream.push(i * 0.07, i, PREP, observed(s))
        bought = project(s, stream.decisions[0]["command"])
        stream.push(0.22, 3, PREP, observed(bought))
        stream.push(0.29, 4, PREP, dict(state=None, issues=["遮挡"]))
        stream.push(0.36, 5, PREP, observed(bought))
        self.assertEqual(len(stream.decisions), 1)
        stream.push(0.43, 6, PREP, observed(bought))
        self.assertEqual([r["status"] for r in stream.decisions], ["issue", "confirmed", "issue"])

    def test_cheap_probes_do_not_extend_a_stale_candidate(self):
        stream = Timeline()
        s = opening()
        for i, obs in enumerate((observed(s), None, None, observed(s)), 1):
            stream.push(0.15 * i, i, PREP, obs)
        self.assertFalse(stream.events)
        self.assertFalse(stream.decisions)
        stream.push(0.67, 5, PREP, observed(s))
        self.assertEqual(len(stream.decisions), 1)

    def test_hypothesis_never_dispatches(self):
        stream = Timeline()
        for i in (1, 2):
            stream.push(
                0.07 * i, i, PREP, dict(state=None, issues=["unknown"], tentative={"b1": "凯隐"})
            )
        self.assertEqual(len(stream.hypotheses), 1)
        self.assertFalse(stream.decisions)
        self.assertFalse(stream.events)

    def test_visual_change_does_not_survive_phase_switch(self):
        p = VisibleChanges()
        row = dict(unplaced=[], gold=5, shop=opening()["shop"], details={"r4c1": {}})
        p.push(0, PREP, row)
        p.push(0.1, dict(phase="unknown"), None)
        p.push(0.17, PREP, row)
        self.assertFalse(p.changes)
        p.push(0.24, PREP, row)
        self.assertEqual(len(p.changes), 1)
        self.assertFalse(p.changes[0]["confirmed"])
