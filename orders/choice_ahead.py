"""S19 battle-time ranking and offer-time lookup. No input, capture or disk writes."""

from __future__ import annotations

from collections import Counter
import re
import tft
from .engine import BENCH, CELLS, ITEMS, UNITS
from .gear_rotation import _base, _fit, _rank, CAST, TANK
from .match_advice import AUGMENTS, _augments, _paths, _references, traits

# Thresholds are internal preference points, not probabilities.
STRONG, WEAK = 76, 50
# Optional context only. The Desktop sample has no confirmed CN population.
GRADE_SOURCE = "https://metabot.gg/en/TFT/19/augments"
GRADE_S19 = {
    "男爵幻域": "A",
    "灵魂唤醒": "A",
    "金蛋": "A",
    "珠光莲花 II": "B",
    "光明圣物": "B",
    "值得等待 II": "B",
}

TRAIT_NAMES = {t["name"] for t in tft.season("traits")}
A_NAMES = tuple(group[0]["name"] for group in AUGMENTS.values())
BASIC = {g for g, r in ITEMS.items() if r["category"] == "散件"}
RECIPES = {
    g: tuple(r["components"])
    for g, r in ITEMS.items()
    if r["category"] == "可合成" and len(r["components"]) == 2
}
REGULAR = {g for g in RECIPES if not g.endswith(("纹章", "冠冕"))}
# Artifact affinities describe effects, never particular champions or lineups.
ART = {
    role: set(names.split())
    for role, names in {
        "坦克": "黎明圣盾 黄昏圣盾 死亡蔑视 大亨之铠 顽强不屈 虚空护手 碎舰者",
        "术师": "枯萎珠宝 黎明核心 卢登的激荡 魔蕴 视界专注 巫妖之祸",
        "射手": "鱼骨头 纳沃利烁刃 疾射火炮 斯塔缇克电刃 智慧末刃 金币收集者",
        "战士": "死亡蔑视 恶火小斧 三相之力 连指手套 巨型九头蛇 探索者的护臂",
        "刺客": "中娅悖论 连指手套",
    }.items()
}
INDEX = {
    kind: {tft.norm(n): n for n in seq}
    for kind, seq in [("augment", A_NAMES), ("item", ITEMS)]
}


def _clean(state):
    pieces = {}
    warnings = []
    seen = {}
    for pos, p in (state.get("roster") or {}).items():
        if (
            pos not in CELLS + BENCH
            or not isinstance(p, dict)
            or p.get("confirmed", True) is not True
            or not isinstance(p.get("name"), str)
            or p.get("name") not in UNITS
            or type(p.get("stars")) is not int
            or not 1 <= p["stars"] <= 3
        ):
            warnings.append(f"{pos} 弈子身份或星级不明")
            continue
        gs = p.get("gear")
        if (
            not isinstance(gs, (list, tuple))
            or len(gs) > 3
            or any(not isinstance(g, str) or g not in ITEMS for g in gs)
        ):
            gs = None
            warnings.append(f"{pos} 装备未核清")
        pieces[pos] = dict(
            name=p["name"], stars=p["stars"], gear=None if gs is None else list(gs)
        )
        uid = p.get("unit_id")
        if type(uid) is int or (isinstance(uid, str) and uid.strip() not in ("", "?")):
            if uid in seen:
                # A stale position and a new position cannot both own this gear.
                warnings.append(f"{seen[uid]}、{pos} 弈子身份重复，持装待核实")
                for cell in (seen[uid], pos):
                    pieces[cell].update(unit_id=None, gear=None)
            else:
                seen[uid] = pos
                pieces[pos]["unit_id"] = uid
    raw = state.get("items")
    if not isinstance(raw, (list, tuple)):
        raw = ()
        warnings.append("托盘有未知物品")
    bag = Counter(g for g in raw if isinstance(g, str) and g in ITEMS)
    if sum(bag.values()) != len(raw):
        warnings.append("托盘有未知物品")
    return pieces, bag, warnings


def _primary_positions(pieces, goals):
    """Select a single field copy per name, independently of roster insertion order."""

    def preference(pos):
        p = pieces[pos]
        wanted = goals.get(p["name"])
        matched = Counter(p["gear"] or ()) & Counter(
            wanted if isinstance(wanted, (list, tuple)) else ()
        )
        uid = p.get("unit_id")
        return (-p["stars"], -sum(matched.values()), uid is None, repr(uid), pos)

    primary = {}
    for pos in sorted((k for k in pieces if k in CELLS), key=preference):
        primary.setdefault(pieces[pos]["name"], pos)
    return primary


