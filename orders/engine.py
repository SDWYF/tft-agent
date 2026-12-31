"""Offline command processor. No hooks, window input, network or model dependencies."""

from __future__ import annotations
from copy import deepcopy
from collections import Counter
from time import monotonic_ns
import tft
from .receipt import buy_receipt

UNITS = {x["name"]: x for x in tft.season("champions")}
ITEMS = {x["name"]: x for x in tft.season("items")}
AUGS = Counter(a["name"] for a in tft.season("augments"))
RULE = tft.guide()["economy"]
NEED = {int(k): v for k, v in tft.tab()["xp_to_next"].items()}
BENCH = tuple(f"b{i}" for i in range(1, 10))
CELLS = tuple(f"r{i}c{j}" for i in range(1, 5) for j in range(1, 8))
POS = CELLS + BENCH
FORMS = {"阿卡丽（K/DA）", "阿卡丽（真实伤害）"}
FIELDS = {
    "buy": "slot name",
    "roll": "",
    "xp": "",
    "lock": "locked",
    "move": "src dst name",
    "swap": "src dst name other",
    "sell": "src name stars",
    "equip": "item dst name",
    "choose": "slot name",
    "stop": "",
    "roll_for": "targets max_rolls",
    "level_to": "level",
}
META = {"op", "reason", "id", "round", "rev"}
GOALS = {
    "opening_pairs",
    "floor",
    "max_steps",
    "max_rolls",
    "timeout_ms",
    "comp_id",
    "target_level",
    "lock_targets",
    "align_board",
    "choice_priority",
}
STATE_FIELDS = {
    "game",
    "set",
    "mode",
    "round",
    "phase",
    "rev",
    "gold",
    "level",
    "xp",
    "hp",
    "locked",
    "pieces",
    "items",
    "rolls",
    "shop",
    "offers",
    "chosen",
    "confirmed",
    "unknowns",
    "stale",
    "stop_requested",
}


class Guard(ValueError):
    pass


def require(ok, msg):
    if not ok:
        raise Guard(msg)


def number(v, low=0, high=10**6):
    return type(v) is int and low <= v <= high


def names_ok(xs, table):
    return isinstance(xs, list) and all(isinstance(k, str) and k in table for k in xs)


def shop_ok(shop):
    return (
        isinstance(shop, list)
        and len(shop) == 5
        and all(isinstance(x, str) and (x == "-" or x in UNITS) for x in shop)
    )


def occupancy(s):
    return sum(UNITS[p["name"]]["slots"] for key, p in s["pieces"].items() if key in CELLS)


def validate(s):
    require(isinstance(s, dict), "状态应为对象")
    require(s.keys() <= STATE_FIELDS, "存在未定义的局面字段")
    require(
        number(s.get("set"), 19, 19) and s.get("mode") == "Standard19" and s.get("game") == "TFT",
        "游戏、赛季或模式不符",
    )
    require(
        all(type(s.get(k, False)) is bool for k in ("stale", "stop_requested"))
        and type(s.get("confirmed")) is bool
        and isinstance(s.get("unknowns", []), list),
        "确认标记无效",
    )
    require(isinstance(s.get("round"), str) and s["round"] in tft.tab()["schedule"], "回合无效")
    require(
        s.get("phase")
        in ("prepare", "augment", "armory", "carousel", "combat", "result", "unknown"),
        "阶段无效",
    )
    require(
        number(s.get("rev")) and number(s.get("gold")) and number(s.get("rolls")),
        "缺少版本、金币或刷新计数",
    )
    require(number(s.get("level"), 1, 10) and number(s.get("xp")), "等级或经验无效")
    threshold = NEED[s["level"]]
    require(s["xp"] < threshold if threshold else s["xp"] == 0, "经验超出当前等级")
    require(type(s.get("locked")) is bool, "锁店状态不明")
    require(
        isinstance(s.get("pieces"), dict) and names_ok(s.get("items"), ITEMS), "弈子或道具无法确认"
    )
    for key, p in s["pieces"].items():
        require(
            key in POS
            and isinstance(p, dict)
            and p.keys() == {"name", "stars", "gear"}
            and isinstance(p.get("name"), str)
            and p["name"] in UNITS
            and number(p.get("stars"), 1, 3),
            "格位、弈子或星级不明",
        )
        require(names_ok(p.get("gear"), ITEMS) and len(p["gear"]) <= 3, "装备不明或超过3件")
        for v, n in Counter(p["gear"]).items():
            require(n == 1 or not ITEMS[v]["unique"], "唯一装备重复")
    require(not FORMS.issubset({x["name"] for x in s["pieces"].values()}), "阿卡丽形态互斥")
    require(occupancy(s) <= s["level"], "上场人口超过等级，额外人口暂不支持")
    require(
        isinstance(s.get("offers"), list)
        and isinstance(s.get("chosen"), list)
        and all(isinstance(x, str) and x.strip() for x in s["chosen"]),
        "选择状态无效",
    )
    if s["phase"] == "prepare":
        require(not s["offers"] and shop_ok(s.get("shop")), "商店位置不完整或有悬浮选择")
    if s["phase"] in ("armory", "augment", "carousel"):
        require(
            s["offers"]
            and all(isinstance(x, str) and x not in ("", "?", "-") for x in s["offers"]),
            "选项不完整",
        )
        if s["phase"] == "augment":
            require(names_ok(s["offers"], AUGS), "强化名称未知")
        elif s["phase"] == "armory":
            require(names_ok(s["offers"], ITEMS), "装备选项未知")
        else:
            require(names_ok(s["offers"], UNITS), "选秀候选未知")


