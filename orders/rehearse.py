"""Audit the read-only hub using observed shops and explicitly labelled mock states."""

from pathlib import Path
from time import perf_counter
import numpy as np
import json
from .round_hub import RoundHub
from .story_panel import render

root = Path(__file__).resolve().parents[1]
out = root / "outputs/匹配预演"
tmp = root / "work/preplan"


def stats(a):
    return dict(
        n=len(a),
        median=round(float(np.median(a)), 3),
        p95=round(float(np.percentile(a, 95)), 3),
    )


def samples():
    """Each recording contributes at most one readable planning frame per round."""
    seen = set()
    names = [
        "安妮",
        "斯维因",
        "吉格斯",
        "佐伊",
        "辛德拉",
        "雷克顿",
        "塔里克",
        "梅尔",
        "扎克",
        "约里克",
    ]
    for name in ["R1", "T1"]:
        for line in (tmp / (name + ".jsonl")).read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            s = row["s"]
            stage = s["round"]
            if (
                not stage
                or not s["level"]
                or s["gold"] is None
                or "?" in s["shop"]
                or s["phase"] != "prepare"
                or (name, stage) in seen
            ):
                continue
            seen.add((name, stage))
            roster = {
                ("r1c" + str(i + 1) if i < 5 else "r4c" + str(i - 4)): dict(
                    name=n, stars=1, gear=[]
                )
                for i, n in enumerate(names[: s["level"]])
            }
            sample = dict(
                mode="normal",
                stage=stage,
                phase="combat",
                roster=roster,
                health=74,
                items=["巨人腰带", "锁子甲", "无用大棒", "拳套"],
                gold=s["gold"],
                level=s["level"],
                xp=s["xp"],
                shop=["-"] * 5,
            )
            yield name, row, sample, s["shop"]


def main():
    h = RoundHub()
    times = []
    hit = []
    offers = []
    sources = []
    picked = []
    skips = 0
    for name, row, sample, shop in samples():
        stage = sample["stage"]
        s = row["s"]
        try:
            cold = h.evaluate(sample)
            hot = h.evaluate(dict(sample, shop=s["shop"], phase="prepare"))
            begin = perf_counter()
            menu = h.evaluate(
                dict(
                    sample,
                    phase="prepare",
                    offers=["珠光莲花", "浓缩咖啡", "假人祭品"],
                    offer_kind="augment",
                    can_refresh=[True] * 3,
                )
            )
            dt = (perf_counter() - begin) * 1000
        except ValueError as err:
            skips += 1
            sources.append(dict(game=name, stage=stage, t=row["t"], reason=str(err)))
            continue
        times.append(cold["latency_ms"])
        hit.append(hot["latency_ms"])
        offers.append(dt)
        sources.append(
            dict(
                game=name,
                stage=stage,
                t=row["t"],
                shop=s["shop"],
                actual_gold=s["gold"],
                simulated=hot["panel"],
                offer_action=menu["choice"]["action"],
            )
        )
        if s["level"] >= 5 and len(picked) < 2:
            picked.append(hot["panel"])
    h.close()
    report = dict(
        scope="标准局录像首个读齐的准备画面。使用当帧等级、经验、金币和五格商店。名册、装备、血量和三项强化是固定测试输入。预热和复用在同帧内模拟，未声称预知下一轮状态。",
        preplan_ms=stats(times),
        shop_recheck_ms=stats(hit),
        menu_recheck_ms=stats(offers),
        rejected=skips,
        rows=sources,
    )
    if picked:
        render(picked[0]).convert("RGB").save(out / "面板示例.png")
    (out / "联调回放.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print({k: v for k, v in report.items() if k not in ("rows", "scope")})


if __name__ == "__main__":
    main()
