"""One game session. Consume already verified observations in chronological order."""

from hashlib import sha256
import json


def next_round(stage):
    n, i = map(int, stage.split("-"))
    if i == 7:
        return f"{n + 1}-1"
    return f"{n}-{5 if i == 3 else i + 1}"


def identity(r):
    return [
        r["level"],
        r["roles"],
        sorted(r["targets"]),
        r.get("route_id"),
        r.get("augments"),
        r.get("holders"),
    ]


def staff(r):
    """Small deterministic checks. Never assume a missing gear record means an empty unit."""
    tank = r["roles"].get("tank")
    carry = r["roles"].get("carry")
    targets = set(r["targets"])
    hits = [x for x in r["shop"] or [] if x and x in targets]
    return dict(
        economy=f"{r['gold']}金，"
        + ("先看现有资源" if r["gold"] < 20 else "评估小额补强"),
        lineup=f"本店目标 {', '.join(hits)}，先核对星级与空位"
        if hits
        else "未确认本店有目标牌",
        tank=f"{tank[0]}{tank[1]}星，核对前排" if tank else "前排待核",
        carry=f"{carry[0]}的成装记录为{carry[2]}，核对实际持有人"
        if carry
        else "输出位待核",
    )


def local_advice(r):
    tank = r["roles"].get("tank")
    carry = r["roles"].get("carry")
    if carry and not carry[2]:
        return f"核对{carry[0]}和过渡持装者，先确认装备能否交接"
    if tank and tank[2] == [] and tank[1] and tank[1] >= 2:
        return f"核对{tank[0]}的坦装，优先从过渡前排交接"
    if tank and tank[1] == 1:
        return f"比较{tank[0]}升星和替换前排的收益，先看现有替补"
    return "复查对手切入位置、前排承伤和装备分配，暂缓追非核心牌"


