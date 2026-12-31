"""Independent scoring of offline timed video, bounded planning and slow advisers."""

from __future__ import annotations
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from time import perf_counter, sleep
from threading import Event
import cv2

from .reaction_stream import replay
from .reaction_truth import clips, score
from .verify_offline import ROOT, dump, stats
from .round_flow import RoundFlow
from .tactic_jobs import TACTICS, job_key

OUT = ROOT / "outputs" / "三层协同"
# This roster is a load fixture. Never supply its names to the recognizer,
# evidence ledger, or scoring procedure.
FIXTURE = dict(
    health=70,
    rank=4,
    roster={
        "r1c4": dict(name="安妮", stars=1, gear=[]),
        "r4c1": dict(name="佐伊", stars=1, gear=[]),
    },
    items=["锁子甲", "巨人腰带"],
    request_review=True,
)


def distribution(values):
    return stats(values) if values else {"n": 0}


def video_run(c, workers, delay=0):
    slow = {}

    def answer(ticket):
        t = perf_counter()
        sleep(delay)
        return dict(
            accepted=flow.reply(dict(id=ticket["id"], text="已过期的复核意见")),
            simulated_ms=round(1000 * (perf_counter() - t), 3),
        )

    def poll(info):
        nonlocal future
        if not delay:
            return
        if future is None:
            ticket = flow.strategy.ticket()
            if ticket:
                future = pool.submit(answer, ticket)
                slow["start_frame"] = info["frames"]
        elif not future.done():
            slow["last_frame_before_reply"] = info["frames"]
            slow["receipts_before_reply"] = len(flow.receipts)
            slow["revisions_before_reply"] = flow.counts["revisions"]

    with RoundFlow(workers=workers) as flow, ThreadPoolExecutor(1) as pool:
        future = None
        r = replay(
            ROOT / c["source"],
            start_s=c["start"],
            duration_s=c["duration"],
            fixture=FIXTURE,
            flow=flow,
            on_update=poll,
        )
        if future:
            slow.update(future.result())
    purchases = []
    timings = []
    for e in r["events"]:
        for receipt in e["receipts"]:
            if receipt["kind"] == "buy" and receipt["status"] == "possible":
                purchases.append(
                    dict(
                        time_s=e["time_s"],
                        slot=receipt["slot"],
                        name=receipt["name"],
                        gold=e["gold"],
                    )
                )
                timings.append(e)
    report = score(c, purchases)
    for pair in report["matches"]:
        event = timings[pair["observed_index"]]
        diff_ms = pair["delta_s"] * 1000
        pair["feedback_ms"] = round(event["feedback_ms"] + diff_ms, 3)
        if event.get("first_proposal_ms") is not None:
            pair["proposal_ms"] = round(
                pair["feedback_ms"]
                + event["first_proposal_ms"]
                - event["stable_ms"]
                - event["read_ms"],
                3,
            )
        pair["hold"] = event["hold"]
    return dict(clip=c, score=report, observed=purchases, slow=slow, run=r)


def verify_video(workers, holdout=False):
    if holdout:
        from .reaction_truth import holdout as extra

        batch = extra()
    else:
        batch = clips()
    runs = []
    for i, c in enumerate(batch):
        row = video_run(c, workers, 5.288 if not holdout and i == 0 else 0)
        runs.append(row)
        print(
            c["game"],
            c["start"],
            [row["score"][k] for k in ("tp", "fp", "fn")],
            "skipped",
            row["run"]["skipped"],
            flush=True,
        )
    pairs = [p for x in runs for p in x["score"]["matches"]]
    agg = {k: sum(x["score"][k] for x in runs) for k in ("tp", "fp", "fn")}
    for k in ("source_frames", "frames", "skipped", "hold_violations"):
        agg[k] = sum(x["run"][k] for x in runs)
    agg.update(
        seconds=sum(x["duration"] for x in batch),
        workers=workers,
        tactical_errors=sum(x["run"]["counts"].get("failed", 0) for x in runs),
        feedback_ms=distribution([e["feedback_ms"] for e in pairs]),
        proposal_ms=distribution(
            [e["proposal_ms"] for e in pairs if "proposal_ms" in e]
        ),
        withheld=sum(bool(x["hold"]) for x in pairs),
        controls=sum(not x["expected"] for x in batch),
        precision=agg["tp"] / max(1, agg["tp"] + agg["fp"]),
        recall=agg["tp"] / max(1, agg["tp"] + agg["fn"]),
    )
    print(agg, flush=True)
    dump(
        OUT / ("留出复测.json" if holdout else "录像联测.json"),
        dict(
            summary=agg,
            slow=runs[0]["slow"],
            runs=runs,
            fixture=FIXTURE,
            scope="商店与扣款取自录像。测试名单只用于并发负载，回执仅为可能成交。延迟从人工标记的画面时间到程序发出结果，含采样和识别。",
        ),
    )


