"""Offline S19 shared draft proposals. All coordinates use the caller's frame.

History entries and the current carousel share t_ms, center, candidates.
In image coordinates positive angular velocity points clockwise. The default
vertical scale is an estimate from the reviewed 2-4 footage, not a game rule.
"""

from collections import Counter
from copy import deepcopy
from math import atan2, cos, dist, hypot, isfinite, sin
from statistics import median

from .engine import ITEMS


def _num(v):
    return type(v) in (int, float) and isfinite(v)


def _point(xy):
    return (
        isinstance(xy, (list, tuple))
        and len(xy) == 2
        and all(_num(n) and n >= 0 for n in xy)
    )


def _xy(c):
    return (c.get("x"), c.get("y"))


def _id(c):
    if c.get("id") is not None:
        return ("id", str(c["id"]))
    return ("pair", c.get("name"), c.get("item"))


def _velocity(ring, center, ratio):
    now = ring.get("t_ms")
    if not _num(now):
        return None
    current = ring.get("candidates") or []
    counts = Counter(_id(c) for c in current)
    estimates = []
    for past in (ring.get("history") or [])[-6:]:
        t = past.get("t_ms")
        if not _num(t) or not 60 <= now - t <= 1800:
            continue
        old = past.get("candidates") or []
        keys = Counter(_id(c) for c in old)
        origin = past.get("center", center)
        if not _point(origin):
            continue
        for c in current:
            k = _id(c)
            if counts[k] != 1 or keys[k] != 1 or not _point(_xy(c)) or c.get("taken"):
                continue
            p = next(z for z in old if _id(z) == k)
            if not _point(_xy(p)) or p.get("taken"):
                continue
            x, y = c["x"] - center[0], (c["y"] - center[1]) / ratio
            u, v = p["x"] - origin[0], (p["y"] - origin[1]) / ratio
            if (
                min(hypot(x, y), hypot(u, v)) < 5
                or abs(hypot(x, y) / hypot(u, v) - 1) > 0.25
            ):
                continue
            rate = atan2(u * y - v * x, u * x + v * y) * 1000 / (now - t)
            if abs(rate) <= 2:
                estimates.append(rate)
    if not estimates:
        return None
    omega = median(estimates)
    if median(abs(v - omega) for v in estimates) > 0.22:
        return None
    return omega


def _predict(point, center, ratio, omega, seconds):
    u, v = point[0] - center[0], (point[1] - center[1]) / ratio
    a = omega * seconds
    return [
        center[0] + cos(a) * u - sin(a) * v,
        center[1] + ratio * (sin(a) * u + cos(a) * v),
    ]


def _names(values):
    return [d.get("name") if isinstance(d, dict) else d for d in values or []]


def _priority(candidate, top, bag, policy, urgent):
    item = candidate.get("item")
    unit = policy.get(candidate.get("name"), {})
    if not isinstance(unit, dict):
        unit = {}
    priority = unit.get("priority", 0)
    priority = priority if _num(priority) else 0
    owned = unit.get("owned", 0)
    pair = type(owned) is int and owned % 3 == 2
    best, reason = 0, "没有已确认的目标装备"
    for i, target in enumerate(top):
        need = Counter(ITEMS.get(target, {}).get("components", [])) - bag
        if item == target:
            value, why = 4, "直接获得" + target
        elif need[item]:
            if sum(need.values()) == 1:
                value, why = 3, "补齐" + target
            else:
                value, why = 2, "为" + target + "留散件"
        else:
            continue
        score = value * 100 - min(i, 30) * 2
        if score > best:
            best, reason = score, why
    if pair:
        reason += "，弈子可补第三张"
    bonus = (26 if urgent else 16) if pair else 0
    return best + bonus + max(-8, min(8, priority / 10)), reason


