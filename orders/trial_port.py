"""Explicit one-batch adapter for the foreground single-player trial.

The device is the existing Solo trial controller. No lobby or queue operation.
The recorder provides fresh observations independently of the input thread.
"""

import time
import os
from threading import Lock
from copy import deepcopy
import json
import sys
import cv2
import numpy as np
from .second_trial import (
    Solo,
    D,
    ASSETS,
    GRID,
    resize,
    ncc,
    load,
    img,
    inventory,
    compact,
)
from .trial_reader import sample
from .trial_hud import REGIONS
from .match_hud import read_round, gold_of, _templates
from .hud_2400 import read as alt_read
from .engine import UNITS, BENCH
from .duplex import DuplexSession
from .rolling_plan import transition
from .action_batch import compile_batch, ordered_steps
from .tray_feedback import shifted
from .sequence_director import RollingDirector, check_goal, choose
from .trial_status import atomic, read_json
from .roster_receipts import review
from .gear_steward import GearSteward

clock = time.perf_counter
_writer = Lock()


def patch(f, key):
    x, y, u, v = REGIONS[key]
    return f[y:v, x:u]


def write_line(name, row):
    with _writer, (D / name).open("a", encoding="utf-8") as file:
        file.write(
            json.dumps(row, ensure_ascii=False, default=lambda x: x.item()) + "\n"
        )


def crop_preview(m):
    img(D / "probe.jpg", cv2.resize(m.raw, (800, 450), interpolation=cv2.INTER_AREA))


def trial_start(f):
    """Require the known manual battle button and the first trial stage."""
    if not isinstance(f, np.ndarray) or f.shape != (1152, 2048, 3):
        return False
    g = sample(3)
    return bool(
        ncc(f[1029:1074, 1677:1756], patch(g, "button")) > 0.81
        and ncc(f[1014:1090, 1637:1798], g[1023:1083, 1642:1790]) > 0.82
        and read_round(f) == "1-1"
    )


def save_first_frame():
    """Read-only setup. Never overwrite evidence of an existing run."""
    from .match_movie import Shared
    from .trial_window import TrialWindow
    from .trial_status import read_json

    if D == ASSETS or (D / "start.png").exists() or (D / "notebook.json").exists():
        raise ValueError("需要本次试炼的新目录")
    w = TrialWindow()
    stream = Shared()
    try:
        meta = read_json(D / "test.json")
        if meta.get("closed") or meta.get("game") != w.pid or meta.get("hwnd") != w.h:
            raise ValueError("本局录制进程和试炼窗口不一致")
        previous = -1
        for i in range(2):
            f, stamp, h = stream.pull()
            f = resize(f)
            w.guard()
            if (
                h != w.h
                or w.gui.GetForegroundWindow() != h
                or not trial_start(f)
                or (i and stamp <= previous)
            ):
                raise ValueError("没能连续确认单人试炼首轮")
            previous = stamp
            if not i:
                time.sleep(0.12)
        with (D / "start.png").open("xb") as file:
            file.write(cv2.imencode(".png", f)[1].tobytes())
    finally:
        stream.close()


