"""Offline replay of normal10 (match 9). Reads archived observations, no device."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from orders.commander_bridge import Advice


ROOT = Path(__file__).resolve().parents[1]
RAW = Path("local/trials/normal10")
OUT = ROOT / "outputs/第九局协同修复/军师"


def run():
    rows = json.loads((ROOT / "work/review09/tenth.json").read_text(encoding="utf-8"))
    game = json.loads((RAW / "game.json").read_text(encoding="utf-8"))
    guide = json.loads((RAW / "lineup_guide.json").read_text(encoding="utf-8"))["guide"]
    orders = []
    with (RAW / "director.jsonl").open(encoding="utf-8") as f:
        for line in f:
            order = json.loads(line)
            if any(j in ("f 12", "f 15") for j in order.get("jobs", [])):
                orders.append([order["stage"], round(order["time"] - game["wall"], 3)])
    costs, events, reloads, observed = [], [], [], []
    waiting, resumed, warnings = {}, {}, {}
    with TemporaryDirectory(dir=ROOT / "work") as tmp:

        def start():
            a = Advice()
            a.bind_run(Path(tmp), game["start"])
            return a

        a = start()
        last = rows[0]["t"]
        try:
            for row, raw in event_pairs(rows, game["start"]):
                obs = raw["obs"]
                now, stage = row["t"], row["stage"]
                if now - last > 5:
                    before = a.core.game
                    a.close()
                    a = start()
                    assert a.core.game == before
                    reloads.append([stage, now, (a.core.plan or {}).get("due")])
                last = now
                observed.extend([stage, now, e["kind"]] for e in row["review"] or [])
                s = dict(
                    mode="normal",
                    set=19,
                    normal_coordination=True,
                    own_board=True,
                    pts=now,
                    stage=stage,
                    phase=row["phase"],
                    health=row["hp"],
                    level=row["lv"],
                    gold=row["g"],
                    seconds_left=row["sec"],
                    commander_busy=bool(row["pending"]),
                    route_id=row["route"],
                    items=row["items"],
                    shop=row["shop"],
                    macro_control=dict(stop_chase=row["stop"]),
                    roster=raw["roster"],
                    dragging=obs.get("selling"),
                    choice=obs.get("menu"),
                    conflicts=(obs.get("identity_check") or {}).get("missing"),
                )
                info = dict(obs.get("lineup") or {}, guide=guide)
                t = perf_counter_ns()
                a.observe(s, info)
                costs.append((perf_counter_ns() - t) / 1000)
                assert not a.last_error
                c = s.get("commander") or {}
                if c.get("waiting"):
                    waiting.setdefault(stage, now)
                elif (
                    stage in waiting
                    and a.core.waiting is None
                    and row["sec"] is not None
                ):
                    resumed.setdefault(stage, now)
                if c.get("route_warning"):
                    warnings.setdefault(stage, [now, c["route_warning"]])
                for e in c.get("events", []):
                    events.append([stage, now, e["kind"], e["text"]])
            triggers = a.core.triggers
            assert all(len(v) <= 2 for v in triggers.values())
            assert triggers["4"] == ["4-3", "4-5"]
            assert all(warnings[stage][0] < t for stage, t in orders)
            assert all(stage in resumed for stage in ("4-5", "4-7", "5-2"))
            assert len(reloads) == 6
        finally:
            a.close()
    costs.sort()
    return dict(
        frames=len(rows),
        reloads=reloads,
        recorded=observed,
        events=events,
        triggers=triggers,
        countdown_retry={k: [v, resumed.get(k)] for k, v in waiting.items()},
        warning_first=warnings,
        level_orders=orders,
        observe_us={
            str(p): round(costs[int(len(costs) * p / 100)], 2) for p in (50, 95, 99)
        },
        scope="逐条对齐归档观测和原始事件，使用当帧记录的名单确认位、持装、输入占用、菜单和拖动状态。假设己方视角，不复原遮挡及视觉置信度。提示与实录指令时间对照，不发送指令。",
    )


def event_pairs(rows, start):
    with (RAW / "events.jsonl").open(encoding="utf-8") as f:
        for row, line in zip(rows, f, strict=True):
            raw = json.loads(line)
            assert round(int(raw["token"]) / 1000 - start, 3) == row["t"]
            yield row, raw


if __name__ == "__main__":
    result = run()
    OUT.mkdir(parents=True, exist_ok=True)
    text = json.dumps(result, ensure_ascii=False, indent=2)
    (OUT / "第九局军师重放.json").write_text(text + "\n", encoding="utf-8")
    print(text)
