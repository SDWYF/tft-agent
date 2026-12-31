"""Concurrent, read-only round planner. This module never sends game input."""

from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
from time import perf_counter, perf_counter_ns
from copy import deepcopy
import json
from .econ_comp import plan
from .loot_ahead import LootAhead
from .tempo import blocked_reason


def canonical(state):
    if state.get("mode") not in {"normal", "trial"}:
        raise ValueError("必须显式区分普通和试炼")
    stable = (
        "set",
        "patch",
        "route_id",
        "rivals",
        "recent_loss",
        "loss_age_ms",
        "at_risk_of_repeat_loss",
        "mode",
        "rank",
        "augments",
        "item_age_rounds",
        "lineup_focus",
        "rejected_slots",
        "seconds_left_group",
        "observed_power",
        "contested",
        "geometry_verified",
        "xp_gain",
        "xp_cost",
        "natural_xp",
        "protected",
        "stage",
        "level",
        "health",
        "roster",
        "items",
        "plan",
        "macro_control",
        "streak",
        "pressure",
        "free_rolls",
        "xp",
        "xp_needed",
        "active_augments",
        "unlocked",
        "remaining_rounds",
        "expected_fight_seconds",
        "locked",
        "reserve",
        "reroll_cost",
        "emblems",
        "blocked_cells",
        "protect",
        "reforge_outcomes",
        "reforge_outcomes_verified",
        "own_board",
        "fight_seconds",
        "pending_merge",
        "pending_changes",
        "dragging",
        "selected",
        "paused",
        "stop_requested",
    )
    return json.dumps(
        {k: state[k] for k in stable if k in state}, sort_keys=True, ensure_ascii=False
    )


def short(text, n=24):
    text = str(text or "")
    return text if len(text) <= n else text[: n - 1] + "…"


def panel_for(s, r):
    book = r.get("book", {})
    econ = book.get("economy", {})
    paths = book.get("routes") or []
    names = [p["name"] for p in paths if p.get("name")]
    choice = r.get("choice") or {}
    loot = r.get("loot") or {}
    shop = r.get("shop") or []
    activity = s.get("activity")
    if not activity:
        if choice:
            activity = choice.get("reason")
        elif shop:
            activity = " / ".join(f"第{p['slot']}格 {p['name']}" for p in shop[:2])
        elif s.get("phase") == "combat":
            activity = "战斗中预排下轮商店和装备"
        else:
            activity = econ.get("reason", "核对本轮信息")
    level = book.get("target_level")
    route = (
        "  ·  ".join(short(n, 10) for n in names[:2])
        if names and book.get("core")
        else "观察来牌，暂不定阵"
    )
    if level and book.get("chase"):
        label = str(level) + "级慢搜" if level >= s.get("level", 0) else "追星窗口已过"
    elif level and book.get("core"):
        label = "目标" + str(level) + "级"
    else:
        label = ""
    reserve = econ.get("reserve")
    prefix = f"留{reserve}金  " if reserve is not None else ""
    when = {
        "clear": "无待捡目标",
        "menu": "选择界面，暂缓移动",
        "transition": "等待确认备战",
        "combat": "战斗中，保留线索",
        "input_busy": "正在处理其他动作",
        "moving": "小小英雄移动中",
        "avatar_unknown": "需定位小小英雄",
        "await_motion": "等待移动反馈",
        "no_progress": "未检测到位移，改线",
        "stale": "画面已过期",
    }
    status = when.get(
        loot.get("reason"), "待核对落点" if loot.get("pending") else "待检查掉落"
    )
    return dict(
        mode=s["mode"],
        stage=s.get("stage", ""),
        gold=s.get("gold"),
        level=s.get("level"),
        kind=s.get("kind") or ("fight" if s.get("phase") == "combat" else "plan"),
        title=short(activity, 25),
        route=short((label + "  " if label else "") + route, 32),
        economy=short(prefix + (econ.get("reason") or book.get("summary", "")), 32),
        gear=short(r.get("gear_summary"), 32),
        headline=short(s.get("headline") or ("拾取  " + status), 34),
        planning=True,
    )


