"""Small ROI checks for the 2400 x 1350 HUD projected to 2048 x 1152.

Local templates only, no window access. Blank samples, other scalings and obscured glyphs
yield None; a red bar on a neutral monster does not prove combat.
"""

from __future__ import annotations
from functools import lru_cache
from pathlib import Path
from math import isfinite
import cv2
import numpy as np
from standings.reader import bank, number, strip

_LABEL = np.unpackbits(
    np.frombuffer(
        bytes.fromhex(
            "040000063fe00e3fe00c3fe01c0ce0198ce0398cc07f8cf87f1df83e1cf80e1c381f9e383f9e303f1f70383be001b1e007f1e03ff3f03cf7f830ef3c004618000000"
        ),
        dtype=np.uint8,
    )
).reshape(22, 24)
_DIGITS = {
    2: "000007c00ff01cf8387838383c3838380070007000e001c0038007000f081ffc3ffc00000000",
    3: "00001ff81ff818f000e000c00180038007e007f000780038003818383c781ff00fc000000000",
    4: "000001e001f003f003f0077006700e700c701c7018703ff87ffc3ff80070007000f000000000",
    5: "00000ff80ff81ff01c001c001c001f801fe00ff000780038003818383c783ff00fc000000000",
    6: "000001f003e007800f000e001fe01ff03ff83c38383c381c381c3c381e380ff007e000000000",
    7: "00001ffc3ffc303800380070007000e000e000c001c001c00380038007800780078000000000",
    9: "000007c00ff01ef838783838383c383c383c1e781ff80ff8007000f001e003c00f8000000000",
    8: "000003c00ff01c781c381c381c381e700fe007f01ef83838383c383c3c381ff007c000000000",
}
_MASKS = {
    k: np.unpackbits(np.frombuffer(bytes.fromhex(v), dtype=np.uint8)).reshape(19, 16)[
        :, :15
    ]
    for k, v in _DIGITS.items()
}
# Alternative glyph when the panel shifts up and right by a subpixel.
_FIVE_SHIFT = np.unpackbits(
    np.frombuffer(
        bytes.fromhex(
            "1ff01ff01c201c00180018001e001fc01ff000f000780078003838707cf03fe00fc000000000"
        ),
        dtype=np.uint8,
    )
).reshape(19, 16)[:, :15]
_FOUR_SHIFT = np.unpackbits(
    np.frombuffer(
        bytes.fromhex(
            "01e003e003e007e006e006e00ce01ce018e018e038e07ff87ff800e000e000e000f000000000"
        ),
        dtype=np.uint8,
    )
).reshape(19, 16)[:, :15]
_ROWS = np.arange(81)[:, None]
_COLS = (69 + np.rint((40 - _ROWS) * 0.667).astype(np.int32)) + np.arange(-8, 38)[
    None, :
]


def _bits(value):
    return np.unpackbits(np.frombuffer(bytes.fromhex(value), dtype=np.uint8)).reshape(
        13, -1
    )


# The denominator is part of the observed fraction. No level lookup alone
# can establish this cap; even an identical level can use a different patch.
_DENOM = {
    2: (2, _bits("09e019f01030101810182010203020302060404040c041fc43fc")),
    3: (4, _bits("081018101830107010f02190219823fc23fc4010401040104010")),
    4: (8, _bits("08f019f811181308119821f821f82398230c430c431841f880f0")),
    5: (
        18,
        _bits(
            "08203c08607e0860460860c218606610607e10607e1060e63060c32060c32060c660607e40603c"
        ),
    ),
    6: (
        34,
        _bits(
            "00f00408f80408180c08181c18183c1038641078661018ff3008ff20080420180461f80440e004"
        ),
    ),
    7: (
        58,
        _bits(
            "00f83c08f07e0880460880c218806610e07e10f87e1018e6300cc3200cc32018c661f87e60e03c"
        ),
    ),
    8: (
        66,
        _bits(
            "08000408300c08701808e03018c03011c06011f87e31dc76218cc3218c43218c6360fc7e40703c"
        ),
    ),
}
_ONES = {
    0: _bits("387cc4c6c686868686c6c47c38"),
    2: _bits("70f88c0c040c0c181830607efe"),
    4: _bits("00060e1e3e266effff06060606"),
    6: _bits("081c38306078fee7c3c3677e1c"),
    8: _bits("3c7ee7c3e67e7ee7c3c3c77e3c"),
}
_TENS = [
    (1, _bits("18181818181818181818181818")),
    (1, _bits("080c0c0c0c0c0c0c0c0c0c0c08")),
    (2, _bits("3c7e4603030206040c18303f7f")),
    (3, _bits("3c3e0603060e0e060303067e3c")),
    (5, _bits("3e7e606060783c06060206fe78")),
]
_EXTRA_CAPS = {
    7: _bits(
        "08f81c08f87e08c06708804318806310e07610f87e301c7e200cc3200cc3201cc361f87e41f03c"
    ),
    8: _bits(
        "08000808301c08603808c03018c06011f07811f8fe118cc6318cc3218cc3218c6660f87e40701c"
    ),
}
_EXTRA_ONES = {
    0: [_bits("387ceec6c6838383c2c6c67c38"), _bits("1c7e66c3c3c3c3c3c3c2667e18")],
    2: [_bits("78fc8e0606060c0c1810307fff")],
    4: [_bits("000c0c1c3c6cccfeff0c0c0c0c")],
    6: [_bits("0818306060f8fcc6c6c6c67c38")],
}


