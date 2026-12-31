"""Disk-fed desktop observations. Plans, action receipts and HUD notes; no input."""

from __future__ import annotations
import json
import os
import time
import traceback
import cv2
import numpy as np
from .game_gear import inventory
from .match_hud import _templates, gold_of, read_round
from .stream_vision import StreamReader
from .game_policy import resolve_shop
from .trial_status import atomic, read_json
from .round_hub import RoundHub
from .engine import UNITS
from .session_paths import ASSETS, D
from .sweep import detect_loot
from .huddle import parse_roster


def dark(f):
    return float((f.max(axis=2) < 76).mean())


def selection(f):
    # Distinct nearly black sides of sell bar and nonblank central caption.
    return bool(
        _templates().selling(f)
        or f[1024:1087, 530:802].std() < 15
        and f[1024:1087, 1100:1452].std() < 15
        and f[1024:1087, 868:1024].std() > 14
        and f[1024:1087, 530:802].mean() < 60
    )


def gear_tooltip(f, y):
    return bool(dark(f[y - 15 : y + 30, 81:274]) > 0.52)


def confirmed(s):
    out = {}
    for k, v in s.items():
        if not v:
            continue
        if isinstance(v, str):
            n, *gear = v.split("/")
            row = parse_roster({k: n})[k]
            row["gear"] = gear or []
            out[k] = row
        else:
            out[k] = v
    return out


def assign(roster, src, dst):
    a, b = roster.pop(src, None), roster.pop(dst, None)
    if a:
        roster[dst] = a
    if b:
        roster[src] = b


def tidy(text):
    return str(text)[:42]


def score_panel(phase):
    return dict(
        mode="normal",
        planning=True,
        dual=True,
        title="普通匹配  ·  准备中",
        stage="",
        health=None,
        route="候选阵容将随本局来牌调整",
        watch="优先留对子和前后排组合",
        board="等待初始棋盘",
        needs="观察首批散件",
        perks="核对强化选项与刷新机会",
        adapt="等到来牌与掉落支持再确定路线",
        formation="核实单位星级与羁绊",
        economy="优先守息，连胜与低血量适当放宽",
        gear="散件等待过久会提高合成优先级",
        loot="按小小英雄位置与掉落点规划路线",
        headline="只记录本局游戏窗口与游戏原声",
        kind="plan",
        changed=time.time(),
    )


