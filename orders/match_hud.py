"""Read a trial screenshot without a window or input adapter.

Pass native BGR frames to read(), or keep a MatchHUD per ordered image stream.
Only shop_changed uses history. Bars are observations in the 852×480 grid,
never a substitute for an obscured population digit.
"""

from __future__ import annotations

from functools import lru_cache

import cv2
import numpy as np

from vision.frames import DIR, ROOT, load, read as read_json
from .board_vision import ncc
from .engine import NEED
from .hud_reader import _Bank, _middle
from .stream_vision import StreamReader, _bank
from .trial_hud import BASE, _crop, _patch
from .trial_reader import resize, sample


def _small_panel(f):
    # Preserve exactly the same resampling grid as the reviewed 852×480 stills.
    a = cv2.resize(f[936:972, :512], (213, 15), interpolation=cv2.INTER_AREA)
    return cv2.cvtColor(a, cv2.COLOR_BGR2GRAY)


def _gray(f):
    return cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)


# One byte per row of each 8×13 binary glyph, aligned on its ink bounds.
# Reviewed crops: trial29 and the 1-5 (4/6, 2/10), 1-7 (0/20),
# 2-1 (8/36), 2-2 (2/60) captures. Different columns shift antialiasing.
_XP = {
    "0": (0x3C7E67C3C3C3C3C3C363663E18,),
    "1": (0x18181818181818181818181810,),
    "2": (
        0x78FC8E0606060C1C183070FFFF,
        0x7CFE86060606060C1838307F7F,
        0xF8FC8C06060C0C18183060FFFE,
    ),
    "3": (0x787C0E060C3C3C0E0606CCFC30,),
    "4": (0x060E0E1E3666C6FFFF06040604,),
    "6": (0x0C1C3830607CFEE3C3E3633E1C, 0x081C306060F8FEC6C3C2E67C18),
    "8": (0x3E7F63C3637E7E63C3C3E77E1C,),
    "/": (0x0C080818181010302020606040, 0x040C0C08081810103030202020),
}


def _experience(f, level):
    """Check the printed fraction against the independent progress bar."""
    if level not in NEED or not NEED[level]:
        return None
    mask = (_gray(f[947:965, 410:469]) > 103).astype(np.uint8)
    letters = []
    for x, y, w, h, area in sorted(
        cv2.connectedComponentsWithStats(mask)[2][1:].tolist()
    ):
        if area < 3:
            continue
        # JPEG recompression of a projected frame can lose one slash pixel.
        if not (2 <= w <= 8 and (h == 13 or (h == 12 and w in (4, 5)))):
            return None
        a = np.zeros((13, 8), np.uint8)
        left = (8 - w) // 2
        a[:h, left : left + w] = mask[y : y + h, x : x + w]
        code = int.from_bytes(np.packbits(a).tobytes(), "big")
        ranked = sorted(
            (min((code ^ t).bit_count() for t in variants), digit)
            for digit, variants in _XP.items()
        )
        if ranked[0][0] > 11 or ranked[1][0] - ranked[0][0] < 4:
            return None
        letters.append(ranked[0][1])
    num, _, den = "".join(letters).partition("/")
    if not num.isdecimal() or den != str(NEED[level]) or int(num) >= NEED[level]:
        return None
    b, g, r = cv2.split(f[977:979, 298:496].astype(np.int16))
    bar = np.where((b > 120) & (g > 110) & (b - r > 40))[1]
    length = int(bar.max()) + 1 if bar.size else 0
    if abs(length - 198 * int(num) / NEED[level]) <= 1.5:
        return int(num)


def _glyph(g, height):
    """Normalize ink bounds, excluding the neighbouring dash and icon."""
    x, y, w, h = cv2.boundingRect((g > 112).astype(np.uint8))
    if h < height or w < 2 or g.max() < 145:
        return None
    return cv2.resize(g[y : y + h, x : x + w], (16, 22))