def _score_item(g, p, pos, row, counts, loads, worn_all):
    name, role = row["name"], row["role"]
    unit = UNITS[name]
    base = _base(g)
    gear = p["gear"]
    if (
        gear is None
        or (
            len(gear) >= 3
            and not any(part in BASIC and part in RECIPES.get(g, ()) for part in gear)
        )
        or any("窃贼手套" in k or _base(k) == base for k in gear)
    ):
        return None
    if base in CAST and unit["stats"]["mana"] == 0:
        return None
    if base == "窃贼手套" and gear:
        return None
    fit = _fit(g, role)
    reason = f"{row['stars']}星{name}，{role}"
    if base == "窃贼手套":
        fit = 31
    if g.endswith("纹章"):
        tag = g[:-2]
        if tag in unit["traits"]:
            return None
        tr = counts.get(tag, {})
        close = tr.get("next") == tr.get("count", 0) + 1
        fit = 53 if close else 12
        reason += f"，{tag}可升档" if close else "，暂不升档"
    if ITEMS[g]["category"] == "神器":
        if g == "禁忌雕像" and "护盾" in unit["skill"]:
            fit = 45
        elif g in ART.get(role[2:], ()):
            fit = 41
        elif g == "中娅悖论" and not role.endswith("坦克"):
            fit = 32
        if g == "视界专注" and not re.search("晕眩|击飞|眩晕", unit["skill"]):
            return None
    freq = loads[name][base]
    if not fit and not freq:
        return None
    score = fit + min(row["strength"] * 0.52, 31) + min(10, 2 * freq) + 8
    if freq:
        reason += "，有同弈子出装参考"
    if (
        role.endswith("坦克")
        and base in TANK
        and not any(_base(x) in TANK for x in gear)
    ):
        score += 5
        reason += "，补首件坦装"
    if base in CAST and not any(_base(x) in CAST for x in gear):
        score += 6
    if base in {"日炎斗篷", "红霸符", "莫雷洛秘典"}:
        score += -17 if worn_all & {"日炎斗篷", "红霸符", "莫雷洛秘典"} else 6
    if base in {"最后的轻语", "薄暮法袍"} and worn_all & {"最后的轻语", "薄暮法袍"}:
        score -= 12
    if base in {"离子火花", "虚空之杖"} and worn_all & {"离子火花", "虚空之杖"}:
        score -= 12
    if g.startswith("光明版"):
        score += 9
    return dict(
        name=g,
        target=name,
        pos=pos,
        role=role,
        score=round(min(100, score), 1),
        reason=reason,
    )


def _gear(pieces, bag, counts, warnings, route, urgent):
    rows = _rank({"pieces": pieces})
    field = [pos for pos in CELLS if pos in pieces]
    _, loads = _references()
    worn_all = {_base(g) for pos in field for g in pieces[pos]["gear"] or ()}
    table = {}
    combos = []
    components = {g: [] for g in BASIC}
    for g, entry in ITEMS.items():
        if entry["category"] not in (
            "可合成",
            "非合成纹章",
            "光明",
            "神器",
        ) or g.endswith("冠冕"):
            continue
        choices = []
        for pos in field:
            p = pieces[pos]
            opt = _score_item(g, p, pos, rows[pos], counts, loads, worn_all)
            if not opt:
                continue
            if route["crit"] and _base(g) in {"珠光护手", "无尽之刃"}:
                opt["score"] -= 24
                opt["reason"] += "，全队已有技能暴击，降低重复投入优先级"
            if p["name"] in route["targets"]:
                opt["score"] += 5
                opt["reason"] += "，已确认强化受益弈子"
            if len(p["gear"]) < 3:
                choices.append(opt)
            if g not in REGULAR or g == "窃贼手套":
                continue
            worn = [k for k in p["gear"] if k in BASIC]
            need = list(RECIPES[g])
            if worn:
                if len(worn) > 1 or worn[0] not in need:
                    continue
                need.remove(worn[0])
            if len(p["gear"]) - len(worn) >= 3:
                continue
            if all(bag[k] >= need.count(k) for k in need):
                combos.append(dict(opt, use=need, recipe=list(RECIPES[g])))
            for part in set(need):
                rest = list(need)
                rest.remove(part)
                if all(bag[k] >= rest.count(k) for k in rest):
                    components[part].append(opt)
        if choices:
            table[g] = max(choices, key=lambda o: o["score"])
        else:
            table[g] = dict(
                name=g,
                score=25,
                target=None,
                pos=None,
                reason="暂缺合适持有人或可用装备格",
                review=entry["category"] == "神器",
            )
    for g, options in components.items():
        if options:
            best = max(options, key=lambda o: o["score"])
            table[g] = dict(
                name=g,
                target=best["target"],
                pos=best["pos"],
                makes=best["name"],
                score=round(best["score"] * 0.92, 1),
                reason=f"可配现有散件合{best['name']}给{best['target']}",
            )
        else:
            table[g] = dict(
                name=g,
                target=None,
                pos=None,
                score=40,
                reason="缺少已确认的配对散件，暂留",
            )
    crafts = []
    used = set()
    remaining = bag.copy()
    for c in sorted(combos, key=lambda o: (-o["score"], o["name"], o["pos"])):
        if (
            warnings
            or c["score"] < (45 if urgent else 65)
            or c["pos"] in used
            or not Counter(c["use"]) <= remaining
        ):
            continue
        remaining.subtract(c["use"])
        used.add(c["pos"])
        crafts.append(c)
    holds = []
    for g in sorted(BASIC):
        if remaining[g] > 0:
            candidates = [
                table[k] for k in REGULAR if g in RECIPES[k] and table[k]["target"]
            ]
            best = max(candidates, key=lambda o: (o["score"], o["name"]), default=None)
            reason = "待复核托盘或持装" if warnings else "保留特殊散件或等待合适持有人"
            if best and not warnings:
                pair = list(RECIPES[best["name"]])
                pair.remove(g)
                reason = f"保留给{best['target']}，可配{pair[0]}合{best['name']}"
            holds.append(dict(name=g, count=remaining[g], reason=reason))
    return table, crafts, holds, combos


