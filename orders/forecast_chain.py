"""Ahead-of-time compilation only. No input, scheduling thread or synthetic receipts."""

from copy import deepcopy
from . import atomic_ops
from .engine import BENCH, POS, UNITS
from .forecast_ledger import _changes
from .market_lane import resolve, stamp


def _guards(s, view, enabled):
    plan = s.get("active_strategy") or {}
    policy = plan.get("shop")
    if (
        not policy
        or s.get("phase") != "prepare"
        or not s.get("own_board")
        or not s.get("geometry_verified")
        or not s.get("roster_verified")
        or not s.get("health")
        or s.get("paid_reserve")
        or s.get("scout_rank") is not None
        or view.get("hold")
        or view.get("error")
    ):
        return
    if any(
        s.get(k)
        for k in (
            "stale",
            "user_takeover",
            "paused",
            "locked",
            "dragging",
            "choice",
            "menu",
            "stop_requested",
            "conflicts",
            "uncertain",
            "pending_merge",
        )
    ):
        return
    if any(
        p.get("name") not in UNITS
        or p.get("stars") not in (1, 2, 3)
        or not p.get("confirmed", True)
        for p in s["roster"].values()
    ):
        return
    limits = s.get("macro_control") or s.get("market_limits") or {}
    return (
        stamp(s),
        plan["version"],
        plan["floor"],
        plan["rolls_used"],
        s.get("reserve"),
        limits.get("invest_floor"),
        s.get("bench_clear_slots"),
        bool((s.get("ops") or {}).get("buy")),
        bool(s.get("verified_free")),
        (s.get("seconds_left") or 0) > 4,
        frozenset(enabled),
        frozenset(r["name"] for r in s.get("unlock_windows") or () if r["expired"]),
    )


def _advance(frame, step, floor, new_id):
    """Advance a detached hypothesis. It is never passed into an input adapter."""
    raw = atomic_ops.to_command(step)
    job = atomic_ops.compile_command(raw, frame)
    if not job:
        raise ValueError("动作已不可用")
    preview = atomic_ops.preview(step, frame, floor=floor)
    effect = preview["effect"]
    delta = _changes(frame, step, effect, new_id)
    for key, value in delta.items():
        if key not in POS:
            frame[key] = value
        elif value is None:
            frame["roster"].pop(key, None)
        else:
            frame["roster"][key] = dict(value, confirmed=True)
    return job, effect


def _count_space(f, prior):
    count = f.get("bench_clear_slots")
    now = set(f["roster"]) & set(BENCH)
    if type(count) is int:
        f["bench_clear_slots"] = max(
            0, min(9 - len(now), count + len(prior) - len(now))
        )
    if f.get("free_seats") is not None:
        f["free_seats"] = sorted((set(f["free_seats"]) | prior) - now)
    return now


def _dependency(s, job):
    k = job["kind"]
    if k == "buy":
        return (tuple(s.get("shop") or ()), s.get("gold"))
    if k == "roll":
        return (tuple(s.get("shop") or ()), s.get("gold"), s.get("verified_free"))
    if k == "level":
        return (s.get("level"), s.get("xp"), s.get("xp_needed"), s.get("gold"))

    def cell(key):
        u = (s.get("roster") or {}).get(job.get(key)) or {}
        return (
            u.get("name"),
            u.get("stars"),
            tuple(u["gear"]) if isinstance(u.get("gear"), list) else None,
        )

    if k == "equip":
        return (cell("pos"), tuple(sorted(s.get("items") or [], key=str)))
    return cell("src"), cell("dst")


