"""Time a real ten-second adviser stall. The input adapter is a closed local simulation."""

from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from collections import Counter
from copy import deepcopy
from time import perf_counter as now, sleep
from statistics import median
import json
import numpy as np
from .mentor_scan import OUT
from .standard_port import StandardPort, GRID
from .engine import UNITS, BENCH, ITEMS
from .duplex import DuplexSession
from .record_notes import sample_period


def unit(name, stars=1, gear=()):
    return dict(name=name, stars=stars, gear=list(gear))


class VirtualBoard:
    def __init__(self, economy=False):
        self.pieces = {
            "r4c5": unit("布隆", 2),
            "r1c3": unit("伊泽瑞尔", 2, ["女神之泪"]),
            "r1c4": unit("阿木木", 2),
            "r4c7": unit("卢锡安", 2),
            "r3c4": unit("凯隐", 2),
            "b1": unit("瑟提", 2),
            "b2": unit("妮蔻", 2),
        }
        self.gold = 54
        self.tray = ["暴风大剑", "负极斗篷", "锁子甲"]
        self.shop = ["永恩", "蕾欧娜", "佐伊", "卡特琳娜", "安妮"]
        self.drops = []
        self.avatar = [540, 590]
        self.moving = None
        self.effects = []
        self.sent = []
        self.delivered = set()
        self.level, self.xp, self.cap = 8, 2, 68
        self.core = ["永恩", "蕾欧娜", "伊泽瑞尔", "布隆"]
        self.economy = economy
        if economy:
            self.level, self.xp, self.cap = 7, 52, 60
            self.gold = 52
            self.core = ["永恩", "烬", "蕾欧娜"]
            names = ["布隆", "阿木木", "永恩", "伊泽瑞尔", "瑟提", "卢锡安", "凯隐"]
            self.pieces = {
                f"r{1 if i < 4 else 4}c{i % 4 + 1}": unit(n, 1 if n == "永恩" else 2)
                for i, n in enumerate(names)
            }
            self.pieces.update(b1=unit("蕾欧娜", 2))
            self.tray = []
            self.shop = ["布隆", "阿木木", "伊泽瑞尔", "瑟提", "卢锡安"]
            events = json.loads((OUT / "录像事件.json").read_text(encoding="utf-8"))
            self.next_shops = iter(
                [
                    r["after"]["shop"]
                    for r in events
                    if r["kind"] == "roll" and r["before"]["round"] == "4-3"
                ]
            )

    def send(self, j, s, ticket):
        # No Windows calls. A dispatch becomes visible only after release.
        k = j["kind"]
        sleep(
            dict(
                move=0.32,
                buy=0.14,
                loot=0.08,
                equip=0.30,
                sell=0.20,
                level=0.24,
                roll=0.15,
            )[k]
        )
        self.sent.append(ticket)
        return now()

    def observe(self, p, elapsed):
        for mark in (2.1, 5.3, 8.55):
            if elapsed >= mark and mark not in self.delivered:
                self.delivered.add(mark)
                self.drops = [dict(x=900, y=490, kind="blue", confirmed=True)]
                self.avatar = [540, 590]
        if self.moving and elapsed >= self.moving:
            self.drops = []
            self.moving = None
            self.gold += 1
            self.effects.append(round(elapsed, 3))
            if len(self.effects) == 1:
                self.tray.extend(["反曲之弓", "无用大棒"])
            if len(self.effects) == 2:
                self.tray.extend(["巨人腰带", "锁子甲"])
        if not p or not p["future"].done() or p.get("reflected"):
            return
        p["future"].result()
        p["reflected"] = True
        j = p["job"]
        k = j["kind"]
        if k == "level":
            self.gold -= 4 * j["xp_clicks"]
            self.xp += 4 * j["xp_clicks"]
            if self.xp >= self.cap:
                self.xp -= self.cap
                self.level += 1
                self.cap = 68
        elif k == "roll":
            self.gold -= 2
            self.shop = next(self.next_shops)
        elif k == "move":
            assert j["dst"] not in self.pieces
            self.pieces[j["dst"]] = self.pieces.pop(j["src"])
        elif k == "buy":
            n = j["name"]
            assert self.shop[j["slot"] - 1] == n and self.gold >= UNITS[n]["cost"]
            self.gold -= UNITS[n]["cost"]
            self.shop[j["slot"] - 1] = "-"
            self.pieces[next(x for x in sorted(BENCH) if x not in self.pieces)] = unit(
                n
            )
        elif k == "sell":
            self.gold += UNITS[self.pieces.pop(j["src"])["name"]]["cost"]
        elif k == "equip":
            self.tray.remove(j["item"])
            holder = self.pieces[j["pos"]]
            worn = holder["gear"]
            if j.get("result"):
                import tft

                slot = next(q for q in worn if ITEMS[q]["category"] == "散件")
                assert tft.combine(slot, j["item"])["name"] == j["result"]
                worn.remove(slot)
            worn.append(j.get("result", j["item"]))
        elif k == "loot":
            self.moving = elapsed + 0.60


