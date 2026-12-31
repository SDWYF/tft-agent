"""Small projection of the existing planner and input ledger. No polling or inference."""

from __future__ import annotations

MODULES = {
    "level": "经济",
    "roll": "搜牌",
    "buy": "买牌",
    "sell": "备战席",
    "move": "阵型",
    "equip": "装备",
    "loot": "拾取",
    "inspect": "识别",
    "close": "识别",
    "walk": "走位",
    "choose": "选择",
    "refresh": "强化",
    "lock": "商店",
    "reforge": "装备",
}
ACTIONS = {
    "level": "买经验",
    "roll": "刷新商店",
    "buy": "买入",
    "sell": "卖出",
    "move": "移动",
    "equip": "穿戴",
    "loot": "前往落点",
    "inspect": "核对弈子",
    "close": "关闭详情",
    "walk": "调整走位",
    "choose": "确认选择",
    "refresh": "刷新选项",
    "lock": "锁定商店",
    "reforge": "重铸",
}
WAIT = {
    "level": "等待等级和经验条更新",
    "roll": "等待新商店和金币变化",
    "buy": "等待新卡落位或合星",
    "sell": "等待金币到账和备战席腾空",
    "move": "等待原位腾空、目标格出现弈子",
    "equip": "等待装备栏与持有者图标更新",
    "loot": "移动已发出，继续观察掉落",
    "inspect": "核对头像、星级和装备格",
    "choose": "等待选项面板关闭",
}
WORKERS = {"market": "经济", "gear": "装备", "formation": "阵型"}
PHASES = {
    "prepare": "备战期",
    "combat": "战斗中",
    "carousel": "选秀",
    "result": "结算",
    "choice": "选择中",
}


def job_text(job, people):
    k = job.get("kind")
    who = job.get("name") or (people.get(job.get("pos") or job.get("src")) or {}).get(
        "name", ""
    )
    if k == "equip":
        if "拆卸" in job.get("item", ""):
            return "拆下" + who + "的装备"
        return (job.get("result") or job.get("item") or "装备") + " → " + who
    if k == "level":
        return "买经验 × " + str(job.get("xp_clicks", 1))
    if k == "move":
        src, dst = job.get("src", ""), job.get("dst", "")
        return who + (
            "上场"
            if src.startswith("b")
            else "回备战席"
            if dst.startswith("b")
            else "换位"
        )
    return ACTIONS.get(k, "更新计划") + (" " + who if who else "")


def battle_plan(p, info, ref, view):
    macro = info.get("macro") or {}
    meta = info.get("meta") or {}
    manual = info.get("manual_direction") or info.get("basis") == "explicit"
    candidates = meta.get("pivot") or meta.get("alternatives") or []
    selected = next(
        (v for v in candidates if v.get("id") and v.get("id") == meta.get("adopted")),
        None,
    )
    reference = ref if ref and ref.get("status") == "matched" else {}
    if manual:
        reference = {}
    route = p.get("route")
    items = p.get("needs")
    goals = {}
    members = info.get("target") or info.get("focus") or macro.get("focus") or []
    if info.get("guide"):
        g = info["guide"]
        route = info["guide_status"] + " · " + g["name"] + " · " + g["style"]
        goals = g["items"]
        members = g["units"]
    elif info.get("popular") and not manual and not selected:
        lead = info["popular"][0]
        route = (
            ("历史候选" if meta.get("status") == "historical" else "候选")
            + f" · 榜{lead['rank']} "
            + lead["name"]
        )
        goals = lead["goals"]
        members = lead["carry"] or members
    elif not manual and reference:
        route = "计划 · " + reference["name"]
        goals = reference.get("items") or {}
        members = reference.get("carries") or members
    elif not manual and candidates:
        leader = selected or candidates[0]
        caption = (
            "计划"
            if selected
            else "历史候选"
            if meta.get("status") == "historical"
            else "候选"
        )
        route = caption + " · " + leader.get("name", "待定")
        goals = leader.get("goals") or {}
        members = list(
            dict.fromkeys(
                (leader.get("carry") or [])
                + (leader.get("missing") or [])
                + list(members)
            )
        )
    if goals:
        parts = [
            u + " " + "、".join(names[:2])
            for u, names in goals.items()
            if names and isinstance(names, list)
        ]
        if parts:
            items = "  /  ".join(parts[:3])
    if not goals:
        explicit = (p.get("needs") or "").strip()
        if explicit and not explicit.startswith(("等待", "核对", "暂无")):
            items = explicit
        else:
            items = None
    if not items:
        choices = view.get("allocations") or []
        parts = []
        for x in choices:
            if x.get("steps") and not x.get("rotation"):
                target = x["steps"][-1].get("name")
                if target and target not in [v[0] for v in parts]:
                    parts.append((target, x.get("name") or "待选"))
        items = "  /  ".join(n + " " + g for n, g in parts[:2])
    advice = (
        (macro.get("current") or {}).get("goal")
        or p.get("tempo")
        or p.get("upcoming")
        or p.get("adapt")
    )
    stop = (macro.get("current") or {}).get("stop")
    if stop and advice and len(advice) < 18 and stop != advice:
        advice += " · " + stop
    if not isinstance(members, (tuple, list)):
        members = []
    return dict(
        route=route or macro.get("label") or "等待来牌确定方向",
        target="、".join(n for n in members if isinstance(n, str)) or "等待候选名单",
        items=items or "等待装备建议",
        advice=advice or "等待阶段计划",
    )