def check_command(c):
    require(isinstance(c, dict) and isinstance(c.get("op"), str) and c["op"] in FIELDS, "未知指令")
    fields = set(FIELDS[c["op"]].split())
    require(fields <= c.keys() and c.keys() <= fields | META, "参数缺失或包含未定义的字段")
    for k in ("name", "other", "src", "dst", "item", "reason", "id", "round"):
        if k in c:
            require(
                isinstance(c[k], str) and c[k] and c[k].strip() == c[k] and len(c[k]) <= 500,
                "文字参数无效 " + k,
            )
    if "rev" in c:
        require(number(c["rev"]), "版本无效")
    if "slot" in c:
        require(number(c["slot"], 1, 5 if c["op"] == "buy" else 12), "槽位无效")
    if "round" in c:
        require(c["round"] in tft.tab()["schedule"], "无效回合")
    for key in ("src", "dst"):
        if key in c:
            require(c[key] in POS, "无效格位")
    if "src" in c and "dst" in c:
        require(c["src"] != c["dst"], "不能原地移动")
    if c["op"] == "choose":
        require(c["name"] in AUGS or c["name"] in ITEMS or c["name"] in UNITS, "未知选项")
    else:
        for key in ("name", "other"):
            if key in c:
                require(c[key] in UNITS, "未知弈子")
    if "item" in c:
        require(c["item"] in ITEMS, "未知物品")
    if "locked" in c:
        require(type(c["locked"]) is bool, "锁店参数无效")
    if "stars" in c:
        require(number(c["stars"], 1, 1), "仅支持明确出售一星弈子")
    if "level" in c:
        require(number(c["level"], 1, 10), "目标等级不合法")
    if c["op"] == "roll_for":
        targets = c["targets"]
        require(
            isinstance(targets, dict)
            and targets
            and all(k in UNITS and number(v, 1, 9) for k, v in targets.items()),
            "目标为弈子全名及新增张数",
        )
        require(number(c["max_rolls"], 0, 100), "必须给出刷新上限")
        require(not FORMS.issubset(targets), "目标形态互斥")


def at(s, pos, name):
    p = s["pieces"].get(pos)
    require(p and p["name"] == name, "目标格的弈子已变化或无法确认")
    return p


def insert(s, name, *, reserved=()):
    """Merge unlocked copies only. Refuse gear conflicts rather than guess how to distribute."""
    pieces = s["pieces"]
    stars, gear, preferred = 1, [], None
    while stars < 3:
        pair = [
            k
            for k in POS
            if k in pieces and pieces[k]["stars"] == stars and pieces[k]["name"] == name
        ]
        if len(pair) < 2:
            break
        require(len(pair) == 2, "存在未结算的多余同星弈子")
        preferred = pair[0]
        for key in pair:
            gear.extend(pieces.pop(key)["gear"])
        require(
            len(gear) <= 3 and sum(ITEMS[g]["category"] == "散件" for g in gear) <= 1,
            "合星装备分配不明确",
        )
        stars += 1
    dst = preferred or next((k for k in BENCH if k not in pieces and k not in reserved), None)
    require(dst is not None, "备战席已满且不能直接升星")
    pieces[dst] = {"name": name, "stars": stars, "gear": gear}


