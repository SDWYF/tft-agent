"""One short, single-stage request. A plan never changes the observed game ledger."""

from copy import deepcopy
from .engine import BENCH, CELLS, ITEMS, UNITS, shop_ok
from .rolling_plan import transition, tag
from .tempo import blocked_reason, purchase_window, OWNERS, cost_steps, _valid_job
from .loot_ahead import arbitrate
from .roster_receipts import stable_shop


def signature(s, market_only=False):
    if market_only:
        return (
            s.get("mode"),
            s.get("stage"),
            s.get("level"),
            s.get("gold"),
            tuple(s.get("shop") or ()),
            s.get("bench_clear_slots"),
        )
    people = s.get("roster") or {}
    return (
        s.get("mode"),
        s.get("stage"),
        s.get("level"),
        s.get("xp"),
        s.get("gold"),
        tuple(s.get("shop") or ()),
        tuple(s.get("items") or ()),
        tuple(sorted(s.get("trial_objects") or ())),
        tuple(
            (
                k,
                p["name"],
                p["stars"],
                None if p.get("gear") is None else tuple(sorted(p["gear"])),
            )
            for k, p in sorted(people.items())
        ),
    )


def ordered_steps(s, request):
    steps = request["steps"]
    if not isinstance(steps, list) or not 1 <= len(steps) <= 6:
        raise ValueError("每批允许一至六个动作")
    if "then" not in request:
        return steps
    rest = request["then"]
    if s.get("mode") != "trial" or not s.get("button") or not s.get("verify_arrival"):
        raise ValueError("仅手动开战的试炼允许连续批次")
    if (
        not isinstance(rest, list)
        or not 1 <= len(rest) <= 2
        or any(not isinstance(part, list) or not 1 <= len(part) <= 6 for part in rest)
    ):
        raise ValueError("仅允许追加一到两组明确指令，每组一到六步")
    return [*steps, *(x for part in rest for x in part)]


