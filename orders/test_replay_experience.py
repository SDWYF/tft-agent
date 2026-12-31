"""Independent checks of the archived experience reader and inference defaults."""

from unittest import TestCase
from unittest.mock import patch
import numpy as np
from .background_control import BackgroundControl
from .local_brain import LocalModel
from .fifth_features import bank
from .replay_experience import from_crop


class ReplayXP(TestCase):
    def tile(self, value):
        b = bank()
        i = np.flatnonzero((b["labels"][:, 0] == 8) & (b["labels"][:, 1] == value))[0]
        bits = np.hstack((b["nums"][i], b["caps"][i]))
        return np.repeat(bits[:, :, None].astype(np.uint8), 3, axis=2) * 200

    def test_seen_fraction_can_be_level_nine(self):
        im = self.tile(18)
        self.assertEqual(from_crop(im, 9), (18, 68))
        self.assertIsNone(from_crop(im, 7))
        self.assertIsNone(from_crop(im, 10))

    def test_obscured(self):
        for col in [slice(0, 18), slice(18, 42), slice(18, 24)]:
            im = self.tile(14)
            im[:, col] = 0
            self.assertIsNone(from_crop(im, 8))
        self.assertIsNone(from_crop(self.tile(8)[:10], 8))

    def test_unseen_digit_combinations(self):
        im = self.tile(18)
        for n in [0, 2, 4, 6, 8]:
            im[:, 10:18] = self.tile(n)[:, 10:18]
            self.assertEqual(from_crop(im, 8), (10 + n, 68))

    def test_no_default_model(self):
        with patch.dict("os.environ", {"TFT_EXPLICIT_LOCAL_BENCHMARK": ""}), patch(
            "subprocess.Popen"
        ) as spawn:
            with self.assertRaises(ValueError):
                BackgroundControl()
            with self.assertRaises(RuntimeError):
                LocalModel().start()
            spawn.assert_not_called()