def bench(workers, cases):
    timing = []
    signatures = []
    with RoundFlow(workers=workers) as flow:
        for i, s in enumerate([cases[-1], *cases]):
            flow.observe(s)
            if not flow.drain(2):
                raise TimeoutError("战术计算超时")
            r = flow.snapshot()
            if r["hold"] or r["errors"]:
                raise ValueError(r)
            if i:
                timing.append(r["timing"]["elapsed_ms"])
                signatures.append(
                    [
                        {k: v for k, v in j.items() if k not in ("version", "revision")}
                        for j in r["queue"]
                    ]
                )
    return {
        k: distribution([t[k] for t in timing if k in t])
        for k in ("first_result", "first_proposal", "settled")
    }, signatures


def slow_case(workers, case):
    entered = Event()

    def stalled(s):
        if not entered.is_set():
            entered.set()
            sleep(0.22)
        return TACTICS["formation"](s)

    jobs = dict(TACTICS, formation=stalled)
    with RoundFlow(workers=workers, jobs=jobs, key=job_key) as flow:
        flow.observe(case)
        if not entered.wait(1):
            raise TimeoutError("慢任务尚未开始")
        t = perf_counter()
        flow.observe(dict(case, gold=case["gold"] + 1))
        accepted = round((perf_counter() - t) * 1000, 3)
        sleep(0.075)
        mid = flow.snapshot()
        flow.drain(1)
        return dict(
            second_observation_ms=accepted,
            ready_after_75ms=mid.get("ready"),
            pending=mid.get("pending"),
            owner=mid["owner"],
            timing=flow.history[-1]["elapsed_ms"],
            counts=dict(flow.counts),
        )


def compare():
    from .verify_latency import replay_inputs, exercise

    samples = [s for _, s in exercise(replay_inputs())]
    # Interleave the order to reduce the effect of warm caches and CPU load.
    rows = []
    reference = None
    for count in (1, 2, 3, 3, 2, 1):
        measures, results = bench(count, samples)
        if reference is None:
            reference = results
        changed = sum(a != b for a, b in zip(reference, results, strict=True))
        rows.append(dict(workers=count, times=measures, changed=changed))
        print(count, measures, changed, flush=True)
    examples = {n: slow_case(n, samples[1]) for n in (1, 2, 3)}
    dump(
        OUT / "并发对照.json",
        dict(
            snapshots=len(samples),
            runs=rows,
            slow=examples,
            scope="同一批录像结构化字段及测试阵容，逐样本收齐以核对最终输出。慢任务另注入 220 毫秒延迟。",
        ),
    )
    print(examples)


def main():
    args = ArgumentParser()
    args.add_argument("--workers", type=int, default=2, choices=(1, 2, 3))
    args.add_argument("--compare", action="store_true")
    args.add_argument("--holdout", action="store_true")
    opts = args.parse_args()
    OUT.mkdir(exist_ok=True, parents=True)
    cv2.setNumThreads(2)
    if opts.compare:
        compare()
    else:
        verify_video(opts.workers, opts.holdout)


if __name__ == "__main__":
    main()
