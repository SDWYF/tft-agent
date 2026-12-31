"""Versioned, declarative control for the ordinary-game selector. No device or model."""

from copy import deepcopy
import re
from time import perf_counter
from .engine import UNITS
from .route_windows import point


def _check(value, message):
    if not value:
        raise ValueError(message)


def _keys(obj, allowed):
    _check(
        isinstance(obj, dict) and not (obj.keys() - set(allowed.split())),
        "策略字段不受支持",
    )


def _number(n, bottom, top):
    _check(type(n) is int and bottom <= n <= top, f"数值应为 {bottom} 到 {top} 的整数")
    return n


def _names(names):
    _check(
        isinstance(names, list)
        and len(names) <= 32
        and all(isinstance(n, str) and n in UNITS for n in names)
        and len(names) == len(set(names)),
        "名单重复或有未知弈子",
    )
    return names


def validate(spec):
    """Only data can cross this boundary. No expressions, Python or arbitrary pointer actions."""
    _keys(
        spec, "version until_stage ttl_s route_id floor allow_level shop rules cancel"
    )
    plan = deepcopy(spec)
    _number(plan.get("version"), 1, 2**53 - 1)
    if "cancel" in plan:
        _check(plan["cancel"] is True and len(plan) == 2, "取消只能指定版本")
        return plan
    _check(
        isinstance(plan.get("until_stage"), str)
        and re.fullmatch("[1-9]-[1-7]", plan["until_stage"]),
        "缺少有效截止回合",
    )
    _number(plan.setdefault("ttl_s", 120), 1, 3600)
    _number(plan.setdefault("floor", 0), 0, 999)
    _check(type(plan.setdefault("allow_level", False)) is bool, "升级许可应为布尔值")
    if "route_id" in plan:
        from .route_guide import book

        _check(
            isinstance(plan["route_id"], str) and plan["route_id"] in book()[0],
            "未知阵容",
        )
    if "shop" in plan:
        shop = plan["shop"]
        _keys(shop, "must_buy optional_buy target_stars roll_level roll_limit")
        must = _names(shop.get("must_buy"))
        opt = _names(shop.setdefault("optional_buy", []))
        _check(not set(must).intersection(opt), "必买与可选名单重复")
        goals = shop.setdefault("target_stars", {})
        _check(
            isinstance(goals, dict) and set(goals) <= set(must + opt),
            "星级目标必须在名单内",
        )
        for n in must + opt:
            _number(goals.setdefault(n, 2 if n in must else 1), 1, 3)
        _number(shop.setdefault("roll_limit", 0), 0, 100)
        if shop["roll_limit"] or "roll_level" in shop:
            _check(bool(must), "刷新必须有搜索目标")
            _number(shop.get("roll_level"), 1, 10)
    rules = plan.setdefault("rules", [])
    _check(isinstance(rules, list) and len(rules) <= 24, "最多24条规则")
    for rule in rules:
        from .atomic_ops import to_command

        _keys(rule, "when steps")
        when = rule.setdefault("when", {})
        _keys(when, "phase stage level min_gold max_hp targets_met")
        if "phase" in when:
            _check(when["phase"] in ("prepare", "combat"), "阶段错误")
        if "stage" in when:
            _check(
                isinstance(when["stage"], str)
                and point(when["stage"])
                and point(when["stage"]) <= point(plan["until_stage"]),
                "回合错误",
            )
        for k, lo, hi in [("level", 1, 10), ("min_gold", 0, 999), ("max_hp", 1, 100)]:
            if k in when:
                _number(when[k], lo, hi)
        if "targets_met" in when:
            _check(
                bool(plan.get("shop", {}).get("must_buy"))
                and type(when["targets_met"]) is bool,
                "必须提供星级目标",
            )
        steps = rule.get("steps")
        _check(
            isinstance(steps, list) and 1 <= len(steps) <= 32, "每条规则需要1至32个动作"
        )
        for i, step in enumerate(steps):
            if (
                isinstance(step, dict)
                and step.get("kind") == "move"
                and step.get("src") == "@buy"
            ):
                _check(
                    i > 0
                    and steps[i - 1]["kind"] == "buy"
                    and step.get("name") == steps[i - 1]["name"],
                    "@buy 仅可衔接同名购买",
                )
                from .engine import CELLS

                _check(step.get("dst") in CELLS, "@buy 仅用于上场")
                # Validate the shape. The real source must come from the receipt.
                to_command(dict(step, src="b1"))
            else:
                to_command(step)
            if step["kind"] == "level":
                _check(plan["allow_level"], "策略禁止升级")
            if step["kind"] == "buy" and "shop" in plan:
                _check(
                    step["name"] in plan["shop"]["target_stars"],
                    "买入目标不在策略名单内",
                )
    return plan