def _reforge(pieces, bag, table, warnings, health, mode):
    def hold(reason):
        return dict(action="hold", reason=reason)

    if warnings:
        return hold("装备或托盘不明，先核清整套装备")
    if not bag["装备重铸器"]:
        return hold("未见装备重铸器，拆卸器不能代替重铸器")
    if health is None or health <= (1 if mode == "trial" else 20):
        return hold("余命未知或偏低，不赌随机重铸")
    if sum(bag.values()) >= 10:
        return hold("先腾出回收空间")
    for pos in sorted(pieces):
        p = pieces[pos]
        gs = p["gear"]
        if len(gs) != 1 or gs[0] not in REGULAR or gs[0] == "窃贼手套":
            continue
        g = gs[0]
        if _fit(g, UNITS[p["name"]]["role"]) or table[g]["target"]:
            continue
        return dict(
            action="review",
            src=pos,
            target=p["name"],
            item=g,
            reason=f"{p['name']}单持{g}且未见适配接手人，备战再核对。重铸将随机改变整套装备",
        )
    return hold("优先保留有效装备或拆卸转给适配弈子，避免整套随机变化")


def _hexes(pieces, counts, bag, paths, state, level, gold, health):
    mode = state["mode"]
    stage = re.fullmatch(r"([1-3])-(10|[1-9])", str(state.get("stage", "")))
    left = (
        30 - (int(stage[1]) - 1) * 10 - int(stage[2]) + 1
        if mode == "trial" and stage
        else None
    )
    xp = state.get("xp")
    limit = tft.tab()["xp_to_next"].get(str(level)) if mode == "normal" else None
    gap = limit - xp if limit and type(xp) is int and 0 <= xp < limit else None
    raw = _augments(
        A_NAMES,
        pieces,
        counts,
        paths,
        level,
        gold,
        bag,
        mode,
        remaining=left,
        active_augments=state.get("augments") or (),
        expected_seconds=state.get("fight_seconds"),
    )
    table = {}
    danger = health is not None and health <= (1 if mode == "trial" else 20)
    for r in raw:
        name = r["name"]
        if r["score"] is None:
            table[name] = dict(
                name=name, score=None, reason="同名强化有多份效果，须核对原文"
            )
            continue
        desc = r["description"]
        tags = r["tags"]
        notes = list(r["reasons"])
        points = round(39 + 6 * r["score"])
        review = False
        if re.search("你的队伍获得|所有友军获得", desc) and not re.search(
            "如果|条件|每有|玩家对战", desc
        ):
            points += 13
            if re.search("护甲|魔法抗性|全能吸血|减伤", desc):
                points += 18 if danger else 10
            notes.insert(0, "全队战斗增益")
        if re.search("在.+件神器中选择|成装锻造器|光明装备中选择", desc):
            points += 15
        direct_xp = re.search(r"(?:^|立刻)获得(\d+)经验", desc)
        if direct_xp and gap and int(direct_xp[1]) >= gap:
            points += 8
            notes.insert(0, f"普通模式还差{gap}经验可升级")
        if "Economic" in tags and (danger or (left is not None and left <= 3)):
            points -= 19
            notes.insert(0, "剩余成长空间有限，优先保战力")
        if mode == "trial" and re.search("玩家对战|玩家战斗|选秀|输掉战斗|连败", desc):
            points = min(42, points)
            notes.insert(0, "试炼不预支玩家对战、连败或选秀收益")
        if "Trait" in tags:
            links = {n.removesuffix("纹章") for n in re.findall(r"【([^】]+)】", desc)}
            relevant = [counts.get(t, {}) for t in links if t in TRAIT_NAMES]
            if relevant and not any(
                q.get("active")
                or (q.get("next") == q.get("count", 0) + 1 and "纹章" in desc)
                for q in relevant
            ):
                points = min(points, 48)
                notes.insert(0, "对应羁绊尚未激活，需先确认能否补齐")
        if re.search("【金铲铲】和【金锅锅】系装备", desc) and not any(
            g.endswith(("纹章", "冠冕"))
            for p in pieces.values()
            for g in p.get("gear") or ()
        ):
            points = min(points, 48)
            notes.insert(0, "当前无对应装备享受加成")
        if "Trait" in tags and any("当前未上阵" in t for t in notes):
            points = min(45, points)
            notes.insert(0, "当前羁绊不匹配")
        if "Hero" in tags and not any(
            p["name"] in desc for k, p in pieces.items() if k in CELLS
        ):
            points = min(46, points)
        if re.search(
            "失去你棋盘|失去所有弈子|将.+弈子.+变形|重新随机化|双倍玩家伤害|2倍的玩家伤害",
            desc,
        ):
            review = True
            points = min(15, points)
            notes.insert(0, "会重置阵容或放大失败损失，禁止自动选择")
        if name == "男爵幻域" and (state.get("fight_seconds") or 0) > 8:
            points += 5
            notes.insert(0, "预计战斗超过8秒，延迟增幅可启动")
        if name == "棱彩门票" and any(p["stars"] == 1 for p in pieces.values()):
            points += 7
            notes.insert(0, "有待升星目标，按刷新收益评估，不预支随机次数")
        if "NoLowHealth" in tags and (health is None or danger):
            review = True
            points = min(points, 20)
        if not review and name in (state.get("guide_augments") or ()):
            points += 11
            notes.insert(0, "已定阵容攻略推荐")
        table[name] = dict(
            name=name,
            score=max(0, min(100, points)),
            reason="，".join(notes[:2]),
            review=review,
            tier=r["tier"],
            route=ROUTE_EFFECTS.get(name, {}),
            external_grade=GRADE_S19.get(name),
            grade_source=GRADE_SOURCE if name in GRADE_S19 else None,
            id=r["id"],
        )
    return table