def plan(state):
    """Rank visible picks, with one optional non-executing movement proposal."""
    c = state.get("carousel") or {}
    warnings = []
    rank = state.get("rank")
    hp = state.get("health")
    alive = c.get("alive_count", state.get("alive_count", 8))
    wave = None
    if (
        type(alive) is int
        and 1 <= alive <= 8
        and type(rank) is int
        and 1 <= rank <= alive
    ):
        wave = 1 + (alive - rank) // 2
        if "alive_count" not in c and "alive_count" not in state:
            warnings.append("未读到存活人数，按八人估计批次")
        if alive % 2:
            warnings.append("奇数存活时只估算批次")
    else:
        warnings.append("排名不足以判断放行批次")
    if c.get("tied"):
        warnings.append("存在同血，需复核本人屏障")
    result = dict(
        decision="observe",
        primary=None,
        backup=None,
        move=None,
        wave=wave,
        reason="",
        uncertainty=warnings,
        omega_rad_s=None,
        lead_ms=0,
        input_request=None,
        read_only=True,
    )

    def stop(why):
        result["reason"] = why
        return result

    if (
        state.get("phase") not in (None, "carousel", "选秀", "unknown")
        or state.get("mode") == "trial"
    ):
        return stop("当前不是普通匹配选秀")
    if (
        state.get("stale")
        or c.get("stale")
        or any(
            _num(age) and age > 360 for age in (state.get("age_ms"), c.get("age_ms"))
        )
        or state.get("dragging")
        or state.get("selected")
        or c.get("picked")
        or c.get("closed")
        or state.get("menu")
    ):
        return stop("画面已过期、被遮挡或已经选定")
    if _num(hp) and hp <= 0:
        return stop("已淘汰")
    center = c.get("center")
    avatar = c.get("avatar")
    ratio = c.get("axis_ratio", 0.65)
    if not _num(ratio) or not 0.3 <= ratio <= 1.2:
        return stop("轮圈纵横比异常")
    candidates = [
        x
        for x in c.get("candidates") or []
        if isinstance(x, dict)
        and x.get("available", True)
        and not x.get("taken")
        and not x.get("claimed")
        and x.get("confirmed", True)
        and not x.get("occluded")
        and _point(_xy(x))
        and x.get("item") not in (None, "", "?")
    ]
    if not candidates:
        return stop("等待可选弈子及其装备")
    if _point(center):
        result["omega_rad_s"] = _velocity(dict(c, candidates=candidates), center, ratio)
    omega = result["omega_rad_s"]
    if omega is None:
        warnings.append("同一目标轨迹不足，仅用当前位置")
    top = _names(state.get("top_items"))
    if not top:
        warnings.append("没有装备优先表，按弈子需求和距离排序")
    bag = Counter(_names(state.get("items") or state.get("bag")))
    policy = state.get("policy") or {}
    urgent = _num(hp) and hp <= 30
    speed = c.get("speed_px_s")
    if not _num(speed) or speed <= 0:
        speed = None
    latency = c.get("latency_ms", 0)
    latency = latency if _num(latency) and latency >= 0 else 0
    ranked = []
    for pick in candidates:
        score, why = _priority(pick, top, bag, policy, urgent)
        aim = list(_xy(pick))
        lead = 0
        distance = dist(avatar, aim) if _point(avatar) else 0
        if omega is not None and _point(avatar):
            # A bounded fixed-point estimate accommodates a moving target.
            for _ in range(4):
                lead = min(
                    1300, latency + (1000 * dist(avatar, aim) / speed if speed else 0)
                )
                aim = _predict(_xy(pick), center, ratio, omega, lead / 1000)
        if pick.get("contested"):
            score -= 12
        if _point(avatar) and _point(center):
            score -= min(10, 4 * distance / max(1, dist(center, avatar)))
        ranked.append((score, why, pick, aim, lead))
    ranked.sort(key=lambda row: -row[0])
    _, why, pick, aim, lead = ranked[0]
    result.update(
        primary=deepcopy(pick),
        backup=deepcopy(ranked[1][2]) if len(ranked) > 1 else None,
    )
    if not _point(avatar) or not _point(center):
        return stop("等待确认本人位置和轮圈中心")
    target = pick.get("item", "") + (" · " + pick["name"] if pick.get("name") else "")
    if c.get("released") is not True or c.get("barrier") is True:
        result["decision"] = "wait"
        return stop("等待本人放行，优先" + target + "，" + why)
    if state.get("phase") == "unknown":
        return stop("等待复核选秀场景")
    if state.get("paused") or state.get("stop_requested") or state.get("input_busy"):
        return stop("输入仲裁未放行")
    if speed is None:
        warnings.append("未标定移速，不外推行走时间")
    if not _point(aim) or any(
        _num(c.get(k)) and v >= c[k] for v, k in zip(aim, ("width", "height"))
    ):
        return stop("预测位置超出可用画面")
    if lead >= 1300:
        warnings.append("提前量已截到 1.3 秒，下一帧重新估计")
    if pick.get("contested"):
        warnings.append("有人争抢，目标消失时重排备选")
    point = [round(v) for v in aim]
    result.update(
        decision="move",
        move=point,
        reason="争取" + target + "，" + why,
        lead_ms=round(lead),
        read_only=False,
        input_request=dict(owner="carousel", point=point.copy(), priority=110),
    )
    return result
