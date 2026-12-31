"""Tests only on synthetic states or already published static sources."""

from copy import deepcopy
import unittest
from .round_review import ReviewSession
from .review_knowledge import equipment_needs
from .test_state_bus import observation


def scene():
    return dict(
        observation(),
        mode="normal",
        set="S19",
        level=8,
        xp=12,
        xp_needed=68,
        phase="prepare",
        health=45,
        stage="4-2",
        roll_price=2,
        roster={
            "r1c2": dict(name="希瓦娜", stars=2, gear=["狂徒铠甲"]),
            "r4c4": dict(name="金克丝", stars=1, gear=[]),
            "b1": dict(name="安妮", stars=1, gear=[]),
        },
        shop=["德莱文", "?", "-", "金克丝", "卡莎"],
        items=["反曲之弓"],
    )


def circle():
    return dict(
        center=[400, 200],
        avatar=[400, 380],
        released=True,
        candidates=[
            dict(id="1", name="奥拉夫", item="无用大棒", x=355, y=240),
            dict(id="2", name="金克丝", item="无用大棒", x=430, y=240),
            dict(id="3", name="安妮", item="锁子甲", x=500, y=210),
        ],
    )


class RoundTests(unittest.TestCase):
    def setUp(self):
        self.h = ReviewSession()
        self.s = scene()
        self.h.set_strategy(
            version=1, route_id="tftez:431014", focus=["金克丝"], floor=30
        )

    def obs(self, **kw):
        self.s.update(kw)
        self.s["pts"] += 1
        return self.h.observe(self.s)

    def test_shared_ledger(self):
        r = self.obs()
        status = r["status"]
        self.assertEqual((status["bench"]["count"], status["board"]["count"]), (1, 2))
        self.assertEqual([q["cost"] for q in status["shop"]], [3, None, None, 4, 3])
        self.assertEqual([q["status"] for q in status["shop"]][1:3], ["未知", "空"])
        self.assertIsNone(self.obs(rank=None)["status"]["rank"])
        self.assertEqual(self.obs(health=0)["status"]["health"], 0)
        with self.assertRaises(ValueError):
            self.h.preview(dict(kind="roll"))

    def test_atomic_no_effect_before_receipt(self):
        self.obs()
        p = self.h.preview
        self.assertEqual(p(dict(kind="buy", name="金克丝"))["effect"]["slot"], 4)
        self.assertEqual(
            p(dict(kind="sell", name="安妮", src="b1"))["gesture"], "指向后按 E"
        )
        self.assertEqual(p(dict(kind="roll"))["gesture"], "D")
        self.assertEqual(p(dict(kind="walk", point=[78, 99]))["gesture"], "右键")
        self.assertEqual(self.h.bus.latest()["gold"], 50)
        with self.assertRaises(ValueError):
            p(dict(kind="roll"), 19)
        with self.assertRaises(ValueError):
            p(dict(kind="sell", name="金克丝", src="b1"))

    def test_gear_deltas(self):
        a = self.obs()
        self.assertTrue(a["gear_changed"])
        self.assertFalse(self.obs(rank=2)["gear_changed"])
        a["status"]["shop"].clear()
        self.assertEqual(len(self.h.last["status"]["shop"]), 5)
        b = self.obs(items=["反曲之弓", "无用大棒"])
        self.assertTrue(b["gear_changed"])
        self.assertTrue(
            any(
                i["ready"] and i["name"] == "鬼索的狂暴之刃"
                for i in b["gear"]["targets"]
            )
        )
        self.s["roster"]["r4c4"]["gear"] = ["鬼索的狂暴之刃"]
        c = self.obs(items=[])
        self.assertNotIn("鬼索的狂暴之刃", [i["name"] for i in c["gear"]["targets"]])
        self.h.set_strategy(version=2, route_id="tftez:431007")
        self.assertTrue(self.obs()["gear_changed"])
        with self.assertRaises(ValueError):
            self.h.set_strategy(version=2)

    def test_component_is_not_spent_twice(self):
        result = equipment_needs(
            dict(items=["反曲之弓", "无用大棒", "无用大棒"]),
            dict(top_items=[], warnings=[]),
            {"金克丝": ["鬼索的狂暴之刃"], "凯尔": ["鬼索的狂暴之刃"]},
            ["凯尔"],
        )
        self.assertEqual(
            [x["target"] for x in result["targets"] if x["ready"]], ["凯尔"]
        )

    def test_augment_and_stale_reply(self):
        r = self.obs(
            phase="choice",
            offers=["存心失利", "音乐制作人之冕", "金蛋"],
            can_refresh=[False, True, True],
        )
        h = r["special"]
        self.assertTrue(h["reply_allowed"])
        self.assertEqual(h["offers"][1]["fit"], "相似攻略")
        with self.assertRaises(ValueError):
            self.h.preview(dict(kind="roll"))
        with self.assertRaises(ValueError):
            self.h.reply(h["ticket"], "refresh", slot=1)
        self.h.reply(h["ticket"], "refresh", slot=3)
        self.assertFalse(self.obs()["special"]["reply_allowed"])
        v = self.obs(offers=["存心失利", "音乐制作人之冕", "清晰头脑"])["special"]
        with self.assertRaises(ValueError):
            self.h.reply(h["ticket"], "choose", slot=2)
        self.h.reply(v["ticket"], "choose", slot=2)
        self.assertIsNone(self.obs(phase="prepare", offers=[])["special"]["owner"])
        with self.assertRaises(ValueError):
            self.h.reply(v["ticket"], "choose", slot=1)

    def test_unknown_and_version(self):
        h = self.obs(phase="choice", offers=["盲盒", "金蛋", "?"])["special"]
        self.assertFalse(h["reply_allowed"])
        self.assertGreater(len(h["offers"][0]["choices"]), 1)
        r = self.obs(
            phase="choice", patch="20.1", offers=["存心失利", "音乐制作人之冕", "金蛋"]
        )
        self.assertIsNone(r["strategy"]["route"])
        self.assertFalse(r["special"]["reply_allowed"])

    def test_draft_reassign(self):
        ring = circle()
        r = self.obs(phase="carousel", carousel=ring)["special"]
        self.assertEqual(r["target"], "2")
        self.assertEqual(r["action"], "move")
        self.h.reply(r["ticket"], "order", order=["3", "1", "2"])
        ring["candidates"][2]["x"] += 2
        self.assertEqual(self.obs()["special"]["target"], "3")
        ring["candidates"][2]["taken"] = True
        self.assertEqual(self.obs()["special"]["target"], "1")
        self.assertIsNone(
            self.obs(carousel=dict(ring, picked=True))["special"]["owner"]
        )

    def test_abort_pause_recover(self):
        r = self.obs(phase="carousel", carousel=dict(circle(), barrier=True))["special"]
        self.assertNotEqual(r["action"], "move")
        self.assertEqual(self.obs(user_takeover=True)["special"]["action"], "pause")
        with self.assertRaises(ValueError):
            self.h.reply(r["ticket"], "order", order=["2"])
        self.assertIsNone(
            self.obs(user_takeover=False, phase="prepare", carousel=None)["special"][
                "owner"
            ]
        )

    def test_duplicate_frame(self):
        state = deepcopy(self.s)
        first = self.obs()
        repeat = self.h.observe(state)
        self.assertTrue(repeat["discarded"])
        self.assertEqual(first["status"], repeat["status"])

    def test_one_budget(self):
        r = self.obs(gold=70, xp=56, xp_needed=60)
        self.assertEqual(r["market"]["after_level"], 66)
        self.assertTrue(r["market"]["affordable"])
        self.assertFalse(self.obs(gold=33)["market"]["affordable"])
        self.assertIsNone(self.obs(xp=None)["market"]["affordable"])

    def test_revised_draft_rejects_late_order(self):
        c = circle()
        old = self.obs(phase="carousel", carousel=c)["special"]
        c["candidates"][0]["taken"] = True
        current = self.obs()["special"]
        self.assertNotEqual(old["ticket"], current["ticket"])
        with self.assertRaises(ValueError):
            self.h.reply(old["ticket"], "order", order=["2"])

    def test_unidentified_icon_has_no_price(self):
        c = circle()
        c["candidates"][0].pop("name")
        row = self.obs(phase="carousel", carousel=c)["special"]
        self.assertIsNone(next(x for x in row["offers"] if x["id"] == "1")["cost"])
        row = self.obs(
            draft_units=[
                dict(confirmed=True, name="凯尔", item="无用大棒", x=356, y=240)
            ]
        )["special"]
        self.assertEqual(next(x for x in row["offers"] if x["id"] == "1")["cost"], 4)

    def test_no_bypass_of_manual_focus(self):
        self.h.set_strategy(
            version=2,
            route_id="tftez:431014",
            focus=["希瓦娜"],
            item_goals={"希瓦娜": ["振奋盔甲"]},
        )
        r = self.obs()
        self.assertEqual(r["strategy"]["gear_goals"]["希瓦娜"], ["振奋盔甲"])
        self.assertEqual(r["strategy"]["focus"], ["希瓦娜"])

    def test_archive_uses_consistent_ids(self):
        from .review_knowledge import index
        import kb

        entities, _, links = index()
        self.assertGreater(len(entities), 300)
        self.assertTrue(set(links) <= set(entities))
        rows = kb.query("augment", "盲盒")
        self.assertTrue(rows["choices"])
        self.assertNotIn("external", rows)

    def test_wrong_set_snapshot_rejected(self):
        from data.knowledge.refresh_local import insert_ez

        with self.assertRaises(ValueError):
            insert_ez(None, {}, dict(setData={"set": "TFTSet20"}, updated="20.1版本"))

    def test_offline_grades_disagreement(self):
        from unittest.mock import patch

        with patch(
            "kb.augment_sources", return_value=[dict(grade="A"), dict(grade="C")]
        ):
            v = self.obs(phase="choice", offers=["存心失利", "音乐制作人之冕", "金蛋"])[
                "special"
            ]["offers"][0]
        self.assertTrue(v["conflict"])
        self.assertIsNone(v["grade"])
        self.assertIsNone(v["global_rank"])
