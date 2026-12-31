"""Concurrent, read-only round planner. This module never sends game input."""

from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
from time import perf_counter, monotonic_ns
from copy import deepcopy
import json
from .econ_comp import plan
from .loot_ahead import LootAhead, arbitrate


def canonical(state):
    if state.get("mode") not in {"normal", "trial"}:
        raise ValueError("必须显式区分普通和试炼")
    stable = (
        "mode",
        "rank",
        "augments",
        "item_age_rounds",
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
    )
    return json.dumps(
        {k: state.get(k) for k in stable}, sort_keys=True, ensure_ascii=False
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
        if (
            any(s.get(k) is None for k in ("level", "health", "stage", "gold"))
            or s.get("stale")
            or s.get("age_ms", 0) > 360
            or s.get("stop_requested")
        ):
            return dict(
                owner=None,
                read_only=True,
                shop=[],
                choice=None,
                rev=self.revision,
                cache_hit=False,
                panel=dict(
                    mode=s["mode"],
                    planning=True,
                    title="等待当前回合的可靠观测",
                    kind="wait",
                ),
            )
        new = self.preload(s)
        serial = self.revision
        now = now_ms if now_ms is not None else monotonic_ns() // 1000000
        snap = dict(s, round=s.get("stage"), choice=s.get("choice") or s.get("offers"))
        # A recorded normal layout never inherits trial coordinates by resolution.
        if s["mode"] == "normal" and not s.get("geometry_verified"):
            snap.update(waypoints=[], button=False)
            frame = None
        pickup = self.loot.observe(snap, now_ms=now, frame=frame, arbiter=gate)
        book, cache, formation = (f.result() for f in self.tasks)
        if serial != self.revision:
            raise RuntimeError("已被更新观测替代")
        econ = book.get("economy") or {}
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
                book = plan(s)
                econ = book["economy"]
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
        active = (
            not s.get("stale")
            and prep
            and not s.get("stop_requested")
            and s.get("health") != 0
            and s.get("level")
            and s.get("stage")
            and type(s.get("gold")) is int
        )
        owner = None
        if active and not s.get("dragging") and not (s.get("menu") and not offers):
            options = []
            if choice and choice.get("action") in ("choose", "refresh"):
                options.append(dict(owner="choice", priority=100))
            if not offers and not s.get("choice"):
                if pickup.get("input_request"):
                    options.append(dict(pickup["input_request"], priority=75))
                if candidates:
                    options.append(
                        dict(owner="shop", slot=candidates[0]["slot"], priority=60)
                    )
                if econ.get("level_now") and not any(
                    x not in ("-",) and x not in book["policy"]
                    for x in s.get("shop", [])
                ):
                    options.append(dict(owner="level", priority=55))
            owner = arbitrate(options, gate)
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
            owner=owner,
            read_only=True,
            rev=serial,
            cache_hit=not new,
        )
        result["panel"] = panel_for(s, result)
        from .briefing import combine

        combine(s, result)
        if s.get("carousel"):
            from .carousel import plan as spin

            result["carousel"] = spin(
                dict(s, top_items=result["top_items"], policy=book["policy"])
            )
            result["owner"] = (
                None
                if gate and gate.get("busy")
                else result["carousel"].get("input_request")
            )
            result["queue"] = []
            result["panel"]["headline"] = result["carousel"].get("reason")
        result["latency_ms"] = round((perf_counter() - start) * 1000, 3)
        return result

    def confirm_refresh(self, stage, slot):
        if slot not in (1, 2, 3):
            raise ValueError("强化格号无效")
        self.used.add((stage, slot - 1))
