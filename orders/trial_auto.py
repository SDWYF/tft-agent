"""Local trial planner. No model or remote calls in the action loop."""

from __future__ import annotations

import argparse
from collections import Counter
import json
from time import monotonic, time

from .trial_run import Run, UNITS, BENCH, CELLS, WORK, summary, key, status
from .trial_economy import Trade, funding, threshold

BUDGET = {"buy": 0.75, "move": 1.05, "inspect": 1.15, "battle": 0.85, "upgrade": 6.4}
METRICS = WORK / "trial_batches.jsonl"


def plan(s, known, fight=False, reserve=0, stars=None):
    if (
        not s["ready"]
        or known.keys() != s["loc"].keys()
        or any(n not in UNITS for n in known.values())
    ):
        return []
    if reserve < 0:
        raise ValueError("留金不得为负数")
    stars = stars or {}
    upgrade = funding(s, known, stars, reserve)
    if upgrade:
        return [upgrade] + ([("battle",)] if fight and s["count"] == s["level"] else [])
    owned = Counter(known.values())
    bench = {k: n for k, n in known.items() if k in BENCH}
    field = {k: n for k, n in known.items() if k in CELLS}
    cash = s["gold"] - max(reserve, threshold(s["gold"]))
    todo = []
    # Avoid issuing a normal purchase when a three-copy merge needs a different receipt.
    for j, n in enumerate(s["shop"], 1):
        if (
            owned[n] != 1
            or n not in UNITS
            or len(bench) + len(todo) >= 9
            or any(stars.get(k) != 1 for k, v in known.items() if v == n)
        ):
            continue
        cost = UNITS[n]["cost"]
        if cash >= cost:
            todo.append(("buy", j, n))
            cash -= cost
            owned[n] += 1
    while len(field) < s["level"] and bench:
        traits = {t for n in field.values() for t in UNITS[n]["traits"]}
        need_tank = not any("坦克" in UNITS[n]["role"] for n in field.values())

        def priority(k):
            n = bench[k]
            unit = UNITS[n]
            return (
                int(need_tank and "坦克" in unit["role"]),
                int(n not in field.values() and bool(traits & set(unit["traits"]))),
                unit["cost"],
                unit["stats"]["hp"],
            )

        src = max(sorted(bench), key=priority)
        n = bench.pop(src)
        row = 1 if UNITS[n]["stats"]["range"] < 3 else 4
        dst = next(
            (
                f"r{row}c{c}"
                for c in (4, 3, 5, 2, 6, 1, 7)
                if f"r{row}c{c}" not in field
            ),
            None,
        )
        if not dst:
            break
        todo.append(("move", src, dst))
        field[dst] = n
    if fight and len(field) == s["level"]:
        todo.append(("battle",))
    return todo


def batch(
    run,
    roster,
    fight=False,
    reserve=0,
    remaining=8,
    origin=None,
    stars=None,
    trade=None,
):
    t = monotonic() if origin is None else origin
    run.win.deadline = run.end = t + remaining - 0.45
    idx = len(run.win.clicks)
    info = dict(at=time(), remaining=remaining, completed=0)
    try:
        s = run.stable(lambda _: True, panel=True)
        info["observed_ms"] = round((monotonic() - t) * 1000)
        stars = stars if stars is not None else {}
        queue = plan(s, roster, fight, reserve, stars)
        info["plan"] = queue
        info["planned_ms"] = round((monotonic() - t) * 1000)
        if not queue:
            raise RuntimeError("局面与名单不符或没有可执行步骤")
        for j, command in enumerate(queue, 1):
            op, *args = command
            if monotonic() + BUDGET[op] > run.end:
                raise RuntimeError("剩余时间不足，已保留收尾时间")
            run.context = f"{j}/{len(queue)}  "
            run.expected = key(s)
            if op == "buy":
                position = run.buy(*args)
                roster[position] = args[1]
                stars[position] = 1
            elif op == "move":
                run.move(*args)
                roster[args[1]] = roster.pop(args[0])
                stars[args[1]] = stars.pop(args[0], None)
            elif op == "upgrade":
                if trade is None:
                    raise RuntimeError("缺少星级和售价核验")
                trade.upgrade(run, roster, stars, *args)
            elif op == "battle":
                run.battle()
            s = run.last
            info["completed"] = j
        if queue[-1][0] != "battle":
            status("计划完成", f"{len(queue)} 步已核对，等待下一轮", summary(s), "done")
    except Exception as exc:
        info["halt"] = str(exc)
        raise
    finally:
        clicks = run.win.clicks[idx:]
        info["first_ms"] = round((clicks[0] - t) * 1000) if clicks else None
        info["last_ms"] = round((clicks[-1] - t) * 1000) if clicks else None
        info["elapsed_ms"] = round((monotonic() - t) * 1000)
        print(info, flush=True)
        with METRICS.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(info, ensure_ascii=False) + "\n")
        run.context = ""
        run.expected = None
    return info


