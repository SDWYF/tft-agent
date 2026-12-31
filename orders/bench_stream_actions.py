"""Re-read fixed screenshots from a single trial and time pure action compilation.

The initial identities, acted-on cells and the presence of an anvil are annotated.
The task is postcondition prediction, not discovering the human's intentions.
"""

from __future__ import annotations

import json
from math import ceil
from time import perf_counter_ns

from vision.frames import DIR, ROOT, load
from .stream_actions import compile_action, estimate_ms, simulate
from .stream_vision import StreamReader

OUT = ROOT / "outputs" / "离线常驻" / "固定动作"
# Reference labels are the recorded brief, not additional identities inferred from sprites.
NEEKO = "妮蔻"
SETT = "瑟提"
ELISE = "伊莉丝"
SYNDRA = "辛德拉"


def name(tag):
    if isinstance(tag, int):
        return f"live_{tag}.jpg"
    return tag


def unit(n):
    # Only Neeko's empty equipment is needed for her one verified sale.
    return dict(name=n, stars=1, gear=[] if n == NEEKO else None)


# (before, action, after, extra (panel, cell) observations)
GROUPS = [
    (
        {"r4c4": NEEKO, "b1": SETT},
        [
            (
                947325262735,
                dict(op="buy", slot=2, name=ELISE),
                947325279324,
                [(947325279725, "b2")],
            ),
            (947325279725, dict(op="buy", slot=1, name="纳尔"), 947325288485, []),
            (
                947325288485,
                dict(op="move", src="r4c4", dst="r4c3", name=NEEKO),
                947325314512,
                [(947325320459, "r4c3")],
            ),
            (
                947325320459,
                dict(op="move", src="r4c3", dst="r4c4", name=NEEKO),
                947325321067,
                [],
            ),
        ],
    ),
    (
        {"b4": SYNDRA},
        [
            (947325508039, dict(op="buy", slot=4, name=SETT), 947325515343, []),
            (947325515343, dict(op="buy", slot=5, name="纳尔"), 947325515839, []),
            (
                947325515839,
                dict(op="move", src="b1", dst="r1c4", name=SETT),
                947325527347,
                [(947325545493, "r1c4")],
            ),
            (
                947325545493,
                dict(op="swap", src="b4", dst="r4c4", name=SYNDRA, other=NEEKO),
                947325567046,
                [(947325566561, "r4c4"), (947325567045, "b4")],
            ),
        ],
    ),
    (
        {"b7": SYNDRA, "b8": "卡蜜尔"},
        [
            ("trial27.jpg", dict(op="buy", slot=3, name=ELISE), 947325984064, []),
            (
                947325984064,
                dict(op="move", src="b2", dst="r1c3", name=ELISE),
                947325986040,
                [],
            ),
        ],
    ),
    (
        {"b2": "艾克"},
        [
            (
                947326076683,
                dict(op="sell", src="b4", name=NEEKO, stars=1),
                947326101982,
                [],
            ),
            (
                947326101982,
                dict(op="buy", slot=3, name=SETT),
                947326103085,
                [(947326110230, "r1c4")],
            ),
        ],
    ),
]


def fields(s):
    return dict(
        round=s["round"],
        count=s["count"],
        gold=s["gold"],
        level=s["level"],
        shop=s["shop"],
        cells=sorted(s["loc"]),
    )


def timing(ns):
    samples = sorted(ns)
    return {
        "n": len(ns),
        **{
            f"p{percent}_ms": round(samples[ceil(len(ns) * percent / 100) - 1] / 1e6, 5)
            for percent in (50, 95, 99)
        },
    }


def benchmark():
    reader = StreamReader()
    read_ns = []
    cache = {}

    def observe(tag):
        if tag not in cache:
            image = load(DIR / "practice" / name(tag))
            begin = perf_counter_ns()
            cache[tag] = reader.read(image)
            read_ns.append(perf_counter_ns() - begin)
        return cache[tag]

    ledger = {}
    results = []
    inputs = []
    for new_members, operations in GROUPS:
        ledger.update({k: unit(n) for k, n in new_members.items()})
        for before, c, after, checks in operations:
            s = dict(
                observe(before),
                pieces=ledger,
                items=None,
                blocked=["b1"] if "b1" not in ledger else [],
            )
            row = dict(before=name(before), after=name(after), command=c, match=False)
            results.append(row)
            try:
                expected = simulate(s, c)
                row["expected"] = fields(expected)
                inputs.append((s, c))
                ledger = expected["pieces"]
            except ValueError as exc:
                row["blocked"] = str(exc)
                continue
            obs = observe(after)
            row["observed"] = fields(obs)
            panels = []
            for tag, cell in checks:
                d = observe(tag)["detail"]
                p = ledger[cell]
                panels.append(
                    dict(
                        file=name(tag),
                        cell=cell,
                        observed_name=d["name"],
                        observed_stars=d["stars"],
                        match=(d["name"], d["stars"]) == (p["name"], p["stars"]),
                    )
                )
            row.update(
                detail=panels,
                match=obs["ready"]
                and row["expected"] == row["observed"]
                and all(v["match"] for v in panels),
            )
            if before == "trial27.jpg":
                try:
                    simulate(dict(s, gold=0), c)
                except ValueError:
                    row["zero_gold_negative_control"] = "rejected"
                else:
                    row["zero_gold_negative_control"] = "accepted"
    # Preload every template, then time only in-memory command compilation + projection.
    for s, c in inputs:
        compile_action(s, c)
        simulate(s, c)
    ns = []
    for _ in range(100):
        for s, c in inputs:
            start = perf_counter_ns()
            compile_action(s, c)
            simulate(s, c)
            ns.append(perf_counter_ns() - start)
    panels = [panel for row in results for panel in row.get("detail", [])]
    return dict(
        scope="同局已标定截图回放。已知原始阵容、掉落新增名单、特殊格位、出售前空装、操作指令及右键详情所属格。输出检验动作前后金币、回合、等级、人口、商店、占位和可见的详情，不衡量自主决策、跨局识别或真实输入速度。",
        note="1-3 的捡金币过程未进入交易日志，改用 trial27.jpg 直接读购前余额。部署和补前排最初未即时确认，本次以现有读图器离线复查。",
        cases=len(results),
        matches=sum(r["match"] for r in results),
        panel_cases=len(panels),
        panel_matches=sum(p["match"] for p in panels),
        timing_scope="读取时延为常驻读图器首次处理各不同截图，排除磁盘与解码。动作时延为已读局面、同一进程、逐条调用 compile_action 和 simulate，排除图片、启动、模型、鼠标、网络、动画与等待。重复 100 次仅用于计时，不扩大正确性样本。",
        reader=timing(read_ns),
        compile_and_simulate=timing(ns) if ns else None,
        planning_only=dict(
            note="以下为排期预算，非实测时延。",
            ms_by_action={c["op"]: estimate_ms(c, s) for s, c in inputs},
        ),
        rows=results,
    )


if __name__ == "__main__":
    result = benchmark()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "动作回放.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        {
            k: v
            for k, v in result.items()
            if k not in ("rows", "scope", "note", "timing_scope", "planning_only")
        }
    )
    for row in result["rows"]:
        if not row["match"]:
            print(row)
