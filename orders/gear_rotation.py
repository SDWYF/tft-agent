"""Offline S19 gear rotation. Plans are declarative and never drive the client."""

from __future__ import annotations

from collections import Counter
from copy import deepcopy
from functools import lru_cache
from itertools import product
from typing import Any

import tft
from .engine import BENCH, CELLS, ITEMS, POS, UNITS

GOLD = "金制装备拆卸器"
SINGLE = "装备拆卸器"
# Close-range defensive auras belong on the actual frontline, even on an AP team.
TANK = set(
    "石像鬼石板甲 狂徒铠甲 日炎斗篷 薄暮法袍 离子火花 巨龙之爪 棘刺背心 振奋盔甲 冕卫 圣盾使的誓约 坚定之心 大亨之铠".split()
)
AD = set("无尽之刃 最后的轻语 海妖之怒 死亡之刃 投机者之刃".split())
AP = set("大天使之杖 灭世者的死亡之帽 珠光护手 虚空之杖 莫雷洛秘典".split())
CAST = {"朔极之矛", "蓝霸符", "纳什之牙"}
DPS = {"鬼索的狂暴之刃", "巨人杀手", "红霸符", "强袭者的链枷"}
FIGHTER = set("饮血剑 正义之手 斯特拉克的挑战护手 夜之锋刃 水银 泰坦的坚决".split())
HYBRID = {"海克斯科技枪刃", "适应性头盔"}
SUPPORTED = TANK | AD | AP | CAST | DPS | FIGHTER | HYBRID
TRAITS = {t["name"]: t["breakpoints"] for t in tft.season("traits")}
# This is a planning reserve, not a measured mouse latency.
STEP_MS = 1250
MARGIN_MS = 500


def _base(item):
    return item.removeprefix("光明版")


def _known(seq, table):
    return isinstance(seq, (list, tuple)) and all(
        isinstance(x, str) and x in table for x in seq
    )


def _guard(s):
    if not isinstance(s, dict) or not (
        s.get("set") == 19
        and s.get("mode") == "trial"
        and s.get("phase") == "prepare"
        and s.get("own_board") is True
        and s.get("ready") is True
        and s.get("confirmed", True) is True
        and isinstance(s.get("round"), str)
        and s["round"]
    ):
        return "仅接受已确认的 S19 单人试炼己方备战画面"
    if any(
        s.get(k)
        for k in (
            "paused",
            "stale",
            "stop_requested",
            "dragging",
            "selected",
            "off",
            "pending_read",
            "offers",
            "unknowns",
            "pending_changes",
            "drops",
            "pending_merge",
        )
    ):
        return "先完成拾取、合并和换人，等待稳定回执"
    remaining = s.get("remaining_ms", 60000)
    if type(remaining) is not int or remaining < 0:
        return "剩余时间不明"
    bag, board = s.get("items"), s.get("pieces")
    cap = s.get("tray_capacity", 10)
    if (
        type(cap) is not int
        or not 1 <= cap <= 10
        or not _known(bag, ITEMS)
        or len(bag) > cap
    ):
        return "道具栏名称、空位或容量未核清"
    if (
        not isinstance(board, dict)
        or not board.keys() <= set(POS)
        or not (board.keys() & set(CELLS))
    ):
        return "场上名单或格位不明"
    for pos, p in board.items():
        if not isinstance(p, dict) or not (
            isinstance(p.get("name"), str)
            and p["name"] in UNITS
            and type(p.get("stars")) is int
            and 1 <= p["stars"] <= 3
            and _known(p.get("gear"), ITEMS)
            and len(p["gear"]) <= 3
            and p.get("confirmed", True) is True
        ):
            return f"{pos} 名称、星级或整套装备未核清"
        if any(
            n > 1 and (ITEMS[g]["unique"] or "唯一 -" in ITEMS[g]["effect"])
            for g, n in Counter(p["gear"]).items()
        ):
            return f"{pos} 唯一装备重复"
    count = sum(UNITS[p["name"]]["slots"] for k, p in board.items() if k in CELLS)
    if s.get("count", count) != count:
        return "人口与已确认弈子不符，先排除假人、召唤物和遮挡"
    goal = s.get("goal", {})
    if not isinstance(goal, dict):
        return "阵容目标不可读"
    wants = goal.get("gear", {})
    if not isinstance(wants, dict) or any(
        name not in UNITS or not _known(gs, ITEMS) for name, gs in wants.items()
    ):
        return "目标装备不明"
    tank = goal.get("main_tank")
    if tank is not None and (not isinstance(tank, str) or tank not in UNITS):
        return "主坦名称不明"
    for k, table in (("carries", UNITS), ("gear_locked", POS), ("hold_items", ITEMS)):
        if not _known(goal.get(k, ()), table):
            return f"{k} 未核清"
    if not _known(s.get("unlocked", ()), UNITS):
        return "解锁名单不明"
    return None


