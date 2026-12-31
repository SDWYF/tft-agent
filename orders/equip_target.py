"""Map a *confirmed* friendly board identity to a conservative current-frame point.

No identity recognition, desktop access or external input. Positions are returned in
2048x1152 reviewer coordinates and expire with this frame.
"""

from __future__ import annotations
from math import isfinite
from collections import defaultdict
import cv2
import numpy as np
from .board_vision import CENTERS, detect, layout
from .engine import CELLS, UNITS
from .stream_vision import _standard

CENTRES = {
    k: (round(CENTERS[k][0] * 2048 / 852), round(CENTERS[k][1] * 1152 / 480))
    for k in CELLS
}


def icon_presence(source_frame, slot, position, following, *, confirmed_item=None, result_item=None):
    """Look for a newly worn copy of the original tray icon under one bar.

    Two post-action frames must agree. This is independent supporting evidence
    for a cell only. It cannot identify the character, or prove a combined
    item, an automatic star-up, a consumable, or a replacement of identical gear.
    Frames must be distinct, in the same own-board preparation window, and
    captured before a second action. The caller verifies those conditions.
    Pass confirmed_item only from an independently validated slot identity.
    A cursor over the source may make its raw pixels unusable.
    """

    def unavailable(reason):
        return dict(supported=False, target_verified=False, reason=reason)

    if (
        type(slot) is not int
        or not 1 <= slot <= 10
        or not isinstance(position, str)
        or position not in CELLS
        or not isinstance(following, (list, tuple))
        or len(following) != 2
    ):
        return unavailable("需要有效装备格、棋盘格与两个复核画面")
    snapshots = (source_frame, *following)
    if any(
        not isinstance(f, np.ndarray)
        or f.dtype != np.uint8
        or f.shape not in ((1080, 1920, 3), (1152, 2048, 3), (1440, 2560, 3))
        or f.shape != source_frame.shape
        for f in snapshots
    ):
        return unavailable("画面尺寸或格式不符")
    # Use the same 852x480 coordinates as gear_reader.crop. Compare at native
    # 1080p-equivalent resolution, with a named template for covered sources.
    h = source_frame.shape[0]
    scale = h / 1080
    y = round((118 + (slot - 1) * 24) * 2.25)
    tile = source_frame[
        round(y * scale) : round((y + 36) * scale),
        round(13 * scale) : round(49 * scale),
    ]
    if confirmed_item is not None:
        from .game_gear import _library, inventory

        prior = inventory(layout(source_frame))
        if slot > len(prior) or prior[slot - 1] not in ("?", confirmed_item):
            return unavailable("画面中的来源槽与已核实名称冲突")
        names, vectors = _library()
        patches = [
            cv2.normalize(
                row.reshape(16, 16, 3), None, 0, 255, cv2.NORM_MINMAX, cv2.CV_8U
            )
            for name, row in zip(names, vectors, strict=True)
            if name == (result_item or confirmed_item)
        ]
        if not patches:
            return unavailable("缺少该物品的已核实图标")
    else:
        if tile.mean() < 16 or np.max(tile.std(axis=(0, 1))) < 12:
            return unavailable("来源图标证据不足")
        patches = [tile]
    templates = [
        cv2.resize(
            p, (n, n), interpolation=cv2.INTER_AREA if len(p) >= n else cv2.INTER_CUBIC
        )
        for p in patches
        for n in (22, 24, 26)
    ]
    votes = []
    for f in snapshots:
        observed, extra = detect(layout(f))
        if position not in observed:
            return unavailable("目标血条未定位")
        x, y = observed[position]
        if any(abs(x - u) <= 19 and abs(y - v) <= 22 for u, v in extra):
            return unavailable("目标血条重叠")
        cx = round(x * 1920 / 852)
        cy = round(y * 2.25)
        band = f[
            round((cy + 9) * scale) : round((cy + 43) * scale),
            round((cx - 46) * scale) : round((cx + 43) * scale),
        ]
        if scale != 1:
            band = cv2.resize(band, (89, 34), interpolation=cv2.INTER_AREA)
        columns = [0.0] * 3
        for template in templates:
            corr = cv2.matchTemplate(band, template, cv2.TM_CCOEFF_NORMED)
            for index, offset in enumerate((7, 33, 59)):
                peak = corr[:9, offset - 4 : offset + 5].max()
                columns[index] = max(columns[index], round(float(peak), 4))
        votes.append(columns)
    before, first, second = votes
    common = [min(a, b) for a, b in zip(first, second)]
    threshold = 0.82
    old_count = sum(x >= threshold for x in before)
    new_count = sum(x >= threshold for x in common)
    # Avoid declaring a new copy when an existing one just moved sideways.
    supported = (
        new_count == old_count + 1
        and not any(0.68 <= x < threshold for x in before)
        and any(a < 0.68 and b >= threshold for a, b in zip(before, common))
    )
    return dict(
        supported=supported,
        target_verified=False,
        template=result_item or confirmed_item or "source_pixels",
        scores=votes,
        reason="目标格连续两帧出现相同的新图标，另核实持有人"
        if supported
        else "无独立新增图标证据，合成或消耗品另核",
    )


