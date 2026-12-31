from concurrent.futures import Future
from types import SimpleNamespace
from unittest import TestCase
from .panel_state import describe, checklist
from .story_panel import render, render_right
from .panel_layout import trim, font


class TestStatusPanel(TestCase):
    def setUp(self):
        self.s = dict(
            phase="prepare",
            health=12,
            items=["装备拆卸器"],
            roster=dict(r1c2=dict(name="安妮", gear=["冕卫"])),
        )
        self.p = dict(
            dual=True,
            mode="normal",
            stage="4-2",
            gold=0,
            level=8,
            health=12,
            rank=7,
            needs="主坦补装备",
            economy="12血 0金 · 保留对子",
        )
        self.future = Future()
        self.port = SimpleNamespace(
            pending=dict(
                job=dict(kind="equip", pos="r1c2", item="狂徒铠甲"), future=self.future
            ),
            human_note="先补前排",
        )

    def test_phase(self):
        a = describe(self.s, self.p, {}, {}, self.port)
        self.assertEqual(a["index"], 2)
        self.assertIn("安妮", a["action"])
        self.assertIn("先补前排", a["voice"])
        self.future.set_result(1)
        a = describe(self.s, self.p, {}, {}, self.port)
        self.assertTrue(a["waiting"])
        self.assertEqual(a["index"], 3)
        self.assertIn("图标", a["status"])
        self.assertNotIn(
            "voice", describe(dict(self.s, health=0), self.p, {}, {}, self.port)
        )

    def test_actual_route_wins(self):
        row = dict(
            id="p", name="历史方案", carry=["甲"], goals=dict(甲=["物品一", "物品二"])
        )
        info = dict(meta=dict(status="historical", pivot=[row]))
        ref = describe(self.s, self.p, {}, info)
        self.assertEqual(ref["route"], "历史候选 · 历史方案")
        self.assertIn("物品一", ref["items"])
        actual = describe(
            self.s,
            dict(self.p, route="本局方案"),
            {},
            dict(info, basis="explicit", target=["安妮"]),
        )
        self.assertEqual(actual["route"], "本局方案")
        self.assertEqual(actual["target"], "安妮")
        self.assertEqual(actual["items"], "主坦补装备")
        self.assertNotIn("voice", actual)

    def test_render_modes(self):
        self.p["checklist"] = checklist(self.s, self.p, {})
        self.assertIn("安妮", self.p["checklist"]["formation"])
        self.assertEqual(self.p["checklist"]["economy"], "保留对子")
        self.p["assistant"] = describe(
            self.s, self.p, dict(pending=["market", "gear"]), {}
        )
        self.assertIn("经济、装备", self.p["assistant"]["status"])
        for style in "ABCD":
            for draw in (render, render_right):
                card = draw(dict(self.p, layout=style))
                self.assertEqual(card.size, (606, 246))
                self.assertEqual(card.mode, "RGBA")
        text = trim("很长的说明" * 200, 18, False, 253)
        self.assertLessEqual(font(18, False).getlength(text), 506)

    def test_away(self):
        a = describe(dict(self.s, own_board=False), self.p, {}, {})
        self.assertIn("他人", a["status"])
        self.assertNotIn(
            "安妮", checklist(dict(self.s, own_board=False), self.p, {})["formation"]
        )
