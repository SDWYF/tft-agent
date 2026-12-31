"""Offline S19 scoreboard detection. BGR in, nullable fields out. No game I/O."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

BASE = Path(__file__).parent


@lru_cache(maxsize=1)
def bank():
    with np.load(BASE / "glyphs.npz", allow_pickle=False) as data:
        return dict(data)


def strip(frame):
    if (
        not isinstance(frame, np.ndarray)
        or frame.ndim != 3
        or frame.shape[2] != 3
        or frame.dtype != np.uint8
    ):
        raise ValueError("请传 uint8 BGR 画面")
    h, w = frame.shape[:2]
    if abs(w / h - 16 / 9) > 0.01 or h < 900:
        return None
    if (w, h) == (1920, 1080):
        return frame[140:820, 1690:]
    # No full-frame resize on the observation path.
    return cv2.warpAffine(
        frame,
        np.float32([[w / 1920, 0, 1690 * w / 1920], [0, h / 1080, 140 * h / 1080]]),
        (230, 680),
        flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
    )


def y_at(row, me):
    return 59 + row * 80 + (0 if row < me else 5 if row == me else 11)


def zones(g, i, me, shift):
    y = y_at(i, me)
    if i == me:
        return g[y - 10 : y + 10, 99:138], g[y + 27 : y + 41, 206:220]
    return (
        g[y - 6 : y + 6, 138 + shift : 159 + shift],
        g[y + 21 : y + 34, 205 + shift : 220 + shift],
    )


def cut(patch, kind):
    if kind == "small" or kind == "level":
        # All small health digits are right-aligned on a seven-pixel grid.
        # Level shares the same font, centered at 1902.
        if patch.max() < 166:
            return []
        if patch.shape[1] == 15:
            # The spectator feed shifts the small level badge one pixel up and left.
            p = patch[1:12]
            if (
                np.count_nonzero(p[:, :4] > 152) >= 4
                and np.count_nonzero(p[:, 10:] > 152) >= 4
            ):
                p = p[:, :14]
            else:
                p = p[:, 3:12]
                centers = [np.count_nonzero(p[:, j : j + 5] > 127) for j in [1, 2, 3]]
                off = int(np.argmax(centers))
                p = p[:, off : off + 7]
        else:
            p = patch
        off = int(
            np.argmax([np.minimum(p[j : j + 8], 210).sum() for j in range(len(p) - 7)])
        )
        p = p[off : off + 8]
        cells = p.reshape(8, -1, 7).transpose(1, 0, 2)
        out = []
        for cell in cells:
            if cell.max() < 110 and not out:
                continue
            if cell.max() < 162:
                return []
            v = cell.astype(np.float32).ravel()
            v -= v.mean()
            out.append(v / max(cv2.norm(v), 1))
        return out
    large = kind == "me"
    if large and patch[:, :6].max() < 120:
        patch = patch[:, :34]
    threshold = 125
    if patch.max() < 168:
        return []
    b = patch > threshold
    cols = np.flatnonzero(b.sum(axis=0) > 0)
    if not len(cols):
        return []
    a, z = int(cols[0]), int(cols[-1]) + 1
    if kind == "my_level":
        n = 1 if z - a <= 9 else 2
    else:
        n = (
            1
            if z - a <= (12 if large else 6)
            else 2
            if z - a <= (25 if large else 14)
            else 3
        )
    if kind.endswith("level") and n > 2:
        return []
    starts = [a]
    for k in range(1, n):
        m = round(a + (z - a) * k / n)
        window = range(max(a + 1, m - 2), min(z, m + 3))
        edge = min(
            window,
            key=lambda x: (
                0.03 * abs(x - m)
                + np.minimum(patch[:, x - 1], patch[:, x]).astype(float).mean()
            ),
        )
        starts.append(edge)
    starts.append(z)
    out = []
    for left, right in zip(starts, starts[1:]):
        mask = b[:, left:right]
        ys, xs = np.where(mask)
        if not len(xs):
            return []
        t, offset = int(min(ys)), int(min(xs))
        h, w = int(max(ys)) - t + 1, int(max(xs)) - offset + 1
        target = 16 if large else 10 if kind == "my_level" else 8
        if abs(h - target) > 2 or w > target or w < 2:
            return []
        gray = patch[t : t + h, left + offset : left + offset + w].astype(np.float32)
        norm = cv2.resize(gray, (12, 18), interpolation=cv2.INTER_LINEAR).ravel()
        norm -= norm.mean()
        out.append(norm / max(cv2.norm(norm), 1))
    return out


def number(patch, kind):
    glyphs = cut(patch, kind)
    if not glyphs:
        return None
    digits = []
    for v in glyphs:
        key = kind if kind != "level" else "small"
        refs = bank()[key]
        s = (
            cv2.gemm(refs.reshape(-1, len(v)), v[:, None], 1, None, 0)
            .reshape(10, -1)
            .max(axis=1)
        )
        d = int(s.argmax())
        if kind == "level" and len(glyphs) == 1:
            for dx in [-1, 1]:
                alt = np.roll(v.reshape(8, 7), dx, axis=1).ravel()
                s = np.maximum(
                    s,
                    cv2.gemm(refs.reshape(-1, len(v)), alt[:, None], 1, None, 0)
                    .reshape(10, -1)
                    .max(axis=1),
                )
            d = int(s.argmax())
        lead = s[d] - np.partition(s, -2)[-2]
        if (
            lead < 0.037
            or s[d] < 0.79
            and not (kind == "small" and s[d] > 0.755 and lead > 0.145)
        ):
            return None
        digits.append(str(d))
    value = int("".join(digits))
    if len(str(value)) != len(digits) or value > (
        10 if kind.endswith("level") else 100
    ):
        return None
    if kind.endswith("level") and value == 0:
        return None
    return value


def empty(reason):
    return dict(
        health=None,
        rank=None,
        alive_count=None,
        rows=[],
        scout_rank=None,
        complete=False,
        tied=None,
        reason=reason,
    )


def locate(g):
    # Find the large angular badge, not a portrait ring (which can glow for other players).
    ref = bank()["badge"]
    scores = []
    for i in range(8):
        y = y_at(i, i)
        roi = g[y - 21 : y + 21, 80:103]
        val, at = cv2.minMaxLoc(cv2.matchTemplate(roi, ref, 5))[1::2]
        scores.append((val, i, at))
    scores.sort(reverse=True)
    val, i, (x, y) = scores[0]
    if val < 0.42 or scores[1][0] > 0.65 or abs(y - 2) > 1 or abs(x - 2) > 1:
        return None
    return i


def arrow(g, me):
    matches = []
    for i in range(8):
        y = y_at(i, me)
        if (
            i != me
            and cv2.matchTemplate(g[y - 21 : y + 21, 207:], bank()["arrow"], 5).max()
            > 0.77
        ):
            matches.append(i)
    return matches[0] if len(matches) == 1 else None


def parse(panel):
    g = cv2.cvtColor(panel, cv2.COLOR_BGR2GRAY)
    me = locate(g)
    if me is None:
        return empty("未找到唯一且对齐的本人血量框")
    viewed = arrow(g, me)
    rows = []
    for i in range(8):
        dx = -19 if viewed == i else 0
        h, level_roi = zones(g, i, me, dx)
        hp = number(h, "me" if me == i else "small")
        if hp is None and i != me:
            from .compact import recover

            hp = recover(h)
        if i == me and hp is None:
            # Yellow portrait glows can trespass into the last digit of 100.
            y = y_at(i, me)
            white = panel[y - 10 : y + 10, 99:138].min(axis=2)
            if (
                white.max() > 175
                and cv2.matchTemplate(white, bank()["hundred"], 5).max() > 0.87
            ):
                hp = 100
        lv = number(level_roi, "my_level" if me == i else "level")
        rows.append(
            dict(rank=i + 1, health=hp, level=lv, is_self=i == me, viewed=i == viewed)
        )
    values = [r["health"] for r in rows]
    valid = [v for v in values if v is not None]
    if len(valid) < 4:
        return empty("排行榜未展开或信息不足")
    consistent = all(a >= b for a, b in zip(valid, valid[1:]))
    hp = values[me]
    complete = consistent and len(valid) == 8
    rank = me + 1 if consistent and hp is not None else None
    adjacent = [values[k] for k in (me - 1, me + 1) if 0 <= k < 8]
    tie = None if hp is None or None in adjacent or not consistent else hp in adjacent
    return dict(
        health=hp,
        rank=rank,
        rows=rows,
        complete=complete,
        alive_count=sum(v > 0 for v in valid) if complete else None,
        scout_rank=viewed + 1 if viewed is not None and consistent else None,
        tied=tie,
        reason="排序变动" if not consistent else "部分未识别" if not complete else None,
    )


def from_panel(frame, panel):
    if panel is None:
        return empty("需要无裁切的16:9高清画面")
    h, w = frame.shape[:2]

    # In damage statistics the badge floats over charts independently of rank.
    # Check the two tab icons first, even if some damage numbers resemble health.
    def brightness(x, y):
        x, y = round(w * x / 1920), round(h * y / 1080)
        return float(np.percentile(frame[y - 9 : y + 9, x - 9 : x + 9, 1], 85))

    if brightness(1898, 109) > 145 and brightness(1898, 146) < 115:
        r = empty("伤害统计仅可读取本人血量")
        g = cv2.cvtColor(panel, 6)
        score, (dx, top) = cv2.minMaxLoc(
            cv2.matchTemplate(g[:, 79:104], bank()["badge"], 5)
        )[1::2]
        if score >= 0.46 and abs(dx - 3) <= 1:
            r["health"] = number(g[top + 9 : top + 29, 96 + dx : 135 + dx], "me")
        return r
    return parse(panel)


def read_scoreboard(frame):
    return from_panel(frame, strip(frame))
