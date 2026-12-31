"""Read-only S19 advice. Ranked reference compositions are priors, not trial win rates."""

from __future__ import annotations

from collections import Counter, defaultdict
from functools import lru_cache
from math import ceil
import re
import tft
from .engine import UNITS, ITEMS, BENCH, CELLS
from .gear_rotation import _fit

TRAITS = {row["name"]: row for row in tft.season("traits")}
BOARDS = tft.read("meta/boards.json")
COMPS = tft.read("meta/comps.json")
ROLES = {r["board_id"]: r for r in tft.read("meta/roles.json")["cards"]}
AUGMENTS = defaultdict(list)
for _a in tft.season("augments"):
    AUGMENTS[tft.norm(_a["name"])].append(_a)
RULE = tft.guide()["economy"]


def traits(roster):
    """Unique champion per trait, except star-summed traits. Count emblems once."""
    by_trait = defaultdict(dict)
    for cell, p in roster.items():
        if cell not in CELLS or p["name"] not in UNITS:
            continue
        name = p["name"]
        tags = set(UNITS[name]["traits"])
        for g in p.get("gear") or ():
            if g.endswith("纹章") and g[:-2] in TRAITS:
                tags.add(g[:-2])
        for t in sorted(tags):
            by_trait[t][name] = max(p["stars"], by_trait[t].get(name, 0))
    result = {}
    for t, pieces in by_trait.items():
        row = TRAITS[t]
        n = sum(pieces.values()) if "星级" in row["unit"] else len(pieces)
        thresholds = row["breakpoints"]
        active = max((x for x in thresholds if x <= n), default=0)
        nxt = min((x for x in thresholds if x > n), default=None)
        result[t] = dict(
            count=n,
            active=active,
            next=nxt,
            id=row["id"],
            unit=row["unit"],
            effect=next(
                (x["effect"] for x in row["levels"] if x["count"] == active),
                row["description"] if active else "",
            ),
        )
    return result


@lru_cache(1)
def _references():
    rows = []
    loadouts = defaultdict(Counter)
    for b in BOARDS["boards"]:
        items = {p["unit"]: p["items"] for p in b["positions"] if p["items"]}
        rows.append((b, frozenset(b["units"]), items, b["population"], "boards"))
    for c in COMPS["comps"]:
        rows.append((c, frozenset(c["units"]), c["items"], len(c["units"]), "comps"))
    for _, _, equipment, _, _ in rows:
        for name, items in equipment.items():
            loadouts[name].update(set(items))
    return rows, loadouts


@lru_cache(1)
def _path_index():
    boards, _ = _references()
    return tuple(
        (
            *row,
            {k: frozenset(v) for k, v in row[2].items()},
            frozenset(g for items in row[2].values() for g in items if g in ITEMS),
        )
        for row in boards
    )


