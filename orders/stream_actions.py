"""Portable S19 action plans and predictions for offline replay.

compile_action returns JSON data, never mouse events. All cell names are semantic.
Only pickup waypoints use coordinates, normalized to a 2048 x 1152 playing area.
simulate is a prediction on a copy, not confirmation. pending_read blocks the next
action whenever the postcondition depends on a new, unseen observation.
"""

from __future__ import annotations

from collections import Counter
from copy import deepcopy
from math import hypot, isfinite

import tft
from .engine import (
    AUGS,
    BENCH,
    CELLS,
    FORMS,
    ITEMS,
    META,
    NEED,
    POS,
    RULE,
    UNITS,
    at,
    check_command,
    equip,
    names_ok,
    number,
    require,
    search_steps,
    shop_ok,
)

# Scheduling allowances (ms), not benchmark results. Actual latencies are separate.
_MS = dict(
    buy=550,
    sell=850,
    xp=400,
    roll=600,
    lock=400,
    move=750,
    swap=1700,
    equip=800,
    choose=650,
    battle=800,
    stop=0,
)


def _command(c):
    require(isinstance(c, dict) and isinstance(c.get("op"), str), "动作格式错误")
    op = c["op"]
    if op in ("collect", "battle"):
        fields = {"route", "targets"} if op == "collect" else set()
        require(fields <= c.keys() <= fields | META, "动作参数缺失或多余")
        check_command(dict({k: v for k, v in c.items() if k in META}, op="stop"))
        if op == "collect":
            require(
                isinstance(c["route"], list)
                and 1 <= len(c["route"]) <= 32
                and all(_point(p) for p in c["route"]),
                "拾取路线不完整",
            )
            ids = c["targets"]
            require(
                isinstance(ids, list)
                and ids
                and all(isinstance(v, str) and v for v in ids)
                and len(ids) == len(set(ids)),
                "待拾取目标格式错误",
            )
    else:
        check_command(c)
    return op


def _point(p):
    return (
        isinstance(p, (list, tuple))
        and len(p) == 2
        and all(
            type(v) in (int, float) and 0 <= v < bound and isfinite(v)
            for v, bound in zip(p, (2048, 1152))
        )
    )


def _check_state(s, c):
    require(isinstance(s, dict), "需要结构化局面")
    require(s.get("game", "TFT") == "TFT" and s.get("set", 19) == 19, "游戏或赛季不符")
    require(
        s.get("ready", s.get("confirmed")) is True
        and s.get("confirmed", True) is True
        and not s.get("stale")
        and not s.get("paused")
        and not s.get("unknowns")
        and not s.get("pending_read")
        and not s.get("stop_requested")
        and s.get("own_board", True) is True,
        "等待已确认己方局面",
    )
    require(
        not s.get("dragging") and not s.get("selected") and not s.get("off"),
        "存在选中、拖动或离格棋子",
    )
    rnd = s.get("round")
    require(
        isinstance(rnd, str)
        and rnd in tft.tab()["schedule"]
        and rnd == c.get("round", rnd),
        "回合无效或已变化",
    )
    rev = s.get("rev", 0)
    require(number(rev) and c.get("rev", rev) == rev, "局面版本已变化")
    if c["op"] == "choose":
        require(s.get("phase") in ("augment", "armory", "carousel"), "当前没有选择界面")
    else:
        require(
            s.get("phase") == "prepare" and not s.get("offers"),
            "非备战阶段或存在选择界面",
        )
    require(
        isinstance(s.get("goal", {}), dict) and number(_floor(s)),
        "留金参数错误",
    )


def _floor(s):
    goal = s.get("goal", {})
    return goal.get("floor", goal.get("reserve", 0))


def _blocked(s):
    result = set()
    for cells in (s.get("blocked", ()), s.get("goal", {}).get("blocked", ())):
        require(
            isinstance(cells, (list, tuple, set)) and all(k in POS for k in cells),
            "特殊格位不明",
        )
        result.update(cells)
    return result


def _gear_ok(gear):
    return (
        names_ok(gear, ITEMS)
        and len(gear) <= 3
        and all(n == 1 or not ITEMS[k]["unique"] for k, n in Counter(gear).items())
        and sum(ITEMS[k]["category"] == "散件" for k in gear) <= 1
    )