class Commander:
    def __init__(self, game, *, stage_limit=2):
        self.stage_limit = stage_limit
        self.triggers = {}
        self.game = game
        self.history = []
        self.events = []
        self.plan = None
        self.last = None
        self.stage = None
        self.pair = None
        self.waiting = None
        self.used = set()

    def note(self, r, kind, text, **extra):
        self.events.append(
            dict(t=r["t"], stage=r["stage"], kind=kind, text=text, **extra)
        )

    def close_plan(self, r, reason):
        self.note(r, "撤销", reason, id=self.plan["id"])
        self.plan = None

    def observe(self, r):
        if r["status"] != "accepted" or (self.last and r["t"] <= self.last["t"]):
            return
        stage = r["stage"]
        if self.stage and stage < self.stage:
            return
        if stage != self.stage:
            self.stage, self.pair, self.waiting = stage, None, None
        self.last = r
        if self.plan and (stage > self.plan["due"] or r["t"] > self.plan["expires"]):
            self.close_plan(r, "错过目标备战窗口，旧计划失效")
        if r["phase"] != "prepare":
            self.pair = self.waiting = None
            if self.plan and stage == self.plan["due"] and r["phase"] == "combat":
                self.close_plan(r, "备战期没有足够的有效证据")
            return
        if self.history and self.history[-1]["stage"] == stage:
            if self.waiting and r["seconds"] is not None:
                point = self.history[-1]
                if (r["hp"], r["level"]) != (point["hp"], point["level"]):
                    # Changed facts need another pair, never reuse the old loss.
                    self.history.pop()
                    self.waiting = self.pair = None
                    self.observe_new_pair(r)
                    return
                self.waiting = None
                point.update(seconds=r["seconds"], gold=r["gold"], roles=r["roles"])
                self.decide(r, point["loss"], point["loss"] is not None)
            return
        self.observe_new_pair(r)

    def observe_new_pair(self, r):
        stage = r["stage"]
        prev = self.pair
        # Preserve the anchor on fast streams. Reset it if the readings disagree.
        if (
            prev
            and prev["hp"] == r["hp"]
            and prev["level"] == r["level"]
            and r["t"] - prev["t"] < 1
        ):
            return
        self.pair = r
        if (
            not prev
            or prev["hp"] != r["hp"]
            or prev["level"] != r["level"]
            or not 1 <= r["t"] - prev["t"] <= 9
        ):
            return
        old = self.history[-1] if self.history else None
        adjacent = (
            old and next_round(old["stage"]) == stage and r["t"] - old["t"] <= 150
        )
        loss = old["hp"] - r["hp"] if adjacent else None
        point = {
            k: r[k] for k in ("stage", "t", "hp", "level", "gold", "seconds", "roles")
        }
        point["loss"] = loss
        self.history.append(point)
        if old and not adjacent:
            self.note(r, "缺测", "回合记录不连续，重新建立血量基线")
        if r["seconds"] is None and self.stage_limit is not None:
            self.waiting = stage
            return
        self.decide(r, loss, adjacent)

    def decide(self, r, loss, adjacent):
        if self.stage_limit is not None:
            return self.limited_review(r, loss, adjacent)
        had_plan = bool(self.plan)
        if had_plan:
            self.review(r, loss)
        if not had_plan and r["hp"] <= 25 and (not adjacent or loss > 0):
            self.note(
                r,
                "低血预警",
                f"只剩{r['hp']}血，立即核实当前战力和剩余时间，勿等下轮。{local_advice(r)}",
            )
        if len(self.history) >= 3 and all(
            (x["loss"] or 0) > 0 for x in self.history[-3:]
        ):
            if len(self.history) == 3 or (self.history[-4]["loss"] or 0) <= 0:
                self.note(
                    r,
                    "专项复盘",
                    "连续三个相邻区间掉血。核对前排存活、输出位受威胁和装备归属，不预设战败原因。",
                    questions=[
                        "对手从哪一侧突破？",
                        "上次建议所需条件还成立吗？",
                        "是否有无需花钱的替代方案？",
                    ],
                )
        # First warning creates a conditional plan. Low HP only reopens on new damage.
        if (loss is not None and loss >= 8) or (
            r["hp"] <= 25 and (not adjacent or self.history[-2]["hp"] > 25)
        ):
            self.propose(r, loss)

    def limited_review(self, r, loss, adjacent):
        # One visible decision per checkpoint, at most two per major stage.
        major = r["stage"].split("-")[0]
        used = self.triggers.setdefault(major, [])
        if len(used) >= self.stage_limit:
            if self.plan:
                self.close_plan(r, "本阶段研判已达上限")
            return
        if self.plan:
            self.review(r, loss)
            if self.events[-1]["kind"] != "撤销":
                used.append(r["stage"])
            return
        streak = len(self.history) >= 3 and all(
            (p["loss"] or 0) > 0 for p in self.history[-3:]
        )
        critical = r["hp"] <= 25 and (not used or not adjacent or loss > 0)
        if (r["seconds"] or 0) <= 5:
            return
        if not (critical or streak or (loss or 0) >= 8):
            if not used and r["stage"].endswith(("-6", "-7")):
                used.append(r["stage"])
                tip = (r.get("needs") or [local_advice(r)])[0]
                goal = r.get("next_goal")
                next_step = f"。下个节点{goal}" if goal else ""
                self.note(
                    r,
                    "阶段小结",
                    f"{r['gold']}金，{tip}{next_step}",
                    cap=0,
                    checks=staff(r),
                )
            return
        used.append(r["stage"])
        # On the last allowance, give a local check now instead of opening an
        # unanswered request that would consume another check in this stage.
        if critical or streak or len(used) == self.stage_limit:
            reason = (
                f"只剩{r['hp']}血"
                if critical
                else "连续三轮掉血"
                if streak
                else f"掉{loss}血"
            )
            self.note(
                r,
                "低血预警" if critical else "当轮复核",
                f"{reason}，先核对现有战力。{local_advice(r)}",
                cap=0,
                checks=staff(r),
            )
        else:
            self.propose(r, loss)

    def propose(self, r, loss):
        due = next_round(r["stage"])
        context = dict(
            game=self.game,
            due=due,
            observed=r,
            memory=self.history[-3:],
            checks=staff(r),
            question="若下轮仍掉血，如何先用现有资源稳场？请给出优先项及停止条件。",
        )
        key = sha256(
            json.dumps(context, sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest()[:16]
        self.plan = dict(
            id=key,
            due=due,
            expires=r["t"] + 150,
            issued=r["t"],
            identity=identity(r),
            answer=None,
        )
        reason = f"相邻检查点掉{loss}血" if loss and loss > 0 else f"低血量{r['hp']}"
        self.note(
            r,
            "预案",
            f"{reason}，{due} 备战复核。若再掉血则评估稳场，否则撤销。",
            id=key,
            request=context,
        )

    def reply(self, answer, now=None):
        """Optional offline Codex reply; origin and time are simulation metadata."""
        p, r = self.plan, self.last
        if (
            not p
            or not isinstance(answer, dict)
            or set(answer) != {"game", "id", "at", "advice", "stop"}
        ):
            return False
        if (
            answer["game"] != self.game
            or answer["id"] != p["id"]
            or p["id"] in self.used
        ):
            return False
        at = r["t"] if now is None else now
        if (
            type(answer["at"]) not in (int, float)
            or not p["issued"] <= answer["at"] <= at <= p["expires"]
        ):
            return False
        if not all(
            isinstance(answer[k], str)
            and 0 < len(answer[k].strip())
            and len(answer[k]) <= 200
            for k in ("advice", "stop")
        ):
            return False
        self.used.add(p["id"])
        p["answer"] = answer.copy()
        self.note(dict(r, t=at), "收到研判", "保存至目标备战窗口再核实", id=p["id"])
        return True

    def review(self, r, loss):
        p = self.plan
        if r["stage"] != p["due"] or loss is None:
            return self.close_plan(r, "回合不连续")
        if loss <= 0:
            return self.close_plan(r, "血量未继续下降，取消额外投入建议")
        if r["seconds"] is None or r["seconds"] <= 5:
            return self.close_plan(r, "倒计时不明或剩余时间不足，跳过复杂调整")
        answer = p["answer"]
        if identity(r) != p["identity"]:
            self.note(
                r,
                "重算",
                "等级、路线、强化、主力或装备变化，放弃原有具体建议",
                id=p["id"],
            )
            answer = None
        urgent = r["hp"] <= 25
        cap = min(15, max(0, r["gold"] - (5 if urgent else 20)))
        idea = answer["advice"] if answer else local_advice(r)
        stop = answer["stop"] if answer else "已有可用提升或关键身份不确定就停"
        if r["stage"].endswith("-7"):
            cap = 0
            budget = "优先核对野怪轮掉落，再定下阶段投入"
        else:
            budget = f"试算上限{cap}金，含购牌" if cap else "不建议额外付费搜牌"
        self.note(
            r,
            "紧急复核" if urgent else "稳场复核",
            f"又掉{loss}血。{idea}。{budget}。{stop}。",
            id=p["id"],
            cap=cap,
            source="会话意见" if answer else "本地规则",
            checks=staff(r),
        )
        self.plan = None

    def finish(self):
        if self.plan:
            self.close_plan(self.last, "录像样本结束，未到有效复核点")
