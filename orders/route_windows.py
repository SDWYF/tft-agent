"""Deadline-aware guide filtering. A qualifying action is not an unlock receipt."""

import re
from functools import lru_cache
from .engine import UNITS


@lru_cache(maxsize=128)
def requirement(name):
    rule = UNITS.get(name, {}).get("unlock") or {}
    if rule.get("category") != "刷新":
        return
    match = re.fullmatch(
        r"阶段([一二三四五六七八九1-9])选秀开始前完成(\d+)次商店刷新。?",
        rule.get("condition", ""),
    )
    if not match:
        return
    phase, count = match.groups()
    return (
        int(phase) if phase.isdigit() else "一二三四五六七八九".index(phase) + 1,
        4,
    ), int(count)


def point(stage):
    if not re.fullmatch(r"[1-9]\d*-[1-9]\d*", stage or ""):
        return
    return tuple(map(int, stage.split("-")))


def windows(s, units):
    now = point(s.get("stage"))
    if not now:
        return []
    owned = {p.get("name") for p in (s.get("roster") or {}).values()}
    accessible = (
        owned
        | set(s.get("unlocked") or ())
        | set(s.get("shop") or ())
        | set(s.get("seen_unlocks") or ())
    )
    result = []
    for n in units:
        req = requirement(n)
        if not req or n in accessible:
            continue
        cutoff, default = req
        override = (s.get("verified_unlock_rolls") or {}).get(n)
        checked = type(override) is int and 0 < override <= 10
        needed = override if checked else default
        count = sum(
            v
            for k, v in (s.get("confirmed_rolls") or {}).items()
            if point(k) and point(k) < cutoff
        )
        left = max(0, needed - count)
        expired = now >= cutoff and left > 0
        label = f"{cutoff[0]}-{cutoff[1]}"
        if not left:
            msg = f"{n}已完成刷新，等商店出现确认"
        elif expired:
            msg = f"{n}已过{label}窗口，未见解锁，暂停追牌并比较替代路线"
        else:
            msg = f"{n}需在{label}前刷{needed}次，已确认{count}次，预留最多{left * 2}金"
        result.append(
            dict(
                name=n,
                deadline=label,
                required=needed,
                confirmed=count,
                remaining=left,
                expired=expired,
                client_verified=checked,
                notice=msg,
                last_round=now == (cutoff[0], cutoff[1] - 1),
            )
        )
    return result


def actionable_guide(s, g):
    checks = windows(s, g["units"])
    if not checks:
        return g
    s["unlock_windows"] = checks
    missed = {r["name"] for r in checks if r["expired"]}
    if not missed:
        return g
    updated = dict(g)
    for key in ("units", "keep", "chase", "carries", "order"):
        updated[key] = [
            n for n in g.get(key, []) if not isinstance(n, str) or n not in missed
        ]
    for key in ("positions", "items", "target_stars"):
        updated[key] = {n: x for n, x in (g.get(key) or {}).items() if n not in missed}
    if g.get("level_plan"):
        stage = dict(g["level_plan"])
        for key in ("added", "removed", "next_add", "next_remove", "core"):
            stage[key] = [n for n in stage[key] if n not in missed]
        stage["units"] = [
            u
            for u in stage["units"]
            if u["name"] not in missed and u["for_unit"] not in missed
        ]
        stage["positions"] = dict(updated["positions"])
        updated["level_plan"] = stage
    updated["unavailable"] = sorted(missed)
    return updated