def _best(values):
    valid = [x for x in values if x["score"] is not None and not x.get("review")]
    return sorted(valid, key=lambda x: (-x["score"], x["name"]))[:10]


def _shortlist(items):
    # Keep both defensive and offensive alternatives when both roles have slots.
    pool = sorted(
        (items[g] for g in REGULAR if items[g]["target"]),
        key=lambda x: (-x["score"], x["name"]),
    )
    front = [x for x in pool if x["role"].endswith("坦克")]
    damage = [x for x in pool if not x["role"].endswith("坦克")]
    selected = front[:4] + damage[:4]
    selected.extend([x for x in pool if x not in selected][: 10 - len(selected)])
    return sorted(selected, key=lambda x: (-x["score"], x["name"]))


def _route_effect(row):
    """Static directions derived from the local S19 augment text, not observed rates."""
    desc = row["description"]
    effect = dict(level="", reroll="", traits=[], items=[], priority="常规")
    if row["tier"] == "棱彩":
        effect["priority"] = "优先复核路线"
    if "每回合开始时" in desc and re.search("复制体|副本", desc):
        m = re.search(r"([1-5])费", desc)
        effect["copy_cost"] = int(m[1]) if m else None
        effect["reroll"] = (
            "保留免费复制的目标牌，先算已持张数，升星前不重复花钱追同名牌"
        )
        effect["level"] = "把省下的刷新费留给人口或前排"
    elif "商店刷新" in desc and re.search("免费|每回合", desc):
        effect["reroll"] = "先用本轮免费刷新补已有对子，命中或现金触底即停"
    if "购买经验" in desc or re.search("到达[89]级", desc):
        effect["level"] = "加快升人口，保留新人口上场牌及其买入费"
    if "最大利息" in desc:
        effect["level"] = "先确认新利息上限，场面稳定时存钱再升级"
    if "玩家对战" in desc or "选秀" in desc:
        effect["pvp_condition"] = True
    if "Trait" in row["tags"]:
        for phrase in re.findall("【([^】]+)】", desc):
            trait = phrase.removesuffix("纹章")
            if trait in TRAIT_NAMES and trait not in effect["traits"]:
                effect["traits"].append(trait)
    if "技能暴击" in desc and "你的队伍" in desc:
        effect["crit"] = True
        effect["items"].append(
            "全队已有技能暴击，法爆与无尽仅计额外属性，优先启动、穿透或前排"
        )
    if "备战席上的装备会随机变化" in desc:
        effect["random_items"] = True
        effect["items"].append("回合交替前锁定能用的装备，不再预支下轮同名散件")
    if "坦克" in desc and "装备" in desc:
        effect["items"].append("先核实实际坦装，再补主坦缺口")
    if "全能吸血" in desc:
        effect["items"].append("已有回复，优先补独立增伤或防御")
    if "Hero" in row["tags"]:
        effect["targets"] = [n for n in re.findall("【([^】]+)】", desc) if n in UNITS][
            :1
        ]
    return effect


ROUTE_EFFECTS = {
    g[0]["name"]: _route_effect(g[0]) for g in AUGMENTS.values() if len(g) == 1
}


