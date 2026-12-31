"""Data shown in the two commentary windows, independent of game input."""

from __future__ import annotations
from collections import Counter
from .tempo import shortlist


def combine(s, result):
    panel = result["panel"]
    book = result.get("book", {})
    panel.update(dual=True, health=s.get("health"), rank=s.get("rank"))
    roster = s.get("roster", {})
    board = [p["name"] for k, p in sorted(roster.items()) if k.startswith("r")]
    notes = [p["name"] for p in roster.values()]
    count = Counter(board)
    panel["board"] = (
        "  ".join(n + ("×" + str(c) if c > 1 else "") for n, c in count.items())
        or "等待己方阵型"
    )
    panel["perks"] = (
        "  ".join(s.get("augments", s.get("active_augments", []))) or "等待强化选择"
    )
    paths = book.get("routes") or []
    targets = list(book.get("core", []))
    watch = [n for n in targets if n not in notes] + [n for n in targets if n in notes]
    if paths:
        watch.extend(paths[0].get("missing", [])[:3])
    panel["watch"] = "  ".join(dict.fromkeys(watch)) or "先看成对牌和空位"
    order = result.get("top_items") or []
    picks = []
    for q in order:
        holder = q.get("target") or "待定"
        if any(x.startswith(holder + "·") for x in picks):
            continue
        picks.append(holder + "·" + q["name"])
        if len(picks) >= 3:
            break
    panel["needs"] = "  ".join(picks) or "核实装备持有人和空位"
    panel["adapt"] = (
        s.get("adapt")
        or (result.get("augment_plan") or {}).get("direction")
        or "按关键来牌、强化和战力重评路线"
    )
    panel["formation"] = (
        result.get("formation", {}).get("summary") or "确认站位、重复牌与可上场人口"
    )
    drops = s.get("drops") or []
    panel["loot"] = (
        "发现 " + str(len(drops)) + " 个可能掉落，核对是否可达"
        if drops
        else "暂无确认掉落，切场后复查"
    )
    if (
        s.get("item_age_rounds", 0)
        and isinstance(s["item_age_rounds"], int)
        and s["item_age_rounds"] >= 2
    ):
        panel["loot"] += "  ·  散件待处理"
    panel["headline"] = s.get("headline") or (
        "战斗期间预排下一轮"
        if s.get("phase") == "combat"
        else "备战中，按剩余时间分配动作"
    )
    result["queue"] = shortlist(s, result)
    if result["queue"] and result["queue"][0].get("reason"):
        panel["headline"] = s.get("headline") or result["queue"][0]["reason"]
    return result