def _board(s):
    pieces = s.get("pieces")
    blocked = _blocked(s)
    require(
        isinstance(pieces, dict) and all(k in POS and k not in pieces for k in blocked),
        "棋盘或特殊占位不明",
    )
    if "loc" in s:
        require(
            isinstance(s["loc"], dict)
            and s["loc"].keys() - set(blocked) == pieces.keys(),
            "位置与棋子记录不一致",
        )
    count = 0
    for k, p in pieces.items():
        require(k in POS and isinstance(p, dict), "格位或棋子记录无效")
        n = p.get("name")
        require(n in (None, "?") or n in UNITS, "未知弈子")
        require(p.get("stars") is None or number(p["stars"], 1, 3), "星级越界")
        require(p.get("gear") is None or _gear_ok(p["gear"]), "装备无效")
        if k in CELLS:
            count += UNITS[n]["slots"] if n in UNITS else 1
    require(
        not FORMS.issubset({p.get("name") for p in pieces.values()}), "阿卡丽形态冲突"
    )
    require(number(s.get("level"), 1, 10) and count <= s["level"], "人口已满或等级无效")
    return count


def _insert(s, name):
    """Deterministic field-first merge. Unknown gear stays unknown across upgrades."""
    pieces = s["pieces"]
    require(
        all(
            p.get("name") in UNITS and (p["name"] != name or p.get("stars") is not None)
            for p in pieces.values()
        ),
        "存在可能参与升星的未知棋子",
    )
    gear = []
    stars = 1
    dst = None
    consumed = []
    while stars < 3:
        pair = [
            k
            for k in POS
            if k in pieces and pieces[k]["name"] == name and pieces[k]["stars"] == stars
        ]
        if len(pair) < 2:
            break
        require(len(pair) == 2, "同星棋子尚未完成结算")
        dst = pair[0]
        consumed.extend(pair)
        for cell in pair:
            worn = pieces.pop(cell).get("gear")
            gear = gear + worn if gear is not None and worn is not None else None
        require(gear is None or _gear_ok(gear), "合星后装备归属不明")
        stars += 1
    if dst is None:
        dst = next(
            (k for k in BENCH if k not in pieces and k not in _blocked(s)),
            None,
        )
    require(dst is not None, "没有可用备战席")
    pieces[dst] = dict(name=name, stars=stars, gear=gear)
    if "loc" in s:
        for k in consumed:
            if k != dst:
                s["loc"].pop(k, None)
        # This is a predicted occupancy, not a fabricated bar center.
        s["loc"][dst] = None
    return dict(cell=dst, name=name, stars=stars, consumed=consumed)


def _pay(s, amount):
    require(
        number(s.get("gold")) and s["gold"] - amount >= _floor(s),
        "金币不足或将低于留金线",
    )
    s["gold"] -= amount


def _pending(s, *keys):
    s.update(ready=False, pending_read=list(keys))
    if "confirmed" in s:
        s["confirmed"] = False


def _distance(a, b):
    return hypot(a[0] - b[0], a[1] - b[1])


def _segment_distance(a, b, p):
    dx, dy = b[0] - a[0], b[1] - a[1]
    den = dx * dx + dy * dy
    if not den:
        return _distance(p, a)
    t = max(0, min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / den))
    return _distance((a[0] + t * dx, a[1] + t * dy), p)


def _collect(s, c):
    start = s.get("avatar")
    require(_point(start), "小小英雄位置不明")
    drops = {}
    for d in s.get("drops", []):
        p = (d["x"], d["y"])
        require(
            _point(p) and isinstance(d["id"], str) and d["id"] not in drops,
            "掉落坐标或标识不明",
        )
        if d["id"] in c["targets"]:
            require(
                d.get("confirmed", True) is True
                and d.get("kind")
                in (
                    "blue",
                    "orb",
                    "blue_orb",
                    "coin",
                    "gold",
                    "蓝球",
                    "蓝色法球",
                    "法球",
                    "金币",
                ),
                "掉落类型或识别结果不明",
            )
        drops[d["id"]] = p
    require(set(c["targets"]) <= drops.keys(), "掉落目标已变化")
    obstacles = list(s.get("obstacles", []))
    # Use the same normalized grid as trial_run without importing the window driver.
    for cell in s.get("loc") or s.get("pieces") or ():
        if cell in CELLS:
            x, dx, y = (
                (596, 122, 474),
                (646, 126, 550),
                (564, 132, 634),
                (618, 136, 718),
            )[int(cell[1]) - 1]
            obstacles.append((x + (int(cell[3]) - 1) * dx, y, 56))
    for x, y, r in obstacles:
        require(
            _point((x, y)) and type(r) in (int, float) and 0 <= r <= 2048,
            "障碍物信息错误",
        )
    path = [start] + c["route"]
    for point in path[1:]:
        x, y = point
        require(350 <= x <= 1680 and 150 <= y <= 750, "落点越出棋盘安全区域")
        require(
            all(_distance(point, other) >= 65 for other in drops.values()),
            "落点离法球或金币过近",
        )
        require(
            all(_distance(point, (x, y)) > r for x, y, r in obstacles),
            "落点在禁点范围内",
        )
    for target in c["targets"]:
        require(
            any(
                _segment_distance(a, b, drops[target]) <= 36
                for a, b in zip(path, path[1:])
            ),
            "路线未经过掉落范围",
        )
    _pending(s, "avatar", "drops", "gold", "items", "pieces")
    # Waypoints must be observed individually; the endpoint never proves a pickup.
    return [dict(op="walk", point=list(p), verify="avatar") for p in path[1:]] + [
        dict(op="readback", targets=list(c["targets"]), fields=list(s["pending_read"]))
    ]


