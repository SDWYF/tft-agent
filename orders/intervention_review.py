"""Postgame-only join of player notes, in-game input edges and observed state changes."""

import json
import re
from bisect import bisect_left, bisect_right
from collections import Counter
from math import dist
from .trace_game_input import attribute
from .trial_status import read_json


def rows(path):
    if not path.is_file():
        return
    with path.open(encoding="utf8") as f:
        for line in f:
            try:
                x = json.loads(line)
            except ValueError:
                continue
            if isinstance(x, dict):
                yield x


def gesture(p):
    act = p["action"]
    if act != "left":
        return {
            "refresh": "刷新快捷键",
            "field": "上下场快捷键",
            "xp": "经验快捷键",
            "sell": "出售快捷键",
            "right": "右键移动或查看",
            "esc": "Esc 暂停",
        }.get(act, "待复核")
    x, y = p["xy"]
    end = p.get("end") or p["xy"]
    if dist(p["xy"], end) > 55:
        if x < 260 and y < 980:
            return "疑似装备拖动"
        if y < 940 and end[1] > 975:
            return "疑似拖动出售"
        return "疑似拖动或换位"
    if y >= 982 and 504 <= x < 1584:
        return "商店区域点击"
    if y >= 975 and 280 <= x < 504:
        return "刷新区点击" if y >= 1060 else "经验区点击"
    if x >= 1780:
        return "侧栏点击"
    return "棋盘或选项点击"


def compact(x, t):
    o = x.get("obs") or {}
    trace = x.get("decision_trace") or {}
    p = x.get("panel") or {}
    active = p.get("assistant") or {}
    selected = trace.get("selected") or {}
    return dict(
        t=round(t, 3),
        stage=o.get("stage"),
        phase=x.get("phase"),
        gold=o.get("g"),
        level=o.get("lv"),
        hp=o.get("health"),
        shop=o.get("shop"),
        items=o.get("gear"),
        plan=trace.get("guide") or active.get("route"),
        assistant=[active.get("owner"), active.get("action")],
        proposal={
            k: selected[k]
            for k in ("kind", "name", "item", "pos", "src", "dst")
            if k in selected
        },
        units={
            k: [p.get("name"), p.get("stars"), p.get("gear")]
            for k, p in (x.get("roster") or {}).items()
            if isinstance(p, dict)
        },
    )


def context(folder, start, events):
    # Seek only time intervals near interventions. Do not retain full observations or video.
    if not events:
        return
    req = []
    for ix, event in enumerate(events):
        time = event["t"]
        delay = (
            3
            if event["source"] == "message"
            else min(2, max(0, event.get("duration", 0))) + 0.7
        )
        req.extend([(time - 0.10, ix, "before"), (time + delay, ix, "after")])
    req.sort()
    pos = 0
    prior = None
    with (folder / "events.jsonl").open(encoding="utf8") as f:
        for line in f:
            match = re.search(r'"token"\s*:\s*"?(\d+)', line[:160])
            if not match:
                continue
            t = int(match[1]) / 1000 - start
            if t < req[pos][0] - 0.85:
                continue
            if t < req[pos][0]:
                prior = (t, line)
                continue
            while pos < len(req) and req[pos][0] <= t:
                desired, i, side = req[pos]
                snap = prior if side == "before" else (t, line)
                if snap and abs(snap[0] - desired) < 0.85:
                    try:
                        events[i][side] = compact(json.loads(snap[1]), snap[0])
                    except ValueError:
                        pass
                pos += 1
            if pos == len(req):
                return
            prior = (t, line)


