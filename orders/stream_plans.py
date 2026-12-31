"""Pure S19 proposal functions for a shared, read-only observation.

The coordinator chooses a compatible subset, serializes actions, and rechecks
receipts. No input, frame capture, mutable sessions, or model calls live here.
Remaining times are guard budgets in ms, not measured durations.
"""

from __future__ import annotations

from collections import Counter
from math import cos, hypot, isfinite, pi, sin

import tft

from .stream_actions import estimate_ms
from .engine import (
    BENCH,
    CELLS,
    FORMS,
    ITEMS,
    NEED,
    POS,
    RULE,
    UNITS,
    names_ok,
    number,
    occupancy,
    shop_ok,
)

BREAKS = {t["name"]: frozenset(t["breakpoints"]) for t in tft.season("traits")}
COMPS = {
    c["id"]: c for c in tft.read("meta/comps.json")["comps"] if c["source"] == "tftez"
}
TARGET_KINDS = frozenset(
    ("blue", "orb", "blue_orb", "coin", "gold", "蓝球", "蓝色法球", "法球", "金币")
)


def _available(s):
    return (
        s.get("ready", s.get("confirmed")) is True
        and s.get("phase") == "prepare"
        and s.get("game", "TFT") == "TFT"
        and s.get("set", 19) == 19
        and s.get("mode") in ("trial", "standard", "Standard19")
        and isinstance(s.get("round"), str)
        and s["round"] in tft.tab()["schedule"]
        and s.get("confirmed", True) is True
        and s.get("own_board", True) is True
        and not any(
            s.get(k)
            for k in (
                "stale",
                "stop_requested",
                "paused",
                "dragging",
                "selected",
                "pending_read",
                "off",
                "offers",
                "unknowns",
            )
        )
        and isinstance(s.get("goal", {}), dict)
        and number(s.get("goal", {}).get("floor", 0))
        and number(s.get("remaining_ms", 30000), 1, 10**9)
    )


def _candidate(s, priority, reason, steps):
    if steps and 250 + sum(estimate_ms(step, s) for step in steps) <= s.get(
        "remaining_ms", 30000
    ):
        return [{"priority": priority, "reason": reason, "steps": steps}]
    return []


def _board(s):
    if not _available(s) or not number(s.get("level"), 1, 10):
        return False
    pieces = s.get("pieces")
    if not isinstance(pieces, dict) or not pieces.keys() <= set(POS):
        return False
    for piece in pieces.values():
        if (
            not isinstance(piece, dict)
            or not isinstance(piece.get("name"), str)
            or piece["name"] not in UNITS
            or not number(piece.get("stars"), 1, 3)
        ):
            return False
        worn = piece.get("gear")
        if worn is not None and (
            not names_ok(worn, ITEMS)
            or len(worn) > 3
            or sum(ITEMS[i]["category"] == "散件" for i in worn) > 1
            or any(n > 1 and ITEMS[i]["unique"] for i, n in Counter(worn).items())
        ):
            return False
    if FORMS <= {p["name"] for p in pieces.values()}:
        return False
    n = occupancy(s)
    if n > s["level"] or not number(s.get("count", n), n, n):
        return False
    goal = s.get("goal", {})
    if "comp_id" in goal and (
        not isinstance(goal["comp_id"], str) or goal["comp_id"] not in COMPS
    ):
        return False
    for value in (
        goal.get("protect", []),
        goal.get("targets", []),
        goal.get("lineup", []),
    ):
        if not isinstance(value, (list, tuple, dict)) or any(
            not isinstance(n, str) or n not in UNITS for n in value
        ):
            return False
    for value in (s.get("blocked", []), goal.get("blocked", [])):
        if not isinstance(value, (list, tuple, set)) or any(
            k not in POS or k in pieces for k in value
        ):
            return False
    return "loc" not in s or (
        isinstance(s["loc"], dict) and s["loc"].keys() - _blocked(s) == pieces.keys()
    )


def _blocked(s):
    return set(s.get("blocked", ())) | set(s.get("goal", {}).get("blocked", ()))


def _targets(goal):
    names = set(goal.get("targets", ())) | set(goal.get("lineup", ()))
    if "comp_id" in goal:
        names.update(COMPS[goal["comp_id"]]["units"])
    return names