class RoundHub:
    """One instance per game. Refresh plan on board, patch of economy or round changes."""

    def __init__(self):
        self.pool = ThreadPoolExecutor(3, thread_name_prefix="preplan")
        self.key = None
        self.tasks = None
        self.loot = LootAhead()
        self.revision = 0
        self.used = set()
        self.market_key = None
        self.market = None
        self.last_ms = None
        self.previous_mode = None

    def close(self):
        self.pool.shutdown(wait=True, cancel_futures=True)

    def preload(self, s):
        from .choice_ahead import prepare

        key = (canonical(s), s.get("gold"))
        if self.key == key:
            return False
        old = self.tasks
        if old:
            for f in old:
                f.cancel()
        self.revision += 1
        self.key = key
        basis = deepcopy(s)
        basis["shop"] = ["-"] * 5
        basis.pop("offers", None)
        basis["phase"] = "combat"
        basis.setdefault("xp", None)
        if basis.get("active_augments"):
            basis["augments"] = basis["active_augments"]
        if basis.get("expected_fight_seconds") is not None:
            basis["fight_seconds"] = basis["expected_fight_seconds"]
        from .formation import plan as form

        self.tasks = (
            self.pool.submit(plan, deepcopy(basis)),
            self.pool.submit(prepare, deepcopy(basis)),
            self.pool.submit(form, deepcopy(basis)),
        )
        return True

    def evaluate(self, s, *, frame=None, now_ms=None, gate=None):
        from .choice_ahead import decide

        start = perf_counter()
        if s.get("mode") not in ("normal", "trial"):
            raise ValueError("模式未确认")
        now = now_ms if now_ms is not None else perf_counter_ns() / 1000000
        if s["mode"] != self.previous_mode:
            self.loot = LootAhead()
            self.used.clear()
            self.previous_mode = s["mode"]
            self.last_ms = None

        def hold(why):
            return dict(
                owner=None,
                read_only=True,
                shop=[],
                choice=None,
                queue=[],
                rev=self.revision,
                cache_hit=False,
                hold=why,
                latency_ms=round((perf_counter() - start) * 1000, 3),
                panel=dict(
                    mode=s["mode"],
                    planning=True,
                    dual=True,
                    title=why,
                    headline="等待新观测",
                    kind="wait",
                ),
            )

        if self.last_ms is not None and now <= self.last_ms:
            return hold("跳过重复或乱序帧")
        self.last_ms = now
        reason = blocked_reason(s, gate)
        if reason and (
            s.get("stale")
            or s.get("stop_requested")
            or s.get("paused")
            or (s.get("age_ms") or 0) > 360
            or s.get("health") == 0
            or s.get("phase") == "result"
            or (gate or {}).get("stop_requested")
            or (gate or {}).get("paused")
        ):
            if s.get("stop_requested") or (gate or {}).get("stop_requested"):
                self.loot = LootAhead()
            return hold(reason)
        s = dict(s)
        if s.get("rivals") or s.get("loss_age_ms") is not None:
            from .strategy_refs import context

            s = context(s)
        s.setdefault("xp", None)
        if s.get("active_augments"):
            s["augments"] = s["active_augments"]
        if s.get("expected_fight_seconds") is not None:
            s["fight_seconds"] = s["expected_fight_seconds"]
        if any(s.get(k) is None for k in ("level", "health", "stage", "gold")):
            result = hold("等待当前回合的可靠观测")
            # Unknown cash forbids spending, but must not discard independently
            # verified equipment information or misreport a zero-gold balance.
            if s.get("roster") and s.get("items") and not reason:
                from .choice_ahead import prepare

                partial = prepare(s)
                if partial.get("gear_ready"):
                    result.update(
                        gear_jobs=partial.get("jobs", []),
                        top_items=partial["top_items"],
                        gear_summary=partial["gear_summary"],
                    )
                    result["panel"]["gear"] = short(partial["gear_summary"], 32)
            return result
        new = self.preload(s)
        serial = self.revision
        snap = dict(s, round=s.get("stage"), choice=s.get("choice") or s.get("offers"))
        # A recorded normal layout never inherits trial coordinates by resolution.
        if s["mode"] == "normal" and not s.get("geometry_verified"):
            snap.update(waypoints=[], button=False)
            frame = None
        pickup = self.loot.observe(snap, now_ms=now, frame=frame, arbiter=gate)
        book, cache, formation = (f.result() for f in self.tasks)
        if serial != self.revision:
            raise RuntimeError("已被更新观测替代")
        book = dict(book, forecast=s.get("phase") in ("combat", "battle"))
        formation = dict(formation, forecast=book["forecast"])
        offers = s.get("offers")
        choice = None
        if offers:
            kind = s.get("offer_kind", "augment")
            flags = s.get("can_refresh")
            if kind == "augment":
                if (
                    isinstance(flags, (list, tuple))
                    and len(flags) == 3
                    and all(type(x) is bool for x in flags)
                ):
                    flags = [
                        v and (s.get("stage"), i) not in self.used
                        for i, v in enumerate(flags)
                    ]
            choice = decide(cache, offers, kind, flags)
        prep = s.get("phase") == "prepare"
        candidates = []
        if (
            prep
            and not offers
            and not s.get("choice")
            and type(s.get("gold")) is int
            and s.get("level")
            and s.get("stage")
            and not s.get("stale")
        ):
            # Use the actual five-card allocation to price duplicates, newly seen
            # unlocks, bench capacity and cash jointly before offering one action.
            if (
                len(s.get("shop", [])) == 5
                and not s.get("menu")
                and not s.get("dragging")
            ):
                key = (serial, tuple(s["shop"]))
                if key != self.market_key:
                    actual = plan(s)
                    from .formation import plan as form

                    # Only re-score when roster preferences change. Slot price
                    # and sale eligibility always use the visible shop.
                    def features(b):
                        relevant = {p["name"] for p in s["roster"].values()}
                        return (
                            set(b["core"]),
                            set(b["routes"][0]["core"]) if b["routes"] else set(),
                            {
                                n: b["policy"][n]["action"] == "buy"
                                for n in relevant
                                if n in b["policy"]
                            },
                        )

                    crowded = len(s["roster"]) >= s["level"] + 8 or bool(
                        s.get("blocked_cells")
                    )
                    if crowded or features(book) != features(actual):
                        actual_form = form(
                            dict(
                                s,
                                policy=actual["policy"],
                                routes=actual["routes"],
                                plan=dict(s.get("plan") or {}, core=actual["core"]),
                            )
                        )
                    else:
                        actual_form = formation
                    self.market = (actual, actual_form)
                    self.market_key = key
                book, formation = self.market
                candidates = [
                    row for row in book["shop"] if row["action"] in ("buy", "temporary")
                ]
                candidates.sort(
                    key=lambda row: (
                        row["action"] == "buy",
                        book["policy"][row["name"]]["priority"],
                    ),
                    reverse=True,
                )
        result = dict(
            book=book,
            formation=formation,
            gear_jobs=cache.get("jobs", []),
            augment_plan=cache.get("augment_plan") or {},
            gear_summary=cache["gear_summary"],
            top_items=cache["top_items"][:10],
            crafts=cache.get("crafts"),
            reforge=cache.get("reforge"),
            choice=choice,
            shop=candidates,
            loot=pickup,
            owner=None,
            item_policy=cache.get("item_policy"),
            transfer=cache.get("transfer"),
            read_only=True,
            rev=serial,
            cache_hit=not new,
        )
        result["panel"] = panel_for(s, result)
        from .briefing import combine

        if s.get("carousel"):
            from .carousel import plan as spin

            result["carousel"] = spin(
                dict(s, top_items=result["top_items"], policy=book["policy"])
            )
        combine(s, result, gate)
        if result.get("carousel"):
            result["panel"]["headline"] = result["carousel"]["reason"]
            if not result["owner"] and result["carousel"].get("input_request"):
                result["carousel"].update(
                    input_request=None, read_only=True, decision="wait", move=None
                )
                result["panel"]["headline"] = "等待空闲与当前选秀确认"
        for index, job in enumerate(result["queue"]):
            job["requires_recheck"] = True
            job["preview"] = index != 0
            job["revision"] = serial
        if reason and not result["queue"]:
            result["hold"] = reason
            result["panel"].update(title=reason, headline="本帧只作观察")
        if (
            result.get("loot", {}).get("input_request")
            and (result["owner"] or {}).get("owner") != "loot"
        ):
            self.loot.defer(now)
            result["loot"].update(
                input_request=None, read_only=True, decision="review", reason="deferred"
            )
        result = deepcopy(result)
        result["latency_ms"] = round((perf_counter() - start) * 1000, 3)
        return result

    def confirm_refresh(self, stage, slot):
        if slot not in (1, 2, 3):
            raise ValueError("强化格号无效")
        self.used.add((stage, slot - 1))
