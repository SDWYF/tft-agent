"""Pure synthetic tests for transactional visual memory."""

import unittest
from importlib.util import find_spec
from unittest.mock import patch as mock_patch

VISION = bool(find_spec("cv2") and find_spec("numpy"))
if VISION:
    import numpy as np

    from .visual_memory import GameMemory


@unittest.skipUnless(VISION, "需要 OpenCV 与 NumPy")
class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.m = GameMemory()
        self.shop = ["伊莉丝", "凯隐", "凯隐", "纳尔", "佐伊"]
        self.after = ["-", *self.shop[1:]]
        self.base = np.empty((480, 852, 3), np.uint8)
        self.base[:] = np.linspace(60, 210, 480, dtype=np.uint8)[:, None, None]
        self.coords = {"r4c1": (250, 265)}
        self.source = {"b1": (184, 320), **self.coords}
        self.rng = np.random.default_rng(625)
        self.base[270:300, 235:266] = self.rng.integers(0, 255, (30, 31, 3), np.uint8)
        self.new = self.base.copy()
        self.new[325:356, 169:200] = self.rng.integers(0, 255, (31, 31, 3), np.uint8)

    def show(
        self, t, shop=None, gold=5, new=False, occupied=None, frame=None, off=False, **context
    ):
        fields = dict(phase="prepare", round_id="1-3", own_board=True)
        fields.update(context)
        if frame is None:
            frame = self.new if new else self.base
        if occupied is None:
            occupied = self.source if new else self.coords
        with mock_patch(
            "orders.visual_memory.detect", return_value=(occupied, [(260, 175)] if off else [])
        ):
            return self.m.observe(
                frame, t, shop=self.shop if shop is None else shop, gold=gold, **fields
            )

    def prime(self):
        for i in range(3):
            self.show(i * 0.07)

    def purchase(self, **kwargs):
        args = dict(new=True, shop=self.after, gold=4)
        args.update(kwargs)
        for i in (3, 4, 5):
            self.show(i * 0.07, **args)

    def test_single_verified_purchase_then_query_other_cell(self):
        self.prime()
        self.purchase()
        self.assertEqual(self.m.events[0]["name"], "伊莉丝")
        moved = self.base.copy()
        moved[325:356, 277:308] = self.new[325:356, 169:200]
        with mock_patch(
            "orders.visual_memory.detect", return_value=({"b3": (292, 320), **self.coords}, [])
        ):
            for _ in range(3):
                result = self.m.suggest(moved)
                self.assertEqual(result["b3"]["name"], "伊莉丝")
                self.assertFalse(result["b3"]["confirmed"])
            self.assertEqual(len(self.m.bank), 1)
            self.m.reset()
            self.assertFalse(self.m.suggest(moved))

    def test_wrong_debit_or_grouped_purchase(self):
        for options in [
            dict(gold=5),
            dict(gold=3),
            dict(gold=3, shop=["-", "-", *self.shop[2:]]),
            dict(shop=["?", "-", *self.shop[2:]]),
        ]:
            self.m.reset()
            self.prime()
            self.purchase(**options)
            self.assertFalse(self.m.bank)

    def test_uncertain_board(self):
        for options in [
            dict(own_board=False),
            dict(phase="combat"),
            dict(round_id="1-4"),
            dict(off=True),
            dict(occupied=dict(self.source, b2=(238, 320))),
            dict(occupied={"b1": (184, 320)}),
            dict(occupied=dict(self.coords, r4c2=(310, 265))),
        ]:
            self.m.reset()
            self.prime()
            self.purchase(**options)
            self.assertFalse(self.m.bank)

    def test_cannot_learn_from_occluded_slot(self):
        self.base[308:354, 161:203] = 0
        self.prime()
        self.purchase()
        self.assertFalse(self.m.bank)

    def test_no_texture_no_template(self):
        self.prime()
        self.purchase(frame=self.base)
        self.assertFalse(self.m.bank)

    def test_only_one_or_two_observations(self):
        self.prime()
        self.show(0.21, shop=self.after, gold=4, new=True)
        self.show(0.28, shop=self.after, gold=4, new=True)
        self.assertFalse(self.m.bank)
        with self.assertRaises(ValueError):
            self.show(0.28, shop=self.after, gold=4, new=True)
        self.show(0.75, shop=self.after, gold=4, new=True)
        self.assertFalse(self.m.bank)
