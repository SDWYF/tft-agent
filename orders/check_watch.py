"""Rebuild the offline replay evidence. References below are never loaded by watch or Eyes."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import cv2
import numpy as np

from vision.frames import DIR, ROOT, get, img, load, read, save

from .board_vision import BENCH, CELLS, Eyes, detect
from .engine import run
from .video_stream import gray
from .watch import video

DEST = ROOT / "outputs" / "跨帧验证"
# Visual review points. IDs refer to the visible model in each cell, not unique physical copies.
NAMES = {"Z": "佐伊", "B": "贝蕾亚", "K": "凯隐", "C": "卡特琳娜", "E": "伊莉丝"}
POINTS = [
    ("B", 2134, "K", "", 4),
    ("B", 2135, "K", "", 4),
    ("E", 1114.65, "Z", "B", 5),
    ("E", 1115.5, "Z", "BZ", 4),
    ("E", 1115.9, "ZZ", "B", 4),
    ("E", 1116.8, "ZZ", "BE", 3),
    ("E", 1118.1, "ZZ", "BEKCK", 0),
    ("E", 1118.8, "ZZ", "EBKCK", 0),
    ("E", 1119.9, "ZZ", "EKKCB", 0),
    ("E", 1121, "ZZ", "EKKBC", 0),
    ("E", 1122.8, "ZZ", "EKKBC", 0),
    ("E", 1125, "ZZ", "EKKBC", 0),
]
CLIPS = [
    ("神超开局", "E", 1114.6, 1148),
    ("Rain开局", "B", 2133, 2164),
    ("未知弈子", "A", 1873, 1900),
    ("玩家对战", "E", 1935, 1945),
    ("另一局开局", "C", 868, 892),
    ("二阶段换人", "B", 2308.5, 2314),
]


def reference(board, bench):
    return {
        **{f"r4c{i}": NAMES[n] for i, n in enumerate(board, 1)},
        **{f"b{i}": NAMES[n] for i, n in enumerate(bench, 1)},
    }


def variants(f):
    yield "native480", f
    small = cv2.resize(f, (640, 360), interpolation=cv2.INTER_AREA)
    yield "reduced360", cv2.resize(small, (852, 480), interpolation=cv2.INTER_LINEAR)


def resolution(eyes):
    counters = {k: Counter() for k in ("native480", "reduced360")}
    pieces, shops, contact = [], [], []
    for c, t, board, bench, gold in POINTS:
        _, pts, f = next(get(c, [t]))
        expected = reference(board, bench)
        row = dict(part=c, t=t, pts=pts, expected=expected, gold=gold)
        for name, pixels in variants(f):
            hits, off = detect(pixels)
            g = gray(pixels)
            predicted = {}
            for k, (x, y) in hits.items():
                d = eyes.identify(pixels, g, x, y)
                if d["match"] >= 0.57 and d["lead"] >= 0.12 and d["badge"] >= 0.73 and d["clear"]:
                    predicted[k] = d["candidate"]
            count = counters[name]
            count["points"] += 1
            count["occupied"] += len(expected)
            count["bar_hits"] += len(expected.keys() & hits.keys())
            count["bar_extra"] += len(hits.keys() - expected.keys()) + len(off)
            count["bar_exact"] += hits.keys() == expected.keys() and not off
            count["named"] += len(predicted)
            count["name_correct"] += sum(expected.get(k) == n for k, n in predicted.items())
            count["name_exact"] += predicted == expected
            row[name] = dict(bars=hits, off=off, strong=predicted)
        pieces.append(row)
        tile = np.zeros((136, 300, 3), np.uint8)
        tile[20:] = f[253:369, 143:443]
        cv2.putText(tile, f"{c} {pts:.3f} s", (6, 15), 0, 0.48, (230, 230, 230), 1, cv2.LINE_AA)
        contact.append(tile)
    img(
        DEST / "位置核对.png",
        np.vstack([np.hstack(contact[i : i + 3]) for i in range(0, len(contact), 3)]),
    )
    labels = read(Path(__file__).with_name("holdout_shop.json"))
    for label, (t, pts, f) in zip(
        labels, get("E", [1155 + 87 * i for i in range(20)]), strict=True
    ):
        row = dict(part="E", t=t, pts=pts, reference=label)
        for name, pixels in variants(f):
            a = eyes.economy(pixels, gray(pixels))
            row[name] = a
            count = counters[name]
            if label["shop"] is None:
                count["no_shop"] += 1
                count["abstained"] += a["gold"] is None and a["shop"] == ["?"] * 5
                continue
            count["shops"] += 1
            count["shop_exact"] += a["shop"] == label["shop"]
            count["gold_exact"] += a["gold"] == label["gold"]
            count["gold_wrong"] += a["gold"] is not None and a["gold"] != label["gold"]
            count["both"] += a["shop"] == label["shop"] and a["gold"] == label["gold"]
            count["slot_wrong"] += sum(
                x != "?" and x != y for x, y in zip(a["shop"], label["shop"], strict=True)
            )
        shops.append(row)
    save(
        DEST / "分辨率对照.json",
        dict(
            scope="原始480p与缩至360p再还原的同帧。固定阈值、同一模板库，单张不使用跨帧补证。",
            counts=counters,
            pieces=pieces,
            shops=shops,
        ),
    )
    return counters


def phase_test(eyes):
    count = Counter()
    rows = []
    for label in read(ROOT / "vision" / "reference.json"):
        if label["kind"] not in ("准备", "战斗"):
            continue
        f = load(DIR / "frames" / (label["id"] + ".png"))
        hint = eyes.probe(f)
        hits, off = detect(f)
        ok = (
            hint["phase"].startswith("prepare")
            if label["kind"] == "准备"
            else hint["phase"] == "combat_hint"
        )
        count[label["kind"]] += 1
        count[label["kind"] + "匹配"] += ok
        a, b = label["board"], label["bench"]
        if label["kind"] == "准备" and a and "/" in a:
            count["有场上数量"] += 1
            count["场上数量一致"] += sum(k in CELLS for k in hits) == int(a.split("/")[0])
        if label["kind"] == "准备" and type(b) is int:
            count["有备战席数量"] += 1
            count["备战席数量一致"] += sum(k in BENCH for k in hits) == b
        rows.append(
            dict(
                id=label["id"],
                kind=label["kind"],
                round=label["round"],
                hint=hint,
                expected_board=a,
                expected_bench=b,
                bars=hits,
                off=off,
            )
        )
    save(
        DEST / "跨回合范围.json",
        dict(
            scope="既有参考图，其中使用过回合和人口模板。数量一致不保证位置或身份正确。",
            counts=count,
            rows=rows,
        ),
    )
    return count


def compact(r):
    return {k: v for k, v in r.items() if k != "samples"}


def short_trace(r):
    return [(d["status"], d.get("command", {}).get("name")) for d in r["decisions"]]


def check(results):
    e = results["神超开局"]
    assert [x["kind"] for x in e["events"]] == ["initial", "buy", "move", "buy", "reconcile"]
    assert [x["state"]["gold"] for x in e["events"]] == [5, 4, 4, 3, 0]
    assert all(x["state"]["items"] == ["装备拆卸器"] for x in e["events"])
    for event, (board, bench) in zip(
        e["events"],
        [("Z", "B"), ("Z", "BZ"), ("ZZ", "B"), ("ZZ", "BE"), ("ZZ", "EKKBC")],
        strict=True,
    ):
        assert {k: v["name"] for k, v in event["state"]["pieces"].items()} == reference(
            board, bench
        )
    for key in ("神超开局", "截断参考库"):
        r = results[key]
        assert short_trace(r) == [
            ("issue", "佐伊"),
            ("confirmed", None),
            ("issue", "凯隐"),
            ("blocked", None),
        ]
        assert r["decisions"][1]["receipt"]["gold_observed"] == 4
    assert short_trace(results["原策略"])[0] == ("issue", "凯隐")
    assert not any(d["status"] == "confirmed" for d in results["原策略"]["decisions"])
    assert len(results["Rain开局"]["events"]) == 1
    assert results["Rain开局"]["events"][0]["state"]["pieces"]["r4c1"]["name"] == "凯隐"
    for key in ("未知弈子", "玩家对战", "另一局开局", "二阶段换人"):
        assert not results[key]["events"] and not results[key]["decisions"]
    assert not results["玩家对战"]["stats"]["full"]
    assert [x["pieces"] for x in e["hypotheses"][:3]] == [
        reference("ZZ", b) for b in ("BEKCK", "EBKCK", "EKKCB")
    ]
    assert all(not x["confirmed"] for x in e["hypotheses"])
    assert any(
        x.get("possible_purchase") == {"b3": "佛耶戈"}
        for x in results["二阶段换人"]["visible_changes"]
    )
    assert any(
        x.get("possible_purchase") == {"b2": "芸阿娜"}
        for x in results["Rain开局"]["visible_changes"]
    )


def occlusion_test(eyes):
    f = next(get("E", [1114.72]))[2]
    assert eyes.observe(f, eyes.probe(f))["state"] is not None
    output = {}
    for label, (x, y, u, v) in {
        "星标": (228, 261, 237, 273),
        "装备区域": (237, 251, 251, 263),
        "备战席": (260, 311, 316, 366),
        "商店": (210, 410, 661, 478),
        "锁店": (641, 396, 651, 406),
        "场上血条": (225, 259, 270, 308),
        "道具": (5, 118, 22, 134),
        "等级经验": (173, 393, 198, 404),
        "回合": (365, 3, 382, 14),
        "金币": (421, 394, 435, 404),
        "人口": (400, 101, 500, 136),
    }.items():
        pixels = f.copy()
        pixels[y:v, x:u] = 0
        obs = eyes.observe(pixels, eyes.probe(pixels))
        assert obs["state"] is None, label
        output[label] = dict(rect=[x, y, u, v], reasons=obs["issues"])
    return output


def main():
    if not __debug__:
        raise RuntimeError("需要启用断言")
    DEST.mkdir(parents=True, exist_ok=True)
    eyes = Eyes()
    results = {}
    total = Counter()
    for key, c, a, b in CLIPS:
        r = video(c, a, b, eyes)
        save(DEST / (key + ".json"), r)
        results[key] = compact(r)
        total.update({k: r["stats"][k] for k in ("frames", "probes", "full")})
        print(
            key,
            r["stats"]["frames"],
            r["stats"]["probes"],
            r["stats"]["full"],
            short_trace(r),
            flush=True,
        )
    # Same pixels with the optional opening rule disabled, then remove future E exemplars.
    results["原策略"] = compact(video("E", 1114.6, 1117, eyes, dict(opening_pairs=False)))
    results["截断参考库"] = compact(video("E", 1114.6, 1117, Eyes(early_only=True, shop=eyes.shop)))
    check(results)
    first = results["神超开局"]["events"][0]["state"]
    scenario = dict(state=dict(first, rev=0, rolls=0), goal=dict(opening_pairs=True))
    save(DEST / "视觉起点.json", scenario)
    simulated = run(scenario)
    assert simulated["status"] == "stopped" and simulated["log"]
    save(DEST / "独立模拟.json", simulated)
    scale = resolution(eyes)
    phase = phase_test(eyes)
    save(
        DEST / "汇总.json",
        dict(
            total=total,
            clips=results,
            resolution=scale,
            phase=phase,
            occlusions=occlusion_test(eyes),
        ),
    )
    print(total, scale, phase)


if __name__ == "__main__":
    main()