def _route(state, pieces, counts):
    raw = state.get("active_augments") or state.get("augments") or []
    if isinstance(raw, (str, dict)):
        raw = [raw]
    plan = dict(
        direction="",
        level=[],
        reroll=[],
        traits=[],
        items=[],
        active=[],
        unknown=[],
        targets=[],
        crit=False,
        random_items=False,
    )
    for entry in raw:
        label = entry.get("name") if isinstance(entry, dict) else entry
        name = INDEX["augment"].get(tft.norm(label))
        effect = ROUTE_EFFECTS.get(name)
        if not effect:
            plan["unknown"].append(str(label))
            continue
        if name in plan["active"]:
            continue
        plan["active"].append(name)
        if effect.get("pvp_condition") and state["mode"] == "trial":
            plan["items"].append(f"{name}涉及玩家对战，先核实是否触发")
            continue
        for field in ("level", "reroll"):
            if effect[field]:
                plan[field].append(effect[field])
        for field in ("traits", "items", "targets"):
            for value in effect.get(field, []):
                if value not in plan[field]:
                    plan[field].append(value)
        for field in ("crit", "random_items"):
            plan[field] |= effect.get(field, False)
        if "copy_cost" in effect:
            target = (
                entry.get("target", entry.get("unit"))
                if isinstance(entry, dict)
                else None
            )
            if target in UNITS and UNITS[target]["cost"] == effect["copy_cost"]:
                copies = sum(
                    3 ** (p["stars"] - 1)
                    for p in pieces.values()
                    if p["name"] == target
                )
                plan["targets"].append(target)
                plan["reroll"].append(
                    f"{target}已持约{copies}张，"
                    + (
                        "已到三星，不再付费追牌"
                        if copies >= 9
                        else f"距三星还差{9 - copies}张"
                    )
                )
            else:
                plan["reroll"].append("随机复制目标待实物确认，不能按费用猜人")
    weak = state["mode"] == "normal" and (
        isinstance(state.get("rank"), int)
        and state["rank"] >= 7
        or isinstance(state.get("health"), int)
        and state["health"] <= 35
    )
    if weak:
        plan["level"].insert(0, "先补即战力，升级当轮能上人再花钱")
    plan["target_level"] = None
    plan["roll_level"] = None
    plan["lineup_candidates"] = []
    level = state.get("level")
    if type(level) is int and state["mode"] == "normal" and not weak:
        if any("加快升人口" in v for v in plan["level"]):
            plan["target_level"] = max(level, 8 if level < 8 else 9)
        if any("免费刷新" in v for v in plan["reroll"]):
            pairs = Counter(p["name"] for p in pieces.values() if p["stars"] == 1)
            target = next(
                (
                    n
                    for n in sorted(pairs, key=lambda n: -UNITS[n]["cost"])
                    if pairs[n] >= 2
                ),
                None,
            )
            if target:
                plan["roll_level"] = max(
                    level, {1: 4, 2: 6, 3: 7, 4: 8, 5: 9, 7: 9}[UNITS[target]["cost"]]
                )
                plan["reroll"].append(
                    f"已有{target}对子，参考{plan['roll_level']}级费用档，先查当局商店概率"
                )
    directions = []
    for t in plan["traits"]:
        n = counts.get(t, {}).get("count", 0)
        nxt = counts.get(t, {}).get("next")
        field = {p["name"] for k, p in pieces.items() if k in CELLS}
        visible = {p["name"] for k, p in pieces.items() if k in BENCH} | {
            k for k in (state.get("shop") or []) if isinstance(k, str)
        }
        if nxt:
            for name in sorted((visible & UNITS.keys()) - field):
                if t in UNITS[name]["traits"] and name not in plan["lineup_candidates"]:
                    plan["lineup_candidates"].append(name)
        directions.append(
            f"{t}已确认{n}" + (f"，距{nxt}档差{nxt - n}" if nxt else "，核对场上纹章")
        )
    directions.extend(
        parts[0] for parts in (plan["reroll"], plan["level"], plan["items"]) if parts
    )
    if plan["targets"]:
        directions.insert(0, "围绕" + "、".join(plan["targets"]) + "核对职业与持装")
    plan["direction"] = (
        "。".join(directions) or "按实际来牌和装备过渡，未确认的强化不计收益"
    )
    return plan


def _pressure(state, bag, route):
    n = sum(bag[g] for g in BASIC - {"金锅锅", "金铲铲"})
    hp, rank = state.get("health"), state.get("rank")
    normal = state["mode"] == "normal"
    low = isinstance(hp, int) and hp <= (40 if normal else 1)
    behind = normal and type(rank) is int and rank in (7, 8)
    old = state.get("item_age_rounds", 0)

    def age(i, g):
        if isinstance(old, dict):
            v = old.get(i, old.get(str(i), old.get(g, 0)))
        elif isinstance(old, (list, tuple)):
            v = old[i - 1] if i <= len(old) else 0
        else:
            v = old
        return max(0, v) if type(v) is int else 0

    ages = {
        i: age(i, g) for i, g in enumerate(state.get("items") or [], 1) if g in BASIC
    }
    limit = 2
    if n >= 3 or (
        normal
        and ((type(rank) is int and rank in (5, 6)) or (type(hp) is int and hp <= 65))
    ):
        limit = 1
    if normal and state.get("normal_coordination") and not low and not behind:
        from .round_coach import protected_parts

        if protected_parts(state):
            limit += 2 if (hp or 0) > 60 else 1
    if low or behind or n >= 4 or route["random_items"]:
        limit = 0
    why = [
        text
        for ok, text in [
            (low, "血量偏低"),
            (behind, "当前第七或第八"),
            (n >= 4, "散件积压"),
            (route["random_items"], "下轮装备会变化"),
        ]
        if ok
    ]
    return dict(
        limit=limit, ages=ages, count=n, reason="、".join(why) or f"散件最多等{limit}轮"
    )