def describe(s, p, view, info, port=None):
    people = s.get("roster") or {}
    pending = getattr(port, "pending", None)
    market = getattr(port, "market_decision", None) or {}
    head = getattr(port, "hint", None)
    if not head and not market:
        head = next(iter(view.get("queue") or []), None)
    a = battle_plan(p, info, view.get("reference"), view)
    actor = s.get("phase")
    p["phase_text"] = PHASES.get(actor, "观察中")
    if actor == "result" or s.get("health") == 0:
        a.update(
            index=3,
            owner="主控",
            action="本局结束",
            status="停止操作，等待结算",
            waiting=True,
        )
    elif pending:
        j = pending["job"]
        k = j["kind"]
        check = pending["future"].done()
        status = (
            WAIT.get(k, "等待界面响应")
            if check
            else "正在执行，其他模块继续读取画面和规划"
        )
        if check and j.get("redistribute"):
            status = "等全部装备回栏后，再分给目标弈子"
        if check and j.get("follow_gear"):
            status = "等待首件穿戴回执，再合成" + j["follow_gear"].get("result", "成装")
        a.update(
            index=3 if check else 2,
            owner=MODULES.get(k, "操作") + "助手",
            action=job_text(j, people),
            status=status,
            waiting=check,
        )
    elif getattr(getattr(port, "probe", None), "active", None):
        a.update(
            index=3,
            owner="识别助手",
            action="读取弈子详情",
            status="等连续两帧头像与星级一致",
            waiting=True,
        )
    elif view.get("hold") or view.get("error") or s.get("own_board") is False:
        reason = (
            "当前为他人棋盘，等待返回"
            if s.get("own_board") is False
            else view.get("hold") or "读取失败，等待下一帧"
        )
        a.update(
            index=0, owner="视觉助手", action="核对局面", status=reason, waiting=True
        )
    elif head:
        k = head.get("kind")
        a.update(
            index=1,
            owner=MODULES.get(k, "决策") + "助手",
            action="预排" + job_text(head, people),
            status=head.get("reason") or "等待执行条件满足，尚未发出操作",
            waiting=True,
        )
    elif (
        market.get("current") and market.get("block") and actor in ("prepare", "combat")
    ):
        a.update(
            index=1,
            owner="商店助手",
            action="保留本店" if market.get("protected") else "观察商店",
            status=market["block"],
            waiting=True,
        )
    else:
        busy = [WORKERS[k] for k in view.get("pending") or () if k in WORKERS]
        if busy:
            a.update(
                index=1,
                owner="主控",
                action="并行规划",
                status="等待" + "、".join(busy) + "模块返回建议",
                waiting=True,
            )
        elif actor == "combat":
            a.update(
                index=1,
                owner="主控",
                action="战中预排",
                status="观察掉落和商店，等下轮棋盘复位",
                waiting=False,
            )
        elif getattr(port, "jobs", None):
            a.update(
                index=1,
                owner="调度器",
                action="复核下一步",
                status="等待目标、余额或格位符合要求",
                waiting=True,
            )
        else:
            a.update(
                index=0,
                owner="视觉助手",
                action="持续观察",
                status="当前无可执行动作，等待商店或棋盘变化",
                waiting=True,
            )
    msg = (view.get("strategy_note") or {}).get("text") or getattr(
        port, "human_note", ""
    )
    advice = s.get("commander") or {}
    if not msg and advice.get("review"):
        msg = "军师 · " + advice["review"]["text"]
    if not msg and advice.get("notice"):
        msg = "军师 · " + advice["notice"]
    if (
        not msg
        and advice.get("pending")
        and advice["t"] - advice["pending"]["issued"] < 4
    ):
        msg = "军师 · " + advice["pending"]["due"] + " 再掉血则复核战力"
    for check in s.get("unlock_windows") or ():
        if check["expired"] or check["last_round"] or not msg:
            msg = check["notice"]
            break
    if msg and actor != "result" and s.get("health") != 0:
        a["voice"] = str(msg).strip().replace("；", "，").replace(";", "，")
    return a


def checklist(s, p, info):
    """Show observations here. Keep proposals about future swaps and gear on the right."""
    import re
    from .engine import CELLS, BENCH

    data = {}
    roster = s.get("roster") or {}
    away = s.get("own_board") is False
    if away:
        data.update(
            formation="侦察中，保留己方站位",
            gear="返回己方棋盘后更新",
            loot="侦察期间暂停拾取",
        )
    else:
        field = [roster[k] for k in sorted(roster) if k in CELLS]
        if field:
            names = " ".join(u["name"] for u in field)
            data["formation"] = str(len(field)) + "人  " + names
        bag = s.get("items")
        if isinstance(bag, list):
            equipped = sum(len(u.get("gear") or []) for u in field)
            bench = sum(
                len(u.get("gear") or []) for k, u in roster.items() if k in BENCH
            )
            loose = "、".join(str(n) if n and n != "?" else "待识别" for n in bag[:4])
            data["gear"] = f"场上 {equipped}  席上 {bench}  栏内 {len(bag)}" + (
                "  ·  " + loose if loose else ""
            )
        if s.get("conflicts") or s.get("anvil_slots"):
            data["gear"] = p.get("gear")
    econ = re.sub(
        r"^\s*(剩)?\d+\s*血\s*\d+\s*金\s*[·，]?\s*", "", p.get("economy") or ""
    )
    if econ:
        data["economy"] = econ
    return data
