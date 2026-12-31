"""Repeatable offline timing audit. Real log intervals, no game or model calls."""

from __future__ import annotations
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from threading import Event
import csv
import json
import time
from .verify_offline import events, OUT, stats, dump
from .review_lane import ReviewLane
from .round_memory import RoundMemory


def replay_inputs():
    from .rehearse import samples

    for source, _, sample, shop in samples():
        yield source, sample, shop


def exercise(data):
    for source, basis, shop in data:
        yield source, basis
        yield source, dict(basis, phase="prepare", shop=shop)
        yield (
            source,
            dict(
                basis,
                phase="choice",
                offers=["珠光莲花", "浓缩咖啡", "假人祭品"],
                offer_kind="augment",
                can_refresh=[True] * 3,
            ),
        )


def lag_test(data, delay):
    # Both runs see the exact same snapshots. The adviser only receives a
    # redacted digest. A slow text response to an old board is intentionally late.
    h = ReviewLane()

    def now():
        return time.perf_counter_ns() / 1e6

    first = h.observe(data[0][1])
    note = h.ticket()
    assert note and first["ask"]
    signaled = Event()

    def responder():
        start = now()
        signaled.set()
        time.sleep(delay)
        accepted = h.submit(dict(id=note["id"], text="过期方案，不应被采用"))
        return dict(elapsed_ms=round(now() - start, 3), late_accepted=accepted)

    times = []
    keys = []
    labels = Counter()
    local_before = all_before = 0
    try:
        with ThreadPoolExecutor(1) as pool:
            stage = pool.submit(responder)
            signaled.wait(1)
            started = now()
            for source, s in data:
                t = now()
                a = h.observe(s)
                elapsed = now() - t
                times.append(elapsed)
                labels[a["event"]] += 1
                keys.append((a["owner"], a["queue"]))
                if not stage.done():
                    all_before += 1
                    if a.get("owner"):
                        local_before += 1
            span = now() - started
            response = stage.result(timeout=delay + 5)
        response.update(
            events=len(data),
            events_before_reply=all_before,
            local_proposals_before_reply=local_before,
            event_types=dict(labels),
            advisory_tickets=h.requested,
            cost_ms=stats(times),
            run_ms=round(span, 3),
        )
    finally:
        h.close()
    ref = ReviewLane()
    try:
        ref.observe(data[0][1])
        baseline = []
        for _, s in data:
            a = ref.observe(s)
            baseline.append((a["owner"], a["queue"]))
        response["proposal_differences"] = sum(
            z != x for z, x in zip(keys, baseline, strict=True)
        )
    finally:
        ref.close()
    assert not response["late_accepted"] and response["proposal_differences"] == 0
    return response


def recorded(data):
    # Retain unknown values. No "prepare" label is supplied by hindsight.
    lane = ReviewLane()
    stats_by_kind = Counter()
    coverage = Counter()
    faults = []
    lines = []
    try:
        for i, entry in enumerate(data[21:312], 21):
            obs = entry["obs"]
            s = dict(
                obs,
                mode="normal",
                roster=entry["roster"],
                health=(entry.get("panel") or {}).get("health"),
            )
            # Previous panels did not retain health. Without known health no
            # economical claim can be validated from this log alone.
            if entry["obs"]["phase"] == "unknown":
                coverage["unknown_phase"] += 1
            if s["level"] is None:
                coverage["unknown_level"] += 1
            if s.get("health") is None:
                coverage["unknown_health"] += 1
            if s["gold"] is None:
                coverage["unknown_gold"] += 1
            r = lane.observe(s, now_ms=entry["wall"] * 1000)
            if r.get("gear_jobs"):
                coverage["gear_preview"] += 1
            if r.get("owner"):
                coverage["owner"] += 1
            stats_by_kind[r["event"]] += 1
            lines.append(
                [
                    i,
                    obs["stage"],
                    obs["phase"],
                    s["level"],
                    s["gold"],
                    round(entry["wall"] - data[i - 1]["wall"], 3),
                    entry["ms"],
                    r["event"],
                    len(r.get("gear_jobs", [])),
                    r.get("hold", ""),
                ]
            )
            if i == 160:
                dump(
                    OUT / "第160帧装备建议.json",
                    dict(
                        log_token=entry["token"],
                        gear_jobs=r.get("gear_jobs"),
                        items=s["items"],
                    ),
                )
    finally:
        lane.close()
    with (OUT / "首局观测复核.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "日志索引",
                "回合标注",
                "阶段观测",
                "等级",
                "金币",
                "距前一观测秒",
                "原处理毫秒",
                "复核模式",
                "装备预案数",
                "暂停原因",
            ]
        )
        w.writerows(lines)
    return dict(
        observations=len(lines),
        events=dict(stats_by_kind),
        coverage=dict(coverage),
        errors=faults,
    )


def retry_case(data):
    # Retrospective classification only. The first match did not record
    # pointer-capture or tooltip state; a drag is deliberately not a success.
    memory = RoundMemory()
    log = []
    for i in range(304, 308):
        x = data[i]
        old = data[i - 1]
        same = x["obs"]["items"] == old["obs"]["items"]
        target = "r1c3"
        change = x["roster"][target]
        slot = 1 + round((x["action"][1] - 302) / 57)
        assert change["name"] == "内瑟斯" and x["obs"]["items"][slot - 1] == "锁子甲"
        receipt = dict(
            id=x["token"],
            name=change["name"],
            stage=x["obs"]["stage"],
            pos=target,
            kind="equip",
            tray=old["obs"]["items"],
            outcome="unchanged" if same else "unverified",
        )
        r = memory.update(
            x["obs"]["stage"], x["obs"]["items"], x["roster"], receipt=receipt
        )
        log.append(dict(idx=i, unchanged=same, failed=r["failed_gear"].get(target, 0)))
    return dict(
        records=log,
        possible_rechecks_avoided=2 if log[1]["failed"] == 2 else 0,
        late_pair_gap_s=round(data[307]["wall"] - data[305]["wall"], 3),
    )


def main():
    data = events()
    obs = data[21:312]
    prior = stats([b["wall"] - a["wall"] for a, b in zip(obs, obs[1:])])
    local = stats([e["ms"] for e in obs])
    cases = list(exercise(replay_inputs()))
    assert cases
    OUT.mkdir(exist_ok=True, parents=True)
    lag = lag_test(cases, prior["median"])
    actual = recorded(data)
    replay = retry_case(data)
    results = dict(
        gaps_seconds=prior,
        old_processing_ms=local,
        simulated_delayed_adviser=lag,
        observations=actual,
        repeated_armor=replay,
    )
    dump(OUT / "等待时间核验.json", results)
    print(json.dumps(results, ensure_ascii=False))


if __name__ == "__main__":
    main()
