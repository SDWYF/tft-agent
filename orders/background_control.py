"""One asynchronous model, one observer-owned commit point, no device on the model thread."""

from collections import Counter
from queue import Queue, Empty
from threading import Thread
from time import monotonic, time, perf_counter
from .engine import UNITS
from .local_brain import checked
from .route_windows import point
from .rolling_strategy import validate
from .specialists import specialize


def following(stage):
    a, b = point(stage)
    return f"{a+1}-1" if b == 7 or (a, b) == (1, 4) else f"{a}-{b+1}"


def ready(s):
    t = point(s.get("stage"))
    return (
        s.get("mode") == "normal"
        and s.get("normal_coordination")
        and t
        and 1 <= t[0] <= 9
        and 1 <= t[1] <= 7
        and s.get("phase") in ("prepare", "combat")
        and s.get("own_board")
        and not any(
            s.get(k)
            for k in (
                "paused",
                "user_takeover",
                "stale",
                "stop_requested",
                "dragging",
                "locked",
            )
        )
        and type(s.get("gold")) is int
        and s["gold"] >= 0
        and 0 < (s.get("health") or 0) <= 100
        and 1 <= (s.get("level") or 0) <= 10
    )


def unique(names):
    return list(dict.fromkeys(n for n in names if isinstance(n, str) and n in UNITS))


def risk(hp):
    return 2 if hp <= 15 else 1 if hp <= 35 else 0


def stars(s, name):
    return max(
        (
            p.get("stars") or 1
            for p in (s.get("roster") or {}).values()
            if p.get("name") == name
        ),
        default=0,
    )


