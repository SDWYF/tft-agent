"""Event-driven, read-only round planning. No desktop, model or input backend.

One producer owns the observation ledger. Workers compute independent proposals
outside the condition lock. Only the arbiter publishes a versioned snapshot.
"""

from __future__ import annotations
from collections import Counter, deque, OrderedDict
from copy import deepcopy
from math import isfinite
from threading import Condition, Thread
from .handoff import worker_order
from time import perf_counter_ns
from .briefing import combine
from .loot_ahead import LootAhead
from .review_lane import AdvisoryInbox, _fingerprint
from .round_hub import panel_for
from .round_memory import RoundMemory
from .tempo import blocked_reason, purchase_issue, purchase_window, shortlist


def clock_ms():
    return perf_counter_ns() / 1e6


class RoundFlow:
    """One session. At most one running and one *latest* job per speciality."""

    def __init__(self, *, workers=2, jobs=None, key=None, ledger=None, live_view=False):
        if jobs is None:
            from .tactic_jobs import TACTICS, job_key

            jobs, key = TACTICS, job_key
        if ledger is None:
            from .reaction_feedback import FeedbackLedger

            ledger = FeedbackLedger()
        if type(workers) is not int or not (1 <= workers <= len(jobs)):
            raise ValueError("并发数应在 1 和任务类别数之间")
        self.cv = Condition()
        self.ledger = ledger
        self.live_view = live_view
        self.memory = RoundMemory()
        self.refreshed = set()
        self.strategy = AdvisoryInbox()
        self.loot = LootAhead()
        self.scout_focus = {}
        self.jobs = dict(jobs)
        self.key = key or (lambda name, s: _fingerprint(s))
        self.queued, self.active, self.cache = {}, {}, {}
        self.previews = OrderedDict()
        self.wanted, self.parts, self.errors = {}, {}, {}
        self.hold = "等待首帧"
        self.closed = False
        self.last_pts = -1
        self.last_ingest = self.started = clock_ms()
        self.state = self.gate = {}
        self.version = self.revision = self.fence = 0
        self.signature = None
        self.counts = Counter()
        self.history = deque(maxlen=512)
        self.receipts = deque(maxlen=256)
        self.receipt_seq = 0
        self.latest = {}
        self.samples = {}
        self.threads = [
            Thread(target=self._work, daemon=True, name=f"round-job-{i}")
            for i in range(workers)
        ]
        for t in self.threads:
            t.start()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def close(self):
        with self.cv:
            if self.closed:
                return
            self.closed = True
            self._stop("已关闭")
            self.strategy.close()
        for t in self.threads:
            t.join(timeout=0.25)

    def _stop(self, reason):
        self.previews.clear()
        if self.hold != reason or self.signature is not None:
            self.fence += 1
            self.version += 1
            self.revision += 1
            self.strategy.invalidate()
        self.hold = reason
        self.signature = None
        self.queued.clear()
        self.wanted.clear()
        self.parts.clear()
        self.errors.clear()
        self.latest = {}
        self.samples = {}
        self.cv.notify_all()

    def discard_previews(self):
        with self.cv:
            self.previews.clear()

    def prime(self, entries):
        """Cache only pure job outputs, never the future state or dispatch objects."""
        from .tactic_jobs import TACTICS

        with self.cv:
            if self.closed or self.hold or self.jobs != TACTICS:
                return
            for name, (key, part) in entries.items():
                self.previews[(name, key)] = part
            while len(self.previews) > 9:
                self.previews.popitem(last=False)

    def suspend(self, reason="等待连续稳定帧"):
        """Invalidate even if a transient unknown frame yields no stable event."""
        with self.cv:
            if not self.closed:
                self._stop(reason)

    def _stale(self):
        return clock_ms() - self.last_ingest + (self.state.get("age_ms") or 0) > 360

    def expect(self, action, pts_ms, version):
        """Bind one recorded action to exactly the snapshot it was observed on."""
        with self.cv:
            if (
                self.closed
                or self.hold
                or self._stale()
                or version != self.version
                or self.ledger.pending
                or pts_ms < self.last_pts
                or (
                    (action.get("op") or action.get("kind")) == "buy"
                    and ("window" in action or self.state.get("clock_required"))
                    and purchase_issue(self.state, action)
                )
            ):
                return False
            if not self.ledger.expect(deepcopy(action), pts_ms):
                return False
            self._stop("等待历史操作回执")
            return True

    def _record(self, s, pts_ms):
        receipts = self.ledger.observe(s, pts_ms)
        for r in receipts:
            self.receipt_seq += 1
            r.update(seq=self.receipt_seq, pts_ms=pts_ms)
            self.receipts.append(deepcopy(r))
        return receipts

    def observe(self, state, *, pts_ms=None, gate=None, fixture=None):
        """Submit a *stable* structured observation. No worker join on this path."""
        now = clock_ms()
        pts_ms = now if pts_ms is None else pts_ms
        if type(pts_ms) not in (float, int) or not isfinite(pts_ms) or pts_ms < 0:
            raise ValueError("观测时刻必须是非负毫秒数")
        s, gate = deepcopy(state), deepcopy(gate or {})
        if s.get("mode") not in ("normal", "trial"):
            raise ValueError("需区分普通局和试炼")
        with self.cv:
            if self.closed:
                raise RuntimeError("复盘已结束")
            if pts_ms <= self.last_pts:
                self.counts["out_of_order"] += 1
                return dict(
                    event="discard", read_only=True, queue=[], owner=None, receipts=[]
                )
            self.last_pts = pts_ms
            self.last_ingest = now
            self.counts["observations"] += 1
            reason = blocked_reason(s, gate)
            if not reason and s.get("market_only") and s.get("phase") == "unknown":
                receipts = self._record(s, pts_ms)
                self._stop("阶段待核，仅记录可能成交")
                return self._view(receipts)
            partial = bool(
                s.get("mode") == "normal"
                and s.get("normal_coordination")
                and s.get("phase") == "unknown"
                and s.get("ops", {}).get("forecast")
            )
            if (
                s.get("phase") not in ("prepare", "combat", "choice", "carousel")
                and not partial
            ):
                reason = reason or "等待明确阶段"
            if not s.get("stage") or s.get("needs_recheck"):
                reason = reason or "等待确认变化"
            if reason:
                self._stop(reason)
                return self._view()
            receipts = self._record(s, pts_ms)
            if any(r["status"] in ("uncertain", "rejected") for r in receipts):
                self._stop("历史操作结果不符，等待下一次完整观测")
                return self._view(receipts)
            if self.ledger.pending:
                self._stop("等待历史操作回执")
                return self._view(receipts)
            # Recorded evidence must never contain the evaluator's fake board.
            if fixture:
                for k in (
                    "set",
                    "patch",
                    "route_id",
                    "roster",
                    "health",
                    "rank",
                    "items",
                    "active_augments",
                    "request_review",
                    "step_ms",
                ):
                    if k in fixture and k not in s:
                        s[k] = deepcopy(fixture[k])
            if type(s.get("refresh_done")) is int and s["refresh_done"] in (1, 2, 3):
                self.refreshed.add((s["stage"], s["refresh_done"]))
            flags = s.get("can_refresh")
            if (
                isinstance(flags, (list, tuple))
                and len(flags) == 3
                and all(type(x) is bool for x in flags)
            ):
                s["can_refresh"] = [
                    x and (s["stage"], i) not in self.refreshed
                    for i, x in enumerate(flags, 1)
                ]
            s.setdefault("xp", None)
            s.setdefault("shop", [])
            s.setdefault("roster", {})
            if not ("item_age_rounds" in s and "failed_gear" in s):
                memory = self.memory.update(
                    s["stage"],
                    s.get("items"),
                    s["roster"],
                    receipt=s.get("item_receipt"),
                    visible=s.get("items") is not None,
                )
                for k, v in memory.items():
                    s.setdefault(k, v)
            if any(s.get(k) is None for k in ("level", "health", "gold")) or (
                not s.get("roster") and s.get("roster_verified") is not True
            ):
                self._stop("仅记录变化，等待名单、血量、等级和金币")
                return self._view(receipts)
            if s.get("rivals") or s.get("loss_age_ms") is not None:
                from .strategy_refs import context

                s = context(s)
            mark = (
                _fingerprint(s),
                s.get("seconds_left"),
                s.get("step_ms"),
                s.get("clock_required"),
                s.get("equip_steps"),
                s.get("request_review"),
                s.get("avatar"),
                s.get("obstacles"),
                s.get("waypoints"),
                s.get("moving"),
                s.get("target_points"),
                gate,
            )
            if (
                self.signature == mark
                and not s.get("drops")
                and not self.pickup.get("pending")
            ):
                self.counts["reuse"] += 1
                self.state["age_ms"] = s.get("age_ms", 0)
                return self._view(receipts)
            self.hold = None
            self.state, self.gate = s, gate
            self.started = now
            self.revision += 1
            self.signature = mark
            self.strategy.begin(s, now, gate)
            self.parts, self.errors = {}, {}
            self.samples = dict(
                revision=self.revision,
                pts_ms=pts_ms,
                workers_ms={},
                hits=[],
                precomputed=[],
                elapsed_ms={},
            )
            self.history.append(self.samples)
            self.counts["revisions"] += 1
            self.wanted = {}
            self.counts["coalesced"] += len(self.queued)
            self.queued.clear()
            for name in worker_order(self.jobs, s) if self.live_view else self.jobs:
                k = (self.fence, self.key(name, s))
                self.wanted[name] = k
                if name in self.cache and self.cache[name][0][1] == k[1]:
                    self.parts[name] = self.cache[name][1]
                    self.counts["hits"] += 1
                    self.samples["hits"].append(name)
                elif (name, k[1]) in self.previews:
                    part = self.previews.pop((name, k[1]))
                    self.parts[name] = part
                    self.cache[name] = (k, part)
                    self.counts["precomputed"] += 1
                    self.samples["precomputed"].append(name)
                elif self.active.get(name) != k:
                    self.queued[name] = k
            self.counts["peak_waiting"] = max(
                self.counts["peak_waiting"], len(self.queued)
            )
            snap = dict(s, round=s["stage"], choice=s.get("choice") or s.get("offers"))
            if s["mode"] == "normal" and not s.get("geometry_verified"):
                snap.update(waypoints=[], button=False)
            self.pickup = self.loot.observe(snap, now_ms=pts_ms, arbiter=gate)
            self._publish()
            self.samples["submit_ms"] = round(clock_ms() - now, 3)
            self.cv.notify_all()
            return self._view(receipts)

    def _work(self):
        while True:
            with self.cv:
                self.cv.wait_for(
                    lambda: self.closed
                    or any(n not in self.active for n in self.queued)
                )
                if self.closed:
                    return
                name = next(n for n in self.queued if n not in self.active)
                k = self.queued.pop(name)
                self.active[name] = k
                source = self.state
                self.counts["peak_active"] = max(
                    len(self.active), self.counts["peak_active"]
                )
            start = clock_ms()
            try:
                value = self.jobs[name](deepcopy(source))
                if not isinstance(value, dict):
                    raise ValueError("战术结果应为字典")
                err = None
            except Exception as exc:
                err = f"{type(exc).__name__} {exc}"
            cost = round(clock_ms() - start, 3)
            with self.cv:
                self.active.pop(name)
                self.cv.notify_all()
                if self.closed:
                    return
                if self.wanted.get(name) != k:
                    self.counts["obsolete"] += 1
                    continue
                self.samples["workers_ms"][name] = cost
                if err:
                    self.errors[name] = err
                    self.counts["failed"] += 1
                else:
                    self.cache[name] = (k, value)
                    self.parts[name] = value
                try:
                    self._publish()
                except Exception as exc:
                    self.counts["failed"] += 1
                    self._stop(f"复核调度结果 {type(exc).__name__} {exc}")

    def _publish(self):
        s = self.state
        r = dict(loot=self.pickup, shop=[], owner=None, queue=[], read_only=True)
        for name in self.jobs:
            if name in self.parts:
                r.update(self.parts[name])
        # A missing market evaluation cannot justify clearing a bench slot.
        if "market" not in self.parts:
            r["book"] = {"unknown_slots": True}
        if s.get("carousel") and "market" in self.parts and "gear" in self.parts:
            from .carousel import plan as spin

            r["carousel"] = spin(
                dict(s, top_items=r.get("top_items", []), policy=r["book"]["policy"])
            )
        r["panel"] = panel_for(s, r)
        combine(s, r, self.gate)
        if r["loot"].get("input_request") and (r["owner"] or {}).get("owner") != "loot":
            self.loot.defer(self.last_pts)
            r["loot"] = dict(
                r["loot"],
                input_request=None,
                read_only=True,
                decision="review",
                reason="deferred",
            )
        if "market" in self.parts:
            ref = r.get("reference") or {}
            self.scout_focus = dict(
                target_traits=dict(ref.get("traits", {})),
                core=list(ref.get("carries", [])),
            )
        self.version += 1
        for i, j in enumerate(r["queue"]):
            j.update(
                revision=self.revision,
                version=self.version,
                requires_recheck=True,
                preview=i != 0,
            )
        complete = len(self.parts) + len(self.errors) == len(self.jobs)
        if not self.parts and not r["owner"]:
            r["panel"].update(title="等待首个战术结果")
        if self.parts and not self._stale():
            # Keep the cached panel free of temporary text. The snapshot
            # attaches the note only while the advisory ticket is valid.
            adapt = r["panel"].get("adapt")
            self.strategy.publish(s, r, clock_ms())
            r["panel"]["adapt"] = adapt
        t = round(clock_ms() - self.started, 3)
        timing = self.samples["elapsed_ms"]
        if self.parts:
            timing.setdefault("first_result", t)
        if r["owner"]:
            timing.setdefault("first_proposal", t)
        if complete:
            timing.setdefault("settled", t)
        self.latest = dict(
            reference=r.get("reference"),
            reference_status=((r.get("book") or {}).get("guide") or {}).get("status"),
            standings_risk=(r.get("book") or {}).get("standings_risk", False),
            queue=r["queue"],
            owner=r["owner"],
            panel=r["panel"],
            pending=[
                n for n in self.jobs if n not in self.parts and n not in self.errors
            ],
            ready=sorted(self.parts),
            errors=self.errors,
            complete=complete,
        )
        if self.live_view:
            if s.get("normal_coordination"):
                # No worker is required to publish at the same instant as its peers.
                # A combined queue may start with an impossible swap on a
                # full board. Re-score the current market independently, never
                # execute a preview that depends on that swap's outcome.
                independent = None
                if (
                    s.get("phase") == "prepare"
                    and "market" in self.parts
                    and not (
                        r.get("queue")
                        and r["queue"][0].get("kind")
                        in ("buy", "level", "roll", "sell")
                    )
                ):
                    only = shortlist(s, self.parts["market"], self.gate)
                    if (
                        only
                        and only[0].get("kind") in ("buy", "level", "roll")
                        and not only[0].get("preview")
                    ):
                        independent = dict(only[0], independent_market=True)
                        if independent["kind"] == "buy":
                            independent["window"] = purchase_window(s, independent)
                from .market_lane import snapshot as market_snapshot

                self.latest.update(
                    market_frame=market_snapshot(s, r["book"])
                    if "market" in self.parts
                    else None,
                    independent_market=independent,
                    position=r.get("position"),
                    current_buys=[
                        dict(j, kind="buy", window=purchase_window(s, j))
                        for j in r.get("shop", ())
                        if j.get("action") == "buy" and not j.get("preview")
                    ],
                    allocations=r.get("allocations", []),
                    combat_shop=r.get("combat_shop", []),
                    sale=r.get("sale"),
                )
                if s.get("phase") == "unknown":
                    r["panel"]["title"] = "按可见信息更新预算，站位等备战"
            for k in (
                "shop",
                "choice",
                "endgame",
                "gear_summary",
                "top_items",
                "equipment",
            ):
                if k in r:
                    self.latest[k] = r[k]

    def _view(self, receipts=()):
        reason = self.hold or ("观测已过期" if self._stale() else None)
        result = dict(
            revision=self.revision,
            version=self.version,
            receipt_cursor=self.receipt_seq,
            read_only=True,
            receipts=deepcopy(list(receipts)),
            hold=reason,
        )
        if reason:
            result.update(
                queue=[],
                owner=None,
                pending=[],
                event="review",
                panel={"title": reason},
            )
        else:
            result.update(deepcopy(self.latest))
            result["event"] = "settled" if result["complete"] else "partial"
            result["timing"] = deepcopy(self.samples)
            result["review_request"] = self.strategy.ticket()
            if (
                result["review_request"]
                and result["review_request"]["expires_ms"] <= clock_ms()
            ):
                result["review_request"] = None
            if self.strategy.reply and self.strategy.reply["expires_ms"] > clock_ms():
                result["panel"]["adapt"] = "复盘建议  " + self.strategy.reply["text"]
                result["strategy_note"] = deepcopy(self.strategy.reply)
        return result

    def first(self, submitted, *, budget_ms=8.0):
        """Take a usable result without joining slow workers or waiting for strategy.

        Allow a short arbitration window so a cheap movement cannot beat an
        immediately available merge on thread scheduling alone. Reuse the
        evidence from the original frame, never manufacture another observation.
        """
        if (
            submitted.get("hold")
            or submitted.get("complete")
            or submitted.get("event") == "discard"
        ):
            return submitted
        deadline = clock_ms() + max(0, min(budget_ms, 15))
        with self.cv:
            while (
                not self.closed
                and not self.hold
                and submitted["revision"] == self.revision
            ):
                if self.latest.get("complete") or self._stale():
                    break
                now = clock_ms()
                if self.latest.get("market_frame") and self.state.get(
                    "normal_coordination"
                ):
                    # A completed market decision can run while other workers are outstanding.
                    break
                if self.latest.get("owner"):
                    deadline = min(deadline, now + 1.0)
                if now >= deadline:
                    break
                self.cv.wait(timeout=(deadline - now) / 1000)
            if self.revision != submitted["revision"]:
                return dict(
                    event="discard",
                    queue=[],
                    owner=None,
                    read_only=True,
                    hold="观测已被后续局面替代",
                    panel={},
                )
            return self._view(submitted.get("receipts", ()))

    def snapshot(self, after_receipt=None):
        with self.cv:
            view = self._view()
            if after_receipt is not None:
                if (
                    type(after_receipt) is not int
                    or not 0 <= after_receipt <= self.receipt_seq
                ):
                    raise ValueError("回执序号不属于当前场次")
                view["receipts"] = deepcopy(
                    [r for r in self.receipts if r["seq"] > after_receipt]
                )
                view["receipt_gap"] = after_receipt < self.receipt_seq - len(
                    self.receipts
                )
            return view

    def scout_targets(self):
        with self.cv:
            return deepcopy(self.scout_focus)

    def reply(self, answer):
        with self.cv:
            return bool(
                not self.hold and not self._stale() and self.strategy.submit(answer)
            )

    def drain(self, timeout=1.0):
        """Offline flush for tests / end-of-file only. Never called between frames."""
        with self.cv:
            return self.cv.wait_for(
                lambda: self.closed or not (self.queued or self.active), timeout
            )
