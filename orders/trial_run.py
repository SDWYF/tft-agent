"""One bounded sequence in a foreground solo trial. Default command only observes."""

from __future__ import annotations

import argparse
import json
from time import monotonic, sleep, time

from vision.frames import img
from .engine import BENCH, CELLS, UNITS
from .trial_reader import BASE, TrialReader
from .trial_window import TrialWindow
from .trial_status import WORK, status

LOG = WORK / "trial_actions.jsonl"
GRID = {
    f"r{row}c{col + 1}": (x + col * dx, y)
    for row, (x, dx, y) in enumerate(
        ((596, 122, 474), (646, 126, 550), (564, 132, 634), (618, 136, 718)), 1
    )
    for col in range(7)
}
GRID.update({k: (439 + i * 129, 817) for i, k in enumerate(BENCH)})


def summary(s):
    return (
        f"{s['round'] or '回合待核'}   ·   场上 {s['count'] if s['count'] is not None else '?'}/"
        f"{s['level'] or '?'}   ·   {s['gold'] if s['gold'] is not None else '?'} 金"
        f"   ·   备战席 {len(s['loc'].keys() & set(BENCH))} 人"
    )


def key(s):
    return (
        s["round"],
        s["count"],
        s["level"],
        s["gold"],
        tuple(s["shop"]),
        sorted(s["loc"]),
    )


def receipt(a, b, slot, name):
    if not a["ready"] or not b["ready"] or a["shop"][slot - 1] != name:
        return None
    expected = a["shop"].copy()
    expected[slot - 1] = "-"
    added = b["loc"].keys() - a["loc"].keys()
    if (
        b["shop"] == expected
        and a["gold"] - b["gold"] == UNITS[name]["cost"]
        and a["loc"].keys() <= b["loc"].keys()
        and len(added) == 1
        and added <= set(BENCH)
        and key(a)[:3] == key(b)[:3]
    ):
        return next(iter(added))


