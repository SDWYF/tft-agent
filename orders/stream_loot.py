"""Local pixel detector for the pink trial arena. No desktop inputs or stored frames."""

from __future__ import annotations

import cv2

from .board_vision import CENTERS


def _components(binary, close=0):
    if close:
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (close, close))
        binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel)
    for left, top, w, h, area in cv2.connectedComponentsWithStats(binary)[2][1:]:
        yield int(left), int(top), int(w), int(h), int(area)


def objects(frame, observation):
    """Return 2048x1152 logical coordinates. Gold groups are not a balance estimate."""
    if observation.get("mode") != "trial" or observation.get("votes", 5) < 4:
        return dict(avatar=None, drops=[], obstacles=[])
    m = cv2.resize(frame, (1024, 576), interpolation=cv2.INTER_LINEAR)
    cut = m[75:389, 172:851]
    hsv = cv2.cvtColor(cut, cv2.COLOR_BGR2HSV)
    bars = cv2.inRange(hsv, (38, 72, 90), (88, 255, 255))
    players = []
    for x, y, w, h, area in _components(bars):
        if 48 <= w <= 59 and 5 <= h <= 10 and area > 0.78 * w * h:
            players.append([2 * (x + 172) + w, 2 * (y + 75 + 53)])
    avatar = players[0] if len(players) == 1 else None
    drops = []
    # The ring must contain luminous cyan AND a dark saturated blue center.
    blue = cv2.inRange(cut, (205, 152, 0), (255, 255, 117))
    for x, y, w, h, area in _components(blue, 9):
        if not (
            27 <= w <= 49 and 26 <= h <= 49 and 0.70 <= w / h <= 1.38 and area > 255
        ):
            continue
        region = hsv[y : y + h, x : x + w]
        core = cv2.inRange(region, (98, 125, 80), (148, 255, 255))
        if cv2.countNonZero(core) < 56:
            continue
        bx, by = 2 * (172 + x) + w, 2 * (75 + y) + h
        if not avatar or (bx - avatar[0]) ** 2 + (by - avatar[1]) ** 2 < 85**2:
            continue
        drops.append(dict(kind="blue", x=bx, y=by))
    coins = cv2.inRange(hsv, (16, 157, 185), (37, 255, 255))
    for x, y, w, h, area in _components(coins, 3):
        if (
            3 <= w <= 36
            and 13 <= h <= 38
            and area >= 43
            and h >= w * 0.69
            and area >= w * h * 0.36
            and x >= 58
        ):
            drops.append(dict(kind="coin", x=2 * (172 + x) + w, y=2 * (75 + y) + h))
    drops.sort(key=lambda d: (d["kind"], d["x"], d["y"]))
    for j, d in enumerate(drops):
        d["id"] = f"{d['kind']}-{j + 1}"
    # Keep mouse destinations clear of units, including the opposing front line.
    obstacles = []
    for cell, (x, y) in observation.get("loc", {}).items():
        if cell in CENTERS:
            obstacles.append([round(x * 2048 / 852), round(y * 2.4 + 60), 57])
    red = cv2.inRange(cut, (0, 0, 60), (120, 110, 230))
    for x, y, w, h, area in _components(red):
        if 22 <= w <= 41 and 2 <= h <= 7 and area > w * 1.35:
            obstacles.append([2 * (x + 172) + w, 2 * (y + 75) + 59, 53])
    return dict(avatar=avatar, drops=drops, obstacles=obstacles)
