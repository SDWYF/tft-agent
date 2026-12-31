"""S19 离线准备与选择策略，每次只返回一条指令，不访问 Session 或后续商店。

思路见 research/projects/README.md 中的 tft-advisor（分项适配度）、
TFTMuZeroAgent（先验算购买）和 tft_rl（观测隔离）。评分是本地启发式，
没有训练或实战校准，不推断对手、解锁进度、特殊经济或单回合胜率。
"""

from __future__ import annotations

from collections import Counter
from functools import lru_cache
import re

import tft
from .engine import (
    AUGS,
    BENCH,
    CELLS,
    FORMS,
    ITEMS,
    RULE,
    UNITS,
    number,
    occupancy,
    project,
    validate,
)


_CHOICE_TABLES = {"augment": AUGS, "armory": ITEMS, "carousel": UNITS}


def _check_preferences(goal):
    for key in ("align_board", "lock_targets", "opening_pairs"):
        if key in goal and type(goal[key]) is not bool:
            raise ValueError(f"{key} 必须为布尔值")
    preferences = goal.get("choice_priority", {})
    if not isinstance(preferences, dict):
        raise ValueError("choice_priority 应按阶段列出偏好")
    for phase, names in preferences.items():
        if (
            phase not in _CHOICE_TABLES
            or not isinstance(names, list)
            or any(not isinstance(n, str) or n not in _CHOICE_TABLES[phase] for n in names)
            or len(names) != len(set(names))
        ):
            raise ValueError(f"选择偏好无效或重复：{phase}")


def _choose(s, goal):
    """只按明确的偏好顺序匹配同一阶段的完整名称，不估计附带效果。"""
    phase = s["phase"]
    preferences = goal.get("choice_priority", {}).get(phase, [])
    name = next((n for n in preferences if n in s["offers"]), None)
    if name is None:
        return dict(op="stop", reason="没有匹配当前选项的明确偏好")
    if s["offers"].count(name) != 1 or (phase == "augment" and AUGS[name] != 1):
        return dict(op="stop", reason="首选名称存在歧义，请重新确认")
    label = {"augment": "强化", "armory": "武器库", "carousel": "选秀"}[phase]
    action = dict(
        op="choose",
        name=name,
        slot=s["offers"].index(name) + 1,
        round=s["round"],
        rev=s["rev"],
        reason=f"按{label}偏好选择{name}，选择后需重新观测",
    )
    try:
        project(s, action)
    except ValueError as exc:
        return dict(op="stop", reason=f"暂不能确认选择结果：{exc}")
    return action


@lru_cache(maxsize=1)
def _pool():
    comps = {c["id"]: c for c in tft.read("meta/comps.json")["comps"] if c["source"] == "tftez"}
    ranked = tft.rank("site", len(comps))["results"]
    return tuple(comps[r["id"]] for r in ranked)


def _direction(s, goal, copies, cash):
    """沿用 tft.pivot 的交并比，另计已投资的张数和正确持装者。"""
    pool = _pool()
    held = set(copies)
    if "comp_id" in goal:
        comp = next((c for c in pool if c["id"] == goal["comp_id"]), None)
        if comp is None or FORMS <= held | set(comp["units"]):
            raise ValueError("指定阵容不存在或阿卡丽形态冲突")
        return comp

    bag = Counter(s["items"])
    worn = {}
    for p in s["pieces"].values():
        worn.setdefault(p["name"], Counter()).update(p["gear"])
    visible = {n for n in s["shop"] if n != "-" and UNITS[n]["cost"] <= cash}
    choices = []
    for rank, c in enumerate(pool):
        names = set(c["units"])
        if FORMS <= held | names or not names & (held | visible):
            continue
        common = names & held
        invested = sum(min(copies[n] - 1, 2) for n in common)
        equipped, missing = 0, Counter()
        for name, items in c["items"].items():
            desired = Counter(items)
            if name in worn:
                equipped += (desired & worn[name]).total()
                desired -= worn[name]
            missing.update(desired)
        # 已穿在指定弈子身上的成装比背包里同件更有约束力，避免重复计数。
        # 有持牌后，整排商店的波动最多贡献 0.10；空场开局仍可据商店起手。
        score = (
            len(common) / len(names | held)
            + 0.04 * min(invested, 3)
            + 0.05 * min(equipped, 3)
            + 0.02 * min((bag & missing).total(), 3)
            + (0.02 if held else 0.06) * len((visible - held) & names)
            + 0.04 * (1 - rank / len(pool))
        )
        choices.append((score, c))
    return max(choices, key=lambda x: x[0])[1] if choices else None


