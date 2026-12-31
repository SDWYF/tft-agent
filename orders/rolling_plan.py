"""Bounded rolling lookahead. Project onto private copies, publish no inputs.

Only dependency-identical specialist results may be reused. All timing,
scene, cash, ownership and priority checks still run on the actual frame.
"""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import Lock
from time import perf_counter
from collections import Counter

from .engine import insert, equip, CELLS, BENCH, occupancy, UNITS, shop_ok
from .tempo import _valid_job, cost_steps, reconcile
from .tactic_jobs import TACTICS, job_key
from .lineup_track import apply_intent


def _now():
    return perf_counter() * 1000


def transition(state, job):
    """Predict one reversible-in-memory state. Never invent a reroll or drop."""
    s = deepcopy(state)
    k = job["kind"]
    if k not in ("buy", "move", "sell", "level", "equip") or not _valid_job(s, job):
        raise ValueError("只预排确定的买卖、经验和位置变化")
    if k in (s.get("blocked") or ()):
        raise ValueError("该类操作已暂停")
    people = s.setdefault("roster", {})
    if not s.get("roster_verified") and k != "buy":
        raise ValueError("名单未核实")
    if k == "buy":
        if not shop_ok(s["shop"]) or job["cost"] != UNITS[job["name"]]["cost"]:
            raise ValueError("商店或价格变化")
        if s["gold"] - job["cost"] < s.get("reserve", 0):
            raise ValueError("超出预算")
        if s.get("blocked_cells"):
            raise ValueError("存在未定位物体")
        s["gold"] -= job["cost"]
        s["shop"][job["slot"] - 1] = "-"
        if "clear_slots_required" in job and not s.get("roster_verified"):
            if s.get("bench_clear_slots") != job["clear_slots_required"]:
                raise ValueError("备战席空位变化")
            s["bench_clear_slots"] -= 1
        else:
            insert({"pieces": people}, job["name"], reserved=s.get("trial_objects", ()))
    if k == "equip":
        if (
            s.get("mode") != "trial"
            or not job.get("batch_id")
            or len(job["slots"]) != 1
            or (len(s["items"]) >= 10 and not job.get("full_tray"))
        ):
            raise ValueError("等待实际装配反馈")
        if (
            job.get("strip")
            and job["use"] == ["金制装备拆卸器"]
            and len(job["expected_gear"]) == 1
        ):
            s["items"].append(people[job["pos"]]["gear"].pop())
        else:
            equip(
                dict(pieces=people, items=s["items"]),
                dict(dst=job["pos"], name=job["target"], item=job["use"][0]),
            )
    if k == "move":
        a, b = job["src"], job["dst"]
        if b in s.get("trial_objects", ()):
            raise ValueError("备战格已有道具，停止落位")
        if a not in CELLS + BENCH or b not in CELLS + BENCH:
            raise ValueError("位置越界")
        x = people.pop(a)
        if b in people:
            people[a] = people.pop(b)
        people[b] = x
        if occupancy({"pieces": people}) > s["level"]:
            raise ValueError("人口不足")
    if k == "sell":
        if job["name"] in set(s.get("lineup_focus", [])) | set(
            (s.get("plan") or {}).get("core", [])
        ):
            raise ValueError("保护主力")
        people.pop(job["src"])
        s["gold"] += UNITS[job["name"]]["cost"]
    if k == "level":
        xp, cap = s.get("xp"), s.get("xp_needed")
        if not all(type(x) is int for x in (xp, cap)) or not 0 <= xp < cap:
            raise ValueError("经验分母不明")
        after = xp + s.get("xp_gain", 4) * job["xp_clicks"] - cap
        if job.get("bank_xp"):
            if job["xp_clicks"] != 1 or after >= 0 or job["cost"] != 4 or s["gold"] < 4:
                raise ValueError("提前经验预算已变")
            s["xp"] = after + cap
            s["xp_banked"] = True
        elif (
            not 0 <= after < s.get("xp_gain", 4)
            or s["level"] >= 10
            or job["cost"] > s["gold"]
        ):
            raise ValueError("只投影单次升人口")
        else:
            s["level"] += 1
            s["xp"] = after
            s.pop("xp_needed", None)
        s["gold"] -= job["cost"]
    if s.get("roster_verified") and not s.get("blocked_cells"):
        s["bench_clear_slots"] = sum(
            b not in people and b not in s.get("trial_objects", ()) for b in BENCH
        )
    if s.get("seconds_left") is not None:
        s["seconds_left"] -= (
            s.get("step_ms", 5300) * job.get("steps", cost_steps(job)) / 1000
        )
    for key in ("target_points", "pending_changes", "item_receipt", "refresh_done"):
        s.pop(key, None)
    return s