def project(s, info):
    """Give tactical advisers the same targets and budget as the final arbiter."""
    active = s.get("active_strategy")
    if not active:
        return
    shop = active.get("shop")
    control = dict(s.get("macro_control") or s.get("market_limits") or {})
    control["floor"] = active["floor"]
    if not active["allow_level"] and s.get("level"):
        control.update(ceiling=s["level"], surplus_xp=False)
    if shop is not None:
        chase = [n for n, v in shop["target_stars"].items() if v == 3]
        control.update(
            stop_chase=not chase,
            chase_names=chase,
            focus=next(iter(chase), None),
            paid=bool(shop["roll_limit"]),
        )
        if shop.get("roll_level"):
            control["profile"] = shop["roll_level"]
        s["guide_chase"] = chase
        # Shopping goals do not erase the field roles of completed carries.
        s["lineup_focus"] = list(
            dict.fromkeys([*shop["must_buy"], *(s.get("lineup_focus") or ())])
        )
        info["focus"] = s["lineup_focus"]
        s["plan"] = dict(
            s.get("plan") or {},
            core=s["lineup_focus"],
            reroll=bool(chase),
            target_level=shop.get("roll_level") or s.get("level"),
        )
    if s.get("macro_control"):
        s["macro_control"] = control
    else:
        s["market_limits"] = control
    info["strategy_version"] = active["version"]
    if info.get("macro"):
        info["macro"] = dict(
            info["macro"], control=control, strategy_version=active["version"]
        )


