"""One pending order. External state feedback and partial, read-only video audit."""

from copy import deepcopy

from .engine import (
    RULE,
    UNITS,
    Guard,
    Session,
    check_command,
    number,
    require,
    search_steps,
    shop_ok,
    validate,
)
from .receipt import buy_receipt


class Stability:
    """Count adjacent observations, never repeated submissions of the same frame."""

    def __init__(self):
        self.frame = -1
        self.clear()

    def clear(self):
        self.value = None
        self.count = 0

    def see(self, frame, value):
        require(number(frame, 0, 10**12) and frame > self.frame, "帧号重复或倒退")
        same = frame == self.frame + 1 and value == self.value
        self.frame = frame
        self.count = self.count + 1 if same else 1
        self.value = deepcopy(value)
        if value is None:
            self.clear()
        return self.count


def shop_result(before, command, gold, shop, stable):
    """No knowledge of the next shop is available when issuing a roll."""
    if stable < 2 or not number(gold) or not shop_ok(shop):
        return "wait"
    if command["op"] == "buy":
        return buy_receipt(
            before["gold"],
            UNITS[command["name"]]["cost"],
            before["shop"],
            command["slot"],
            gold,
            shop,
            stable,
        )
    require(command["op"] == "roll", "仅可核对购买或刷新")
    delta = before["gold"] - gold
    if delta not in (0, RULE["reroll_cost"]):
        return "conflict"
    if not delta or shop == before["shop"] or "-" in shop:
        return "wait"
    return "confirmed"


def audit(tape):
    """Score only visible shop and gold changes. Never produce board instructions."""
    require(
        isinstance(tape, dict)
        and isinstance(tape.get("initial"), dict)
        and isinstance(tape.get("frames"), list),
        "录像结构无效",
    )
    state = {k: tape["initial"].get(k) for k in ("gold", "shop")}
    state["rolls"] = 0
    require(number(state["gold"]) and shop_ok(state["shop"]), "初始金币或商店不完整")
    commands = tape.get("commands")
    require(isinstance(commands, list) and 1 <= len(commands) <= 100, "缺少待核验指令")
    for c in commands:
        check_command(c)
        require(
            c["op"] in ("buy", "roll", "roll_for") and not {"rev", "round", "id"} & c.keys(),
            "局部录像不能核验此指令或上下文",
        )
    floor = tape.get("floor", 0)
    require(number(floor), "保留金币无效")
    frames, stability, events = iter(tape["frames"]), Stability(), []

    def result(status, reason):
        return dict(
            status=status,
            reason=reason,
            scope="仅核验商店和金币，未验证格位或实际发送动作",
            state=state,
            log=events,
        )

    try:
        for parent in commands:
            steps = (
                search_steps(parent, lambda: state, floor, lambda s: False)
                if parent["op"] == "roll_for"
                else [parent]
            )
            for c in steps:
                require(len(events) < 100, "超出录像核验步数上限")
                if c["op"] == "buy":
                    require(state["shop"][c["slot"] - 1] == c["name"], "原槽与预期卡名不符")
                    price = UNITS[c["name"]]["cost"]
                else:
                    price = RULE["reroll_cost"]
                require(state["gold"] - price >= floor, "将低于保留金币")
                row = dict(
                    step=len(events) + 1,
                    command=c,
                    gold_before=state["gold"],
                    receipt="wait",
                    wait_frames=0,
                )
                events.append(row)
                stability.clear()
                for f in frames:
                    require(isinstance(f, dict), "录像帧无效")
                    i, gold, shop = f.get("frame"), f.get("gold"), f.get("shop")
                    count = stability.see(
                        i, (gold, shop) if number(gold) and shop_ok(shop) else None
                    )
                    verdict = shop_result(state, c, gold, shop, count)
                    if verdict == "wait":
                        row["wait_frames"] += 1
                        continue
                    row.update(receipt=verdict, frame=i, gold_observed=gold)
                    require(verdict == "confirmed", "消费或商店与待核验动作冲突")
                    state = dict(
                        gold=gold, shop=shop.copy(), rolls=state["rolls"] + int(c["op"] == "roll")
                    )
                    break
                else:
                    raise Guard("画面结束，尚无连续两帧有效回执")
    except Guard as exc:
        return result("blocked", str(exc))
    return result("done", "商店与金币核验完成")


