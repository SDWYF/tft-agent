"""Bounded commands for a user-authorized, manually opened solo trial."""

from __future__ import annotations
import cv2
import time
import json
import sys
import numpy as np
from .trial_window import TrialWindow
from .trial_run import GRID, summary
from .trial_status import WORK, status, atomic, STOP
from .trial_reader import resize
from .board_vision import ncc
from .stream_vision import StreamReader
from .stream_loot import objects
from .stream_plans import loot
from vision.frames import img, load

D = WORK / "match"


class Match:
    def __init__(self, non_players=()):
        D.mkdir(exist_ok=True)
        self.non_players = set(non_players)
        self.w = TrialWindow()
        self.r = StreamReader().preload("trial")
        self.extra = [resize(load(p)) for p in D.glob("level*.jpg")]
        self.maxlvl = (
            resize(load(D / "ref10.jpg"))[941:968, 293:346]
            if (D / "ref10.jpg").exists()
            else None
        )
        self.jinx = (
            resize(load(D / "jinx5.jpg"))[1008:1090, 1438:1543]
            if (D / "jinx5.jpg").exists()
            else None
        )
        self.gwen = (
            resize(load(D / "gwen5.jpg"))[1008:1090, 1438:1543]
            if (D / "gwen5.jpg").exists()
            else None
        )
        self.w.deadline = time.monotonic() + 90
        self.start = time.monotonic()
        self.read()

    def read(self, wait=0):
        if wait:
            time.sleep(wait)
        self.raw = self.w.capture()
        s = self.r.read(self.raw)
        g = resize(self.raw)
        if "?" in s["shop"] and s["button"] and not s["dragging"]:
            from .game_policy import resolve_shop

            s["shop"] = resolve_shop(self.raw, s["shop"])
        if s["button"] and not s["dragging"]:
            for x, y in s["off"]:
                idx = round((x - 184) / 54) + 1
                if (
                    1 <= idx <= 9
                    and 292 <= y < 307
                    and abs(x - 184 - (idx - 1) * 54) < 10
                ):
                    s["loc"].setdefault("b" + str(idx), (x, y))
            mask = cv2.inRange(g[692:735, 363:1550], (0, 116, 0), (130, 255, 102))
            for x, y, ww, hh, area in cv2.connectedComponentsWithStats(mask)[2][1:]:
                if 49 <= ww <= 81 and 4 <= hh <= 12 and area > ww * 3.4:
                    px = int(363 + x + ww // 2)
                    idx = round((px - 439) / 129) + 1
                    if 1 <= idx <= 9 and abs(px - GRID[f"b{idx}"][0]) < 28:
                        s["loc"].setdefault(
                            f"b{idx}",
                            (round(px * 852 / 2048), round((692 + int(y)) / 2.4)),
                        )
        if self.jinx is not None:
            for j, n in enumerate(s["shop"]):
                x = 574 + j * 216
                if n == "?" and ncc(g[1000:1096, x - 8 : x + 114], self.jinx) > 0.87:
                    s["shop"][j] = "金克丝"
                if (
                    n == "?"
                    and self.gwen is not None
                    and ncc(g[1000:1096, x - 8 : x + 114], self.gwen) > 0.84
                ):
                    s["shop"][j] = "格温"
        for ref in self.extra:
            s["votes"] = max(
                s["votes"],
                sum(
                    ncc(g[y : y + 80, x : x + 80], ref[y : y + 80, x : x + 80]) > 0.72
                    for x, y in [
                        (60, 480),
                        (280, 90),
                        (1290, 70),
                        (1480, 530),
                        (1220, 880),
                        (1610, 445),
                        (330, 580),
                    ]
                ),
            )
        if (
            s["button"]
            and s["shop"] == ["?"] * 5
            and g[1024:1086, 535:803].std() < 15
            and g[1024:1086, 1092:1462].std() < 15
            and g[1024:1086, 878:1010].std() > 16
        ):
            s["dragging"] = True
        if s["gold"] is None and s["button"]:
            from .match_hud import gold_of

            s["gold"] = gold_of(resize(self.raw))
        if s["button"]:
            from .match_hud import _templates, read_round

            t = _templates()
            f = resize(self.raw)
            if t.hud_votes(f) == 4 and s["votes"] >= 2:
                s["votes"] = max(4, s["votes"])
            s["round"] = read_round(f)
            s["level"], s["xp"] = t.read_level(f)
            if (
                self.maxlvl is not None
                and ncc(f[941:968, 293:346], self.maxlvl) > 0.965
            ):
                s["level"] = 10
                s["xp"] = 0
        if s["count"] is None and s["button"]:
            cells = sum(
                k.startswith("r") and k not in self.non_players for k in s["loc"]
            )
            if cells <= (s["level"] or 10):
                s["count"] = cells
        s.update(objects(self.raw, s))
        s.pop("evidence", None)
        self.s = s
        return s

    def store(self, reason):
        s = self.s
        tag = str(time.time_ns() // 1000000)
        img(D / "live.jpg", self.raw)
        img(
            D / "thumb.jpg",
            cv2.resize(self.raw, (544, 306), interpolation=cv2.INTER_AREA),
        )
        img(D / (tag + ".jpg"), self.raw)
        atomic(D / "state.json", s)
        with (D / "events.jsonl").open("a", encoding="utf-8") as o:
            o.write(
                json.dumps(
                    dict(
                        t=tag,
                        action=reason,
                        state=s,
                        ms=round((time.monotonic() - self.start) * 1000),
                    ),
                    ensure_ascii=False,
                )
                + "\n"
            )
        print(
            reason,
            summary(s),
            s["shop"],
            sorted(s["loc"]),
            [(v["kind"], v["x"], v["y"]) for v in s["drops"]],
            (s.get("detail") or {}).get("name"),
            flush=True,
        )

    def check(self, board=True):
        s = self.read()
        self.w.guard(True)
        if s["votes"] < 3 or not s["button"] or (board and s["dragging"]):
            raise ValueError("当前不是可操作的试炼棋盘")
        return s

    def step(self, label, what):
        status(label, what, summary(self.s), "act", 15)

    def drag(self, x, y, u, v):
        w = self.w
        w.point(x, y)
        ax, ay = w.prev
        bx, by = (
            a + round(t * d / r)
            for a, t, d, r in zip(w.origin, (u, v), w.size, (2048, 1152))
        )
        w.api.mouse_event(2, 0, 0, 0, 0)
        try:
            time.sleep(0.11)
            for i in range(1, 16):
                if (
                    STOP.exists()
                    or time.monotonic() >= w.deadline
                    or w.gui.GetForegroundWindow() != w.h
                    or w.api.GetCursorPos() != w.prev
                ):
                    raise ValueError("鼠标被接管或已暂停")
                w.prev = (
                    round(ax + (bx - ax) * i / 15),
                    round(ay + (by - ay) * i / 15),
                )
                w.api.SetCursorPos(w.prev)
                time.sleep(0.016)
            time.sleep(0.09)
        finally:
            w.api.mouse_event(4, 0, 0, 0, 0)
        time.sleep(0.06)

    def cell(self, k):
        if k not in self.s["loc"]:
            raise ValueError(k + "未定位")
        x, y = self.s["loc"][k]
        return round(x * 2048 / 852), round(y * 2.4) + 59

    def route(self, pts):
        for x, y in pts:
            a = self.check()
            if a["detail"]["name"]:
                self.w.click(1460, 895)
                a = self.read(0.1)
            if not (350 <= x <= 1680 and 150 <= y <= 750):
                raise ValueError("落点越界")
            self.w.click(x, y, True)
            dist = np.linalg.norm(np.subtract(a["avatar"] or [950, 550], [x, y]))
            self.read(min(2.1, 0.32 + dist / 496))

    def collect(self):
        if self.s["detail"]["name"]:
            self.check()
            self.w.click(1460, 895)
            self.read(0.1)
        for n in range(4):
            s = self.check()
            if not s["drops"]:
                break
            plans = loot(dict(s, ready=True, phase="prepare"))
            center = [
                d
                for d in s["drops"]
                if d["kind"] == "coin" and 890 < d["x"] < 1170 and 366 < d["y"] < 539
            ]
            if len(center) >= 2:
                near, far = 783, 1173
                if (s["avatar"] or [900])[0] > 1010:
                    near, far = far, near
                route = (
                    [[near, 517], [far, 390]] if n == 0 else [[near, 403], [far, 532]]
                )
            elif plans:
                route = plans[0]["steps"][0]["route"]
            else:
                break
            if (
                n > 1
                and not center
                and not any(d["kind"] == "blue" for d in s["drops"])
            ):
                break
            self.step("拾取战利品", f"第 {n + 1} 次路径  ·  绕过棋子走空地")
            self.route(route)
            self.read(0.4)
            if self.s["drops"] == s["drops"] and n >= 1:
                break
        self.store("拾取")

    def single(self, token):
        s = self.check()
        if token == "go":
            self.store("战前")
            self.step("准备开战", "站位已安排，开始本轮试炼")
            self.check()
            self.w.click(1715, 1050)
            self.w.point(1460, 895)
            self.read(0.6)
            if self.s["button"]:
                raise ValueError("开战按钮仍可见")
            t = time.monotonic()
            status("战斗进行中", "观察战斗，战后自动规划拾取", summary(s), "wait", 64)
            while time.monotonic() - t < 61:
                self.w.guard(True)
                a = self.read(0.42)
                if a["button"] and a["votes"] >= 3:
                    self.read(1.15)
                    if self.s["button"] and self.s["votes"] >= 3:
                        self.store("战后")
                        return self.collect()
                if (
                    time.monotonic() - t > 8
                    and (a["votes"] < 3 or a["locked"] is None)
                    and self.read(0.45)["locked"] is None
                ):
                    self.store("特殊阶段")
                    return
            return
        if token == "loot":
            return self.collect()
        if token.startswith(("hunt:", "search:")):
            _, limit, targets = token.split(":")
            wants = targets.split(",")
            limit = int(limit)
            if not 0 <= limit <= 20:
                raise ValueError("刷新次数无效")
            for j in range(limit + 1):
                h = self.check()
                from .engine import UNITS

                if (
                    not wants
                    or h["gold"] is None
                    or h["gold"] < min(UNITS[n]["cost"] for n in wants)
                ):
                    break
                if "?" in h["shop"]:
                    h = self.read(0.2)
                    if "?" in h["shop"]:
                        raise ValueError("有未确认的商店格，停止刷新")
                review = [n for n in h["shop"] if n in UNITS and
                          UNITS[n].get("unlock") and n not in wants and
                          n not in getattr(self,"reviewed",())]
                if review:
                    raise ValueError("新解锁卡待核对："+"、".join(review))
                for idx, name in enumerate(h["shop"], 1):
                    if name in wants:
                        if (
                            self.s["gold"] is None
                            or self.s["gold"] < UNITS[name]["cost"]
                        ):
                            return
                        self.single("buy:" + str(idx))
                        self.store("购入 " + name)
                        wants.remove(name)
                        self.read(0.22)
                if not wants or j == limit:
                    break
                self.single("roll")
            return
        if token in ("xp", "roll"):
            self.step("调整经济", "购买经验" if token == "xp" else "刷新商店")
            if s["gold"] is None or s["gold"] < (4 if token == "xp" else 2):
                raise ValueError("余额不足或未知")
            self.w.click(385, 1019 if token == "xp" else 1100)
            self.w.point(1460, 895)
            a = self.read(0.27)
            if s["gold"] == a["gold"] and s["shop"] == a["shop"]:
                raise ValueError("经济未变")
            return
        if token.startswith("anvil:"):
            k = token[6:]
            if k in s["loc"] or not k.startswith("b"):
                raise ValueError("非空道具格")
            self.step("开启锻造器", "核对可选装备")
            self.drag(*GRID[k], 943, 1060)
            self.read(0.48)
            return
        if token.startswith("walk:"):
            return self.route(
                [list(map(int, p.split(","))) for p in token[5:].split(";")]
            )
        if token.startswith("equip:"):
            _, item, k = token.split(":")
            self.step("装备分配", "装备栏 " + item + " → " + k)
            a = int(item)
            x, y = self.cell(k)
            iy = 302 + (a - 1) * 57
            if not 1 <= a <= 10:
                raise ValueError("道具格号越界")
            base = resize(self.raw)[iy - 16 : iy + 16, 10:53].copy()
            if base.mean() < 16:
                raise ValueError("空道具格")
            self.drag(34, iy, x, y + 13)
            self.w.point(1460, 895)
            self.read(0.27)
            after = resize(self.raw)[iy - 16 : iy + 16, 10:53]
            if cv2.absdiff(base, after).mean() < 6:
                if a == 1:
                    self.store("金制拆卸器")
                    return
                raise ValueError("装备栏未变化")
            return
        if token.startswith(("sell:", "sell2:")):
            op, k, name = token.split(":")
            if not k.startswith("b") or s["gold"] is None:
                raise ValueError("出售范围")
            self.step("兑现闲牌", k + " " + name)
            if s["detail"]["name"]:
                self.w.click(1460, 895)
                self.read(0.1)
            self.w.click(*self.cell(k), right=True)
            d = self.read(0.19)["detail"]
            if d["name"] != name or d["stars"] != (2 if op == "sell2" else 1):
                raise ValueError("出售身份或星级不符")
            self.w.click(*self.cell(k))
            if not self.read(0.16)["dragging"]:
                raise ValueError("未选中闲牌")
            self.w.click(956, 1060)
            self.w.point(1460, 895)
            a = self.read(0.32)
            if k in a["loc"] or a["gold"] is None or a["gold"] <= s["gold"]:
                raise ValueError("售出待核")
            return
        if token.startswith("i:"):
            k = token[2:]
            self.step("核对身份", k)
            self.w.click(*self.cell(k), right=True)
            self.read(0.17)
            self.store(token)
            return
        if token.startswith("buy:"):
            j = int(token[4:])
            if not 1 <= j <= 5:
                raise ValueError("商店格号越界")
            n = s["shop"][j - 1]
            if n in ("-", "?"):
                raise ValueError("卡槽未确认")
            from .engine import UNITS

            if s["gold"] is None or s["gold"] < UNITS[n]["cost"]:
                raise ValueError("金币不足或未知")
            self.step("买牌", f"购买第{j}格 {n}")
            self.w.click(612 + 216 * (j - 1), 1065)
            self.w.point(1460, 895)
            for _ in range(6):
                if self.read(0.085)["shop"][j - 1] == "-":
                    break
            else:
                raise ValueError("没有确认购入" + n)
            if self.s["gold"] != s["gold"] - UNITS[n]["cost"]:
                raise ValueError("扣款不符")
            return
        if ">" in token:
            src, dst = token.split(">")
            if dst not in GRID or src not in GRID or src == dst:
                raise ValueError("目标位置无效")
            self.step("调整站位", token)
            self.w.click(*self.cell(src))
            if not self.read(0.11)["dragging"]:
                raise ValueError("未见格线")
            self.w.click(*GRID[dst])
            self.w.point(1460, 895)
            self.read(0.21)
            if self.s["dragging"] or dst not in self.s["loc"]:
                raise ValueError("站位需复查")
            return
        raise ValueError(token)

    def execute(self, seq):
        try:
            for token in seq:
                if token.startswith("level:"):
                    lv = int(token[6:])
                    if not 1 <= lv <= 10:
                        raise ValueError("等级无效")
                    for _ in range(25):
                        a = self.check()
                        if a["level"] is None:
                            raise ValueError("等级不明")
                        if a["level"] >= lv:
                            break
                        self.single("xp")
                else:
                    self.single(token)
            self.read(0.15)
            self.store(" ".join(seq) or "复核")
            if seq:
                status("复核下一步", "检查阵容、装备与关卡", summary(self.s))
        except Exception as e:
            self.read(0.15)
            self.store("暂停 " + str(e))
            status("暂停核对", str(e), summary(self.s), "pause")
            raise


if __name__ == "__main__":
    Match().execute(sys.argv[1:])
