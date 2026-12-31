"""离线复盘第二局，只读本目录三份文本日志。标准库，无音视频、窗口或输入依赖。"""

from __future__ import annotations

import csv
import io
import json
import math
import re
import statistics
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parents[1] / "outputs" / "第二局实录"
STAGE = re.compile(r"^[1-9]\d*-\d+$")
STOPS = (
    "新回合",
    "三选一",
    "结算",
    "战斗结束",
    "试炼结束",
    "通关",
    "对局结束",
    "最终结算",
)


def read_logs():
    # 只读一次已写入的行。录制中允许末行尚未完成，历史坏行必须报告。
    notes = []
    for attempt in range(5):
        try:
            meta = json.loads((HERE / "trial_b.json").read_text(encoding="utf-8"))
            break
        except (OSError, json.JSONDecodeError):
            if attempt == 4:
                raise
            time.sleep(0.05)
    origin = meta["wall"] + 8.0
    meta["timeline_origin"] = origin

    def lines(file, key):
        rows = []
        with (HERE / file).open("rb") as stream:
            data = stream.read()
        for number, line in enumerate(data.splitlines(), 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line.decode("utf-8"))
            except (UnicodeError, json.JSONDecodeError):
                if not meta.get("closed") and data.endswith(line):
                    notes.append(f"{file} 最后一行仍在写入，暂时略过。")
                    break
                raise
            if row[key] >= origin:
                rows.append(dict(row, t=row[key] - origin))
        return sorted(rows, key=lambda x: x["t"])

    return (
        meta,
        lines("actions.jsonl", "wall"),
        lines("captions.jsonl", "changed"),
        notes,
    )


def stamp(seconds):
    if seconds is None:
        return "—"
    mm, ms = divmod(round(seconds * 1000), 60000)
    return f"{mm:02d}:{ms / 1000:06.3f}"


def segment_batches(actions, origin):
    batches = []
    current = None
    for x in actions:
        if x["kind"] == "batch":
            if current is not None:
                current.update(end=x["t"], incomplete=True)
            order = x["order"]
            sent = order.get("sent", x["wall"]) - origin
            current = dict(
                t=x["t"], sent=min(x["t"], sent), end=None, ops=order.get("actions", [])
            )
            batches.append(current)
        elif current is not None and x.get("label") in ("待复核", "批次完成"):
            current["end"] = x["t"]
            current = None
    return batches


def windows(lo, hi, spans):
    """覆盖区间取并集，另给出区间之间的空档。"""
    gaps, cursor = [], lo
    for a, b in sorted(spans):
        a, b = max(lo, a), min(hi, b)
        if b <= a:
            continue
        if a > cursor:
            gaps.append((cursor, a))
        cursor = max(cursor, b)
    if cursor < hi:
        gaps.append((cursor, hi))
    return hi - lo - sum(b - a for a, b in gaps), gaps


