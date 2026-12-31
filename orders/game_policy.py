"""Offline trial recommendations. No window, input, network, or mutable match state.

Pass a single-game snapshot to review(). "pieces" contains confirmed champions
only. Use blocked_cells for dummies, anvils etc. Unknowns stop their own branch.
All recommendations require a new snapshot after purchase, swap or removal.
"""

from __future__ import annotations

from collections import Counter
from functools import lru_cache
from hashlib import sha256

import cv2
import numpy as np

import tft
from vision.frames import ROOT
from .engine import BENCH, CELLS, UNITS, ITEMS

BREAKS = {
    row["name"]: row["breakpoints"]
    for row in tft.season("traits")
    if row["unit"] == "不同弈子数"
}
# Reviewed unlock banner cards: center art differs less between shops than
# the top-right badge. A screenshot can identify a card, never a paid purchase.
_CARDS = (
    (
        "崔斯特",
        "947330609072.jpg",
        3,
        "7292c82f23e91cf43909853379d3e254fb705c500d651cb9b7feddf5ca9580a3",
    ),
    (
        "泽丽",
        "947329730133.jpg",
        4,
        "6867abab412add1bd4eda7f84abbe1d1ffd2850d4b40593940034c0af805c829",
    ),
    (
        "金克丝",
        "947328855978.jpg",
        5,
        "67a9e930da2f25df6c73e118b381ad07aea867d138c2e9651e1abd939dc95729",
    ),
    (
        "格温",
        "947329762649.jpg",
        5,
        "8e7043098d73c8548417bb9f70a032576e6e853998dbbf22905c407182941bdb",
    ),
    (
        "芮尔",
        "947330068484.jpg",
        3,
        "bb6fe67826f2b8e6f33f2f47a39e7510b55292a6dad1b92715728cf9884d16f5",
    ),
)


def _shop_strip(frame):
    if not isinstance(frame, np.ndarray) or frame.dtype != np.uint8:
        raise ValueError("需要原始 uint8 BGR 图像")
    if frame.shape == (1152, 2048, 3):
        return frame[996:1096]
    if frame.shape == (1440, 2560, 3):
        return cv2.resize(frame[1245:1370], (2048, 100), interpolation=cv2.INTER_AREA)
    raise ValueError("商店只支持 2048×1152 和 2560×1440")


@lru_cache(1)
def _card_templates():
    result = []
    for name, file, slot, digest in _CARDS:
        path = ROOT / "work" / "match" / file
        if not path.is_file():
            continue
        data = path.read_bytes()
        if sha256(data).hexdigest() != digest:
            continue
        strip = _shop_strip(
            cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        )
        x = 574 + (slot - 1) * 216
        result.append(
            (name, cv2.cvtColor(strip[12:92, x : x + 105], cv2.COLOR_BGR2GRAY))
        )
    return result


def resolve_shop(frame, shop):
    """Fill only previously unread cells; never replace an existing label."""
    if len(shop) != 5:
        raise ValueError("必须提供五格商店")
    if not any(n in (None, "?") for n in shop):
        return list(shop)
    # Below cost, all five portraits can go grayscale independently of the badge.
    strip, labels = _shop_strip(frame), list(shop)
    for i, current in enumerate(shop):
        if current not in (None, "?"):
            continue
        x = 574 + i * 216
        region = cv2.cvtColor(strip[4:100, x - 8 : x + 114], cv2.COLOR_BGR2GRAY)
        matches = sorted(
            (
                (
                    float(cv2.matchTemplate(region, tile, cv2.TM_CCOEFF_NORMED).max()),
                    name,
                )
                for name, tile in _card_templates()
            ),
            reverse=True,
        )
        if (
            matches
            and matches[0][0] >= 0.90
            and (len(matches) == 1 or matches[0][0] - matches[1][0] >= 0.12)
        ):
            labels[i] = matches[0][1]
    return labels


def _active(pieces):
    from .match_advice import traits

    return {t: row["active"] for t, row in traits(pieces).items() if row["active"]}