def _jobs(state, pieces, bag, table, combos, pressure, route):
    """Plan only from verified slot and target names. Each new frame invalidates indices."""
    if state.get("own_board") is False or any(
        state.get(k)
        for k in ("paused", "stale", "pending_merge", "pending_changes", "dragging")
    ):
        return []
    excluded = set(state.get("rejected_slots") or ())
    stock = {
        i: g
        for i, g in enumerate(state.get("items") or [], 1)
        if g in ITEMS and i not in excluded
    }
    candidates = list(combos)
    for g in sorted(bag):
        if (
            g in table
            and g not in BASIC
            and table[g]["target"]
            and not g.endswith("纹章")
        ):
            candidates.append(dict(table[g], use=[g]))

    def score(c):
        # A single verified component can complete a unit's current item.
        # Compare viable recipes first, then prefer a short finish under pressure.
        from .round_coach import budget_for_item

        return budget_for_item(state, c["score"], c["use"], c["target"], c["name"]) + (
            10 if c["target"] in route["targets"] else 0
        )

    def order(c):
        fast_finish = (
            state["mode"] == "normal"
            and pressure["limit"] == 0
            and "recipe" in c
            and len(c["use"]) == 1
            and score(c) >= 42
        )
        direct = (
            state["mode"] == "normal"
            and pressure["count"] >= 3
            and len(c["use"]) == 1
            and c["name"] == c["use"][0]
        )
        return (
            -(score(c) + (15 if fast_finish else 10 if direct else 0)),
            c["name"],
            c["pos"],
        )

    jobs = []
    taken = set()
    for c in sorted(candidates, key=order):
        pos = c["pos"]
        if pos in taken or pieces[pos]["gear"] is None:
            continue
        slots = []
        for g in c["use"]:
            idx = max(
                (i for i, k in stock.items() if g == k and i not in slots),
                key=lambda i: (pressure["ages"].get(i, 0), i),
                default=None,
            )
            if idx:
                slots.append(idx)
        if len(slots) != len(c["use"]):
            continue
        due = any(pressure["ages"].get(i, 0) >= pressure["limit"] for i in slots)
        portable = bool(bag["装备拆卸器"] or bag["金制装备拆卸器"])
        threshold = 42 if due else (60 if portable or c["name"] == c["use"][0] else 68)
        if score(c) < threshold:
            continue
        slots.sort(reverse=True)
        jobs.append(
            dict(
                kind="equip",
                pos=pos,
                name=c["name"],
                target=c["target"],
                slots=slots,
                use=[stock[i] for i in slots],
                reason=c["reason"]
                + "。"
                + (pressure["reason"] if due else "现有装备可直接提升战力")
                + ("，有拆卸器可供后续转交" if portable else ""),
                priority=round(score(c) + 10 * due),
                temporary=portable,
                expected_gear=list(pieces[pos]["gear"]),
            )
        )
        taken.add(pos)
        for i in slots:
            del stock[i]
    # Expired single components can work on an interim holder without forcing a bad recipe.
    for i, g in sorted(stock.items(), reverse=True):
        if (
            i not in pressure["ages"]
            or pressure["ages"][i] < pressure["limit"]
            or g in ("金锅锅", "金铲铲")
        ):
            continue
        hosts = []
        for pos, p in pieces.items():
            if (
                pos not in CELLS
                or pos in taken
                or p["gear"] is None
                or len(p["gear"]) >= 2
                or any(x in BASIC or "窃贼手套" in x for x in p["gear"])
            ):
                continue
            role = UNITS[p["name"]]["role"]
            defense = g in {"巨人腰带", "锁子甲", "负极斗篷"}
            if defense != role.endswith("坦克"):
                continue
            if (
                g == "暴风大剑"
                and role.startswith("魔法")
                or g == "无用大棒"
                and role.startswith("物理")
            ):
                continue
            if g == "女神之泪" and not UNITS[p["name"]]["stats"]["mana"]:
                continue
            hosts.append((p["stars"] * 5 + UNITS[p["name"]]["cost"], pos))
        if hosts:
            _, pos = max(hosts)
            p = pieces[pos]
            jobs.append(
                dict(
                    kind="equip",
                    name=g,
                    target=p["name"],
                    pos=pos,
                    slots=[i],
                    use=[g],
                    reason=pressure["reason"] + "，先给合适的过渡弈子，留一格续合",
                    priority=43,
                    temporary=True,
                    expected_gear=list(p["gear"]),
                )
            )
            taken.add(pos)
    return sorted(jobs, key=lambda j: -j["priority"])