def timeline(meta, actions, captions, notes):
    obs = [x for x in actions if x["kind"] == "observation"]
    pre = [x for x in obs if x["label"] == "战前"]
    batches = segment_batches(actions, meta.get("timeline_origin", meta["wall"]))
    fights = [
        x
        for x in captions
        if x["kind"] == "fight"
        and "开战" in x.get("title", "开战")
        and STAGE.fullmatch(x.get("stage") or "")
    ]
    # 战前观测与开战字幕通常相差 1 毫秒。只有缺失字幕时才用相邻战前观测。
    for o in pre:
        stage = o["s"].get("round")
        if stage and not any(abs(f["t"] - o["t"]) < 1 for f in fights):
            fights.append(
                dict(t=o["t"], stage=stage, headline="开战字幕缺失", fallback=True)
            )
    # 重试可能再次发出同关开战字幕。若尚无战后观测，只保留最新的开战点。
    unique = {}
    for f in sorted(fights, key=lambda x: x["t"]):
        stage = f["stage"]
        if stage in unique:
            notes.append(f"{stage} 有重复开战记录，仅采用最后一条。")
        unique[stage] = f
    fights = sorted(unique.values(), key=lambda x: x["t"])
    beginnings = [
        x["t"]
        for x in actions + captions
        if STAGE.fullmatch(x.get("stage") or x.get("s", {}).get("round") or "")
    ]
    if not fights:
        return []
    starts = min(beginnings) if beginnings else fights[0]["t"]
    rows = []
    signals = [(x["t"], x["label"]) for x in obs if x["label"] in STOPS]
    signals += [
        (x["t"], "结束字幕")
        for x in captions
        if x["kind"] == "done"
        or (
            x["kind"] in ("end", "finish", "victory", "defeat", "complete")
            and re.search("通关|胜利|失败|结束|结算|完成试炼", x.get("title", ""))
        )
    ]
    signals.sort()
    if len(fights) > 30:
        notes.append("开战关卡数量超过 30，请检查是否混入其他局。")
    for j, f in enumerate(fights):
        stage, fire = f["stage"], f["t"]
        following = fights[j + 1]["t"] if j + 1 < len(fights) else math.inf
        end, signal = next(
            ((t, label) for t, label in signals if fire < t < following), (None, "")
        )
        if starts is None or starts > fire:
            notes.append(f"{stage} 缺失上轮返回观测，本关备战耗时留空。")
        before = next((x["s"] for x in reversed(pre) if abs(x["t"] - fire) < 1), {})
        row = {
            "关卡": stage,
            "备战起点": stamp(starts),
            "开战": stamp(fire),
            "战后观测": stamp(end),
            "战后依据": signal or "未见返回",
            "备战秒": None,
            "批内处理秒": None,
            "传输秒": None,
            "待操作秒": None,
            "战斗等待秒": None if end is None else end - fire,
            "首个非空批次接单秒": None,
            "最长待操作秒": None,
            "最长空档起点": None,
            "批次": None,
            "空批": None,
            "动作回执": None,
            "异常": None,
            "异常原因": "",
            "拾取路线段": None,
            "跨关自动段": None,
            "有并行建议段": None,
            "拾取移动秒": None,
            "余额上升段": None,
            "余额不变段": None,
            "余额下降段": None,
            "余额未知段": None,
            "自动复核剩余掉落": None,
            "战前等级": before.get("level", f.get("level")),
            "上场数": before.get("count"),
            "战前金币": before.get("gold", f.get("gold")),
            "决策摘要": f.get("headline", ""),
            "开战依据": "战前观测" if f.get("fallback") else "开战字幕",
        }
        if starts is not None and starts <= fire:
            events = [x for x in actions if starts <= x["t"] < fire]
            local = [x for x in batches if starts <= x["t"] < fire]
            spans = [
                x
                for x in batches
                if x["t"] < fire and (x["end"] is None or x["end"] > starts)
            ]
            missing = any(x.get("incomplete") for x in spans)
            active, _ = windows(
                starts, fire, [(x["t"], x["end"] or fire) for x in spans]
            )
            occupied, gaps = windows(
                starts, fire, [(x["sent"], x["end"] or fire) for x in spans]
            )
            if missing:
                notes.append(f"{stage} 批次缺结束记录，分项耗时留空。")
            else:
                first, last = max(gaps, key=lambda p: p[1] - p[0], default=(0, 0))
                row.update(
                    批内处理秒=active,
                    传输秒=max(0, occupied - active),
                    待操作秒=max(0, fire - starts - occupied),
                    最长待操作秒=last - first,
                    最长空档起点=stamp(first) if last else None,
                )
            walks = [x for x in events if x["kind"] == "walk"]
            errors = [x for x in events if x["kind"] == "error"]
            changes = [
                x["gold_out"] - x["gold_in"]
                for x in walks
                if all(isinstance(x.get(k), int) for k in ("gold_in", "gold_out"))
            ]
            loot = [
                x["s"].get("drops")
                for x in events
                if x.get("label") == "战利品复核"
                and any(
                    b["t"] < starts <= x["t"] <= (b["end"] or fire) and "go" in b["ops"]
                    for b in spans
                )
            ]
            row.update(
                备战秒=fire - starts,
                批次=len(local),
                空批=sum(not x["ops"] for x in local),
                首个非空批次接单秒=next(
                    (x["t"] - starts for x in local if x["ops"]), None
                ),
                动作回执=sum(x["kind"] == "result" and x["op"] != "go" for x in events),
                异常=len(errors),
                异常原因=" / ".join(str(x.get("why", "")) for x in errors),
                拾取路线段=len(walks),
                跨关自动段=sum(
                    any(
                        x["t"] < starts <= w["t"] <= (x["end"] or fire)
                        and "go" in x["ops"]
                        for x in spans
                    )
                    for w in walks
                ),
                有并行建议段=sum(
                    isinstance(x.get("overlap"), dict)
                    and bool(x["overlap"].get("summary"))
                    for x in walks
                ),
                拾取移动秒=sum(x["elapsed"] for x in walks),
                余额上升段=sum(d > 0 for d in changes),
                余额不变段=changes.count(0),
                余额下降段=sum(d < 0 for d in changes),
                余额未知段=len(walks) - len(changes),
                自动复核剩余掉落=len(loot[-1])
                if loot and isinstance(loot[-1], list)
                else None,
            )
        rows.append(row)
        starts = end
    return rows