def operate(run, trade, roster, stars, args):
    """Keep reads and policy in one process. Recheck all unknown cards on entry."""
    from time import sleep
    from .trial_status import STOP

    start = monotonic()
    for turn in range(args.turns):
        if turn:
            start = monotonic()
        run.end = run.win.deadline = start + args.seconds - 0.45
        s = run.stable(lambda _: True, panel=True)
        if set(roster) - s["loc"].keys():
            raise RuntimeError("棋子数量减少，暂停以核对变动")
        run.expected = key(s)
        cells = sorted(s["loc"].keys() - roster.keys())
        unknown = cells[::2] + cells[1::2]
        for j, k in enumerate(unknown, 1):
            if run.end - monotonic() < 1.2:
                raise RuntimeError("扫描预算不足，停止输入")
            run.context = f"辨认 {j}/{len(unknown)}  "
            roster[k] = run.inspect(k)
            stars[k] = trade.panel_star(run.frame)
        run.context = ""
        run.expected = None
        if args.scan:
            print(
                json.dumps(
                    dict(
                        roster=roster,
                        stars=stars,
                        plan=plan(s, roster, args.fight, args.reserve, stars),
                    ),
                    ensure_ascii=False,
                )
            )
            status(
                "扫描完成",
                f"已检查 {len(roster)} 名棋子，未买卖",
                summary(run.last),
                "done",
            )
            return
        info = batch(
            run, roster, args.fight, args.reserve, args.seconds, start, stars, trade
        )
        run.flush()
        if info["plan"][-1][0] != "battle" or STOP.exists():
            break
        if not run.last["ready"]:
            raise RuntimeError("新回合尚未校准，已保留现场")
        sleep(0.05)
    status("本轮结束", "计划已执行，暂停输入", summary(run.last), "done")


def monitor(run):
    from .trial_status import STOP, read_json, STATE
    from time import sleep

    last = None
    while not STOP.exists() and run.win.gui.IsWindow(run.win.h):
        if run.win.h != run.win.gui.GetForegroundWindow():
            sleep(0.45)
            continue
        try:
            s = run.poll()
        except RuntimeError:
            break
        line = summary(s)
        msg = (
            ("观察中", "仅读图，未接管鼠标")
            if s["ready"]
            else (
                ("等待备战", "当前无战斗按钮，不发送输入")
                if not s["button"]
                else ("等待核对", "回合、棋子或商店未读全，停止输入")
            )
        )
        stamp = (line, msg)
        cur = read_json(STATE)
        if stamp != last or cur.get("mode") != "idle":
            if (
                cur.get("mode") in ("act", "work", "wait")
                and time() - cur["time"] < cur["ttl"]
            ):
                sleep(0.5)
                continue
            if cur.get("mode") in ("done", "pause") and time() - cur["time"] < 12:
                sleep(0.6)
                continue
            status(*msg, line, "idle")
            last = stamp
        sleep(0.6)


def main():
    parser = argparse.ArgumentParser(
        description="试炼局内策略。默认只读一帧，切走停止操作。"
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--play", action="store_true", help="允许试炼买卖、升星与站位")
    group.add_argument(
        "--scan", action="store_true", help="右键核对身份，输出计划，禁止买卖"
    )
    group.add_argument("--monitor", action="store_true", help="持续观察，禁止输入")
    parser.add_argument("--reserve", type=int, default=0)
    parser.add_argument("--turns", type=int, choices=range(1, 5), default=1)
    parser.add_argument("--seconds", type=float, default=15)
    parser.add_argument("--fight", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.seconds <= 90 or args.reserve < 0:
        parser.error("请设置 1 至 90 秒的行动预算与非负留金")
    run = Run()
    if args.monitor:
        return monitor(run)
    if not args.play and not args.scan:
        print(run.poll(True))
        return
    status("预热", "载入本地星级和售价模板", mode="work", ttl=10)
    trade = Trade()
    run.execute(lambda: operate(run, trade, {}, {}, args))


if __name__ == "__main__":
    main()
