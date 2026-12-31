"""Closed vocabulary for the S19 Chinese shop name strip, BGR frames only.

Names are matched as a whole. The two Akali forms have identical text and
are deliberately excluded. The bank records (trial, seconds, slot) per row.
"""

from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

BANK = Path(__file__).with_suffix(".npz")
SIZES = {(1080, 1920), (1152, 2048), (1440, 2560)}
# The green channel separates pale text from both purple and gold name bars.
INK = np.clip((np.arange(256, dtype=np.float32) - 119) / 95, 0, 1)


def strip(frame, slot):
    h, w = frame.shape[:2]
    x = 484 + round((slot - 1) * 202.5)
    a = frame[
        round(1046 * h / 1080) : round(1068 * h / 1080),
        round(x * w / 1920) : round((x + 144) * w / 1920),
        1,
    ]
    if a.shape != (22, 144):
        a = cv2.resize(a, (144, 22), interpolation=cv2.INTER_AREA)
    return cv2.LUT(a, INK)


def _pool(a):
    row = cv2.resize(a[:, :134], (67, 11), interpolation=cv2.INTER_AREA)
    return row.ravel() / max(cv2.norm(row), 1.0)


@lru_cache(maxsize=1)
def bank():
    with np.load(BANK, allow_pickle=False) as data:
        names = data["names"].tolist()
        ink = INK[data["green"]]
    return names, np.stack([_pool(a) for a in ink]), ink


def read_names(frame, slots):
    """Return only confident names, keyed by 1-based slot. No prior-frame reuse."""
    if (
        not slots
        or frame.shape[:2] not in SIZES
        or frame.shape[2:] != (3,)
        or frame.dtype != np.uint8
    ):
        return {}
    samples = {}
    for i in slots:
        if 1 <= i <= 5:
            a = strip(frame, i)
            if 40 <= cv2.countNonZero((a > 0.53).astype(np.uint8)) <= 1200:
                samples[i] = a
    if not samples:
        return {}
    names, refs, ink = bank()
    # Compare all requested slots against all full names in one matrix product.
    probes = np.stack(
        [
            _pool(a[:, x : x + 134])
            for a in (
                cv2.copyMakeBorder(b, 0, 0, 4, 0, cv2.BORDER_CONSTANT)
                for b in samples.values()
            )
            for x in range(1, 8)
        ]
    )
    scores = cv2.gemm(probes, refs, 1, None, 0, flags=cv2.GEMM_2_T)
    out = {}
    for (slot, a), row in zip(
        samples.items(), scores.reshape(len(samples), 7, -1).max(1)
    ):
        j = int(row.argmax())
        if row[j] < 0.85 or row[j] - np.partition(row, -2)[-2] < 0.055:
            continue
        name = names[j]
        # Recheck at native glyph resolution, including trailing whitespace.
        # A suffix or a partly covered last glyph must not turn into a purchase.
        padded = cv2.copyMakeBorder(a, 1, 1, 4, 0, cv2.BORDER_CONSTANT)
        ref = ink[j, :, :134]
        sims = cv2.matchTemplate(padded, ref, cv2.TM_CCORR_NORMED)[:, :9]
        _, score, _, (x, y) = cv2.minMaxLoc(sims)
        if score < 0.83:
            continue
        crop = padded[y : y + 22, x : x + 134]
        end = 4 + round(len(name) * 16.6) - 9 * name.count("·")
        if cv2.norm(crop[:, end + 2 :]) > 5.0:
            continue
        if any(
            cv2.norm(crop[:, s : s + 16]) < 0.58 * cv2.norm(ref[:, s : s + 16])
            for s in range(3, end - 7, 17)
        ):
            continue
        out[slot] = name
    return out
