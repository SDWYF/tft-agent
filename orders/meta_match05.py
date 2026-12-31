"""Audit only the normal05c observer/controls streams, never overwrite historical evidence."""

from __future__ import annotations
from collections import Counter, defaultdict
from pathlib import Path
import hashlib
import json
import time
from .meta_rank import shortlist

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "work/trials/normal05c"
OUT = ROOT / "outputs/普通匹配第四局"


def read(name):
    with (SRC / (name + ".jsonl")).open(encoding="utf-8") as f:
        for i, row in enumerate(f, 1):
            yield i, json.loads(row)


def views(trace):
    updates = [
        (i, c)
        for i, c in read("controls")
        if any(k in c["set"] for k in ("active_augments", "unlocked"))
    ]
    active = {"set": 19}
    for idx, e in read("events"):
        # Wall is stamped after frame capture and work. A newly submitted mark
        # must match the observer's actual input before it can change strategy.
        while updates:
            j, c = updates[0]
            if c["time"] > e["wall"] or c["action"] != e["action"]:
                break
            trace.append(
                dict(control_line=j, event_line=idx, action=c["action"], wall=c["time"])
            )
            for k in ("active_augments", "unlocked"):
                if k in c["set"]:
                    active[k] = c["set"][k]
            updates.pop(0)
        o = e["obs"]
        m = (o.get("lineup") or {}).get("meta") or {}
        if not m.get("pivot"):
            continue
        state = dict(
            active,
            mode="normal",
            stage=o["stage"],
            phase=o["phase"],
            level=o["lv"],
            xp=o["xp"],
            gold=o["g"],
            health=o["health"],
            shop=o["shop"],
            items=o["gear"],
            roster=e["roster"],
            previous_route=m.get("previous_route"),
            at_risk_of_repeat_loss=m["urgent"],
        )
        yield idx, e, m, state
    if updates:
        raise RuntimeError("未匹配全部强化与解锁记录")


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def render(row):
    f = row["future"]
    return dict(
        id=row["id"],
        name=row["name"],
        held=row["held"],
        deployed=row.get("deployed"),
        score=row["score"],
        prior=row["prior"],
        field=row["field_score"],
        continuity=row.get("continuity"),
        augments=row["augment"].get("bonus"),
        perks=row["perks"],
        missing=row["missing"],
        pending=row["pending"],
        gain=f["gain"],
        usable=f.get("usable_gain"),
        effective=f.get("effective_gain"),
        expansion=f.get("expansion"),
        probability=f.get("probability"),
    )


def compare():
    with (OUT / "阵容原始复算.json").open(encoding="utf-8") as f:
        baseline = json.load(f)
    for name in ("events", "controls"):
        p = SRC / (name + ".jsonl")
        if digest(p) != baseline["sha256"][str(p.relative_to(ROOT))]:
            raise RuntimeError("历史日志有变化")
    shop_rows = {}
    totals = Counter()
    observed = defaultdict(Counter)
    examples = {}
    trace = []
    anchors = {}
    for i, e in read("events"):
        totals["events"] += 1
        if i == 1:
            anchors["first_event"] = dict(line=i, wall=e["wall"], token=e["token"])
        names = e["obs"].get("shop") or ()
        if len(names) == 5:
            totals["shop_frames"] += 1
            totals["unknown_slots"] += names.count("?")
            if "?" not in names:
                totals["readable_shop_frames"] += 1
        for slot, n in enumerate(names, 1):
            if n not in ("格雷福斯", "扎克", "艾希", "塔莉垭", "斯维因"):
                continue
            key = f"{n}/{e['obs']['stage']}/{slot}"
            shop_rows.setdefault(key, dict(first=i, frames=0))
            shop_rows[key].update(last=i, frames=shop_rows[key]["frames"] + 1)
    timings = []
    for i, e, m, s in views(trace):
        if not timings:
            anchors["first_rank"] = dict(line=i, wall=e["wall"], token=e["token"])
        start = time.perf_counter_ns()
        after = shortlist(s)
        timings.append((time.perf_counter_ns() - start) / 1e6)
        if after.get("status") != "historical" or not after.get("pivot"):
            raise AssertionError(i)
        old = m["pivot"][0]
        new = after["pivot"][0]
        stage = s["stage"]
        data = observed[stage]
        data["ranked"] += 1
        data["previous_no_template"] += int(new["comparison_level"] is None)
        data["different"] += int(new["id"] != old["id"])
        data["previous_no_overlap"] += int(
            not old["held"] and new["comparison_level"] is not None
        )
        data["now_no_overlap"] += int(
            not new["held"] and new["comparison_level"] is not None
        )
        data["old_full"] += int(old["held"] == s["level"])
        data["new_full"] += int(new["held"] == s["level"])
        totals["historical_only"] += 1
        totals["unknown_xp"] += int(s["xp"] is None)
        totals["has_floor"] += int(
            bool((new["future"].get("expansion") or {}).get("gain"))
        )
        totals["different"] += int(new["id"] != old["id"])
        if stage not in examples:
            examples[stage] = dict(
                line=i,
                token=e["token"],
                level=s["level"],
                gold=s["gold"],
                health=s["health"],
                observed=render(old),
                revision=render(new),
                old_alternatives=[
                    render(v) for v in (m["pivot"][1:] + m["alternatives"])
                ],
                new_alternatives=[
                    render(v) for v in (after["pivot"][1:] + after["alternatives"])
                ],
            )
    assert trace == baseline["control_alignment"]
    assert len(timings) == baseline["counts"]["total"]
    times = sorted(timings)
    stats = {
        f"p{p}": round(times[int((len(times) - 1) * p / 100)], 3) for p in (50, 95)
    }
    second = Counter()
    for stage, row in observed.items():
        if stage.startswith("2-"):
            second.update(row)
    result = dict(
        scope="只读 normal05c 两份日志。连续画面重复计数，不代表独立决策次数。",
        baseline_file="阵容原始复算.json",
        anchors=anchors,
        counts=totals,
        second=dict(second),
        stages=observed,
        shop_hits=shop_rows,
        examples=examples,
        ranking_ms=stats,
    )
    (OUT / "阵容复核.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(totals, second, stats, anchors)
    print(shop_rows)


if __name__ == "__main__":
    compare()