def _lineup(s):
    """Ask the roster planner only about an actual improvement, never a named card."""
    from .game_policy import compatible, lineup

    board = s["pieces"]
    field = {p["name"] for k, p in board.items() if k in CELLS}
    goal = s.get("goal", {})
    targets = goal.get("targets", s.get("targets", ()))
    candidates = set(s.get("unlocked", ()))
    candidates.update(
        n for n in s.get("shop") or () if n in UNITS and UNITS[n].get("unlock")
    )
    candidates.update(
        p["name"]
        for k, p in board.items()
        if k in BENCH and UNITS[p["name"]].get("unlock")
    )
    useful = {
        n
        for n in candidates - field
        if n in UNITS and UNITS[n]["cost"] >= 4 and compatible(n, board, targets)
    }
    if not useful:
        return None
    default_level = sum(
        UNITS[p["name"]]["slots"] for k, p in board.items() if k in CELLS
    )
    proposal = lineup(
        dict(
            s,
            level=s.get("level") or default_level,
            unlocked=useful,
            targets=targets,
            protect=goal.get("protect", s.get("protect", ())),
        )
    )["promotion"]
    if proposal and proposal["name"] in useful:
        return dict(
            name=proposal["name"], src=proposal["src"], intent="先上场再重算装备"
        )
    # A watch-list entry alone is informative, never sufficient to block rotation.
    name = max(useful, key=lambda n: (UNITS[n]["cost"], n))
    return dict(name=name, src=None, intent="结合商店和可保留的羁绊复核")


def _rank(s):
    board = s["pieces"]
    goal = s.get("goal", {})
    field = {p["name"] for k, p in board.items() if k in CELLS}
    counts = Counter(t for name in field for t in UNITS[name]["traits"])
    rows = {}
    for pos in sorted(board):
        p = board[pos]
        name, stars = p["name"], p["stars"]
        u = UNITS[name]
        role = u["role"]
        # Count only active multi-unit breakpoints. Special star/choice rules
        # and isolated-unit bonuses need a separate observation.
        levels = sum(
            sum(n <= counts[t] for n in TRAITS[t])
            for t in u["traits"]
            if min(TRAITS[t]) > 1 and t != "K/DA"
        )
        tank = role.endswith("坦克")
        core = (
            name == goal.get("main_tank") if tank else name in goal.get("carries", ())
        )
        score = 13 * stars + 4 * u["cost"] + 2 * min(4, levels) + 5 * core
        if tank:
            score += round(u["health_by_star"][stars - 1] / 500)
            score += 2 * (pos[:2] in ("r1", "r2"))
        rows[pos] = dict(
            name=name,
            stars=stars,
            cost=u["cost"],
            role=role,
            strength=score if pos in CELLS else 0,
            core=core,
        )
    return rows


def _fit(item, role):
    """Higher is a better role fit. Zero keeps that role out of the candidate set."""
    g = _base(item)
    tank = role.endswith("坦克")
    melee = role.endswith(("战士", "刺客"))
    ad = role.startswith(("物理", "混伤"))
    if g in TANK:
        return 44 if tank else 14 if melee else 0
    if g == "适应性头盔":
        return 40 if tank else 23 if not ad else 0
    if tank:
        return 0
    if g in AD:
        return 42 if ad and not melee else 28 if ad else 0
    if g in AP:
        return 0 if ad else 34 if melee else 42
    if g in FIGHTER:
        return 43 if melee else 15
    if g in CAST:
        return 41 if role.endswith("术师") else 25 if not melee else 15
    if g in DPS:
        return 42 if role.endswith("射手") else 25
    if g == "海克斯科技枪刃":
        return 34 if not ad else 23
    return 0


def _eligible(s, pos):
    piece = s["pieces"][pos]
    return (
        pos not in s.get("goal", {}).get("gear_locked", ())
        and not piece.get("gear_locked")
        and not piece.get("temporary")
        and all(
            _base(g) in SUPPORTED or _base(g) in s.get("normal_extra", ())
            for g in piece["gear"]
        )
    )


