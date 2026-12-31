"""Lazy feature banks. Matching the patch-specific visible glyphs is mandatory."""

from functools import lru_cache
from pathlib import Path

import numpy as np
import cv2


@lru_cache(1)
def bank():
    with np.load(Path(__file__).with_name("hud_fifth.npz"), allow_pickle=False) as z:
        return {key: z[key] for key in z.files}


def anvils(frame, occupied=()):
    if frame.shape[:2] != (1152, 2048):
        return []
    strip = cv2.cvtColor(frame[765:865], cv2.COLOR_BGR2GRAY)
    found = []
    for i in range(9):
        p = f"b{i + 1}"
        if p in occupied:
            continue
        x = 439 + i * 129
        patch = strip[:, x - 49 : x + 49]
        if any(
            cv2.matchTemplate(patch, ref, cv2.TM_CCOEFF_NORMED).max() >= 0.86
            for ref in bank()["anvils"]
        ):
            found.append(p)
    from .anvil_lane import visible

    return sorted(set(found) | set(visible(frame, occupied)))


def alternate_xp(g, lv):
    data = bank()
    labels = data["labels"]
    mask = labels[:, 0] == lv
    if not np.any(mask):
        return None, None
    cap = int(labels[mask, 2][0])
    left = 20 if cap < 10 else 10
    den = g[:, left + 8 : 42]
    # The normal client can render a second, more antialiased /20.
    second_20 = (
        lv == 5
        and cap == 20
        and np.count_nonzero(
            den
            != np.unpackbits(
                np.frombuffer(
                    bytes.fromhex(
                        "0cf03809f87c0918660818c61808c31018c31018c31030c32030c32060c220c06660fc7c41fc18"
                    ),
                    dtype=np.uint8,
                )
            ).reshape(13, 24)
        )
        <= 12
    )
    if (
        np.min(
            np.count_nonzero(data["caps"][mask, :, : den.shape[1]] != den, axis=(1, 2))
        )
        > 12
        and not second_20
    ):
        return None, None
    num = g[:, left - 10 : left + 8]
    ranks = np.count_nonzero(data["nums"] != num, axis=(1, 2))
    i = ranks.argmin()
    n = int(labels[i, 1])
    if ranks[i] > 10 or ranks[labels[:, 1] != n].min() - ranks[i] < 6 or n >= cap:
        return None, None
    return n, cap
