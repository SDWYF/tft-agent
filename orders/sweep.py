"""Offline trial loot proposals. All exported coordinates use a 2048×1152 board.

Only destinations are clicks. A segment can cross an occupied cell to pick
up an orb behind it. The caller must recheck current pixels before each leg.
"""

from __future__ import annotations

from math import hypot

import cv2
import numpy as np

from .board_vision import CENTERS


def _small(frame):
    if (
        not isinstance(frame, np.ndarray)
        or frame.dtype != np.uint8
        or frame.shape not in ((1440, 2560, 3), (1152, 2048, 3))
    ):
        raise ValueError("仅支持 2560×1440 或 2048×1152 的 BGR uint8 画面")
    return cv2.resize(frame, (1024, 576), interpolation=cv2.INTER_AREA)


def _parts(mask):
    return cv2.connectedComponentsWithStats(mask)[2][1:].tolist()


def _cyan(a):
    b, g, r = cv2.split(a.astype(np.int16))
    return ((b > 170) & (g > 165) & (b - r > 68) & (g - r > 72)).astype(np.uint8)


# Packed, one-bit cyan features at three scales. Source crops (x, y, radius)
# at 1024×576 from local captures 947328784131 (551,288,17),
# 947329348739 (325,166,16), 947329487860 (400,98,14).
# No file I/O, mutable session state, or image labels are needed at runtime.
_RING_BITS = (
    (
        34,
        "0007ff80000ffff80007ffffc007f803f803fc107f01f3040fe0fcf803f87c10007f3c60"
        "001fcf000007f7800001f1c0000070f0000018380000060e0000010380000040c0000000"
        "300000000c0000000700000001e0000000780000001e0000000f80000007f0000006df00"
        "000393c0007ffcf80031ff1e00001fc3c10007e078e007f00f7f83f803ffff1c003fffb8"
        "00",
    ),
    (
        32,
        "000fe000007ffc0001ffff0007e78fc00e4087e00487c3f000ffc3f808ffe1f853ffe11c"
        "e7e1e10ce780e006c380e006c180f0078001f8078801f0079000f007e001e007e003e007"
        "c003c007c001c001c0008003c0000003c000000760000e3e7008187c3c0c10fc3c0601f8"
        "1e0383f00f0fffe0078fffc003ffff0000fffe00",
    ),
    (
        28,
        "01fff8003fe7c00fc71f01fc70f83ccf87c79ff86e77ffc63e7c3c23e783c01c301c01c1"
        "01c018003e019003c01e003c01c007801800f0018007001800600080000008000001c000"
        "001e02070f783041f383003e3c3c0fc1c3fff80e3fff007bffe0",
    ),
)
_RINGS = tuple(
    np.unpackbits(
        np.frombuffer(bytes.fromhex(bits), dtype=np.uint8), count=side * side
    ).reshape(side, side)
    for side, bits in _RING_BITS
)


def _blue(a, hsv):
    mask = _cyan(a[38:398, 211:796])
    candidates = []
    for tile in _RINGS:
        r = len(tile) // 2
        m = cv2.matchTemplate(mask, tile, cv2.TM_CCOEFF_NORMED)
        peaks = (m >= 0.38) & (m == cv2.dilate(m, np.ones((19, 19), np.uint8)))
        for j, i in zip(*np.where(peaks)):
            x, y = int(i) + 211 + r, int(j) + 38 + r
            if not 120 <= y * 2 <= 752 or abs(x * 2 - 993) > max(
                425, 403 + (y * 2 - 170) * 0.26
            ):
                continue
            core = hsv[y - 14 : y + 14, x - 14 : x + 14]
            if cv2.countNonZero(cv2.inRange(core, (98, 98, 75), (151, 255, 255))) < 80:
                continue
            candidates.append((float(m[j, i]), x * 2, y * 2))
    # A top-of-board speech bubble can hide the entire upper arc. Require
    # both the remaining question-mark tail and a saturated lower half.
    stamp = _RINGS[-1]
    r = len(stamp) // 2
    patch = _cyan(a[58:109, 268:730])
    m = cv2.matchTemplate(patch, stamp[r:], cv2.TM_CCOEFF_NORMED)
    peaks = (m > 0.51) & (m == cv2.dilate(m, np.ones((17, 17), np.uint8)))
    for j, i in zip(*np.where(peaks)):
        x, y = int(i) + 268 + r, int(j) + 58
        if (
            cv2.countNonZero(
                cv2.inRange(
                    hsv[y : y + r, x - r : x + r], (98, 98, 75), (151, 255, 255)
                )
            )
            >= 150
        ):
            candidates.append((float(m[j, i]), 2 * x, 2 * y))
    found = []
    for score, x, y in sorted(candidates, reverse=True):
        if not any(hypot(x - u, y - v) < 55 for u, v in found):
            found.append((x, y))
    return sorted(found)