class Reviewer:
    def __init__(self):
        self.reader = StreamReader().preload("standard")
        self.t = _templates()
        self.hub = RoundHub()
        self.knowledge = dict(
            mode="normal", health=100, roster={}, phase="unknown", augments=[]
        )
        self.last_stage = None
        self.refs = {}
        self.age = {}
        self.last_items = []
        self.issues = {}
        self.panel = score_panel("lobby")
        self.when = 0
        for n, (stem, j) in read_json(ASSETS / "shop_verified.json").items():
            if n in UNITS and stem.isdigit() and (ASSETS / (stem + ".jpg")).exists():
                q = cv2.imdecode(np.fromfile(ASSETS / (stem + ".jpg"), np.uint8), 1)
                x = 574 + (j - 1) * 216
                self.refs[n] = cv2.resize(
                    q, (2048, 1152), interpolation=cv2.INTER_AREA
                )[1008:1090, x : x + 105].copy()

    def read(self, f, req):
        stamp = time.perf_counter()
        change = dict(req.get("set") or {})
        if isinstance(change.get("activity"), str):
            change["title"] = change["activity"]
        src = change.pop("swap", None)
        K = self.knowledge
        if src:
            assign(K["roster"], *src)
        patch = change.pop("patch", {})
        K["roster"] = confirmed(dict(K["roster"], **patch))
        if "roster" in change:
            change["roster"] = confirmed(change["roster"])
        for key in (
            "title",
            "headline",
            "activity",
            "offers",
            "can_refresh",
            "offer_kind",
            "shop",
            "seconds_left",
            "carousel",
            "menu",
            "item_age_rounds",
            "pressure",
            "gold",
            "xp",
        ):
            K.pop(key, None)
        K.update(change)
        raw = self.reader.read(
            cv2.resize(f, (1920, 1080), interpolation=cv2.INTER_AREA)
        )
        t = self.t
        stage = (
            change.get("stage") or read_round(f) or raw.get("round") or K.get("stage")
        )
        if stage and stage not in [
            f"{i}-{j}" for i in range(1, 10) for j in range(1, 8)
        ]:
            stage = K.get("stage")
        lv, xp = t.read_level(f)
        lv = change.get("level") or lv or raw.get("level")
        if not lv and stage == self.last_stage:
            lv = K.get("level")
        if lv:
            K["level"] = lv
        if stage and stage != self.last_stage:
            if not change.get("phase"):
                K["phase"] = "unknown"
            self.issues = {}
            self.age = {k: v + 1 for k, v in self.age.items()}
            self.last_stage = stage
        if stage:
            K["stage"] = stage
        xp = change.get("xp", xp if xp is not None else raw.get("xp"))
        g = gold_of(f)
        if g is None:
            g = raw.get("gold")
        g = change.get("gold", g)
        shop = resolve_shop(f, raw["shop"]) if "?" in raw["shop"] else raw["shop"]
        for i, n in enumerate(shop):
            if n == "?":
                x = 574 + i * 216
                matches = [
                    name
                    for name, tile in self.refs.items()
                    if cv2.matchTemplate(
                        f[1000:1096, x - 8 : x + 114], tile, cv2.TM_CCOEFF_NORMED
                    ).max()
                    > 0.89
                ]
                if len(matches) == 1:
                    shop[i] = matches[0]
        known = sum(n in UNITS or n == "-" for n in shop)
        selling = selection(f)
        menu = t.choice(f) if known == 0 and not selling else None
        items = inventory(f) if stage else []
        if len(items) > 9 and items.count("?") > 6:
            items = []
        self.age = {k: self.age.get(k, 0) for k in items if k != "?"}
        phase = K.get("phase", "unknown")
        if menu:
            phase = "choice"
        if change.get("refresh_done"):
            self.hub.confirm_refresh(stage, change["refresh_done"])
        # Use only an explicitly established own board in an ordinary game.
        own = K.get("own_board", True)
        drops = []
        if stage and own and not selling and not menu and not stage.endswith("-4"):
            try:
                drops = detect_loot(f, dict(raw, obstacles=[]))["drops"]
            except (KeyError, ValueError):
                pass
        coords = [(z["x"], z["y"]) for z in drops if z["kind"] == "blue"]
        raw_state = dict(
            K,
            items=items,
            level=lv,
            gold=g,
            xp=xp,
            stage=stage,
            shop=shop,
            phase=phase,
            dragging=selling,
            choice=menu,
            drops=drops,
            item_age_rounds=max(
                [
                    v
                    for k, v in self.age.items()
                    if "拆卸器" not in k and "重铸器" not in k
                ]
                + [0]
            ),
        )
        display = {}
        if (
            K.get("roster")
            and lv
            and stage
            and (g is not None or K.get("offers"))
            and not selling
        ):
            try:
                if g is None:
                    raw_state.update(gold=0, phase="choice")
                display = self.hub.evaluate(raw_state)
                self.panel.update(display["panel"])
                atomic(D / "agenda.json", display)
            except Exception as e:
                display = {"error": str(e)}
                with (D / "issues.txt").open("a", encoding="utf8") as l:
                    l.write(traceback.format_exc() + "\n")
        p = self.panel
        for k in [
            "title",
            "headline",
            "kind",
            "route",
            "watch",
            "needs",
            "adapt",
            "gear",
            "formation",
            "loot",
            "economy",
            "perks",
            "board",
        ]:
            if change.get(k):
                p[k] = change[k]
        if not change.get("title") and req.get("label"):
            p["title"] = req["label"]
        if not change.get("loot"):
            p["loot"] = (
                "蓝色法球候选 " + str(len(coords)) + " 处，等待确认"
                if coords
                else (
                    "选秀期间单独观察"
                    if stage and stage.endswith("-4")
                    else "切场或开球后再复核"
                )
            )
        p.update(
            dual=True,
            mode="normal",
            planning=True,
            stage=stage or "",
            level=lv,
            gold=g,
            changed=time.time(),
            health=K.get("health") if stage else None,
            rank=K.get("rank"),
        )
        if display.get("error"):
            p["headline"] = "需复核  " + tidy(display["error"])
        atomic(D / "commentary.json", p)
        atomic(D / "observed.json", K)
        act = req.get("action") or []
        hover = (
            len(act) >= 4
            and type(act[0]) is int
            and act[0] < 69
            and act[3] > 0
            and gear_tooltip(f, act[1])
        )
        groups = [j["name"] for j in display.get("shop", [])]
        choice = display.get("choice") or {}
        brief = dict(
            stage=stage,
            lv=lv,
            xp=xp,
            g=g,
            shop=shop if known else [],
            gear=items,
            blue=coords[:5],
            selling=selling,
            tip=hover,
            menu=menu,
            watch=groups,
            choice=[choice.get("action"), choice.get("slot")] if choice else [],
            next=tidy(display.get("queue", [{}])[0].get("reason", ""))
            if display.get("queue")
            else "",
            error=display.get("error"),
        )
        ms = round((time.perf_counter() - stamp) * 1000)
        with (D / "events.jsonl").open("a", encoding="utf8") as l:
            l.write(
                json.dumps(
                    dict(
                        wall=time.time(),
                        token=req["token"],
                        action=act,
                        obs=brief,
                        roster=K["roster"],
                        panel=p,
                        phase=phase,
                        ms=ms,
                        label=req.get("label"),
                    ),
                    ensure_ascii=False,
                    default=int,
                )
                + "\n"
            )
        w = req.get("width", 512)
        if w:
            view = cv2.resize(f, (w, round(w * 9 / 16)), interpolation=cv2.INTER_AREA)
            cv2.imencode(".jpg", view, [cv2.IMWRITE_JPEG_QUALITY, 92])[1].tofile(
                str(D / "mini.jpg")
            )
        self.last_items = items
        return {
            k: v
            for k, v in brief.items()
            if v is not None and v != [] and v != "" and v is not False
        }


def run():
    if D == ASSETS:
        raise ValueError("请选择新记录目录")
    D.mkdir(parents=True, exist_ok=True)
    cv2.setNumThreads(2)
    op = Reviewer()
    last = ""
    if not (D / "commentary.json").exists():
        atomic(D / "commentary.json", op.panel)
    atomic(D / "notes_status.json", dict(ready=True, pid=os.getpid()))
    start = time.monotonic()
    while not (D / "notes.stop").exists() and time.monotonic() - start < 4800:
        req = read_json(D / "frame.json")
        if not req.get("token") or req["token"] == last:
            time.sleep(0.012)
            continue
        last = req["token"]
        try:
            f = cv2.imdecode(np.fromfile(D / "current.jpg", np.uint8), 1)
            if f.shape[:2] != (1152, 2048):
                raise ValueError("请核实窗口尺寸")
            atomic(D / "summary.json", dict(token=last, summary=op.read(f, req)))
        except Exception as e:
            (D / "error.txt").write_text(traceback.format_exc(), encoding="utf8")
            atomic(D / "summary.json", dict(token=last, error=str(e)))
    op.hub.close()
    atomic(D / "notes_status.json", dict(closed=True))


if __name__ == "__main__":
    run()
