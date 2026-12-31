"""Read the S19 countdown from recorded frames. Never infer the phase from digits."""

from functools import lru_cache
from pathlib import Path
import json
import cv2
import numpy as np

TEMPLATES = Path(__file__).with_name("countdown.json")


def crop(frame):
    h, w = frame.shape[:2]
    if (w, h) not in ((1920, 1080), (2048, 1152), (2560, 1440)):
        return None
    if w == 1920:
        return frame[6:31, 1116:1179]
    return cv2.warpAffine(
        frame,
        np.float32([[w / 1920, 0, 1116 * w / 1920], [0, h / 1080, 6 * h / 1080]]),
        (63, 25),
        flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
    )


def parts(tile):
    if tile is None:
        return None
    gray = cv2.cvtColor(tile, cv2.COLOR_BGR2GRAY)
    # Require an actual clock and chevron around the number.
    mask = gray >= 128
    if not (24 <= mask[:, 0:16].sum() <= 90 and 12 <= mask[:, 48:].sum() <= 60):
        return None
    mid = gray[:, 18:46]
    boxes = sorted(
        (x, y, w, h)
        for x, y, w, h, area in cv2.connectedComponentsWithStats(
            (mid > 123).astype(np.uint8)
        )[2][1:]
        if area >= 16
    )
    if len(boxes) not in (1, 2):
        return None
    rendered = []
    for i, (x, y, w, h) in enumerate(boxes):
        if not (11 <= h <= 19 and 4 <= w <= 13 and abs(y + h / 2 - 12) < 3):
            return None
        center = 14 if len(boxes) == 1 else 8 + 12 * i
        if abs(x + w / 2 - center) > 2.5:
            return None
        glyph = cv2.resize(
            mid[y : y + h, x : x + w], (9, 13), interpolation=cv2.INTER_AREA
        )
        rendered.append((glyph > 124).astype(np.uint8).flatten())
    return rendered


@lru_cache(maxsize=1)
def templates():
    bank = json.loads(TEMPLATES.read_text(encoding="utf-8"))
    return {
        int(k): np.asarray([[int(c) for c in row] for row in rows], dtype=np.uint8)
        for k, rows in bank.items()
    }


def clock_tile(frame):
    """Scale the small raw clock once, using pixel-aligned 4:3 boundaries."""
    if frame.shape[:2] == (1440, 2560):
        return cv2.resize(
            frame[8:44, 1488:1572], (63, 27), interpolation=cv2.INTER_AREA
        )[:25]
    return crop(frame)


def read_seconds(frame):
    glyphs = parts(clock_tile(frame))
    if not glyphs:
        return None
    value = 0
    for bits in glyphs:
        scores = sorted(
            (int(np.count_nonzero(samples != bits, axis=1).min()), d)
            for d, samples in templates().items()
        )
        if scores[0][0] > 17 or scores[1][0] - scores[0][0] < 4:
            return None
        value = value * 10 + scores[0][1]
    if value > 60 or (len(glyphs) == 2 and value < 10):
        return None
    return value


def consensus(native, resized):
    if native is None:
        return resized
    if resized is None or native == resized:
        return native
    return None


class RoundTimer:
    def __init__(self):
        self.last = None

    def observe(self, stage, phase, seconds, ms):
        # Require two readings. A lone tick or an overtime reset is never
        # permission to extend the planning window.
        prev = self.last
        self.last = None
        if (
            seconds is None
            or stage is None
            or phase not in ("prepare", "choice", "combat")
        ):
            return None
        self.last = (stage, phase, seconds, ms)
        if seconds <= 1:
            return 0
        if (
            prev
            and prev[:2] == (stage, phase)
            and 0 < ms - prev[3] <= 650
            and 0 <= prev[2] - seconds <= 1
        ):
            return max(0, seconds - 1)
        return None
