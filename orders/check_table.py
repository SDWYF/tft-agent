"""Re-run adaptive video sessions, compare visual shifts and record out-of-sample coverage."""

from __future__ import annotations

import time
from collections import Counter

import cv2
import numpy as np

from vision.frames import ROOT, get, save

from .cross_round import TableReader, run_video
from .engine import validate
from .piece_reader import evaluation_cases

OUT = ROOT / "outputs" / "第五轮" / "联调"
# The last two clips come from a different match straddling the file boundary.
# Neither goes into fitting the portrait, equipment, alignment or HUD modules.
CLIPS = [
    ("开局购买", "E", 1114.6, 1126.0),
    ("跨回合", "B", 2133, 2187),
    ("侦察往返", "B", 2308, 2335),
    ("持装", "E", 1597, 1606),
    ("二星开局", "A", 1873, 1887),
    ("连续挪位", "C", 868, 883),
    ("战斗", "E", 1935, 1945),
    ("另局前段", "A", 3565, 3598),
    ("另局后段", "B", 0, 21),
]


def distort(f):
    yield "原画", f
    yield "偏移", cv2.warpAffine(f, np.float32([[1, 0, 5], [0, 1, -3]]), (852, 480))
    yield "黑边", cv2.copyMakeBorder(f, 7, 11, 13, 17, cv2.BORDER_CONSTANT)
    yield "缩放", cv2.resize(f, (1280, 720), interpolation=cv2.INTER_LINEAR)
    yield "压缩", cv2.imdecode(cv2.imencode(".jpg", f, [cv2.IMWRITE_JPEG_QUALITY, 75])[1], 1)


def perturb(reader):
    rows = []
    counts = {k: Counter() for k in ("原画", "偏移", "黑边", "缩放", "压缩")}
    for code, times, answer in evaluation_cases():
        for t, _, f in get(code, times):
            raw = {}
            for name, x in distort(f):
                norm, hd, probe = reader.locate(x)
                row = counts[name]
                row["frames"] += 1
                ok = (
                    norm is not None
                    and probe["view"]["match"]
                    and probe["hud"]["phase"] == "prepare"
                )
                row["located"] += norm is not None
                row["prepare"] += int(ok)
                result = reader.read(norm, probe) if ok else {}
                state = result.get("candidate")
                labels = {k: p["name"] for k, p in result.get("details", {}).items() if p["name"]}
                row["named"] += len(labels)
                row["correct"] += sum(answer.get(k) == v for k, v in labels.items())
                row["expected"] += len(answer)
                row["exact"] += labels == answer
                row["complete"] += state is not None
                row["wrong_complete"] += state is not None and labels != answer
                summary = dict(
                    hud={k: v for k, v in probe["hud"].items() if k != "evidence"},
                    labels=labels,
                    gold=result.get("gold"),
                    shop=result.get("shop"),
                    state=state,
                )
                raw[name] = summary
                if raw["原画"]["state"] and state:
                    row["both_readable"] += 1
                    row["same_state"] += raw["原画"]["state"] == state
            rows.append(dict(code=code, t=t, expected=answer, results=raw))
    save(OUT / "全流程扰动.json", dict(counts=counts, rows=rows))
    return counts


def single(reader, tag, c, a, b, hd):
    tic = time.perf_counter()
    z = run_video(c, a, b, reader, hd=hd)
    elapsed = time.perf_counter() - tic
    for evt in z["events"]:
        validate(evt["state"])
        assert evt["state"]["confirmed"]
    assert all(not r["readout"] for r in z["samples"] if r["mode"] != "prepare")
    assert all(
        not r["readout"]["candidate"]["confirmed"]
        for r in z["samples"]
        if r["readout"] and r["readout"]["candidate"]
    )
    for mode in ["issue", "confirmed"]:
        for action in (v for v in z["actions"] if v["status"] == mode):
            assert any(
                s["t"] == action["t"] and s["readout"] and s["readout"]["candidate"]
                for s in z["samples"]
            )
    if tag == "侦察往返":
        assert all(s["readout"] is None for s in z["samples"] if 2322 <= s["t"] <= 2329)
    if tag == "战斗":
        assert not z["actions"]
    label = tag + ("1080" if hd else "480")
    save(OUT / (label + ".json"), z)
    summary = dict(
        name=label,
        source=c,
        start=a,
        end=b,
        elapsed=round(elapsed, 2),
        stats=z["stats"],
        stable=len(z["events"]),
        rounds=z["rounds"],
        actions=z["actions"],
        views=z["view_changes"],
    )
    print(
        label,
        summary["stats"]["full"],
        summary["stable"],
        summary["stats"]["actions"],
        round(elapsed, 2),
        flush=True,
    )
    return summary


def main():
    if not __debug__:
        raise RuntimeError("复算需要启用断言")
    OUT.mkdir(parents=True, exist_ok=True)
    r = TableReader(native_parts="ABCE")
    clips = []
    for tag, c, a, b in CLIPS:
        clips.append(single(r, tag, c, a, b, False))
        save(OUT / "运行记录.json", dict(clips=clips, status="running"))
    for tag, c, a, b in CLIPS:
        if tag in ("开局购买", "跨回合", "侦察往返", "持装", "另局前段", "另局后段"):
            clips.append(single(r, tag, c, a, b, True))
            save(OUT / "运行记录.json", dict(clips=clips, status="running"))
    counts = perturb(r)
    print("扰动", counts, flush=True)
    save(OUT / "运行记录.json", dict(clips=clips, status="complete", perturb=counts))


if __name__ == "__main__":
    main()
