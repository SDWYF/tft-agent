"""Recompute the normal05c result from game-clock observations and operator edges."""

from collections import Counter, defaultdict
from .finish_fourth import D, OUT
from .bench_dispatch import rows, read, stats
import json


def span(values):
    return stats([b - a for a, b in zip(values, values[1:])])


def classify(a):
    if isinstance(a[0], str):
        return "hover" if a[0] == "hover" else "key"
    return {2: "click", 3: "right", 4: "gear_drag" if a[0] < 69 else "piece_drag"}[
        len(a)
    ]


def times(s):
    sec = round(s, 1)
    return f"{int(sec // 60):02d}:{sec % 60:04.1f}"


def main():
    movie = read(D / "game.json")
    raw = rows(D / "controls.jsonl")
    observations = rows(D / "events.jsonl")
    feedback = rows(D / "director.jsonl")
    ledger = {r["id"]: r for r in feedback}
    assert len(ledger) == len(raw) == len(feedback)
    game = [r for r in raw[1:-1] if r.get("action")]
    timed = [r for r in game if r["operator_timing"].get("input_start_ms")]
    marks = [ledger[r["id"]] for r in game]
    edge = [r["operator_timing"] for r in timed]
    assert all(
        t["input_start_ms"] <= t["input_end_ms"] <= t["refresh_end_ms"] for t in edge
    )
    same = []
    within = []
    ops = []
    sums = Counter()
    for i, r in enumerate(timed):
        hit = ledger[r["id"]]
        at = r["operator_timing"]["input_start_ms"]
        obs = hit["feedback"]
        stage = obs.get("stage")
        stamp = round(at / 1000 - movie["wall"], 3)
        delta = at - edge[i - 1]["input_start_ms"] if i else None
        if i and stage and stage == ops[-1]["stage"]:
            same.append(delta)
            if obs.get("phase") == ops[-1]["phase"] == "prepare":
                within.append(delta)
        ops.append(
            dict(
                at=stamp,
                time=times(stamp),
                stage=stage,
                phase=obs.get("phase"),
                label=r["label"],
                kind=classify(r["action"]),
                action=r["action"],
                call_ms=r["operator_timing"]["input_end_ms"] - at,
                gap_ms=delta,
                balance=obs.get("g"),
                level=obs.get("lv"),
            )
        )
        sums[ops[-1]["kind"]] += 1
    metrics = dict(
        observation_rows=len(observations),
        control_rows=len(raw),
        in_game_controls=len(game),
        types=sums,
        timed_inputs=len(ops),
        first_to_first_ms=span([t["input_start_ms"] for t in edge]),
        same_stage_first_to_first_ms=stats(same),
        both_marked_prepare_ms=stats(within),
        returned_frame_gaps_ms=span([r["at"] * 1000 for r in marks]),
        input_call_ms=stats([r["call_ms"] for r in ops]),
        call_return_to_refresh_ms=stats(
            [r["refresh_end_ms"] - r["input_end_ms"] for r in edge]
        ),
        refresh_to_next_input_ms=stats(
            [b["input_start_ms"] - a["refresh_end_ms"] for a, b in zip(edge, edge[1:])]
        ),
        observed_ms=span([int(t["token"]) for t in observations]),
        visual_ms=stats([r["timing"]["vision_ms"] for r in observations]),
        planner_ms=stats(
            [r["timing"]["local_ms"] for r in observations if "local_ms" in r["timing"]]
        ),
        planner_when_proposing_ms=stats(
            [r["timing"]["local_ms"] for r in observations if r.get("owner")]
        ),
        stage_counts=Counter(o["phase"] for o in observations),
        visible={
            k: sum(o["obs"].get(k) is not None for o in observations)
            for k in ("lv", "xp", "health", "rank", "seconds_left")
        },
        frames_with_owner=Counter(
            o["owner"]["owner"] for o in observations if o.get("owner")
        ),
        proposals=Counter(o["obs"]["fast"]["event"] for o in observations),
        requires_model_reply=sum(
            bool(o["timing"].get("requires_strategy_reply")) for o in observations
        ),
        injected_port_frames=sum(
            o["obs"].get("execution") is not None for o in observations
        ),
        errors=sum(
            bool(o["obs"].get("error") or o["obs"].get("worker_errors"))
            for o in observations
        ),
    )
    metrics["marker_to_reader_ms"] = stats(
        [
            r["operator_timing"]["feedback_ready_ms"]
            - r["operator_timing"]["marker_ms"]
            for r in marks
            if r.get("operator_timing", {}).get("feedback_ready_ms")
        ]
    )
    report = defaultdict(list)
    for row in observations:
        if row["obs"].get("stage"):
            report[row["obs"]["stage"]].append(row)
    stage_report = []
    for k, r in report.items():
        gold = [x["obs"]["g"] for x in r if x["obs"].get("g") is not None]
        hp = [x["obs"]["health"] for x in r if x["obs"].get("health") is not None]
        stage_report.append(
            dict(
                stage=k,
                start=times(int(r[0]["token"]) / 1000 - movie["start"]),
                inputs=sum(o["stage"] == k for o in ops),
                gold_end=gold[-1] if gold else None,
                health_end=hp[-1] if hp else None,
                recognized_gold=len(gold),
                unknown_phase=sum(x["phase"] == "unknown" for x in r),
                gear_drags=sum(
                    o["stage"] == k and o["kind"] == "gear_drag" for o in ops
                ),
            )
        )
    last = [r["obs"] for r in report["4-5"] if r["obs"].get("g") is not None][-1]
    metrics.update(last_balance=last["g"], last_tray=last["gear"])
    print(json.dumps(metrics, ensure_ascii=False))
    OUT.mkdir(exist_ok=True, parents=True)
    (OUT / "实测时序.json").write_text(
        json.dumps(
            dict(metrics=metrics, rounds=stage_report, commands=ops),
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