def _can_merge(pieces, name):
    # A chain must not combine two loose components or overflow a full item bar.
    # Unknown gear remains unknown in the execution ledger.
    worn = []
    for star in (1, 2):
        group = [p for p in pieces.values() if p["name"] == name and p["stars"] == star]
        if len(group) < 2:
            return True
        if len(group) > 2:
            return False
        for p in group:
            worn.extend(p.get("gear") or ())
        if (
            len(worn) > 3
            or sum(ITEMS[i]["category"] == "散件" for i in worn) > 1
            or any(n > 1 and ITEMS[item]["unique"] for item, n in Counter(worn).items())
        ):
            return False
    return True


def _upgrade(s, floor, protected, field, held):
    """One upgrade at a time. A sale and purchase are a single candidate."""
    pieces = s["pieces"]
    active = {t for n in field for t in UNITS[n]["traits"]}
    # Never break pairs, sell a holder or spend unconfirmed loot. Restrict
    # liquidation to one ordinary one-gold single, just as in trial_economy.
    spare = next(
        (
            k
            for k in BENCH
            if k in pieces
            and (p := pieces[k])["stars"] == 1
            and p.get("gear") == []
            and number(p.get("sell_price", 1), 1, 1)
            and held[p["name"]] == 1
            and p["name"] not in protected
            and p["name"] not in s["shop"]
            and UNITS[p["name"]]["cost"] == 1
            and not active.intersection(UNITS[p["name"]]["traits"])
        ),
        None,
    )
    options = []
    for j, name in enumerate(s["shop"], 1):
        if name not in field or UNITS[name]["cost"] > s["gold"] + 1 - floor:
            continue
        pair = [k for k, p in pieces.items() if p["name"] == name and p["stars"] == 1]
        if (
            len(pair) != 2
            or not any(k in CELLS for k in pair)
            or not any(k in BENCH for k in pair)
            or not _can_merge(pieces, name)
        ):
            continue
        cost = UNITS[name]["cost"]
        steps = []
        if s["gold"] - cost < floor:
            if spare is None or s.get("drops") or s["gold"] >= cost:
                continue
            steps.append(
                dict(op="sell", src=spare, name=pieces[spare]["name"], stars=1)
            )
        steps.append(dict(op="buy", name=name, slot=j))
        prefix = f"卖闲置{pieces[spare]['name']}换 1 金，" if len(steps) == 2 else ""
        reason = f"{prefix}买第 {j} 格{name}给场上对子升星"
        options.append(((len(steps), -cost, j), reason, steps))
    if options:
        _, reason, steps = min(options)
        return _candidate(s, 93, reason, steps)
    return []


