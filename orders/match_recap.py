"""Read-only analysis of the completed 2026-12-30 solo trial. No game import."""

from __future__ import annotations

import json
from datetime import datetime, timezone, timedelta
from statistics import median
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "work"
D = WORK / "match"
OUT = ROOT / "outputs" / "训练营实战"
ZONE = timezone(timedelta(hours=8))


def read(path):
    return [
        json.loads(s)
        for s in path.read_text(encoding="utf-8").splitlines()
        if s.strip()
    ]


def stamp(s):
    return datetime.fromtimestamp(s, ZONE).strftime("%H:%M:%S")


def main():
    OUT.mkdir(exist_ok=True, parents=True)
    rows = [
        r
        for r in read(D / "events.jsonl")
        if 947328039868 <= int(r["t"]) < 947331033000
    ]
    assert len(rows) == 246
    old = [
        r
        for r in read(WORK / "trial_actions.jsonl")
        if 947327898 < r["at"] < 947328023
    ]
    pulses = [
        r
        for r in read(WORK / "trial_events.jsonl")
        if 947327873 < r["time"] < 947331033
    ]
    start = [r for r in pulses if r["step"] in ("开始战斗", "准备开战")]
    assert len(start) == 30
    before = [r for r in rows if r["action"] == "战前"]
    assert len(before) == 28
    # The first offer on 1-5 interrupted the polling loop. Use the first saved
    # choice image time as an upper bound instead of the later mouse interrupt.
    choice_ts = datetime(2026, 12, 30, 0, 46, 20, tzinfo=ZONE).timestamp()
    finishes = [r["at"] for r in old if r["action"] == "returned"]
    finishes.extend(
        [int(r["t"]) / 1000 for r in rows if r["action"] in ("战后", "特殊阶段")]
    )
    finishes.insert(3, choice_ts)
    assert len(finishes) == 30
    names = [f"{i}-{j}" for i in range(1, 4) for j in range(1, 11)]
    # Consolidate duplicate log lines that describe several checkpoints in one process.
    groups = []
    for r in rows:
        end = int(r["t"]) / 1000
        begin = end - r["ms"] / 1000
        if groups and abs(groups[-1][0] - begin) < 0.14:
            groups[-1] = (min(groups[-1][0], begin), end)
        else:
            groups.append((begin, end))
    report = []
    for index, (stage, entry, finish) in enumerate(
        zip(names, start, finishes, strict=True)
    ):
        a = entry["time"]
        b = finishes[index - 1] if index else None
        assert (not b or b < a) and a < finish
        busy = (
            sum(max(0, min(a, right) - max(b, left)) for left, right in groups)
            if index >= 2
            else None
        )
        pause = [
            r["action"]
            for r in rows
            if b and b <= int(r["t"]) / 1000 < a and r["action"].startswith("暂停")
        ]
        filename = (
            ["open_unit.jpg", "s12_merge.jpg"][index]
            if index < 2
            else before[index - 2]["t"] + ".jpg"
        )
        assert (D / filename).exists()
        report.append(
            dict(
                stage=stage,
                signal=stamp(a),
                returned=stamp(finish),
                frame=filename,
                prep_s=round(a - b, 2) if b else None,
                wait_s=round(finish - a, 2),
                program_s=round(busy, 2) if busy is not None else None,
                outside_s=round(a - b - busy, 2) if busy is not None else None,
                halts=pause,
            )
        )

    def sums(field):
        return round(sum(x[field] or 0 for x in report), 1)

    def top(field):
        return sorted(
            (x for x in report if x[field] is not None),
            key=lambda x: x[field],
            reverse=True,
        )

    timers = [r["time"] for r in start]
    total = round(finishes[-1] - timers[0], 1)
    prep = sums("prep_s")
    stats = dict(
        elapsed_on_client_s=3153,
        measured_s=total,
        between_rounds=29,
        prep_s=prep,
        battle_and_transition_s=sums("wait_s"),
        median_between_s=round(median(x["prep_s"] for x in report[1:]), 2),
        per_stage_prep_s=[
            round(sum(x["prep_s"] or 0 for x in report[i : i + 10]), 1)
            for i in (0, 10, 20)
        ],
        batches=len(groups),
        timed_batches_prep_s=sums("program_s"),
        unattributed_prep_s=sums("outside_s"),
        pauses=sum(r["action"].startswith("暂停") for r in rows),
        slowest=[x["stage"] for x in top("prep_s")[:5]],
    )
    print(stats)
    (OUT / "时序统计.json").write_text(
        json.dumps(dict(stats=stats, rows=report), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    lines = [
        "# 逐关用时与原图",
        "",
        "按北京时间记录，时长单位为秒。准备从上一关结束观测到本关发出开战信号。战斗段截至再次识别备战、选择界面或结算动画，含转场和检测延迟。批内耗时仅覆盖新控制器可用的时间戳，从 1-3 开始。未归属间隔含模型决策、工具启动、另行操作、人工接管及等待等，不能全算模型用时。",
        "",
        "| 关卡 | 开战 | 返回 | 准备 | 批内 | 未归属 | 战斗及过渡 |",
        "|---|---|---|---:|---:|---:|---:|",
    ]
    for r in report:

        def f(n):
            return "—" if n is None else f"{n:.1f}"

        lines.append(
            f"| [{r['stage']}](../../work/match/{r['frame']}) | {r['signal']} | {r['returned']} | {f(r['prep_s'])} | {f(r['program_s'])} | {f(r['outside_s'])} | {f(r['wait_s'])} |"
        )
    lines += [
        "",
        "1-1、1-2 的链接为该关已存的过程图，后续链接为开战前截图。1-4 的切换由首张强化界面截图 post14.jpg 的本地写入时刻估计，存在秒级误差。早期回合读数不稳定，按开战顺序和画面交界校正，未用错误的 1-1 读数替代 1-10。",
        "",
        "[控制器记录](../../work/match/events.jsonl) · [状态条事件](../../work/trial_events.jsonl) · [早期开战回执](../../work/trial_actions.jsonl) · [计算脚本](../../orders/match_recap.py)",
    ]
    (OUT / "逐关用时.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(
        [
            (x["stage"], x["prep_s"], x["program_s"], x["outside_s"])
            for x in top("prep_s")[:6]
        ]
    )


if __name__ == "__main__":
    main()