def run(seconds=10, economy=False, full=False):
    OUT.mkdir(exist_ok=True, parents=True)
    board = VirtualBoard(economy)
    if full:
        board.pieces.update(
            r1c6=unit("盖伦", 2), r2c3=unit("贾克斯", 2), r4c2=unit("辛德拉", 2)
        )
        names = "纳尔 纳尔 佛耶戈 吉格斯 吉格斯 佐伊 佐伊 妮蔻 奥拉夫".split()
        board.pieces.update({f"b{i}": unit(n) for i, n in enumerate(names, 1)})
        board.shop = ["永恩", "蕾欧娜", "卡特琳娜", "安妮", "伊莉丝"]
    port = StandardPort(board)
    port.enabled = set("want loot move buy sell equip position last_fight".split())
    if economy:
        port.enabled.update(["level", "roll"])
    port.serial = 0
    ledger = deepcopy(board.pieces)
    frames = 0
    events = []
    issues = []
    err = []
    owners = Counter()
    f = np.zeros((1152, 2048, 3), dtype=np.uint8)

    def log(event, **d):
        events.append(dict(t=round(now() - start, 4), event=event, **d))

    def icons(frame, loc, roster, pos):
        return board.pieces[pos]["gear"]

    def adviser(ticket):
        began = now()
        sleep(seconds)
        return dict(id=ticket["id"], text="仅用于离线延迟测量"), now() - began

    try:
        with (
            DuplexSession() as d,
            ThreadPoolExecutor(1) as wait,
            patch("orders.standard_port.emit", log),
            patch("orders.standard_port.icon_name", icons),
        ):
            start = now()
            future = None
            while True:
                ts = now()
                elapsed = ts - start
                if future and future.done():
                    break
                if elapsed > seconds + 4:
                    raise RuntimeError("未取得模拟策略请求")
                board.observe(port.pending, elapsed)
                loc = {
                    k: (round(GRID[k][0] * 852 / 2048), round((GRID[k][1] - 70) / 2.4))
                    for k in board.pieces
                }
                s = dict(
                    mode="normal",
                    set=19,
                    stage="4-2" if economy else "4-3",
                    phase="prepare",
                    own_board=True,
                    geometry_verified=True,
                    health=54,
                    level=board.level,
                    rank=4,
                    gold=board.gold,
                    xp=board.xp,
                    xp_needed=board.cap,
                    shop=board.shop.copy(),
                    roster=deepcopy(ledger),
                    items=board.tray.copy(),
                    seconds_left=round(23 - elapsed, 2),
                    tray_visible=True,
                    bench_clear_slots=len(set(BENCH) - set(loc)),
                    plan=dict(core=board.core, target_level=8),
                    request_review=True,
                    drops=deepcopy(board.drops),
                    avatar=board.avatar.copy(),
                    drops_verified=bool(board.drops),
                    obstacles=[],
                )
                port.reconcile(s, dict(loc=loc), f, ts)
                ledger = s["roster"]
                lineup = d.intent(s)
                view = d.tick(
                    s, observed_ms=ts * 1000, shared_clock=True, lineup=lineup
                )
                ticket = d.lane.ticket()
                if not future and ticket:
                    start = now()
                    future = wait.submit(adviser, ticket)
                if view.get("errors"):
                    err.append(str(view["errors"])[:150])
                if view.get("hold"):
                    issues.append(view["hold"])
                for name in view.get("ready", []):
                    owners[name] += 1
                if future:
                    port.submit(s, view)
                frames += 1
                period = sample_period(
                    dict(
                        phase="prepare",
                        input_pending=port.pending["job"]["kind"]
                        if port.pending
                        else None,
                    ),
                    0,
                )
                sleep(max(0, period - (now() - ts)))
            reply, taken = future.result()
            accepted = d.lane.submit(reply)
    finally:
        port.worker.shutdown()
        port.reader.close()
    submitted = [x for x in events if x["event"] == "accepted"]
    gaps = [b["t"] - a["t"] for a, b in zip(submitted, submitted[1:])]
    report = dict(
        delay_s=round(taken, 4),
        late_reply_used=accepted,
        observations=frames,
        ready=owners,
        errors=err,
        holds=Counter(issues),
        busy_reads=port.busy_read,
        sent=len(board.sent),
        by_kind=Counter(x["job"]["kind"] for x in submitted),
        receipts=port.count,
        median_gap=round(median(gaps), 3) if gaps else None,
        time_by_second=Counter(int(x["t"]) for x in submitted),
        pickup_effects=board.effects,
        ledger_match=ledger == board.pieces,
        pending=bool(port.pending),
        level=board.level,
        gold=board.gold,
        tray=board.tray,
        enabled=sorted(port.enabled),
    )
    (
        OUT
        / (
            "满席延迟模拟.json"
            if full
            else "经济延迟模拟.json"
            if economy
            else "主控延迟模拟.json"
        )
    ).write_text(
        json.dumps(dict(summary=report, events=events), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(str(report)[:760])
    print([(round(x["t"], 2), x["job"]["kind"], x.get("source")) for x in submitted])
    return report


if __name__ == "__main__":
    run()
    run(economy=True)
    run(full=True)