@lru_cache(maxsize=1)
def _gold_templates():
    # Split reviewed single- and double-digit prices into individual glyphs.
    # This also recognizes balances absent as whole numbers from the bank.
    digits = []
    for n, patch in _bank().shop.numbers:
        parts = (
            [(n, patch[:, 2:11])]
            if n < 10
            else [(n // 10, patch[:, :7]), (n % 10, patch[:, 7:])]
        )
        for digit, tile in parts:
            x, y, w, h = cv2.boundingRect((tile > 110).astype(np.uint8))
            digits.append((digit, cv2.resize(tile[y : y + h, x : x + w], (12, 16))))
    coin = _gray(sample(18)[945:969, 993:1019])
    return _Bank(digits), coin


def _small_digit(ink):
    bank, _ = _gold_templates()
    glyph = cv2.resize(ink, (12, 16))
    glyph = cv2.GaussianBlur(glyph, (5, 5), 0.85)
    digit, score, gap = bank.top(glyph, 0, 0)
    # At lower resolutions a 0 or an 8 can lose its counters. Check them
    # independently in the original crop before accepting a weaker match.
    if digit in (0, 8):
        mask = np.pad((ink <= 121).astype(np.uint8), 1, constant_values=1)
        holes = cv2.connectedComponentsWithStats(mask, connectivity=4)[2][2:]
        holes = holes[holes[:, 4] >= 6]
        if (
            digit == 8
            and score >= 0.58
            and gap >= 0.07
            and len(holes) == 2
            and holes[0, 1] < ink.shape[0] // 2 < holes[1, 1]
        ):
            return digit
        if (
            digit == 0
            and score >= 0.68
            and gap >= 0.15
            and len(holes) == 1
            and holes[0, 3] >= 9
        ):
            return digit
    elif score >= 0.73 and gap >= 0.13:
        return digit


def gold_of(frame) -> int | None:
    """Read a one-, two- or three-digit trial balance. No history or OCR service."""
    if not isinstance(frame, np.ndarray) or frame.dtype != np.uint8:
        raise ValueError("需要 BGR uint8 帧")
    if frame.shape == (1440, 2560, 3):
        tile = cv2.resize(
            frame[1170:1215, 1200:1340], (112, 36), interpolation=cv2.INTER_AREA
        )
    elif frame.shape == (1152, 2048, 3):
        tile = frame[936:972, 960:1072]
    else:
        raise ValueError("需要 2048×1152 或 2560×1440 的 BGR 帧")
    g = _gray(tile)
    bw = (g > 121).astype(np.uint8)
    bw[:8] = bw[34:] = 0
    bw[:, :12] = bw[:, 100:] = 0
    boxes = sorted(
        (int(x), int(y), int(w), int(h))
        for x, y, w, h, area in cv2.connectedComponentsWithStats(bw)[2][1:]
        if area >= 8
    )
    n = len(boxes) - 1
    if not 1 <= n <= 3:
        return None
    _, coin = _gold_templates()
    # Centered text shifts the coin left by half a glyph for each extra
    # digit. A covered leading/trailing digit must not become a smaller sum.
    cx = 44 - 7 * n
    if abs(boxes[0][0] - cx) > 2 or ncc(g[9:33, cx - 4 : cx + 22], coin) < 0.81:
        return None
    value = 0
    for j, (x, y, w, h) in enumerate(boxes[1:]):
        if not (6 <= w <= 14 and 15 <= h <= 18 and 12 <= y <= 15):
            return None
        if abs(x + w / 2 - (cx + 31 + 14 * j)) > 2.5:
            return None
        digit = _small_digit(g[y : y + h, x : x + w])
        if digit is None or (n > 1 and j == 0 and digit == 0):
            return None
        value = 10 * value + digit
    return value


class _Templates:
    def __init__(self):
        self.swords = _patch(resize(load(BASE / "live_947325334855.jpg")), "button")
        self.sale = _gray(sample(31)[1044:1080, 972:1018])
        still = sample(15)
        self.landmarks = [
            (x, y, still[y:v, x:u].copy())
            for x, y, u, v in (
                (6, 0, 54, 44),
                (1730, 0, 1848, 41),
                (285, 946, 293, 1104),
                (1510, 937, 1588, 988),
            )
        ]
        levels, glyphs = [], []
        self.population = []
        for row in read_json(ROOT / "vision" / "reference.json"):
            if row.get("level"):
                g = _gray(load(DIR / "frames" / (row["id"] + ".png")))
                levels.append((row["level"], g[393:404, 122:130]))
                if row["board"] == f"{row['level']}/{row['level']}":
                    self.population.append((row["level"], _middle(g)))
                if row["round"][0] != "1":
                    for j, x in ((0, 340), (2, 349)):
                        a = _glyph(g[3:13, x : x + 6], 6)
                        if a is not None:
                            glyphs.append((int(row["round"][j]), a))
        digits = []
        self.labels = []
        self.xp = []
        self.icons = []
        for i, lv, value, digit in [
            (3, 1, 0, 1),
            (15, 1, 0, 1),
            (18, 2, 0, 2),
            (25, 3, 0, 3),
            (29, 3, 2, 4),
        ]:
            f = sample(i)
            levels.append((lv, _small_panel(f)[3:14, 122:130]))
            self.labels.append(_patch(f, "label"))
            self.xp.append((lv, value, _patch(f, "xp")))
            if digit == 1:
                self.icons.append(_gray(f[4:32, 730:754]))
            tile = _gray(f[8:30, 781:794])
            digits.append((digit, tile))
            glyphs.append((digit, _glyph(tile, 14)))
        self.levels = _Bank(levels)
        self.digits = _Bank(digits)
        self.glyphs = _Bank(glyphs)
        for i, lv in ((11, 1), (23, 2), (28, 3), (29, 3)):
            g = _gray(cv2.resize(sample(i), (852, 480), interpolation=cv2.INTER_AREA))
            self.population.append((lv, _middle(g)))
        # Optional reviewed full-board crops, including the night arena.
        # Only the digit templates are retained, never the associated state.
        for filename, lv in (
            ("947328450000.jpg", 5),
            ("947328697748.jpg", 6),
            ("947328813603.jpg", 7),
        ):
            path = ROOT / "work" / "match" / filename
            if path.is_file() and path.stat().st_size:
                frame = load(path)
                if frame is not None and frame.shape == (1440, 2560, 3):
                    detail, valid = self._population_patch(resize(frame))
                    self.population.append((lv, detail * valid))
        aug = _gray(load(DIR / "frames" / "p9356.png"))
        gear = _gray(load(DIR / "frames" / "p9465.png"))
        self.aug_header = aug[78:102, 387:465].copy()
        self.aug_switch = aug[426:458, 377:475].copy()
        self.gear_header = gear[365:381, 348:504].copy()
        self.gear_edges = gear[381:445, 687:710].copy()

    @staticmethod
    def _population_patch(f):
        panel = cv2.resize(
            f[228:348, 512:1536], (426, 50), interpolation=cv2.INTER_AREA
        )
        g = _gray(panel)[2:47, 179:295].astype(np.float32)
        # Estimate the local arena brightness from visible pixels only. In
        # particular, do not include the dark edges of a model or a health bar.
        mask = (g > 161).astype(np.float32)

        def blur(a):
            return cv2.GaussianBlur(a, (19, 19), 4)

        average = blur(mask * g) / np.maximum(blur(mask), 1e-5)
        detail = np.clip(g - average, -22, 22)[5:40, 9:109]
        valid = cv2.erode(mask, np.ones((3, 3), np.uint8))[5:40, 9:109] > 0
        return detail, valid

    def full_count(self, f, level):
        """Both observed digits must agree, even when a monster covers part of one."""
        detail, valid = self._population_patch(f)
        for x, y in ((0, 38), (60, 100)):
            visible = valid[:, x:y]
            if visible.mean() < 0.34:
                return None
            bank = _Bank([(v, a[:, x:y][visible]) for v, a in self.population])
            digit = bank.top(detail[:, x:y][visible], 0.63, 0.14)[0]
            if digit != level:
                return None
        return level

    def choice(self, f):
        g = _gray(cv2.resize(f, (852, 480), interpolation=cv2.INTER_AREA))
        if (
            ncc(g[78:102, 387:465], self.aug_header) > 0.80
            and ncc(g[426:458, 377:475], self.aug_switch) > 0.80
        ):
            return "augment"
        if (
            ncc(g[353:398, 346:506], self.gear_header) > 0.81
            and ncc(g[370:456, 685:712], self.gear_edges) > 0.60
        ):
            return "equipment"

    def read_level(self, f):
        panel = _patch(f, "label")
        if max(ncc(panel, t) for t in self.labels) < 0.95:
            return None, None
        level = self.levels.top(_small_panel(f)[3:14, 122:130], 0.953, 0.035)[0]
        patch = _patch(f, "xp")
        matches = {v for lv, v, t in self.xp if lv == level and ncc(patch, t) > 0.98}
        return level, matches.pop() if len(matches) == 1 else _experience(f, level)

    def _digit(self, tile):
        if int(tile.max()) - int(tile.min()) < 48:
            return None
        value = self.digits.top(tile, 0.91, 0.08)[0]
        if value is not None:
            return value
        normalized = cv2.normalize(tile, None, 30, 190, cv2.NORM_MINMAX)
        x, y, w, h = cv2.boundingRect((normalized > 121).astype(np.uint8))
        if 6 <= w <= 13 and 14 <= h <= 18:
            digit = _small_digit(normalized[y : y + h, x : x + w])
            if digit is not None:
                return digit
        glyph = _glyph(normalized, 14)
        if glyph is not None:
            return self.glyphs.top(glyph, 0.79, 0.095)[0]

    def read_round(self, f):
        # The round strip can slide horizontally when the game changes stages.
        band = _gray(f[:36, 580:1032])
        score, x = max(
            (float(scores.max()), int(scores.argmax()))
            for icon in self.icons
            for scores in [
                cv2.matchTemplate(band[4:32, :370], icon, cv2.TM_CCOEFF_NORMED)
            ]
        )
        if score < 0.92:
            return None
        dash = band[18:24, x + 43 : x + 51]
        if np.count_nonzero(dash > int(np.median(dash)) + 35) < 7:
            return None
        a, b = [self._digit(band[8:30, x + k : x + k + 13]) for k in (31, 51)]
        if not a or not b:
            return None
        # Two-digit rounds move the centered icon left by six pixels. Do
        # not return the first digit if the rest is obscured or unreadable.
        tail = band[8:30, x + 64 : x + 77]
        if np.count_nonzero(tail > int(np.median(tail)) + 35) >= 8:
            last = self._digit(tail)
            if last is None:
                return None
            b = b * 10 + last
        elif x == 144:
            return None
        return f"{a}-{b}"

    def combat(self, f):
        fill = _crop(f, "button_fill")
        return bool(
            np.max(np.abs(fill.mean(axis=(0, 1)) - 33)) < 8
            and ncc(_patch(f, "button"), self.swords) > 0.94
        )

    def selling(self, f):
        # Large combat effects can hide the highlighted grid pattern.
        return bool(
            ncc(_gray(f[1044:1080, 972:1018]), self.sale) > 0.84
            and f[1000:1120:6, 355:820:6].std() < 7
            and f[1000:1120:6, 1090:1520:6].std() < 7
        )

    def hud_votes(self, f):
        return sum(
            ncc(f[y : y + t.shape[0], x : x + t.shape[1]], t) > 0.89
            for x, y, t in self.landmarks
        )


@lru_cache(maxsize=1)
def _templates():
    return _Templates()


def read_round(frame) -> str | None:
    """Read only the round strip, including two-digit trial waves."""
    if not isinstance(frame, np.ndarray) or frame.dtype != np.uint8:
        raise ValueError("需要 BGR uint8 帧")
    if frame.shape == (1440, 2560, 3):
        band = cv2.resize(frame[:45, :1290], (1032, 36), interpolation=cv2.INTER_AREA)
        return _templates().read_round(band)
    return _templates().read_round(resize(frame))


class MatchHUD:
    def __init__(self):
        self.stream = StreamReader()
        self._shop = None

    def reset(self):
        self.stream.reset()
        self._shop = None

    def read(self, frame):
        if not isinstance(frame, np.ndarray) or frame.dtype != np.uint8:
            raise ValueError("需要 2048×1152 或 2560×1440 的 BGR uint8 帧")
        f = resize(frame)
        out = self.stream.read(f)
        t = _templates()
        level, xp = t.read_level(f)
        rnd = t.read_round(f)
        if not out["dragging"] and t.selling(f):
            out.update(dragging=True, shop=["?"] * 5)
        phase = "unknown"
        choice = t.choice(f) if not out["button"] or level is None else None
        # At night the board changes colour. Keep the original ready gate
        # intact, and verify independent static UI features for observation.
        out["hud_votes"] = t.hud_votes(f)
        visible = out["votes"] >= 4 or (
            out["hud_votes"] >= 3
            and level is not None
            and rnd is not None
            and out["locked"] is False
            and (out["button"] or t.combat(f))
        )
        if choice:
            phase = "choice"
        elif visible and not out["dragging"] and level is not None:
            if out["button"]:
                phase = "prepare"
            elif t.combat(f):
                phase = "combat"
        if phase != "prepare" or not rnd:
            out.update(count=None, ready=False)
        if level != out["level"]:
            out.update(count=None, ready=False)
        if phase == "prepare" and out["count"] is None and rnd:
            out["count"] = t.full_count(f, level)
        if not visible or choice:
            out.update(loc={}, off=[], gold=None, shop=["?"] * 5, ready=False)
        else:
            cash = gold_of(f)
            if cash is not None:
                if out["gold"] not in (None, cash):
                    out.update(gold=None, ready=False)
                else:
                    out["gold"] = cash
        # Visible card borders alone do not establish that the slot was sold.
        for j, item in enumerate(out["shop"]):
            x = 612 + 216 * j
            if item == "-" and _gray(f[1016:1131, x - 70 : x + 70]).std() < 1:
                out["shop"][j] = "?"
                out["ready"] = False
        current = tuple(out["shop"])
        changed = None
        if self._shop:
            if any(
                a != b and "?" not in (a, b)
                for a, b in zip(self._shop, current, strict=True)
            ):
                changed = True
            elif "?" not in current and "?" not in self._shop:
                changed = False
        self._shop = current
        out.update(
            round=rnd,
            level=level,
            xp=xp,
            phase=phase,
            choice=choice,
            battle_button=out["button"],
            board_bars=sum(k.startswith("r") for k in out["loc"]),
            shop_changed=changed,
        )
        return out


_reader = MatchHUD()


def read(frame) -> dict:
    """Return pixel observations for a single stream. Use reset() between games."""
    return _reader.read(frame)


def reset():
    _reader.reset()
