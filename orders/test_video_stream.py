"""Replay the saved, open-shop observation tape without requiring OpenCV."""
from hashlib import sha256
import json
from pathlib import Path
import unittest

from .feedback import audit


OUT = Path(__file__).resolve().parents[1] / 'outputs' / '指令验证' / '录像扩展'


class RecordedShop(unittest.TestCase):
    def setUp(self):
        self.tape = json.loads((OUT / 'stream.json').read_text(encoding='utf-8'))

    def test_observation_provenance(self):
        meta = json.loads((OUT / 'evidence.json').read_text(encoding='utf-8'))
        self.assertEqual(meta['stream_sha256'], sha256((OUT / 'stream.json').read_bytes()).hexdigest())
        self.assertEqual([f['frame'] for f in self.tape['frames']], list(range(1, 91)))
        for _, code, seconds, *_ in meta['card_templates'] + meta['balance_templates']:
            self.assertFalse(code == 'E' and 2078 <= seconds <= 2083)

    def test_roll_buy_sequence(self):
        result = audit(self.tape)
        self.assertEqual(result['status'], 'done')
        self.assertEqual([r['frame'] for r in result['log']], [10, 26, 30, 51, 63, 86])
        self.assertEqual([r['gold_observed'] for r in result['log']], [16, 12, 10, 6, 4, 0])

    def test_same_result_from_unordered_targets(self):
        self.tape['commands'] = [{'op': 'roll_for', 'max_rolls': 3,
                                  'targets': {'扎克': 1, '格雷福斯': 1, '约里克': 1}}]
        result = audit(self.tape)
        self.assertEqual(result['status'], 'done')
        self.assertEqual([r['command'].get('slot') for r in result['log']], [None, 2, None, 1, None, 2])
        self.assertEqual(result['state']['rolls'], 3)

    def test_blanks_and_occlusions_do_not_count(self):
        for limit, gold in [(22, 16), (48, 10), (74, 4), (82, 4), (85, 4)]:
            with self.subTest(limit=limit):
                result = audit(dict(self.tape, frames=self.tape['frames'][:limit]))
                self.assertEqual(result['status'], 'blocked')
                self.assertEqual(result['state']['gold'], gold)
                self.assertEqual(result['log'][-1]['receipt'], 'wait')

    def test_temporarily_missing_balance(self):
        self.tape['frames'][24]['gold'] = None
        result = audit(self.tape)
        self.assertEqual(result['status'], 'done')
        self.assertEqual([r['frame'] for r in result['log']], [10, 27, 30, 51, 63, 86])

    def test_incorrect_purchase_name(self):
        self.tape['commands'][1]['name'] = '扎克'
        result = audit(self.tape)
        self.assertEqual(result['status'], 'blocked')
        self.assertEqual(result['state']['gold'], 16)
        self.assertEqual(len(result['log']), 1)