class Controller:
    """Propose a primitive exactly once, then wait for two matching complete frames.

    The caller controls the observation source. No UI, mouse or keyboard adapter.
    """

    def __init__(self, task):
        require(
            isinstance(task, dict) and task.keys() <= {"state", "goal", "commands"},
            "逐帧输入只接受当前状态、预算和可选指令，禁止传入未来商店或模拟故障",
        )
        self.session = Session(task)
        self.steps = self.session._steps()
        self.stability = Stability()
        self.pending = None
        self.finished = None
        self.started = False

    def _finish(self, status, reason):
        self.finished = self.session.result(status, reason)
        if self.pending is not None:
            self.finished["unconfirmed"] = dict(
                step=len(self.session.log) + 1, op=self.pending["op"]
            )
        self.steps.close()
        return self.finished

    def _next(self):
        s = self.session
        c = next(self.steps, None)
        if c is None:
            return (
                self._finish("stopped", s.halt)
                if s.halt
                else self._finish("done", "所有指令已确认")
            )
        # This placeholder is only used to validate the cost and other invariants.
        # The actual new shop is bound below, and only after independent observations.
        self.expected = s._preview(c, s.state.get("shop"))
        self.pending = c
        self.stability.clear()
        return dict(
            status="issue",
            step=len(s.log) + 1,
            round=s.state["round"],
            rev=s.state["rev"],
            command=deepcopy(c),
            gold_expected=self.expected["gold"],
        )

    def advance(self, packet=None):
        if self.finished is not None:
            return deepcopy(self.finished)
        try:
            if not self.started:
                require(packet is None, "首次调用请先获取待执行动作")
                self.started = True
                return self._next()
            if packet is None:
                return self._finish("blocked", "输入已结束，仍有未确认动作")
            require(isinstance(packet, dict), "观测报文应为对象")
            if packet.keys() == {"stop"} and packet["stop"] is True:
                return self._finish("stopped", "请求停止，未确认的动作不计入局面")
            require(packet.keys() == {"frame", "state"}, "需要帧号和局面")
            return self._observe(packet["frame"], packet["state"])
        except (ValueError, KeyError, TypeError, IndexError) as exc:
            return self._finish("blocked", str(exc))

    def _observe(self, frame, obs):
        s, c = self.session, self.pending
        s.ready()
        expected = self.expected
        if obs is not None:
            require(isinstance(obs, dict), "局面应为对象或 null")
            for k in ("game", "set", "mode", "round", "phase"):
                require(
                    obs.get(k) == expected[k] or (c["op"] == "choose" and obs.get(k) == s.state[k]),
                    "游戏、回合或阶段已切换",
                )
            require(
                obs.get("stop_requested", False) is False and obs.get("stale", False) is False,
                "收到停止请求或过期画面",
            )
            require("hp" not in obs or number(obs["hp"], 1, 1000), "血量未知或已被淘汰")
            if obs.get("confirmed") is not True or obs.get("unknowns"):
                obs = None
        if obs is not None:
            obs = deepcopy(obs)
            # rev and rolls belong to the controller, not to the pixels.
            for k in ("rev", "rolls"):
                if k in obs:
                    require(number(obs[k]) and obs[k] in (s.state[k], expected[k]), "观测序号不符")
                obs[k] = expected[k]
            validate(obs)
        count = self.stability.see(frame, obs)
        wait = dict(status="wait", step=len(s.log) + 1, stable=count)
        if count < 2:
            return wait
        if c["op"] in ("buy", "roll"):
            verdict = shop_result(s.state, c, obs["gold"], obs["shop"], count)
            if verdict == "wait":
                return wait
            require(verdict == "confirmed", "扣款或商店与指令冲突")
            if c["op"] == "roll":
                expected = s._preview(c, obs["shop"])
        elif obs == dict(s.state, rev=expected["rev"]):
            return wait
        require(expected == obs, "实际局面与预期不符，停止并重新识别")
        s._record(c, expected, obs, "confirmed")
        s.log[-1]["frame"] = frame
        self.pending = None
        return self._next()
