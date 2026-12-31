"""Local benchmarks. No desktop, client, streams, network or input devices."""

from __future__ import annotations
import json
import statistics
import math
from pathlib import Path
from time import perf_counter_ns
from .econ_comp import plan
from .formation import plan as align
from .choice_ahead import prepare
from .round_hub import RoundHub
from .tempo import OWNERS

ROOT = Path(__file__).resolve().parents[1]
TEMP = ROOT / "work/round_review"
OUT = ROOT / "outputs/离线协同复盘"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def dump(path, x):
    path.write_text(
        json.dumps(x, ensure_ascii=False, indent=2, default=int), encoding="utf8"
    )


def events():
    return [
        json.loads(s)
        for s in (ROOT / "work/trials/normal01/events.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]


def stats(seq):
    return {
        "n": len(seq),
        "median": round(statistics.median(seq), 3),
        "p95": round(sorted(seq)[math.ceil(len(seq) * 0.95) - 1], 3),
    }


def timed(op, *args):
    start = perf_counter_ns()
    result = op(*args)
    return result, (perf_counter_ns() - start) / 1e6


def fixtures():
    for i, b in enumerate(read(ROOT / "data/meta/boards.json")["boards"]):
        roster = {
            f"r{q['row']}c{q['column']}": dict(
                name=q["unit"], stars=q.get("stars") or 1, gear=q.get("items", [])
            )
            for q in b["positions"]
        }
        for m, n in enumerate(
            [
                "安妮",
                "伊莉丝",
                "吉格斯",
                "布隆",
                "塔里克",
                "辛德拉",
                "阿木木",
                "金克丝",
                "内瑟斯",
            ][: i % 10],
            1,
        ):
            roster[f"b{m}"] = dict(name=n, stars=2 if m % 3 == 0 else 1, gear=[])
        yield dict(
            mode="normal",
            stage="4-1",
            phase="prepare",
            gold=45,
            level=b["population"],
            xp=0,
            health=35 if i % 2 else 65,
            roster=roster,
            shop=["吉格斯", "烬", "艾克", "锤石", "内瑟斯"],
            items=["暴风大剑", "女神之泪", "拳套", "反曲之弓"],
        )


def compare():
    summary = []
    for i, s in enumerate(fixtures()):
        book = plan(s)
        form = align(dict(s, policy=book["policy"], routes=book["routes"]))
        seen = dict(
            pivot=book["pivot"],
            core=book["core"],
            routes=[q["name"] for q in book["routes"]],
            score=form["score"],
            selected=sorted(p["src"] for p in form["target"].values()),
            econ=book["economy"]["decision"],
        )
        if i % 9 == 0:
            items = prepare(s)
            seen.update(
                items=[v["name"] for v in items["top_items"]],
                augments=[v["name"] for v in items["top_augments"]],
            )
        summary.append(seen)
    return summary


def bench():
    trials = [s for i, s in enumerate(fixtures()) if i % 10 == 9][:12]
    h = RoundHub()
    pre, market, repeat, aug = [], [], [], []
    for s in [trials[-1], *trials, *trials]:
        _, dt = timed(h.evaluate, dict(s, phase="combat"))
        pre.append(dt)
        for timing in (market, repeat):
            a, dt = timed(h.evaluate, s)
            timing.append(dt)
            assert (not a["queue"] and not a["owner"]) or a["owner"]["owner"] == OWNERS[
                a["queue"][0]["kind"]
            ]
        a, dt = timed(
            h.evaluate,
            dict(
                s,
                phase="choice",
                offers=["浓缩咖啡", "假人祭品", "珠光莲花"],
                can_refresh=[True] * 3,
            ),
        )
        aug.append(dt)
    h.close()
    return {
        key: stats(values[1:])
        for key, values in dict(
            combat=pre, shop=market, repeat=repeat, augments=aug
        ).items()
    }


def main():
    from argparse import ArgumentParser

    args = ArgumentParser()
    args.add_argument("--baseline", action="store_true")
    mode = args.parse_args()
    TEMP.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    b = bench()
    print(b, flush=True)
    summary = compare()
    dest = TEMP / "reference.json"
    if mode.baseline:
        if dest.exists():
            raise FileExistsError(dest)
        dump(dest, dict(rows=summary, timings=b))
        return
    if dest.exists():
        old = read(dest)
        diffs = [
            i
            for i, (a, z) in enumerate(zip(old["rows"], summary, strict=True))
            if a != z
        ]
        print("changed", diffs[:12], len(diffs))
        dump(
            OUT / "计算对照.json",
            dict(n=len(summary), changed=diffs, old=old["timings"], new=b),
        )
        if diffs:
            dump(TEMP / "changed.json", [(i, summary[i]) for i in diffs])
    else:
        print("No local reference")


if __name__ == "__main__":
    main()
