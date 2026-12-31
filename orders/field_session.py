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
from .stream_vision import StreamReader, _standard
from .game_policy import resolve_shop
from .trial_status import atomic, read_json
from .duplex import DuplexSession
from .standings_feed import StandingsFeed, FIELDS
from .round_memory import RoundMemory, Pace
from .roster_receipts import review as roster_review
from .round_timer import RoundTimer, read_seconds, consensus
from .hud_2400 import read as read_alternate
from .health_fusion import HealthFusion
from .engine import UNITS, CELLS, BENCH
from .tray_feedback import TrayEvidence
from .equip_feedback import EquipFeedback
from .gear_evidence import GearEvidence
from .gear_steward import HolderMonitor
from .combat_window import PhaseBridge, carousel
from .avatar_lane import scan as scan_board
from .endgame_budget import bench_clear_slots
from .shop_fallback import recover
from .lineup_track import annotate_panel
from .equip_target import evidence_points
from .session_paths import ASSETS, D
from .huddle import parse_roster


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
    """Source tooltip still visible. y uses the reviewer's 2048x1152 coordinates."""
    h, w = f.shape[:2]
    if (w, h) not in ((1920, 1080), (2048, 1152), (2560, 1440)) or not 15 <= y < 1125:
        return False
    center = round(y * h / 1152)
    area = f[
        center - round(12 * h / 1080) : center + round(22 * h / 1080),
        round(303 * w / 1920) : round(382 * w / 1920),
    ]
    return bool(
        (area.max(axis=2) < 56).mean() > 0.90
        and area.std() < 16
        and 7 < area.mean() < 30
    )


def roster_delta(change):
    # Old director files used "patch" both for a version and a roster delta.
    delta = change.pop("patch") if isinstance(change.get("patch"), dict) else {}
    return {**delta, **(change.pop("roster_patch", None) or {})}


class GearCheck:
    def __init__(self):
        self.pending = None

    def observe(self, f, action, stage, ms):
        if action:
            self.pending = None
            if (
                stage
                and isinstance(action, list)
                and len(action) == 4
                and type(action[0]) is int
                and 0 <= action[0] < 69
                and action[3] > 0
            ):
                self.pending = (stage, action[1], ms)
        if not self.pending:
            return None
        origin, y, t = self.pending
        if origin != stage or not 0 <= ms - t <= 2600:
            self.pending = None
            return None
        if ms - t >= 200 and gear_tooltip(f, y):
            return "源装备提示仍在，先核对拿取状态"
        return "待核对装备栏和目标，暂缓再次拖动"


def confirmed(s):
    out = {}
    for k, v in s.items():
        if not v:
            continue
        if isinstance(v, str):
            n, *gear = v.split("/")
            row = parse_roster({k: n})[k]
            row["gear"] = [g for g in gear if g] if gear else None
            out[k] = row
        else:
            out[k] = v
    return out


def assign(roster, src, dst):
    if src == dst or src not in CELLS + BENCH or dst not in CELLS + BENCH:
        return False
    a, b = roster.pop(src, None), roster.pop(dst, None)
    if a:
        roster[dst] = a
    if b:
        roster[src] = b
    return True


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