def _xp_clicks(s, level):
    require(s.get("mode") == "Standard19", "试炼升级费用和经验未校准")
    current = s.get("level")
    xp = s.get("xp")
    require(
        number(current, 1, 9)
        and current < level <= 10
        and number(xp, 0, NEED[current] - 1),
        "经验不明、等级已满足或目标无效",
    )
    gap = sum(NEED[i] for i in range(current, level)) - xp
    return (gap + RULE["buy_xp_gain"] - 1) // RULE["buy_xp_gain"]


def _experience(s):
    require(_xp_clicks(s, s["level"] + 1) > 0, "经验无效")
    _pay(s, RULE["buy_xp_cost"])
    s["xp"] += RULE["buy_xp_gain"]
    while s["level"] < 10 and s["xp"] >= NEED[s["level"]]:
        s["xp"] -= NEED[s["level"]]
        s["level"] += 1
    if s["level"] == 10:
        s["xp"] = 0
    return [
        dict(op="buy_xp"),
        dict(op="readback", gold=s["gold"], level=s["level"], xp=s["xp"]),
    ]


def _reroll(s):
    require(s.get("mode") == "Standard19", "试炼刷新费用未校准")
    require(s.get("locked") is False, "商店锁定或锁定状态不明")
    limit = s.get("goal", {}).get("max_rolls", 100)
    require(
        number(s.get("rolls", 0)) and number(limit) and s.get("rolls", 0) < limit,
        "刷新次数超限",
    )
    _pay(s, RULE["reroll_cost"])
    s["rolls"] = s.get("rolls", 0) + 1
    if s.get("next_shops"):
        row = s["next_shops"].pop(0)
        require(shop_ok(row), "后续商店记录不完整")
        s["shop"] = row
    else:
        s["shop"] = ["?"] * 5
        _pending(s, "shop")
    return [dict(op="refresh"), dict(op="readback", gold=s["gold"], fields=["shop"])]


def _place(s, c):
    op, src = c["op"], c["src"]
    actor = at(s, src, c["name"])
    selected = dict(op="await_selection", cell=src, name=c["name"])
    steps = [dict(op="select_cell", cell=src), selected]
    if op == "sell":
        require(
            c["name"] not in s.get("goal", {}).get("protect", []), "受保护棋子不出售"
        )
        require(
            src in BENCH and actor.get("stars") == 1 and actor.get("gear") == [],
            "仅出售已确认的备战席一星空装棋子",
        )
        price = UNITS[c["name"]]["cost"]
        require(number(s.get("gold")), "售前余额不明")
        require(actor.get("sell_price", price) == price, "售价和预计回款不一致")
        selected.update(price=price, stars=1, gear=[])
        s["gold"] += price
        del s["pieces"][src]
        s.get("loc", {}).pop(src, None)
        return steps + [
            dict(op="sell_zone"),
            dict(op="readback", empty=src, gold=s["gold"]),
        ]
    dst = c["dst"]
    require(dst not in _blocked(s), "目标格有特殊物体")
    selected.update(grid=True)
    if op == "move":
        require(dst not in s["pieces"], "目标已占用，需明确交换")
        s["pieces"][dst] = s["pieces"].pop(src)
        s.get("loc", {}).pop(src, None)
    else:
        at(s, dst, c["other"])
        s["pieces"][dst], s["pieces"][src] = s["pieces"][src], s["pieces"][dst]
        if "loc" in s:
            s["loc"][src] = None
    if "loc" in s:
        s["loc"][dst] = None
    return steps + [
        dict(op="place_cell", cell=dst),
        dict(op="readback", cells={src: c.get("other"), dst: c["name"]}),
    ]


def _choose(s, c):
    offers = s.get("offers")
    phase = s["phase"]
    n = c["slot"] - 1
    target = c["name"]
    require(
        isinstance(offers, list) and n < len(offers) and offers[n] == target,
        "选项已变化",
    )
    if phase == "augment":
        require(AUGS[target] == 1, "强化名称不明或重名")
    elif phase == "armory":
        require(target in ITEMS, "装备选项无效")
    else:
        require(target in UNITS, "选秀选项无效")
    # An augment may trigger a secondary choice or change the economy.
    _pending(s, "phase", "offers", "chosen", "items", "pieces", "gold")
    return [
        dict(op="choose_slot", slot=n + 1, name=target),
        dict(op="readback", fields=list(s["pending_read"])),
    ]