def _field(pieces):
    return {k: p for k, p in pieces.items() if k in CELLS}


def compatible(name, pieces, targets=()):
    """A relevant new unit either matches an explicit goal or builds a live synergy."""
    if name not in UNITS:
        return False
    if name in targets:
        return True
    field = {p["name"] for p in _field(pieces).values()}
    counts = Counter(t for n in field for t in UNITS[n]["traits"])
    return any(
        counts[t]
        and any(1 < b <= counts[t] + int(name not in field) for b in BREAKS.get(t, ()))
        for t in UNITS[name]["traits"]
    )


def _is_upgrade_candidate(name, pieces, unlocked):
    return (name in unlocked or UNITS[name]["cost"] >= 4) and compatible(name, pieces)


def scan_shop(state):
    """Examine all five slots, not just a preselected hunt list.

    Newly visible gated cards are tracked from the shop itself. Never infer that
    a predicted unlock condition has actually been met.
    """
    shop = state.get("shop") or []
    if len(shop) != 5:
        raise ValueError("必须提供五格商店")
    pieces = state.get("pieces", {})
    targets = set(state.get("targets", ()))
    unlocked = set(state.get("unlocked", ())) & UNITS.keys()
    seen = set(shop) | {p["name"] for p in pieces.values()}
    unlocked.update(n for n in seen if n in UNITS and UNITS[n].get("unlock"))
    unknown = [i for i, n in enumerate(shop, 1) if n not in UNITS and n != "-"]
    held = Counter(p["name"] for p in pieces.values() if p["stars"] == 1)
    upgraded = {p["name"] for p in pieces.values() if p["stars"] >= 2}
    free = set(BENCH) - pieces.keys() - set(state.get("blocked_cells", ()))
    gold = state.get("gold")
    available = None if type(gold) is not int else gold - state.get("reserve", 0)
    offers = []
    for slot, name in enumerate(shop, 1):
        if name not in UNITS:
            continue
        card = UNITS[name]
        complete = held[name] == 2
        tracked = (
            name in targets or complete or _is_upgrade_candidate(name, pieces, unlocked)
        )
        if not tracked or (name in upgraded and name not in targets and not complete):
            continue
        cost = card["cost"]
        aligned = compatible(name, pieces, targets)
        newly_relevant = name in unlocked and cost >= 4 and not held[name] and aligned
        priority = (
            newly_relevant,
            complete,
            name in targets,
            name in unlocked,
            cost,
            -slot,
        )
        offers.append(
            (
                priority,
                dict(
                    slot=slot,
                    name=name,
                    cost=cost,
                    merge=complete,
                    unlocked=name in unlocked,
                    unlock_priority=newly_relevant,
                    affordable=available is not None and available >= cost,
                    has_room=bool(free),
                ),
            )
        )
    ranked = [offer for _, offer in sorted(offers, reverse=True)]
    # One offer per review. A purchase can consume the pair and relocate the result.
    buy = next((row for row in ranked if row["affordable"] and row["has_room"]), None)
    return dict(
        offers=ranked,
        buy=buy,
        unknown_slots=unknown,
        unlocked=sorted(unlocked),
        hold_shop=bool(unknown or ranked),
        review_before_refresh=bool(unknown or ranked),
    )


