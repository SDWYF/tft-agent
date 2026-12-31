"""Run from the project root with python -B -m work.sweep.replay."""

from vision.frames import ROOT, load, img
from orders.trial_reader import resize
from orders.stream_loot import objects
import cv2
import numpy as np
import json
from orders.test_sweep import ORB_CASES, COINS, EMPTY, OVERLAYS, REFERENCES
from orders.stream_vision import StreamReader
from orders.stream_plans import _clearance, loot
from orders.sweep import waypoints, detect_loot
from math import hypot
import time


folder = ROOT / "work" / "match"
work = ROOT / "work" / "sweep"
work.mkdir(exist_ok=True)
ps = sorted(folder.glob("*.jpg"))


def f(i):
    return resize(load(ps[i]))


sreader = StreamReader()
rows = []
proposals = {}
for kind, group in [
    ("blue", ORB_CASES),
    ("coin", [(k, []) for k in COINS]),
    ("empty", [(k, []) for k in EMPTY]),
    ("overlay", [(k, []) for k in OVERLAYS]),
    ("reference", REFERENCES),
]:
    for name, labels in group:
        p = folder / f"{name}.jpg"
        frame = load(p)
        obs = sreader.read(frame, panel=False)
        old = objects(frame, dict(obs, votes=5))
        prev = loot(
            dict(
                obs,
                **old,
                mode="trial",
                phase="prepare",
                ready=True,
                confirmed=True,
                remaining_ms=30000,
                off=[],
                round="2-1",
            )
        )
        old_path = prev[0]["steps"][0]["route"] if prev else []
        new = detect_loot(frame, obs)
        t = time.perf_counter()
        route = waypoints(frame, obs)
        ms = round(1000 * (time.perf_counter() - t), 3)
        proposals[ps.index(p)] = {"points": route, "scan": new}

        def metric(d, r):
            seen = [q for q in d["drops"] if q["kind"] == "blue"]
            risks = [
                q
                for q in r
                if any(
                    hypot(q[0] - x, q[1] - y) <= radius
                    for x, y, radius in new["obstacles"]
                )
            ]
            return dict(
                avatar=d["avatar"],
                route=r,
                overlap=risks,
                orb_hits=sum(
                    any(hypot(q["x"] - x, q["y"] - y) <= 24 for q in seen)
                    for x, y in labels
                ),
                distances=[
                    [
                        round(_clearance(u, v, (x, y)), 2)
                        for u, v in zip([d["avatar"]] + r, r)
                    ]
                    for x, y in labels
                ],
                coins=sum(q["kind"] == "coin" for q in d["drops"]),
            )

        rows.append(
            dict(
                file=p.name,
                kind=kind,
                labels=labels,
                old=metric(old, old_path),
                new=metric(new, route),
                waypoints_ms=ms,
            )
        )
stats = {}
for kind in ("blue", "coin", "empty", "overlay", "reference"):
    rr = [x for x in rows if x["kind"] == kind]
    stats[kind] = dict(frames=len(rr), targets=sum(len(x["labels"]) for x in rr))
    for algo in ("old", "new"):
        dd = [r[algo] for r in rr]
        distances = [x for a in dd for x in a["distances"]]
        stats[kind][algo] = dict(
            avatars=sum(bool(z["avatar"]) for z in dd),
            routed_frames=sum(bool(z["route"]) for z in dd),
            endpoints=sum(len(z["route"]) for z in dd),
            inside_new_exclusions=sum(len(z["overlap"]) for z in dd),
            orb_hits=sum(z["orb_hits"] for z in dd),
            coin_frames=sum(z["coins"] > 0 for z in dd),
            within_px={
                str(m): sum(min(ds, default=999) < m for ds in distances)
                for m in (40, 60, 75)
            },
            twice_within_75=sum(sum(v < 75 for v in ds) > 1 for ds in distances),
        )
print(json.dumps(stats, ensure_ascii=False))
ms = [z["waypoints_ms"] for z in rows if z["kind"] in ("blue", "coin")]
timing = {str(q): round(float(np.percentile(ms, q)), 2) for q in (50, 95)}
print("timing", timing)
report = dict(
    scope="同局截图，非盲测。蓝球为人工复核的目标中心，金币只看有无候选，不推断金额。旧方案将地图票数和普通局赛程门槛统一放行，仅比较检测与路径。两版均使用同一帧的血条定位。",
    limitations="路线距离按屏幕直线段到人工球心取最小值。障碍重叠用新版同一组禁点圆衡量，不代表游戏中实际碰撞。测试不操作游戏，不含到账验证。",
    timing_ms=timing,
    summary=stats,
    cases=rows,
)
(work / "comparison.json").write_text(
    json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
)


def proof(ids, record, name="proof", cols=2, w=554):
    rows = []
    for i in ids:
        d = record[i]
        a = f(i)
        if d["scan"]["avatar"]:
            prev = d["scan"]["avatar"]
            for p in d["points"]:
                cv2.arrowedLine(a, prev, p, (0, 0, 0), 7, tipLength=0.08)
                cv2.arrowedLine(a, prev, p, (25, 250, 250), 3, tipLength=0.08)
                cv2.circle(a, p, 17, (17, 32, 247), -1)
                prev = p
        for z in d["scan"]["drops"]:
            cv2.circle(a, (z["x"], z["y"]), 39, (0, 220, 25), 3)
        a = cv2.resize(
            a[90:825, 343:1657], (w, round(w * 0.54)), interpolation=cv2.INTER_AREA
        )
        cv2.putText(a, str(i), (2, 18), 0, 0.6, (0, 20, 255), 2)
        rows.append(a)
    img(
        work / (name + ".jpg"),
        np.vstack([np.hstack(rows[j : j + cols]) for j in range(0, len(ids), cols)]),
    )


# Use stable filenames even if later sessions add other captures.
review = [
    "947328389295",
    "947328468470",
    "947328535475",
    "947328622834",
    "947328784131",
    "947328941883",
    "947329348739",
    "947329487860",
    "947329881930",
    "947330388879",
    "947330716593",
    "947330868564",
]
proof(
    [ps.index(folder / (name + ".jpg")) for name in review], proposals, "paths", 3, 484
)