def context(s, lineup, wanted):
    """Copy short scalars and names. No screenshots, mutable game state or input permissions."""
    macro = lineup.get("macro") or {}
    turn = macro.get("current") or {}
    limits = s.get("macro_control") or {}
    aug = s.get("augment_rules") or {}
    expired = {w["name"] for w in s.get("unlock_windows") or [] if w.get("expired")}
    focus = unique(
        [
            *wanted,
            *(s.get("guide_chase") or []),
            *(s.get("lineup_focus") or []),
            *(turn.get("consider_buy") or []),
            *((s.get("plan") or {}).get("core") or []),
        ]
    )
    chase = set(s.get("guide_chase") or []) | set(limits.get("chase_names") or [])
    if limits.get("stop_chase"):
        chase.clear()
    goals = {n: 3 if n in chase else 2 for n in focus[:8] if n not in expired}
    needs = [n for n, v in goals.items() if stars(s, n) < v]
    options = unique([*(s.get("guide_keep") or []), *(s.get("guide_units") or [])])
    rows = {}
    hp, level = s["health"], s["level"]
    profile = turn.get("roll_level") or limits.get("profile") or level
    brief = {
        "回合": s["stage"],
        "阶段": s["phase"],
        "下一回合": following(s["stage"]),
        "等级": level,
        "经验": [s.get("xp"), s.get("xp_needed")],
        "金币": s["gold"],
        "血量": hp,
        "排名": s.get("rank"),
        "连胜负": s.get("streak"),
        "路线": s.get("route_id"),
        "可选路线": rows,
        "搜牌等级": profile,
        "候选主力": needs,
        "目标星级": goals,
        "可选补位": [n for n in options if n not in expired][:10],
        "持有": [
            [k, p.get("name"), p.get("stars"), list(p.get("gear") or [])[:3]]
            for k, p in (s.get("roster") or {}).items()
        ][:20],
        "散件": list(s.get("items") or [])[:12],
        "缺装": (lineup.get("needs") or [])[:4],
        "存钱强化": aug.get("save"),
        "强化": (macro.get("facts") or {}).get("augments", []),
        "错过解锁": sorted(expired),
        "本轮建议": turn.get("goal"),
        "后续节点": (macro.get("next") or {}).get("goal"),
    }
    if s.get("human_messages"):
        brief["人工提醒"] = [n for n in s["human_messages"] if not n.get("reply")]
    specialize(s, brief)
    needs = brief["候选主力"]
    profile = brief["搜牌等级"]
    urgent = risk(hp) == 2 and needs
    modes = ["存钱", "升级"]
    if needs and (level == profile or (risk(hp) and level >= profile)):
        modes.append("慢搜")
    if urgent:
        modes = ["抢救", "慢搜"]
    elif needs and risk(hp):
        modes.append("抢救")
    if needs and level == profile and not urgent:
        # Leveling while mandatory targets remain would conflict with the execution guard.
        modes = ["慢搜", "存钱"] if s["gold"] >= 50 else ["存钱", "慢搜"]
        if risk(hp):
            modes.append("抢救")
        if s["gold"] >= 70 and point(s["stage"])[0] >= 4:
            modes = ["慢搜"]
    xp, cap = s.get("xp"), s.get("xp_needed")
    if level < profile and type(xp) is int and type(cap) is int and cap > xp:
        left = s["gold"] - 4 * ((cap - xp + 3) // 4)
        brief["升一级后余额"] = left
        if left >= 50 and "升级" in modes:
            brief["节奏建议"] = "升级后仍有满额利息，优先升级。"
    elif needs and not urgent and level == profile and s["gold"] > 54 and "慢搜" in modes:
        brief["节奏建议"] = "已到搜牌等级，用超出利息的资金慢搜核心。"
    brief["可执行"] = modes
    brief["留金选项"] = (
        ["0", "10"]
        if urgent
        else (["10", "20", "30"] if risk(hp) else ["30", "40", "50"])
    )
    return brief


def compile_plan(brief, answer, s, version, used=0, ahead=False):
    """Reprice against current cash and remaining targets. Never replay a previous roll budget."""
    checked(brief, answer)
    mode = answer["next" if ahead else "now"]
    level, hp, cash = s["level"], s["health"], s["gold"]
    major = point(s["stage"])[0]
    goals = brief["目标星级"]
    focus = unique([answer["core"], *goals])
    need = [n for n in focus if stars(s, n) < goals[n]]
    chosen = answer["route"]
    switching = chosen != "沿用" and chosen != brief["路线"]
    if switching:
        # Rebuild goals from the new guide on the next frame, never buy the old list.
        mode = "存钱"
    elif hp <= 15 and need:
        mode = "抢救"
    elif mode == "抢救" and hp > 35:
        mode = "慢搜"
    if mode == "慢搜" and (level < brief["搜牌等级"] or not need):
        mode = "存钱"
    if (
        mode == "存钱"
        and level < brief["搜牌等级"]
        and (brief.get("升一级后余额") or 0) >= 50
    ):
        xp, cap = s.get("xp"), s.get("xp_needed")
        if (
            type(xp) is int
            and type(cap) is int
            and cap > xp
            and cash - 4 * ((cap - xp + 3) // 4)
            >= max(50, int(brief.get("存钱强化") or 0))
        ):
            mode = "升级"
    if mode == "升级" and level >= brief["搜牌等级"] and need:
        mode = "慢搜" if cash >= 40 else "存钱"
    reserve = int(answer["floor"])
    if mode == "抢救":
        reserve = min(reserve, 10)
    elif mode == "存钱":
        # Save future income, but leave room for an immediate core purchase.
        reserve = min(reserve, max(0, cash - 5))
    reserve = max(reserve, int(s.get("reserve") or 0))
    plan = dict(
        version=version,
        until_stage=s["stage"],
        ttl_s=100,
        floor=reserve,
        allow_level=mode == "升级",
    )
    if chosen != "沿用":
        plan["route_id"] = chosen
    elif brief.get("专精"):
        plan["route_id"] = brief["专精"]
    elif brief["路线"] and brief["路线"] == s.get("confirmed_route"):
        from .route_guide import book

        if brief["路线"] in book()[0]:
            plan["route_id"] = brief["路线"]
    if major < 3 and brief.get("开局过渡") and not switching:
        # Keep useful pairs and two possible openers. Zero rolls before a commitment.
        own = Counter(
            p.get("name") for p in s["roster"].values() if p.get("stars") == 1
        )
        pairs = [n for n, count in own.items() if count >= 2]
        starts = [
            n
            for team in brief["开局过渡"].values()
            for n in team
            if UNITS[n]["cost"] <= level - 1
        ]
        names = unique([*pairs, *focus, *starts])[:24]
        plan["shop"] = dict(
            must_buy=[],
            optional_buy=names,
            target_stars={n: 2 for n in pairs if n in names},
        )
        plan["floor"] = max(s.get("reserve") or 0, min(reserve, max(0, cash - 4)))
        if mode in ("抢救", "慢搜"):
            mode = "存钱"
    elif (
        major >= 3
        and brief.get("专精")
        and level < brief["搜牌等级"]
        and not switching
        and hp > 15
    ):
        # A bridge buys only usable singles. It must not lock out leveling for an absent carry.
        names = unique([*focus, *brief["可选补位"]])
        plan["shop"] = dict(must_buy=[], optional_buy=names)
        plan["floor"] = max(s.get("reserve") or 0, min(reserve, max(0, cash - 5)))
    elif major >= 3 and focus and not switching:
        optional = [n for n in brief["可选补位"] if n not in goals]
        cap = 50 if mode == "抢救" else 6 if mode == "慢搜" else 0
        shop = dict(
            must_buy=focus,
            optional_buy=optional,
            target_stars=goals,
            roll_limit=max(0, cap - used) if need else 0,
        )
        if shop["roll_limit"]:
            shop["roll_level"] = level
        plan["shop"] = shop
    elif not switching and mode == "存钱":
        # Early, open-ended boards keep the established local buying logic.
        plan["floor"] = max(s.get("reserve") or 0, min(reserve, max(0, cash - 5)))
    return validate(plan), mode


class BackgroundControl:
    """Nonblocking single-flight planning. Frames coalesce while the worker is occupied."""

    def __init__(self, model=None, *, clock=monotonic, log=None):
        if model is None:
            raise ValueError("需要显式传入离线测试用的决策接口，禁止回退到本机推理")
        self.model = model
        self.clock, self.log = clock, log
        self.inbox, self.outbox = Queue(1), Queue(1)
        self.counts = Counter()
        self.busy = self.ahead = self.last_key = self.owned = None
        self.next_time = self.retry = 0
        self.manual = self.closed = False
        self.guide = None
        self.spent = Counter()
        self.message, self.error = "待局面", ""
        self.thread = Thread(target=self._run, name="tft-local-planner", daemon=True)
        self.thread.start()

    def _run(self):
        while True:
            item = self.inbox.get()
            if item is None or self.closed:
                return
            try:
                reply = checked(item["brief"], self.model(item["brief"]))
                result = reply, ""
            except Exception as exc:
                result = None, f"{type(exc).__name__} {str(exc)[:120]}"
            if not self.closed:
                self.outbox.put_nowait((item, *result))

    def close(self):
        self.closed = True
        if hasattr(self.model, "close"):
            self.model.close()
        if self.inbox.empty():
            self.inbox.put_nowait(None)
        self.thread.join(timeout=0.5)

    def status(self):
        return dict(
            busy=bool(self.busy),
            state=self.message,
            error=self.error,
            counters=dict(self.counts),
            version=self.owned,
            guide=self.guide,
            next=self.ahead and self.ahead["reply"]["next"],
            next_stage=self.ahead and self.ahead["brief"]["下一回合"],
        )

    def event(self, event, **data):
        self.counts[event] += 1
        if self.log:
            self.log("background_" + event, **data)

    def manual_override(self, cancel):
        self.manual = bool(cancel)
        self.owned = self.ahead = self.last_key = self.guide = None
        self.message = "人工暂停自动规划" if cancel else "人工策略优先"

    def allowed(self, port, s):
        return (
            not self.closed
            and not self.manual
            and ready(s)
            and not port.jobs
            and (
                not port.strategy.plan
                or port.strategy.state == "expired"
                or port.strategy.version == self.owned
            )
        )

    def offer(self, port, s, lineup):
        now = self.clock()
        if self.busy or not self.allowed(port, s) or now < self.retry:
            return
        key = (
            s["stage"],
            s["phase"],
            s["level"],
            risk(s["health"]),
            s.get("route_id"),
            bool(port.market_decision.get("targets_met")),
            tuple(s.get("augments") or []),
            s["gold"] >= 50 if s["health"] > 35 else None,
            tuple(s.get("unlocked") or ()),
            tuple(n["id"] for n in s.get("human_messages") or () if not n.get("reply")),
        )
        if self.last_key == key and now < self.next_time:
            return
        brief = context(
            dict(s, _background_route=port.strategy.version == self.owned),
            lineup,
            port.wanted,
        )
        self.last_key = key
        self.busy = dict(
            brief=brief,
            version=port.strategy.version,
            start=now,
            route=s.get("confirmed_route"),
            serial=self.counts["request"] + 1,
        )
        self.event("request", brief=brief, version=port.strategy.version)
        self.inbox.put_nowait(self.busy)

    def poll(self, port, s):
        now = self.clock()
        if self.closed:
            return
        if self.ahead and self.allowed(port, s):
            b = self.ahead["brief"]
            if s["stage"] != b["回合"]:
                item, self.ahead = self.ahead, None
                if s["stage"] == b["下一回合"]:
                    self._commit(port, s, item, True)
                self.last_key = None
        # An expired automatic plan must never lock the shop while the
        # model is down. Do not release a human plan or a paused session.
        if (
            self.owned == port.strategy.version
            and port.strategy.plan
            and self.allowed(port, s)
        ):
            if (
                s["stage"] != port.strategy.plan["until_stage"]
                or port.strategy.state == "expired"
                or perf_counter() >= port.strategy.deadline
            ):
                version = port.strategy.version + 1
                if port.request(
                    dict(
                        id=f"fallback-{version}-{time()}",
                        time=time(),
                        title="自动预案失效，恢复本地调度",
                        strategy=dict(version=version, cancel=True),
                    ),
                    background=True,
                ):
                    self.owned = self.ahead = self.last_key = self.guide = None
                    self.message = "本地调度，等待新策略"
                    self.event("fallback", version=version)
        if not self.busy:
            return
        try:
            item, reply, error = self.outbox.get_nowait()
        except Empty:
            return
        self.busy = None
        self.next_time = now + 16
        self.retry = now + 1.5
        elapsed = round(now - item["start"], 3)
        if error:
            self.error = error
            self.message = "模型暂不可用，保留局部调度"
            self.retry = self.next_time = now + 8
            self.event("error", error=error, elapsed=elapsed)
            return
        self.error = ""
        item["reply"] = reply
        self.event("answer", reply=reply, elapsed=elapsed)
        if not self._commit(port, s, item, False):
            self.last_key = None

    def _commit(self, port, s, item, ahead):
        b = item["brief"]
        manual = s.get("confirmed_route")
        if (
            not self.allowed(port, s)
            or port.strategy.version != item["version"]
            or self.clock() - item["start"] > (95 if ahead else 38)
            or s.get("stage") != b["下一回合" if ahead else "回合"]
            or s.get("level") != b["等级"]
            or risk(s["health"]) != risk(b["血量"])
            or [n["id"] for n in b.get("人工提醒", [])]
            != [n["id"] for n in s.get("human_messages") or [] if not n.get("reply")]
            or (manual and manual not in (item["route"], b["路线"]))
            or (not ahead and b["阶段"] == "combat" and s["phase"] == "prepare")
            or any(stars(s, n) >= b["目标星级"][n] for n in b["候选主力"])
        ):
            self.event("discard", stage=s.get("stage"), origin=b["回合"], ahead=ahead)
            return False
        plan, mode = compile_plan(
            b,
            item["reply"],
            s,
            port.strategy.version + 1,
            self.spent[s["stage"]],
            ahead,
        )
        plan["floor"] = max(plan["floor"], port.floor)
        title = f"后台主控 · {mode} · 下回合{item['reply']['next']}"
        if not port.request(
            dict(
                id=f"brain-{plan['version']}-{time()}",
                time=time(),
                title=title,
                strategy=plan,
            ),
            background=True,
        ):
            return False
        self.owned = plan["version"]
        self.message = title
        self.guide = {
            k: b[k]
            for k in (
                "路线名",
                "搜牌等级",
                "本轮建议",
                "后续节点",
                "解锁要求",
                "主装",
                "开局过渡",
            )
            if k in b
        }
        self.ahead = None if ahead else dict(item, version=self.owned)
        self.event(
            "advance" if ahead else "install",
            stage=s["stage"],
            mode=mode,
            version=self.owned,
            floor=plan["floor"],
        )
        return True
