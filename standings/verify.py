"""Run offline from project root with python -X utf8 -B -m standings.verify."""

from __future__ import annotations

from collections import defaultdict, Counter
from concurrent.futures import ThreadPoolExecutor
from time import perf_counter
import json
import cv2
import numpy as np
from vision.hd_frames import capture
from .reader import BASE, read_scoreboard
from .session import Session
from .scout import scan, library

OUT = BASE.parent / "outputs/局势与侦察"


def specs(file):
    return [
        line.split()
        for line in (BASE / file).read_text(encoding="utf-8").splitlines()
        if line and not line.startswith("#")
    ]


def targets():
    jobs = defaultdict(dict)
    for source, file in [("review", "truth.txt"), ("holdout", "holdout.txt")]:
        for code, t, order, *args in specs(file):
            jobs[code, int(t)][source] = (order, args)
    for key, rank, *args in specs("scout_truth.txt"):
        jobs[key[0], int(key[1:])]["scout"] = (
            int(rank),
            {x[1:]: int(x[0]) for x in args},
        )
    for code, times in [
        ("E", [2608, 2645, 2682, 2719]),
        ("C", [2127, 2423, 2497]),
        ("B", [795, 1350, 1535, 1609]),
    ]:
        for t in times:
            jobs[code, t]["demo"] = True
    return jobs


def score(m, key, actual, want, errors):
    result = "miss" if actual is None else "correct" if actual == want else "wrong"
    m[key][result] += 1
    if result != "correct":
        errors.append([key, actual, want])


def evaluate_board(m, r, data, errs):
    order, args = data
    if order == "-":
        score(m, "no_panel", r["rank"] is None, True, errs)
        return
    view, *hp, levels = args
    hp = list(map(int, hp))
    rank = order.index("0") + 1 if len(order) == 8 else int(order)
    score(
        m,
        "self",
        None if r["rank"] is None else [r["rank"], r["health"]],
        [rank, hp[rank - 1]],
        errs,
    )
    score(m, "alive_count", r["alive_count"], sum(x > 0 for x in hp), errs)
    if view != "?":
        score(
            m,
            "arrow" if int(view) else "no_arrow",
            r["scout_rank"] or 0,
            int(view),
            errs,
        )
    for i, x in enumerate(hp):
        row = r["rows"][i] if r["rows"] else {}
        score(m, "hp", row.get("health"), x, errs)
        if levels[i] != "?":
            score(m, "level", row.get("level"), int(levels[i].replace("T", "10")), errs)


def packet(v, t, multi):
    v.set(0, t * 1000)
    frames = []
    for i in range(13 if multi else 1):
        ok = v.grab()
        if not ok:
            raise ValueError(t)
        if i % 6 == 0:
            ok, f = v.retrieve()
            assert ok
            frames.append((v.get(0), f))
    assert abs(frames[0][0] - t * 1000) < 160
    return frames