def pretty(value):
    if isinstance(value, float):
        return f"{value:.2f}"
    return "—" if value is None else str(value).replace("|", "／").replace("\n", " ")


def report(meta, rows, actions, notes):
    ready = [r for r in rows if r["备战秒"] is not None]
    timed = [r for r in ready if r["待操作秒"] is not None]
    battles = [r["战斗等待秒"] for r in rows if r["战斗等待秒"] is not None]

    def total(field):
        return sum(r[field] or 0 for r in rows)

    def spread(values):
        if not values:
            return "暂无样本"
        p90 = sorted(values)[math.ceil(len(values) * 0.9) - 1]
        return f"中位 {statistics.median(values):.2f} 秒，P90 {p90:.2f} 秒，样本 {len(values)}"

    elapsed = max(0, meta["frames"] / meta["fps"] - 8.0)
    state = "录制已关闭" if meta.get("closed") else "录制中，当前为阶段快照"
    summary = [
        f"# 第二局试炼复盘 · 已记录 {len(rows)}/30 关开战",
        "",
        f"{state}。扣除开头 8 秒，按录制帧计 {stamp(elapsed)}。找到 {len(battles)} 次战后观测。"
        "只列已有开战记录的关卡，胜负以结算为准。[逐关 CSV](第二局时间轴.csv)",
        "",
    ]
    if not rows:
        return "\n".join(summary + ["尚未找到战前观测或开战字幕。"])
    measured = sum(r["备战秒"] for r in timed)
    waits = total("待操作秒")
    blanks = total("空批")
    n = total("批次") - blanks
    errors = Counter(x.get("why", "未知异常") for x in actions if x["kind"] == "error")
    summary += [
        "## 时间用在哪里",
        "",
        f"- 战斗等待合计 {sum(battles):.2f} 秒，{spread(battles)}。",
        f"- 备战合计 {total('备战秒'):.2f} 秒，{spread([r['备战秒'] for r in ready])}。",
        f"- 可完整拆分的 {len(timed)} 关备战共 {measured:.2f} 秒。其中批内处理 {total('批内处理秒'):.2f} 秒，"
        f"传输 {total('传输秒'):.2f} 秒，待操作 {waits:.2f} 秒。"
        + (f"待操作占 {100 * waits / measured:.1f}%。" if measured else ""),
        f"- 接收 {n} 个非空批次、{blanks} 个空批次，记录 {total('动作回执')} 条非开战动作回执。"
        + (f"每个非空批次平均 {total('动作回执') / n:.2f} 条回执。" if n else ""),
        f"- 从备战起点到首个非空批次接单，{spread([r['首个非空批次接单秒'] for r in ready if r['首个非空批次接单秒'] is not None])}。"
        "其中可能已经在自动捡球。",
        "",
        "## 优先复核的空档",
        "",
        "| 关卡 | 最长空档起点 | 空档秒 | 该关待操作秒 | 异常数 | 开战时的决策摘要 |",
        "|---|---|---:|---:|---:|---|",
    ]
    for r in sorted(timed, key=lambda r: -r["最长待操作秒"])[:5]:
        summary.append(
            "| "
            + " | ".join(
                pretty(r[k])
                for k in [
                    "关卡",
                    "最长空档起点",
                    "最长待操作秒",
                    "待操作秒",
                    "异常",
                    "决策摘要",
                ]
            )
            + " |"
        )
    review = [r for r in ready if r["自动复核剩余掉落"] is not None]
    residual = [r["关卡"] for r in review if r["自动复核剩余掉落"]]
    summary += [
        "",
        "先看这些空档前是否正等待强化、装备或异常复核，再判断相邻短批次能否合并。表中每关只列最长一段，不承诺这些时间都能省下。",
        "",
        "## 拾取与异常",
        "",
        f"已开战关卡的备战期记录 {total('拾取路线段')} 段走位，共 {total('拾取移动秒'):.2f} 秒。"
        f"其中跨关自动处理 {total('跨关自动段')} 段，带并行建议摘要 {total('有并行建议段')} 段。"
        f"走位前后金币读数上升 {total('余额上升段')} 段、不变 {total('余额不变段')} 段、下降 {total('余额下降段')} 段、缺失 {total('余额未知段')} 段。"
        "读取变化可能受动画、误读或其他掉落影响。未涨金也可能获得道具或弈子。",
        "",
        f"有 {len(review)} 关记录了自动拾取后的掉落复核，其中 {len(residual)} 关仍检出目标。"
        + (
            "建议回看 " + "、".join(residual) + "，核对是否有必要改路线。"
            if residual
            else ""
        ),
        "",
        f"日志中共 {sum(errors.values())} 条异常，已归入开战前时段 {total('异常')} 条。异常可能发生在动作已经生效后。",
    ]
    summary.extend(
        f"- {count} 次，{pretty(why)}。" for why, count in errors.most_common()
    )
    summary += [
        "",
        "## 逐关时间轴",
        "",
        "| 关卡 | 备战开始 | 开战 | 战后观测 | 备战秒 | 其中待操作秒 | 战斗等待秒 | 批次 | 拾取段 | 异常 |",
        "|---|---|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for r in rows:
        summary.append(
            "| "
            + " | ".join(
                pretty(r[k])
                for k in [
                    "关卡",
                    "备战起点",
                    "开战",
                    "战后观测",
                    "备战秒",
                    "待操作秒",
                    "战斗等待秒",
                    "批次",
                    "拾取路线段",
                    "异常",
                ]
            )
            + " |"
        )
    summary += [
        "",
        "## 计时口径",
        "",
        "- 时码为分、秒和毫秒，从 trial_b.json 的 wall 加 8 秒起算。P90 取升序中第 ⌈0.9 × 样本数⌉ 项。时长按 frames / fps 减 8 秒折算，时码对齐第二局成片。未查看音视频。",
        "- 战斗等待从开战字幕至下次新回合、三选一或结束信号，含切场和读图延迟。缺字幕时参考战前观测。缺战后证据留空，录制停止时刻不能代替战斗结束。",
        "- 备战从上次战后观测至本次开战。首关从首次明确关卡的日志算起。强化或选装按实际时间归入接下来的备战，即使仍挂着上一关编号。",
        "- 批内处理按接单至批次完成或待复核的区间取并集，仅计与备战重叠的部分。传输按发送至接单计算，先扣批内重叠。剩余时间记作待操作，含决策、外部读取及等待输入。不能当作纯模型耗时。",
        "- 动作回执只数 result 且排除 go。单次 walk 指一段路线，多段可能只对应一条动作回执。移动、并行建议和异常复核已包含在相关区间内，不再相加。",
    ]
    summary.extend("- " + note for note in notes)
    return "\n".join(summary) + "\n"


def main():
    meta, actions, captions, notes = read_logs()
    rows = timeline(meta, actions, captions, notes)
    md = report(meta, rows, actions, notes)
    csvbuf = io.StringIO(newline="")
    writer = csv.DictWriter(
        csvbuf, fieldnames=list(rows[0]) if rows else ["关卡", "开战"]
    )
    writer.writeheader()
    for r in rows:
        writer.writerow(
            {name: f"{v:.3f}" if isinstance(v, float) else v for name, v in r.items()}
        )
    OUT.mkdir(parents=True, exist_ok=True)
    for name, body in [("第二局时间轴.csv", csvbuf.getvalue()), ("第二局复盘.md", md)]:
        (OUT / name).write_text(body, encoding="utf-8", newline="")
    print(
        f"{len(rows)} 关开战，{sum(r['战斗等待秒'] is not None for r in rows)} 次战后观测，已写入 {OUT}"
    )


if __name__ == "__main__":
    main()