def _primitive(s, c):
    op = c["op"]
    if op == "collect":
        return _collect(s, c)
    if op == "choose":
        return _choose(s, c)
    if op == "lock":
        require(
            type(s.get("locked")) is bool and s["locked"] != c["locked"],
            "锁定状态未知或已满足",
        )
        s["locked"] = c["locked"]
        return [dict(op="toggle_lock"), dict(op="readback", locked=c["locked"])]
    if op == "xp":
        return _experience(s)
    if op == "roll":
        return _reroll(s)
    count = _board(s)
    require(s.get("count", count) == count, "场上人口与名册不一致")
    if op == "buy":
        j, name = c["slot"], c["name"]
        require(shop_ok(s.get("shop")) and s["shop"][j - 1] == name, "商店目标变化")
        _pay(s, UNITS[name]["cost"])
        s["shop"][j - 1] = "-"
        added = _insert(s, name)
        steps = [
            dict(op="shop_slot", slot=j, name=name),
            dict(op="readback", gold=s["gold"], empty_slot=j, **added),
        ]
    elif op in ("sell", "move", "swap"):
        steps = _place(s, c)
    elif op == "equip":
        target = at(s, c["dst"], c["name"])
        require(
            names_ok(s.get("items"), ITEMS) and _gear_ok(target.get("gear")),
            "库存或持装不明",
        )
        require(c["item"] in s["items"], "库存中没有该物品")
        slot = s["items"].index(c["item"]) + 1
        equip(s, c)
        steps = [
            dict(op="select_item", item=c["item"], slot=slot),
            dict(op="await_selection", item=c["item"]),
            dict(op="give_item", cell=c["dst"], name=c["name"]),
            dict(
                op="readback",
                cell=c["dst"],
                gear=deepcopy(target["gear"]),
                items=list(s["items"]),
            ),
        ]
    elif op == "battle":
        require(
            s.get("mode") == "trial"
            and s.get("button") is True
            and count == s["level"],
            "尚未确认试炼模式、满人口和开战按钮",
        )
        _pending(s, "phase", "round", "button")
        return [
            dict(op="trial_battle"),
            dict(op="readback", button=False, fields=["phase", "round"]),
        ]
    else:
        raise ValueError("未展开宏动作")
    s["count"] = _board(s)
    steps[-1]["count"] = s["count"]
    return steps


def _derive(s, c):
    op = _command(c)
    require(isinstance(s, dict), "需要结构化局面")
    a = deepcopy(s)
    if op == "stop":
        a.update(ready=False, stop_requested=True)
        return [dict(op="stop")], a
    _check_state(s, c)
    steps = []
    if op == "level_to":
        commands = [dict(op="xp")] * _xp_clicks(a, c["level"])
    elif op == "roll_for":
        require(shop_ok(a.get("shop")), "找牌前需完整商店")
        a.setdefault("rolls", 0)
        _board(a)
        commands = search_steps(
            c,
            lambda: a,
            _floor(a),
            lambda b: all(k in b["pieces"] or k in _blocked(b) for k in BENCH),
        )
    else:
        commands = [c]
    for cmd in commands:
        steps.append(
            dict(op="check", action=cmd["op"], round=a["round"], rev=a.get("rev", 0))
        )
        steps.extend(_primitive(a, cmd))
        a["rev"] = a.get("rev", 0) + 1
        if a.get("pending_read"):
            # Do not unroll more purchases without seeing the newly refreshed shop.
            break
    return steps, a


def _validated(s, action):
    try:
        return _derive(s, action)
    except (TypeError, KeyError, IndexError, AttributeError, OverflowError) as exc:
        raise ValueError("状态或动作结构无效") from exc


def compile_action(s: dict, action: dict) -> list[dict]:
    """Return an isolated plan with checks and readbacks, never an executable input."""
    return _validated(s, action)[0]


def simulate(s: dict, action: dict) -> dict:
    """Project the action without changing its arguments or consulting future frames."""
    return _validated(s, action)[1]


def estimate_ms(action: dict, s: dict | None = None) -> int:
    """Planning allowances. Supply s for an exact XP click count or pickup distance."""
    op = _command(action)
    if op == "level_to":
        return _MS["xp"] * (1 if s is None else _xp_clicks(s, action["level"]))
    if op == "roll_for":
        return _MS["roll"] * action["max_rolls"] + _MS["buy"] * sum(
            action["targets"].values()
        )
    if op == "collect":
        route = action["route"]
        path = [s["avatar"]] + route if s and _point(s.get("avatar")) else route
        length = sum(_distance(a, b) for a, b in zip(path, path[1:]))
        return (
            (0 if len(path) > len(route) else 1000)
            + len(route) * 150
            + round(3 * length)
        )
    return _MS[op]