def _deploy(s, comp):
    pieces = s["pieces"]
    free = s["level"] - occupancy(s)
    board = {pieces[k]["name"] for k in CELLS if k in pieces}
    # 不把已有装备的低星本体换下，也不假定装备能自动转移。
    for dst in CELLS:
        if dst not in pieces or pieces[dst]["gear"]:
            continue
        name = pieces[dst]["name"]
        stronger = [
            k
            for k in BENCH
            if k in pieces
            and pieces[k]["name"] == name
            and pieces[k]["stars"] > pieces[dst]["stars"]
        ]
        if stronger:
            src = max(stronger, key=lambda k: pieces[k]["stars"])
            return dict(
                op="swap",
                src=src,
                dst=dst,
                name=name,
                other=name,
                reason="用备战席同名高星弈子替换场上无装备低星弈子",
            )
    options = [
        k
        for k in BENCH
        if k in pieces
        and pieces[k]["name"] not in board
        and UNITS[pieces[k]["name"]]["slots"] <= free
    ]
    if not options:
        return None

    def priority(k):
        p = pieces[k]
        return (
            p["name"] in comp["units"],
            p["stars"],
            p["name"] in comp["items"],
            len(p["gear"]),
            UNITS[p["name"]]["cost"],
        )

    src = max(options, key=priority)
    name = pieces[src]["name"]
    # 只用明确行列。TFTez 的 positions_raw 尚未核对编码。
    for b in tft.read("meta/boards.json")["boards"]:
        if (
            b["population"] == s["level"]
            and b["kind"] == "fixed"
            and set(b["units"]) <= set(comp["units"])
        ):
            for pos in b["positions"]:
                dst = f"r{pos['row']}c{pos['column']}"
                if pos["unit"] == name and dst in CELLS and dst not in pieces:
                    return dict(
                        op="move", src=src, dst=dst, name=name, reason="参考同等级 TFTNotes 站位"
                    )
    ranged = UNITS[name]["stats"]["range"] >= 3
    rows = (4, 3, 2, 1) if ranged else (1, 2, 3, 4)
    dst = next(
        f"r{i}c{j}" for i in rows for j in (4, 3, 5, 2, 6, 1, 7) if f"r{i}c{j}" not in pieces
    )
    return dict(op="move", src=src, dst=dst, name=name, reason="补足人口，按射程安排前后排")


def _align(s, comp):
    """只接受名单完全吻合、站位唯一的固定棋盘。每次至少归位一人。"""
    current = {k: s["pieces"][k]["name"] for k in CELLS if k in s["pieces"]}
    names = set(current.values())
    if len(names) != len(current) or not names <= set(comp["units"]):
        return None
    layouts = set()
    for b in tft.read("meta/boards.json")["boards"]:
        if b["population"] != s["level"] or b["kind"] != "fixed" or set(b["units"]) != names:
            continue
        layout = tuple(sorted((f"r{p['row']}c{p['column']}", p["unit"]) for p in b["positions"]))
        cells = {k for k, _ in layout}
        if (
            len(layout) == len(cells) == len(names)
            and cells <= set(CELLS)
            and {n for _, n in layout} == names
        ):
            layouts.add(layout)
    if len(layouts) != 1:
        return None
    for dst, name in layouts.pop():
        if current.get(dst) == name:
            continue
        src = next(k for k, n in current.items() if n == name)
        action = dict(src=src, dst=dst, name=name, reason="按同人口同名单的 TFTNotes 固定站位归位")
        if dst in current:
            return dict(op="swap", other=current[dst], **action)
        return dict(op="move", **action)
    return None


def _equipment(s, comp):
    bag = Counter(s["items"])
    if not bag:
        return None
    for name, desired in comp["items"].items():
        dst = max(
            (k for k in CELLS if k in s["pieces"] and s["pieces"][k]["name"] == name),
            key=lambda k: s["pieces"][k]["stars"],
            default=None,
        )
        if not dst:
            continue
        worn = s["pieces"][dst]["gear"]
        if any("窃贼手套" in g for g in worn):
            continue
        loose = [g for g in worn if ITEMS[g]["category"] == "散件"]
        if len(loose) > 1 or len(worn)-len(loose)>=3:
            continue
        missing = Counter(desired) - Counter(worn)
        # 优先完成已经挂在身上的散件，避免先塞满第三格后无法合成。
        if loose:
            for item in missing:
                parts = ITEMS[item]["components"]
                if (
                    ITEMS[item]["category"] != "可合成"
                    or loose[0] not in parts
                    or (item in worn and ITEMS[item]["unique"])
                ):
                    continue
                needed = Counter(parts) - Counter(loose)
                if len(parts) == 2 and needed <= bag and tft.combine(*parts)["name"] == item:
                    return dict(
                        op="equip",
                        dst=dst,
                        name=name,
                        item=next(iter(needed)),
                        reason=f"补足散件合成{item}",
                    )
        for item in missing:
            if ITEMS[item]["category"] != "可合成" or (item in worn and ITEMS[item]["unique"]):
                continue
            if bag[item]:
                if len(worn)>=3 or (loose and len(worn)==2):
                    continue
                give = item
            else:
                parts = ITEMS[item]["components"]
                if len(parts) != 2 or loose or len(worn) > 1:
                    continue
                if not Counter(parts) <= bag or tft.combine(*parts)["name"] != item:
                    continue
                give = parts[0]
            return dict(op="equip", dst=dst, name=name, item=give, reason=f"按推荐分配或合成{item}")
    return None