def run(code, jobs):
    session = Session()
    demos = Session()
    refs = {}
    metrics = defaultdict(lambda: defaultdict(Counter))
    records = []
    times = []
    v = capture(code)
    try:
        for (c, t), job in sorted(jobs.items()):
            if c != code:
                continue
            frames = packet(v, t, any(k in job for k in ["holdout", "demo", "scout"]))
            ms, f = frames[0]
            begin = perf_counter()
            r = read_scoreboard(f)
            times.append((perf_counter() - begin) * 1000)
            errs = []
            detail = dict(
                clip=c,
                seconds=t,
                time_ms=round(ms, 3),
                groups=list(job),
                board=r,
                errors=errs,
            )
            if (c, t) in {("B", 1498), ("E", 2127)}:
                score(
                    metrics["review"],
                    "damage_only",
                    [r["health"], r["rank"]],
                    [26 if c == "B" else 29, None],
                    errs,
                )
            for name in ("review", "holdout"):
                if name in job:
                    evaluate_board(metrics[name], r, job[name], errs)
            if "holdout" in job:
                future = [session.observe(fr, ms) for ms, fr in frames]
                state = future[-1]
                ids = [x.get("id") for x in state["rows"]]
                detail["tracked"] = ids
                order = job["holdout"][0]
                rank = order.index("0") + 1
                want = [rank, int(job["holdout"][1][rank])]
                patch = state["patch"]
                score(
                    metrics["holdout"],
                    "stable_200ms",
                    [patch.get("rank"), patch.get("health")] if patch else None,
                    want,
                    errs,
                )
                # The first successfully indexed snapshot names IDs once. Never align by later ranks.
                if refs:
                    for idx, tag in enumerate(order):
                        if tag != "0":
                            pid = ids[idx] if ids else None
                            score(
                                metrics["holdout"],
                                "opponent_id",
                                refs.get(pid),
                                tag,
                                errs,
                            )
                elif len(ids) == 8 and all(ids):
                    refs = dict(zip(ids, order))
                    detail["initial_id_map"] = refs.copy()
                scaled = cv2.resize(f, (2048, 1152))
                evaluate_board(
                    metrics["scaled"],
                    read_scoreboard(scaled),
                    job["holdout"],
                    detail.setdefault("scaled_errors", []),
                )
            if "scout" in job:
                rank, expected = job["scout"]
                enemy = r["rows"][r["scout_rank"] - 1] if r["scout_rank"] else None
                single = scan(f, enemy) if enemy else None
                got = single["traits"] if single else {}
                detail["traits"] = got
                m = metrics["scout"]
                score(m, "opponent_rank", single and single["rank"], rank, errs)
                for key, n in expected.items():
                    score(m, "trait", got.get(key), n, errs)
                extra = {k: n for k, n in got.items() if k not in expected}
                m["extra"]["count"] += len(extra)
                if extra:
                    errs.append(["extra", extra])
                score(
                    m,
                    "exact",
                    bool(single and got == expected and single["rank"] == rank),
                    True,
                    errs,
                )
                isolated = Session()
                state = [isolated.observe(fr, ts) for ts, fr in frames][-1]
                if expected:
                    obs = state["scout"]
                    score(
                        m,
                        "same_at_200ms",
                        bool(
                            obs
                            and obs["confirmed"]
                            and obs["rank"] == rank
                            and obs["traits"] == expected
                        ),
                        True,
                        errs,
                    )
                    detail["scout_at_200ms"] = obs
            if "demo" in job:
                goal = {
                    "C": {"K/DA": 7},
                    "B": {"古典乐": 4},
                    "E": {"海之歌": 3, "主宰": 4},
                }[c]
                core = {
                    "C": ["阿狸", "蕾欧娜"],
                    "B": ["烬", "锤石"],
                    "E": ["格雷福斯", "扎克"],
                }[c]
                state = [
                    demos.observe(fr, ts, target_traits=goal, core=core)
                    for ts, fr in frames
                ][-1]
                detail["example"] = dict(goal=goal, core=core, result=state)
            records.append(detail)
    finally:
        v.release()
    return metrics, records, times


def write(path, content):
    (OUT / path).write_text(
        json.dumps(content, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def main():
    jobs = targets()
    OUT.mkdir(exist_ok=True, parents=True)
    results = defaultdict(lambda: defaultdict(Counter))
    rows = []
    times = []
    with ThreadPoolExecutor(2) as pool:
        for m, details, costs in pool.map(lambda c: run(c, jobs), "ABCE"):
            for k, groups in m.items():
                for name, counts in groups.items():
                    results[k][name].update(counts)
            rows += details
            times += costs
    results["timings"] = {
        "n": len(times),
        "ms_p50_p95": np.round(np.percentile(times, [50, 95]), 3).tolist(),
    }
    results["trait_templates"] = len(set(library()["names"]))
    write("逐帧核验.json", rows)
    write("验证汇总.json", results)
    write(
        "同行分析示例.json",
        [
            dict(clip=r["clip"], seconds=r["seconds"], **r["example"])
            for r in rows
            if "example" in r
        ],
    )
    print(json.dumps(results, ensure_ascii=False))


if __name__ == "__main__":
    main()
