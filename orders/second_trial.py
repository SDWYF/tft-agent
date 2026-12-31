"""An attended solo-trial session. Only explicit, fresh, local batches may send input."""

from __future__ import annotations

import concurrent.futures as cf
import json
import time
import os
import sys
import traceback
from collections import Counter

import cv2
import numpy as np
from .trial_status import atomic, read_json, STOP
from .story_panel import publish, D
from .session_paths import ASSETS
from .match_movie import Shared
from .match_controller import Match, GRID
from .match_advice import advise
from .game_gear import inventory
from .engine import UNITS, ITEMS, NEED, BENCH
from .board_vision import ncc
from .trial_reader import resize
from .match_hud import _templates
from .sweep import detect_loot, waypoints
from vision.frames import img, load

NOW = time.monotonic
CANCEL = D / "pause.flag"


def write_event(event_type, **fields):
    with (D / "actions.jsonl").open("a", encoding="utf-8") as f:
        f.write(
            json.dumps(
                dict(wall=time.time(), kind=event_type, **fields), ensure_ascii=False
            )
            + "\n"
        )


def compact(s):
    return {
        k: s.get(k)
        for k in (
            "round",
            "level",
            "count",
            "xp",
            "gold",
            "shop",
            "phase",
            "button",
            "choice",
            "loc",
            "off",
            "detail",
            "drops",
            "avatar",
            "items",
        )
    }


def note(cell):
    if cell.startswith("b"):
        return f"备战席第{cell[1:]}格"
    return f"第{cell[1]}排第{cell[-1]}格"


def player(name, star=1, gear=None):
    return dict(name=name, stars=star, gear=gear)


def bar_length(frame):
    b, g, r = cv2.split(resize(frame)[977:979, 298:496].astype(np.int16))
    xs = np.where((b > 120) & (g > 110) & (b - r > 40))[1]
    return int(xs.max()) + 1 if xs.size else 0


def earned_xp(before, after, previous_bar, current_bar):
    level = before.get("level")
    if not level or not NEED.get(level) or after.get("level") not in (level, level + 1):
        return False
    if not after.get("button") or None in (after.get("gold"), before.get("gold")):
        return False
    if after["gold"] < before["gold"] - 4:
        return False
    if after["level"] == level + 1:
        return True
    if None not in (before["xp"], after["xp"]):
        return after["xp"] == before["xp"] + 4
    # During pickups, cash may increase despite a successful purchase.
    return abs(current_bar - previous_bar - 198 * 4 / NEED[level]) <= 1.5


