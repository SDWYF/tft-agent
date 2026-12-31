"""Reproducible local benchmark of the offline reader. No desktop I/O."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from time import perf_counter_ns
import json

import numpy as np
from vision.frames import DIR, ROOT, SOURCES, get, load, read
from .stream_vision import StreamReader, iter_frames, _bank, _video_bank
from .trial_reader import BASE
from .video_stream import STATES

OUT = ROOT / "outputs" / "离线常驻" / "视觉"


def elapsed(start):
    return round((perf_counter_ns() - start) / 1e6, 3)


def latency(ms):
    return dict(
        n=len(ms),
        mean_ms=round(float(np.mean(ms)), 3),
        p50_ms=round(float(np.percentile(ms, 50)), 3),
        p95_ms=round(float(np.percentile(ms, 95)), 3),
        max_ms=round(max(ms), 3),
    )


def measure(r, source, **kw):
    r.reset()
    t0 = perf_counter_ns()
    rows = []
    for idx, pts, f in iter_frames(source, **kw):
        now = perf_counter_ns()
        state = r.read(f)
        took = elapsed(now)
        rows.append(dict(index=idx, pts=round(pts, 6), ms=took, state=state))
    total = elapsed(t0)
    return dict(
        latency=latency([x["ms"] for x in rows]),
        source_and_read_ms=total,
        including_io_fps=round(1000 * len(rows) / total, 2),
        stats=r.stats(),
    ), rows


def trial(r):
    paths = sorted(BASE.glob("trial*.jpg")) + sorted(BASE.glob("live_*.jpg"))
    stats, rows = measure(r, paths)
    # Test expectations frozen earlier in orders/test_trial_live.py. Do not
    # score all 84 against legacy predictions as if they were truth.
    positive = {
        3: ("1-1", 0),
        15: ("1-1", 1),
        18: ("1-2", 1),
        23: ("1-2", 2),
        25: ("1-3", 2),
        28: ("1-3", 3),
        29: ("1-4", 3),
    }
    negative = {1, 2, 9, 10, 21, 31}
    names = {6: "妮蔻", 16: "瑟提", 17: "妮蔻", 15: None, 34: "瑟提"}
    legacy = []
    diff = []
    status = Counter()
    for path, row in zip(paths, rows, strict=True):
        s = row["state"]
        row["file"] = path.name
        # Screenshot ordinals are just list indices, not video timestamps.
        row.pop("pts")
        f = load(path)
        now = perf_counter_ns()
        base = _bank().read(f, panel=True)
        legacy.append(elapsed(now))
        mismatch = [k for k in base if k != "detail" and base[k] != s[k]]
        if base["detail"]["name"] != s["detail"]["name"]:
            mismatch.append("detail.name")
        if mismatch:
            diff.append(dict(file=path.name, differences=mismatch))
        if path.name.startswith("trial"):
            i = int(path.stem[5:])
            if i in positive:
                status["prepare_targets"] += 1
                status["prepare_correct"] += int(
                    s["ready"] and (s["round"], s["count"]) == positive[i]
                )
            if i in negative:
                status["stop_targets"] += 1
                status["stop_correct"] += int(not s["ready"])
            if i in names:
                kind = "detail" if names[i] else "no_detail"
                status[kind + "_targets"] += 1
                status[kind + "_correct"] += int(s["detail"]["name"] == names[i])
    return dict(
        **stats,
        legacy=latency(legacy),
        legacy_differences=diff,
        checks=dict(status),
        rows=rows,
    )


def stream(r, hd=False):
    folder, suffix = ("hd", "_1080p") if hd else ("sources", "")
    path = DIR / folder / (SOURCES["E"] + suffix + ".mp4")
    m, rows = measure(r, path, start_s=2079, duration_s=3)
    states = []
    for index, gold, cards in STATES:
        hit = [
            j
            for j, x in enumerate(rows, 1)
            if x["state"]["gold"] == gold and x["state"]["shop"] == cards
        ]
        first = next((j for j in hit if j + 1 in hit), None)
        states.append(
            dict(ref480_frame=index, gold=gold, shop=cards, first_of_two=first)
        )
    return dict(
        **m,
        video=path.name,
        stable_states=states,
        incomplete=sum(
            "?" in x["state"]["shop"] or x["state"]["gold"] is None for x in rows
        ),
        rows=rows,
    )


def scored(r, records):
    r.reset()
    out = []
    checks = Counter()
    for id_, ref, f in records:
        obs = r.read(f)
        row = {k: obs[k] for k in ("gold", "shop", "level", "round", "phase", "count")}
        out.append(dict(id=id_, reference=ref, observed=row))
        if ref["shop"] is None:
            checks["absent_targets"] += 1
            checks["absent_rejected"] += int(
                row["shop"] == ["?"] * 5 and row["gold"] is None
            )
            continue
        checks["shops"] += 1
        exact = row["shop"] == ref["shop"]
        checks["shop_exact"] += int(exact)
        for got, want in zip(row["shop"], ref["shop"], strict=True):
            checks["slots"] += 1
            checks[
                "slot_unknown"
                if got == "?"
                else "slot_correct"
                if got == want
                else "slot_wrong"
            ] += 1
        if ref.get("gold") is not None:
            checks["gold_targets"] += 1
            checks["gold_correct"] += int(row["gold"] == ref["gold"])
            checks["gold_wrong"] += int(
                row["gold"] is not None and row["gold"] != ref["gold"]
            )
            checks["both"] += int(exact and row["gold"] == ref["gold"])
    return dict(checks=dict(checks), rows=out)


def benches(r):
    # Imported only in the evaluator. References never reach StreamReader.
    from .check_watch import POINTS, reference

    rows = []
    for code, t, field, bench, gold in POINTS:
        _, pts, f = next(get(code, [t]))
        s = r.read(f)
        keys = sorted(reference(field, bench))
        got = sorted(s["loc"])
        rows.append(
            dict(
                code=code,
                time=t,
                pts=pts,
                gold=gold,
                observed_gold=s["gold"],
                expected=keys,
                observed=got,
                off=s["off"],
                exact=keys == got and not s["off"],
            )
        )
    return dict(samples=len(rows), bar_exact=sum(x["exact"] for x in rows), rows=rows)


def main():
    r = StreamReader()
    warm = {}
    for mode in ("trial", "standard"):
        start = perf_counter_ns()
        r.preload(mode)
        warm[mode] = elapsed(start)
    out = {
        "startup_ms": warm,
        "trial": trial(r),
        "video480": stream(r),
        "video1080": stream(r, True),
    }
    labels = read(Path(__file__).with_name("holdout_shop.json"))
    samples = get("E", [1155 + 87 * x["id"] for x in labels])
    out["E"] = scored(
        r,
        (
            (pts, ref, frame)
            for ref, (_, pts, frame) in zip(labels, samples, strict=True)
        ),
    )
    out["A"] = scored(
        r,
        (
            (ref["id"], ref, load(DIR / "holdout" / (ref["id"] + ".png")))
            for ref in read(ROOT / "vision" / "extra_reference.json")
        ),
    )
    out["opening"] = benches(r)
    out["extra_cards"] = sorted(
        _video_bank().shop.portraits.keys() - _bank().shop.portraits.keys()
    )
    OUT.mkdir(exist_ok=True, parents=True)
    (OUT / "视觉基准.json").write_text(
        json.dumps(out, ensure_ascii=False, allow_nan=False, indent=2) + "\n",
        encoding="utf-8",
    )
    a = out["trial"]
    lines = [
        "# 连续视觉离线复算",
        "",
        "仅读取项目下的截图和本地视频。未连接游戏窗口。结果详见[逐帧读数](视觉基准.json)。",
        "",
        "| 输入 | 帧数 | 单帧中位数 | 单帧 P95 | 含本地读盘和解码的处理速度 |",
        "|---|---:|---:|---:|---:|",
    ]
    for group, name in [
        ("trial", "试炼截图"),
        ("video480", "E 段 480p，30 fps"),
        ("video1080", "E 段 1080p，60 fps"),
    ]:
        m = out[group]
        timings = m["latency"]
        lines.append(
            f"| {name} | {timings['n']} | {timings['p50_ms']:.2f} ms | {timings['p95_ms']:.2f} ms | {m['including_io_fps']} 帧/秒 |"
        )
    c = a["checks"]
    lines += [
        "",
        f"本次先加载试炼模板 {warm['trial']:.0f} ms，再补充标准录像模板 {warm['standard']:.0f} ms。"
        "预热独立计时，单帧列只含视觉读取，末列另含打开文件、定位及解码。使用已有本地模板缓存。"
        "这些时间均不含策略、鼠标、动画或客户端响应。视频在处理时没有按原始帧率等待。",
        "",
        f"试炼同局样本共 {a['latency']['n']} 帧，与原读取器主要字段和详情姓名不一致的帧数为 {len(a['legacy_differences'])}。"
        f"原读取器均值 {a['legacy']['mean_ms']:.2f} ms，新读取器均值 {a['latency']['mean_ms']:.2f} ms。"
        f"按已有单测复核，有效回合及人口 {c['prepare_correct']}/{c['prepare_targets']}，应停帧 {c['stop_correct']}/{c['stop_targets']}，"
        f"有姓名详情 {c['detail_correct']}/{c['detail_targets']}，无详情 {c['no_detail_correct']}/{c['no_detail_targets']}。"
        "包含标定帧，一致性不能换算为新对局正确率。",
        "",
        "## 已有标注对照",
        "",
    ]
    for group, name in [("E", "E 录像每 87 秒取样"), ("A", "A 另局截图")]:
        h = out[group]["checks"]
        lines += [
            f"- {name}，整排正确 {h['shop_exact']}/{h['shops']}，槽位正确 {h['slot_correct']}/{h['slots']}，"
            f"拒识 {h.get('slot_unknown', 0)} 格，误报 {h.get('slot_wrong', 0)} 格。"
        ]
    e = out["E"]["checks"]
    o = out["opening"]
    lines += [
        f"- E 金额正确 {e['gold_correct']}/{e['gold_targets']}，金额与整排同时正确 {e['both']}/{e['gold_targets']}，"
        f"无商店时完整拒识 {e['absent_rejected']}/{e['absent_targets']}。",
        f"- B、E 已核对开局时点，血条位置集合完全一致 {o['bar_exact']}/{o['samples']}。此处不评价场上身份。",
    ]
    for group in ["video480", "video1080"]:
        v = out[group]
        hits = sum(x["first_of_two"] is not None for x in v["stable_states"])
        lines += [
            f"- {group} 连续 2079 至 2082 秒，已有七组商店与余额中有 {hits} 组能连续两帧读出，"
            f"全片仍有 {v['incomplete']}/{v['latency']['n']} 帧含拒识。"
        ]
    lines += [
        "",
        "沿用已有标注与模板，录像商店库合并两个既有来源，新增卡名为"
        + "、".join(out["extra_cards"])
        + "。"
        "连续片段的部分模板来自同局后段。两个分辨率的时间基不同，不能直接比较帧号。"
        "七组对应初始局面与六次变化，仅评价已标注状态出现过，不评价每一帧的完整准确率。"
        "标准录像始终仅观察。",
        "",
        "复算命令为 `python -X utf8 -B -m orders.check_stream_vision`。",
    ]
    (OUT / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
