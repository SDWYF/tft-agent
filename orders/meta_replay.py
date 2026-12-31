"""Paired recommendation audit on historical observation streams only. No input."""

from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
from time import perf_counter_ns

from .lineup_track import apply_intent
from .meta_rank import _rank, catalog
from .session_paths import session_path
from .strategy_refs import VERSION


OUT = Path(__file__).resolve().parents[1] / "outputs" / "全双工"


def read_log(file):
    with file.open(encoding="utf-8") as f:
        for line in f:
            yield json.loads(line)


def states(run):
    base = session_path(run)
    choices = iter(
        (round(1000 * e["at"]), e["set"]["active_augments"])
        for e in read_log(base / "director.jsonl")
        if "active_augments" in (e.get("set") or {})
    )
    upcoming = next(choices, None)
    perks = []
    for e in read_log(base / "events.jsonl"):
        # Both fields are recorder monotonic milliseconds. Wall time is later.
        seen = int(e["token"])
        while upcoming and upcoming[0] <= seen:
            perks = upcoming[1]
            upcoming = next(choices, None)
        o = e["obs"]
        # Historical input. No later game results, inferred patch or unseen opponents.
        yield (
            e["token"],
            dict(
                mode="normal",
                set=19,
                phase=o.get("phase"),
                stage=o.get("stage"),
                level=o.get("lv"),
                roster=e.get("roster") or {},
                gold=o.get("g"),
                items=o.get("gear"),
                shop=o.get("shop"),
                health=o.get("health"),
                active_augments=perks,
            ),
        )


def duration(values):
    ordered = sorted(values)
    return {f"p{q}": round(ordered[(len(ordered) - 1) * q // 100], 4) for q in [50, 95]}


def audit(run):
    counts = Counter()
    chosen = Counter()
    samples = {}
    changes = Counter()
    costs = []
    alternative = []
    seen = set()
    for token, st in states(run):
        counts["observations"] += 1
        if st["phase"] not in ("combat", "prepare", "choice"):
            continue
        counts["phase_known"] += 1
        actual = dict(st)
        t0 = perf_counter_ns()
        evidence = apply_intent(actual).get("meta", {})
        elapsed = (perf_counter_ns() - t0) / 1e6
        if evidence.get("adopted") or actual.get("route_id"):
            raise AssertionError("Unknown patch promoted to strategy")
        if not evidence.get("pivot"):
            continue
        costs.append(elapsed)
        counts["historical_shortlist"] += 1
        # A separate sensitivity analysis, not proof of patch, board or intended action.
        hypothetical = dict(st, patch=VERSION, own_board=True)
        t0 = perf_counter_ns()
        meta = apply_intent(hypothetical).get("meta", {})
        alternative.append((perf_counter_ns() - t0) / 1e6)
        if meta.get("adopted"):
            chosen[meta["adopted"]] += 1
        row = evidence["pivot"][0]
        if row["id"] != row["without_prior"]:
            counts["prior_changed_first"] += 1
            changes[f"{row['without_prior']} → {row['id']}"] += 1
        key = st["stage"]
        if row["held"] >= 3:
            counts["three_held"] += 1
        if st["health"] is None or st["gold"] is None:
            continue
        if key not in seen or (meta.get("adopted") and not samples[key]["shadow"]):
            seen.add(key)
            samples[key] = dict(
                token=token,
                health=st["health"],
                gold=st["gold"],
                level=st["level"],
                perks=st["active_augments"],
                leader=row,
                alternatives=[v["name"] for v in evidence["pivot"][1:]],
                endpoint=(evidence.get("tftez") or [None])[0],
                shadow=hypothetical.get("route_id"),
            )
    return dict(
        counts=counts,
        top_changes=changes,
        historical_adopted=0,
        shadow_eligible=sum(chosen.values()),
        shadow_routes=chosen,
        historical_ms=duration(costs),
        shadow_ms=duration(alternative),
        samples=samples,
    )


def main():
    _rank.cache_clear()
    catalog.cache_clear()
    result = {run: audit(run) for run in ("normal03", "normal04")}
    result["notes"] = dict(
        input="两场历史事件和已生效的强化记录。赛季指定为 19。忽略当时无法确认阶段的观测。",
        ablation="同一批同级候选按相同场面排序，只去掉样本加权战绩项，比较首选出现差异的观测数。连续画面重复计数。",
        shadow="独立假设为己方视角与 19.2b 同版，仅复核联动条件。不能还原本局补丁、动作或名次。",
        timing="有同级候选的观测上 apply_intent 用时，历史输入先运行，同一机器上对照会复用缓存。",
    )
    OUT.mkdir(exist_ok=True, parents=True)
    (OUT / "阵容回放.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    for name, v in result.items():
        if "counts" not in v:
            continue
        print(name, {k: q for k, q in v.items() if k not in ("samples", "top_changes")})
        for k, r in v["samples"].items():
            if k in ("2-5", "3-5", "3-6", "4-2", "4-5", "5-3", "5-6"):
                print(
                    k,
                    r["health"],
                    r["level"],
                    r["leader"]["name"],
                    r["leader"]["held"],
                    r["leader"]["perks"],
                    r["shadow"],
                )


if __name__ == "__main__":
    main()
