"""S19 strategic fit of *selected* augment effects, independent of guide counts.

The values below are bounded ranking heuristics, never win rates. They neither
grant unobserved emblems/items nor mutate the current board or the budget.
"""

from __future__ import annotations

from collections import Counter
from functools import lru_cache
import re
import tft

from .engine import UNITS


_ROWS = tft.season("augments")
_TRAITS = {t["name"] for t in tft.season("traits")}
_BY_ID = {a["id"]: a for a in _ROWS}
_COUNTS = Counter(a["name"] for a in _ROWS)
_BY_NAME = {a["name"]: a["id"] for a in _ROWS if _COUNTS[a["name"]] == 1}


def _active(s):
    raw = s.get("active_augments") or s.get("augments") or ()
    if isinstance(raw, (dict, str)):
        raw = (raw,)
    ids = set()
    for val in raw:
        if isinstance(val, dict):
            val = val.get("id") or val.get("name")
        if not isinstance(val, str):
            continue
        key = val.strip()
        uid = _BY_NAME.get(key, key)
        if uid in _BY_ID:
            ids.add(uid)
    return tuple(sorted(ids))


@lru_cache(maxsize=512)
def _mechanics(uid):
    row = _BY_ID[uid]
    text = row["description"]
    names = re.findall(r"【([^】]+)】", text)
    tags = tuple(
        dict.fromkeys(
            t for name in names if (t := name.removesuffix("纹章")) in _TRAITS
        )
    )
    hero = (
        next((n for n in names if n in UNITS), None) if "Hero" in row["tags"] else None
    )
    threshold = re.search(r"【\(([1-9])\)([^】]+)】", text)
    need = int(threshold[1]) if threshold and threshold[2] in tags else 0
    return row["name"], row["tier"], tags, hero, need


def _score(uid, core, army, counts, style, high, pressure, linked):
    name, tier, tags, hero, need = _mechanics(uid)
    text = _BY_ID[uid]["description"]
    prismatic = tier == "棱彩"
    chase = str(style).endswith("追三")
    fast = style in ("速8", "速9")
    if hero and hero in army:
        return (13 if chase else 8), f"{hero}技能或定位改变，重算主力和出装"
    for trait in tags:
        if trait not in core:
            continue
        n = counts[trait]
        if "棱彩任务" in text:
            deficit = max(0, need - n)
            if deficit:
                return max(
                    3, 14 - 4 * deficit
                ), f"{trait}任务需{need}，该阵容原生{n}，缺口待核"
            return (16 if n >= 5 else 12), f"围绕{trait}任务调整，另核实际进度"
        if f"【{trait}纹章】" in text:
            return (13 if prismatic else 8), f"{trait}纹章可改变补位，需确认实际持有人"
        if "Trait" in _BY_ID[uid]["tags"]:
            return (11 if prismatic else 8), f"围绕{trait}兑现专属效果"
    if name == "盗宗逆徒":
        if not chase and high >= 2:
            return 14, "禁止追三，用复制器补高费核心两星"
        return 0, ""
    if name in (
        "升级咯！",
        "上进心",
        "生日礼物",
        "大买特买",
        "8级D干的传说",
        "后期收益",
        "顶尖构筑",
        "清晰头脑",
        "纷乱头脑",
        "耐心学习",
        "新纪元",
    ):
        if fast:
            value = 12 if prismatic else 7
            if name == "8级D干的传说" and style == "速8":
                value = 10
            return (
                min(value, 5) if pressure else value
            ), "升级收益支持提速，先检查当回合能否稳血"
    if chase and name in ("值得等待", "值得等待 II"):
        cost = 1 if name == "值得等待" else 2
        if any(UNITS[n]["cost"] == cost for n in army):
            return 6, f"先核实每回合获得的{cost}费弈子，匹配后再考虑追三"
        return 0, ""
    if (
        name
        in (
            "贸易中心",
            "棱彩门票",
            "DD街区",
            "DD街区+",
            "D个痛快！",
            "数星星",
            "等待得值",
            "好事成双",
            "克隆",
        )
        and chase
    ):
        return (12 if prismatic else 6), "追三或对子收益提高，优先核实追牌对象"
    if (
        name in ("对冲基金", "投资策略 II", "投资+", "投资++", "摇钱树", "奢侈品订购")
        and fast
        and high >= 2
    ):
        return (2 if pressure else 7), "经济可支撑高费路线，濒危时先止血"
    if name in ("纵深", "纵深 II", "纵深 III"):
        depth = max(counts.values(), default=0)
        if depth >= 4:
            return min(
                11 if prismatic else 7, 2 * depth - 3
            ), "相同羁绊数量越多，属性收益越高"
    if name == "诅咒冠冕" and len(army) >= 9:
        return (3 if pressure else 8), "额外人口可提前铺场，双倍掉血要求尽快稳住"
    if name in ("更要命的帽子", "法杖溢流", "更要命的战刃", "大剑溢流"):
        target = "物理" if name in ("更要命的战刃", "大剑溢流") else "魔法"
        if (
            sum(
                UNITS[n]["role"].startswith(target) and "坦克" not in UNITS[n]["role"]
                for n in army
            )
            >= 2
        ):
            return 6, f"至少两名{target}输出可用该类装备"
    if name in ("珠光莲花", "珠光莲花 II", "源计划上行链路"):
        mages = sum("术师" in UNITS[n]["role"] for n in army)
        if mages >= 2:
            return min(mages + int(prismatic), 5), (
                "分散持装发挥回蓝收益"
                if name == "源计划上行链路"
                else "技能暴击覆盖多名术师，调整合装"
            )
    if linked and prismatic:
        return 1, "攻略有关联，未发现改变玩法的明确条件"
    return 0, ""


def impact(s, *, linked, traits, units, style):
    """Additional strategic points for the route. Cached callers need active
    augment IDs, health and the route data. Offers do not imply ownership."""
    active = _active(s)
    scores = []
    conflicts = []
    if active:
        core = set(traits or ())
        army = {n for n in units or () if n in UNITS}
        links = set(linked or ())
        counts = Counter(t for n in army for t in UNITS[n]["traits"])
        high = sum(UNITS[n]["cost"] >= 4 for n in army)
        hp = s.get("health")
        urgent = type(hp) is int and hp <= 25
        for uid in active:
            name, tier, *_ = _mechanics(uid)
            if name == "盗宗逆徒" and str(style).endswith("追三"):
                conflicts.append("盗宗逆徒禁止将弈子升至三星，停止按追三规划")
                continue
            value, description = _score(
                uid,
                core,
                army,
                counts,
                style,
                high,
                urgent,
                uid in links or name in links,
            )
            if value:
                scores.append((value, f"{tier}·{name}，{description}"))
    scores.sort(reverse=True)
    return dict(
        bonus=0 if conflicts else min(16, sum(v for v, _ in scores)),
        reasons=conflicts or [msg for _, msg in scores],
        conflicts=conflicts,
    )
