"""Typed ordinary-game commands. Validation is pure and does not issue inputs.

Strategies submit a closed set of semantic actions. Legacy UI clicks can only
come from the original text channel. Compile against the current frame before
each dispatch, so a queued buy never relies on a previous shop slot.
"""

from typing import NamedTuple

import tft

from .engine import BENCH, ITEMS, POS, UNITS, number, require


class _Spec(NamedTuple):
    code: str
    fields: tuple[str, ...]
    optional: str | None = None


_ACTIONS = {
    "buy": _Spec("b", ("name",)),
    "sell": _Spec("s", ("src", "name")),
    "move": _Spec("m", ("src", "dst"), "name"),
    "equip": _Spec("e", ("item", "pos"), "result"),
    "level": _Spec("f", ("xp_clicks",)),
    "roll": _Spec("d", ()),
}
_KINDS = {spec.code: kind for kind, spec in _ACTIONS.items()}
_LEGACY_UI = frozenset(("walk", "choose", "close", "inspect", "lock"))


def _validate(step: dict) -> _Spec:
    require(isinstance(step, dict), "原子动作必须为字典")
    kind = step.get("kind")
    require(type(kind) is str and kind in _ACTIONS, "未知原子动作")
    spec = _ACTIONS[kind]
    required = {"kind", *spec.fields}
    allowed = required | {spec.optional} if spec.optional else required
    require(required <= step.keys() <= allowed, "动作字段缺失或多余")
    for key in step:
        if key == "xp_clicks":
            require(number(step[key], 1, 16), "经验购买次数须为 1 至 16 的整数")
            continue
        value = step[key]
        require(type(value) is str, f"{key} 必须为字符串")
        if key == "name":
            require(value in UNITS, "未知弈子")
        elif key in ("src", "dst", "pos"):
            require(value in POS, "未知格位")
        elif key in ("item", "result"):
            require(value in ITEMS, "未知装备")
    if kind == "sell":
        require(step["src"] in BENCH, "仅支持出售备战席弈子")
    if kind == "move":
        require(step["src"] != step["dst"], "不能原地移动")
    return spec


def to_command(step: dict) -> str:
    """Encode a validated policy step, or raise ValueError before queueing."""
    spec = _validate(step)
    if "result" in step:
        parts = ITEMS[step["result"]].get("components") or []
        require(step["item"] in parts, "指定装备不属于目标配方")
    fields = [spec.code, *(str(step[key]) for key in spec.fields)]
    if spec.optional and spec.optional in step:
        fields.append(step[spec.optional])
    return " ".join(fields)


def _parse(tokens):
    kind = _KINDS.get(tokens[0])
    require(kind is not None, "未知动作")
    spec = _ACTIONS[kind]
    args = tokens[1:]
    if kind == "level" and not args:
        args = ["1"]  # Legacy "f" buys exactly one XP package.
    count = len(spec.fields)
    require(count <= len(args) <= count + int(bool(spec.optional)), "动作参数数量不符")
    step = dict(zip(spec.fields, args), kind=kind)
    if len(args) > count:
        step[spec.optional] = args[-1]
    if kind == "level":
        step["xp_clicks"] = int(step["xp_clicks"])
    _validate(step)
    return step


