"""Extract a local S19 reroll / purchase trace from 90 consecutive VOD frames.

Template points were selected after inspecting the target. No template comes
from these 90 frames. The fixed action list is for testing an observer, not a
claim that an agent controlled the game or issued any of the observed actions.
"""
from __future__ import annotations

from collections import Counter
import csv
from hashlib import sha256

import cv2
import numpy as np

from vision.frames import DIR, ROOT, SOURCES, get, img, load, read, save

OUT = ROOT / 'outputs' / '指令验证' / '录像扩展'
CODE, START, COUNT = 'E', 2079, 90
# (label, video, seconds, 1-based slot). Never use the target for templates.
CARDS = [
    ('希瓦娜', 'A', 1624.8419, 3), ('拉克丝', 'E', 2153.007, 3),
    ('妮蔻', 'E', 1170.9904, 4), ('斯维因', 'E', 1968.9737, 1),
    ('约里克', 'E', 2347.0063, 2), ('奎桑提', 'E', 2410.0066, 2),
    ('烈娜塔·戈拉斯克', 'E', 2160.007, 2), ('吉格斯', 'E', 2169.5063, 5),
    ('格雷福斯', 'E', 2157.007, 1), ('洛克', 'E', 2339.5063, 3),
    ('烬', 'E', 2190.0063, 2), ('卡蜜尔', 'E', 2525.0066, 4),
    ('盖伦', 'E', 2339.0063, 4), ('扎克', 'E', 2154.507, 5),
    ('梅尔', 'E', 2135.507, 3), ('阿木木', 'E', 2126.007, 4),
    ('永恩', 'E', 2135.507, 5),
]
# Small numbers shift slightly between recordings. Compare distinct values.
BALANCES = [
    (18, 'B', 3525), (16, 'E', 1397.49), (12, 'E', 2511.5066),
    (10, 'E', 1346.49), (6, 'E', 2502.0066), (4, 'E', 1305.49),
    (0, 'E', 2467.0066), (6, 'B', 3430), (4, 'C', 225), (0, 'A', 1550.7655),
]
# Independent visual review of the change points, used after pixel extraction.
STATES = [
    (1, 18, ['-', '希瓦娜', '拉克丝', '-', '妮蔻']),
    (9, 16, ['斯维因', '约里克', '奎桑提', '烈娜塔·戈拉斯克', '吉格斯']),
    (25, 12, ['斯维因', '-', '奎桑提', '烈娜塔·戈拉斯克', '吉格斯']),
    (29, 10, ['格雷福斯', '洛克', '烬', '卡蜜尔', '盖伦']),
    (50, 6, ['-', '洛克', '烬', '卡蜜尔', '盖伦']),
    (62, 4, ['烈娜塔·戈拉斯克', '扎克', '梅尔', '阿木木', '永恩']),
    (85, 0, ['烈娜塔·戈拉斯克', '-', '梅尔', '阿木木', '永恩']),
]
COMMANDS = [
    {'op': 'roll'}, {'op': 'buy', 'slot': 2, 'name': '约里克'},
    {'op': 'roll'}, {'op': 'buy', 'slot': 1, 'name': '格雷福斯'},
    {'op': 'roll'}, {'op': 'buy', 'slot': 2, 'name': '扎克'},
]


def gray(frame):
    if frame is None or frame.shape != (480, 852, 3):
        raise ValueError('只支持已核对的 852×480 录像画面')
    return cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)


def anchor(code, seconds):
    _, pts, frame = next(get(code, [seconds]))
    if abs(pts - seconds) > .04 or code == CODE and START - 1 <= pts <= START + 4:
        raise ValueError((code, seconds, pts))
    return gray(frame)


def slot(g, j):
    x = 216 + (j - 1) * 90
    return g[416:476, x:x+79]


def digits(g):
    return g[394:404, 421:435]


class Reader:
    """Assumes an open shop. Does not know time, frame index or pending order."""

    max_error = 12
    min_lead = 5
    def __init__(self):
        self.portraits = {name: slot(anchor(code, t), j)[1:44, 2:-2].copy()
                          for name, code, t, j in CARDS}
        self.numbers = [(v, digits(anchor(code, t)).copy()) for v, code, t in BALANCES]

    def match(self,crop):
        scores = sorted(((float(cv2.matchTemplate(crop[:45], ref, cv2.TM_CCOEFF_NORMED).max()), name)
                         for name, ref in self.portraits.items()), reverse=True)
        return scores[:2]

    def observe(self, frame):
        g = gray(frame)
        errors = {}
        for value, template in self.numbers:
            mae = float(cv2.absdiff(template, digits(g)).mean())
            errors[value] = min(errors.get(value, 256), mae)
        best, second = sorted(errors, key=errors.get)[:2]
        known = errors[best] <= self.max_error and errors[second] - errors[best] >= self.min_lead
        diagnostics = [round(errors[best], 3), round(errors[second], 3)]
        shop = []
        for j in range(1, 6):
            crop = slot(g, j)
            dark = crop[49:59].mean() < 20
            if dark:
                shop.append('-' if crop.mean() < 12 else '?')
                diagnostics.extend(['', ''])
                continue
            # Search ±2 px in x, ±1 in y to handle slot-specific rounding.
            (score, name), (runner_up, _) = self.match(crop)
            shop.append(name if score >= .8 and score - runner_up >= .15 else '?')
            diagnostics.extend([round(score, 4), round(runner_up, 4)])
        return {'gold': best if known else None, 'shop': shop}, diagnostics