def equip(s, c):
    p = at(s, c["dst"], c["name"])
    item = c["item"]
    require(item in s["items"], "道具不在物品栏")
    require(
        ITEMS[item]["category"] in ("可合成", "神器", "光明", "散件", "非合成纹章"),
        "暂不支持特殊道具的效果",
    )
    comp = next((g for g in p["gear"] if ITEMS[g]["category"] == "散件"), None)
    source=item
    # Completing the last loose component replaces that slot in place.
    require(len(p["gear"]) < 3 or (len(p["gear"])==3 and comp and ITEMS[item]["category"]=="散件"), "装备栏已满")
    if comp and ITEMS[item]["category"] == "散件":
        item = tft.combine(comp, item)["name"]
        require(item != "窃贼手套" or len(p["gear"])==1, "窃贼手套需独占装备栏")
        p["gear"].remove(comp)
    s["items"].remove(source)
    p["gear"].append(item)


def project(s, c, next_shop=None):
    """Apply one primitive to an isolated copy. Never commit a half-finished transition."""
    a = deepcopy(s)
    op = c["op"]
    if op == "choose":
        require(s["phase"] in ("armory", "augment", "carousel"), "当前没有选择界面")
        n = c["slot"] - 1
        require(n < len(s["offers"]) and s["offers"][n] == c["name"], "选择已经改变")
        if s["phase"] == "augment":
            require(AUGS[c["name"]] == 1, "同名强化需要额外确认")
        if s["phase"] == "armory":
            a["items"].append(c["name"])
        if s["phase"] == "carousel":
            insert(a, c["name"])
        a["chosen"].append(c["name"])
        a["offers"] = []
        a["phase"] = "prepare"
    else:
        require(s["phase"] == "prepare", "仅准备阶段允许此动作")
        if op == "buy":
            k = c["slot"] - 1
            require(
                k < 5 and c["name"] in UNITS and s["shop"][k] == c["name"],
                "商店目标已变化或不可购买",
            )
            a["gold"] -= UNITS[c["name"]]["cost"]
            a["shop"][k] = "-"
            insert(a, c["name"])
        elif op == "roll":
            require(not s["locked"], "商店已锁定")
            require(shop_ok(next_shop), "没有提供下一次离线商店，停止刷新")
            a["gold"] -= RULE["reroll_cost"]
            a["shop"] = deepcopy(next_shop)
            a["rolls"] += 1
        elif op == "xp":
            require(s["level"] < 10, "已到最高等级")
            a["gold"] -= RULE["buy_xp_cost"]
            a["xp"] += RULE["buy_xp_gain"]
            while a["level"] < 10 and a["xp"] >= NEED[a["level"]]:
                a["xp"] -= NEED[a["level"]]
                a["level"] += 1
            if a["level"] == 10:
                a["xp"] = 0
        elif op == "lock":
            require(
                type(c["locked"]) is bool and c["locked"] != s["locked"], "锁店目标无效或已满足"
            )
            a["locked"] = c["locked"]
        elif op in ("move", "swap"):
            x, y = c["src"], c["dst"]
            at(s, x, c["name"])
            require(y in POS and x != y, "目标位置无效")
            if op == "move":
                require(y not in s["pieces"], "目标已占用，需要显式交换")
                a["pieces"][y] = a["pieces"].pop(x)
            else:
                at(s, y, c["other"])
                a["pieces"][x], a["pieces"][y] = a["pieces"][y], a["pieces"][x]
        elif op == "equip":
            equip(a, c)
        elif op == "sell":
            piece = at(s, c["src"], c["name"])
            require(number(c["stars"], 1, 1) and piece["stars"] == 1, "只支持明确指定的一星弈子")
            a["gold"] += UNITS[c["name"]]["cost"]
            a["items"].extend(piece["gear"])
            del a["pieces"][c["src"]]
        else:
            raise Guard("宏指令未展开")
    a["rev"] += 1
    require(a["gold"] >= 0, "余额不足")
    validate(a)
    return a


def receipt(before, expected, observed, c):
    if c["op"] == "buy":
        result = buy_receipt(
            before["gold"],
            UNITS[c["name"]]["cost"],
            before["shop"],
            c["slot"],
            observed["gold"],
            observed["shop"],
            2,
        )
        if result != "confirmed":
            return result
    return "confirmed" if expected == observed else "conflict"


