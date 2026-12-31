"""Reproducible joint evaluation on existing files, never using a game process."""

from __future__ import annotations
from collections import Counter
from contextlib import closing
import sqlite3
import json
from time import perf_counter
import cv2
import kb
from PIL import Image
from .verify_offline import ROOT, events, read, dump, stats
from .round_flow import RoundFlow
from .strategy_refs import advise
from .story_panel import render, render_right
from .reaction_stream import replay
from .econ_comp import plan
from vision.hd_frames import media

OUT = ROOT / "outputs/联合决策"
PROFILE = dict(set=19, patch="19.2b", mode="normal")


def historical():
    data = events()
    rows = []
    states = {}
    for record in read(ROOT / "data/knowledge/replay.json"):
        line = record["line"]
        x = data[line - 1]
        s = dict(x["obs"], roster=x["roster"], **PROFILE)
        assert (
            s["level"] == record["level"]
            and [p["name"] for p in s["roster"].values()] == record["units"]
        )
        ref = advise(s)
        row = dict(
            line=line,
            level=s["level"],
            stage=s["stage"],
            status=ref["status"],
            route=ref.get("id"),
            shared=ref.get("shared"),
            missing=ref.get("missing"),
        )
        states[line] = s
        rows.append(row)
    return rows, states


def simulate(states):
    durations = []
    cold = []
    counts = Counter()
    example = None
    with RoundFlow() as flow:
        for line, s in states.items():
            now = perf_counter()
            flow.observe(dict(s, phase="prepare", health=70, rank=4))
            assert flow.drain(2)
            result = flow.snapshot()
            assert not result.get("errors")
            if result.get("hold"):
                counts["held"] += 1
                continue
            cold.append(1000 * (perf_counter() - now))
            counts[result["reference_status"]] += 1
            if line == 160:
                example = result
    # Repeat with a fresh scheduler; previous local caches and DB connection
    # projection are already warm. Keep game snapshots separate.
    with RoundFlow() as flow:
        for line, s in states.items():
            if s["gold"] is None:
                continue
            flow.observe(dict(s, phase="prepare", health=70, rank=4))
            assert flow.drain(1)
            result = flow.snapshot()
            if not result.get("hold"):
                durations.append(result["timing"]["elapsed_ms"]["settled"])
    assert example and example["reference"]["board_id"] == "pivot:classical-jhin@5"
    canvas = Image.new("RGB", (1230, 262), (19, 30, 46))
    for x, draw in ((6, render), (617, render_right)):
        card = draw(example["panel"])
        canvas.paste(card, (x, 8), card)
    canvas.save(OUT / "双栏示例.png")
    return dict(
        counts=dict(counts),
        first_pass_wall_ms=stats(cold),
        warm_settled_ms=stats(durations),
        example=example,
    )


def test_evidence(s):
    controls = []
    for health, loss, age in [(70, None, None), (24, 27, 4000), (24, 27, 46000)]:
        snap = dict(
            s,
            phase="prepare",
            health=health,
            rank=6,
            at_risk_of_repeat_loss=bool(loss),
            recent_loss=loss,
            loss_age_ms=age,
        )
        advice = plan(snap)
        controls.append(
            dict(
                health=health,
                recent_loss=loss,
                age=age,
                pressure=advice["standings_risk"],
                reserve=advice["economy"]["reserve"],
            )
        )
    assert [c["pressure"] for c in controls] == [False, True, False]
    return controls


def recordings(s):
    # Independent workload fixture, never presented as the actual player's pieces.
    fixture = dict(roster=s["roster"], items=s["items"], health=70, rank=4, **PROFILE)
    video = replay(
        ROOT / "data/vision_s19/games/R1.mp4",
        start_s=1053,
        duration_s=6,
        fixture=fixture,
    )
    assert not video["counts"].get("failed") and video["drained"]
    assert any(e["receipts"] for e in video["events"])
    assert video["last"].get("reference")
    # No simulated HP or rank in these HD clips.
    checks = []
    for sec, health, rank, away in [
        (541, 100, 1, False),
        (1043, 78, 4, True),
        (1321, 64, 3, False),
    ]:
        out = replay(media("A"), start_s=sec, duration_s=0.6)
        board = out["standings"]
        observed = board["last"]
        match = (observed.get("health"), observed.get("rank"), board["away"]) == (
            health,
            rank,
            away,
        )
        if away:
            assert not out["last"]["queue"]
        checks.append(
            dict(
                time_s=sec,
                actual=observed,
                frames=out["frames"],
                skipped=out["skipped"],
                away=board["away"],
                correct=match,
            )
        )
    assert all(q["correct"] for q in checks)
    return video, checks