def decide(state: dict, goal: dict) -> dict:
    """每次只根据本帧和目标返回一个动作。rolls 是本回合已用次数。"""
    s = state
    validate(s)
    if (
        s.get("unknowns")
        or s.get("stale")
        or ("hp" in s and not number(s["hp"], 1, 1000))
        or s.get("confirmed", True) is not True
        or s.get("stop_requested")
    ):
        return dict(op="stop", reason="局面不可信或已请求停止")
    _check_preferences(goal)
    floor, limit = goal.get("floor", 0), goal.get("max_rolls", 0)
    if not number(floor) or not number(limit, 0, 100):
        raise ValueError("保留金币或刷新上限无效")
    if s["phase"] in _CHOICE_TABLES:
        return _choose(s, goal)
    if s["phase"] != "prepare":
        return dict(op="stop", reason="当前阶段只允许观察")
    cash = s["gold"] - floor
    copies = Counter()
    for p in s["pieces"].values():
        copies[p["name"]] += 3 ** (p["stars"] - 1)
    # Optional opening heuristic. No VOD name, slot or timestamp enters this choice.
    if goal.get("opening_pairs") and s["round"].startswith("1-") and "comp_id" not in goal:
        fielded = {p["name"] for k, p in s["pieces"].items() if k in CELLS}
        affordable = [
            (i, n)
            for i, n in enumerate(s["shop"], 1)
            if n in fielded and UNITS[n]["cost"] == 1 and cash >= 1 and copies[n] in (1, 2)
        ]
        for slot, name in sorted(affordable, key=lambda pair: -copies[pair[1]]):
            action = dict(
                op="buy",
                slot=slot,
                name=name,
                round=s["round"],
                rev=s["rev"],
                reason="开局优先让场上一费弈子升星"
                if copies[name] == 2
                else "开局保留场上一费弈子的对子",
            )
            try:
                project(s, action)
            except ValueError:
                continue
            return action
    comp = _direction(s, goal, copies, cash)
    if not comp:
        return dict(op="stop", reason="持有弈子和预算内商店均未匹配阵容")
    style_level = re.search(r"\d+", comp["style"])
    target = goal.get("target_level", int(style_level[0]) if style_level else len(comp["units"]))
    if not number(target, 1, 10):
        raise ValueError("目标等级应为 1 至 10")

    def command(op, reason, **kwargs):
        return dict(
            op=op,
            reason=f"{comp['name']}（{comp['id']}）· {reason}",
            round=s["round"],
            rev=s["rev"],
            **kwargs,
        )

    wanted = {n for n in comp["units"] if copies[n] < 3 ** (comp["target_stars"].get(n, 2) - 1)}
    # 优先直接升星，其次补新成员和推荐持装者。保留原始商店槽号。
    offers = [(i, n) for i, n in enumerate(s["shop"], 1) if n in wanted]
    offers.sort(
        key=lambda x: (
            copies[x[1]] % 3 != 2,
            copies[x[1]] > 0,
            x[1] not in comp["items"],
            UNITS[x[1]]["cost"],
        )
    )
    for slot, name in offers:
        if UNITS[name]["cost"] > cash:
            continue
        action = command(
            "buy", "直接升星" if copies[name] % 3 == 2 else "保留目标弈子", slot=slot, name=name
        )
        try:
            project(s, action)
        except ValueError:
            continue
        return action
    action = (
        _deploy(s, comp) or _equipment(s, comp) or (goal.get("align_board") and _align(s, comp))
    )
    if action:
        return command(**action)
    if offers and goal.get("lock_targets"):
        if s["locked"]:
            return command("stop", "目标牌暂时无法购买，商店已锁")
        return command("lock", "目标牌暂时无法购买，按许可锁店", locked=True)
    if s["level"] < target:
        cost = tft.budget(s["level"], s["xp"], s["gold"], floor)["buy_now_cost"]
        if cost <= cash:
            return command("xp", f"本级还需{cost}金，升至{s['level'] + 1}级")
        return command("stop", "保留金币后不足以升一级，攒钱")
    if offers:
        return command("stop", "商店仍有目标牌，预算或备战席受限，停止消费")
    if s["locked"] or s["rolls"] >= limit or all(k in s["pieces"] for k in BENCH):
        return command(
            "stop",
            "商店已锁" if s["locked"] else "达到刷新上限" if s["rolls"] >= limit else "备战席已满",
        )
    odds = tft.tab()["shop_pct"][str(s["level"])]
    searchable = sorted(
        n
        for n in wanted
        if (not UNITS[n]["unlock"] or copies[n])
        and odds[UNITS[n]["shop_tier"] - 1]
        and RULE["reroll_cost"] + UNITS[n]["cost"] <= cash
    )
    if searchable:
        return command(
            "roll", f"第{s['rolls'] + 1}/{limit}次，预留购牌费用寻找{'、'.join(searchable)}"
        )
    return command("stop", "预算内无可确认的刷新目标")