def compile_command(raw, s, *, clear_destination=None, emit=None):
    """Resolve a command into a candidate; StandardPort.valid checks live readiness.

    Missing or malformed input returns None. No evaluation, guessing positions,
    or substitution of an unrelated name on the board or in the shop.
    """
    if not isinstance(raw, str) or not isinstance(s, dict):
        return None
    tokens = raw.split()
    if not tokens:
        return None
    try:
        if tokens[0] in _LEGACY_UI:
            if len(tokens) != 3:
                return None
            point = [int(tokens[1]), int(tokens[2])]
            if not (0 < point[0] < 2048 and 0 < point[1] < 1152):
                return None
            if tokens[0] == "walk" and not str(s.get("stage") or "").endswith("-4"):
                if clear_destination is None:
                    from .standard_port import clear_destination
                point = clear_destination(s, point)
                if not point:
                    return None
            return dict(kind=tokens[0], point=point)
        step = _parse(tokens)
    except ValueError:
        return None
    kind = step["kind"]
    if kind == "buy":
        shop = s.get("shop") or []
        if not isinstance(shop, (tuple, list)) or step["name"] not in shop[:5]:
            return None
        step["slot"] = shop.index(step["name"]) + 1
    elif kind == "move":
        step.setdefault("name", None)
    elif kind == "equip":
        holder = (s.get("roster") or {}).get(step["pos"]) or {}
        worn = holder.get("gear") or []
        loose = [v for v in worn if ITEMS.get(v, {}).get("category") == "散件"]
        requested = step.get("result")
        if len(loose) == 1 and ITEMS[step["item"]].get("category") == "散件":
            try:
                actual = tft.combine(loose[0], step["item"])["name"]
            except ValueError:
                return None
            if requested and requested != actual:
                if emit:
                    emit("wrong_recipe", wanted=requested, actual=actual)
                return None
            step["result"] = actual
        elif requested:
            return None
    return step


# Replay annotations only. They are never parsed as desktop input.
_REVIEW_INPUT = {
    "roll": "D",
    "buy": "商店左键",
    "sell": "指向后按 E",
    "walk": "右键",
    "level": "F",
    "move": "棋子移位",
    "equip": "使用物品",
    "lock": "设置锁定",
    "anvil": "打开容器",
    "refresh": "刷新候选",
    "choose": "选择奖励",
    "inspect": "查看详情",
    "scout": "切换视角",
    "close": "关闭界面",
}


def preview(step, snapshot, *, floor=0, reserved=0):
    """Predict only supported effects in a detached simulation, without mutating the ledger."""
    kind = step.get("kind")
    if kind not in _REVIEW_INPUT:
        raise ValueError("未知动作")
    if any(type(n) is not int or n < 0 for n in (floor, reserved)):
        raise ValueError("预算必须为非负整数")
    result = dict(
        kind=kind,
        gesture=_REVIEW_INPUT[kind],
        revision=snapshot.get("revision"),
        effect={},
        wait=[],
        simulated=True,
    )
    gold = snapshot.get("gold")
    if kind in ("buy", "level", "roll"):
        if type(gold) is not int:
            raise ValueError("金币未知")
        _validate(step)
        if kind == "buy":
            name = step["name"]
            shop = snapshot.get("shop") or []
            if name not in shop[:5]:
                raise ValueError("当前商店没有该棋子")
            cost = UNITS[name]["cost"]
            result["effect"].update(slot=shop.index(name) + 1, name=name)
            result["wait"] = ["成交", "新增位置或合星"]
        elif kind == "roll":
            cost = 0 if snapshot.get("verified_free") else snapshot.get("roll_price")
            if type(cost) is not int or cost < 0:
                raise ValueError("刷新费用未知")
            result["wait"] = ["刷新消耗", "新商店"]
        else:
            if step["xp_clicks"] != 1:
                raise ValueError("经验原子操作仅一次")
            cost = snapshot.get("xp_cost", 4)
            if type(cost) is not int or cost <= 0:
                raise ValueError("经验成本未知")
            result["wait"] = ["等级与经验"]
        if gold - cost - reserved < floor:
            raise ValueError("超过可用余额")
        result["effect"].update(cost=cost, gold_after=gold - cost)
    elif kind == "sell":
        _validate(step)
        held = (snapshot.get("roster") or {}).get(step["src"]) or {}
        if held.get("name") != step["name"] or not held.get("confirmed", True):
            raise ValueError("出售对象不一致")
        # Shop cost is not the sale value, especially for upgraded champions.
        result["effect"].update(src=step["src"], name=step["name"])
        result["wait"] = ["离场", "实际到账", "装备返还"]
    elif kind == "walk":
        point = step.get("point")
        if (
            not isinstance(point, (tuple, list))
            or len(point) != 2
            or any(type(n) is not int for n in point)
        ):
            raise ValueError("模拟目标不完整")
        result["effect"]["point"] = list(point)
        result["wait"] = ["位置变化", "奖励归属"]
    else:
        result["wait"] = ["本项实际结果"]
    return result