def compile_batch(s, request):
    """Preflight even the last step, especially before selling to make room."""
    steps = ordered_steps(s, request)
    # Independent shop purchases do not need to locate an individual bench
    # unit. Require space for every card, and check vacancy after every debit.
    slots = s.get("bench_clear_slots")
    market_only = (
        all(c.get("kind") == "buy" for c in steps)
        and not s.get("verify_arrival")
        and type(slots) is int
        and len(steps) <= slots <= len(BENCH)
    )
    if (
        (not market_only and not s.get("roster_verified"))
        or s.get("own_board") is not True
        or (
            not shop_ok(s.get("shop"))
            and not (
                s.get("mode") == "trial"
                and stable_shop(s.get("shop"))
                and all(cmd.get("kind") in ("move", "equip") for cmd in steps)
            )
        )
    ):
        raise ValueError("先确认己方名单和商店")
    if (
        s.get("phase") != "prepare"
        or blocked_reason(s)
        or s.get("blocked_cells")
        or s.get("offers")
        or s.get("menu")
    ):
        raise ValueError("备战场景待核")
    if type(s.get("gold")) is not int or type(s.get("seconds_left")) not in (
        int,
        float,
    ):
        raise ValueError("余额或时间未知")
    if (
        s.get("roster_verified")
        and type(slots) is int
        and slots
        != sum(
            k not in s["roster"] and k not in s.get("trial_objects", ()) for k in BENCH
        )
    ):
        raise ValueError("视觉空位与名单不符")
    projected = deepcopy(s)
    if market_only:
        projected.setdefault("roster", {})
    plan = []
    new_slot = None
    for i, c in enumerate(steps):
        k, n = c["kind"], c["name"]
        if n not in UNITS:
            raise ValueError("未知棋子")
        board = projected["roster"]
        if k == "buy":
            slot = c["slot"]
            if (
                type(slot) is not int
                or not 1 <= slot <= 5
                or projected["shop"][slot - 1] != n
            ):
                raise ValueError("商店目标不符")
            merge = (
                sum(p.get("name") == n and p.get("stars") == 1 for p in board.values())
                == 2
            )
            j = dict(kind=k, name=n, slot=slot, cost=UNITS[n]["cost"], merge=merge)
            if market_only:
                j["clear_slots_required"] = projected["bench_clear_slots"]
            if merge and i + 1 < len(steps):
                raise ValueError("合星放在本批末尾，新阵型确认后再排")
        elif k == "equip":
            if projected.get("mode") != "trial":
                raise ValueError("连续指定装备仅限单人试炼")
            pos = c["pos"]
            unit = board.get(pos) or {}
            if (
                pos not in CELLS
                or unit.get("name") != n
                or not unit.get("confirmed", True)
                or not isinstance(unit.get("gear"), list)
            ):
                raise ValueError("持有人或持装未确认")
            item = c["item"]
            slot = projected["items"].index(item) + 1
            j = dict(
                kind=k,
                name=n,
                pos=pos,
                target=n,
                stars=unit["stars"],
                confirmed=True,
                slots=[slot],
                use=[item],
                expected_gear=list(unit["gear"]),
            )
            if item not in ITEMS and item != "金制装备拆卸器":
                raise ValueError("物品无可靠配方")
            if (
                item != "金制装备拆卸器"
                and ITEMS[item]["category"] == "散件"
                and any(ITEMS[g]["category"] == "散件" for g in unit["gear"])
            ):
                from .game_gear import _library
                import tft
                other=next(g for g in unit["gear"] if ITEMS[g]["category"]=="散件")
                result=tft.combine(other,item)["name"]
                if c.get("result")!=result or result not in _library()[0]:
                    raise ValueError("合成需指定正确结果及已验证的成品图标")
                j["result"]=result
            elif c.get("result"):
                raise ValueError("目标散件已改变")
            if len(projected["items"])>=10:
                if len(steps)!=1 or not c.get("result") or "?" in projected["items"]:
                    raise ValueError("满栏只能先完成一件已核实的合成，再读补位物品")
                j["full_tray"]=True
            if item == "金制装备拆卸器":
                if len(unit["gear"]) != 1 or len(projected["items"]) >= 9:
                    raise ValueError("仅测试可明确核实的一件装备回收")
                j["strip"] = True
        elif k in ("move", "sell"):
            src = new_slot if c.get("src") == "@buy" else c["src"]
            if (
                src not in board
                or board[src]["name"] != n
                or not board[src].get("confirmed", True)
            ):
                raise ValueError("来源身份不符")
            j = dict(kind=k, name=n, src=src, stars=board[src]["stars"])
            if k == "move":
                dst = c["dst"]
                if dst not in CELLS + BENCH or src == dst:
                    raise ValueError("格位不合法")
                if dst in board and not board[dst].get("confirmed", True):
                    raise ValueError("对调目标待核实")
                j.update(dst=dst, other=c.get("other"))
            else:
                j.update(expected_price=UNITS[n]["cost"])
        else:
            raise ValueError("其他类型按当前帧单独判断")
        j.update(
            steps=cost_steps(j),
            reason=f"第{i + 1}/{len(steps)}步 · {n}",
            batch_id=request["id"],
            batch_step=i,
        )
        before = signature(projected, market_only)
        post = transition(projected, j)
        if post["seconds_left"] < 1.2:
            raise ValueError("本轮剩余时间不够全部兑现")
        if k == "buy" and not market_only:
            fresh = [b for b in BENCH if b not in board and b in post["roster"]]
            new_slot = fresh[0] if len(fresh) == 1 else None
        plan.append((before, j))
        projected = post
    return plan


