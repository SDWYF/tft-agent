"""Read printed XP from archived 2048 x 1152 HUD frames, with abstention."""

from functools import lru_cache

import numpy as np

from .fifth_features import bank
from .hud_2400 import _xp, _level, _TENS

# Single glyphs reviewed against the archived odd-XP game. No stage/time lookup.
_ODD = {
    1: "10181818181818181818181818",
    3: "787c06060e1c1c0e06060efc78",
    5: "7c7c606060787c06060606fe78",
    7: "ff7f06060c0c0c181830306000",
    9: "3c7ec6c3c3e77f1e060c183000",
}
_DEN20 = (
    "08e03809f87c0918660818c21808c31018c31018c31030c33030c32060c220c06620fc7c41fc18"
)


def bits(text):
    return np.unpackbits(np.frombuffer(bytes.fromhex(text), np.uint8)).reshape(13, -1)


@lru_cache(1)
def references():
    b = bank()
    ones = [
        (int(label[1]) % 10, tile[:, 10:18])
        for label, tile in zip(b["labels"], b["nums"])
    ]
    ones.extend((n, bits(v)) for n, v in _ODD.items())
    tens = list(_TENS)
    tens.extend(
        (int(label[1]) // 10, tile[:, :8])
        for label, tile in zip(b["labels"], b["nums"])
        if label[1] >= 10
    )
    caps = {}
    for label, tile in zip(b["labels"], b["caps"]):
        cap = int(label[2])
        caps.setdefault(cap, []).append(tile[:, : 14 if cap < 10 else 24])
    caps[20].append(bits(_DEN20))
    return ones, tens, caps


def digit(tile, examples):
    distances = {}
    for n, ref in examples:
        distances[n] = min(distances.get(n, 999), np.count_nonzero(tile != ref))
    first, second = sorted((score, n) for n, score in distances.items())[:2]
    return first[1] if first[0] <= 9 and second[0] - first[0] >= 5 else None


def from_crop(crop, level):
    """Accept only a visible slash and denominator. 9 and 8 can both show /68."""
    if level not in range(2, 10) or crop.shape != (13, 42, 3) or crop.dtype != np.uint8:
        return None
    ones, tens, caps = references()
    g = crop.min(2) > 94
    cap = {2: 2, 3: 6, 4: 10, 5: 20, 6: 36, 7: 60, 8: 68, 9: 68}[level]
    offset = 10 if cap >= 10 else 20
    suffix = g[:, offset + 8 :]
    if min(np.count_nonzero(suffix != ref) for ref in caps[cap]) > 12:
        return None
    high = g[:, offset - 10 : offset - 2]
    tens_value = 0 if not high.any() else digit(high, tens)
    units = digit(g[:, offset : offset + 8], ones)
    if tens_value is None or units is None:
        return None
    value = tens_value * 10 + units
    return (value, cap) if value < cap else None


def read_frame(frame, level):
    if (
        not isinstance(frame, np.ndarray)
        or frame.shape != (1152, 2048, 3)
        or frame.dtype != np.uint8
    ):
        return None
    if level is None or _level(frame) != level:
        return None
    old, cap = _xp(frame, level)
    v = from_crop(frame[948:961, 424:466], level)
    if old is None:
        return v
    if v is not None and (old, cap) != v:
        return None
    return old, cap