def _tool_review(state, pieces, bag, table, reforge, jobs, warnings):
    """No blind gambling. Require a verified lower bound for every possible outcome."""
    if warnings or jobs or sum(bag.values()) >= 10 or not bag:
        return None
    tray = state.get("items") or []
    tool = next((n for n in ("金制装备拆卸器", "装备拆卸器") if bag[n]), None)
    if tool:
        for pos, p in sorted(pieces.items()):
            gs = p["gear"]
            if len(gs) != 1 or gs[0] not in REGULAR or gs[0] == "窃贼手套":
                continue
            g = gs[0]
            target = table[g]
            if target["score"] < 76 or not target["target"] or target["pos"] == pos:
                continue
            old = _fit(g, UNITS[p["name"]]["role"]) if pos in CELLS else 0
            gain = _fit(g, target["role"]) - old
            if gain >= 22 and not pieces[target["pos"]]["gear"]:
                return dict(
                    src=pos,
                    pos=target["pos"],
                    name=g,
                    target=target["target"],
                    tool=tool,
                    slot=tray.index(tool) + 1,
                    gain=gain,
                    reason="仅转移单件，原主在席或不适配，新主有空格且职业适配提升",
                )
    pool = state.get("reforge_outcomes")
    if (
        reforge["action"] == "review"
        and state.get("reforge_outcomes_verified") is True
        and isinstance(pool, (list, tuple))
        and pool
    ):
        source = reforge["item"]
        # Never infer a random loot distribution from the season catalogue.
        if all(
            g != source
            and g in REGULAR
            and table[g]["score"] >= 76
            and table[g]["target"]
            for g in pool
        ):
            jobs.append(
                dict(
                    kind="reforge",
                    name=source,
                    pos=reforge["src"],
                    target=reforge["target"],
                    slots=[tray.index("装备重铸器") + 1],
                    use=["装备重铸器"],
                    expected_gear=[source],
                    reason="单件不适配且无法转交，已核定的全部重铸候选均有高适配接手人",
                    priority=45,
                )
            )
    return None


def prepare(state: dict) -> dict:
    """Call once per stable roster, star, inventory, shop or stage change."""
    if state.get("mode") not in ("normal", "trial"):
        raise ValueError("mode 应为 normal 或 trial")
    pieces, bag, warnings = _clean(state)
    field = {pos for pos in CELLS if pos in pieces}
    level = state.get("level")
    gold = state.get("gold")
    health = state.get("health")
    if type(health) not in (int, float):
        health = None
    ready = (
        bool(field)
        and type(level) is int
        and 1 <= level <= 10
        and type(gold) is int
        and gold >= 0
    )
    if any("身份" in w for w in warnings):
        ready = False
    if not ready:
        warnings.append("场上无人或等级金币尚未核实")
    level = level if type(level) is int and 1 <= level <= 10 else 1
    gold = max(0, gold) if type(gold) is int else 0
    shop = [n for n in (state.get("shop") or []) if isinstance(n, str) and n in UNITS]
    known = {p["name"] for p in pieces.values()} | set(shop)
    counts = traits(pieces)
    route = _route(state, pieces, counts)
    if state["mode"] == "normal" and state.get("lineup_focus"):
        route["targets"] = list(
            dict.fromkeys([*route["targets"], *state["lineup_focus"]])
        )
    pressure = _pressure(state, bag, route)
    paths = _paths(pieces, shop, level, gold, bag, known, {"targets": route["targets"]})
    items, crafts, holds, combos = _gear(
        pieces, bag, counts, warnings, route, pressure["limit"] == 0
    )
    reforge = _reforge(pieces, bag, items, warnings, health, state["mode"])
    augments = _hexes(
        pieces,
        counts,
        bag,
        paths,
        dict(state, augments=route["active"]),
        level,
        gold,
        health,
    )
    gear_ready = (
        bool(field)
        and not any("身份" in w for w in warnings)
        and isinstance(state.get("items"), (list, tuple))
    )
    jobs = (
        _jobs(state, pieces, bag, items, combos, pressure, route) if gear_ready else []
    )
    transfer = (
        _tool_review(state, pieces, bag, items, reforge, jobs, warnings)
        if ready
        and state.get("own_board") is not False
        and not any(
            state.get(k)
            for k in ("paused", "stale", "pending_merge", "pending_changes", "dragging")
        )
        else None
    )
    for j in jobs:
        j["stars"] = pieces[j["pos"]]["stars"]
        j["requires_recheck"] = True
    goals = state.get("item_goals") or {}
    primary = _primary_positions(pieces, goals) if goals else {}
    for n, requests in goals.items():
        if n not in primary or not isinstance(requests, (list, tuple)):
            continue
        pos = primary[n]
        worn = pieces[pos]["gear"]
        for i, g in enumerate(requests[:3]):
            if (
                worn is None
                or g in worn
                or g not in items
                or items[g].get("score") is None
            ):
                continue
            if items[g].get("pos") == pos:
                items[g]["score"] += 14 - 3 * i
                items[g]["reason"] = "已定阵容优先，" + items[g]["reason"]
    top = _shortlist(items)
    parts = []
    if jobs:
        taken = Counter(g for j in jobs for g in j["use"])
        holds = [
            dict(v, count=bag[v["name"]] - taken[v["name"]])
            for v in holds
            if bag[v["name"]] > taken[v["name"]]
        ]
        parts.append(
            "先核对"
            + "、".join(
                f"{j['name']}给{j['target']}"
                if j["kind"] == "equip"
                else "重铸" + j["name"]
                for j in jobs[:3]
            )
        )
    if warnings:
        parts.append("、".join(warnings))
    if crafts and not jobs:
        parts.append(
            "可合" + "、".join(c["name"] + "给" + c["target"] for c in crafts[:3])
        )
    if top:
        lead = [
            next((x for x in top if x["role"].endswith("坦克") == front), None)
            for front in (True, False)
        ]
        parts.append(
            "优先" + "、".join(x["name"] + "给" + x["target"] for x in lead if x)
        )
    if holds and not jobs:
        parts.append(holds[0]["name"] + holds[0]["reason"])
    parts.append("重铸判断，" + reforge["reason"])
    return dict(
        jobs=jobs,
        gear_ready=gear_ready,
        transfer=transfer,
        item_policy=dict(
            pressure, ages={str(i): a for i, a in pressure["ages"].items()}
        ),
        augment_plan=route,
        mode=state["mode"],
        stage=state.get("stage"),
        ready=ready,
        warnings=warnings,
        top_items=top,
        top_augments=_best(augments.values()),
        items=items,
        augments=augments,
        crafts=crafts,
        holds=holds,
        reforge=reforge,
        gear_summary="。".join(parts),
        indexed=dict(item=len(items), augment=len(augments)),
    )