def _bars(frame):
    h, w = frame.shape[:2]
    # 1280x432 in reviewer coordinates, all four rows, no bench.
    x0, y0 = 400, 288
    rgb = frame[
        round(h * y0 / 1152) : round(h * 720 / 1152),
        round(w * x0 / 2048) : round(w * 1680 / 2048),
    ]
    if (w, h) != (2048, 1152):
        rgb = cv2.resize(rgb, (1280, 432), interpolation=cv2.INTER_AREA)
    b, g, r = cv2.split(rgb.astype(np.int16))
    mask = ((g > 110) & (g > r + 40) & (g > b + 25)).astype(np.uint8)
    bars = []
    for left, top, width, height, pixels in cv2.connectedComponentsWithStats(mask)[2][
        1:
    ]:
        if not (40 <= width <= 86 and 3 <= height <= 14 and pixels >= width * 2.25):
            continue
        x, y = int(left + width // 2), int(top)
        # Partial bars and unusually thick player indicators can disqualify a
        # nearby candidate, but may never create a coordinate themselves.
        valid = (
            62 <= width <= 72 and 4 <= height <= 8 and pixels >= width * height * 0.79
        )
        if valid:
            below = rgb[top + height : top + height + 6, left + 6 : left + width - 6]
            valid = below.shape[0] == 6 and below.mean(axis=(1, 2)).min() < 60
        bars.append((x + x0, y + y0, bool(valid)))
    return bars


def _assign(bars):
    candidates = defaultdict(list)
    for x, y, valid in bars:
        if not valid:
            continue
        matches = [
            k for k, (a, b) in CENTRES.items() if abs(a - x) <= 24 and abs(b - y) <= 41
        ]
        if len(matches) != 1:
            continue
        candidates[matches[0]].append((x, y))
    points = {}
    for k, observed in candidates.items():
        if len(observed) != 1:
            continue
        x, y = observed[0]
        # Avoid a second indicator or partial unit directly over this model.
        if sum(abs(x - u) <= 48 and -26 <= v - y <= 98 for u, v, _ in bars) != 1:
            continue
        # A unit's height changes with model, items and stars. Clamp the offset
        # using the row centre so it never follows a raised bar into another hex.
        anchor = CENTRES[k][1] + 62
        points[k] = [x, max(anchor - 9, min(anchor + 14, y + 72))]
    return points


def evidence_points(frame, state):
    """Recognized health bars corroborate geometry only, never unit identity."""
    if (
        state.get("mode") != "normal"
        or state.get("own_board") is not True
        or state.get("phase") != "prepare"
        or not state.get("stage")
        or state.get("scout_rank") is not None
        or state.get("focused") is False
        or type(state.get("health")) is not int
        or state["health"] <= 0
        or type(state.get("level")) is not int
        or any(
            state.get(k)
            for k in (
                "stale",
                "paused",
                "stop_requested",
                "pending_read",
                "pending_merge",
                "pending_changes",
                "blocked_view",
                "occluded",
                "dragging",
                "selected",
                "choice",
                "offers",
                "menu",
                "detail_open",
                "carousel",
                "is_scouting",
            )
        )
    ):
        return {}
    age = state.get("age_ms", 0)
    if type(age) not in (int, float) or not isfinite(age) or not 0 <= age <= 360:
        return {}
    if (
        not isinstance(frame, np.ndarray)
        or frame.dtype != np.uint8
        or frame.ndim != 3
        or frame.shape[2] != 3
        or frame.shape[:2] not in ((1080, 1920), (1152, 2048), (1440, 2560))
    ):
        return {}
    roster = state.get("roster") or {}
    if not isinstance(roster, dict):
        return {}
    confirmed = state.get("roster_verified") is True
    valid = set()
    for k, row in roster.items():
        if (
            k not in CELLS
            or not isinstance(row, dict)
            or row.get("confirmed", confirmed) is not True
            or row.get("name") not in UNITS
            or row.get("stars") not in (1, 2, 3, 4)
            or type(row.get("stars")) is not int
            or row.get("gear") is None
            or k in (state.get("blocked_cells") or ())
        ):
            continue
        valid.add(k)
    if not valid:
        return {}
    count = _standard().preparation_evidence(frame, state["level"])
    if (
        count is None
        or len(valid) > count
        or (state.get("count") is not None and count != state.get("count"))
    ):
        return {}
    bars = _bars(frame)
    if sum(b[2] for b in bars) > count + 1:
        return {}
    return {k: xy for k, xy in _assign(bars).items() if k in valid}