class Trial(Solo):
    def __init__(self, tag="test"):
        if D == ASSETS or not (D / "start.png").is_file():
            raise RuntimeError("需独立试炼目录和已核实的本局首帧")
        self.ref = load(D / "start.png")
        if not trial_start(self.ref):
            raise RuntimeError("首帧与试炼开战按钮及首关不符")
        self.sl = sample(31)
        self.digits = [(int(p.name[5]), load(p)) for p in D.glob("digit[1-9]_*.png")]
        self.active_reader = False
        super().__init__(tag)
        self.active_reader = True
        self.check_run()
        self.last_stage = ""
        self.equipment = GearSteward(self.pool, D)
        self.gear_idle_at = 0
        self.read()

    def check_run(self):
        from .trial_status import read_json

        super().check_run()
        meta = read_json(D / (self.tag + ".json"))
        if (meta.get("hwnd"), meta.get("game")) != (self.w.h, self.w.pid):
            raise RuntimeError("录制进程与试炼窗口不一致")

    def grab(self):
        # Normalize exactly once, then reuse the same pixels for all readers.
        return resize(super().grab())

    def read(self, wait=0):
        s = super().read(wait)
        if not self.active_reader:
            return s
        f = resize(self.raw)
        # Cross-check the solo battle text, button frame, sidebar and score
        # panel against the verified start frame, not the arena's cosmetic.
        x, y, u, v = REGIONS["button"]
        text = ncc(f[y - 4 : v + 4, x - 5 : u + 5], patch(self.ref, "button"))
        regions = [
            (1615, 1006, 1810, 1103),
            (1990, 89, 2045, 179),
            (1840, 370, 1898, 414),
            (1525, 933, 1593, 989),
            (1916, 226, 1951, 262),
        ]
        scores = [
            round(ncc(f[b:d, a:c], self.ref[b:d, a:c]), 3) for a, b, c, d in regions
        ]
        votes = sum(x > 0.80 for x in scores)
        s["anchors"] = [round(text, 3), *scores]
        s["button"] = bool(text > 0.89 and scores[0] > 0.80 and votes >= 3)
        s["votes"] = votes
        if s["button"]:
            s["round"] = read_round(f)
            if (
                not s["round"]
                and ncc(patch(f, "round"), patch(self.ref, "round")) > 0.97
            ):
                s["round"] = "1-1"
            if s["round"]:
                self.last_stage = s["round"]
            if not s.get("level"):
                a = alt_read(f)
                if a.get("level"):
                    s["level"], s["xp"] = a["level"], a.get("xp")
                elif ncc(patch(f, "level"), patch(self.ref, "level")) > 0.965:
                    s["level"] = 1
                else:
                    hits = {
                        lv
                        for lv, ref in self.digits
                        if ncc(patch(f, "level"), ref) > 0.965
                    }
                    if len(hits) == 1:
                        s["level"] = hits.pop()
            s["choice"] = None
            if s.get("gold") is None:
                s["gold"] = gold_of(f)
            sale = ncc(f[1032:1092, 956:1032], self.sl[1044:1080, 972:1018])
            s["selling_score"] = round(sale, 3)
            s["dragging"] = bool(
                s["dragging"]
                or _templates().selling(f)
                or sale > 0.79
                or (
                    s["shop"] == ["?"] * 5
                    and f[1024:1080, 558:786].std() < 15
                    and f[1024:1080, 1220:1450].std() < 15
                )
            )
            if not s["dragging"] and "?" in s["shop"]:
                from .game_policy import resolve_shop

                s["shop"] = resolve_shop(self.raw, s["shop"])
            # Low health bars on short bench units can be below the
            # detector's training band. Require a full outlined bar.
            mask = cv2.inRange(f[731:791, 360:1580], (0, 116, 0), (130, 255, 102))
            for left, top, width, height, area in cv2.connectedComponentsWithStats(
                mask
            )[2][1:]:
                if 61 <= width <= 72 and 4 <= height <= 8 and area >= width * 3.6:
                    x = 360 + int(left + width // 2)
                    y = 731 + int(top)
                    key = "b" + str(1 + round((x - 439) / 129))
                    if (
                        key in GRID
                        and abs(GRID[key][0] - x) < 24
                        and np.median(f[y - 2 : y, x - 25 : x + 25]) < 70
                        and np.median(f[y + height : y + height + 2, x - 25 : x + 25])
                        < 70
                    ):
                        s["loc"].setdefault(
                            key, (round(x * 852 / 2048), round(y / 2.4))
                        )
            if not s["dragging"]:
                s["phase"] = "prepare"
                s["count"] = sum(k.startswith("r") for k in s["loc"])
        return s

    def inspect(self):
        s = self.read()
        self.scan()
        crop_preview(self)
        print(
            json.dumps(
                dict(
                    **compact(s),
                    roster=self.roster,
                    anchors=s["anchors"],
                    selling=s.get("selling_score"),
                    dragging=s["dragging"],
                ),
                ensure_ascii=False,
            )
        )

    def command(self, token):
        if token.startswith("i:"):
            from .second_trial import write_event

            cell = token[2:]
            s = self.check()
            evidence = review(
                self.roster,
                s["loc"],
                requested=[cell],
                conflicts=self.plan.get("uncertain", []),
            )
            if cell in evidence["reuse"]:
                write_event(
                    "identity_reused",
                    stage=s["round"],
                    cell=cell,
                    unit=self.roster[cell],
                )
                return
        return super().command(token)

    def collect(self):
        if self.plan.get("defer_collect"):
            self.store("战后拾取改走行进队列")
            return
        return super().collect()

    def perform(self, req):
        if "allocate" in req:
            return allocate(self, req)
        if "transit" in req:
            from .transit import transit, validate

            validate(req)
            finish_gear = req["transit"].get("finish_gear", 0)
            follow = req["transit"].get("follow")
            if follow is not None:
                check_goal(follow)
                if "exercise" in follow or set(follow) - {
                    "field",
                    "items",
                    "max_steps",
                }:
                    raise ValueError("移动后只可交接站位和配装目标")
            if "after_battle" in req:
                source = req["after_battle"]
                self.w.prev = None
                self.w.deadline = time.monotonic() + 86
                s = self.check()
                if (
                    s.get("round") != source
                    or source == req.get("stage")
                    or s.get("count") != s.get("level")
                    or not s.get("level")
                ):
                    raise ValueError("试炼关卡或可出战阵型不符")
                self.plan = {"defer_collect": True}
                self.reason = "下一轮拾取和经济队列已备好，等待新店与实际掉落。"
                self.inflight = []
                self.battle()
                if (
                    self.s.get("round") != req["stage"]
                    or not self.s.get("button")
                    or self.s.get("choice")
                ):
                    return dict(
                        wait="战后场景待核",
                        stage=self.s.get("round"),
                        choice=self.s.get("choice"),
                    )
            result = transit(self, req)
            if (
                follow
                and result["confirmed"]
                and not any(result[k] for k in ("unverified", "remaining", "drops"))
                and not any(result["checks"][k] for k in ("check", "missing", "hold"))
            ):
                next_id = str(req.get("batch_id") or req["id"]) + "Next"
                result["follow"] = run(
                    self,
                    dict(
                        id=next_id,
                        stage=req["stage"],
                        rolling=follow,
                        trial_objects=req.get("trial_objects", []),
                    ),
                )
                result["roster"] = self.roster
            if (
                finish_gear
                and not any(result[k] for k in ("unverified", "remaining", "drops"))
                and not any(result["checks"][k] for k in ("check", "missing", "hold"))
                and (not follow or (result.get("follow") or {}).get("result") == "done")
            ):
                result["equipment"] = allocate(
                    self,
                    dict(
                        req,
                        batch_id=str(req.get("batch_id") or req["id"]) + "Gear",
                        allocate=finish_gear,
                    ),
                )
                result["roster"] = self.roster
            crop_preview(self)
            return result
        if "steps" not in req and "rolling" not in req:
            if req.get("actions"):
                raise ValueError("试炼执行端口只接收短批次")
            return super().perform(req)
        q = dict(req, id=req.get("batch_id") or req["id"], id_original=req["id"])
        status = run(self, q)
        s = self.read(0.075)
        crop_preview(self)
        return dict(
            status=status,
            roster=self.roster,
            stage=s["round"],
            items=inventory(self.raw),
            gold=s["gold"],
        )

    def close(self):
        self.sharing.close()
        self.pool.shutdown(wait=True, cancel_futures=True)

    def update_gear(self):
        s = self.s
        if (
            s.get("button")
            and s.get("round")
            and not s["dragging"]
            and not s["detail"].get("name")
        ):
            state = observed(self, self.roster, s["round"])
            self.equipment.poll(state)
            self.equipment.submit(state, self.raw, s["loc"])

    def idle_tick(self):
        if clock() < self.gear_idle_at or self.w.gui.GetForegroundWindow() != self.w.h:
            return
        self.gear_idle_at = clock() + 0.48
        self.read()
        self.update_gear()


def selected_square(f, candidates=None):
    b, g, r = cv2.split(f)
    mask = ((g >= 182) & (r > 210) & (b.astype(int) + 35 < g)).astype(np.uint8)
    scores = sorted(
        [
            (int(cv2.countNonZero(mask[y - 40 : y + 60, x - 60 : x + 60])), k)
            for k, (x, y) in GRID.items()
            if candidates is None or k in candidates
        ]
        + [(0, ""), (0, "")],
        reverse=True,
    )
    return (
        scores[0][1]
        if scores[0][0] > 420 and scores[0][0] > scores[1][0] * 1.65
        else None
    )


class TrialPort:
    """Only element-level moves within an already recognized solo board."""

    def __init__(self, m, bid, fast=False):
        self.m = m
        self.w = m.w
        self.bid = bid
        self.fast = fast
        self.dispatched = []
        self.error = ""
        self.picked = None
        self.frame = None
        self.before_image = None
        self.source_seen = None
        self.dragging = False
        self.released = False
        self.released_step = None

    def event(self, label, **fields):
        write_line(
            "device.jsonl", dict(batch=self.bid, ts=clock(), event=label, **fields)
        )

    def fresh(self, guard):
        self.m.check_run()
        if not guard() or not self.frame or self.frame.get("button") is not True:
            raise RuntimeError("场景或观测过期")
        if not self.frame.get("roster_verified"):
            raise RuntimeError("名单格位变化")

    def click(self, pos, guard, op):
        self.fresh(guard)
        self.w.click(*pos)
        self.event("press", op=op, at=self.w.clicks[-1], xy=pos)

    def begin(self, j):
        if j.get("batch_id") != self.bid or j["kind"] not in (
            "sell",
            "buy",
            "move",
            "equip",
        ):
            raise RuntimeError("未授权的批次或动作")
        self.event("begin", step=j["batch_step"], job=j)
        self.dispatched.append(j["kind"])
        k = j["kind"]
        name = j.get("name") or j.get("target")
        self.m.show(
            {
                "buy": "买入",
                "move": "上场" if j.get("src", "").startswith("b") else "下场",
                "sell": "出售",
                "equip": "拆卸" if j.get("strip") else "装备",
            }[k]
            + name
            + " · "
            + j["reason"].split(" · ")[0],
            (
                "将"
                + j["use"][0]
                + "给"
                + name
                + (" 合成" + j["result"] if j.get("result") else "")
                if k == "equip" and not j.get("strip")
                else "核验" + name + "的装备回收"
                if j.get("strip")
                else "核验位置与成交结果"
            )
            + "。后台预排，回执到达后继续。",
            "equip" if k == "equip" else "plan",
            "单人试炼 · " + self.bid + " · " + getattr(self, "queue_note", "本地调度"),
        )

    def pick(self, packet, guard):
        try:
            j = packet["head"]
            self.begin(j)
            self.picked = j["src"]
            self.click(self.frame["source_points"][j["src"]], guard, "pick")
            return True
        except Exception as exc:
            self.error = str(exc)
            return False

    def drag(self, packet, guard):
        plan = packet["motion"]
        j = packet["head"]
        if not plan.get("ready") or plan["profile"] != "trial":
            raise ValueError("无试炼轨迹")
        self.fresh(guard)
        self.w.point(*plan["source"])
        w = self.w
        self.fresh(lambda: guard(1))
        start = clock()
        self.dragging = True
        self.released = False
        self.source_seen = None
        w.api.mouse_event(2, 0, 0, 0, 0)
        try:
            self.event(
                "press",
                op="equip",
                at=start,
                xy=plan["source"],
                target=j["target"],
                item=plan["item"],
            )
            for i, a in enumerate(plan["steps"][2:], 2):
                elapsed = (a["at_ms"] - plan["steps"][1]["at_ms"]) / 1000
                if self.fast:
                    elapsed *= 0.70
                time.sleep(max(0, start + elapsed - clock()))
                w.guard()
                if (
                    not guard(i)
                    or w.gui.GetForegroundWindow() != w.h
                    or w.api.GetCursorPos() != w.prev
                    or (D / "pause.flag").exists()
                    or w.api.GetAsyncKeyState(27) & 0x8000
                    or time.monotonic() >= w.deadline
                ):
                    raise ValueError("拖动保护 " + str(i))
                dest = tuple(
                    origin + round(coord * actual / base)
                    for origin, coord, actual, base in zip(
                        w.origin, a["xy"], w.size, (2048, 1152)
                    )
                )
                if w.gui.WindowFromPoint(dest) != w.h:
                    raise ValueError("落点被遮挡")
                w.api.SetCursorPos(dest)
                w.prev = dest
        finally:
            w.api.mouse_event(4, 0, 0, 0, 0)
            self.dragging = False
            self.released = True
            self.released_step = j["batch_step"]
            self.event("up", duration_ms=round((clock() - start) * 1000, 1))
        time.sleep(0.035)

    def send(self, packet, guard):
        j = packet["head"]
        k = j["kind"]
        try:
            if k == "buy":
                self.begin(j)
                self.click((612 + 216 * (j["slot"] - 1), 1065), guard, k)
            elif k in ("sell", "move"):
                if j.get("batch_id") != self.bid or self.picked != j["src"]:
                    return False
                self.click((956, 1060) if k == "sell" else GRID[j["dst"]], guard, k)
                self.picked = None
            elif k == "equip":
                self.begin(j)
                self.drag(packet, guard)
            else:
                return False
            self.w.point(1460, 895)
            self.event("released", step=j["batch_step"])
            return True
        except Exception as exc:
            self.error = str(exc)
            self.event("failure", why=self.error)
            return False


def confirm_item(m, port, st, j, expected, base):
    from .equip_target import icon_presence

    if port.dragging:
        # A held source is partly masked by the cursor. This snapshot is only
        # for checking the in-flight trajectory, never for a success receipt.
        st["items"] = base["items"]
        pos = j["pos"]
        # Lower tray tooltips cover the first two bench bars while the
        # mouse is held. They cannot displace the on-board recipient.
        hidden = set(base["roster"]) - set(st["source_points"])
        masked = (
            {"b1", "b2"}
            if j["slots"][0] >= 7 and pos in base["target_points"]
            else set()
        )
        # The item preview can itself draw an additional bar. Only attest
        # the previously identified holder while its own anchor stays put.
        if (
            pos in st["target_points"]
            and pos in base["target_points"]
            and hidden <= masked
        ):
            if (
                sum(
                    (x - y) ** 2
                    for x, y in zip(
                        st["target_points"][pos], base["target_points"][pos]
                    )
                )
                <= 64
            ):
                st["roster"][pos]["confirmed"] = True
                st["stable_holder"] = pos
        return
    if (
        not port.released
        or port.released_step != j["batch_step"]
        or not st["roster_verified"]
    ):
        return
    if j.get("strip"):
        if st["items"] != expected["items"]:
            return
        if port.source_seen is None:
            port.source_seen = m.raw.copy()
            return
        signal = icon_presence(
            m.raw,
            len(st["items"]),
            j["pos"],
            [port.before_image, port.source_seen],
            confirmed_item=j["expected_gear"][0],
        )
        v = signal.get("scores")
        if v and max(v[1]) >= 0.82 and max(v[0]) < 0.68 and max(v[2]) < 0.68:
            st.update(roster=deepcopy(expected["roster"]))
        port.event(
            "stripped",
            cell=j["pos"],
            scores=v,
            cleared=st["roster"] == expected["roster"],
        )
        port.source_seen = m.raw.copy()
        return
    if not shifted(base["items"], st["items"], j["slots"][0] - 1):
        return
    if port.source_seen is None:
        port.source_seen = m.raw.copy()
        return
    signal = icon_presence(
        port.before_image,
        j["slots"][0],
        j["pos"],
        [port.source_seen, m.raw],
        confirmed_item=j["use"][0],
        result_item=j.get("result"),
    )
    port.event("worn", cell=j["pos"], evidence=signal)
    if signal.get("supported"):
        st.update(roster=deepcopy(expected["roster"]))
    port.source_seen = m.raw.copy()


def observed(m, roster, stage):
    s = m.s
    f = resize(m.raw)
    items = inventory(m.raw)
    good = bool(
        s.get("round") == stage
        and s["button"]
        and not s.get("choice")
        and s["votes"] >= 3
        and not s.get("detail", {}).get("name")
    )
    pts = {k: m.cell(k) for k in s["loc"]}
    hp = ncc(f[228:263, 1919:1957], m.ref[228:263, 1919:1957])
    return dict(
        mode="trial",
        stage=s.get("round"),
        phase="prepare" if good else "unknown",
        own_board=good,
        button=good,
        verify_arrival=True,
        focused=m.w.gui.GetForegroundWindow() == m.w.h,
        level=s["level"],
        gold=s["gold"],
        shop=s["shop"],
        health=3 if hp > 0.91 else None,
        items=items,
        roster=roster,
        roster_verified=set(roster) == set(s["loc"]),
        selected=bool(s["dragging"]),
        seconds_left=max(0, m.w.deadline - time.monotonic()),
        source_points=pts,
        target_points={k: (x, y + 13) for k, (x, y) in pts.items()},
        blocked=["roll", "level", "scout", "loot", "reforge"],
    )


def reconcile_release(m, port, pending, stage):
    """After a guard interrupts a release, read only. Never resume that batch."""
    j, expected, base = pending
    if (
        j["kind"] != "equip"
        or not port.released
        or port.released_step != j["batch_step"]
    ):
        return False
    end = clock() + 1.65
    prev = m.w.last_frame
    agrees = 0
    port.source_seen = None
    while clock() < end:
        try:
            m.check_run()
            m.read(0.02)
        except (RuntimeError, ValueError):
            return False
        if m.w.last_frame <= prev:
            continue
        prev = m.w.last_frame
        st = observed(m, deepcopy(base["roster"]), stage)
        if (
            not st["focused"]
            or not st["own_board"]
            or st["selected"]
            or not st["roster_verified"]
            or st["health"] is None
            or st["level"] != base["level"]
            or st["gold"] != base["gold"]
        ):
            return False
        confirm_item(m, port, st, j, expected, base)
        if st["roster"] == expected["roster"] and st["items"] == expected["items"]:
            agrees += 1
            if agrees == 2:
                m.roster = deepcopy(st["roster"])
                m.keep()
                port.event(
                    "late_receipt",
                    step=j["batch_step"],
                    kind=j["kind"],
                    target=j["target"],
                )
                return True
        else:
            agrees = 0
    return False


def allocate(m, req):
    limit = req["allocate"]
    if type(limit) is not int or not 1 <= limit <= 8:
        raise ValueError("每次最多复核八个装备事务")
    m.w.prev = None
    m.w.deadline = time.monotonic() + 40
    results = []
    seen = set()
    for i in range(limit + 1):
        s = m.check()
        if s["round"] != req["stage"] or s["detail"].get("name"):
            raise ValueError("装备阶段已变化")
        state = observed(m, m.roster, req["stage"])
        if not state.get("roster_verified") or not state.get("own_board"):
            break
        m.equipment.poll(state, wait=True)
        m.equipment.submit(state, m.raw, s["loc"], force=True)
        info = m.equipment.poll(state, wait=True)
        if not info:
            break
        job = next(
            (j for j in info["candidates"] if repr(j["steps"]) not in seen), None
        )
        caption = f"左栏{info['tray']['total']}件 · 场上{info['field']['total']}件 · 已成装{info['field']['built']}件"
        if i == limit or not job:
            m.show(
                "装备智能体 · 已核账",
                "、".join(info["reasons"]) or "当前可核实的合成与分配已处理。",
                caption=caption,
            )
            break
        seen.add(repr(job["steps"]))
        m.show("装备智能体 · " + job["name"], job["reason"], "equip", caption)
        outcome = run(
            m,
            dict(
                id=req["batch_id"] + "G" + str(i + 1),
                stage=req["stage"],
                steps=job["steps"],
                trial_objects=req.get("trial_objects", []),
            ),
        )
        results.append(
            dict(gear=job["name"], target=job["steps"][-1]["name"], result=outcome)
        )
        if outcome.get("result") != "done":
            break
        m.read(0.08)
    crop_preview(m)
    return dict(allocations=results, roster=m.roster, items=inventory(m.raw))


def bench_crop(f, pos):
    x, y = GRID[pos]
    return f[y - 31 : y + 28, x - 20 : x + 20]


def run(m, q):
    goal = check_goal(q["rolling"]) if "rolling" in q else None
    if goal and "then" in q:
        raise ValueError("滚动规划不接收预填后续指令")
    m.w.deadline = time.monotonic() + (60 if goal else 45 if "then" in q else 32)
    m.w.prev = None
    m.remember(q.get("roster", {}))
    s = m.check()
    stage = s["round"]
    if stage != q.get("stage"):
        raise ValueError("试炼关卡变化")
    if s["detail"].get("name"):
        m.w.click(1460, 895)
        m.w.point(1460, 895)
        m.read(0.16)
    warm = observed(m, m.roster, stage)
    objects = q.get("trial_objects", [])
    if not isinstance(objects, list) or any(
        k not in BENCH or k in m.roster or k in m.s["loc"] for k in objects
    ):
        raise ValueError("道具占位与实际棋子冲突")
    reserved = {k: bench_crop(resize(m.raw), k).copy() for k in objects}
    warm["trial_objects"] = objects
    if warm["health"] is None:
        raise ValueError("生命标记不符")
    bid = q["id"]
    if not bid.isalnum() or len(bid) > 24:
        raise ValueError("批次编号无效")
    if goal:
        warm["reserve"] = goal.get("reserve", 0)
        limit = goal.get("max_steps", 18)
        if "steps" not in q:
            q = dict(
                q, steps=choose(dict(warm, step_ms=1100), goal, bid, [], min(6, limit))
            )
        if len(q["steps"]) > limit or not q["steps"]:
            raise ValueError("无可安全执行的初始步骤或超出限制")
    actions = ordered_steps(warm, q)
    if any(x["kind"] == "move" and x.get("other") for x in actions):
        raise ValueError("本轮只测空格落位")
    plan = compile_batch(dict(warm, step_ms=1100), q)
    if any(j.get("merge") for a, j in plan):
        raise ValueError("实测暂不跨合星")
    if any(j["kind"] == "sell" and UNITS[j["name"]]["cost"] != 1 for a, j in plan):
        raise ValueError("仅测试一费闲牌")
    path = D / (bid + ".jsonl")
    with path.open("x", encoding="utf-8"):
        pass
    port = TrialPort(m, bid, fast=q.get("fast", True) is True)
    director = RollingDirector(goal, bid, port.event, m.pool) if goal else None
    if director:
        port.queue_note = "第 1 批 · 正在读帧"
    port.event(
        "request",
        sent=q.get("sent"),
        wall=time.time(),
        size=m.w.size,
        steps=actions,
        rolling=goal,
        trial_objects=objects,
        fast=port.fast,
    )
    ledger = deepcopy(m.roster)
    pending = None
    last = 0
    count = 0
    token = None
    frames = 0
    centers = []
    with DuplexSession(port=port) as d:
        while time.monotonic() < m.w.deadline - 0.3:
            if d.executor.snapshot()["busy"]:
                m.w.guard()
            else:
                m.check_run()
            s = m.read()
            t = m.w.last_frame
            if t <= last:
                time.sleep(0.006)
                continue
            last = t
            st = observed(m, deepcopy(ledger), stage)
            st["trial_objects"] = objects
            if reserved and any(
                k in s["loc"] or ncc(bench_crop(resize(m.raw), k), img0) < 0.71
                for k, img0 in reserved.items()
            ):
                st.update(
                    needs_recheck=True,
                    roster_verified=False,
                    blocked_cells=objects,
                    pending_read=True,
                )
            if goal:
                st["reserve"] = goal.get("reserve", 0)
            # Picking up a unit displays its bar *above* the final landing
            # point. Do not count those frames towards a stable equipment target.
            centers = [] if st["selected"] else (centers + [dict(s["loc"])])[-3:]
            if pending and pending[0]["kind"] == "move" and not st["selected"]:
                moved = pending[0]["dst"]
                # Its first two occupied frames prove the move but may both
                # precede the drop animation. Keep all other cells usable.
                if centers:
                    centers[-1].pop(moved, None)
            st["unsettled_cells"] = [
                cell
                for cell, (x, y) in s["loc"].items()
                if len(centers) < 3
                or any(
                    cell not in v or abs(v[cell][0] - x) > 1 or abs(v[cell][1] - y) > 1
                    for v in centers
                )
            ]
            if pending is not None:
                j, expected, base = pending
                now_loc = set(s["loc"])
                if j["kind"] == "equip":
                    confirm_item(m, port, st, j, expected, base)
                elif j["kind"] in ("sell", "move") and st["selected"]:
                    src = j["src"]
                    f = resize(m.raw)
                    same = (
                        now_loc in (set(ledger) - {src}, set(ledger))
                        and selected_square(f, set(ledger)) == src
                    )
                    if same and port.picked == src:
                        st.update(selected_cell=src, roster_verified=True)
                    if (
                        s.get("selling_score", 0) > 0.78
                        and ncc(f[1040:1083, 888:924], m.sl[1046:1078, 895:911]) > 0.74
                    ):
                        st.update(sale_price=1)
                    # The sell strip hides all five slots during a pick.
                    if st["shop"] == ["?"] * 5:
                        st["shop"] = base["shop"]
                    if (
                        same
                        and port.picked
                        and not (
                            D / (bid + "-pick" + str(j["batch_step"]) + ".jpg")
                        ).exists()
                    ):
                        img(D / (bid + "-pick" + str(j["batch_step"]) + ".jpg"), f)
                elif (
                    now_loc == set(expected["roster"])
                    and now_loc != set(ledger)
                    and not st["selected"]
                ):
                    st.update(roster=deepcopy(expected["roster"]), roster_verified=True)
            port.frame = st
            if director:
                revision = read_json(D / "revision.json")
                if (
                    revision.get("token")
                    and revision["token"] != token
                    and revision.get("instance") == os.getpid()
                    and revision.get("parent") == q.get("id_original")
                    and q.get("id_original")
                ):
                    token = revision["token"]
                    stamp = revision.get("sent")
                    queued = (
                        isinstance(stamp, (int, float))
                        and 0 <= time.time() - stamp < 1.5
                        and director.revise(d.batch, revision)
                    )
                    atomic(
                        D / "revision_status.json",
                        dict(
                            token=token,
                            queued=bool(queued),
                            confirmed=count,
                            after=director.end,
                        ),
                    )
                director.take(d.batch)
                if director.group_start:
                    port.queue_note = f"已确认{count}步 · 预排至{len(d.batch.plan)}步"
                elif director.future:
                    port.queue_note = "执行中 · 后台规划下一批"
            r = d.tick(
                st,
                observed_ms=t * 1000,
                shared_clock=True,
                batch=q if not frames else None,
            )
            frames += 1
            b = r.get("batch", {})
            e = r["execution"]
            ev = e["events"]
            if director and any(x["status"] in ("confirmed", "accepted") for x in ev):
                director.start(d.batch, dict(st, step_ms=e["device_step_ms"]))
            log = dict(
                ts=t,
                at=clock(),
                frame=frames,
                loc=s["loc"],
                shop=s["shop"],
                gold=s["gold"],
                items=st["items"],
                stage=s["round"],
                level=s["level"],
                picked=st.get("selected_cell"),
                selected=s["dragging"],
                price=st.get("sale_price"),
                sale=s.get("selling_score"),
                b=b.get("status"),
                n=b.get("confirmed"),
                why=b.get("reason") or r.get("hold") or r.get("error"),
                events=ev,
                busy=e["busy"],
                preview=r.get("lookahead"),
                head=r["fast"].get("head"),
                planned=len(d.batch.plan),
            )
            write_line(path.name, log)
            for event in ev:
                if event["status"] == "confirmed":
                    if not pending:
                        raise RuntimeError("回执缺少前序操作")
                    if set(pending[1]["roster"]) != set(s["loc"]):
                        raise ValueError("成交但入席位置未确认")
                    ledger = deepcopy(pending[1]["roster"])
                    m.roster = ledger
                    m.keep()
                    updated = dict(st, roster=ledger, roster_verified=True)
                    m.equipment.poll(updated)
                    m.equipment.submit(updated, m.raw, s["loc"])
                    pending = None
                    count += 1
                    img(D / (bid + "-done" + str(count) + ".jpg"), resize(m.raw))
                if event["status"] == "accepted":
                    j = r["fast"]["head"]
                    pending = (j, transition(st, j), st)
                    port.before_image = m.raw.copy()
                    if j["kind"] == "equip":
                        img(
                            D / (bid + "-before" + str(j["batch_step"]) + ".jpg"),
                            resize(m.raw),
                        )
            if b.get("status") in ("cancelled", "done") or (
                frames >= 12 and not port.dispatched and not e["pending"]
            ):
                break
            time.sleep(0.004)
        late = False
        if (
            pending is not None
            and pending[0]["kind"] == "equip"
            and b.get("status") == "cancelled"
        ):
            d.executor.close()
            late = reconcile_release(m, port, pending, stage)
        print(
            "batch",
            bid,
            count,
            b.get("status"),
            b.get("reason"),
            port.error,
            frames,
            "frames",
            d.lane.flow.counts.get("precomputed", 0),
            "reuse",
            r.get("hold"),
            r.get("error"),
        )
        port.event(
            "finish",
            frames=frames,
            count=count,
            outcome=b.get("status"),
            reason=b.get("reason"),
            err=port.error,
            late=late,
            reused=d.lane.flow.counts.get("precomputed", 0),
        )
        m.show(
            "已确认 " + str(count) + "/" + str(len(d.batch.plan)) + " 步",
            "已确认迟到的装备回执，剩余步骤已撤销。"
            if late
            else b.get("reason")
            or port.error
            or "本批已结束，核验操作间隔和棋盘变化。",
            caption="单人试炼 · " + bid,
        )
        return dict(
            confirmed=count,
            late_receipt=late,
            frames=frames,
            result=b.get("status"),
            error=port.error or b.get("reason"),
        )


def main():
    import win32event
    import win32api

    if sys.argv[1:] == ["--calibrate"]:
        return save_first_frame()
    if sys.argv[1:] == ["--serve"]:
        from .second_trial import serve

        cv2.setNumThreads(2)
        return serve("test", factory=Trial)
    mutex = win32event.CreateMutex(None, False, "Local\\TrialInGameSingleOperator")
    if win32api.GetLastError() == 183:
        raise RuntimeError("已有试炼执行器")
    cv2.setNumThreads(2)
    q = json.load(sys.stdin)
    m = Trial()
    try:
        if q.get("clear"):
            s = m.check(False)
            cell = q["clear"]
            if (
                not s["dragging"]
                or selected_square(resize(m.raw), set(m.roster) | {cell}) != cell
            ):
                raise ValueError("选中状态有变")
            dst = q.get("restore", cell)
            if dst != cell and (
                dst not in m.roster
                or dst in s["loc"]
                or set(m.roster) - set(s["loc"]) != {dst}
            ):
                raise ValueError("原位置未被证实为空")
            m.w.click(*GRID[dst])
            m.w.point(1460, 895)
            m.read(0.24)
        elif "transit" in q:
            print(json.dumps(m.perform(q), ensure_ascii=False))
        elif q.get("utility"):
            actions = q["utility"]
            if len(actions) > 3 or any(
                t not in ("loot", "go")
                and not t.startswith(("i:", "tip:", "walk:", "choose:"))
                for t in actions
            ):
                raise ValueError("仅用于试炼辅助操作")
            m.check_run()
            if m.read()["button"] is not True and not m.s.get("choice"):
                raise ValueError("不在试炼")
            Solo.perform(
                m,
                dict(
                    actions=actions,
                    uncertain=q.get("uncertain", []),
                    defer_collect=q.get("defer_collect") is True,
                    why="准备下一轮测试所需的弈子与装备",
                    aim="单人试炼 · 端口验证",
                ),
            )
        elif q.get("steps") or q.get("rolling"):
            run(m, q)
        m.inspect()
    finally:
        m.close()
        win32api.CloseHandle(mutex)


if __name__ == "__main__":
    main()