def competition_case():
    # Feed actual observed enemy traits into a labelled counterfactual board.
    examples = read(ROOT / "outputs/局势与侦察/同行分析示例.json")
    sample = next(v for v in examples if v["clip"] == "C" and v["seconds"] == 2497)
    r = sample["result"]
    rid = "pivot:k-da-akali-reroll"
    b = kb.query("board", rid, level=7)["results"][0]
    s = dict(
        PROFILE,
        level=7,
        stage="4-1",
        phase="prepare",
        gold=45,
        xp=0,
        route_id=rid,
        items=[],
        shop=["-"] * 5,
        **r["patch"],
        roster={
            cell: dict(name=n, stars=1, gear=[]) for n, cell in b["positions"].items()
        },
    )
    rivals = r["competition"]["rivals"]
    comparisons = {}
    for label, opponents in [
        ("empty", []),
        ("observed", rivals),
        ("stale", [dict(o, age_ms=91000) for o in rivals]),
    ]:
        p = plan(dict(s, rivals=opponents))
        comparisons[label] = dict(
            overlap=p["guide"]["overlap"],
            scores={v["name"]: v["score"] for v in p["routes"]},
        )
    assert comparisons["empty"] == comparisons["stale"]
    assert len(comparisons["observed"]["overlap"]) == 2
    assert comparisons["observed"]["scores"] != comparisons["empty"]["scores"]
    dump(
        OUT / "同行对照.json",
        dict(
            clip="C",
            seconds=2497,
            route_id=rid,
            scope="来自侦察模块的两条真实可见对手记录，搭配人为指定的同级测试阵容。未计算对手具体持牌。",
            comparisons=comparisons,
        ),
    )


def board_coverage():
    outcomes = Counter()
    skipped = []
    with closing(sqlite3.connect(kb.DB.as_uri() + "?mode=ro", uri=True)) as db:
        for rid, level, raw in db.execute(
            "select route_id,level,payload from board order by route_id,level"
        ):
            b = json.loads(raw)
            if isinstance(b["positions"], dict):
                roster = {cell: dict(name=n) for n, cell in b["positions"].items()}
            else:
                roster = {
                    f"r{p['row']}c{p['column']}": dict(
                        name=p["unit"], gear=p.get("items", [])
                    )
                    for p in b["positions"]
                }
            candidate = advise(dict(PROFILE, route_id=rid, level=level, roster=roster))
            outcomes[rid.split(":")[0] + "_" + candidate["status"]] += 1
            if candidate["status"] != "matched":
                skipped.append(
                    dict(
                        id=rid,
                        level=level,
                        units=b["units"],
                        reason=candidate["reason"],
                    )
                )
            else:
                assert candidate["id"] == rid and candidate["level"] == level
    dump(
        OUT / "棋盘覆盖.json",
        dict(
            counts=dict(outcomes),
            skipped=skipped,
            scope="使用来源编号与同级模板自身持牌测试可查询性。同人口存在多个变体时按名单和装备匹配，不评判最优阵容。",
        ),
    )


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    cv2.setNumThreads(2)
    rows, states = historical()
    run = simulate(states)
    tests = test_evidence(states[160])
    competition_case()
    video, checks = recordings(states[216])
    board_coverage()
    stats_out = dict(
        historical=dict(Counter(r["status"] for r in rows)),
        flow=run["counts"],
        warm_settled_ms=run["warm_settled_ms"],
        pressure_tests=tests,
        hd_checked=len(checks),
        frames=video["frames"],
        skipped=video["skipped"],
        video_ref=video["last"]["reference"]["id"],
    )
    dump(
        OUT / "首局回放.json",
        dict(
            rows=rows,
            controlled=run,
            summary=stats_out,
            scope="历史37条保留真实持牌及等级。受控调度补全备战阶段、70血与第4名。S19及19.2b是回放测试配置，未核验当日客户端补丁。",
        ),
    )
    dump(OUT / "高清局势.json", checks)
    dump(
        OUT / "原速联合测试.json",
        dict(
            run=video,
            fixture_line=216,
            scope="R1 录像商店和金币。名单及物品借用首局日志第216行，血量和名次为测试条件，不能当作录像玩家实际情况。",
        ),
    )
    print(stats_out, flush=True)


if __name__ == "__main__":
    main()