def build(folder):
    cfg = read_json(folder / "game.json")
    if cfg.get("closed") is not True:
        raise ValueError("仅可对已结束的对局生成学习样本")
    start = cfg["start"]
    events = []
    inputs = folder / "interventions.jsonl"
    stats = {"total": 0, "correlated": 0, "unassigned": []}
    if inputs.exists() and (folder / "device.jsonl").exists():
        stats = attribute(folder)
        for p in stats.pop("unassigned"):
            if p["t"] < 0:
                continue
            events.append(dict(p, source="input", intent=gesture(p)))

    def records(kind):
        return [
            r
            for r in rows(folder / ("coach_" + kind + ".jsonl"))
            if r.get("session") == start
        ]

    received = {x["id"]: x for x in records("receipts")}
    replies = {x["id"]: x for x in records("replies")}
    for r in records("messages"):
        uid = r["id"]
        rec = received.get(uid)
        rep = replies.get(uid)
        events.append(
            dict(
                source="message",
                t=round(r["t"] - start, 3),
                id=uid,
                topic=r["topic"],
                message=r["text"],
                stage=r.get("stage"),
                delivered_ms=round(1000 * (rec["t"] - r["t"])) if rec else None,
                reply=rep.get("text") if rep else None,
                reply_ms=round(1000 * (rep["t"] - r["t"])) if rep else None,
            )
        )
    events.sort(key=lambda e: e["t"])
    if events and (folder / "events.jsonl").is_file():
        context(folder, start, events)
    agent = sorted(
        (p.get("ts", p["at"]) - start, p.get("ticket"))
        for p in rows(folder / "device.jsonl")
        if p.get("event") == "press"
    )
    stamps = [p[0] for p in agent]
    downs = [p["t"] - start for p in rows(inputs)
             if p.get("down") and p.get("session", start) == start]
    beats = [p for p in rows(folder / "intervention_status.jsonl")
             if p.get("session") == start]
    tail = sum(t > max(downs, default=-1) + 0.2 for t in stamps)
    coverage = dict(device_presses=len(stamps), last_input_s=round(max(downs), 3) if downs else None,
                    later_device_presses=tail, last_status=beats[-1] if beats else None,
                    heartbeat_gaps=sum(b["t"] - a["t"] > 8 for a, b in zip(beats, beats[1:])),
                    read_errors=sum(b.get("status") == "unreadable" for b in beats))
    for i, e in enumerate(events):
        prev = e.get("before") or {}
        after = e.get("after") or {}
        lo = prev.get("t", e["t"] - 0.25)
        hi = after.get("t", e["t"] + 0.9)
        e["also_device"] = [
            x[1]
            for x in agent[bisect_left(stamps, lo - 0.2) : bisect_right(stamps, hi)]
        ]
        e["nearby_inputs"] = sum(
            j != i and lo <= other["t"] <= hi for j, other in enumerate(events)
        )
        same = bool(
            prev and after and prev["stage"] and prev["stage"] == after["stage"]
        )
        changes = [
            k
            for k in ("gold", "level", "items", "units", "shop", "plan")
            if same
            and prev[k] is not None
            and after[k] is not None
            and prev[k] != after[k]
            and (
                k not in ("items", "shop")
                or all(v not in (None, "?") for x in (prev[k], after[k]) for v in x)
            )
        ]
        e["change"] = changes
        e["stage"] = e.get("stage") or prev.get("stage")
        e["evidence"] = (
            "人工提醒"
            if e["source"] == "message"
            else (
                "多方操作重叠"
                if e["also_device"] or e["nearby_inputs"]
                else "疑似人工，有局面变化" if changes else "来源待核"
            )
        )
        e["auto_train"] = False
    return dict(
        start=start,
        has_input_log=inputs.is_file(),
        coverage=coverage,
        direct_total=stats["total"],
        aligned_device=stats["correlated"],
        counts=dict(Counter(e["evidence"] for e in events)),
        samples=events,
    )


def export(folder, dest):
    report = build(folder)
    dest.mkdir(exist_ok=True, parents=True)
    (dest / "人工干预样本.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1), encoding="utf8"
    )
    (dest / "干预复核.md").write_text(markdown(report), encoding="utf8")
    return report


def markdown(report):
    from html import escape

    def safe(v):
        return (
            escape(str(v or "—"))
            .replace("|", "／")
            .replace("\n", " ")
            .replace("[", "［")
            .replace("]", "］")
        )

    lines = [
        "# 人工干预复核",
        "",
        f"共记录 {report['direct_total']} 次按下，按时间、按键和位置关联到程序操作 {report['aligned_device']} 次。",
    ]
    if not report["has_input_log"]:
        lines.append("没有本局输入日志，无法判断直接操作。")
    c = report.get("coverage") or {}
    if c.get("later_device_presses"):
        t = c["last_input_s"]
        last = f'最后一次采样按下在 {int(t//60):02d}:{t%60:04.1f}，之后' if t is not None else "全局"
        lines.append(f'\n**采样缺口**　{last}设备仍记录了 {c["later_device_presses"]} 次按下。缺少对应采样，不能据此判断是否有人接管。')
    if c and (not c["last_status"] or c["heartbeat_gaps"] or c["read_errors"]):
        lines.append("\n监测状态记录不完整，实际采样范围有待核对。")
    lines += [
        "",
        "先看有局面变化、没有动作重叠的片段。点击或拖动名称根据位置推测，前后变化不能单独证明因果。所有样本默认待复核。",
        "",
        "| 回放时间 | 回合 | 提醒或动作 | 当时助手 | 观察到的变化 | 证据 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    names = dict(
        level="等级",
        gold="金币",
        units="棋子或持装",
        items="装备栏",
        shop="商店",
        plan="阵容方向",
    )
    for event in report["samples"]:
        before = event.get("before") or {}
        after = event.get("after") or {}
        changes = []
        for key in event["change"]:
            label = names[key]
            if key in ("gold", "level"):
                label += f" {before[key]} → {after[key]}"
            if key == "items":
                old, new = before[key], after[key]
                if isinstance(old, list) and isinstance(new, list):
                    removed = Counter(map(str, old)) - Counter(map(str, new))
                    added = Counter(map(str, new)) - Counter(map(str, old))
                    label += "".join(" −" + v for v in removed.elements()) + "".join(
                        " ＋" + v for v in added.elements()
                    )
            changes.append(label)
        if event["source"] == "message":
            title = event["topic"] + " · " + event["message"]
            if event.get("reply"):
                changes.append("回复 · " + event["reply"])
        else:
            title = event["intent"]
        elapsed = round(event["t"] * 10)
        t = f"{elapsed//600:02d}:{(elapsed//10)%60:02d}.{elapsed%10}"
        lines.append(
            "| "
            + " | ".join(
                map(
                    safe,
                    (
                        t,
                        event["stage"],
                        title,
                        " ".join(filter(None, before.get("assistant") or [])),
                        "，".join(changes),
                        event["evidence"],
                    ),
                )
            )
            + " |"
        )
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    from .session_paths import D

    print(export(D, D)["counts"])