def _paths(pieces, shop, level, gold, bag, unlocked, goal):
    field = {p["name"] for k, p in pieces.items() if k in CELLS}
    owned = {p["name"] for p in pieces.values()}
    upgraded = {p["name"] for p in pieces.values() if p["stars"] >= 2}
    equipped = {p["name"]: set(p["gear"]) for p in pieces.values() if p.get("gear")}
    held = set(shop) & UNITS.keys()
    available = held | owned | set(unlocked)
    wanted = set(goal.get("targets", ())) | set(goal.get("carries", ()))
    possible = {n for n in bag if bag[n]}
    for n, v in ITEMS.items():
        parts = v["components"]
        if parts and all(bag[q] >= parts.count(q) for q in parts):
            possible.add(n)
    ranked = []
    for row, names, gear, pop, source, wants, matching in _path_index():
        shared = names & owned
        requested = row["id"] in (goal.get("comp_id"), goal.get("board_id"))
        if not requested and not shared and not (names & held or names & wanted):
            continue
        missing = names - available
        locked = [n for n in missing if n in UNITS and UNITS[n].get("unlock")]
        affordable = {n for n in (held & names) - owned if UNITS[n]["cost"] <= gold}
        confirmed = sum(len(equipped[n] & wants[n]) for n in wants if n in equipped)
        builds = len(matching & possible)
        # Score coverage, transition cost and reachability. Ranking statistics
        # are shown separately and never blended across providers.
        score = (
            7 * len(names & field)
            + 3 * len(shared - field)
            + 3 * len(shared & upgraded)
            + 2 * len(affordable)
            + 3 * confirmed
            + min(4, builds)
            + 6 * len(names & wanted)
            - 1.25 * len(locked)
            - 0.8 * len(field - names)
            - 0.7 * abs(pop - max(5, level))
        )
        if goal.get("comp_id") == row["id"] or goal.get("board_id") == row["id"]:
            score += 40
        if source == "boards":
            score += 0.4
        ranked.append(
            (
                score,
                row,
                gear,
                pop,
                source,
                sorted(shared),
                sorted(affordable),
                sorted(locked),
            )
        )
    ranked.sort(key=lambda r: -r[0])
    paths = []
    for score, row, gear, pop, source, shared, can_buy, locked in ranked:
        if any(q["name"] == row["name"] for q in paths):
            continue
        role = ROLES.get(row["id"], {})
        path = dict(
            name=row["name"],
            id=row["id"],
            source="data/meta/" + source + ".json",
            level=pop,
            shared=shared,
            available_now=can_buy,
            needs_unlock=locked,
            units=list(row["units"]),
            carries=role.get("carries", row.get("carries", [])),
            items=gear,
            roles=role.get("roles", []),
            positions={
                u["unit"]: f"r{u['row']}c{u['column']}"
                for u in row.get("positions", [])
            },
            missing=sorted(set(row["units"]) - owned),
            transition=sorted(field - set(row["units"])),
            top4_pct=row.get("top4_pct"),
            win_pct=row.get("win_pct"),
            scope=row.get("scope", row.get("source")),
            sample_count=row.get("sample_count"),
            avg_place=row.get("avg_place"),
            score=round(score, 2),
        )
        paths.append(path)
        if len(paths) == 3:
            break
    return paths


def _gear(pieces, bag, paths):
    _, loadouts = _references()
    options = []
    for k, p in pieces.items():
        worn = p.get("gear")
        if (
            k not in CELLS
            or worn is None
            or any(g not in ITEMS for g in worn)
            or (len(worn) >= 3 and not any(ITEMS.get(g,{}).get("category")=="散件" for g in worn))
            or any("窃贼手套" in i for i in worn)
        ):
            continue
        name = p["name"]
        unit = UNITS[name]
        loose = [i for i in worn if ITEMS.get(i, {}).get("category") == "散件"]
        if len(loose) > 1:
            continue
        for item, row in ITEMS.items():
            if row["category"] not in ("可合成", "光明", "神器") or item.endswith(
                "纹章"
            ):
                continue
            if row["unique"] and item in worn:
                continue
            if bag[item] and len(worn)<3:
                use = [item]
            elif (
                row["category"] == "可合成"
                and len(row["components"]) == 2
                and (not loose or loose[0] in row["components"])
                and (need := Counter(row["components"]) - Counter(loose)) <= bag
            ):
                use = list(need.elements())
            else:
                continue
            base = item.removeprefix("光明版")
            freq = loadouts[name][base]
            fit = _fit(item, unit["role"])
            if unit["role"].endswith("坦克") and fit < 40 and freq == 0:
                continue
            support = [q["id"] for q in paths if base in q["items"].get(name, ())]
            if not (freq or fit or support):
                continue
            if unit["stats"]["mana"] == 0 and row["effects"].get("ManaPerAttack"):
                continue
            score = (
                fit / 10
                + min(freq, 6)
                + 3 * bool(support)
                + 2 * p["stars"]
                + unit["cost"]
            )
            options.append(
                dict(
                    dst=k,
                    name=name,
                    item=item,
                    use=use,
                    score=round(score, 1),
                    role=unit["role"],
                    references=support,
                    observations=freq,
                    recipe=row["components"],
                    effect=row["effect"],
                    id=row["id"],
                )
            )
    return sorted(options, key=lambda o: -o["score"])[:4]