def lineup(state):
    """Rank one promotion at a time, conserving useful active trait thresholds."""
    pieces = state["pieces"]
    board = _field(pieces)
    level = state["level"]
    before = _active(pieces)
    unlocked = set(state.get("unlocked", ()))
    protected = set(state.get("protect", ()))
    blocked = set(state.get("blocked_cells", ()))
    occupied = sum(UNITS[p["name"]]["slots"] for p in board.values())
    free = level - occupied
    if free < 0 or set(pieces) & blocked:
        return dict(
            promotion=None, reasons=["格位或人口矛盾，核对训练假人、小小英雄和特殊物体"]
        )
    options, reasons = [], []
    for src, p in pieces.items():
        if src not in BENCH:
            continue
        name = p["name"]
        unit = UNITS[name]
        if unit["slots"] != 1:
            continue
        field_stars = [u["stars"] for u in board.values() if u["name"] == name]
        if field_stars and max(field_stars) >= p["stars"]:
            continue
        if free:
            rows = (
                (2, 1)
                if unit["stats"]["range"] == 2
                else (4, 3)
                if unit["stats"]["range"] >= 3
                else (1, 2)
            )
            empty = next(
                (
                    f"r{r}c{c}"
                    for r in rows
                    for c in (3, 5, 4, 2, 6, 1, 7)
                    if f"r{r}c{c}" not in pieces.keys() | blocked
                ),
                None,
            )
            destinations = [empty] if empty else []
        else:
            destinations = list(board)
        for dst in destinations:
            old = board.get(dst)
            if old:
                old_name = old["name"]
                old_unit = UNITS[old_name]
                if (
                    old_name in protected
                    or dst in protected
                    or old.get("gear") != []
                    or old["stars"] >= 3
                ):
                    continue
                if name != old_name and field_stars:
                    continue
                same_name = name == old_name
                align = (unit["stats"]["range"] >= 3) == (
                    old_unit["stats"]["range"] >= 3
                )
                if not align or (old["stars"] > p["stars"] and unit["cost"] < 5):
                    continue
                if (
                    not same_name
                    and unit["cost"] <= old_unit["cost"]
                    and p["stars"] <= old["stars"]
                ):
                    continue
                if not (
                    same_name
                    or _is_upgrade_candidate(name, pieces, unlocked)
                    or name in state.get("targets", ())
                ):
                    continue
            proposed = {**board, dst: p}
            after = _active(proposed)
            lost = {t: n for t, n in before.items() if n > 1 and after.get(t, 0) < n}
            if lost:
                if unit.get("unlock") or name in unlocked:
                    reasons.append(
                        f"{src} 替换 {dst} 将降低 {'、'.join(lost)}，先保留待加人口"
                    )
                continue
            gained = {t: n for t, n in after.items() if n > before.get(t, 0)}
            # Compare actual slot and role rather than a named substitute. Do not
            # remove the last tank or take items away from an existing holder.
            if old and "坦克" in old_unit["role"] and "坦克" not in unit["role"]:
                if (
                    sum("坦克" in UNITS[u["name"]]["role"] for u in proposed.values())
                    < 2
                ):
                    continue
            rank = (
                unit["cost"] >= 4
                and compatible(name, pieces, state.get("targets", ())),
                len(gained),
                name in unlocked,
                (p["stars"], unit["cost"]),
                not old or "坦克" not in old_unit["role"],
                not old
                or old_unit["role"].endswith(("战士", "刺客"))
                == unit["role"].endswith(("战士", "刺客")),
                -old_unit["cost"] if old else 0,
                -int(dst[1]),
            )
            options.append(
                (
                    rank,
                    dict(
                        src=src,
                        dst=dst,
                        name=name,
                        outgoing=old["name"] if old else None,
                        active_before=before,
                        active_after=after,
                    ),
                )
            )
    chosen = max(options, key=lambda o: o[0])[1] if options else None
    if not chosen:
        for k, p in pieces.items():
            if k in BENCH and _is_upgrade_candidate(p["name"], pieces, unlocked):
                reasons.append(f"{p['name']}待比较，保留关键羁绊、持装主力和三星弈子")
    return dict(
        promotion=chosen, reasons=[] if chosen else list(dict.fromkeys(reasons))
    )


CORE_ARMOR = (
    "狂徒铠甲",
    "薄暮法袍",
    "日炎斗篷",
    "石像鬼石板甲",
    "棘刺背心",
    "巨龙之爪",
    "振奋盔甲",
    "圣盾使的誓约",
)