def extract(reader):
    path = DIR / 'sources' / (SOURCES[CODE] + '.mp4')
    cap = cv2.VideoCapture(str(path))
    frames, trace, crops = [], [], {}
    try:
        if not cap.set(cv2.CAP_PROP_POS_MSEC, START * 1000):
            raise RuntimeError('录像定位失败')
        for index in range(1, COUNT + 1):
            ok, frame = cap.read()
            pts = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
            if not ok or abs((pts - START) * 30 - (index - 1)) > .5:
                raise RuntimeError((index, pts))
            state, metrics = reader.observe(frame)
            frames.append({'frame': index, **state})
            trace.append([index, round(pts, 6), state['gold'], *state['shop'], *metrics])
            crop = np.zeros((90, 572, 3), np.uint8)
            crop[:, 121:] = frame[390:480, 210:661]
            crop[:30, :96] = cv2.resize(frame[:25, 327:407], (96, 30))
            cv2.putText(crop, f'#{index}', (6, 52), 0, .5, (210, 255, 220), 1)
            cv2.putText(crop, f'{pts:.3f}s', (6, 76), 0, .5, (210, 255, 220), 1)
            crops[index] = crop
    finally:
        cap.release()
    return frames, trace, crops


def validate(frames):
    for index, gold, shop in STATES:
        hits = [f['frame'] for f in frames if f['gold'] == gold and f['shop'] == shop]
        if hits[:2] != [index, index + 1]:
            raise AssertionError((index, hits))
    # False blanks just before the two latter buys recover before the debit.
    for index, j, name, debit in [(48, 1, '格雷福斯', 50), (82, 2, '扎克', 85)]:
        false_blank, restored = frames[index-1:index+1]
        debited = frames[debit-1]
        if not (false_blank['shop'][j-1] == '-' and restored['shop'][j-1] == name
                and false_blank['gold'] == restored['gold'] == debited['gold'] + 4):
            raise AssertionError(index)


def crosscheck(reader):
    """Report matches, abstentions and errors on the previously labelled shops."""
    names = set(reader.portraits)
    amounts = {v for v, _ in reader.numbers}
    counts = Counter()
    rows = []
    for labels, folder in [('reference', 'frames'), ('extra_reference', 'holdout')]:
        for row in read(ROOT / 'vision' / (labels + '.json')):
            if not row.get('shop'):
                continue
            prediction, _ = reader.observe(load(DIR / folder / (row['id'] + '.png')))
            rows.append({'id': row['id'], 'prediction': prediction})
            for truth, pred in zip(row['shop'], prediction['shop'], strict=True):
                kind = 'empty' if truth == '-' else 'known_card' if truth in names else 'other_card'
                outcome = 'match' if truth == pred else 'unknown' if pred == '?' else 'error'
                counts[kind + '_' + outcome] += 1
            if row.get('gold') is not None:
                kind = 'known_gold' if row['gold'] in amounts else 'other_gold'
                outcome = ('match' if row['gold'] == prediction['gold'] else
                           'unknown' if prediction['gold'] is None else 'error')
                counts[kind + '_' + outcome] += 1
    return {'counts': dict(counts), 'rows': rows}


def main():
    reader = Reader()
    frames, trace, crops = extract(reader)
    validate(frames)
    check = crosscheck(reader)
    OUT.mkdir(exist_ok=True, parents=True)
    initial = {key: frames[0][key] for key in ('gold', 'shop')}
    save(OUT / 'stream.json', {'initial': initial, 'commands': COMMANDS, 'frames': frames})
    save(OUT / 'crosscheck.json', check)
    with (OUT / 'trace.csv').open('w', encoding='utf-8', newline='') as fp:
        writer = csv.writer(fp)
        writer.writerow(['frame', 'pts_s', 'gold', *[f'shop{j}' for j in range(1, 6)],
                         'best_mae', 'second_mae',
                         *[f'{key}{j}' for j in range(1, 6) for key in ('best', 'second')]])
        writer.writerows(trace)
    keep = [1, 8, 9, 10, 22, 23, 25, 26, 29, 30, 46, 47, 48, 49, 50, 51,
            62, 63, 74, 80, 82, 83, 85, 86]
    img(OUT / 'keyframes.png', np.vstack([np.hstack([crops[i], crops[j]])
                                         for i, j in zip(keep[::2], keep[1::2])]))
    save(OUT / 'evidence.json', {
        'source': SOURCES[CODE], 'start_pts': trace[0][1], 'end_pts': trace[-1][1],
        'reference_states': STATES, 'card_templates': CARDS, 'balance_templates': BALANCES,
        'source_sha256_from_manifest': {k: read(DIR / 'sources' / (v + '.json'))['sha256']
                                        for k, v in SOURCES.items()},
        'unknown_frames': [f['frame'] for f in frames if f['gold'] is None or '?' in f['shop']],
        'stream_sha256': sha256((OUT / 'stream.json').read_bytes()).hexdigest(),
    })
    print(len(frames), 'frames', check['counts'])


if __name__ == '__main__':
    main()