class Chain:
    """At most one branch of the current version. A new receipt replaces its suffix."""

    def __init__(self):
        self.market = None
        self.steps = {}
        self.hits = 0
        self.depth = 0
        self.skips = 0
        self.version = None
        self.anchor = None
        self.last_build = None
        self.last_trade_check = None

    def status(self):
        return dict(
            depth=self.depth,
            hits=self.hits,
            skips=self.skips,
            last_build=self.last_build,
            last_trade_check=self.last_trade_check,
            prepared=[x[0]["kind"] for x in self.steps.values()],
            shop=(self.market[1]["job"] or {}).get("kind") if self.market else None,
        )

    def build(self, ledger, pending, runtime, enabled):
        self.market = None
        self.steps = {}
        self.depth = 0
        self.version = runtime.version
        self.last_trade_check = None
        self.last_build = "策略未激活"
        if runtime.state != "active":
            return
        f = ledger.bus.latest()
        if not f or not f["own_board"] or f["phase"] not in ("prepare", "combat"):
            self.last_build = "视角或阶段待核"
            return
        projected = ledger.snapshot()
        entries = projected["pending"]
        if len(entries) != 1 or entries[0].get("device_ticket") != pending["id"]:
            self.last_build = "没有唯一对应的预测票据"
            return
        entry = entries[0]
        if entry["kind"] == "roll":
            self.last_build = "等待刷新后的真实商店"
            return
        before = set(f["roster"]) & set(BENCH)
        f.update(projected["expected"])
        for unit in f["roster"].values():
            # Only the single simulated acquisition can be treated as available
            # in this private copy. Never promote another uncertain observation.
            if entry["kind"] == "buy" and unit.get("unit_id") == entry["effect"].get(
                "unit_id"
            ):
                unit["confirmed"] = True
        base = pending["base"]
        for k in (
            "active_strategy",
            "macro_control",
            "market_limits",
            "reserve",
            "ops",
            "unlock_windows",
            "normal_coordination",
        ):
            f[k] = base.get(k)
        self.anchor = (f["stage"], f["phase"])
        before = _count_space(f, before)
        plan = f.get("active_strategy")
        if not plan or plan.get("version") != runtime.version:
            self.last_build = "策略版本变化"
            return
        floor = max(plan["floor"], f.get("reserve") or 0)
        # Normal shop decisions and explicit rules share one projected wallet.
        guard = _guards(f, {}, enabled)
        self.last_build = "非购买操作"
        if entry["kind"] == "buy":
            self.last_build = (
                "非备战阶段" if f.get("phase") != "prepare"
                else "名单待核" if not f.get("roster_verified")
                else "商店预测条件不全"
            )
        if guard and entry["kind"] == "buy" and type(f.get("gold")) is int:
            decision = resolve(f, {}, [], floor, enabled)
            self.last_build = decision.get("block") or "没有后续交易"
            if decision.get("job"):
                self.market = (guard, decision)
                self.last_build = "已预排交易"
        if pending.get("origin") != "strategy":
            return
        j = pending["job"]
        i = j["rule_index"]
        start = j["rule_step"] + 1
        last = entry["effect"]
        for ix, action in enumerate(
            runtime.plan["rules"][i]["steps"][start : start + 12], start
        ):
            step = action
            if step.get("src") == "@buy":
                if last.get("stars") != 1 or last.get("dst") not in BENCH:
                    break
                step = dict(step, src=last["dst"])
            try:
                dependency = _dependency(f, step)
                job, last = _advance(f, step, floor, lambda: f"projected:{ix}")
            except ValueError:
                break
            before = _count_space(f, before)
            self.steps[(i, ix)] = (job, dependency)
            self.depth += 1
            if step["kind"] == "roll" or f["gold"] is None:
                break

    def independent(self, pending):
        job = pending["job"]
        if pending.get("origin") == "strategy":
            row = self.steps.get((job["rule_index"], job["rule_step"] + 1))
            return bool(row and row[0]["kind"] in ("roll", "level"))
        return bool(self.market and self.market[1]["job"]["kind"] == "roll")

    def trade(self, s, view, enabled):
        if not self.market:
            return
        current = _guards(s, view, enabled)
        if self.market[0] == current:
            self.hits += 1
            self.last_trade_check = "已复用"
            return deepcopy(self.market[1])
        if current is None:
            self.last_trade_check = "现场条件不全"
        else:
            fields = ("局面", "策略版本", "留金", "已刷新次数", "预留",
                      "投资底线", "空位", "购买权限", "免费刷新", "剩余时间",
                      "动作权限", "解锁窗口")
            self.last_trade_check = "变化：" + "、".join(
                key for key, prior, now in zip(fields, self.market[0], current)
                if prior != now
            )

    def changed_holder(self, s, i, ix):
        row = self.steps.get((i, ix))
        if not row:
            return False
        job, dep = row
        if job["kind"] != "equip":
            return False
        # A compiled recipe may not be silently retargeted to a replacement.
        return _dependency(s, job)[0] != dep[0]

    def take(self, s, i, ix, step):
        row = self.steps.get((i, ix))
        if not row:
            return
        job, dep = row
        if (
            self.anchor != (s.get("stage"), s.get("phase"))
            or (s.get("active_strategy") or {}).get("version") != self.version
            or job.get("src") != step.get("src")
            or _dependency(s, job) != dep
        ):
            self.skips += 1
            return
        self.hits += 1
        return job.copy()
