"""Data shown in the two commentary windows, independent of game input."""

from __future__ import annotations
from collections import Counter
from .tempo import reconcile


def combine(s, result, gate=None):
    from .strategy_refs import enrich, annotate

    enrich(s, result)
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
    aug = s.get("active_augments") or s.get("augments") or []
    if isinstance(aug, (str, dict)):
        aug = [aug]
    panel["perks"] = (
        "  ".join(
            str(q.get("name", "待核")) if isinstance(q, dict) else str(q) for q in aug
        )
        or "等待强化选择"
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
    queue = reconcile(s, result, gate)
    if queue:
        top = queue[0]
        text = {
            "sell": "满席清理",
            "move": "调整阵型",
            "buy": "买入",
            "equip": "配装",
            "reforge": "重铸",
            "choose": "选择",
            "refresh": "刷新弱项",
            "roll": "刷新商店",
            "level": "购买经验",
            "loot": "复查掉落",
            "carousel": "选秀",
            "scout": "侦察",
        }
        label = text.get(top["kind"], "复核")
        extra = top.get("name") or ""
        if top["kind"] == "equip":
            extra += " → " + str(top.get("target", ""))
            panel["gear"] = extra + "  ·  核实持有人和栏位"
        if top["kind"] == "move":
            extra += "  " + top["src"] + " → " + top["dst"]
            if top.get("reserve_dst"):
                panel["formation"] = "换入后复核，再调整到 " + top["reserve_dst"]
        if top["kind"] == "sell":
            extra += "  ·  核身后再卖"
        if top["kind"] == "level" and top.get("xp_clicks"):
            extra = f"升{top['expected_level']} · {top['xp_clicks']}次共{top['cost']}金"
        if top.get("slot"):
            extra = "第" + str(top["slot"]) + "格  " + extra
        panel["title"] = s.get("activity") or ("建议" + label + "  " + extra).strip()
    elif s.get("clock_required") and s.get("seconds_left") is None:
        panel["title"] = "复核倒计时，保留备选方案"
    elif (
        s.get("seconds_left") is not None
        and s.get("phase") == "prepare"
        and s["seconds_left"] < 1.2 + s.get("step_ms", 5300) / 1000
    ):
        panel["title"] = "本轮时间不足，保留下一轮预案"
    elif s.get("phase") == "unknown":
        panel["title"] = "阶段待核，保留备选方案"
    elif s.get("phase") == "prepare" and result.get("shop"):
        panel["title"] = "本帧不操作，等待确认"

    if result["queue"] and result["queue"][0].get("reason"):
        panel["headline"] = s.get("headline") or result["queue"][0]["reason"]
    annotate(s, result)
    return result