def _coins(a, hsv):
    # A spinning gold piece may appear as a thin line. Exclude weapons,
    # badges and the yellow edge decorations by fill, shape and brightness.
    mask = cv2.inRange(hsv, (15, 146, 180), (38, 255, 255))
    points = []
    for x, y, w, h, n in _parts(mask):
        u, v = 2 * x + w, 2 * y + h
        if not (550 <= u <= 1450 and 185 <= v <= 722 and n >= 38):
            continue
        if 26 <= w <= 66 and 18 <= h <= 38 and n >= 360 and n > 0.38 * w * h:
            # The first frame after opening a sphere may show several
            # overlapping coins, which subsequently fan out on the floor.
            _, g, r = a[y : y + h, x : x + w][mask[y : y + h, x : x + w] != 0].T
            if r.mean() > 208 and r.mean() - g.mean() > 26:
                blob = np.pad(mask[y : y + h, x : x + w], 1)
                density = cv2.distanceTransform(blob, cv2.DIST_L2, 5)[1:-1, 1:-1]
                yy, xx = np.where(
                    (density > 3)
                    & (density == cv2.dilate(density, np.ones((9, 9), np.uint8)))
                )
                peaks = []
                for j, i in sorted(zip(yy, xx), key=lambda q: -density[q]):
                    tx, ty = 2 * (x + int(i)), 2 * (y + int(j))
                    if all(hypot(tx - px, ty - py) > 22 for px, py in peaks):
                        peaks.append((tx, ty))
                    if len(peaks) >= max(2, round(n / 230)):
                        break
                points.extend(peaks or [(u, v)])
            continue
        if 36 <= h <= 53 and 6 <= w <= 25 and n >= 0.32 * w * h:
            # Two adjacent coins can touch as they rotate edge-on.
            _, g, r = a[y : y + h, x : x + w][mask[y : y + h, x : x + w] != 0].T
            if (r > 238).mean() > 0.58 and (g > 202).mean() > 0.36:
                for first, last in ((y, y + h // 2), (y + h // 2, y + h)):
                    yy, xx = np.where(mask[first:last, x : x + w])
                    if len(xx) > 45:
                        points.append(
                            (round(2 * (x + xx.mean())), round(2 * (first + yy.mean())))
                        )
            continue
        if n > 1500 and 45 < w < 200 and 35 < h < 145 and n > 0.33 * w * h:
            # Overlapping piles: locate dense regions, not an amount of gold.
            for j in range(y, y + h, 28):
                for i in range(x, x + w, 32):
                    yy, xx = np.where(
                        mask[j : min(j + 28, y + h), i : min(i + 32, x + w)]
                    )
                    if len(xx) >= 210:
                        points.append(
                            (round(2 * (i + xx.mean())), round(2 * (j + yy.mean())))
                        )
            continue
        if not (3 <= w <= 33 and 13 <= h <= 37 and w <= 1.70 * h and n >= 0.43 * w * h):
            continue
        b, g, r = a[y : y + h, x : x + w][mask[y : y + h, x : x + w] != 0].T
        hot = (r > 238).mean()
        # Small square star-up flashes above health bars are gold too.
        if 12 <= w <= 20 and h <= 18 and hot < 0.62 and n < 0.63 * w * h:
            continue
        if not (
            (hot > 0.42 and (g > 204).mean() > 0.18 and n >= w * h * 0.45)
            or (
                w >= 17
                and h >= 13
                and n >= 125
                and hot > 0.50
                and r.mean() > 235
                and g.mean() > 151
            )
            or (
                w >= 12
                and h >= 15
                and n >= w * h * 0.59
                and (g > 145).mean() > 0.5
                and r.mean() > g.mean() + 18
                and (r > 210).mean() > 0.54
            )
        ):
            continue
        points.append((u, v))
    # A connected pile's bounding rectangle can also contain the edge of
    # an adjacent component. Keep only one waypoint target for the overlap.
    unique = []
    for u, v in sorted(points):
        if not any(hypot(x - u, y - v) < 18 for x, y in unique):
            unique.append((u, v))
    return unique


def _bars(hsv, s):
    green = cv2.inRange(hsv, (38, 72, 90), (88, 255, 255))
    players = []
    obstacles = []

    def unit(x, y):
        # Cover both health bar and model. Small and tall models share
        # the bar grid but not the same body centre.
        obstacles.extend(((x - 9, y + 9, 75), (x, y + 62, 73), (x, y + 95, 57)))

    for x, y, w, h, n in _parts(green):
        if not (175 < x < 855 and 14 <= y < 403):
            continue
        clipped = y <= 25 and h == 4 and w >= 35
        overlap = y < 95 and 53 <= w <= 57 and 5 <= h <= 8
        if (
            45 <= y <= 78
            and 10 <= w < 54
            and 5 <= h <= 8
            and n > 0.82 * w * h
            and np.median(hsv[y : y + h, x - 16 : x - 3, 2]) < 48
            and np.median(hsv[y : y + h, x + w, 2]) < 68
            and np.median(hsv[y : y + h, x + w + 2 : x + w + 5, 2]) > 110
        ):
            # When the banner hides the left end, only accept a dark
            # right post and a blue avatar immediately below the HP bar.
            cx = x + w - 27
            body = hsv[y + 18 : y + 70, cx - 35 : cx + 35]
            if (
                cv2.countNonZero(cv2.inRange(body, (87, 65, 105), (138, 255, 255)))
                > 160
            ):
                players.append((2 * cx, 2 * y + 112))
                continue
        if (
            min(abs(w - k) for k in (18, 37, 55)) <= 2
            and (5 <= h <= 9 or clipped)
            and n > (0.60 if overlap else 0.78) * w * h
        ):
            # The left edge is fixed as HP falls from 3 to 2 or 1.
            edge = hsv[y : y + h, x + 55 : x + 58, 2]
            if np.median(edge) < 132:
                players.append((2 * x + 54, 2 * y + 112))
        elif 17 <= w <= 37 and 2 <= h <= 5 and n >= w * 1.3:
            unit(2 * x + w, 2 * y)
    red = cv2.inRange(hsv, (0, 95, 70), (10, 255, 255)) | cv2.inRange(
        hsv, (170, 95, 70), (179, 255, 255)
    )
    for x, y, w, h, n in _parts(red):
        if (
            206 < x < 790
            and 20 < y < 358
            and 18 <= w <= 43
            and 2 <= h <= 7
            and n > w * 1.15
            and hsv[y + h : y + h + 2, x : x + w, 2].mean() < 177
        ):
            unit(2 * x + w, 2 * y)
    for cell, xy in (s.get("loc") or {}).items():
        if cell in CENTERS:
            unit(round(xy[0] * 2048 / 852), round(xy[1] * 2.4))
    for cell in (
        set(s.get("loc") or ())
        | set(s.get("pieces") or ())
        | set(s.get("blocked") or ())
    ):
        if cell in CENTERS and cell.startswith("r"):
            x, dx, y = (
                (596, 122, 474),
                (646, 126, 550),
                (564, 132, 634),
                (618, 136, 718),
            )[int(cell[1]) - 1]
            obstacles.append((x + (int(cell[3]) - 1) * dx, y, 76))
    for x, y in s.get("off") or ():
        unit(round(x * 2048 / 852), round(y * 2.4))
    for entry in s.get("obstacles") or ():
        if len(entry) == 3:
            obstacles.append(tuple(map(round, entry)))
    avatar = players[0] if len(players) == 1 else None
    if avatar:
        x, y = avatar
        obstacles.extend(((x, y, 93), (x - 12, y - 97, 91)))
    return avatar, sorted(set(obstacles))


def _observe(a, s):
    hsv = cv2.cvtColor(a, cv2.COLOR_BGR2HSV)
    avatar, obstacles = _bars(hsv, s)
    # A temporary champion-unlock card may have bright gold accessories.
    # Exclude its footprint while keeping real drops at either side.
    center_cover = (a[259:299, 476:546, 2] < 103).mean() > 0.75 and (
        hsv[129:324, 451:575, 1] > 120
    ).mean() > 0.33
    if center_cover:
        obstacles.extend((1024, y, 183) for y in (314, 475, 575))
    drops = []
    for kind, points in (("blue", _blue(a, hsv)), ("coin", _coins(a, hsv))):
        if kind == "coin" and (s.get("choice") or s.get("phase") == "choice"):
            continue
        visible = [
            (x, y)
            for x, y in points
            if not (center_cover and 878 < x < 1170 and 224 < y < 662)
        ]
        for j, (x, y) in enumerate(visible, 1):
            drops.append(dict(id=f"{kind}-{j}", x=x, y=y, kind=kind))
    return dict(
        avatar=list(avatar) if avatar else None,
        drops=drops,
        obstacles=[list(o) for o in obstacles],
    )


def detect_loot(frame, s):
    """Detect drops and no-click zones from the current screenshot only."""
    return _observe(_small(frame), s)


def _blocked(a, s):
    if s.get("mode", "trial") != "trial" or s.get("button") is False:
        return True
    if s.get("phase") in ("choice", "combat", "transition") or any(
        s.get(k)
        for k in (
            "choice",
            "offers",
            "dragging",
            "selected",
            "stale",
            "paused",
            "stop_requested",
        )
    ):
        return True
    b, g, r = a[514:535, 819:834].mean(axis=(0, 1))
    if b - r < 35 or b - g < 22 or a[505:560, 213:390].std() < 8:
        return True
    dark = cv2.inRange(cv2.cvtColor(a[105:367, 264:745], cv2.COLOR_BGR2GRAY), 0, 84)
    dark = cv2.morphologyEx(dark, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    return any(
        (w > 69 and h > 31 and n > 2500 and n > 0.68 * w * h)
        or (w > 94 and h > 155 and n > 8800 and n > 0.31 * w * h)
        for _, _, w, h, n in _parts(dark)
    )


def _landings(a, scan):
    b, g, r = cv2.split(a.astype(np.int16))
    floor = ((r > 145) & (g > 94) & (b > 115) & (r > g + 3) & (b - g < 135)).astype(
        np.uint8
    )
    # Reject objects that lack a health bar, including dummies and floating
    # panels. A landing must sit within a continuous patch of bare ground.
    gray = cv2.cvtColor(a, cv2.COLOR_BGR2GRAY)
    floor[
        cv2.morphologyEx(gray, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)) > 72
    ] = 0
    for x, y, radius in scan["obstacles"]:
        cv2.circle(floor, (x // 2, y // 2), max(0, radius // 2), 0, -1)
    for d in scan["drops"]:
        cv2.circle(floor, (d["x"] // 2, d["y"] // 2), 23, 0, -1)
    # Keep the augment tab and the observed hover trap near (562, 408)
    # excluded. Only an orb on the left rail needs the narrow clear lane
    # between that strip and the first unit. Coin sweeps stay farther in.
    left_orb = any(d["kind"] == "blue" and d["x"] < 630 for d in scan["drops"])
    floor[119:262, : 287 if left_orb else 309] = 0
    clear = cv2.distanceTransform(floor, cv2.DIST_L2, 3)
    points = []
    for y in range(205, 730, 20):
        margin = round(392 + (y - 205) * 0.223)
        for x in range(993 - margin, 994 + margin, 18):
            space = clear[y // 2, x // 2]
            if space >= 7:
                edge = min(margin - abs(x - 993), y - 205, 725 - y)
                points.append((x, y, min(float(space), 24) + (12 if edge < 36 else 0)))
    if len(points) < 2:
        return np.empty((0, 3), np.float32)
    # Keep the clearest sample per small region of the board.
    best = {}
    for x, y, q in points:
        key = (x // 54, y // 55)
        if key not in best or best[key][2] < q:
            best[key] = (x, y, q)
    # A torch or shop tab can leave a narrow strip of legal floor next to
    # a corner orb. Sample those strips more finely without relaxing the
    # exclusion radii or forcing a click on the orb.
    edges = {}
    for drop in scan["drops"]:
        u, v = drop["x"], drop["y"]
        if drop["kind"] != "blue" or (abs(u - 993) < 355 and 245 < v < 665):
            continue
        for y in range(max(205, v - 130), min(726, v + 131), 4):
            margin = round(392 + (y - 205) * 0.223)
            for x in range(max(993 - margin, u - 130), min(994 + margin, u + 131), 4):
                space = clear[y // 2, x // 2]
                if space < 7:
                    continue
                score = min(float(space), 20) - 0.18 * hypot(x - u, y - v)
                key = x // 24, y // 24
                if key not in edges or edges[key][2] < score:
                    edges[key] = (x, y, score)
    raw = [*best.values(), *edges.values()]
    if all(d["kind"] == "coin" for d in scan["drops"]):
        for x, y in ((687, 548), (1336, 419), (645, 313), (1312, 545)):
            # Try the observed clear lane first, then the closest nearby
            # floor tile. Do not erode unit clearance to follow a preset.
            left, top = x // 2 - 13, y // 2 - 13
            yy, xx = np.where(clear[top : top + 27, left : left + 27] >= 7)
            if not len(xx):
                continue
            n = np.argmin((xx - 13) ** 2 + (yy - 13) ** 2)
            tx, ty = x + 2 * (int(xx[n]) - 13), y + 2 * (int(yy[n]) - 13)
            if abs(tx - 993) <= 392 + (ty - 205) * 0.223:
                raw.append((tx, ty, 26))
    return np.asarray(raw, np.float32)


def _upper(a, scan, balls):
    """The upper rail needs a horizontal pass at y=154, above the board."""
    lo = min(balls)
    hi = max(balls)

    def free(x):
        if any(hypot(x - u, 154 - v) <= r + 13 for u, v, r in scan["obstacles"]):
            return False
        if any(hypot(x - d["x"], 154 - d["y"]) < 68 for d in scan["drops"]):
            return False
        # Check the bench surface itself, including untracked enemy models.
        patch = a[72:82, x // 2 - 7 : x // 2 + 7]
        g = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)
        return bool(g.min() > 70 and g.std() < 26 and np.percentile(g, 95) < 234)

    left = next(
        (x for x in (790, 850, 928, 695, 632, 552, 488) if x < lo - 70 and free(x)),
        None,
    )
    right = next(
        (x for x in (1426, 1510, 1352, 1290, 1230) if x > hi + 70 and free(x)), None
    )
    if left is None or right is None:
        return []
    if scan["avatar"][0] > (lo + hi) / 2:
        return [[left, 154], [right, 154], [left, 154]]
    return [[right, 154], [left, 154], [right, 154]]


def _front_sweep(points, scan):
    """Repeated screen-wide passes instead of aiming at a crowded cluster."""
    drops = scan["drops"]
    if len(drops) < 3 or not all(
        d["kind"] == "coin" and 780 <= d["x"] <= 1210 and 300 <= d["y"] <= 600
        for d in drops
    ):
        return []
    anchors = [(687, 548), (1336, 419), (645, 313)]
    if scan["avatar"][0] < 995:
        anchors = [(1336, 419), (687, 548), (1320, 357), (645, 313)]
    route = []
    for x, y in anchors:
        # Keep the waypoint in its own lateral lane. A body blocking one
        # side must not turn a long pass into two clicks on the same side.
        valid = (
            (points[:, 0] >= 1225)
            if x > 995
            else (points[:, 0] >= 630) & (points[:, 0] <= 765)
        )
        distance = np.hypot(points[:, 0] - x, points[:, 1] - y)
        if not valid.any() or distance[valid].min() > 100:
            return []
        k = np.argmin(np.where(valid, distance, np.inf))
        route.append(points[k, :2].astype(int).tolist())
    return route


def _plan(points, scan):
    if len(points) < 2 or not scan["drops"] or not scan["avatar"]:
        return []
    p = np.vstack((np.float32(scan["avatar"]), points[:, :2]))
    x, y = p[:, 0, None], p[:, 1, None]
    dx, dy = x.T - x, y.T - y
    size = dx * dx + dy * dy
    length = np.sqrt(size)
    gain = np.zeros_like(length)
    crosses = []
    for drop in scan["drops"]:
        # Corner orbs sit on the edge of the walkable area. Aim at the
        # sprite centre there, and just below it for bouncing interior loot.
        blue = drop["kind"] == "blue"
        edge = abs(drop["x"] - 993) > 355 or drop["y"] < 245 or drop["y"] > 665
        u = drop["x"] - x
        aim = drop["y"] + (0 if blue and edge else 12)
        v = (max(aim, 158) if blue else aim) - y
        t = np.clip((u * dx + v * dy) / np.maximum(size, 1), 0, 1)
        distance = np.sqrt((u - dx * t) ** 2 + (v - dy * t) ** 2)
        within = distance <= ((68 if edge else 54) if blue else 48)
        # Prefer a long enough segment that goes through the target.
        score = within * (1.0 - 0.38 * distance / 50) * (4.0 if blue else 1.0)
        gain += score
        crosses.append(within)
    # Rank two legs jointly. The second segment can be retraced when the
    # start is on the wrong side or when a pickup is still bouncing.
    reward = gain[0, 1:, None] + gain[1:, 1:] * 1.35
    reward += 0.003 * (points[:, 2, None] + points[None, :, 2])
    reward -= 0.00055 * (length[0, 1:, None] + length[1:, 1:])
    reward[(length[1:, 1:] < 145) | (gain[1:, 1:] <= 0)] = -np.inf
    if not np.isfinite(reward).any():
        # At an extreme edge the avatar may be the only viable approach.
        # Follow that line and turn back onto a separate verified patch.
        direct = gain[0, 1:]
        if direct.max() <= 0:
            return []
        i = int(np.argmax(direct)) + 1
        near = (length[0, 1:] < 250) & (length[i, 1:] >= 145)
        if not near.any():
            return []
        j = int(np.argmin(np.where(near, length[0, 1:], np.inf))) + 1
        return p[[i, j, i]].astype(int).tolist()
    i, j = np.unravel_index(reward.argmax(), reward.shape)
    i, j = int(i) + 1, int(j) + 1
    route = [i, j]
    for _ in range(2):
        start = route[-1]
        visits = np.array(
            [sum(int(c[u, v]) for u, v in zip([0] + route, route)) for c in crosses]
        )
        if visits.min() >= 2:
            break
        extra = np.zeros(len(points), np.float32)
        for prior, c, d in zip(visits, crosses, scan["drops"]):
            if prior < 2:
                extra += (
                    c[start, 1:]
                    * (1.25 if not prior else 1)
                    * (4 if d["kind"] == "blue" else 1)
                )
        extra[length[start, 1:] < 145] = 0
        if extra.max() <= 0:
            break
        score = (
            extra
            + gain[start, 1:] * 0.15
            - 0.0004 * length[start, 1:]
            + points[:, 2] * 0.002
        )
        route.append(int(np.argmax(np.where(extra > 0, score, -np.inf))) + 1)
    return p[route].astype(int).tolist()


def waypoints(frame, s):
    """Return 2–4 empty destinations, or [] when the scene is uncertain."""
    a = _small(frame)
    if _blocked(a, s):
        return []
    scan = _observe(a, s)
    if not scan["drops"] or not scan["avatar"]:
        return []
    balls = [d["x"] for d in scan["drops"] if d["kind"] == "blue" and d["y"] < 166]
    if balls and (path := _upper(a, scan, balls)):
        return path
    points = _landings(a, scan)
    return _front_sweep(points, scan) or _plan(points, scan)