def tag(j):
    return {
        k: j[k]
        for k in ("kind", "slot", "name", "src", "dst", "target", "cost", "xp_clicks")
        if k in j
    }


class Lookahead:
    """One optional CPU worker, one latest branch. A stale branch is discarded."""

    def __init__(self, flow, depth=3):
        self.flow = flow
        self.depth = depth
        self.pool = None
        self.lock = Lock()
        self.key = self.future = None
        self.version = 0
        self.trace = {}
        self.counts = Counter()

    def close(self):
        self.invalidate()
        if self.pool:
            self.pool.shutdown(wait=True, cancel_futures=True)

    def invalidate(self):
        with self.lock:
            self.version += 1
            self.key = None
            self.trace = {}
            if self.future:
                self.future.cancel()
        self.flow.discard_previews()

    def start(self, state, head, *, busy=False, tail=None):
        # An explicit command fixes the branch. Do not speculate past its end.
        key = (
            self.flow.revision,
            repr(tag(head)),
            head.get("batch_id"),
            head.get("batch_step"),
        )
        with self.lock:
            if key == self.key:
                return
            self.key = key
            self.version += 1
            if self.future:
                self.future.cancel()
            if self.pool is None:
                self.pool = ThreadPoolExecutor(1, thread_name_prefix="lookahead")
            self.counts["submitted"] += 1
            self.trace = dict(
                version=self.version,
                first=tag(head),
                started_busy=busy,
                ready=False,
                follow=[],
                preview_only=True,
            )
            self.future = self.pool.submit(
                self._run,
                self.version,
                deepcopy(state),
                deepcopy(head),
                _now(),
                deepcopy(tail),
            )

    def snapshot(self):
        with self.lock:
            return deepcopy(self.trace)

    def _run(self, version, s, j, start, tail):
        steps = []
        cause = "已到预排上限"
        try:
            for index in range(self.depth):
                if j.get("full_tray"):
                    cause = "满栏合成后先读实际补位"
                    break
                s = transition(s, j)
                apply_intent(s)
                if s.get("seconds_left", 20) < 1.2:
                    cause = "剩余时间不足"
                    break
                view = dict(queue=[], shop=[], panel={}, loot={}, owner=None)
                entries = {}
                for name, fn in TACTICS.items():
                    with self.lock:
                        if version != self.version:
                            return
                    part = fn(deepcopy(s))
                    entries[name] = (job_key(name, s), part)
                    view.update(part)
                reconcile(s, view)
                with self.lock:
                    if version != self.version:
                        return
                    self.flow.prime(entries)
                if tail is not None:
                    if index >= len(tail):
                        cause = "已到本批末尾"
                        break
                    j = tail[index]
                    if not _valid_job(s, j):
                        cause = "预估局面已不符合后续指令"
                        break
                elif not view["queue"]:
                    cause = "当前分支无后续动作"
                    break
                else:
                    j = view["queue"][0]
                steps.append(dict(**tag(j), preview=True, requires_recheck=True))
                if j["kind"] not in ("move", "buy", "sell", "level"):
                    cause = "等待实际掉落、装备或新店结果"
                    break
        except (ValueError, KeyError, TypeError, IndexError, AttributeError) as e:
            cause = str(e)
        except Exception as e:
            cause = type(e).__name__ + " " + str(e)
            self.counts["errors"] += 1
        with self.lock:
            if version == self.version:
                self.counts["ready"] += 1
                finished = _now()
                self.trace.update(
                    follow=steps,
                    ready=True,
                    reason=cause,
                    ready_ms=finished,
                    elapsed_ms=round(finished - start, 3),
                )
