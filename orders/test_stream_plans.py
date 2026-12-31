"""Replay and isolated checks for the four pure strategy functions."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from importlib.util import find_spec
import json
from math import dist
import unittest

from .engine import STATE_FIELDS, project
from .stream_actions import compile_action, estimate_ms, simulate
from .stream_plans import PLANNERS, economy, gear, lineup, loot


def unit(name, stars=1, gear=()):
    return {
        "name": name,
        "stars": stars,
        "gear": list(gear) if gear is not None else None,
    }


def situation(**extra):
    default = dict(
        game="TFT",
        set=19,
        mode="Standard19",
        round="2-2",
        phase="prepare",
        confirmed=True,
        ready=True,
        rev=0,
        level=3,
        xp=0,
        locked=False,
        gold=0,
        items=[],
        pieces={},
        shop=["-"] * 5,
        rolls=0,
        offers=[],
        chosen=[],
        remaining_ms=10000,
    )
    return dict(default, **extra)


def trial14():
    known = {
        "b2": "艾克",
        "b3": "纳尔",
        "b4": "妮蔻",
        "b5": "瑟提",
        "b6": "纳尔",
        "b7": "辛德拉",
        "b8": "卡蜜尔",
        "b9": "伊莉丝",
        "r1c3": "伊莉丝",
        "r1c4": "瑟提",
        "r4c4": "辛德拉",
    }
    return situation(
        mode="trial",
        round="1-4",
        count=3,
        blocked=["b1"],
        items=None,
        shop=["内瑟斯", "芸阿娜", "瑟提", "莉莉娅", "瑟提"],
        pieces={k: unit(n, gear=[] if k == "b4" else None) for k, n in known.items()},
        loc=dict.fromkeys(known),
    )


class Plans(unittest.TestCase):
    def runplan(self, fn, s):
        before = deepcopy(s)
        plans = fn(s)
        self.assertEqual(len(plans), 1)
        self.assertEqual(s, before)
        candidate = plans[0]
        self.assertGreater(candidate["priority"], 0)
        self.assertTrue(candidate["reason"])
        self.assertEqual(json.loads(json.dumps(plans)), plans)
        steps = candidate["steps"]
        self.assertLessEqual(sum(estimate_ms(c, s) for c in steps), s["remaining_ms"])
        for action in steps:
            self.assertTrue(compile_action(s, action))
            s = simulate(s, action)
        return steps, s

    def test_trial14_fund_upgrade(self):
        s = trial14()
        steps, after = self.runplan(economy, s)
        self.assertEqual(
            steps,
            [
                {"op": "sell", "src": "b4", "name": "妮蔻", "stars": 1},
                {"op": "buy", "slot": 3, "name": "瑟提"},
            ],
        )
        self.assertEqual(after["gold"], 0)
        self.assertEqual(after["pieces"]["r1c4"], unit("瑟提", 2, None))
        self.assertNotIn("b4", after["pieces"])
        self.assertNotIn("b5", after["pieces"])
        self.assertFalse(economy(after))
        # No sales if a previously unknown coin was credited between planning and execution.
        steps, _ = self.runplan(economy, dict(s, gold=1))
        self.assertEqual([c["op"] for c in steps], ["buy"])

    def test_sale_rejected(self):
        for patch in [
            dict(stars=2),
            dict(gear=None),
            dict(gear=["巨人腰带"]),
            dict(sell_price=0),
            dict(name="纳尔"),
            dict(name="伊莉丝"),
        ]:
            s = trial14()
            s["pieces"]["b4"].update(patch)
            self.assertFalse(economy(s))
        for patch in [
            dict(remaining_ms=950),
            dict(drops=[{"id": "reward"}]),
            dict(count=2),
            dict(goal=dict(floor=1)),
            dict(goal=dict(protect=["妮蔻"])),
        ]:
            self.assertFalse(economy(dict(trial14(), **patch)))

    def test_incomplete_hint_changes_only_matching_planner(self):
        s = trial14()
        s.update(avatar=[500, 500], drops=[dict(id="A", x=750, y=350, kind="blue")])
        s["pieces"]["b4"]["name"] = None
        self.assertTrue(loot(s))
        self.assertFalse(economy(s))
        self.assertFalse(lineup(s))
        self.assertFalse(gear(s))

    def test_interest_and_two_purchases(self):
        s = situation(
            gold=12,
            shop=["瑟提", "伊莉丝", "瑟提", "-", "-"],
            pieces={"r1c4": unit("瑟提"), "b2": unit("伊莉丝")},
        )
        steps, after = self.runplan(economy, s)
        self.assertEqual([a["slot"] for a in steps], [1, 2])
        self.assertEqual(after["gold"], 10)
        self.assertFalse(economy(dict(s, gold=10)))
        self.assertTrue(economy(dict(s, gold=10, goal={"spend_interest": True})))
        self.assertFalse(
            economy(dict(s, gold=10, goal={"floor": 10, "spend_interest": True}))
        )
        self.assertEqual(len(economy(dict(s, remaining_ms=990))[0]["steps"]), 1)
        first = {k: v for k, v in s.items() if k in STATE_FIELDS}
        for action in steps:
            first = project(first, action)
        self.assertEqual(first["pieces"], after["pieces"])

    def test_level_up_requires_budget_and_xp(self):
        s = situation(gold=18, goal={"target_level": 4})
        steps, after = self.runplan(economy, s)
        self.assertEqual(steps, [{"op": "xp"}, {"op": "xp"}])
        self.assertEqual((after["gold"], after["level"], after["xp"]), (10, 4, 2))
        for patch in [
            dict(xp=None),
            dict(xp=6),
            dict(gold=17),
            dict(mode="trial"),
            dict(remaining_ms=650),
        ]:
            self.assertFalse(economy(dict(s, **patch)))

    def test_reroll_requires_explicit_budget(self):
        s = situation(gold=15, goal={"targets": ["伊莉丝"], "max_rolls": 1})
        steps, after = self.runplan(economy, s)
        self.assertEqual(steps, [{"op": "roll"}])
        self.assertFalse(after["ready"])
        for patch in [
            dict(rolls=1),
            dict(locked=True),
            dict(goal={}),
            dict(mode="trial"),
            dict(gold=12),
        ]:
            self.assertFalse(economy(dict(s, **patch)))

    def test_lock_if_explicit(self):
        s = situation(
            shop=["伊莉丝"] + ["-"] * 4,
            goal={"targets": ["伊莉丝"], "lock_targets": True},
        )
        steps, after = self.runplan(economy, s)
        self.assertTrue(after["locked"])
        self.assertFalse(economy(after))

    def test_fill_synergy_and_ignore_blocked(self):
        s = situation(
            level=3,
            blocked=["r1c3"],
            pieces={
                "r1c4": unit("瑟提"),
                "b1": unit("妮蔻"),
                "b2": unit("伊莉丝"),
                "b3": unit("辛德拉"),
            },
        )
        steps, after = self.runplan(lineup, s)
        self.assertEqual(steps[0], dict(op="move", name="伊莉丝", src="b2", dst="r1c5"))
        self.assertEqual(steps[1]["name"], "辛德拉")
        self.assertEqual(steps[1]["dst"], "r4c4")
        self.assertEqual(after["count"], 3)
        self.assertFalse(lineup(after))
        self.assertEqual(len(lineup(dict(s, remaining_ms=1150))[0]["steps"]), 1)

    def test_swap_respects_gear(self):
        s = situation(level=1, pieces={"r1c1": unit("瑟提"), "b2": unit("瑟提", 2)})
        _, after = self.runplan(lineup, s)
        self.assertEqual(after["pieces"]["r1c1"]["stars"], 2)
        s["pieces"]["r1c1"]["gear"] = None
        self.assertFalse(lineup(s))

    def test_synthesis(self):
        s = situation(pieces={"r4c4": unit("辛德拉")}, items=["女神之泪", "无用大棒"])
        steps, after = self.runplan(gear, s)
        self.assertEqual(len(steps), 2)
        self.assertEqual(after["pieces"]["r4c4"]["gear"], ["大天使之杖"])
        self.assertFalse(after["items"])
        for patch in [
            dict(remaining_ms=1100),
            dict(items=None),
            dict(goal={"hold_items": ["女神之泪"]}),
            dict(pieces={"r4c4": unit("辛德拉", gear=None)}),
            dict(drops=[{"id": "X"}]),
        ]:
            self.assertFalse(gear(dict(s, **patch)))

    def test_duplicate_components_and_slot_reservation(self):
        s = situation(pieces={"r4c4": unit("辛德拉")}, items=["女神之泪"])
        self.assertFalse(gear(s))
        s["items"] *= 2
        _, after = self.runplan(gear, s)
        self.assertEqual(after["pieces"]["r4c4"]["gear"], ["蓝霸符"])
        s["pieces"]["r4c4"]["gear"] = ["正义之手", "夜之锋刃"]
        self.assertFalse(gear(s))
        s["pieces"]["r4c4"]["gear"] = ["正义之手", "女神之泪"]
        steps, after = self.runplan(gear, s)
        self.assertEqual(len(steps), 1)
        self.assertIn("蓝霸符", after["pieces"]["r4c4"]["gear"])

    def test_two_trial_orbs(self):
        # Coordinates from saved trial18 and trial29; no assumption of successful pickup.
        for avatar, x, y in [([475, 654], 563, 597), ([514, 562], 535, 719)]:
            s = situation(
                avatar=avatar, drops=[dict(id="blue-1", x=x, y=y, kind="blue")]
            )
            steps, after = self.runplan(loot, s)
            self.assertEqual(steps[0]["targets"], ["blue-1"])
            self.assertTrue(all(dist(p, [x, y]) >= 65 for p in steps[0]["route"]))
            self.assertFalse(after["ready"])
            self.assertIn("gold", after["pending_read"])
            self.assertFalse(loot(dict(s, remaining_ms=200)))

    def test_clustered_coins_share_waypoint(self):
        s = situation(
            avatar=[572, 560],
            drops=[
                dict(id="coin1", x=920, y=422, kind="coin"),
                dict(id="coin2", x=956, y=451, kind="coin"),
            ],
        )
        steps, _ = self.runplan(loot, s)
        self.assertEqual(set(steps[0]["targets"]), {"coin1", "coin2"})
        self.assertEqual(len(steps[0]["route"]), 1)

    @unittest.skipUnless(
        find_spec("cv2") and find_spec("numpy"), "requires local image readers"
    )
    def test_saved_trial_receipts_and_paths(self):
        from .stream_vision import StreamReader
        from .stream_loot import objects
        from .trial_reader import BASE, load

        reader = StreamReader()
        for i in (18, 19, 20, 25, 26, 29):
            frame = load(BASE / f"trial{i:02d}.jpg")
            s = reader.read(frame)
            s["remaining_ms"] = 10000
            s.update(objects(frame, s))
            steps, after = self.runplan(loot, s)
            self.assertEqual(len(steps[0]["targets"]), 2 if i == 20 else 1)
            self.assertIn("drops", after["pending_read"])
        # Confirmed names and empty gear at b4 are seeded by a separate review.
        # The planner only sees the pre-transaction state and no future image.
        s = trial14()
        s.update(reader.read(load(BASE / "live_947326076683.jpg")))
        self.assertEqual(s["detail"]["name"], s["pieces"]["b4"]["name"])
        steps, after = self.runplan(economy, s)
        self.assertEqual([action["op"] for action in steps], ["sell", "buy"])
        observed = reader.read(load(BASE / "trial34.jpg"))
        for k in ("shop", "gold", "count"):
            self.assertEqual(after[k], observed[k])
        self.assertEqual(after["pieces"].keys(), observed["loc"].keys())
        for k in ("name", "stars"):
            self.assertEqual(after["pieces"]["r1c4"][k], observed["detail"][k])

    def test_obstacle_and_rejection(self):
        s = situation(
            avatar=[475, 654],
            drops=[dict(id="coin", x=563, y=597, kind="coin")],
            obstacles=[[637, 549, 100]],
        )
        steps, _ = self.runplan(loot, s)
        self.assertTrue(all(dist(p, [637, 549]) > 100 for p in steps[0]["route"]))
        for patch in [
            dict(avatar=None),
            dict(drops=s["drops"] * 2),
            dict(obstacles=[[637, 549, 2048]]),
            dict(drops=[dict(id="?", x=563, y=597, kind="unknown")]),
        ]:
            self.assertFalse(loot(dict(s, **patch)))

    def test_common_guards_and_parallel_purity(self):
        s = trial14()
        s.update(avatar=[475, 654], drops=[dict(id="coin", x=563, y=597, kind="coin")])
        saved = deepcopy(s)
        with ThreadPoolExecutor(max_workers=4) as workers:
            results = list(workers.map(lambda fn: fn(s), list(PLANNERS.values()) * 10))
        self.assertEqual(results, results[:4] * 10)
        self.assertEqual(s, saved)
        for patch in [
            dict(phase="combat"),
            dict(pending_read=["pieces"]),
            dict(ready=False),
            dict(own_board=False),
            dict(stale=True),
            dict(stop_requested=True),
            dict(off=[[1, 2]]),
            dict(round=None),
            dict(remaining_ms=0),
            dict(selected="b3"),
            dict(offers=["x"]),
        ]:
            for fn in PLANNERS.values():
                self.assertFalse(fn(dict(s, **patch)))


if __name__ == "__main__":
    unittest.main()
