"""Closed-session telemetry for normal11. Match ordinary previous-game definitions."""

from collections import Counter
import json
import csv
from .session_paths import session_path
from .normal07_replay import stats, metrics

D = session_path("normal11")
OUT = D.parents[2] / "outputs" / "普通匹配第十局"


def load(p):
    return json.loads(p.read_text(encoding="utf-8"))


def stream(file):
    with (D / file).open(encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


def report():
    game = load(D / "game.json")
    assert game["closed"] and load(D / "one_game.json")["closed"]
    jobs = load(OUT / "操作流水.json")
    accepted = {
        e["ticket"]: e for e in stream("device.jsonl") if e["event"] == "accepted"
    }
    act = []
    for j in jobs:
        if not j["press"]:
            continue
        r = accepted[j["id"]]
        follow = act[-1]["job"].get("follow_gear") if act else None
        linked = bool(
            follow
            and r["directive_id"] == act[-1]["directive_id"]
            and all(
                r["job"].get(k) == follow.get(k)
                for k in ("kind", "pos", "item", "result")
            )
        )
        act.append(
            dict(
                r,
                k=j["job"]["kind"],
                first=j["press"][0],
                delay=r.get("seconds_since_directive"),
                reason=j.get("why"),
                latency=j.get("elapsed"),
                local=linked or not j["source"].startswith("directive"),
            )
        )
    m = metrics(act, [])
    m["unpressed"] = [j["id"] for j in jobs if not j["press"]]
    m["phases"] = {
        phase: Counter(r["k"] for r in act if r["phase"] == phase)
        for phase in {r["phase"] for r in act}
    }
    m["engaged"] = Counter(
        r["k"]
        for r in act
        if r["local"] and r["k"] in ("buy", "sell", "roll", "level", "move", "equip")
    )
    m["accepted"] = len(accepted)
    m["in_two"] = {}
    for mode in ("prepare", "same_directive", "new_directive"):
        ps = [
            r
            for r in act
            if r["phase"] == "prepare"
            and r["k"] in ("buy", "sell", "roll", "level", "move", "equip")
        ]
        gaps = [
            b["first"] - a["first"]
            for a, b in zip(ps, ps[1:])
            if a["stage"] == b["stage"]
            and (
                mode == "prepare"
                or (
                    (mode == "same_directive")
                    == (a["directive_id"] == b["directive_id"])
                )
            )
        ]
        m["in_two"][mode] = sum(g < 2 for g in gaps)
    rows = []
    gaps = {b: Counter() for _, a, b, d in m["stall"]}
    frames, busy = 0, 0
    local = []
    for e in stream("events.jsonl"):
        o = e["obs"]
        t = round(int(e["token"]) / 1000 - game["start"], 3)
        frames += 1
        if o.get("input_pending"):
            busy += 1
        if o.get("stage") and o.get("timings", {}).get("local_ms") is not None:
            local.append(o["timings"]["local_ms"])
        tr = e.get("decision_trace") or {}
        sel = tr.get("selected") or {}
        market = tr.get("market_decision") or {}
        for stage, a, b, d in m["stall"]:
            if jobs[a - 1]["press"][0] <= t < jobs[b - 1]["press"][0]:
                gaps[b][
                    o.get("input_pending")
                    or o.get("hold")
                    or sel.get("kind")
                    or market.get("block")
                    or o.get("phase")
                    or "未知"
                ] += 1
    for stage, a, b, d in m["stall"]:
        rows.append(
            [
                stage,
                a,
                b,
                d,
                jobs[a - 1]["job"]["kind"],
                jobs[b - 1]["job"]["kind"],
                "同指令"
                if accepted[a]["directive_id"] == accepted[b]["directive_id"]
                else "跨指令",
                str(gaps[b].most_common(4)),
            ]
        )
    with (OUT / "长间隔逐段.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            [
                "回合",
                "起始动作",
                "结束动作",
                "秒",
                "前一动作",
                "后一动作",
                "指令",
                "窗口内主要状态及观测条数",
            ]
        )
        writer.writerows(rows)
    m.update(frames=frames, busy=busy, local_ms=stats(local))
    (OUT / "间隔统计.json").write_text(
        json.dumps(m, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(
        {
            k: m[k]
            for k in (
                "prepare",
                "same_directive",
                "new_directive",
                "fresh_ms",
                "in_two",
                "phases",
                "engaged",
                "frames",
                "busy",
                "local_ms",
            )
        }
    )
    print(
        m["all"],
        m["local"],
        m["after10"],
        sorted(m["chains"], key=lambda x: -x["count"])[:2],
    )
    print(sorted(rows, key=lambda x: -x[3])[:5])


if __name__ == "__main__":
    report()