class Run:
    def __init__(self, seconds=5):
        self.reader = TrialReader()
        self.win = TrialWindow()
        self.end = self.win.deadline = monotonic() + seconds
        self.frames = []
        self.last = None
        self.context = ""
        self.expected = None

    def message(self, step, *args):
        status(self.context + step, *args)

    def before(self, accept, panel=False):
        def valid(s):
            if self.expected is not None and key(s) != self.expected:
                raise RuntimeError("局面偏离计划，已撤销余下步骤")
            return accept(s)

        if (
            self.expected is not None
            and self.last
            and self.last["ready"]
            and (not panel or self.last["detail"])
            and monotonic() - self.win.last_frame < 0.12
            and valid(self.last)
        ):
            self.win.guard(True)
            return self.last
        return self.stable(valid, panel=panel)

    def poll(self, panel=False):
        self.frame = self.win.capture()
        self.last = self.reader.read(self.frame, panel)
        return self.last

    def stable(self, accept, timeout=1.35, panel=False):
        limit = min(self.end, monotonic() + timeout)
        match = None
        while monotonic() < limit:
            self.win.guard(True)
            s = self.poll(panel)
            ok = s["ready"] and accept(s)
            signature = (key(s), s["detail"]["name"] if panel else None) if ok else None
            if ok and signature == match:
                return s
            match = signature
            sleep(0.025)
        raise RuntimeError("未取得两次一致回执，已停止，不重复点击")

    def record(self, action, t, s, **fields):
        elapsed = round((monotonic() - t) * 1000)
        row = dict(at=time(), action=action, ms=elapsed, state=s, **fields)
        print(
            action, elapsed, summary(s), s["shop"], sorted(s["loc"]), fields, flush=True
        )
        self.frames.append((row, self.frame))
        return elapsed

    def flush(self):
        with LOG.open("a", encoding="utf-8") as stream:
            for row, frame in self.frames:
                path = BASE / f"live_{int(row['at'] * 1000)}.jpg"
                img(path, frame)
                stream.write(
                    json.dumps(dict(row, file=path.name), ensure_ascii=False) + "\n"
                )
        self.frames.clear()

    def inspect(self, cell, expected=None):
        start = monotonic()
        a = self.before(lambda s: cell in s["loc"], panel=True)
        x, y = a["loc"][cell]
        if expected and a["detail"]["name"] == expected:
            self.win.click(1460, 895)
            a = self.stable(
                lambda s: not s["detail"]["name"] and key(s) == key(a), panel=True
            )
        self.message("核对棋子", f"读取 {cell} 的详情头像", summary(a), "act", 3)
        self.win.click(round(x * 2048 / 852), round(y * 2.4) + 60, right=True)
        b = self.stable(lambda s: key(s) == key(a) and s["detail"]["name"], panel=True)
        if b["detail"]["name"] == a["detail"]["name"]:
            # Two identical cards can leave the panel unchanged. Clear and reopen.
            self.win.click(1460, 895)
            self.stable(
                lambda s: not s["detail"]["name"] and key(s) == key(a), panel=True
            )
            self.win.click(round(x * 2048 / 852), round(y * 2.4) + 60, right=True)
            b = self.stable(
                lambda s: key(s) == key(a) and s["detail"]["name"], panel=True
            )
        name = b["detail"]["name"]
        self.record("inspect", start, b, cell=cell, name=name)
        if expected and expected != name:
            raise RuntimeError(f"{cell} 详情与预期不符")
        return name

    def buy(self, slot, name):
        start = monotonic()
        a = self.before(
            lambda s: s["shop"][slot - 1] == name
            and s["gold"] >= UNITS[name]["cost"]
            and not set(BENCH) <= s["loc"].keys()
        )
        self.message(
            "买入",
            f"第 {slot} 格  ·  {name}  ·  {UNITS[name]['cost']} 金",
            summary(a),
            "act",
            3,
        )
        self.win.click(612 + (slot - 1) * 216, 1060)
        self.win.point(1460, 895)
        self.message("核对购买", "检查扣款、商店空位和新增棋子", summary(a), "act", 3)
        b = self.stable(lambda s: receipt(a, s, slot, name))
        cell = receipt(a, b, slot, name)
        self.record("buy", start, b, slot=slot, name=name, cell=cell)
        status("买入已确认", f"{name} 到达备战席第 {cell[1:]} 格", summary(b), "done")
        return cell

    def move(self, src, dst, swap=None):
        if src not in GRID or dst not in GRID or src == dst:
            raise ValueError("格位错误")
        t = monotonic()
        a = self.before(lambda s: src in s["loc"] and (dst in s["loc"]) == bool(swap))
        count = (
            a["count"] if swap else a["count"] + int(dst in CELLS) - int(src in CELLS)
        )
        if count > a["level"]:
            raise RuntimeError("人口已满")
        x, y = a["loc"][src]
        self.message("调整站位", f"{src}  →  {dst}，确认落点", summary(a), "act", 4)
        self.win.click(round(x * 2048 / 852), round(y * 2.4) + 59)
        limit = monotonic() + 0.68
        while monotonic() < limit:
            self.win.guard(True)
            s = self.poll()
            if s["dragging"] and s["votes"] >= 4 and s["round"] == a["round"]:
                break
        else:
            raise RuntimeError("未确认格线，停止放置")
        self.win.click(*GRID[dst])
        self.win.point(1460, 895)
        target = a["loc"].keys() if swap else (a["loc"].keys() - {src}) | {dst}
        b = self.stable(
            lambda s: s["loc"].keys() == target
            and s["count"] == count
            and s["round"] == a["round"]
            and key(s)[2:5] == key(a)[2:5]
        )
        if swap:
            self.inspect(dst, swap[0])
            self.inspect(src, swap[1])
        self.record("swap" if swap else "move", t, self.last, src=src, dst=dst)
        status("站位已确认", f"{src}  →  {dst}，人数和金币已核对", summary(b), "done")

    def battle(self, wait=45):
        t = monotonic()
        a = self.before(lambda s: s["count"] == s["level"] and s["button"])
        self.message("开始战斗", "单人试炼，等待战斗按钮消失", summary(a), "act", 4)
        self.win.click(1715, 1050)
        self.win.point(1460, 895)
        seen = 0
        while monotonic() - t < 2.5:
            sleep(0.1)
            b = self.poll()
            seen = seen + 1 if not b["button"] else 0
            if seen >= 2:
                break
        else:
            raise RuntimeError("没有确认开战，停止点击")
        self.record("start", t, b, stage=a["round"])
        status(
            "战斗观察",
            "等待下一回合，战斗期间不操作鼠标",
            "上轮  ·  " + summary(a),
            "wait",
            wait + 3,
        )
        self.flush()
        seen = 0
        while monotonic() - t < wait:
            sleep(0.38)
            if self.win.gui.GetForegroundWindow() != self.win.h:
                raise RuntimeError("游戏已切到后台，取消后续计划")
            b = self.poll()
            seen = seen + 1 if b["button"] and b["votes"] >= 4 else 0
            if seen >= 2:
                self.record("returned", t, b)
                status("战斗结束", "核对新回合、人口、商店和掉落", summary(b))
                return b
        raise RuntimeError("尚未返回已识别的备战画面")

    def execute(self, fn):
        try:
            return fn()
        except Exception as exc:
            try:
                sleep(0.15)
                self.poll(True)
            except Exception:
                pass
            status(
                "需要复核", str(exc), summary(self.last) if self.last else "", "pause"
            )
            if self.last:
                print(self.last)
                self.record("halt", monotonic(), self.last, why=str(exc))
            raise
        finally:
            self.flush()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--buy", type=int, choices=range(1, 6))
    cli.add_argument("--name", choices=UNITS)
    cli.add_argument("--inspect", choices=BENCH + CELLS)
    args = cli.parse_args()
    run = Run()
    if args.buy and args.name:
        run.execute(lambda: run.buy(args.buy, args.name))
    elif args.inspect:
        run.execute(lambda: run.inspect(args.inspect, args.name))
    else:
        print(run.poll(True))