class Solo(Match):
    def __init__(self, tag):
        super().__init__()
        self.tag = tag
        self.sharing = Shared()
        self.pool = cf.ThreadPoolExecutor(max_workers=3, thread_name_prefix="read-only")
        self.plan = {}
        self.roster = {}
        self.reviewed = set()
        self.inflight = None
        self.composition = ""
        self.reason = ""
        self.headline = ""
        self.last_stage = ""
        self.idx = 0
        self.nsteps = 0
        self.w.capture = self.grab
        self.w.prev = None
        self.active = False
        self.discarded = []
        self.known = read_json(D / "notebook.json")
        if self.known.get("tag") != tag:
            self.known = {}
        self.roster = self.known.get("roster", {})
        self.reviewed.update(self.known.get("reviewed", []))
        self.last_hint = None
        self.last_mark = 0
        self.verified = {}
        for folder in dict.fromkeys((ASSETS, D)):
            for name, (stem, j) in read_json(folder / "shop_verified.json").items():
                if (
                    name in UNITS
                    and stem.isdigit()
                    and 1 <= j <= 5
                    and (folder / (stem + ".jpg")).is_file()
                ):
                    x = 574 + (j - 1) * 216
                    self.verified[name] = resize(load(folder / (stem + ".jpg")))[
                        1008:1090, x : x + 105
                    ].copy()

    def grab(self):
        self.w.guard()
        f, t, h = self.sharing.pull()
        if h != self.w.h:
            raise RuntimeError("画面来源已变化")
        self.w.last_frame = t
        return f

    def check_run(self):
        self.w.guard(True)
        if CANCEL.exists() or STOP.exists():
            raise ValueError("收到停止请求")
        rec = read_json(D / (self.tag + ".json"))
        if (
            rec.get("closed")
            or rec.get("failed")
            or time.time() - rec.get("wall_now", 0) > 6
        ):
            raise RuntimeError("录制异常，已停止对局输入")

    def check(self, board=True):
        self.check_run()
        s = super().check(board)
        if not s["round"] or s.get("choice"):
            raise ValueError("回合或菜单遮挡，停止按原计划输入")
        return s

    def read(self, wait=0):
        s = super().read(wait)
        if hasattr(self, "roster"):
            if s.get("round"):
                self.last_stage = s["round"]
            s["choice"] = (
                _templates().choice(resize(self.raw)) if not s["button"] else None
            )
            if s["button"] and not s["dragging"]:
                # Equipped units on the outer files have a raised health bar.
                for u, v in s["off"]:
                    candidates = [
                        k
                        for k in self.roster
                        if k.startswith("r")
                        and k not in s["loc"]
                        and abs(GRID[k][0] - u * 2048 / 852) < 34
                        and 103 < GRID[k][1] - v * 2.4 < 149
                    ]
                    if len(candidates) == 1:
                        s["loc"][candidates[0]] = (u, v + 13)
                occupied = sum(
                    k.startswith("r") and k not in self.non_players for k in s["loc"]
                )
                if occupied <= (s["level"] or 10):
                    s["count"] = max(s.get("count") or 0, occupied)
            if s["button"] and not s["dragging"] and "?" in s["shop"]:
                f = resize(self.raw)
                for j, n in enumerate(s["shop"]):
                    if n != "?":
                        continue
                    x = 574 + j * 216
                    matches = [
                        name
                        for name, ref in self.verified.items()
                        if ncc(f[1000:1096, x - 8 : x + 114], ref) > 0.89
                    ]
                    if len(matches) == 1:
                        s["shop"][j] = matches[0]
        return s

    def scan(self):
        f = self.raw
        s = self.s
        scan = detect_loot(f, dict(s, obstacles=[]))
        s.update(scan)
        s["items"] = inventory(f)
        return s

    def store(self, reason, save=True):
        s = self.scan()
        tag = str(time.time_ns() // 1000000)
        if save:
            img(D / (tag + ".jpg"), self.raw)
        img(D / "live.jpg", self.raw)
        img(
            D / "thumb.jpg",
            cv2.resize(self.raw, (576, 324), interpolation=cv2.INTER_AREA),
        )
        atomic(D / "state.json", compact(s))
        write_event(
            "observation",
            label=reason,
            shot=tag if save else None,
            ms=round((NOW() - self.start) * 1000),
            s=compact(s),
        )
        self.keep()

    def keep(self):
        atomic(
            D / "notebook.json",
            dict(tag=self.tag, roster=self.roster, reviewed=sorted(self.reviewed)),
        )

    def show(self, title, detail, kind="plan", caption=None):
        s = self.s
        publish(
            title,
            detail,
            stage=s.get("round") or self.last_stage,
            gold=s.get("gold"),
            level=s.get("level"),
            kind=kind,
            headline=caption or self.headline or "核对本回合的商店、战利品和站位",
        )
        self.last_mark = NOW()

    def step(self, label, what):
        self.check_run()
        if label == "调整经济":
            return
        text = self.reason or what
        if label in ("买牌", "兑现闲牌"):
            self.show(what, text, "buy")
        elif label == "调整站位":
            a, b = what.split(">")
            name = self.roster.get(a, {}).get("name", "弈子")
            self.show(
                "调整站位  ·  " + name, f"{note(a)}移至{note(b)}。{text}", "arrange"
            )
        elif label == "装备分配":
            self.show("重新分配装备", text, "equip")
        elif label == "核对身份":
            self.show("核对弈子与星级", text, "plan")
        else:
            self.show(label, text, "draft")

    def refresh_advice(self, offers=None):
        s = self.s
        if not self.roster:
            return
        bag = inventory(self.raw)
        try:
            advice = advise(
                self.roster,
                s.get("shop") or ["-"] * 5,
                s.get("level") or self.plan.get("level", 1),
                s.get("gold"),
                items=[n for n in bag if n in ITEMS],
                offers=offers or [],
                mode="trial",
                xp=s.get("xp"),
                goal=self.plan.get("goal", {}),
            )
            self.last_hint = advice
            atomic(D / "advice.json", advice)
            write_event(
                "lookup",
                stage=self.last_stage,
                roster=self.roster,
                items=bag,
                shop=s.get("shop"),
                offers=offers,
                advice=advice,
            )
            return advice
        except (ValueError, TypeError, KeyError) as e:
            write_event("advice_unavailable", error=str(e))

    def remember(self, mapping):
        for k, n in mapping.items():
            if k not in GRID:
                raise ValueError("格位错误")
            if n is None:
                self.roster.pop(k, None)
                continue
            if isinstance(n, str):
                st = int(n[-1]) if n[-1:] in ("1", "2", "3") else 1
                if n[-1:] in ("1", "2", "3"):
                    n = n[:-1]
                n = player(n, st)
            if n["name"] not in UNITS:
                raise ValueError("不在本地赛季表 " + n["name"])
            self.roster[k] = n

    def move(self, src, dst):
        s = self.check()
        if src not in GRID or dst not in GRID or src == dst:
            raise ValueError("目标格错误")
        if (
            src not in s["loc"]
            and src not in self.roster
            and src not in self.non_players
        ):
            raise ValueError(src + "未定位")
        self.step("调整站位", src + ">" + dst)
        xy = self.cell(src) if src in s["loc"] else (GRID[src][0], GRID[src][1] - 18)
        self.w.click(*xy)
        pick = self.read(0.078)
        f = resize(self.raw)
        selected = (
            pick["dragging"]
            or _templates().selling(f)
            or (
                pick["shop"] == ["?"] * 5
                and f[1025:1080, 570:780].std() < 15
                and (src not in pick["loc"] or src in self.non_players)
            )
        )
        if not selected:
            raise ValueError("选中状态需复核")
        self.check_run()
        self.w.click(*GRID[dst])
        self.w.point(1457, 898)
        b = self.read(0.133)
        if b["dragging"] or (
            dst not in b["loc"]
            and dst not in self.non_players
            and src not in self.non_players
        ):
            b = self.read(0.15)
            if b["dragging"] or dst not in b["loc"]:
                raise ValueError("落点待核对")
        a1 = self.roster.pop(src, None)
        a2 = self.roster.pop(dst, None)
        if a1:
            self.roster[dst] = a1
        if a2:
            self.roster[src] = a2
        if src in self.non_players:
            self.non_players.remove(src)
            self.non_players.add(dst)

    def click_econ(self, op):
        s = self.check()
        previous_bar = bar_length(self.raw) if op == "xp" else 0
        if s["gold"] is None or s["gold"] < (4 if op == "xp" else 0):
            raise ValueError("余额不足或待核")
        if op == "xp" and s["level"] in (None, 10):
            raise ValueError("未确认可升级")
        if op == "roll" and (s["locked"] or "?" in s["shop"]):
            raise ValueError("商店未完整识别")
        self.w.click(385, 1019 if op == "xp" else 1100)
        self.w.point(1460, 897)
        for _ in range(7):
            a = self.read(0.04)
            if op == "xp" and a["level"] is not None:
                if earned_xp(s, a, previous_bar, bar_length(self.raw)):
                    return
            if op == "roll" and a["shop"] != s["shop"] and a["gold"] is not None:
                if "?" not in a["shop"]:
                    return
        if op == "roll" and a["shop"] != s["shop"]:
            return
        raise ValueError("经济变化待回读")

    def acquire(self, j):
        s = self.check()
        if not 1 <= j <= 5:
            raise ValueError("无效商店格")
        name = s["shop"][j - 1]
        if name not in UNITS:
            raise ValueError("商店未读清")
        matches = [
            k for k, p in self.roster.items() if name == p["name"] and p["stars"] == 1
        ]
        self.show(
            "购入" + name + ("  ·  争取升星" if len(matches) >= 2 else ""),
            self.reason or "补充所需弈子，再核对余额、卡槽和备战席。",
            "buy",
        )
        t = NOW()
        super().single("buy:" + str(j))
        a = self.read(0.095)
        added = (a["loc"].keys() - s["loc"].keys()) & set(BENCH)
        gone = s["loc"].keys() - a["loc"].keys()
        if len(matches) >= 2:
            a = self.read(0.32)
            added = (a["loc"].keys() - s["loc"].keys()) & set(BENCH)
            gone = s["loc"].keys() - a["loc"].keys()
            possible = set(matches) & a["loc"].keys() | added
            if len(possible) == 1:
                for k in matches:
                    self.roster.pop(k, None)
                self.roster[next(iter(possible))] = player(name, 2)
            else:
                for k in matches:
                    if k not in a["loc"]:
                        self.roster.pop(k, None)
        elif len(added) == 1 and not gone:
            self.roster[next(iter(added))] = player(name)
        self.reviewed.add(name)
        self.keep()
        write_event(
            "bought",
            name=name,
            stage=self.last_stage,
            j=j,
            ms=round((NOW() - t) * 1000),
        )

    def parallel_hint(self, frame, state, roster):
        items = inventory(frame)
        advice = advise(
            roster,
            state["shop"],
            state["level"] or 1,
            state["gold"],
            items=[n for n in items if n in ITEMS],
            xp=state.get("xp"),
            mode="trial",
            goal=self.plan.get("goal", {}),
        )
        return dict(
            summary=advice["summary"],
            items=items,
            priority=advice["priority"],
            evidence=advice["evidence"],
            buys=advice["buys"][:3],
            gear=advice["gear"][:3],
            paths=advice["paths"][:2],
        )

    def walk(self, pts, *, manual=False):
        for x, y in pts[:4]:
            a = self.check()
            if a.get("detail", {}).get("name"):
                self.w.click(1460, 895)
                a = self.read(0.075)
            if not (356 <= x <= 1660 and 150 <= y <= 750):
                raise ValueError("超出训练场")
            scan = detect_loot(self.raw, dict(a, obstacles=[]))
            if not manual and not scan["drops"]:
                time.sleep(0.17)
                a = self.check()
                scan = detect_loot(self.raw, dict(a, obstacles=[]))
                if not scan["drops"]:
                    break
            if time.perf_counter() - self.w.last_frame > 0.36:
                a = self.check()
                scan = detect_loot(self.raw, dict(a, obstacles=[]))
            start = scan.get("avatar") or a.get("avatar")
            if not manual:
                if any(
                    (x - px) ** 2 + (y - py) ** 2 < rad**2
                    for px, py, rad in scan.get("obstacles", [])
                ):
                    continue
                if any(
                    (d["x"] - x) ** 2 + (d["y"] - y) ** 2 < 55**2 for d in scan["drops"]
                ):
                    continue
                if not scan["drops"]:
                    break
            self.w.click(int(x), int(y), True)
            t0 = NOW()
            future = self.pool.submit(
                self.parallel_hint, self.raw, a, self.roster.copy()
            )
            distance = np.linalg.norm(np.subtract(start or [950, 530], [x, y]))
            budget = max(0.42, min(2.3, 0.20 + distance / 500))
            # Ordinary walk commands remain active while a non-movement action
            # is confirmed, e.g. XP or buying a card selected before the walk.
            spent = 0
            if self.inflight and a.get("gold") is not None:
                cmd = self.inflight[0]
                if cmd == "xp" and a["gold"] >= 4 and a.get("level") not in (None, 10):
                    self.inflight.pop(0)
                    self.click_econ("xp")
                    spent = 4
                elif cmd.startswith("buy:"):
                    j = int(cmd[4:])
                    name = a["shop"][j - 1]
                    if name in UNITS and a["gold"] >= UNITS[name]["cost"]:
                        self.inflight.pop(0)
                        self.acquire(j)
                        spent = UNITS[name]["cost"]
            polls = 0
            empty = 0
            while NOW() - t0 < budget:
                self.check_run()
                b = self.read(min(0.09, max(0.015, budget - (NOW() - t0))))
                if not b["button"]:
                    raise ValueError("拾取时画面变化")
                scan = detect_loot(self.raw, dict(b, obstacles=[]))
                polls += 1
                if (
                    scan["avatar"]
                    and np.linalg.norm(np.subtract(scan["avatar"], [x, y - 30])) < 43
                ):
                    break
                empty = empty + 1 if not scan["drops"] else 0
                if (
                    not manual
                    and empty >= 3
                    and None not in (a["gold"], b["gold"])
                    and b["gold"] > a["gold"] - spent
                ):
                    break
                if (
                    polls >= 4
                    and start
                    and scan["avatar"]
                    and np.linalg.norm(np.subtract(start, scan["avatar"])) < 25
                ):
                    break
            detail = (
                future.result() if future.done() and not future.exception() else None
            )
            write_event(
                "walk",
                stage=self.last_stage,
                src=start,
                dst=[x, y],
                after=scan.get("avatar"),
                overlap=detail,
                elapsed=round(NOW() - t0, 3),
                gold_in=a["gold"],
                gold_out=self.s["gold"],
            )

    def collect(self):
        self.check()
        if self.s["detail"]["name"]:
            self.w.click(1460, 895)
            self.read(0.10)
        seen = set()
        for attempt in range(3):
            s = self.check()
            sn = detect_loot(self.raw, dict(s, obstacles=[]))
            # Opening an orb can spawn bouncing coins one animation later.
            for retry in range(4):
                if sn["drops"] and sn["avatar"]:
                    break
                s = self.read(0.155)
                sn = detect_loot(self.raw, dict(s, obstacles=[]))
            if not sn["drops"]:
                break
            s2 = dict(s, obstacles=[], phase="prepare", choice=None)
            pts = waypoints(self.raw, s2)
            if not pts:
                self.read(0.21)
                continue
            key = tuple((int(x) // 60, int(y) // 60) for x, y in pts[:2])
            if key in seen:
                break
            seen.add(key)
            n = sum(x["kind"] == "blue" for x in sn["drops"])
            self.show(
                "拾取蓝色法球" if n else "沿空地收集金币",
                "从棋盘边缘绕行，让小小英雄穿过掉落点。移动时同步检查商店、装备和羁绊。",
                "walk",
                "先核对实际到账，再决定买牌和升级",
            )
            self.walk(pts)
            self.read(0.21)
        self.store("战利品复核")

    def dance(self):
        self.check_run()
        api = self.w.api
        if api.GetAsyncKeyState(0x33) & 0x8000:
            return
        api.keybd_event(0x11, 0, 0, 0)
        try:
            if self.w.gui.GetForegroundWindow() != self.w.h:
                return
            api.keybd_event(0x33, 0, 0, 0)
            try:
                time.sleep(0.055)
            finally:
                api.keybd_event(0x33, 0, 2, 0)
        finally:
            api.keybd_event(0x11, 0, 2, 0)
        write_event("dance", stage=self.last_stage)

    def battle(self):
        a = self.check()
        self.store("战前")
        self.show(
            "第 " + str(self.last_stage) + " 关  ·  开战",
            self.reason or "观察前排承伤和后排输出，下一轮按掉落与商店调整。",
            "fight",
        )
        self.check()
        self.w.click(1715, 1050)
        self.w.point(1457, 898)
        self.read(0.43)
        if self.s["button"]:
            raise ValueError("没有启动战斗")
        begin = NOW()
        idle_emote = self.last_stage in {"1-2", "2-2", "3-2", "4-2", "5-2"}
        preview = self.pool.submit(self.parallel_hint, self.raw, a, self.roster.copy())
        pending = True
        while NOW() - begin < 59:
            self.check_run()
            b = self.read(0.29)
            if (
                idle_emote
                and 4 < NOW() - begin < 5
                and not b["button"]
                and not b["choice"]
                and b["votes"] >= 3
            ):
                idle_emote = False
                self.dance()
            if (
                pending
                and NOW() - begin > 8
                and preview.done()
                and not preview.exception()
                and not b["button"]
                and not b["choice"]
            ):
                pending = False
                paths = preview.result().get("paths") or []
                doubled = Counter(
                    v["name"] for v in self.roster.values() if v["stars"] == 1
                )
                close = "、".join(k for k, v in doubled.items() if v == 2)
                needs = (
                    "、".join(
                        k
                        for k in paths[0].get("missing", [])[:3]
                        if k not in self.reviewed
                    )
                    if paths
                    else ""
                )
                reason = ("还差一张升星的有" + close + "。" if close else "") + (
                    "可留意" + needs + "。" if needs else ""
                )
                if reason:
                    publish(
                        "战斗中  ·  预判下一轮",
                        reason + "看新商店再决定。",
                        kind="fight",
                        stage=self.last_stage,
                        gold=a["gold"],
                        level=a["level"],
                        headline="阵容参考  /  " + paths[0]["name"]
                        if paths
                        else "优先比较升星和升级的收益",
                    )
            if NOW() - begin > 6 and b.get("choice"):
                self.store("三选一")
                self.show(
                    "比较强化或装备",
                    "核对每个选项的效果，再看它能否提升场上主力、前排和经济。",
                    "draft",
                )
                return
            if b["button"] and b["votes"] >= 3:
                self.read(0.68)
                if self.s["button"] and self.s["votes"] >= 3:
                    self.store("新回合")
                    self.collect()
                    return
            if NOW() - begin > 9 and b["votes"] < 3 and b.get("locked") is None:
                b = self.read(0.46)
                if b["votes"] < 3 and b["locked"] is None:
                    self.store("转场")
                    self.show(
                        "等待画面确认", "战斗已结束，正在核对结算或下一步选择。", "wait"
                    )
                    return
        raise ValueError("战后画面待确认")

    def command(self, token):
        if token == "go":
            return self.battle()
        if token == "loot":
            return self.collect()
        if token.startswith("walk:"):
            self.show(
                "穿过掉落点，核对到账",
                "从空地折返，避免在单位身上打开详情。移动途中同时计算本轮可以保留的棋子。",
                "walk",
            )
            return self.walk(
                [list(map(int, z.split(","))) for z in token[5:].split(";")],
                manual=True,
            )
        if ">" in token:
            return self.move(*token.split(">"))
        if token.startswith("buy:"):
            return self.acquire(int(token.split(":")[1]))
        if token.startswith("level:") or token == "xp":
            a = self.check()
            lv = int(token.split(":")[1]) if ":" in token else a["level"] + 1
            if not 1 <= lv <= 10:
                raise ValueError("等级错误")
            self.show(
                "购买经验  ·  目标 " + str(lv) + " 级",
                self.reason or "逐次核对等级与金币，达到目标立即停止。",
                "buy",
            )
            for _ in range(25):
                s = self.check()
                if s["level"] is None:
                    raise ValueError("等级待确认")
                if s["level"] >= lv:
                    break
                self.click_econ("xp")
                if token == "xp":
                    break
            return
        if token == "roll":
            self.show(
                "刷新商店", self.reason or "对照羁绊、合星和当前预算选择目标。", "buy"
            )
            return self.click_econ("roll")
        if token.startswith("hunt:"):
            _, limit, wants = token.split(":")
            target = wants.split(",")
            limit = int(limit)
            if not 0 <= limit <= 24 or not all(n in UNITS for n in target):
                raise ValueError("目标或次数错误")
            self.show(
                "优先找" + "、".join(dict.fromkeys(target)),
                self.reason or "扫描五格商店，优先合星，发现新解锁棋子就重新比较。",
                "buy",
            )
            for n in range(limit + 1):
                if not target:
                    break
                s = self.check()
                if s["gold"] is None or s["gold"] < min(
                    UNITS[x]["cost"] for x in target
                ):
                    break
                if "?" in s["shop"]:
                    s = self.read(0.12)
                    if "?" in s["shop"]:
                        break
                have = {q["name"] for q in self.roster.values()}
                for j, name in enumerate(s["shop"], 1):
                    if (
                        name in target
                        and self.s["gold"] is not None
                        and self.s["gold"] >= UNITS[name]["cost"]
                    ):
                        self.acquire(j)
                        target.remove(name)
                        if not target:
                            break
                important = [
                    q
                    for q in self.s["shop"]
                    if q in UNITS
                    and UNITS[q].get("unlock")
                    and q not in have | self.reviewed
                    and q not in target
                ]
                if important:
                    self.show(
                        "新解锁卡出现",
                        "、".join(important) + "进入商店，先判断能否替换现有阵容。",
                        "draft",
                    )
                    break
                if (
                    target
                    and n < limit
                    and self.s["gold"] is not None
                    and self.s["gold"] >= min(UNITS[q]["cost"] for q in target)
                ):
                    self.click_econ("roll")
            return
        if token.startswith("i:"):
            key = token.split(":")[1]
            super().single(token)
            info = self.s.get("detail")
            if info and info.get("name") and info.get("stars"):
                prev = self.roster.get(key, {})
                self.roster[key] = player(
                    info["name"],
                    info["stars"],
                    prev.get("gear") if prev.get("name") == info["name"] else None,
                )
            return
        if token.startswith("equip:"):
            _, slot, k = token.split(":")
            self.check()
            items = inventory(self.raw)
            hero = self.roster.get(k, {}).get("name", "目标弈子")
            before = self.reason
            self.reason = (
                self.reason
                or f"将装备栏第 {slot} 件道具分配给{hero}，完成后重新核对装备。"
            )
            try:
                super().single(token)
            except ValueError as exc:
                if str(exc) != "装备栏未变化" or items[int(slot) - 1] != "装备重铸器":
                    raise
                for _ in range(5):
                    self.read(0.16)
                    if inventory(self.raw) != items:
                        break
                else:
                    raise
            if k in self.roster:
                self.roster[k]["gear"] = None
            if int(slot) == 1:
                self.read(0.33)
            self.reason = before
            return
        if token.startswith(("sell:", "sell2:")):
            super().single(token)
            self.roster.pop(token.split(":")[1], None)
            return
        if token.startswith("tip:"):
            self.check()
            for j in token.split(":")[1].split(","):
                y = 302 + (int(j) - 1) * 57
                if not 270 <= y <= 850:
                    raise ValueError("栏位越界")
                self.w.point(34, y)
                self.read(0.24)
                img(D / f"tip{j}.png", resize(self.raw)[y - 39 : y + 62, 69:598])
            self.w.point(1460, 895)
            return
        if token.startswith("choose:"):
            a = self.read()
            j = int(token.split(":")[1])
            if not a["choice"] or j not in (1, 2, 3):
                raise ValueError("未确认三选一菜单")
            self.show("强化选择  ·  第" + str(j) + "项", self.reason, "draft")
            self.w.click([564, 1025, 1483][j - 1], 452)
            self.w.point(1457, 898)
            self.read(0.65)
            return
        if token.startswith("anvil:"):
            return super().single(token)
        raise ValueError("未注册动作 " + token)

    def perform(self, req):
        self.plan = req
        self.w.deadline = NOW() + 104
        self.start = NOW()
        self.w.prev = None
        self.check_run()
        self.reason = req.get("why", "")
        self.headline = req.get("aim") or self.headline
        self.reviewed.update(req.get("seen", []))
        self.non_players = set(req.get("dummies", self.non_players))
        self.remember(req.get("roster", {}))
        self.inflight = (
            list(req.get("prewalk", []))
            if "go" in req.get("actions", [])
            else list(req.get("during", []))
        )
        self.read()
        seq = req.get("actions", [])
        self.nsteps = len(seq)
        if req.get("offers"):
            self.refresh_advice(req["offers"])
        if self.reason:
            self.show(
                req.get("title") or "本轮思路", self.reason, req.get("kind", "plan")
            )
        write_event("batch", order=req, stage=self.last_stage)
        for self.idx, token in enumerate(seq, 1):
            self.check_run()
            if token == "go":
                self.inflight = list(req.get("during", []))
            tick = NOW()
            self.command(token)
            write_event(
                "result",
                stage=self.last_stage,
                op=token,
                ms=round((NOW() - tick) * 1000),
                state=compact(self.s),
            )
        self.read(0.12)
        self.store("批次完成")
        adv = (
            self.refresh_advice(req.get("offers"))
            if self.s["button"] and self.roster
            else None
        )
        if seq and seq[-1] == "go" and self.s["button"]:
            self.show(
                "备战  ·  根据新商店调整",
                "先比较升星机会和下一人口的收益。"
                + (adv["summary"] if adv else "确认掉落与新棋子后再做决定。"),
                "plan",
                "来牌  ·  "
                + "  ".join(x for x in self.s["shop"] if x not in ("-", "?")),
            )
        return self.brief(adv)

    def brief(self, adv=None):
        s = self.s
        return dict(
            round=self.last_stage,
            lv=s.get("level"),
            xp=s.get("xp"),
            n=s.get("count"),
            gold=s.get("gold"),
            shop=s.get("shop"),
            drops=[(a["kind"], a["x"], a["y"]) for a in s["drops"]],
            items=s.get("items"),
            choice=s.get("choice"),
            field=sorted(s["loc"]),
            advice=adv["summary"] if adv else None,
            detail=(s.get("detail") or {}).get("name"),
            ms=round((NOW() - self.start) * 1000),
        )


def serve(tag, *, factory=Solo):
    import win32event
    import win32api

    mutex = win32event.CreateMutex(None, False, "Local\\TrialInGameSingleOperator")
    if win32api.GetLastError() == 183:
        return
    bot = factory(tag)
    bot.start = NOW()
    last = None
    atomic(D / "operator.json", dict(pid=os.getpid(), tag=tag, ready=True))
    end = NOW() + 3600
    while NOW() < end and not STOP.exists() and not CANCEL.exists():
        req = read_json(D / "request.json")
        if (
            req.get("instance") != os.getpid()
            or not req.get("id")
            or req.get("id") == last
        ):
            if hasattr(bot,"idle_tick"):
                try:
                    bot.idle_tick()
                except Exception as exc:
                    bot.gear_idle_at=NOW()+2
                    write_event("gear_monitor_error",why=str(exc))
            time.sleep(0.035)
            continue
        last = req["id"]
        if req.get("shutdown"):
            break
        atomic(D / "operator.json", dict(pid=os.getpid(), tag=tag, busy=True, id=last))
        try:
            if abs(time.time() - req["sent"]) > 7:
                raise ValueError("指令过期")
            answer = bot.perform(req)
        except Exception as exc:
            answer = dict(error=str(exc))
            write_event("error", why=str(exc), trace=traceback.format_exc())
            try:
                bot.read(0.12)
                bot.store("待复核")
                bot.show(
                    "暂停输入，核实当前画面",
                    "当前动作与预期不一致，先确认已经发生的变化，避免重复操作。",
                    "wait",
                )
                answer.update(bot.brief())
            except Exception:
                pass
        atomic(D / "operator.json", dict(pid=os.getpid(), tag=tag, ready=True, id=last))
        atomic(D / "response.json", dict(id=last, **answer))
    atomic(D / "operator.json", dict(pid=os.getpid(), closed=True))
    bot.pool.shutdown(wait=True)
    bot.sharing.close()
    del mutex


if __name__ == "__main__":
    try:
        serve(sys.argv[1])
    except Exception:
        (D / "operator_error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        raise