@lru_cache(maxsize=1)
def _other_builds():
    """A repeated item within one guide is one vote. Only use the offline season pool."""
    from .route_guide import book

    votes = Counter(
        (name, item)
        for row in book()[0].values()
        if row.get("source") == "tftez"
        for name, items in (row.get("items") or {}).items()
        for item in set(items or ())
    )
    return {key for key, count in votes.items() if count >= 2}


def _value(s, rows, pos, item):
    row = rows[pos]
    fit = _fit(item, row["role"])
    if item in s.get("normal_extra", ()):
        from .anvil_lane import fit as extra_fit

        fit = extra_fit(item, row["role"])
    if pos in BENCH or not fit:
        return 0
    wants = s.get("goal", {}).get("gear", {}).get(row["name"], ())
    bonus = 16 if item in wants else -12 if len(wants) >= 3 else 0
    if s.get("normal_extra") and not row["role"].endswith("坦克") and fit >= 35:
        # The route is already reflected in strength. A guide alone must not
        # outweigh an entire star. Other builds only inform unassigned carries.
        if item in wants:
            bonus = 4 * row["stars"]
        elif not wants and row["stars"] >= 2 and (row["name"], item) in _other_builds():
            bonus = 8
    if (
        _base(item) == "适应性头盔"
        and row["role"].endswith("坦克")
        and "晕眩" in UNITS[row["name"]]["skill"]
    ):
        bonus += 5  # Reward recasting crowd control on a secondary tank.
    if (
        s.get("normal_extra")
        and row["role"].endswith("坦克")
        and row["stars"] >= 2
        and row["cost"] >= 4
        and wants
        and fit >= 35
    ):
        bonus = max(5, bonus)
    return fit + row["strength"] + bonus


def _candidates(s, rows):
    """Compare every donor with every safe recipient. A batch strips at most one."""
    pieces, bag = s["pieces"], s["items"]
    free = s.get("tray_capacity", 10) - len(bag)
    tool = GOLD if GOLD in bag else SINGLE if SINGLE in bag else None
    holds = Counter(s.get("goal", {}).get("hold_items", ()))
    recipients = [k for k in CELLS if k in pieces and _eligible(s, k)]
    bundles = [
        (None, (g,)) for g in sorted(Counter(bag) - holds) if _base(g) in SUPPORTED
    ]
    if tool and Counter(bag)[tool] > holds[tool]:
        for src in sorted(pieces):
            gs = tuple(sorted(pieces[src]["gear"]))
            if (
                gs
                and len(gs) <= free
                and _eligible(s, src)
                and not (holds.keys() & set(gs))
            ):
                bundles.append((src, gs))
    for src, gs in bundles:
        if s.get("remaining_ms", 60000) < MARGIN_MS + STEP_MS * (
            len(gs) + int(src is not None)
        ):
            continue
        values = {(dst, g): _value(s, rows, dst, g) for dst in recipients for g in gs}
        # Gear can always return to its original owner, even if off-role.
        if src:
            for g in gs:
                values.setdefault((src, g), 0)
        options = []
        for g in gs:
            choices = []
            for dst in recipients:
                if dst == src:
                    continue
                worn = pieces[dst]["gear"]
                if len(worn) >= 3 or any(_base(x) == _base(g) for x in worn):
                    continue
                if values[dst, g] and (not src or values[dst, g] > values[src, g] + 5):
                    choices.append(dst)
            if src:
                choices.append(src)
            options.append(choices)
        for dests in product(*options):
            additions = Counter(dests)
            if src and additions[src] == len(gs):
                continue
            if any(
                dst != src and len(pieces[dst]["gear"]) + n > 3
                for dst, n in additions.items()
            ):
                continue
            if len({(d, _base(g)) for d, g in zip(dests, gs) if d != src}) != sum(
                d != src for d in dests
            ):
                continue
            gain = 0
            tank_gain = 0
            for dst, g in zip(dests, gs):
                if dst == src:
                    continue
                delta = values[dst, g] - (values[src, g] + 5 if src else 0)
                gain += delta
                if rows[dst]["role"].endswith("坦克"):
                    tank_gain += delta
            # Preserve at least one useful piece on a strong, still fielded donor
            # when a smaller move gives comparable value.
            if src:
                # Keep a small option value for a pending upgrade, charged once
                # per strip. A bench pair cannot indefinitely lock a whole set.
                if (
                    s.get("normal_extra")
                    and src in CELLS
                    and rows[src]["stars"] == 1
                    and any(
                        k in BENCH
                        and p["name"] == rows[src]["name"]
                        and p["stars"] == 1
                        for k, p in pieces.items()
                    )
                ):
                    gain -= 2
                if (
                    src in CELLS
                    and not additions[src]
                    and rows[src]["stars"] >= 2
                    and rows[src]["cost"] >= 3
                ):
                    gain -= 16 if any(values[src, g] for g in gs) else 0
                gain -= 6 if tool == SINGLE else 1
            if gain <= 0:
                continue
            pairs = sorted(
                zip(dests, gs),
                key=lambda x: (
                    x[0] == src,
                    not rows[x[0]]["role"].endswith("坦克"),
                    x[0],
                    x[1],
                ),
            )
            # Prefer free placement and matched frontline improvements on ties.
            yield (gain, tank_gain, src is None, -len(gs)), src, tool, pairs