def search_steps(c, current, floor, bench_full):
    """Only consult the latest confirmed state, including after a refresh."""
    wants = deepcopy(c["targets"])
    start = current()["rolls"]
    while any(wants.values()):
        state = current()
        hit = next(((j, n) for j, n in enumerate(state["shop"], 1) if wants.get(n, 0)), None)
        if hit:
            j, n = hit
            yield dict(op="buy", slot=j, name=n, reason="现有商店先买指定牌")
            wants[n] -= 1
        else:
            require(state["rolls"] - start < c["max_rolls"], "搜索达到指定刷新上限")
            require(not bench_full(state), "备战席满，暂停搜索")
            least = min(UNITS[k]["cost"] for k in wants if wants[k])
            require(
                state["gold"] - RULE["reroll_cost"] - least >= floor,
                "无法同时支付刷新和最低目标牌价",
            )
            yield dict(op="roll", reason="在限额内找牌")


_DEFAULT = object()


class Session:
    """Common one-at-a-time command expansion for simulation and external observations."""

    def __init__(self, scenario):
        require(isinstance(scenario, dict) and isinstance(scenario.get("state"), dict), "缺少状态")
        require(
            scenario.keys() <= {"state", "shops", "goal", "fault", "commands"},
            "场景包含未定义的字段",
        )
        self.started = monotonic_ns()
        self.state = deepcopy(scenario["state"])
        self.commands = deepcopy(scenario["commands"]) if "commands" in scenario else _DEFAULT
        self.has_goal = "goal" in scenario
        self.shops = deepcopy(scenario.get("shops", []))
        self.goal = deepcopy(scenario.get("goal", {}))
        self.fault = deepcopy(scenario.get("fault", {}))
        self.log = []
        self.seen = set()
        self.used = 0
        self.halt = None
        require(
            isinstance(self.shops, list)
            and isinstance(self.goal, dict)
            and isinstance(self.fault, dict),
            "输入结构不符",
        )
        require(self.goal.keys() <= GOALS, "目标包含未定义的字段")
        self.floor = self.goal.get("floor", 0)
        self.max_steps = self.goal.get("max_steps", 30)
        self.max_rolls = self.goal.get("max_rolls", 100)
        self.timeout_ms = self.goal.get("timeout_ms", 15000)
        require(number(self.timeout_ms, 0, 120000), "有效时间范围为0至120000毫秒")
        require(
            number(self.floor)
            and number(self.max_steps, 1, 100)
            and number(self.max_rolls, 0, 100),
            "预算或步数无效",
        )
        require(number(self.goal.get("target_level", 1), 1, 10), "目标等级无效")
        if "comp_id" in self.goal:
            require(
                any(
                    x["source"] == "tftez" and x["id"] == self.goal["comp_id"]
                    for x in tft.read("meta/comps.json")["comps"]
                ),
                "阵容编号无效",
            )
        if self.fault:
            require(
                self.fault.keys() == {"step", "kind"}
                and number(self.fault.get("step"), 1, 100)
                and self.fault.get("kind") in ("no_effect", "phase_change", "wrong_gold", "stop"),
                "异常模拟参数无效",
            )
        from .planner import _check_preferences

        _check_preferences(self.goal)

    def result(self, status, reason):
        return dict(
            status=status, reason=reason, state=deepcopy(self.state), log=deepcopy(self.log)
        )

    def ready(self):
        s = self.state
        require(not self.halt, self.halt or "已停止")
        validate(s)
        require(monotonic_ns() - self.started < self.timeout_ms * 1_000_000, "此批指令已超时")
        require("hp" not in s or number(s["hp"], 1, 1000), "血量未知或已被淘汰")
        require(
            not s.get("unknowns") and not s.get("stale") and s["confirmed"] is True,
            "状态不完整或已过期",
        )
        require(not s.get("stop_requested"), "已请求停止")
        require(s["phase"] in ("prepare", "armory", "augment", "carousel"), "当前阶段只允许观察")

    def _preview(self, c, next_shop):
        self.ready()
        require(len(self.log) < self.max_steps, "本次动作数达到上限")
        if c["op"] == "roll":
            require(self.state["rolls"] < self.max_rolls, "本回合刷新次数达到上限")
        expected = project(self.state, c, next_shop)
        if expected["gold"] < self.state["gold"]:
            require(expected["gold"] >= self.floor, "将低于保留金币")
        return expected

    def _record(self, c, expected, observed, verdict):
        before = self.state
        self.log.append(
            dict(
                step=len(self.log) + 1,
                command=deepcopy(c),
                before_rev=before["rev"],
                gold_before=before["gold"],
                gold_expected=expected["gold"],
                gold_observed=observed.get("gold"),
                receipt=verdict,
            )
        )
        if verdict != "confirmed":
            self.halt = "动作未确认，冻结于上次可信状态，需重新观测"
            raise Guard(self.halt)
        if c["op"] == "roll":
            self.used += 1
        self.state = deepcopy(observed)

    def _simulate(self, c):
        fault = self.fault.get("kind") if self.fault.get("step") == len(self.log) + 1 else None
        require(fault != "stop", "中途请求停止")
        pending = (
            self.shops[self.used] if c["op"] == "roll" and self.used < len(self.shops) else None
        )
        expected = self._preview(c, pending)
        observed = deepcopy(expected)
        if fault == "no_effect":
            observed = deepcopy(self.state)
        if fault == "phase_change":
            observed["phase"] = "combat"
        if fault == "wrong_gold":
            observed["gold"] += 1
        self._record(c, expected, observed, receipt(self.state, expected, observed, c))

    def _expand(self, c):
        """Resume a macro only after its preceding primitive has been committed."""
        check_command(c)
        require(not self.halt, self.halt or "已停止")
        if c["op"] == "stop":
            self.halt = c.get("reason", "主动停止")
            return
        self.ready()
        require(c.get("rev", self.state["rev"]) == self.state["rev"], "旧局面版本")
        require(c.get("round", self.state["round"]) == self.state["round"], "跨回合指令")
        if "id" in c:
            require(c["id"] not in self.seen, "重复指令")
            self.seen.add(c["id"])
        if c["op"] == "level_to":
            require(c["level"] >= self.state["level"], "目标等级低于当前等级")
            remaining = (
                sum(NEED[k] for k in range(self.state["level"], c["level"])) - self.state["xp"]
            )
            gain = RULE["buy_xp_gain"]
            clicks = max(0, (remaining + gain - 1) // gain)
            require(
                not clicks or self.state["gold"] - clicks * RULE["buy_xp_cost"] >= self.floor,
                "保留金币后无法升至目标等级，不提前花费",
            )
            require(len(self.log) + clicks <= self.max_steps, "剩余步数不足以升至目标等级")
            while self.state["level"] < c["level"]:
                yield {"op": "xp", "reason": "升至指定等级"}
        elif c["op"] == "roll_for":
            require(self.state["phase"] == "prepare", "仅准备阶段可以找牌")
            yield from search_steps(
                c, lambda: self.state, self.floor, lambda s: all(k in s["pieces"] for k in BENCH)
            )
        else:
            yield c

    def _steps(self, commands=_DEFAULT, policy=None):
        require(commands is _DEFAULT or policy is None, "不能同时传入指令和策略")
        if commands is _DEFAULT and policy is None:
            commands = self.commands
        if commands is not _DEFAULT:
            require(isinstance(commands, list) and len(commands) <= 100, "动作列表不合法")
            commands = deepcopy(commands)
            if not commands:
                self.ready()
            for c in commands:
                check_command(c)
            for c in commands:
                yield from self._expand(c)
                if self.halt:
                    break
            return
        if policy is None:
            require(self.has_goal, "自动模式需要提供 goal，手动模式需要 commands")
            from .planner import decide

            policy = decide
        while not self.halt:
            self.ready()
            rev = self.state["rev"]
            c = policy(deepcopy(self.state), deepcopy(self.goal))
            yield from self._expand(c)
            if self.halt:
                break
            require(rev != self.state["rev"], "策略无进展")
            if c["op"] == "choose":
                self.halt = "已按偏好选择，等待重新确认局面和特殊效果"

    def dispatch(self, c):
        for action in self._expand(c):
            self._simulate(action)

    def execute(self, commands=_DEFAULT, policy=None):
        try:
            for action in self._steps(commands, policy):
                self._simulate(action)
            return (
                self.result("stopped", self.halt) if self.halt else self.result("done", "指令完成")
            )
        except (ValueError, KeyError, TypeError, IndexError) as e:
            self.halt = str(e)
            return self.result("blocked", str(e))


def run(scenario):
    return Session(scenario).execute()