def decide(cache: dict, offers: list[str], kind: str, can_refresh=None) -> dict:
    """Lookup only. Slots are one based. A refresh invalidates the visible offer list."""
    result = dict(
        action="wait", slot=None, name=None, reason="", options=[], keep_slots=[]
    )
    if (
        kind not in INDEX
        or not isinstance(offers, (list, tuple))
        or not 1 <= len(offers) <= 5
    ):
        return dict(result, reason="选项数量或类型不明")
    if kind == "augment" and len(offers) != 3:
        return dict(result, reason="需读齐三项强化")
    if not isinstance(cache, dict) or not cache.get("ready"):
        return dict(result, reason="战斗期缓存不可用，先复核当前局面")
    if can_refresh is not None and not (
        isinstance(can_refresh, (list, tuple))
        and len(can_refresh) == len(offers) == 3
        and all(type(b) is bool for b in can_refresh)
    ):
        return dict(result, reason="每项刷新状态需独立核对")
    table = cache["augments" if kind == "augment" else "items"]
    for i, label in enumerate(offers, 1):
        name = INDEX[kind].get(tft.norm(label)) if isinstance(label, str) else None
        opt = table.get(
            name, dict(name=label, score=None, reason="未知选项，先核对原文")
        )
        result["options"].append(
            dict(
                opt,
                slot=i,
                refreshable=can_refresh[i - 1] if can_refresh is not None else None,
            )
        )
    options = result["options"]
    if kind == "item" and cache.get("warnings"):
        return dict(result, reason="托盘或持装有未知项，先复核配装前提")
    if any(x["score"] is None for x in options):
        return dict(result, reason="选项未识全或名称有歧义，不选择也不刷新")
    if kind == "item" and all(
        not x.get("target") and x["name"] not in BASIC for x in options
    ):
        return dict(result, reason="没有已核实的可用持有人，先复核换装或阵容")
    if len({x["name"] for x in options}) != len(options):
        return dict(result, reason="选项重复，先复核各槽位")
    safe = [x for x in options if not x.get("review")]
    best = max(safe, key=lambda x: x["score"], default=None)
    result["keep_slots"] = [x["slot"] for x in safe if x["score"] >= WEAK or x == best]
    weak = [
        x for x in options if x["slot"] not in result["keep_slots"] and x["refreshable"]
    ]
    if best and best["score"] >= STRONG:
        action, chosen, reason = "choose", best, best["reason"]
    elif weak:
        chosen = min(weak, key=lambda x: (x["score"], x["slot"]))
        action, reason = "refresh", "只刷已确认可刷的弱项，保留其他候选，刷新后重读"
    elif not best:
        return dict(result, reason="所有选项均需人工复核")
    elif can_refresh is None and any(x["score"] < WEAK for x in options):
        return dict(result, reason="有弱项且刷新状态未知，先核对按钮")
    else:
        action, chosen, reason = "choose", best, "保留现有最佳项。" + best["reason"]
    return dict(
        result,
        action=action,
        slot=chosen["slot"],
        name=chosen["name"],
        reason=reason,
        route=chosen.get("route", {}) if action == "choose" else {},
    )