def _combat_profile(pieces, already_chosen):
    """Infer potential beneficiaries from actual skills, roles and verified items."""
    team_crit = any(
        "技能暴击" in a["description"]
        for choice in already_chosen
        for a in AUGMENTS.get(
            tft.norm(choice.get("name", "") if isinstance(choice, dict) else choice), ()
        )
    )
    rows = []
    for cell, piece in pieces.items():
        if cell not in CELLS:
            continue
        unit = UNITS[piece["name"]]
        skill = unit["skill"]
        role = unit["role"]
        worn = piece.get("gear") or ()
        spell_damage = "伤害" in skill and bool(re.search("造成|伤害值|总伤害", skill))
        attack_dependent = role.endswith("射手") or bool(
            re.search(
                "每第.{0,3}次攻击|攻击会|攻击时|攻击造成|每次攻击|普通攻击|额外攻击速度",
                skill,
            )
        )
        speed = 0 if "无法攻击" in skill else (1 if attack_dependent else 0.2)
        # On-hit kits and tanks benefit less from enabling skill crit than casters.
        spell = (
            0
            if not spell_damage
            else (
                0.16
                if role.endswith("坦克")
                else 0.30
                if role.endswith("射手") or unit["stats"]["mana"] < 5
                else 1.0
                if role.endswith("术师")
                else 0.63
            )
        )
        crit_items = [
            i for i in worn if "技能暴击" in ITEMS.get(i, {}).get("effect", "")
        ]
        covered = team_crit or bool(crit_items) or "必定暴击" in skill
        weight = 0.8 + 0.15 * (piece["stars"] - 1) + 0.05 * min(3, len(worn))
        rows.append(
            dict(
                name=unit["name"],
                unit_id=unit["id"],
                role=role,
                stars=piece["stars"],
                speed=speed * weight,
                spell=spell * weight,
                covered=covered,
                crit_items=crit_items,
                gear_known=piece.get("gear") is not None,
                has_item=bool(worn),
                cost=unit["cost"],
                unlock=bool(unit["unlock"]),
            )
        )
    return rows


def _combat_score(desc, profile, expected_seconds=None):
    """Heuristic fit scores only. No implied combat outcomes or blanket item grants."""
    score = 0
    reasons = []
    evidence = {}
    matches = profile
    if "战士和刺客" in desc:
        matches = [r for r in matches if r["role"].endswith(("战士", "刺客"))]
    if "携带了1件装备" in desc:
        matches = [r for r in matches if r["has_item"]]
    if "可解锁弈子" in desc:
        matches = [r for r in matches if r["unlock"]]
    if re.search("你的[0-9]费弈子", desc):
        cost = int(re.search("你的([0-9])费弈子", desc)[1])
        matches = [r for r in matches if r["cost"] == cost]
    if not matches:
        return 0, reasons, evidence
    if "技能暴击" in desc:
        relevant = [r for r in matches if r["spell"] > 0]
        unlocked = [r for r in relevant if not r["covered"]]
        covered = [r for r in relevant if r["covered"]]
        effective = sum(r["spell"] for r in unlocked)
        # A second source increases crit damage, but cannot re-enable a spell twice.
        duplicate = sum(r["spell"] for r in covered) * (
            0.32 if "暴击伤害" in desc else 0
        )
        score += min(8, 1.76 * (effective + duplicate))
        evidence["skill_crit"] = [
            dict(
                name=r["name"],
                unit_id=r["unit_id"],
                benefit="已有技能暴击" if r["covered"] else "技能伤害可暴击",
                gear_known=r["gear_known"],
                crit_items=r["crit_items"],
            )
            for r in relevant
        ]
        impact = [r["name"] for r in unlocked if r["spell"] >= 0.45]
        if impact:
            reasons.append("可补技能暴击的主要输出有" + "、".join(impact))
        if covered:
            reasons.append(
                "、".join(r["name"] for r in covered)
                + "已有技能暴击，按额外暴击伤害折算"
            )
        if any(not r["gear_known"] for r in relevant):
            reasons.append("部分持装未知，需核实技能暴击覆盖")
    chance = re.search(r"(\d+(?:\.\d+)?)%暴击几率", desc)
    if chance and ("你的队伍" in desc or "所有友军" in desc):
        score += min(2, float(chance[1]) / 15)
        reasons.append("全队暴击几率增加" + chance[1] + "%")
    if ("攻击速度" in desc or "攻速" in desc) and not re.search(
        r"【[^】]+】的携带者|你的【[^】]+】提供", desc
    ):
        strength = sum(r["speed"] for r in matches)
        # Delayed growth is separate from the immediate stats of an augment.
        delay = re.search(r"战斗开始(\d+)秒后", desc)
        scale = 1
        if delay:
            threshold = int(delay[1])
            if expected_seconds is not None and expected_seconds <= threshold:
                scale = 0.58
                reasons.append(f"预计战斗不超过{threshold}秒，只计初始攻速")
            else:
                reasons.append(f"攻速提升的后半段需战斗持续超过{threshold}秒")
        score += min(7, 2.0 * strength) * scale
        attack = [r for r in matches if r["speed"] >= 0.65]
        if attack:
            reasons.append(
                "依赖普攻或攻速的弈子有" + "、".join(r["name"] for r in attack)
            )
        elif strength:
            reasons.append("当前以技能输出为主，攻速按次要收益计")
        evidence["attack_speed"] = [
            dict(name=r["name"], unit_id=r["unit_id"]) for r in attack
        ]
    return round(score, 2), reasons, evidence


