"""Rebuild the local action-layer evidence. No video reloads or external calls."""

from __future__ import annotations
from pathlib import Path
from time import perf_counter_ns
from copy import deepcopy
from datetime import datetime
from collections import Counter
import hashlib
import json
import statistics
import unittest
from .engine import run, Session, FIELDS
from .observations import report
from .feedback import audit, Controller
from .rounds import play

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "outputs" / "指令验证"


def read(p):
    return json.loads(p.read_text(encoding="utf-8"))


def store(p, value):
    p.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def measure(case, count):
    data = []
    expected = run(case)
    for _ in range(count):
        begin = perf_counter_ns()
        got = run(case)
        data.append((perf_counter_ns() - begin) / 1000000)
        if got != expected:
            raise RuntimeError("不可复现")
    return {
        "count": count,
        "median_ms": round(statistics.median(data), 3),
        "p95_ms": round(sorted(data)[(count * 95 + 99) // 100 - 1], 3),
    }


def score_sample():
    predictions = read(OUT / "固定间隔预测.json")
    labels = read(HERE / "holdout_shop.json")
    counts = Counter()
    rows = []
    for i, (pred, label) in enumerate(zip(predictions, labels, strict=True)):
        assert pred["id"] == label["id"] == i and pred["time_s"] == 1155 + i * 87
        if label["shop"] is None:
            counts["no_shop"] += 1
            counts["no_shop_abstain"] += pred["shop"] == ["?"] * 5 and pred["gold"] is None
            continue
        counts["shops"] += 1
        shop = pred["shop"] == label["shop"]
        gold = pred["gold"] == label["gold"]
        counts["full_shop_correct"] += shop
        counts["gold_correct"] += gold
        counts["gold_unknown"] += pred["gold"] is None
        counts["both_correct"] += shop and gold
        for a, b in zip(pred["shop"], label["shop"], strict=True):
            kind = "empty" if b == "-" else "card"
            counts[kind] += 1
            counts[kind + "_correct"] += a == b
            counts[kind + "_unknown"] += a == "?"
        rows.append(
            dict(
                id=i,
                time_s=pred["time_s"],
                shop=pred["shop"],
                expected=label["shop"],
                gold=pred["gold"],
                expected_gold=label["gold"],
            )
        )
    assert len(labels) == 20 and counts["shops"] == 15
    store(OUT / "固定间隔复核.json", dict(counts=counts, rows=rows))
    return dict(counts)


def verify_flows(cases):
    tape = read(OUT / "录像扩展" / "stream.json")
    tape["commands"] = [
        dict(op="roll_for", targets={"扎克": 1, "格雷福斯": 1, "约里克": 1}, max_rolls=3)
    ]
    clips = {"连续刷新": tape}
    base = HERE.parent / "data" / "vision_s19" / "receipts"
    clips.update({key: read(base / (key + ".json")) for key in ("B", "E")})
    replays = {name: audit(tape) for name, tape in clips.items()}
    assert all(v["status"] == "done" for v in replays.values())
    store(OUT / "指令回放.json", replays)
    result = play(cases["rounds"])
    assert result["confirmed_steps"] == 24
    store(OUT / "rounds.json", result)
    task, *packets = map(
        json.loads, (HERE / "examples" / "feedback.jsonl").read_text(encoding="utf-8").splitlines()
    )
    actor = Controller(task)
    events = [actor.advance()] + [actor.advance(p) for p in packets]
    assert events[-1]["status"] == "done" and len(events[-1]["log"]) == 2
    store(OUT / "feedback.json", events)
    positions = read(base / "positions.json")
    assert not positions["confirmed"] and positions["final"]["r4c2"] == "佐伊"
    return dict(
        replay_frames=sum(len(t["frames"]) for t in clips.values()),
        replay_actions=dict(
            Counter(row["command"]["op"] for r in replays.values() for row in r["log"])
        ),
        positions=positions["events"],
        rounds_steps=result["confirmed_steps"],
        stream_statuses=[e["status"] for e in events],
        fixed_sample=score_sample(),
    )


def main():
    if not __debug__:
        raise ValueError("请勿在 -O 模式下运行")
    OUT.mkdir(exist_ok=True, parents=True)
    cases = {p.stem: read(p) for p in (HERE / "examples").glob("*.json")}
    tests = unittest.defaultTestLoader.discover(str(HERE), top_level_dir=str(HERE.parent))
    status = unittest.TextTestRunner().run(tests)
    if not status.wasSuccessful():
        raise RuntimeError("独立测试未通过")
    metrics = {
        "time": datetime.now().astimezone().isoformat(timespec="seconds"),
        "unit_tests_passed": status.testsRun,
        "commands": list(FIELDS),
        "examples": {},
        "timing_scope": "Python 本地内存模拟，预热后计时。无模型调用、读屏、真实游戏操作、网络或实际等待。",
    }
    for case in ["search", "formation", "auto", "failure"]:
        task = cases[case]
        result = run(task)
        trace = result["log"]
        if case == "failure":
            assert result["status"] == "blocked" and len(trace) == 2 and result["state"]["rev"] == 1
        else:
            assert result["status"] in ["done", "stopped"] and len(trace) > 0, result
            assert all(r["receipt"] == "confirmed" for r in trace)
            assert all(r["gold_observed"] >= task["goal"]["floor"] for r in trace)
        if case == "auto":
            assert "commands" not in task
            assert not any(r["command"]["op"] == "sell" for r in trace)
            # The next step can see neither the future shops, nor adjudication labels.
            first = trace[0]["command"]
            changes = deepcopy(task)
            changes["shops"] = [["-"] * 5 for _ in range(10)]
            assert run(changes)["log"][0]["command"] == first
        store(OUT / (case + ".json"), result)
        metrics["examples"][case] = dict(
            status=result["status"],
            steps=len(trace),
            receipts=dict(Counter(r["receipt"] for r in trace)),
            start=task["state"]["gold"],
            remaining=result["state"]["gold"],
            reason=result["reason"],
            ops=[r["command"]["op"] for r in trace],
            input_sha256=hashlib.sha256(
                (HERE / "examples" / (case + ".json")).read_bytes()
            ).hexdigest(),
        )
    metrics["timing"] = {
        "search": measure(cases["search"], 100),
        "auto": measure(cases["auto"], 20),
    }
    for extra in (
        {"hp": 0},
        {"game": "JCC"},
        {"unknowns": ["格位未知"]},
        {"stale": True},
        {"stop_requested": True},
    ):
        task = deepcopy(cases["search"])
        task["state"].update(extra)
        check = run(task)
        assert check["status"] == "blocked" and not check["log"]
    task = deepcopy(cases["search"])
    task["goal"]["timeout_ms"] = 0
    assert run(task)["status"] == "blocked" and not run(task)["log"]
    # Property checks under varying budgets and missing feedback.
    n = 0
    for coins in range(15, 46):
        for floor in (0, 10, 20, 30):
            for issue in (
                {},
                {"step": 1, "kind": "no_effect"},
                {"step": 3, "kind": "wrong_gold"},
                {"step": 5, "kind": "phase_change"},
            ):
                task = deepcopy(cases["search"])
                task["state"]["gold"] = coins
                task["goal"]["floor"] = floor
                task["fault"] = issue
                actor = Session(task)
                value = actor.execute(task["commands"])
                confirmed = [r for r in value["log"] if r["receipt"] == "confirmed"]
                assert value["state"]["rev"] == len(confirmed)
                assert value["state"]["gold"] >= min(floor, coins)
                assert all(r["gold_observed"] >= floor for r in confirmed)
                assert len(value["log"]) <= len(confirmed) + 1
                if len(value["log"]) > len(confirmed):
                    assert (
                        value["status"] == "blocked" and value["log"][-1]["receipt"] != "confirmed"
                    )
                n += 1
    metrics["budget_fault_cases"] = n
    metrics["flows"] = verify_flows(cases)
    metrics["receipts_enumerated"] = 750000
    diagnosis = report()
    store(OUT / "observations.json", diagnosis)
    metrics["recorded_coverage"] = {k: v for k, v in diagnosis.items() if k != "rows"}
    assert diagnosis["n"] == 42 and diagnosis["confirmed"] == 0
    store(OUT / "summary.json", metrics)
    print(json.dumps(metrics, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