def economy(s):
    """Budget cash once. Keep interest in standard, no assumed trial income."""
    if not _board(s) or not shop_ok(s.get("shop")) or not number(s.get("gold")):
        return []
    goal = s.get("goal", {})
    level = s["level"]
    gold = s["gold"]
    standard = s.get("mode") in ("Standard19", "standard")
    floor = goal.get("floor", goal.get("reserve", 0))
    if not number(floor) or not number(goal.get("target_level", level), 1, 10):
        return []
    if standard and goal.get("spend_interest") is not True:
        floor = max(
            floor,
            min(gold // RULE["interest_per"], RULE["interest_cap"])
            * RULE["interest_per"],
        )
    pieces = s["pieces"]
    field = {p["name"] for k, p in pieces.items() if k in CELLS}
    held = Counter(p["name"] for p in pieces.values())
    targets = _targets(goal)
    upgrade = _upgrade(s, floor, targets | set(goal.get("protect", ())), field, held)
    if upgrade:
        return upgrade
    cash = gold - floor
    if cash <= 0:
        if (
            standard
            and goal.get("lock_targets") is True
            and s.get("locked") is False
            and targets.intersection(s["shop"])
        ):
            return _candidate(
                s, 55, "预算不足，依目标保留本轮商店", [dict(op="lock", locked=True)]
            )
        return []
    # Buying XP uses live XP only. Never use the ordinary table in a trial.
    free = len(set(BENCH) - pieces.keys() - _blocked(s))
    bench_ready = any(
        k in BENCH and p["name"] not in field and UNITS[p["name"]]["slots"] == 1
        for k, p in pieces.items()
    )
    if standard and NEED[level] and number(s.get("xp"), 0, NEED[level] - 1):
        want = goal.get("target_level", 0)
        if want > level or (
            "target_level" not in goal and occupancy(s) == level and bench_ready
        ):
            budget = tft.budget(level, s["xp"], gold, floor)
            cost = budget["buy_now_cost"]
            if cost <= cash:
                steps = [dict(op="xp") for _ in range(cost // RULE["buy_xp_cost"])]
                proposal = _candidate(
                    s, 85, f"用 {cost} 金升级，经验到账后重算上阵", steps
                )
                if proposal:
                    return proposal
            if want > level:
                return []
    offers = []
    for j, name in enumerate(s["shop"], 1):
        if name == "-" or FORMS <= set(held) | {name}:
            continue
        pair = held[name] == 1 and any(
            p["name"] == name and p["stars"] == 1 for p in pieces.values()
        )
        if (name in targets and held[name] == 0) or (
            pair and goal.get("opening_pairs", True)
        ):
            offers.append((name not in targets, name not in field, j, name))
    steps = []
    used = set()
    for _, _, j, name in sorted(offers):
        cost = UNITS[name]["cost"]
        if (
            not free
            or cost > cash
            or name in used
            or FORMS <= set(held) | used | {name}
        ):
            continue
        step = dict(op="buy", name=name, slot=j)
        if (len(steps) + 1) * estimate_ms(step) + 250 > s.get("remaining_ms", 30000):
            break
        steps.append(step)
        used.add(name)
        cash -= cost
        free -= 1
    if steps:
        return _candidate(s, 72, f"按预算买目标和对子，预计余 {cash + floor} 金", steps)
    if (
        standard
        and goal.get("lock_targets") is True
        and s.get("locked") is False
        and any(name in targets for _, _, _, name in offers)
    ):
        return _candidate(
            s, 55, "预算不足，依目标保留本轮商店", [dict(op="lock", locked=True)]
        )
    limit = goal.get("max_rolls", 0)
    if (
        standard
        and free
        and not offers
        and not targets.intersection(s["shop"])
        and s.get("locked") is False
        and number(limit, 1, 100)
        and number(s.get("rolls"), 0, limit - 1)
        and not s.get("drops")
    ):
        odds = tft.tab()["shop_pct"][str(level)]
        if any(
            UNITS[n]["cost"] + RULE["reroll_cost"] <= cash
            and (held[n] or not UNITS[n]["unlock"])
            and odds[UNITS[n]["shop_tier"] - 1]
            for n in targets
        ):
            return _candidate(s, 40, "刷新一次，重读商店再决定", [dict(op="roll")])
    return []


def lineup(s):
    if not _board(s):
        return []
    pieces = s["pieces"]
    free = s["level"] - occupancy(s)
    goal = s.get("goal", {})
    desired = _targets(goal)
    bench = {k: pieces[k] for k in BENCH if k in pieces}
    board = {k: pieces[k] for k in CELLS if k in pieces}
    busy = set(pieces) | _blocked(s)
    steps = []
    # Test exact same-name promotion first; never bench a holder.
    if not free:
        for dst, unit in board.items():
            if unit.get("gear") != []:
                continue
            for src, p in bench.items():
                if p["name"] == unit["name"] and p["stars"] > unit["stars"]:
                    return _candidate(
                        s,
                        86,
                        "把同名高星棋子换上场",
                        [
                            dict(
                                op="swap",
                                name=p["name"],
                                other=unit["name"],
                                src=src,
                                dst=dst,
                            )
                        ],
                    )
    while free and bench:
        field = {p["name"] for p in board.values()}
        active = Counter(t for name in field for t in UNITS[name]["traits"])
        no_tank = not any("坦克" in UNITS[n]["role"] for n in field)
        options = []
        for k, p in bench.items():
            name = p["name"]
            card = UNITS[name]
            if card["slots"] > free:
                continue
            breaks = (
                sum(active[t] + 1 in BREAKS.get(t, ()) for t in card["traits"])
                if name not in field
                else 0
            )
            rank = (
                name in desired,
                no_tank and "坦克" in card["role"],
                breaks,
                name not in field,
                p["stars"],
                len(p.get("gear") or ()),
                card["cost"],
                card["stats"]["hp"],
            )
            options.append((rank, k))
        if not options:
            break
        src = max(options, key=lambda x: x[0])[1]
        p = bench.pop(src)
        card = UNITS[p["name"]]
        rows = (4, 3, 2, 1) if card["stats"]["range"] >= 3 else (1, 2, 3, 4)
        dst = next(
            (
                f"r{r}c{c}"
                for r in rows
                for c in (4, 3, 5, 2, 6, 1, 7)
                if f"r{r}c{c}" not in busy
            ),
            None,
        )
        if dst is None:
            break
        step = dict(op="move", src=src, dst=dst, name=p["name"])
        if (len(steps) + 1) * estimate_ms(step) + 250 > s.get("remaining_ms", 30000):
            break
        steps.append(step)
        board[dst] = p
        busy.add(dst)
        free -= card["slots"]
    return _candidate(s, 95, "按羁绊、前排需求和射程补上人口", steps)


DEFAULT_GEAR = {
    "坦克": (
        "石像鬼石板甲",
        "狂徒铠甲",
        "日炎斗篷",
        "巨龙之爪",
        "棘刺背心",
        "离子火花",
        "圣盾使的誓约",
    ),
    "魔法": (
        "蓝霸符",
        "朔极之矛",
        "珠光护手",
        "大天使之杖",
        "灭世者的死亡之帽",
        "虚空之杖",
        "莫雷洛秘典",
    ),
    "物理": (
        "无尽之刃",
        "最后的轻语",
        "鬼索的狂暴之刃",
        "巨人杀手",
        "海妖之怒",
        "死亡之刃",
    ),
    "战士": ("饮血剑", "泰坦的坚决", "正义之手", "斯特拉克的挑战护手", "夜之锋刃"),
}


def _recipe(item, worn, bag):
    target = ITEMS[item]
    if target["category"] != "可合成" or (target["unique"] and item in worn):
        return []
    loose = [x for x in worn if ITEMS[x]["category"] == "散件"]
    if (
        len(loose) > 1
        or len(worn) - len(loose) >= 3
        or any("窃贼手套" in g for g in worn)
        or item == "窃贼手套"
    ):
        return []
    # Only spend two bag components if both can be resolved in this transaction.
    # A recipe replaces its component; an existing finished item needs a free slot.
    if bag[item] and len(worn)<3 and not (loose and len(worn)==2):
        return [item]
    parts = target["components"]
    if len(parts) != 2 or (loose and loose[0] not in parts):
        return []
    needed = Counter(parts) - Counter(loose)
    if needed <= bag and (loose or len(worn) + needed.total() <= 3):
        return list(needed.elements())
    return []


def gear(s):
    if not _board(s) or not s.get("items") or not names_ok(s["items"], ITEMS):
        return []
    goal = s.get("goal", {})
    holds = goal.get("hold_items", [])
    if not names_ok(holds, ITEMS):
        return []
    bag = Counter(s["items"]) - Counter(holds)
    desired = goal.get("gear", COMPS.get(goal.get("comp_id"), {}).get("items", {}))
    if not isinstance(desired, dict) or any(
        n not in UNITS or not names_ok(v, ITEMS) for n, v in desired.items()
    ):
        return []
    options = []
    for cell in CELLS:
        if cell not in s["pieces"]:
            continue
        p = s["pieces"][cell]
        worn = p.get("gear")
        name = p["name"]
        if worn is None or (desired and name not in desired):
            continue
        unit = UNITS[name]
        role = unit["role"]
        category = (
            "坦克"
            if "坦克" in role
            else "战士"
            if role.endswith(("战士", "刺客"))
            else "魔法"
            if "魔法" in role
            else "物理"
        )
        wants = desired.get(name, DEFAULT_GEAR[category])
        missing = Counter(wants) - Counter(worn)
        for rank, item in enumerate(wants):
            if not missing[item]:
                continue
            parts = _recipe(item, worn, bag)
            if not parts:
                continue
            steps = [dict(op="equip", dst=cell, name=name, item=part) for part in parts]
            if len(steps) * estimate_ms(steps[0]) + 250 > s.get("remaining_ms", 30000):
                continue
            priority = (
                name in desired,
                p["stars"],
                unit["cost"],
                len(parts) == 1,
                -rank,
            )
            options.append(
                (
                    priority,
                    steps,
                    f"{name}穿戴{item}" if parts == [item] else f"给{name}合成{item}",
                )
            )
    if not options or s.get("drops"):
        return []
    _, steps, reason = max(options, key=lambda x: x[0])
    return _candidate(s, 76, reason, steps)


def _valid_point(point):
    return (
        isinstance(point, (list, tuple))
        and len(point) == 2
        and all(
            type(v) in (int, float) and isfinite(v) and 0 <= v < limit
            for v, limit in zip(point, (2048, 1152))
        )
    )


def _dist(a, b):
    return hypot(a[0] - b[0], a[1] - b[1])


def _clearance(a, b, p):
    dx, dy = b[0] - a[0], b[1] - a[1]
    scale = min(
        1, max(0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy or 1))
    )
    return hypot(a[0] + scale * dx - p[0], a[1] + scale * dy - p[1])


def _landing(a, p, legal):
    """Prefer a direct through-line. When the far side is blocked, use a bend."""
    x, y = p
    d = _dist(a, p)
    if d > 0:
        for offset in (88, 130, 175):
            b = (round(x + offset * (x - a[0]) / d), round(y + offset * (y - a[1]) / d))
            if legal(b):
                return [b]
    # A turn allows approaching from another angle without clicking on the loot.
    best = None
    for radius in (85, 145):
        for i in range(16):
            dx = round(radius * cos(i * pi / 8))
            dy = round(radius * sin(i * pi / 8))
            b = (round(x + dx), round(y + dy))
            if not legal(b):
                continue
            if _clearance(a, b, p) <= 30:
                path = [b]
            else:
                approach = (round(x - dx), round(y - dy))
                if not legal(approach):
                    continue
                path = [approach, b]
            cost = _dist(a, path[0]) + (_dist(*path) if len(path) > 1 else 0)
            if best is None or cost < best[0]:
                best = (cost, path)
        if best:
            return best[1]
    return []


def _pass_through(start, target, other_points, legal):
    """Nearby coin sprites often mark a single pile. Prefer one verified pass."""
    nearby = [p for p in other_points if p != target and _dist(p, target) <= 55]
    if nearby:
        other = min(nearby, key=lambda p: _dist(target, p))
        midpoint = ((target[0] + other[0]) / 2, (target[1] + other[1]) / 2)
        direct = _landing(start, midpoint, legal)
        if len(direct) == 1 and all(
            _clearance(start, direct[0], p) <= 32 for p in (target, other)
        ):
            return direct
    return _landing(start, target, legal)


def loot(s):
    if not _available(s) or not _valid_point(s.get("avatar")) or not s.get("drops"):
        return []
    if not isinstance(s["drops"], (list, tuple)) or len(s["drops"]) > 24:
        return []
    targets = {}
    seen = set()
    forbidden = []
    for drop in s["drops"]:
        if not isinstance(drop, dict):
            return []
        p = drop.get("x"), drop.get("y")
        tag = drop.get("id")
        if (
            not _valid_point(p)
            or not isinstance(tag, str)
            or not tag.strip()
            or tag in seen
        ):
            return []
        seen.add(tag)
        forbidden.append((*p, 70))
        if (
            isinstance(drop.get("kind"), str)
            and drop["kind"] in TARGET_KINDS
            and drop.get("confirmed", True) is True
        ):
            targets[tag] = p
    obstacles = s.get("obstacles", [])
    if not isinstance(obstacles, (list, tuple)):
        return []
    for obj in obstacles:
        if (
            not isinstance(obj, (list, tuple))
            or len(obj) != 3
            or not _valid_point(obj[:2])
            or type(obj[2]) not in (int, float)
            or not isfinite(obj[2])
            or not 0 <= obj[2] <= 2048
        ):
            return []
        forbidden.append(obj)
    # Grid centers in normalized 2048x1152 trial coordinates. Blood bars are not feet.
    for cell in s.get("loc") or s.get("pieces") or ():
        if cell in CELLS:
            x, dx, y = (
                (596, 122, 474),
                (646, 126, 550),
                (564, 132, 634),
                (618, 136, 718),
            )[int(cell[1]) - 1]
            forbidden.append((x + (int(cell[3]) - 1) * dx, y, 56))

    def legal(b):
        return (
            350 <= b[0] <= 1680
            and 150 <= b[1] <= 750
            and all(_dist(b, obj) > obj[2] for obj in forbidden)
        )

    start = s["avatar"]
    route = []
    ordered = []
    # Visit the nearest reachable target first. Mark every crossed target,
    # leaving any unreachable drops pending for the next observation.
    while targets and len(route) < 8:
        moved = False
        for tag in sorted(targets, key=lambda k: (_dist(start, targets[k]), k)):
            path = _pass_through(start, targets[tag], targets.values(), legal)
            if not path or len(path) + len(route) > 8:
                continue
            trial = dict(
                op="collect", route=route + list(map(list, path)), targets=[tag]
            )
            if estimate_ms(trial, s) + 250 > s.get("remaining_ms", 30000):
                continue
            for b in path:
                for hit, p in tuple(targets.items()):
                    if _clearance(start, b, p) <= 32:
                        ordered.append(hit)
                        del targets[hit]
                route.append(list(b))
                start = b
            moved = True
            break
        if not moved:
            break
    if not ordered:
        return []
    return [
        dict(
            priority=100,
            reason=f"走空地经过 {len(ordered)} 个掉落，到账后再算收支",
            steps=[dict(op="collect", route=route, targets=ordered)],
        )
    ]


PLANNERS = {"loot": loot, "economy": economy, "gear": gear, "lineup": lineup}