def _xp(f, lv):
    if lv not in _DENOM:
        return None, None
    cap, mask = _DENOM[lv]
    q = 444 if lv < 5 else 434
    g = f[948:961, 424:476].min(2) > 94
    from .fifth_features import alternate_xp

    alt = alternate_xp(g, lv)
    if alt[0] is not None:
        return alt
    left = q - 424
    visible = g[:, left + 8 : left + 8 + mask.shape[1]]
    if np.count_nonzero(visible != mask) > 14 and (
        lv not in _EXTRA_CAPS or np.count_nonzero(visible != _EXTRA_CAPS[lv]) > 14
    ):
        return None, None
    tens = 0
    if g[:, :left].sum() >= 4:
        if lv < 5:
            return None, None
        distance, tens = min(
            (np.count_nonzero(g[:, :8] != shape), k) for k, shape in _TENS
        )
        if distance > 8:
            return None, None
    sample = g[:, left : left + 8]
    scores = sorted(
        (
            min(
                np.count_nonzero(sample != shape)
                for shape in (primary, *_EXTRA_ONES.get(k, ()))
            ),
            k,
        )
        for k, primary in _ONES.items()
    )
    if scores[0][0] > 9 or scores[1][0] - scores[0][0] < 7:
        return None, None
    amount = 10 * tens + scores[0][1]
    return (amount, cap) if amount < cap else (None, None)


@lru_cache(1)
def _gold_corner():
    return cv2.imdecode(
        np.fromfile(Path(__file__).with_name("badge_corner.png"), np.uint8), 0
    )


def own_health(f):
    """Read the player's own large badge only; never guess placement."""
    if (
        not isinstance(f, np.ndarray)
        or f.dtype != np.uint8
        or f.shape != (1152, 2048, 3)
    ):
        return None
    panel = cv2.cvtColor(strip(f), cv2.COLOR_BGR2GRAY)
    scores = cv2.matchTemplate(panel[:, 79:104], bank()["badge"], cv2.TM_CCOEFF_NORMED)
    alt = cv2.matchTemplate(panel[:, 79:104], _gold_corner(), cv2.TM_CCOEFF_NORMED)
    if alt.max() >= 0.76:
        scores = np.maximum(scores, alt)
    _, score, _, (x, y) = cv2.minMaxLoc(scores)
    if score < 0.56 or abs(x - 3) > 1:
        return None
    # Reject duplicated badges, masked UI and half-visible numbers at edges.
    scores[max(0, y - 20) : y + 21] = 0
    if scores.max() >= score - 0.075:
        return None
    hp = number(panel[y + 9 : y + 29, 96 + x : 135 + x], "me")
    return hp if type(hp) is int and 0 <= hp <= 100 else None


class HealthGate:
    """One gate per game. Only fill missing health on a second fresh frame."""

    def __init__(self):
        self.last = None
        self.since = None
        self.value = None

    def observe(self, f, pts_ms):
        if (
            type(pts_ms) not in (int, float)
            or not isfinite(pts_ms)
            or pts_ms < 0
            or self.last is not None
            and pts_ms <= self.last
        ):
            return None
        hp = own_health(f)
        if (
            self.last is None
            or pts_ms - self.last > 650
            or hp is None
            or hp != self.value
        ):
            self.since = pts_ms
        self.last = pts_ms
        self.value = hp
        return hp if pts_ms - self.since >= 70 else None


_TEN = np.unpackbits(
    np.frombuffer(
        bytes.fromhex(
            "0000000000000000001c00f0003c03f8007c07fc00fc071c00fc0e1e001c0e0e001c0e0e001c0e0e001c0e0e001c0e0e001c0e0e001c0e0e001c0f0e001c079c001c07f8003e01f0000000000000000000000000"
        ),
        dtype=np.uint8,
    )
).reshape(21, 32)