class RollingStrategy:
    """Only the observation thread changes this cursor. Actual receipts advance ordered steps."""

    def __init__(self):
        self.version = 0
        self.plan = None
        self.deadline = 0
        self.rolls = 0
        self.cursors = []
        self.done = {}
        self.started = {}
        self.seats = {}
        self.state = "legacy"
        self.note = ""
        self.rejection = ""
        self.blocked = []
        self.preview = None
        from .forecast_chain import Chain

        self.chain = Chain()
        self.awaiting = {}

    def install(self, spec, age=0):
        try:
            plan = validate(spec)
            _check(plan["version"] > self.version, "旧版本或重复策略")
            if not plan.get("cancel"):
                _check(age < plan["ttl_s"], "已过期的策略")
        except (ValueError, TypeError, KeyError) as exc:
            self.rejection = str(exc)
            return False
        self.__init__()
        self.version = plan["version"]
        if not plan.get("cancel"):
            self.plan = plan
            self.deadline = perf_counter() + plan["ttl_s"] - max(0, age)
            self.cursors = [0] * len(plan["rules"])
            self.state = "active"
        return True

    def bind(self, s):
        s.pop("active_strategy", None)
        if (
            not self.plan
            or s.get("mode") != "normal"
            or not s.get("normal_coordination")
        ):
            return
        stage = point(s.get("stage"))
        if (
            self.state == "expired"
            or perf_counter() >= self.deadline
            or (stage and stage > point(self.plan["until_stage"]))
            or s.get("phase") == "result"
            or s.get("health") == 0
        ):
            self.state = "expired"
            self.note = "策略到期，等待新版或解除"
            return
        if not stage:
            self.state = "suspended"
            self.note = "回合待确认"
            return
        self.state = "active"
        s["active_strategy"] = dict(self.plan, rolls_used=self.rolls)
        if self.plan.get("route_id"):
            s["confirmed_route"] = self.plan["route_id"]
        for i, start in self.started.items():
            if start != s["stage"] and i not in self.done:
                self.done[i] = "换回合取消后续步骤"

    def status(self):
        current = self.plan if self.state == "active" else None
        return dict(
            version=self.version,
            state=self.state,
            rolls=self.rolls,
            limits=(
                {
                    k: current[k]
                    for k in ("floor", "allow_level", "until_stage", "route_id", "shop")
                    if k in current
                }
                if current
                else {}
            ),
            steps=list(self.cursors),
            finished=dict(self.done),
            note=self.note,
            rejected=self.rejection,
            blocked=list(self.blocked[:6]),
            preview=self.preview,
            chain=self.chain.status(),
        )

    def propose(self, s, market, compile_order):
        if self.state != "active" or not self.plan:
            return
        from .atomic_ops import to_command

        for i, rule in enumerate(self.plan["rules"]):
            if i in self.done:
                continue
            w = rule["when"]
            if any(k in w and w[k] != s.get(k) for k in ("stage", "phase")):
                continue
            if i not in self.started and (
                ("level" in w and w["level"] != s.get("level"))
                or ("min_gold" in w and (s.get("gold") or 0) < w["min_gold"])
                or ("max_hp" in w and (s.get("health") or 999) > w["max_hp"])
                or (
                    "targets_met" in w and market.get("targets_met") != w["targets_met"]
                )
            ):
                continue
            step = rule["steps"][self.cursors[i]]
            if step.get("src") == "@buy":
                seat = self.seats.get(i)
                if (
                    not seat
                    or (s["roster"].get(seat) or {}).get("name") != step["name"]
                ):
                    self.done[i] = "落位已改变，停止本分支"
                    continue
                step = dict(step, src=seat)
            if self.chain.changed_holder(s, i, self.cursors[i]):
                self.done[i] = "装备目标已变化，取消本分支"
                continue
            job = self.chain.take(s, i, self.cursors[i], step) or compile_order(
                to_command(step), s
            )
            if not job:
                continue
            if job["kind"] == "roll":
                job["planned"] = True
            if job["kind"] == "buy":
                job["follow_purchase"] = True
            if job["kind"] == "move" and not job.get("name"):
                job["name"] = (s.get("roster", {}).get(job["src"]) or {}).get("name")
            yield dict(job, rule_index=i, rule_step=self.cursors[i]), "strategy"

    def sent(self, pending):
        pending["strategy_version"] = self.version
        if self.state != "active":
            return
        j = pending["job"]
        if j["kind"] == "roll":
            self.rolls += 1
        if pending["origin"] == "strategy":
            self.started[j["rule_index"]] = pending["base"]["stage"]

    def late_arrival(self, events, frame):
        from .engine import BENCH

        for event in events:
            wait = self.awaiting.pop(event.get("device_ticket"), None)
            if not wait:
                continue
            i, cursor, stage, name = wait
            pos = event.get("dst")
            hero = frame["roster"].get(pos) or {}
            if (
                event["status"] == "confirmed"
                and self.state == "active"
                and self.done.get(i) == "已付款待定位"
                and stage == frame["stage"]
                and pos in BENCH
                and hero.get("name") == name
                and hero.get("stars") == 1
                and hero.get("confirmed", True)
            ):
                self.seats[i] = pos
                self.cursors[i] = cursor
                del self.done[i]

    def settle(self, pending, status, reason):
        if (
            pending.get("strategy_version") != self.version
            or pending.get("origin") != "strategy"
        ):
            return
        j = pending["job"]
        i = j["rule_index"]
        if status == "confirmed" and reason == "paid_only":
            cursor = self.cursors[i] + 1
            steps = self.plan["rules"][i]["steps"]
            if cursor < len(steps) and steps[cursor].get("src") == "@buy":
                self.awaiting[pending["id"]] = (
                    i,
                    cursor,
                    pending["base"]["stage"],
                    j["name"],
                )
            if (
                cursor < len(steps)
                and steps[cursor]["kind"] in ("roll", "level")
                and (i, cursor) in self.chain.steps
            ):
                self.cursors[i] = cursor
                return
        if status != "confirmed" or reason == "paid_only":
            self.done[i] = (
                "已付款待定位" if reason == "paid_only" else "回执异常，停止本分支"
            )
        else:
            self.cursors[i] += 1
            steps = self.plan["rules"][i]["steps"]
            if self.cursors[i] >= len(steps):
                self.done[i] = "完成"
            elif steps[self.cursors[i]].get("src") == "@buy":
                if reason in ("arrival", "new_seat") and pending.get("verified_seat"):
                    self.seats[i] = pending["verified_seat"]
                else:
                    self.done[i] = "发生合星或买入落位不唯一"


