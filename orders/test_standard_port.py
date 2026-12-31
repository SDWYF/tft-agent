from unittest import TestCase
from unittest.mock import patch
from copy import deepcopy
from .standard_port import valid, match_receipt, compile_order
from .health_fusion import HealthFusion
from .board_vision import detect, layout
from .game_gear import inventory
from .session_paths import session_path
from vision.frames import load


class TestStandard(TestCase):
    def setUp(self):
        self.s = dict(
            mode="normal",
            round="3-2",
            stage="3-2",
            phase="prepare",
            level=6,
            gold=42,
            health=46,
            seconds_left=16,
            own_board=True,
            shop=["佐伊", "-", "-", "-", "-"],
            items=["负极斗篷"],
            loc={"r1c5": (460, 160)},
            roster={"r1c5": dict(name="布隆", stars=2, gear=["锁子甲"])},
        )

    def test_actions(self):
        for cmd in [
            "b 佐伊",
            "f 2",
            "d",
            "m r1c5 r1c3 布隆",
            "e 负极斗篷 r1c5 石像鬼石板甲",
        ]:
            j = compile_order(cmd, self.s)
            self.assertTrue(valid(j, self.s))
            for overrides in (
                dict(phase="combat"),
                dict(own_board=False),
                dict(health=0),
                dict(seconds_left=0),
            ):
                self.assertFalse(valid(j, dict(self.s, **overrides)))

    def test_equip(self):
        p = load(session_path("port05") / "red_after.png")
        loc = detect(layout(p))[0]
        self.s["items"] += inventory(p)
        b = dict(self.s, items=inventory(p), loc=loc)
        j = compile_order("e 负极斗篷 r1c5 石像鬼石板甲", self.s)
        self.assertEqual(
            match_receipt(self.s, b, j, p)[1]["r1c5"]["gear"], ["石像鬼石板甲"]
        )
        self.assertFalse(match_receipt(self.s, dict(b, stage="3-3"), j, p))

    def test_buy(self):
        a = self.s
        b = deepcopy(a)
        b["shop"][0] = "-"
        b["gold"] -= 1
        b["loc"]["b2"] = (220, 310)
        r = match_receipt(a, b, compile_order("b 佐伊", a), None)
        self.assertEqual(r[1]["b2"]["name"], "佐伊")

    def test_fusion(self):
        h = HealthFusion()
        with patch(
            "orders.hud_2400.own_health",
            side_effect=[27, 27, None, 27, 17, 17, 17, 0, 0],
        ):
            got = [
                h.read(None, t, board)
                for t, board in [
                    (0, {}),
                    (110, {}),
                    (230, {}),
                    (480, {}),
                    (670, {}),
                    (800, dict(health=27)),
                    (900, dict(own_board=False)),
                    (1000, {}),
                    (1200, {}),
                ]
            ]
        self.assertEqual(got, [None, 27, None, 27, None, None, None, None, 0])

    def test_level_aware_rescue_preserves_ticket(self):
        from .standard_port import pressure_search

        s = dict(self.s, level=8, field_verified=True, health=4, gold=22)
        wanted = ["厄斐琉斯", "拉露恩"]
        self.assertTrue(pressure_search(s, wanted, 0))
        for params in [
            dict(gold=6),
            dict(health=16),
            dict(health=0),
            dict(seconds_left=2),
            dict(phase="combat"),
            dict(shop=["?"] * 5),
            dict(shop=["拉露恩"] + ["-"] * 4),
            dict(locked=True),
            dict(field_verified=False),
        ]:
            self.assertFalse(pressure_search(dict(s, **params), wanted, 0))

    def test_receipt_releases_only_independent_market_work(self):
        from .standard_port import StandardPort, clock
        from unittest.mock import Mock
        from collections import deque

        p = StandardPort(Mock())
        self.addCleanup(p.close)
        p.pending = dict(
            id=1,
            job=dict(kind="equip"),
            start=clock(),
            label="equip",
            key="drag",
            base=self.s,
        )
        p.jobs = deque(["e 拳套 r1c5", "d", "b 拉露恩", "m r1c5 r1c4 布隆"])
        with patch("orders.standard_port.emit"):
            p.finish("unresolved", "held")
        self.assertEqual(list(p.jobs), ["d", "b 拉露恩"])
        self.assertEqual(p.expect, self.s["stage"])

    def test_gear_recipes_and_clear_tiles(self):
        from .standard_port import clear_destination
        from math import dist

        s = deepcopy(self.s)
        s["roster"]["r1c5"]["gear"] = ["巨人腰带"]
        self.assertEqual(compile_order("e 负极斗篷 r1c5", s)["result"], "薄暮法袍")
        with patch("orders.standard_port.emit"):
            self.assertIsNone(compile_order("e 负极斗篷 r1c5 振奋盔甲", s))
        target = [1084, 474]
        self.assertGreater(dist(clear_destination(s, target), target), 84)
        self.assertEqual(clear_destination(s, [595, 200]), [595, 200])