class Reviewer(DuplexSession):
    def __init__(self, *, port=None, lane=None):
        self.reader = StreamReader().preload("standard")
        self.t = _templates()
        super().__init__(port=port, lane=lane)
        self.standings = StandingsFeed()
        self.health2400 = HealthFusion()
        self.focus = {}
        self.knowledge = dict(
            mode="normal", health=None, roster={}, phase="unknown", augments=[]
        )
        self.last_stage = None
        from pathlib import Path

        self.refs = {
            "伊芙琳": np.load(
                Path(__file__).with_name("eve_shop11.npy"), allow_pickle=False
            )
        }
        self.memory = RoundMemory()
        self.last_cells = None
        self.pace = Pace()
        self.timer = RoundTimer()
        self.gear_check = GearCheck()
        self.tray = TrayEvidence()
        self.equip_feedback = EquipFeedback()
        self.cell_evidence = GearEvidence()
        self.holders = HolderMonitor()
        self.tray_message = None
        self.panel = score_panel("lobby")
        self.strategy_revision = 0
        self.standard = None
        self.bridge = PhaseBridge()
        self.when = None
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
        patch = roster_delta(change)
        now_ms = req.get("observed_ms", stamp * 1000)
        if self.when is not None and now_ms <= self.when:
            return dict(error="跳过重复或乱序观测", read_only=True)
        observed_gap = round(now_ms - self.when, 3) if self.when is not None else None
        self.when = now_ms
        board = self.standings.observe(
            req.get("native_frame", f),
            now_ms,
            own_board=change.get("own_board"),
            target_traits=change.get("target_traits", self.focus.get("traits")),
            core=change.get("core", self.focus.get("carries")),
        )
        change["health"] = self.health2400.read(f, now_ms, board, change.get("health"))
        health_filled = self.health2400.source == "badge"
        if self.health2400.source in ("away", "conflict"):
            board = dict(board, rank=None, alive_count=None, tied=None)
        for key in FIELDS:
            change.setdefault(key, board.get(key))
        if board.get("health") == 0:
            change["health"] = 0
        if board.get("own_board") is False:
            change["own_board"] = False
            patch = {}
            for key in ("swap", "roster", "item_receipt"):
                change.pop(key, None)
        if isinstance(change.get("activity"), str):
            change["title"] = change["activity"]
        src = change.pop("swap", None)
        K = self.knowledge
        bad_swap = bool(src) and not (
            isinstance(src, (list, tuple))
            and len(src) == 2
            and assign(K["roster"], *src)
        )
        if bad_swap:
            change["pending_read"] = True
        K["roster"] = confirmed(dict(K["roster"], **patch))
        if "roster" in change:
            change["roster"] = confirmed(change["roster"])
        for key in (
            "cursor_clear",
            "age_ms",
            "step_ms",
            "phase",
            "stale",
            "paused",
            "stop_requested",
            "pending_merge",
            "pending_changes",
            "refresh_done",
            "selected",
            "selected_cell",
            "sale_price",
            "request_review",
            "choice",
            "detail_open",
            "blocked_cells",
            "xp_needed",
            "item_receipt",
            "target_points",
            "roster_verified",
            "pending_read",
            "occluded",
            "blocked_view",
            "detail",
            "own_board",
            "geometry_verified",
            "waypoints",
            "moving",
            "drops_verified",
            "blocked",
            "allow_scout",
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
        stage = change.get("stage") or read_round(f) or raw.get("round")
        if stage and stage not in [
            f"{i}-{j}" for i in range(1, 10) for j in range(1, 8)
        ]:
            stage = None
        lv, xp = t.read_level(f)
        lv = change.get("level") or lv or raw.get("level")
        alt = read_alternate(f)
        if not lv:
            lv = alt.get("level")
        if lv:
            K["level"] = lv
        pace = self.pace.observe(
            now_ms,
            same_scene=bool(stage and stage == self.last_stage),
            has_action=bool(req.get("action")),
        )
        if self.executor is not None and not self.executor.replay:
            pace = self.executor.snapshot()["device_step_ms"]
        if stage and stage != self.last_stage:
            self.last_stage = stage
        if stage:
            K["stage"] = stage
        xp = change.get("xp", xp if xp is not None else raw.get("xp"))
        if (
            alt.get("level") == lv
            and alt.get("xp") is not None
            and alt.get("xp_needed")
            and "xp" not in change
            and "xp_needed" not in change
        ):
            xp = alt["xp"]
            K["xp_needed"] = alt["xp_needed"]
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
        initial_shop = list(shop)
        if stage and "?" in shop and K.get("set") in (19, "19", "S19"):
            shop = recover(f, shop)
        recovered = {
            str(i): b for i, (a, b) in enumerate(zip(initial_shop, shop), 1) if a != b
        }
        known = sum(n in UNITS or n == "-" for n in shop)
        selling = selection(f)
        menu = t.choice(f) if known == 0 and not selling else None
        items = inventory(f) if stage else []
        tray_visible = True
        if len(items) > 9 and items.count("?") > 6:
            items = []
            tray_visible = False
        phase = change.get("phase") or raw.get("phase") or "unknown"
        if (
            phase == "unknown"
            and not self.standings.away
            and not selling
            and stage
            and not change.get("stale")
            and not change.get("occluded")
        ):
            if alt.get("phase") == "prepare" and known >= 3:
                phase = "prepare"
            elif alt.get("phase") == "combat":
                phase = "combat"
        if menu or change.get("offers"):
            phase = "choice"
        countdown = (
            consensus(req.get("native_seconds"), read_seconds(f)) if stage else None
        )
        population = None
        if (
            phase == "unknown"
            and countdown is not None
            and stage
            and not carousel(stage)
            and K.get("own_board", True)
            and not self.standings.away
            and (K.get("health") or 0) > 0
            and not selling
            and known >= 3
            and g is not None
            and lv
            and not change.get("stale")
            and not change.get("occluded")
        ):
            population = _standard().preparation_evidence(f, lv)
            if population is not None:
                phase = "prepare"
        from .match_rules import opening

        open_board = bool(
            self.standard is not None
            and phase in ("unknown", "prepare")
            and known >= 3
            and not menu
            and not selling
            and not self.standings.away
            and K.get("own_board")
            and opening(f, stage, lv, raw.get("loc"))
        )
        if open_board:
            phase = "prepare"
        raw_phase = phase
        phase = self.bridge.resolve(
            stage,
            phase,
            countdown,
            now_ms,
            clear=bool(
                not menu
                and not selling
                and K.get("own_board") is True
                and not self.standings.away
                and not any(
                    change.get(k)
                    for k in ("stale", "occluded", "pending_read", "blocked_view")
                )
            ),
            shop_visible=bool(known >= 4 and lv and g is not None),
        )
        left = self.timer.observe(stage, phase, countdown, now_ms)
        if open_board and left is None:
            # A short renewable window only while the large under-capacity display is visible.
            left = 3.2
        if "seconds_left" in change:
            explicit = change["seconds_left"]
            left = explicit if left is None or explicit is None else min(left, explicit)
        act = req.get("action") or []
        in_motion = False
        if self.executor is not None:
            in_motion, released = self.executor.gear_observation(stage, now_ms)
            if released and not act:
                act = released
        gear_note = self.gear_check.observe(f, act, stage, now_ms)
        # Use only an explicitly established own board in an ordinary game.
        own = K.get("own_board", True)
        board_clear = bool(
            own
            and not self.standings.away
            and not selling
            and not menu
            and not any(
                change.get(k)
                for k in ("occluded", "stale", "blocked_view", "pending_read")
            )
        )
        reliable = board_clear and bool(tray_visible)
        scan = {}
        if (
            stage
            and board_clear
            and not carousel(stage)
            and phase in ("combat", "prepare", "unknown")
        ):
            try:
                seed = dict(raw, mode="normal", phase=phase, obstacles=[])
                scan = (
                    self.standard.reader.sample(f, seed, K.get("health"), stage, now_ms)
                    if self.standard is not None
                    else scan_board(f, seed, K.get("health"))
                )
            except (KeyError, ValueError):
                pass
        elif self.standard is not None:
            self.standard.reader.invalidate()
        receipt = (
            None
            if in_motion
            else self.tray.observe(stage, now_ms, items, act, visible=reliable)
        )
        equip_status = self.equip_feedback.observe(
            f,
            act,
            stage,
            now_ms,
            items,
            receipt=receipt,
            visible=reliable,
            phase=phase,
            in_motion=in_motion,
            avatar=scan.get("avatar"),
            cursor_clear=change.get("cursor_clear") is True,
        )
        if equip_status:
            gear_note = equip_status.get("note")
            self.gear_check.pending = None
        if act or not reliable:
            self.tray_message = None
        if receipt:
            self.gear_check.pending = None
            label = (
                "已移出，满栏补位"
                if receipt["status"] == "refilled"
                else "已移出装备栏"
            )
            self.tray_message = (
                stage,
                now_ms,
                receipt["item"] + label + "，核对持有人",
            )
        if self.tray_message:
            scene, t0, note = self.tray_message
            if stage == scene and now_ms - t0 < 1500:
                gear_note = note
            else:
                self.tray_message = None
        drops = scan.get("drops", [])
        coords = [(z["x"], z["y"]) for z in drops if z["kind"] == "blue"]
        memory = self.memory.update(
            stage,
            items,
            K["roster"],
            receipt=change.get("item_receipt"),
            visible=bool(
                stage
                and tray_visible
                and own
                and not selling
                and not menu
                and phase in ("prepare", "combat")
                and not change.get("stale")
            ),
        )
        raw_state = dict(
            K,
            items=items,
            level=lv,
            gold=g,
            xp=xp,
            stage=stage,
            shop=shop,
            phase=phase,
            opening_verified=open_board,
            phase_source=self.bridge.source,
            clock_raw=countdown,
            tray_visible=bool(tray_visible and reliable),
            dragging=selling,
            choice=menu,
            drops=drops,
            avatar=scan.get("avatar"),
            obstacles=scan.get("obstacles", []),
            pickup_ms=scan.get("pts_ms"),
            drops_verified=bool(
                scan
                and scan.get("avatar")
                and board_clear
                and phase in ("prepare", "combat", "unknown")
                and K.get("own_board") is True
                and K.get("geometry_verified") is True
            ),
            item_age_rounds=change.get("item_age_rounds", memory["item_age_rounds"]),
            failed_gear=memory["failed_gear"],
            seconds_left=left,
            clock_required=phase in ("prepare", "choice"),
            equip_steps=3,
            bench_clear_slots=bench_clear_slots(f)
            if reliable and phase == "prepare"
            else None,
            step_ms=change.get("step_ms", pace),
        )
        human = self.mailbox.poll() if getattr(self, "mailbox", None) else []
        if self.standard is not None:
            self.standard.human_messages = human
        if human:
            raw_state["human_messages"] = human
        raw_state["rejected_slots"] = (equip_status or {}).get("rejected_slots", [])
        if self.standard is not None:
            self.standard.reconcile(raw_state, raw, f, now_ms / 1000)
            K["roster"] = raw_state["roster"]
            phase = raw_state["phase"]
            left = raw_state.get("seconds_left")
        if equip_status and equip_status.get("input_hold"):
            raw_state["blocked"] = sorted(
                set(raw_state.get("blocked") or ())
                | set(equip_status["blocked_actions"])
            )
        discrepancies = self.holders.observe(
            raw_state,
            f,
            raw.get("loc") or {},
            now_ms,
            reliable and not act and not in_motion and not change.get("pending_merge"),
        )
        if discrepancies:
            raw_state["conflicts"] = discrepancies
            raw_state["blocked"] = sorted(
                set(raw_state.get("blocked") or ())
                | ({"reforge"} if self.standard is not None else {"equip", "reforge"})
            )
        if self.standard is not None:
            raw_state["commander_busy"] = bool(self.standard.pending)
            raw_state["commander_floor"] = self.standard.floor
            raw_state["commander_level_order"] = any(
                job.split()[:1] == ["f"]
                for job in tuple(getattr(self.standard, "jobs", ()))
            )
            raw_state["commander_paused"] = bool(req.get("commander_paused"))
        lineup = self.intent(raw_state)
        macro = lineup.get("macro")
        if gear_note and (not equip_status or equip_status.get("hold") or receipt):
            raw_state["blocked"] = sorted(
                set(raw_state.get("blocked") or ()) | {"equip", "reforge"}
            )
        read_end = time.perf_counter()
        display = self.tick(
            raw_state,
            observed_ms=now_ms,
            shared_clock=req.get("shared_clock", False),
            gate=req.get("gate"),
            action=act,
            receipt=receipt,
            equip_feedback=equip_status,
            timing=req.get("operator_timing"),
            points=lambda s: evidence_points(f, s),
            lineup=lineup,
            batch=req.get("batch"),
        )
        fast = display["fast"]
        if self.standard is not None:
            self.standard.submit(raw_state, display)
            if getattr(self.standard, "background", None):
                self.standard.plan_ahead(raw_state, lineup)
        # Neither the input worker nor fresh market decisions depend on report I/O.
        if self.standard is not None and raw_state.get("normal_coordination"):
            from .round_coach import publish

            publish(self.standard, raw_state, lineup, D, atomic)
        if macro and macro["revision"] != self.strategy_revision:
            atomic(D / "strategy_plan.json", macro)
            with (D / "strategy_plan.jsonl").open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(macro, ensure_ascii=False) + "\n")
            self.strategy_revision = macro["revision"]
        execution = display.get("execution")
        cell_signal = None
        if execution:
            cell_signal = self.cell_evidence.observe(
                f, raw_state, now_ms, fast, execution, unobscured=reliable
            )
            if cell_signal:
                display["cell_signal"] = cell_signal
        if display.get("error"):
            with (D / "issues.txt").open("a", encoding="utf-8") as stream:
                stream.write(str(display["error"]) + "\n")
        # The response is supplemental text only. It can never replace the
        # decision for this observation or hold the local planner open.
        if req.get("strategy_reply") and not display.get("error"):
            display["reply_accepted"] = self.lane.submit(req["strategy_reply"])
            if display["reply_accepted"]:
                display["strategy_note"] = dict(self.lane.reply)
                display["panel"]["adapt"] = "复盘建议  " + self.lane.reply["text"]
        ticket = self.lane.ticket() or {}
        from .human_channel import publish_review

        publish_review(self, D, ticket, human, stage)
        # Never keep actionable text from a prior scene on an incomplete frame.
        p = score_panel("review")
        if stage:
            p.update(
                title="复核当前局面",
                economy="等待本回合余额和等级",
                gear="核对当前装备与持有人",
                formation="等待确认己方阵型",
            )
        p.update(display.get("panel", {}))
        self.panel = p
        if not self.standings.away and not display.get("hold"):
            self.focus = display.get("reference") or {}
            if raw_state.get("guide_units"):
                from collections import Counter as TraitCounts
                from .engine import UNITS as guide_units

                self.focus = dict(
                    traits=dict(
                        TraitCounts(
                            t
                            for n in set(raw_state["guide_units"])
                            if n in guide_units
                            for t in guide_units[n]["traits"]
                        )
                    ),
                    carries=raw_state.get("guide_carries") or [],
                )
        atomic(D / "agenda.json", display)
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
            dual=False,
            mode="normal",
            planning=True,
            stage=stage or "",
            level=lv,
            gold=g,
            changed=time.time(),
            health=K.get("health") if stage else None,
            rank=K.get("rank"),
        )
        hp = K.get("health")
        if not display.get("hold"):
            annotate_panel(p, lineup)
        if macro:
            nxt = macro["next"]
            p["tempo"] = macro["label"] + " · " + macro["reason"]
            p["upcoming"] = (
                (nxt["stage"] + " " + nxt["goal"]) if nxt else "逐轮核对即时战力"
            )
        inventory_book = display.get("equipment")
        if inventory_book:
            inventory_book = dict(
                inventory_book,
                observed_icons=self.holders.seen,
                conflicts=discrepancies,
            )
            display["equipment"] = inventory_book
        if inventory_book and inventory_book["tray"] and not display.get("hold"):
            p["gear"] = (
                f"栏{inventory_book['tray']['total']} 场{inventory_book['field']['total']} 席{inventory_book['bench']['total']} · "
                + p.get("gear", "")
            )
        if discrepancies:
            p["gear"] = "仅复核持装冲突位 " + "、".join(discrepancies)
        if (
            stage
            and own
            and phase == "prepare"
            and hp is not None
            and 0 < hp <= 20
            and g is not None
            and g >= 10
        ):
            p["economy"] = f"剩{hp}血 {g}金  先看主力升星和可合装备"
        if gear_note and own:
            p["gear"] = gear_note
        if cell_signal and cell_signal["supported"]:
            p["gear"] = cell_signal["pos"] + " 出现新图标，待核实际持有人"
        if execution and not display.get("hold"):
            if execution.get("market_recheck"):
                p["headline"] = "交易待核，复读商店和余额"
            elif execution.get("pending"):
                waits = {
                    "buy": "买牌",
                    "sell": "卖牌",
                    "roll": "刷新",
                    "move": "换位",
                    "level": "升级",
                    "loot": "拾取",
                    "equip": "配装",
                    "reforge": "重铸",
                    "refresh": "刷新强化",
                    "choose": "选择",
                    "carousel": "选秀",
                    "scout": "侦察",
                }
                labels = [waits.get(q["kind"], "操作") for q in execution["pending"]]
                p["headline"] = (
                    ("模拟 · " if execution["simulated"] else "")
                    + "、".join(labels)
                    + "待确认，继续观察"
                )
        if (display.get("endgame") or {}).get("active"):
            p["economy"] = display["endgame"]["summary"]
        seat_hint = reserve_hint(raw_state)
        if seat_hint and not display.get("hold"):
            p["formation"] = seat_hint
        if equip_status and equip_status.get("input_hold"):
            p["headline"] = equip_status["note"]
        if bad_swap:
            p["headline"] = "位置无效，保留原阵型并复核"
        if display.get("error"):
            p["headline"] = "需复核  " + tidy(display["error"])
        if self.standard is not None:
            self.standard.panel(raw_state, p)
        from .panel_state import describe, checklist, job_text

        p["checklist"] = checklist(raw_state, p, lineup)
        p["assistant"] = describe(raw_state, p, display, lineup, self.standard)
        p["layout"] = getattr(self.standard, "panel_style", "A")
        guide = lineup.get("guide") or {}
        core = (guide.get("level_plan") or {}).get("core") or []
        if len(core) == 3 and all(
            (guide.get("items") or {}).get(n) for n in (core[0], core[2])
        ):
            focus = (core[0], core[2])
            goals = raw_state.get("item_goals") or {}
            p["assistant"]["items"] = "   /   ".join(
                n + " " + "、".join((goals.get(n) or guide["items"][n])[:2])
                for n in focus
            )
        p["single"] = True
        p["phase"] = phase
        p["blue"] = len(coords) if coords else 0
        p["can_message"] = bool(getattr(self, "mailbox", None))
        if human:
            latest = human[-1]
            p["coach"] = dict(
                id=latest["id"],
                topic=latest["topic"],
                reply=latest.get("reply"),
                count=sum(not n.get("reply") for n in human),
            )
        if self.standard is not None:
            chain = getattr(getattr(self.standard, "strategy", None), "chain", None)
            pending = getattr(self.standard, "pending", None)
            if chain and pending and self.standard.strategy.state == "active":
                p["ahead"] = chain.depth or int(bool(chain.market))
                nxt = next((v[0] for v in chain.steps.values()), None) or (
                    chain.market[1].get("job") if chain.market else None
                )
                if nxt:
                    p["assistant"]["next_action"] = job_text(
                        nxt, raw_state.get("roster") or {}
                    )
            if getattr(self.standard, "input_suspended", False):
                p["assistant"].update(
                    owner="输入保护",
                    action="等待返回游戏",
                    status="视觉仍在读取，暂停新的键鼠操作",
                    waiting=True,
                )
        atomic(D / "commentary.json", p)
        atomic(D / "observed.json", K)
        groups = [j["name"] for j in display.get("shop", [])]
        choice = display.get("choice") or {}
        identity_stable = bool(
            reliable
            and phase == "prepare"
            and K.get("own_board") is True
            and not any(
                (
                    bad_swap,
                    act,
                    change.get("pending_merge"),
                    change.get("needs_recheck"),
                    raw.get("off"),
                )
            )
        )
        cells = set(raw.get("loc") or {}) - (
            set(raw_state.get("dummy_cells") or ()) - set(K["roster"])
        )
        identity_check = roster_review(
            K["roster"],
            cells,
            previous=self.last_cells or set(),
            stable=identity_stable,
            conflicts=set(change.get("uncertain") or ()) | set(discrepancies),
        )
        self.last_cells = cells if identity_stable else None
        brief = dict(
            identity_check=identity_check,
            stage=stage,
            lv=lv,
            xp=xp,
            xp_needed=K.get("xp_needed"),
            health_filled=health_filled,
            g=g,
            shop=shop if known else [],
            recovered=recovered,
            gear=items,
            blue=coords[:5],
            selling=selling,
            tip=bool(gear_note and gear_note.startswith("源装备")),
            gear_note=gear_note,
            bench_clear_slots=raw_state.get("bench_clear_slots"),
            seat_hint=seat_hint,
            equip_feedback=equip_status,
            fast=fast,
            lookahead=display.get("lookahead"),
            batch=display.get("batch"),
            execution=execution,
            cell_signal=cell_signal,
            workers=display.get("ready", []),
            worker_errors=display.get("errors") or None,
            endgame=display.get("endgame"),
            lineup={
                k: v
                for k, v in (display.get("lineup") or {}).items()
                if k not in ("macro", "guide", "popular")
            },
            commander=raw_state.get("commander"),
            strategy_revision=macro["revision"] if macro else None,
            health_source=self.health2400.source,
            raw_phase=raw_phase,
            phase_source=self.bridge.source,
            channels=raw_state.get("ops"),
            input_pending=self.standard.pending["job"]["kind"]
            if self.standard and self.standard.pending
            else None,
            pickup_state=self.standard.avatar.state
            if self.standard is not None
            else None,
            tray_change=receipt,
            invalid_swap=bad_swap,
            seconds_left=left,
            countdown_raw=countdown,
            population_cue=population,
            menu=menu,
            watch=groups,
            choice=[choice.get("action"), choice.get("slot")] if choice else [],
            next=tidy(display.get("queue", [{}])[0].get("reason", ""))
            if display.get("queue")
            else "",
            error=display.get("error"),
            hold=display.get("hold"),
            forecast_only=not bool(
                display.get("owner") or (self.standard and self.standard.pending)
            ),
            event=display.get("event"),
            request_review=display.get("ask"),
            health=K.get("health") if stage else None,
            rank=K.get("rank"),
            timings=dict(
                gap_ms=observed_gap,
                strategy_turnaround_ms=display.get("strategy_note", {}).get(
                    "elapsed_ms"
                ),
                reply_accepted=display.get("reply_accepted"),
                vision_ms=round((read_end - stamp) * 1000, 3),
                **display.get("timing", {}),
            ),
            step_ms=raw_state["step_ms"],
            failed_gear=memory["failed_gear"] or None,
            phase=phase,
        )
        ms = round((time.perf_counter() - stamp) * 1000)
        with (D / "events.jsonl").open("a", encoding="utf8") as stream:
            stream.write(
                json.dumps(
                    dict(
                        wall=time.time(),
                        token=req["token"],
                        action=act,
                        obs=brief,
                        decision_trace=dict(
                            parts=self.lane.flow.parts.copy(),
                            candidates={
                                k: display.get(k)
                                for k in (
                                    "position",
                                    "current_buys",
                                    "allocations",
                                    "independent_market",
                                    "sale",
                                    "choice",
                                    "endgame",
                                    "combat_shop",
                                    "top_items",
                                )
                            },
                            selected=getattr(self.standard, "hint", None),
                            control=self.standard.strategy.status()
                            if hasattr(self.standard, "strategy")
                            else None,
                            state_revision=getattr(
                                self.standard, "frame_state", {}
                            ).get("revision"),
                            changed=getattr(self.standard, "frame_state", {}).get(
                                "changed"
                            ),
                            receipt=getattr(self.standard, "last_receipt", None),
                            market_decision=getattr(
                                self.standard, "market_decision", None
                            ),
                            draft=getattr(self.standard, "draft_view", None),
                            loot=getattr(self.standard, "walk_job", None),
                            macro=raw_state.get("macro_control"),
                            guide=raw_state.get("route_id"),
                        )
                        if self.standard is not None
                        else None,
                        strategy_requested=display.get("ask", False),
                        adviser_pending=display.get("pending_review", False)
                        and not display.get("reply_accepted"),
                        timing=brief["timings"],
                        roster=K["roster"],
                        panel=p,
                        phase=phase,
                        queue=display.get("queue", []),
                        owner=display.get("owner"),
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
        return {
            k: v
            for k, v in brief.items()
            if v is not None and v != [] and v != "" and v is not False
        }


def reserve_hint(state):
    """Surface a shortage before a drop, without guessing who to sell."""
    if state.get("phase") != "prepare" or state.get("own_board") is False:
        return None
    free = state.get("bench_clear_slots")
    if type(free) is not int or not 0 <= free <= 1:
        return None
    if free == 0:
        return "备战席疑满 · 先查可合星与闲牌，再搜牌"
    stage = str(state.get("stage", "")).split("-")
    if len(stage) == 2 and stage[1] in ("3", "6", "7"):
        return "只见一空位 · 先为选秀或掉落腾位"
    return "只见一空位 · 留给主力或直接合星"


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
    op.close()
    atomic(D / "notes_status.json", dict(closed=True))


if __name__ == "__main__":
    run()