def _level(f):
    if np.count_nonzero((f[946:967, 292:324].min(2) > 120) != _TEN) <= 22:
        tile = (f[941:971, 306:352].min(2) > 125).astype(np.uint8)
        _, peak, _, (x, y) = cv2.minMaxLoc(
            cv2.matchTemplate(tile, _LABEL, cv2.TM_CCORR_NORMED)
        )
        if peak >= 0.88 and abs(x - 18) <= 1 and abs(y - 4) <= 1:
            return 10
    tile = (f[941:971, 306:338].min(2) > 125).astype(np.uint8)
    _, m, _, (dx, dy) = cv2.minMaxLoc(
        cv2.matchTemplate(tile, _LABEL, cv2.TM_CCORR_NORMED)
    )
    if m < 0.88:
        return None
    dx -= 4
    dy -= 4
    d = f[947 + dy : 966 + dy, 296 + dx : 311 + dx].min(2) > 120
    for n, shape in _MASKS.items():
        if np.count_nonzero(shape != d) <= 15:
            return n
    if np.count_nonzero(_FIVE_SHIFT != d) <= 15:
        return 5
    if np.count_nonzero(_FOUR_SHIFT != d) <= 15:
        return 4
    img = d.astype(np.uint8)
    contours, h = cv2.findContours(img, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if h is None or not 56 <= np.count_nonzero(d) <= 165:
        return None
    holes = [
        cv2.boundingRect(c)
        for c, t in zip(contours, h[0])
        if t[3] >= 0 and cv2.contourArea(c) >= 8
    ]
    if (
        len(holes) == 2
        and min(y for _, y, _, _ in holes) < 7
        and max(y for _, y, _, _ in holes) > 7
    ):
        return 8
    if len(holes) == 1:
        x, y, w, ht = holes[0]
        if not 4 <= w <= 9 or not 4 <= ht <= 10:
            return None
        if y >= 7 and d[5:8, 2:7].sum() >= 5 and d[4:7, 10:13].sum() <= 3:
            return 6
        if y < 6 and d[9:13, 9:14].sum() >= 6 and d[8:11, 2:6].sum() < 5:
            return 9
    if (
        not holes
        and d[1:5, 2:13].sum() > 21
        and d[6:10, 7:13].sum() >= 6
        and d[10:17, 2:8].sum() >= 9
        and d[9:17, 10:14].sum() <= 2
        and d[6:10, 1:5].sum() == 0
    ):
        return 7
    return None


def _clash(f):
    # Look for both teams' thin, dark-bordered health bars in the shared
    # center. During the final transition, colors alone are inconclusive.
    patch = f[240:708:2, 480:1580]

    def marked(low, high):
        mask = cv2.inRange(patch, low, high)
        runs = cv2.erode(mask, np.ones((1, 15), np.uint8))
        loc = cv2.findNonZero(runs)
        if loc is None or len(loc) > 4000:
            return []
        xs, ys = loc[:, 0].T
        valid = (ys >= 2) & (ys + 4 < len(patch))
        y, x = ys[valid], xs[valid]
        # A compressed or subpixel-aligned border may occupy either
        # neighboring row. Require the dark outlines on both sides.
        top = (patch[y - 1, x].max(1) < 92) | (patch[y - 2, x].max(1) < 92)
        bottom = (patch[y + 3, x].max(1) < 95) | (patch[y + 2, x].max(1) < 95)
        return y[top & bottom]

    red = marked((0, 0, 95), (49, 52, 255))
    if len(red) < 12:
        return False
    green = marked((0, 126, 0), (51, 255, 110))
    return (
        len(green) >= 12
        and np.max(red) >= 35
        and (
            np.max(red) + 22 > np.min(green)
            or np.max(red) - np.min(red) >= 47
            or np.max(red) >= 116
        )
    )


def _phase(f):
    bar = f[49:54, 1238:1253]
    if ((bar[:, :, 0] > 141) & (bar[:, :, 1] > 141) & (bar[:, :, 2] < 122)).sum() < 50:
        return None
    # Rectify the slanted separator in the large board population fraction.
    gray = cv2.cvtColor(f[251:332, 1000:1160], cv2.COLOR_BGR2GRAY)
    stripes = gray[_ROWS, _COLS]
    left = stripes[:, 0:6].mean(1) - stripes[:, 10:16].mean(1)
    right = stripes[:, 39:45].mean(1) - stripes[:, 30:36].mean(1)
    evidence = np.count_nonzero((left >= 10) & (right >= 10))
    bright = np.count_nonzero((left <= -15) & (right <= -15))
    if evidence >= 44 or bright >= 44:
        return "prepare"
    if max(evidence, bright) < 20 and _clash(f):
        return "combat"
    return None


def read(frame_2048x1152):
    f = frame_2048x1152
    if (
        not isinstance(f, np.ndarray)
        or f.dtype != np.uint8
        or f.shape != (1152, 2048, 3)
    ):
        return dict(level=None, phase=None, xp=None, xp_needed=None)
    lv = _level(f)
    xp, cap = _xp(f, lv)
    return dict(level=lv, phase=_phase(f) if lv else None, xp=xp, xp_needed=cap)
