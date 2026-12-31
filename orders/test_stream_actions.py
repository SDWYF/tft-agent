"""No game, window or network calls. Action expectations come from disk and local scenarios."""

from copy import deepcopy
import json
from pathlib import Path
import unittest

from .engine import run as legacy
from .stream_actions import compile_action, simulate, estimate_ms

HERE = Path(__file__).resolve().parent
LOG = HERE.parent / "work" / "trial_actions.jsonl"
BUY = dict(op="buy", slot=4, name="古拉加斯")
MOVE = dict(op="move", src="b1", dst="r1c4", name="纳尔")
SELL = dict(op="sell", src="b1", name="纳尔", stars=1)


def scenario(name="search"):
    return json.loads((HERE / "examples" / f"{name}.json").read_text(encoding="utf-8"))


class TestStreamActions(unittest.TestCase):
    def setUp(self):
        self.s = scenario()["state"]

    def project(self, s, c):
        initial = deepcopy((s, c))
        program = compile_action(s, c)
        json.dumps(program, ensure_ascii=False, allow_nan=False)
        self.assertEqual((program[0]["op"], program[-1]["op"]), ("check", "readback"))
        self.assertGreater(estimate_ms(c, s), 0)
        out = simulate(s, c)
        self.assertGreater(out["rev"], s.get("rev", 0))
        self.assertEqual(initial, (s, c))
        return out

    def deny(self, s, c):
        source = deepcopy((s, c))
        for fn in (compile_action, simulate):
            with self.assertRaises(ValueError):
                fn(s, c)
            self.assertEqual(source, (s, c))

    @unittest.skipUnless(LOG.is_file(), "本机试炼操作记录未保留")
    def test_saved_sale_merge_receipts(self):
        ids = [947326076683, 947326101982, 947326103085, 947326110230]
        rows = {
            r["file"]: r
            for r in map(json.loads, LOG.read_text(encoding="utf-8").splitlines())
        }
        before, sold, bought, detail = [rows[f"live_{i}.jpg"]["state"] for i in ids]
        names = {
            "r1c3": "伊莉丝",
            "r1c4": "瑟提",
            "r4c4": "辛德拉",
            "b2": "艾克",
            "b3": "纳尔",
            "b4": "妮蔻",
            "b5": "瑟提",
            "b6": "纳尔",
            "b7": "辛德拉",
            "b8": "卡蜜尔",
            "b9": "伊莉丝",
        }
        pieces = {
            k: dict(name=v, stars=1, gear=[] if k == "b4" else None)
            for k, v in names.items()
        }
        state = dict(
            before,
            phase="prepare",
            mode="trial",
            blocked=["b1"],
            items=None,
            xp=None,
            pieces=pieces,
        )
        self.deny(state, dict(op="buy", name="瑟提", slot=3))
        for action, recorded in [
            (dict(op="sell", src="b4", name="妮蔻", stars=1), sold),
            (dict(op="buy", name="瑟提", slot=3), bought),
        ]:
            state = self.project(state, action)
            for k in ("round", "level", "gold", "count", "shop"):
                self.assertEqual(state[k], recorded[k])
            self.assertEqual(state["loc"].keys(), recorded["loc"].keys())
            self.assertEqual(state["pieces"].keys(), recorded["loc"].keys())
        self.assertEqual(
            state["pieces"]["r1c4"],
            dict(name=detail["detail"]["name"], stars=2, gear=None),
        )
        self.deny(state, dict(op="buy", name="瑟提", slot=3))

    def test_compare_existing_search(self):
        src = scenario()
        state = dict(src["state"], next_shops=src["shops"], goal=src["goal"])
        for c in src["commands"]:
            state = self.project(state, c)
        result = legacy(src)
        self.assertEqual(result["status"], "done")
        self.assertEqual({k: state[k] for k in result["state"]}, result["state"])
        self.assertEqual(state["pieces"]["r2c4"]["gear"], ["日炎斗篷"])

    def test_stale_cannot_execute(self):
        for patch in (
            dict(ready=False),
            dict(confirmed=False, ready=True),
            dict(paused=True),
            dict(stale=True),
            dict(own_board=False),
            dict(phase="combat"),
            dict(stop_requested=True),
            dict(dragging=True),
            dict(selected="b1"),
            dict(off=[[20, 30]]),
            dict(offers=["!"]),
            dict(pending_read=["shop"]),
            dict(rev=1),
            dict(round="3-3"),
        ):
            self.deny(dict(self.s, **patch), dict(BUY, round="3-2", rev=0))

    def test_bad_slot_or_name(self):
        for c in (
            dict(BUY, slot=True),
            dict(BUY, slot=-1),
            dict(BUY, name="纳尔"),
            dict(BUY, price=0),
            dict(op="buy"),
            {},
            dict(op="mystery"),
        ):
            self.deny(self.s, c)
        self.deny(dict(self.s, goal={"floor": 36}), BUY)
        self.deny(dict(self.s, goal={"reserve": 36}), BUY)

    def test_special_cells_and_full_bench(self):
        state = dict(self.s, blocked=["b2"], goal={"blocked": ["b3"]})
        self.assertIn("b4", self.project(state, BUY)["pieces"])
        self.deny(state, dict(MOVE, dst="b2"))
        full = dict(self.s, blocked=[f"b{i}" for i in range(2, 10)])
        self.deny(full, BUY)
        self.s["pieces"]["b1"]["name"] = "古拉加斯"
        self.assertEqual(self.project(full, BUY)["pieces"]["r2c4"]["stars"], 2)

    def test_move_down_swap(self):
        self.s.update(loc={"b1": [100, 300], "r2c4": [400, 200]})
        up = self.project(self.s, MOVE)
        self.assertEqual(up["count"], 2)
        self.assertNotIn("b1", up["loc"])
        swap = self.project(
            up, dict(MOVE, src="r1c4", dst="r2c4", op="swap", other="古拉加斯")
        )
        down = self.project(swap, dict(MOVE, src="r2c4", dst="b1"))
        self.assertEqual(down["count"], 1)
        self.assertEqual(down["pieces"]["b1"]["name"], "纳尔")
        self.assertEqual(down["pieces"]["r1c4"]["name"], "古拉加斯")
        self.deny(up, MOVE)
        self.deny(dict(self.s, level=1), MOVE)
        self.deny(dict(self.s, count=2), MOVE)
        self.deny(self.s, dict(MOVE, dst="r2c4"))

    def test_sale(self):
        plan = compile_action(self.s, SELL)
        self.assertEqual(
            [p["op"] for p in plan],
            ["check", "select_cell", "await_selection", "sell_zone", "readback"],
        )
        self.assertEqual(plan[2]["price"], 1)
        self.assertEqual(self.project(self.s, SELL)["gold"], 37)
        self.deny(self.s, dict(SELL, name="古拉加斯", src="r2c4"))
        self.deny(dict(self.s, goal={"protect": ["纳尔"]}), SELL)
        for extra in (
            dict(stars=2),
            dict(gear=None),
            dict(gear=["巨人腰带"]),
            dict(sell_price=9),
        ):
            s = deepcopy(self.s)
            s["pieces"]["b1"].update(extra)
            self.deny(s, SELL)

    def test_xp(self):
        c = dict(op="level_to", level=7)
        state = dict(self.s, xp=26)
        self.assertEqual(estimate_ms(c, state), estimate_ms(dict(op="xp")) * 3)
        out = self.project(state, c)
        self.assertEqual(
            (out["level"], out["xp"], out["gold"], out["rev"]), (7, 2, 24, 3)
        )
        for patch in [
            dict(goal={"floor": 25}),
            dict(xp=None),
            dict(level=10, xp=0),
            dict(mode="trial"),
        ]:
            self.deny(dict(state, **patch), c)

    def test_roll_requires_new_observation(self):
        after = self.project(self.s, dict(op="roll"))
        self.assertEqual(after["pending_read"], ["shop"])
        self.assertEqual(after["shop"], ["?"] * 5)
        self.assertEqual(after["gold"], 34)
        self.deny(after, BUY)
        after = self.project(
            self.s, dict(op="roll_for", targets={"纳尔": 2}, max_rolls=2)
        )
        self.assertEqual(after["rolls"], 1)
        self.assertFalse(after["ready"])
        self.deny(self.s, dict(op="roll_for", targets={"纳尔": 1}, max_rolls=0))
        self.deny(dict(self.s, goal=dict(max_rolls=0)), dict(op="roll"))

    def test_lock(self):
        c = dict(op="lock", locked=True)
        out = self.project(self.s, c)
        self.deny(out, c)
        self.deny(out, dict(op="roll"))
        self.assertFalse(self.project(out, dict(c, locked=False))["locked"])

    def test_gear_guards(self):
        c = dict(op="equip", name="纳尔", dst="b1", item="巨人腰带")
        self.deny(dict(self.s, items=None), c)
        self.deny(self.s, dict(c, item="负极斗篷"))
        self.s["pieces"]["b1"]["gear"] = None
        self.deny(self.s, c)

    def test_choice_pending(self):
        s = scenario("formation")["state"]
        c = dict(op="choose", slot=1, name="好事成双")
        self.deny(s, dict(c, slot=2))
        after = self.project(s, c)
        self.assertIn("chosen", after["pending_read"])
        self.assertFalse(after["ready"])
        self.deny(after, c)

    def test_collect_uses_ground_waypoints(self):
        c = dict(op="collect", route=[[880, 370]], targets=["lo"])
        s = dict(
            self.s, avatar=[400, 370], drops=[dict(id="lo", kind="blue", x=670, y=370)]
        )
        out = self.project(s, c)
        self.assertIn("gold", out["pending_read"])
        self.assertEqual((out["gold"], out["drops"]), (s["gold"], s["drops"]))
        self.deny(out, c)
        for route in (
            [[671, 370]],
            [[101, 390]],
            [[444, 530]],
            [[700, float("nan")]],
            [],
        ):
            self.deny(s, dict(c, route=route))
        self.deny(s, dict(c, targets=["unknown"]))
        self.deny(dict(s, obstacles=[[880, 360, 20]]), c)
        self.deny(dict(s, drops=[dict(s["drops"][0], confirmed=False)]), c)

    def test_trial_battle(self):
        c = dict(op="battle")
        s = dict(self.s, level=1, xp=None, button=True, mode="trial")
        for patch in (dict(level=2), dict(button=False), dict(mode="Standard19")):
            self.deny(dict(s, **patch), c)
        after = self.project(s, c)
        self.assertIn("phase", after["pending_read"])
        self.assertTrue(simulate(after, dict(op="stop"))["stop_requested"])
