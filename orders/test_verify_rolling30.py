"""Sanity checks of the independent feedback fixture without a game or real input."""

from unittest import TestCase
from unittest.mock import patch
from .verify_rolling30 import Shop, TARGET, VirtualDevice, sp


class RollingFixtureTests(TestCase):
    def test_stale_draw_does_not_click(self):
        scene = Shop(110, (12, 42))
        device = VirtualDevice()
        scene.render(device)
        tiles = {
            i: sp.current_target(device.frame, dict(kind="buy", slot=i), {})
            for i in range(1, 6)
        }
        scene.settled(dict(kind="roll"))
        scene.render(device)
        with (
            patch("orders.match_hud.read_round", return_value="5-5"),
            patch.object(sp, "emit"),
        ):
            with self.assertRaisesRegex(RuntimeError, "预排刷新前商店变化"):
                device.send(
                    dict(kind="roll", planned=True),
                    dict(pts=sp.clock(), stage="5-5", _shop_tiles=tiles),
                    1,
                )
        self.assertFalse(device.w.click.called)

    def test_target_needs_real_buy_receipts(self):
        scene = Shop(110, (1, 3))
        scene.settled(dict(kind="roll"))
        with self.assertRaisesRegex(AssertionError, "刷新跳过目标"):
            scene.settled(dict(kind="roll"))
        scene.settled(
            dict(kind="buy", name=TARGET, slot=1 + scene.state["shop"].index(TARGET))
        )
        self.assertEqual(len(scene.world), 9)
        scene.settled(dict(kind="roll"))
        scene.settled(dict(kind="roll"))
        scene.settled(
            dict(kind="buy", name=TARGET, slot=1 + scene.state["shop"].index(TARGET))
        )
        self.assertEqual(len(scene.world), 8)
        self.assertEqual(scene.world["r4c3"]["stars"], 2)
        self.assertEqual(scene.state["roster"]["r4c3"]["stars"], 1)
        self.assertEqual(scene.state["gold"], 96)