def contract_trade(s, table, result, hard, allowed, space):
    """One shop policy. At most one action; a completed goal cannot trigger another D."""
    plan = s["active_strategy"]
    policy = plan["shop"]
    owned = s.get("paid_reserve") or {}
    must = policy["must_buy"]
    optional = policy["optional_buy"]
    result["watch"] = [n for n in must if table[n]["priority"]]
    result["conditional"] = [n for n in optional if table[n]["priority"]]
    need = result["watch"]
    result["targets_met"] = bool(
        must
        and not need
        and not any(owned.get(n) for n in must)
        and all(
            any(
                p["name"] == n
                and p["stars"] >= policy["target_stars"][n]
                and p.get("confirmed", True)
                for p in s["roster"].values()
            )
            for n in must
        )
    )
    ops = s.get("ops") or {}
    prep = s["phase"] == "prepare"
    hard = max(plan["floor"], hard)

    def stop(msg):
        result["block"] = msg
        return result

    shop = s["shop"]
    unknown = any(n not in UNITS and n != "-" for n in shop)
    buy = None
    remaining = max((UNITS[n]["cost"] for n in need), default=0)
    for name in need + result["conditional"]:
        if name not in shop:
            continue
        idx = shop.index(name) + 1
        cost = table[name]["cost"]
        merge = table[name]["owned"] % 3 == 2 and not owned.get(name)
        if name in must:
            result["protected"].append(idx)
        if owned.get(name) or not (
            space or (prep and merge and s.get("roster_verified"))
        ):
            result["skips"].append([name, "待落位或空间不足"])
        elif s["gold"] - cost < hard + (remaining if name in optional else 0):
            result["skips"].append([name, "保留金及核心购入金不足"])
        elif (
            (not unknown or (name in must and space >= 2 and prep))
            and ops.get("buy")
            and "buy" in allowed
        ):
            if buy is None:
                buy = dict(
                    kind="buy",
                    name=name,
                    slot=idx,
                    cost=cost,
                    merge=merge,
                    follow_purchase=True,
                    reason="按主控目标补牌",
                )
            if idx not in result["protected"]:
                result["protected"].append(idx)
    if buy:
        result["job"] = buy
        return result
    if result["protected"]:
        return stop("目标在店，等空位、资金或成交回执")
    if unknown:
        return stop("当前商店未读齐")
    if not need:
        return stop("目标满足或已付待核，停止搜牌")
    if plan["rolls_used"] >= policy["roll_limit"]:
        return stop("本版刷新额度已用完")
    if policy.get("roll_level") != s["level"]:
        return stop("不在指定搜牌等级")
    if (
        (s.get("seconds_left") or 0) <= 4
        or "roll" not in allowed
        or not (
            (prep and ops.get("buy")) or (s["phase"] == "combat" and ops.get("roll"))
        )
    ):
        return stop("等待刷新窗口")
    if not space and not (
        prep
        and s.get("roster_verified")
        and any(table[n]["owned"] % 3 == 2 for n in need)
    ):
        return stop("无空位，优先腾格")
    free = bool(s.get("verified_free"))
    cost = 0 if free else 2
    if s["gold"] - cost < hard + remaining:
        return stop("保留主控底线及核心购入金")
    result["job"] = dict(
        kind="roll",
        planned=True,
        cost=cost,
        free=free,
        screen_free=free,
        targets=need,
        reason="主控预排搜牌",
    )
    return result


def authorize(runtime, s, market, job, origin, enabled):
    """Final cross-module decision. The device still verifies the physical target."""
    kind = job["kind"]
    if not runtime.plan:
        return
    if runtime.state != "active" or not s.get("active_strategy"):
        return (
            "策略过期或暂不可用" if kind in ("buy", "roll", "level", "sell") else None
        )
    plan = runtime.plan
    shop = plan.get("shop")
    if origin == "strategy" and kind not in enabled:
        return "动作未授权"
    if kind == "level" and not plan["allow_level"]:
        return "主控要求留级"
    if kind in ("level", "buy", "roll"):
        if type(s.get("gold")) is not int:
            return "金币未知"
        if kind == "buy":
            cost = UNITS[job["name"]]["cost"]
        elif kind == "level":
            cost = job["xp_clicks"] * 4
        else:
            cost = 0 if s.get("verified_free") else 2
        hard = max(
            plan["floor"],
            s.get("reserve") or 0,
            (s.get("macro_control") or s.get("market_limits") or {}).get("invest_floor")
            or 0,
        )
        if s["gold"] - cost < hard:
            return "预算不足"
    if shop is not None:
        if kind in ("buy", "roll"):
            target = market.get("job") or {}
            if target.get("kind") != kind or (
                kind == "buy"
                and (target["slot"] != job["slot"] or target["name"] != job["name"])
            ):
                return "与本帧商店裁决不符"
        if kind == "sell" and (
            job.get("name") in shop["must_buy"]
            or (
                origin not in ("directive", "strategy")
                and job.get("name") in (s.get("guide_keep") or ())
            )
        ):
            return "保护追牌目标"
        if kind == "level" and market.get("protected"):
            return "先买本店目标"
        if (
            kind == "level"
            and origin != "strategy"
            and shop["must_buy"]
            and not market.get("targets_met")
        ):
            return "先满足主控追牌目标"
