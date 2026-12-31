"""Trial-specific, pixel-only HUD check for 2048x1152 BGR screenshots.

The sparse calibration does not identify arbitrary rounds. Never infer a
missing digit from expected purchases, unit count, filenames or frame order.
"""

import cv2
import numpy as np

from vision.frames import DIR, load

BASE = DIR / "practice"
REGIONS = {
    "round": (760, 7, 792, 31),
    "level": (296, 943, 311, 964),
    "label": (311, 943, 334, 965),
    "xp": (441, 944, 467, 964),
    "button": (1685, 1035, 1747, 1068),
    "button_fill": (1637, 1025, 1668, 1075),
    "lock": (1543, 949, 1562, 975),
    "left": (960, 247, 1035, 328),
    "right": (1123, 249, 1186, 328),
}


def _crop(frame, key):
    x, y, u, v = REGIONS[key]
    return frame[y:v, x:u]


def _ncc(a, b):
    return round(float(cv2.matchTemplate(a, b, cv2.TM_CCOEFF_NORMED).max()), 4)


def _patch(frame, key):
    return cv2.cvtColor(_crop(frame, key), cv2.COLOR_BGR2GRAY)


class TrialHUD:
    def __init__(self):
        self.templates = {}
        for i in (3, 4):
            frame = load(BASE / f"trial{i:02d}.jpg")
            for key in REGIONS:
                self.templates.setdefault(key, []).append(_patch(frame, key))
        self.button_color = np.median(_crop(frame, "button_fill"), axis=(0, 1))
        one = load(BASE / "trial11.jpg")
        self.full = {k: _patch(one, k) for k in ("left", "right")}
        self.grid = cv2.cvtColor(load(BASE / "trial09.jpg")[450:726, 580:1430], cv2.COLOR_BGR2GRAY)

    def read(self, frame):
        if (
            not isinstance(frame, np.ndarray)
            or frame.dtype != np.uint8
            or frame.shape != (1152, 2048, 3)
        ):
            raise ValueError("试炼识别仅支持原布局 2048×1152 BGR uint8 帧")
        scores = {
            k: max(_ncc(_patch(frame, k), a) for a in refs) for k, refs in self.templates.items()
        }
        color = np.median(_crop(frame, "button_fill"), axis=(0, 1))
        scores["button_color_distance"] = round(float(np.max(np.abs(color - self.button_color))), 2)
        rnd = "1-1" if scores["round"] > 0.96 else None
        level = 1 if min(scores["level"], scores["label"]) > 0.96 else None
        xp = 0 if level == 1 and scores["xp"] > 0.96 else None
        locked = False if scores["lock"] > 0.98 else None
        button = scores["button"] > 0.95 and scores["button_color_distance"] < 45
        count = None
        board = cv2.cvtColor(frame[450:726, 580:1430], cv2.COLOR_BGR2GRAY)
        scores["grid_ncc"] = _ncc(board, self.grid)
        scores["dark_fraction"] = round(float((board < 145).mean()), 4)
        dragging = scores["grid_ncc"] > 0.65
        clear = not dragging and scores["dark_fraction"] < 0.10
        scores["left_one"] = _ncc(_patch(frame, "left"), self.full["left"])
        scores["right_one"] = _ncc(_patch(frame, "right"), self.full["right"])
        margin = scores["left"] - scores["left_one"]
        if clear and margin > 0.14 and scores["left"] > 0.68 and scores["right"] > 0.62:
            count = 0
        elif clear and margin < -0.14 and scores["left_one"] > 0.72 and scores["right_one"] > 0.62:
            count = 1
        phase = (
            "prepare"
            if rnd and button and level is not None and xp is not None and count is not None
            else "unknown"
        )
        return dict(
            round=rnd,
            phase=phase,
            level=level,
            xp=xp,
            count=count,
            locked=locked,
            battle_button=button,
            dragging=dragging,
            evidence=scores,
        )