def tank_plan(state):
    """Select a main tank on the confirmed field and list equipment to consider."""
    board = _field(state["pieces"])
    tanks = []
    for cell, p in board.items():
        unit = UNITS[p["name"]]
        if "坦克" not in unit["role"] or cell[1] not in ("1", "2"):
            continue
        stars = p["stars"]
        base = unit["health_by_star"][stars - 1]
        tanks.append(
            dict(
                cell=cell,
                name=p["name"],
                stars=stars,
                cost=unit["cost"],
                base_hp=base,
                armor=unit["stats"]["armor"],
                mr=unit["stats"]["magicResist"],
            )
        )
    tanks.sort(
        key=lambda t: (t["stars"], t["cost"], t["base_hp"], t["armor"] + t["mr"]),
        reverse=True,
    )
    if not tanks:
        return dict(primary=None, transfers=[], reasons=["没有已确认的前排坦克"])
    chosen = tanks[0]
    dest = chosen["cell"]
    result = dict(primary=chosen, candidates=tanks, transfers=[], reasons=[])
    current = board[dest].get("gear")
    if current is None or any(
        it not in ITEMS or ITEMS[it]["category"] == "散件" or "窃贼手套" in it
        for it in current
    ):
        result["reasons"].append("先核对主坦装备及散件合成风险")
        return result
    if "金制装备拆卸器" not in state.get("items", ()):
        result["reasons"].append("没有确认金制装备拆卸器，不建议拆装")
        return result
    planned = list(current)
    # Leave a control tank's mana item in place by re-equipping it after removal.
    for item in CORE_ARMOR:
        if len(planned) >= 3:
            break
        if item in planned:
            continue
        for t in tanks[1:]:
            src = t["cell"]
            donor = board[src]
            worn = donor.get("gear")
            if (
                not worn
                or item not in worn
                or donor["name"] in state.get("protect_gear", ())
                or src in state.get("protect_gear", ())
                or len(state.get("items", ())) + len(worn) > 10
            ):
                continue
            if any(
                i not in ITEMS or ITEMS[i]["category"] == "散件" or "窃贼手套" in i
                for i in worn
            ):
                continue
            if (t["stars"], t["cost"]) >= (chosen["stars"], chosen["cost"]):
                continue
            transfer = next((q for q in result["transfers"] if q["src"] == src), None)
            if transfer is None:
                transfer = dict(
                    src=src,
                    holder=t["name"],
                    dst=dest,
                    target=chosen["name"],
                    move=[],
                    return_to_source=list(worn),
                )
                result["transfers"].append(transfer)
            transfer["move"].append(item)
            transfer["return_to_source"].remove(item)
            planned.append(item)
            break
    result["planned"] = planned
    if result["transfers"]:
        result["reasons"].append(
            "金拆一次卸下全部装备。逐件重读背包，未移交的装备归还原持有人，核实后再决定下一次拆卸"
        )
    return result


def review(state):
    """Return offline recommendations, never commands. Caller supplies confirmed roster."""
    pieces = state.get("pieces", {})
    if (
        not isinstance(pieces, dict)
        or type(state.get("level")) is not int
        or not 1 <= state["level"] <= 10
        or any(
            k not in CELLS + BENCH
            or not isinstance(p, dict)
            or p.get("name") not in UNITS
            or type(p.get("stars")) is not int
            or not 1 <= p["stars"] <= 3
            for k, p in pieces.items()
        )
    ):
        raise ValueError("先核实等级、格位、弈子与星级")
    shop = scan_shop(state)
    updated = dict(state, unlocked=shop["unlocked"])
    safe = (
        state.get("phase") == "prepare"
        and state.get("confirmed") is True
        and state.get("foreground", True) is True
        and not (set(pieces) & set(state.get("blocked_cells", ())))
        and sum(UNITS[p["name"]]["slots"] for p in _field(pieces).values())
        <= state["level"]
        and not any(
            state.get(k)
            for k in ("stale", "dragging", "stop_requested", "unknowns", "obscured")
        )
    )
    if not safe:
        return dict(
            advisory_only=True,
            paused=True,
            shop={**shop, "buy": None, "hold_shop": True},
            lineup=None,
            tank=None,
        )
    return dict(
        advisory_only=True,
        paused=False,
        shop=shop,
        lineup=lineup(updated),
        tank=tank_plan(updated),
        refresh_after="购买、升星、上阵或拆装后只用新状态重算",
    )