def _augments(
    offers,
    pieces,
    counts,
    paths,
    level,
    gold,
    bag,
    mode,
    remaining=None,
    active_augments=(),
    expected_seconds=None,
):
    profile = _combat_profile(pieces, active_augments)
    field = [p for k, p in pieces.items() if k in CELLS]
    names = {p["name"] for p in field}
    units = [UNITS[n] for n in names]
    mage = sum(u["role"].startswith("魔法") and "坦克" not in u["role"] for u in units)
    tanks = sum("坦克" in u["role"] for u in units)
    paths_units = set(paths[0]["units"]) if paths else set()
    ranked = []
    for slot, offer in enumerate(offers, 1):
        raw = offer if isinstance(offer, dict) else {"name": str(offer or "?")}
        raw = {"name": "?", **raw}
        rows = AUGMENTS.get(tft.norm(raw["name"]), [])
        if raw.get("id"):
            rows = [r for r in rows if r["id"] == raw["id"]]
        if raw.get("tier"):
            rows = [r for r in rows if r["tier"] == raw["tier"]]
        if len(rows) > 1 and raw.get("description"):
            rows = [
                r
                for r in rows
                if tft.norm(raw["description"]) == tft.norm(r["description"])
            ]
        if len(rows) != 1:
            ranked.append(
                dict(
                    slot=slot,
                    name=raw["name"],
                    id=None,
                    score=None,
                    reasons=["资料未唯一命中，需读选项原文"],
                )
            )
            continue
        a = rows[0]
        desc = raw.get("description") or a["description"]
        tags = set(a["tags"])
        linked = set(re.findall(r"【([^】]+)】", desc))
        score = 1
        reasons = []
        for t in sorted(TRAITS):
            if not (t in linked or t + "纹章" in linked):
                continue
            n = counts.get(t, {}).get("count", 0)
            nxt = counts.get(t, {}).get("next")
            if n:
                close = nxt is not None and n + 1 == nxt and t + "纹章" in linked
                score += 8 if close else 4
                reasons.append(
                    f"{t}已有{n}，纹章可达{nxt}档" if close else f"{t}已有{n}"
                )
            elif "Trait" in tags:
                score -= 2
                reasons.append(f"当前未上阵{t}")
        for n in sorted(linked & UNITS.keys()):
            if n in names or n in paths_units:
                score += 2
                reasons.append(f"{n}已在场或匹配候选阵容")
        for item in sorted(linked & ITEMS.keys()):
            if item.endswith("纹章"):
                continue
            craft = next(
                (
                    i
                    for i, r in ITEMS.items()
                    if item in r["components"]
                    and (Counter(r["components"]) - Counter([item])) <= bag
                    and any(i in slots for p in paths for slots in p["items"].values())
                ),
                None,
            )
            if craft:
                score += 3
                reasons.append(f"现有散件可配{item}合{craft}")
            elif any(item in q for p in paths for q in p["items"].values()):
                score += 2
                reasons.append(f"候选出装需要{item}")
        if "Hero" in tags:
            for n in sorted(linked & names):
                current = next(p for p in field if p["name"] == n)
                if current["stars"] >= 2:
                    score += 4
                    reasons.append(f"{current['stars']}星{n}可直接受益")
                if "坦克" in UNITS[n]["role"] and "成为" in desc and tanks <= 1:
                    score -= 5
                    reasons.append(f"{n}转为输出后缺主坦")
        combat, combat_reasons, evidence = _combat_score(
            desc, profile, expected_seconds
        )
        score += combat
        reasons.extend(combat_reasons)
        if any(x in desc for x in ("法术加成", "法力回复", "施放技能")):
            score += min(6, 2 * mage)
            if mage:
                reasons.append(f"场上有{mage}名魔法输出")
        supplies = re.search(r"获得(\d+)件随机基础装备", desc)
        if supplies:
            quantity = int(supplies[1])
            score += min(3, quantity)
            reasons.append(f"提供{quantity}件随机散件，具体合成需等实际掉落")
        if "神器" in desc and (
            re.search("在.+件神器中选择", desc) or "获得1个【神器锻造器】" in desc
        ):
            score += 3
            reasons.append("可补一件神器，未见选项不假定具体效果")
        if "光明" in desc and "装备" in desc and "随机" in desc:
            open_unit = any(p.get("gear") == [] for p in field)
            score += 4 if open_unit else 1
            reasons.append(
                "有空装单位可接随机光明装" if open_unit else "先确认是否有可接装的弈子"
            )
        if "全能吸血" in desc:
            score += 3 + int("溢出" in desc)
            reasons.append("提供持续回复")
        if "训练假人" in desc:
            score += 4 if tanks < 2 else 1
            if "转移" in desc:
                score += 2
            reasons.append(f"现有{tanks}名坦克，假人补承伤")
        if (
            "Economic" in tags
            or "生成金币" in desc
            or re.search("获得[^。]{0,20}(金币|经验)", desc)
        ):
            score += 4 if level <= 6 and gold < 20 else (1 if level < 9 else -1)
            reasons.append(f"{level}级{gold}金，按剩余成长空间估计经济收益")
        if "Reroll" in tags and any(p["stars"] < 2 for p in field):
            score += 2
            reasons.append("在场仍有一星单位")
        loss = re.search(r"失去(\d+)金币", desc)
        if loss:
            score -= min(5, 1 + int(loss[1]) // 4)
            reasons.append("选择后将扣除" + loss[1] + "金")
        delay = re.search(r"(\d+)个?(?:玩家对战)?回合(?:来孵化|后)", desc)
        if delay and type(remaining) is int and int(delay[1]) >= remaining:
            score -= 8
            reasons.append("剩余回合不足以兑现延迟效果")
        if "Positioning.Pair" in tags and len(field) % 2:
            score -= 2
            reasons.append("奇数人口，配对无法覆盖全员")
        condition = mode == "trial" and ("玩家对战" in desc or "选秀" in desc)
        if condition:
            score -= 4
            reasons.append("试炼是否触发该条件未核，暂不预支收益")
        ranked.append(
            dict(
                slot=slot,
                name=a["name"],
                id=a["id"],
                tier=a["tier"],
                description=desc,
                database_text=a["description"],
                source="data/season/normalized/augments.json",
                combat_evidence=evidence,
                tags=a["tags"],
                score=round(score, 2),
                reasons=reasons or ["无明确适配项，按原文复核"],
            )
        )
    return sorted(
        ranked, key=lambda a: -(a["score"] if a["score"] is not None else -100)
    )


def advise(roster, shop, level, gold, items=None, offers=None, **kwargs):
    """Pure one-step advice from the current board, shopping budget and offered choices.

    Optional keys: reserve, targets, goal, xp, xp_needed, blocked_cells, unlocked,
    mode, protect, active_augments, remaining_rounds and expected_fight_seconds. Recommendations compete for a single action; call again on
    new receipts. Unknown gear is never treated as empty for placement.
    """
    from .game_policy import lineup

    if (
        isinstance(shop, str)
        or len(shop) != 5
        or type(level) is not int
        or not 1 <= level <= 10
    ):
        raise ValueError("需要五格商店和已核实的等级")
    goal = kwargs.get("goal") or {}
    if isinstance(goal, str):
        goal = {"comp_id": goal}
    targets = set(kwargs.get("targets", ())) | set(goal.get("targets", ()))
    reserve = kwargs.get("reserve", goal.get("floor", goal.get("reserve", 0)))
    if type(reserve) is not int or reserve < 0:
        raise ValueError("留金必须为非负整数")
    cash = max(0, gold - reserve) if type(gold) is int else 0
    unknown = [i for i, n in enumerate(shop, 1) if n not in UNITS and n != "-"]
    blocked = set(kwargs.get("blocked_cells", ()))
    pieces = {}
    warnings = []
    for k, p in roster.items():
        if k in blocked:
            continue
        if (
            k not in CELLS + BENCH
            or p.get("name") not in UNITS
            or p.get("stars") not in (1, 2, 3)
        ):
            warnings.append(f"{k}身份未核")
            blocked.add(k)
            continue
        pieces[k] = p
    bag = Counter(i for i in items or () if i in ITEMS)
    if any(i not in ITEMS for i in items or ()):
        warnings.append("背包有未知物品，先复核")
    counts = traits(pieces)
    known = (
        set(kwargs.get("unlocked", ()))
        | {p["name"] for p in pieces.values()}
        | set(shop)
    )
    paths = _paths(pieces, shop, level, cash, bag, known, {**goal, "targets": targets})
    field = {p["name"] for k, p in pieces.items() if k in CELLS}
    units = sum(UNITS[p["name"]]["slots"] for k, p in pieces.items() if k in CELLS)
    if units > level:
        warnings.append("人口矛盾")
    free = len(set(BENCH) - pieces.keys() - blocked)
    options = []
    for slot, n in enumerate(shop, 1):
        if n not in UNITS:
            continue
        card = UNITS[n]
        copies = sum(3 ** (p["stars"] - 1) for p in pieces.values() if p["name"] == n)
        immediate = copies % 3 == 2
        role = card["role"]
        links = [p["id"] for p in paths if n in p["units"]]
        score = 0
        reasons = []
        if immediate:
            score += 100
            reasons.append("补第三张升星")
        elif copies % 3 == 1:
            score += 15
            reasons.append("组成对子")
        elif copies >= 3 and n not in targets:
            score -= 28
            reasons.append("已有高星，优先补别处")
        if n in targets:
            score += 20
            reasons.append("符合指定目标")
        if n not in field:
            for t in card["traits"]:
                prior = counts.get(t, {})
                if prior.get("next") == prior.get("count", 0) + 1:
                    score += 12
                    reasons.append(f"上场可补{t}{prior['next']}档")
                elif prior.get("active", 0) > 1:
                    score += 4
                    reasons.append(f"已开{t}")
        if units < level and n not in field:
            score += 6
            reasons.append("可补空闲人口")
            if role.endswith("坦克") and not any(
                UNITS[x]["role"].endswith("坦克") for x in field
            ):
                score += 13
                reasons.append("前排缺坦克")
            if card["stats"]["range"] >= 3 and not any(
                UNITS[x]["stats"]["range"] >= 3 for x in field
            ):
                score += 9
                reasons.append("缺后排输出")
        if links:
            score += min(10, len(links) * 3)
            reasons.append(f"命中{len(links)}条候选棋盘")
        score += card["cost"] if reasons else 0
        cost = card["cost"]
        playable = (
            not warnings
            and free > 0
            and cost <= cash
            and score > 0
            and card["slots"] == 1
        )
        options.append(
            dict(
                slot=slot,
                name=n,
                cost=cost,
                score=score,
                stars_after=3 if copies == 8 else 2 if immediate else 1,
                affordable=cost <= cash,
                eligible=playable,
                reasons=reasons,
                source_id=card["id"],
                references=links,
                role=role,
                traits=card["traits"],
                skill=card["skill"],
            )
        )
    options.sort(key=lambda x: (-x["score"], x["cost"], x["slot"]))
    purchase = next((x for x in options if x["eligible"]), None)
    lineup_result = (
        lineup(
            dict(
                pieces=pieces,
                level=level,
                blocked_cells=blocked,
                targets=list(targets),
                unlocked=list(kwargs.get("unlocked", ())),
                protect=list(kwargs.get("protect", ())),
            )
        )
        if not warnings
        else {}
    )
    gear = _gear(pieces, bag, paths) if not warnings else []
    aug = _augments(
        offers or [],
        pieces,
        counts,
        paths,
        level,
        gold if type(gold) is int else 0,
        bag,
        kwargs.get("mode", "trial"),
        kwargs.get("remaining_rounds"),
        kwargs.get("active_augments", ()),
        kwargs.get("expected_fight_seconds"),
    )
    choice = (
        aug[0]
        if aug
        and all(x["score"] is not None for x in aug)
        and aug[0]["score"] > 0
        and (len(aug) == 1 or aug[0]["score"] > aug[1]["score"])
        else None
    )
    if unknown:
        warnings.append(f"未核商店格 {unknown}，刷新前复核")
    if gold is None:
        warnings.append("余额待核")
    economy = dict(
        gold=gold,
        reserve=reserve,
        available=cash,
        free_bench=free,
        field=units,
        level=level,
    )
    xp = kwargs.get("xp")
    need = kwargs.get("xp_needed")
    if type(xp) is int and type(need) is int and need > xp >= 0 and level < 10:
        cost = ceil((need - xp) / RULE["buy_xp_gain"]) * RULE["buy_xp_cost"]
        economy.update(level_cost=cost, can_level=cash >= cost)
    move = lineup_result.get("promotion")
    next_unit = None
    if economy.get("can_level") and units == level and not warnings:
        next_unit = lineup(
            dict(
                pieces=pieces,
                level=level + 1,
                blocked_cells=blocked,
                targets=list(targets),
                unlocked=list(kwargs.get("unlocked", ())),
            )
        )["promotion"]
    economy["after_level_promotion"] = next_unit
    if aug:
        priority = "augment" if choice else "review_offers"
        text = (
            f"选第{choice['slot']} {choice['name']}，{choice['reasons'][0]}"
            if choice
            else "强化选项同分、条件不明或资料不全，复核描述"
        )
    elif purchase and purchase["score"] >= 100:
        priority = "buy"
        text = f"买第{purchase['slot']} {purchase['name']}升星"
    elif move:
        priority = "lineup"
        text = f"{move['name']}从{move['src']}上{move['dst']}"
    elif next_unit and (not purchase or purchase["score"] < 18):
        priority = "level"
        text = f"用{economy['level_cost']}金升级，再上{next_unit['name']}"
    elif purchase:
        priority = "buy"
        text = f"买第{purchase['slot']} {purchase['name']}，{purchase['reasons'][0]}"
    elif gear:
        priority = "equip"
        text = f"{gear[0]['name']}可用{gear[0]['item']}"
    else:
        priority = "hold"
        text = "暂留现金，等新信息"
    return dict(
        summary=text,
        priority=priority,
        buy=purchase,
        buys=options,
        lineup=lineup_result,
        gear=gear,
        augments=aug,
        choice=choice,
        paths=paths,
        traits=counts,
        economy=economy,
        warnings=warnings,
        evidence=dict(
            set=BOARDS["set"],
            patch=BOARDS["patch"],
            champions="data/season/normalized/champions.json",
            traits="data/season/normalized/traits.json",
            items="data/season/normalized/items.json",
            augments="data/season/normalized/augments.json",
            meta=[
                "data/meta/boards.json",
                "data/meta/comps.json",
                "data/meta/roles.json",
            ],
            note="路径分只衡量适配，排位资料未换算成试炼胜率",
        ),
    )