def _snapshot(s):
    """Compare semantic state. Tray and gear can reorder when an item is moved."""
    return dict(
        match_id=s.get("match_id"),
        round=s["round"],
        goal=deepcopy(s.get("goal", {})),
        capacity=s.get("tray_capacity", 10),
        unlocked=sorted(s.get("unlocked", ())),
        items=sorted(s["items"]),
        pieces={
            k: [
                p["name"],
                p["stars"],
                sorted(p["gear"]),
                bool(p.get("gear_locked")),
                bool(p.get("temporary")),
            ]
            for k, p in s["pieces"].items()
        },
    )


def _steps(s, src, tool, pairs):
    sim = deepcopy(s)
    sim["items"] = list(sim["items"])
    board = sim["pieces"]
    steps = []
    if src:
        p = board[src]
        before = _snapshot(sim)
        if tool == SINGLE:
            sim["items"].remove(tool)
        sim["items"].extend(p["gear"])
        p["gear"] = []
        steps.append(
            dict(
                op="remove_all",
                src=src,
                item=tool,
                name=p["name"],
                stars=p["stars"],
                before=before,
                after=_snapshot(sim),
            )
        )
    for dst, g in pairs:
        p = board[dst]
        before = _snapshot(sim)
        sim["items"].remove(g)
        p["gear"] = [*p["gear"], g]
        steps.append(
            dict(
                op="equip",
                dst=dst,
                name=p["name"],
                stars=p["stars"],
                item=g,
                before=before,
                after=_snapshot(sim),
            )
        )
    return steps


def plan_rotation(state: dict[str, Any]) -> dict[str, Any]:
    """Return one fully specified, receipt-gated transaction or no steps."""
    out = dict(status="blocked", steps=[], reasons=[], ranking={}, lineup_required=None)
    error = _guard(state)
    if error:
        out["reasons"].append(error)
        return out
    rows = out["ranking"] = _rank(state)
    required = out["lineup_required"] = _lineup(state)
    if required:
        out["reasons"].append(required["name"] + "应" + required["intent"])
        if required["src"]:
            out["status"] = "lineup"
            return out
    candidate = max(_candidates(state, rows), key=lambda x: x[0], default=None)
    if not candidate:
        out["status"] = "hold"
        out["reasons"].append("没有能在当前工具、空间、时间和持装限制内完成的净提升")
        return out
    rank, src, tool, pairs = candidate
    out.update(
        status="planned",
        gain=rank[0],
        tank_gain=rank[1],
        steps=_steps(state, src, tool, pairs),
    )
    if src:
        out["reasons"].append(f"{src} {rows[src]['name']} 用{tool}整套卸下")
    out["reasons"].extend(
        f"{g} → {dst} {rows[dst]['name']}（{rows[dst]['role']}）" for dst, g in pairs
    )
    return out


def next_step(plan, index, state):
    """Resolve a fresh 1-based tray slot only before sending an unissued action."""
    if _guard(state) or type(index) is not int or not 0 <= index < len(plan["steps"]):
        return None
    if state.get("remaining_ms", 60000) < MARGIN_MS + STEP_MS * (
        len(plan["steps"]) - index
    ):
        return None
    step = plan["steps"][index]
    if step["before"] != _snapshot(state):
        return None
    action = {k: v for k, v in step.items() if k not in ("before", "after")}
    action["slot"] = state["items"].index(step["item"]) + 1
    return action


def receipt_ok(plan, index, state):
    """A mismatch is a stop condition. Do not replay the last command."""
    return bool(
        not _guard(state)
        and type(index) is int
        and 0 <= index < len(plan["steps"])
        and plan["steps"][index]["after"] == _snapshot(state)
    )