class Batch:
    def __init__(self):
        self.id = None
        self.seen = set()
        self.plan = []
        self.index = 0
        self.waiting = None
        self.status = "idle"
        self.reason = ""
        self.until = 0
        self.last_ms = -1

    def _end(self, reason):
        self.status = "cancelled"
        self.reason = reason

    def prepare(self, s, r, request, gate, ms, executor):
        if not request and self.id is None:
            return
        # Explicit batches use a dedicated lane until rearmed. A repeat request
        # cannot start an unrelated action after the final confirmation.
        r["queue"] = []
        r["owner"] = None
        if ms <= self.last_ms:
            return
        self.last_ms = ms
        if request:
            rid = request.get("id") if isinstance(request, dict) else None
            if type(rid) is not str or not rid or len(rid) > 100:
                raise ValueError("需提供本场唯一的批次号")
            if rid not in self.seen:
                self.seen.add(rid)
                if (
                    self.status in ("running", "waiting")
                    or executor.get("busy")
                    or executor.get("pending")
                ):
                    self._end("有未完成事务，拒绝覆盖")
                    return
                self.id = rid
                self.index = 0
                self.plan = []
                self.waiting = None
                self.reason = ""
                try:
                    self.plan = compile_batch(s, request)
                    self.until = ms + (s["seconds_left"] - 1.2) * 1000
                    self.status = "running"
                except (
                    ValueError,
                    KeyError,
                    TypeError,
                    AttributeError,
                    IndexError,
                ) as exc:
                    self._end(str(exc))
        if self.status not in ("running", "waiting"):
            return
        expected_pick = self.waiting is not None and self.plan[self.index][1][
            "kind"
        ] in ("move", "sell")
        check = dict(s, selected=False, dragging=False) if expected_pick else s
        if (
            not s.get("stage")
            or s["stage"] != self.plan[0][0][1]
            or s.get("phase") != "prepare"
            or s.get("own_board") is not True
            or s.get("offers")
            or s.get("menu")
            or s.get("focused") is False
            or s.get("user_takeover")
            or ms >= self.until
            or blocked_reason(check, gate)
            or r.get("error")
        ):
            self._end("场景、输入权或时间变化")
            return
        # Stage the next job on its own new observation. The execution lane
        # still owns the preceding job until its second confirmation arrives.
        # It can retire that job and take the staged successor on the SAME frame.
        i = self.index + int(self.waiting is not None)
        if i >= len(self.plan):
            return
        before, j = self.plan[i]
        if j["kind"] == "equip" and j["pos"] in (s.get("unsettled_cells") or ()):
            return
        market_only = "clear_slots_required" in j
        if (
            (not market_only and not s.get("roster_verified"))
            or (market_only and type(s.get("bench_clear_slots")) is not int)
            or s.get("pending_merge")
            or s.get("needs_recheck")
            or s.get("blocked_cells")
            or r.get("hold")
        ):
            return
        if signature(s, market_only) != before:
            if self.waiting is not None:
                return
            self._end("当前观测与预排不同，丢弃未执行步骤")
            return
        if j["kind"] in (s.get("blocked") or ()) or not _valid_job(s, j):
            self._end("来源、位置或操作条件已变化")
            return
        if j["kind"] == "sell" and j["name"] in set(s.get("lineup_focus") or ()) | set(
            (s.get("plan") or {}).get("core", ())
        ):
            self._end("待售卡成为核心")
            return
        if j["kind"] == "buy" and s["gold"] - j["cost"] < s.get("reserve", 0):
            self._end("预算变化")
            return
        if (
            s.get("seconds_left") is None
            or s["seconds_left"] < 1.2 + j["steps"] * s.get("step_ms", 5300) / 1000
        ):
            self._end("时间不足")
            return
        head = deepcopy(j)
        if j["kind"] == "buy":
            head["window"] = purchase_window(s, j)
        owner = dict(owner=OWNERS[j["kind"]], priority=100)
        if arbitrate([*((gate or {}).get("requests") or []), owner], gate) != owner:
            return
        r["queue"] = [head] + [
            dict(tag(x), preview=True) for _, x in self.plan[i + 1 :]
        ]
        r["owner"] = owner
        r["panel"]["title"] = head["reason"]

    def finish(self, execution):
        for e in execution.get("events", []):
            if self.status not in ("running", "waiting"):
                break
            if e["status"] in (
                "blocked",
                "failed",
                "timeout",
                "cancelled",
                "paused",
                "mismatch",
            ):
                self._end(e["status"] + " " + str(e.get("scope", "")))
            elif e["status"] == "accepted":
                self.waiting = e["revision"]
                self.status = "waiting"
            elif e["status"] == "confirmed" and e["revision"] == self.waiting:
                self.index += 1
                self.waiting = None
                self.status = "done" if self.index == len(self.plan) else "running"
        return dict(
            id=self.id,
            status=self.status,
            confirmed=self.index,
            total=len(self.plan),
            next_steps=[tag(j) for _, j in self.plan[self.index :]]
            if self.status in ("running", "waiting")
            else [],
            reason=self.reason,
        )
