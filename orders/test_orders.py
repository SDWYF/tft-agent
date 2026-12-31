"""Black-box tests for deterministic offline orders and purchase observations."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

from .engine import Guard, Session, run
from .receipt import buy_receipt


def example(name="search"):
    path = Path(__file__).with_name("examples") / (name + ".json")
    return json.loads(path.read_text(encoding="utf-8"))


def piece(name, stars=1, gear=()):
    return dict(name=name, stars=stars, gear=list(gear))


BUY = dict(op="buy", slot=4, name="古拉加斯")
MOVE = dict(op="move", src="b1", dst="r1c4", name="纳尔")
ROLL = dict(op="roll")
XP = dict(op="xp")


class OrderTests(unittest.TestCase):
    def setUp(self):
        self.scene = example()
        self.state = self.scene["state"]

    def reject(self, *commands):
        initial = deepcopy(self.state)
        result = run(dict(self.scene, commands=list(commands)))
        self.assertEqual(result["status"], "blocked", result)
        self.assertTrue(result["reason"])
        self.assertEqual(result["state"], initial)
        self.assertEqual(result["log"], [])

    def test_search_and_replay_primitives(self):
        original = deepcopy(self.scene)
        result = run(self.scene)
        self.assertEqual(self.scene, original)
        self.assertEqual(result["status"], "done")
        log = result["log"]
        self.assertEqual([r["command"]["op"] for r in log],
                         "buy roll buy roll buy buy xp move equip equip".split())
        self.assertEqual([r["before_rev"] for r in log], list(range(10)))
        self.assertTrue(all(r["receipt"] == "confirmed" for r in log))
        s = result["state"]
        self.assertEqual((s["rev"], s["rolls"], s["gold"], s["level"], s["xp"]),
                         (10, 2, 22, 7, 0))
        self.assertEqual(s["pieces"], {"r1c4": piece("纳尔", 2),
                                        "r2c4": piece("古拉加斯", 2, ["日炎斗篷"])})
        self.assertEqual(s["items"], [])
        self.assertEqual(run(dict(original, commands=[r["command"] for r in log])), result)

    def test_formation(self):
        result = run(example("formation"))
        self.assertEqual(result["status"], "done")
        s = result["state"]
        self.assertEqual(s["pieces"], {"r2c4": piece("纳尔"), "r1c4": piece("古拉加斯")})
        self.assertEqual((s["chosen"], s["offers"], s["phase"]), (["好事成双"], [], "prepare"))
        self.assertTrue(s["locked"])
        self.assertEqual(s["rev"], 4)

    def test_choices(self):
        for phase, name in (("armory", "巨人腰带"), ("carousel", "凯南")):
            with self.subTest(phase=phase):
                self.state.update(phase=phase, offers=[name])
                self.reject(BUY)
                self.reject(dict(op="choose", slot=2, name=name))
                self.reject(dict(op="choose", slot=1, name="古拉加斯"))
                result = run(dict(self.scene, commands=[dict(op="choose", slot=1, name=name)]))
                self.assertEqual(result["status"], "done")
                s = result["state"]
                self.assertEqual(s["chosen"], [name])
                if phase == "armory":
                    self.assertEqual(s["items"], self.state["items"] + [name])
                else:
                    self.assertEqual(s["pieces"]["b2"], piece(name))
        for offer in ("盲盒", "未收录强化"):
            self.state.update(phase="augment", offers=[offer])
            self.reject(dict(op="choose", slot=1, name=offer))

    def test_repeated_id_or_outdated_context(self):
        for meta in (dict(id="same"), dict(rev=0), dict(round="3-1")):
            with self.subTest(meta=meta):
                result = run(dict(self.scene, commands=[dict(BUY, id="same"), dict(XP, **meta)]))
                self.assertEqual(result["status"], "blocked")
                self.assertEqual(len(result["log"]), 1)
                self.assertEqual(result["state"], run(dict(self.scene, commands=[BUY]))["state"])

    def test_untrusted_or_invalid_state(self):
        initial = deepcopy(self.state)
        for patch in (dict(game="other"), dict(mode="other"), dict(set=18), dict(phase="combat"),
                      dict(phase="unknown"), dict(phase="result"), dict(round="0-0"),
                      dict(unknowns=["gold"]), dict(stale=True), dict(confirmed=False),
                      dict(stop_requested=True), dict(hp=0), dict(hp=False),
                      dict(shop=["?"] * 5), dict(shop=["纳尔"] * 4),
                      dict(items=["未知"]), dict(gold=True), dict(rev=-1), dict(xp=36),
                      dict(pieces={"b10": piece("纳尔")}), dict(pieces={"b2": piece("未知")}),
                      dict(pieces={"b2": piece("纳尔", 4)})):
            with self.subTest(patch=patch):
                self.state.update(initial)
                self.state.update(patch)
                self.reject(XP)
                self.reject()

    def test_expired_batch_cannot_spend(self):
        self.scene["goal"]["timeout_ms"] = 0
        self.reject(BUY)
        self.reject(self.scene["commands"][0])

    def test_policy_cannot_modify_live_input_or_loop_without_progress(self):
        def idle(state, goal):
            state["gold"] = 900
            goal["floor"] = 0
            return dict(op="level_to", level=state["level"])

        session = Session(self.scene)
        result = session.execute(policy=idle)
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["state"], self.state)
        self.assertEqual(result["log"], [])
        self.assertEqual(session.goal, self.scene["goal"])

    def test_identity_and_position_guards(self):
        for command in (dict(BUY, slot=1), dict(BUY, name="纳尔"), dict(BUY, slot=6),
                        dict(MOVE, src="b3"), dict(MOVE, name="凯南"), dict(MOVE, dst="r5c1"),
                        dict(MOVE, dst="b1"), dict(MOVE, dst="r2c4"),
                        dict(MOVE, op="swap", dst="r2c4", other="凯南"),
                        dict(op="equip", item="锁子甲", name="凯南", dst="b1"),
                        dict(op="equip", item="反曲之弓", name="纳尔", dst="b1"),
                        dict(op="sell", src="b1", name="凯南", stars=1),
                        dict(op="sell", src="b1", name="纳尔", stars=2)):
            with self.subTest(command=command):
                self.reject(command)

    def test_invalid_schema_caught_before_first_action(self):
        for bad in (None, {}, dict(op="other"), dict(op="buy"), dict(BUY, slot=True),
                    dict(BUY, slot=0), dict(XP, extra=1)):
            with self.subTest(bad=bad):
                self.reject(XP, bad)
        self.assertEqual(run(dict(self.scene, commands=None))["status"], "blocked")
        for goal in (dict(floor=-1), dict(max_steps=101), dict(max_rolls=False)):
            with self.assertRaises(Guard):
                Session(dict(self.scene, goal=goal))

    def test_floor_and_exact_boundary(self):
        for command, cost in ((XP, 4), (BUY, 2), (ROLL, 2)):
            with self.subTest(command=command):
                self.state["gold"] = 19 + cost
                self.reject(command)
                self.state["gold"] += 1
                result = run(dict(self.scene, commands=[command]))
                self.assertEqual(result["status"], "done")
                self.assertEqual(result["state"]["gold"], 20)
        self.scene["goal"]["floor"] = 0
        self.state["gold"] = 1
        self.reject(BUY)

    def test_roll_guards_and_search_budget(self):
        seek = dict(op="roll_for", targets={"纳尔": 1}, max_rolls=1)
        self.state["gold"] = 22
        self.reject(seek)
        self.state["gold"] = 23
        self.reject(dict(seek, max_rolls=0))
        self.reject(dict(seek, targets={"纳尔": 0}))
        self.reject(dict(seek, targets={"未知": 1}))
        self.reject(dict(seek, targets={"阿卡丽（K/DA）": 1, "阿卡丽（真实伤害）": 1}))
        self.assertEqual(run(dict(self.scene, commands=[seek]))["state"]["gold"], 20)
        self.state["locked"] = True
        self.reject(ROLL)
        self.state["locked"] = False
        self.scene["goal"]["max_rolls"] = 0
        self.reject(seek)
        self.scene["goal"]["max_rolls"] = 1
        for shops in ([], [["?"] * 5]):
            self.scene["shops"] = shops
            self.reject(ROLL)

    def test_full_bench_and_chained_upgrade(self):
        pieces = self.state["pieces"]
        for i, name in enumerate(("古拉加斯", "凯南", "塔里克", "布隆", "凯隐", "吉格斯", "佐伊", "奥拉夫"), 2):
            pieces[f"b{i}"] = piece(name)
        self.reject(dict(op="buy", slot=5, name="莉莉娅"))
        self.reject(dict(op="roll_for", targets={"纳尔": 1}, max_rolls=2))
        pieces["b2"]["gear"] = ["锁子甲"]
        result = run(dict(self.scene, commands=[BUY]))
        self.assertEqual(result["status"], "done")
        self.assertEqual(result["state"]["pieces"]["r2c4"], piece("古拉加斯", 2, ["锁子甲"]))
        self.assertNotIn("b2", result["state"]["pieces"])
        pieces["b4"] = piece("古拉加斯", 2)
        pieces["b5"] = piece("古拉加斯", 2)
        result = run(dict(self.scene, commands=[BUY]))
        self.assertEqual(result["status"], "done")
        self.assertEqual(result["state"]["pieces"]["b4"], piece("古拉加斯", 3, ["锁子甲"]))
        pieces["r2c4"]["gear"] = ["巨人腰带"]
        self.reject(BUY)

    def test_population_counts_two_slot_units(self):
        self.state.update(level=2, xp=0)
        self.state["pieces"]["b1"] = piece("纳什男爵")
        move = dict(MOVE, name="纳什男爵")
        self.reject(move)
        self.state["level"] = 3
        self.assertEqual(run(dict(self.scene, commands=[move]))["status"], "done")

    def test_gear_limits_and_sale_returns_gear(self):
        sell = dict(op="sell", src="b1", name="纳尔", stars=1)
        equip = dict(op="equip", dst="b1", name="纳尔", item="锁子甲")
        p = self.state["pieces"]["b1"]
        p["gear"] = ["日炎斗篷"] * 3
        self.reject(equip)
        p["gear"] = ["法师纹章"]
        self.state["items"].append("法师纹章")
        self.reject(dict(equip, item="法师纹章"))
        p["stars"] = 2
        self.reject(sell)
        p["stars"] = 1
        result = run(dict(self.scene, commands=[sell]))
        self.assertEqual(result["status"], "done")
        self.assertNotIn("b1", result["state"]["pieces"])
        self.assertEqual(result["state"]["items"], self.state["items"] + ["法师纹章"])
        self.assertEqual(result["state"]["gold"], 37)

    def test_faults_freeze_last_confirmed_state(self):
        trusted = run(dict(self.scene, commands=[XP]))["state"]
        for kind, verdict in (("stop", None), ("no_effect", "wait"),
                              ("wrong_gold", "conflict"), ("phase_change", "conflict")):
            with self.subTest(kind=kind):
                session = Session(dict(self.scene, fault=dict(step=2, kind=kind)))
                result = session.execute([XP, BUY, MOVE])
                self.assertEqual(result["status"], "blocked")
                self.assertEqual(result["state"], trusted)
                self.assertEqual([r["receipt"] for r in result["log"]],
                                 ["confirmed"] + ([verdict] if verdict else []))
                self.assertEqual(session.execute([BUY]), result)

    def test_limits_and_stop_inside_sequence(self):
        self.scene["goal"]["max_steps"] = 2
        result = run(self.scene)
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["state"], run(dict(self.scene, commands=[BUY, ROLL]))["state"])
        result = run(dict(self.scene, commands=[BUY, dict(op="stop", reason="结束"), XP]))
        self.assertEqual((result["status"], result["reason"], len(result["log"])), ("stopped", "结束", 1))
        self.state.update(level=10, xp=0)
        self.reject(XP)
        self.reject(dict(op="level_to", level=9))


class ReceiptTests(unittest.TestCase):
    def test_purchase_evidence(self):
        before = ["凯南", "纳尔", "凯南", "-", "布隆"]
        after = ["凯南", "-", "凯南", "-", "布隆"]
        valid = dict(before_gold=21, cost=1, before_shop=before, slot=2,
                     after_gold=20, after_shop=after, stable=2)
        self.assertEqual(buy_receipt(**valid), "confirmed")
        for verdict, patches in (
            ("wait", [dict(stable=1), dict(after_gold=21), dict(after_shop=before),
                      dict(slot=True), dict(cost=None), dict(after_shop=after[:-1]),
                      dict(before_shop=["?"] * 5), dict(before_shop=["凯南", "未知", *before[2:]]),
                      dict(before_shop=["凯南", "  ", *before[2:]])]),
            ("conflict", [dict(after_gold=19), dict(after_gold=22), dict(slot=0), dict(slot=6),
                          dict(cost=0), dict(before_shop=after), dict(after_shop=["-", *after[1:]]),
                          dict(after_shop=["凯南", "布隆", *after[2:]])]),
        ):
            for patch in patches:
                with self.subTest(patch=patch):
                    self.assertEqual(buy_receipt(**dict(valid, **patch)), verdict)
