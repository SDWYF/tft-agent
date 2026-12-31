"""Event-driven offline review. The local path never waits for a strategy reply.

The single latest advisory ticket is text-only. Accepting a reply does not
mutate the roster, queue, or any external program. No model, UI or network I/O.
"""

from __future__ import annotations
from copy import deepcopy
import json
from threading import Lock
from time import perf_counter_ns
from uuid import uuid4
from .round_hub import RoundHub
from .tempo import blocked_reason


def _fingerprint(s):
    # A strategic answer is allowed to outlive a countdown tick, never the
    # actual observable conditions on which the answer was based.
    return json.dumps(
        {
            k: v
            for k, v in s.items()
            if k
            not in {
                "seconds_left",
                "step_ms",
                "age_ms",
                "headline",
                "title",
                "activity",
                "kind",
                "label",
                "now_ms",
                "timing",
                "token",
                "observed_ms",
                "frame_id",
                "request_review",
                "avatar",
                "obstacles",
                "waypoints",
                "moving",
                "target_points",
            }
        },
        ensure_ascii=False,
        sort_keys=True,
        default=str,
    )


def _reason(s, r):
    if r.get("hold") or s.get("phase") not in ("combat", "prepare", "choice"):
        return None
    if s.get("request_review"):
        return "请求复盘"
    if s.get("offers") and (r.get("choice") or {}).get("action") == "wait":
        return "强化选项待核实"
    if any(v >= 2 for v in (s.get("failed_gear") or {}).values()):
        return "装备连续未确认"
    if s.get("phase") == "combat":
        book = r.get("book", {})
        if book.get("pivot", {}).get("recommended"):
            return "重估原阵容方向"
        if book.get("routes"):
            return "战斗期核对下一轮路线"
    return None


def advisory_key(s):
    """Only the read-only adviser can reuse a ticket across camera/clock ticks."""
    if not s.get("normal_coordination"):
        return _fingerprint(s)
    transient = {
        "pts",
        "pickup_ms",
        "clock_raw",
        "phase_source",
        "ops",
        "loc",
        "off",
        "drops",
        "drops_verified",
        "free_seats",
        "bench_clear_slots",
        "step_ms",
    }
    return _fingerprint({k: v for k, v in s.items() if k not in transient})


def short_context(s, r):
    """Small first read for the model. Full context remains available on demand."""
    lead = (s.get("plan") or {}).get("core") or s.get("lineup_focus") or []
    roles = [
        (pos, p.get("name"), p.get("stars"), p.get("gear"))
        for pos, p in (s.get("roster") or {}).items()
        if isinstance(p, dict) and (p.get("name") in lead or p.get("gear"))
    ]
    return {
        k: v
        for k, v in dict(
            stage=s.get("stage"),
            phase=s.get("phase"),
            hp=s.get("health"),
            rank=s.get("rank"),
            level=s.get("level"),
            gold=s.get("gold"),
            shop=s.get("shop"),
            core=lead,
            holders=roles,
            human=s.get("human_messages"),
            offers=s.get("offers"),
            items=s.get("items"),
            failed=s.get("failed_gear"),
            next=[j.get("kind") for j in r.get("queue", [])[:3]],
        ).items()
        if v is not None and v != [] and v != {}
    }


def _compact(s, r):
    book = r.get("book", {})
    ref = r.get("reference") or {}
    return dict(
        mode=s.get("mode"),
        human=s.get("human_messages"),
        stage=s.get("stage"),
        level=s.get("level"),
        gold=s.get("gold"),
        health=s.get("health"),
        rank=s.get("rank"),
        alive_count=s.get("alive_count"),
        reference={
            k: ref[k]
            for k in (
                "id",
                "shared",
                "missing",
                "next_add",
                "pending",
                "overlap",
                "handoffs",
            )
            if k in ref
        },
        shop=s.get("shop"),
        offers=s.get("offers"),
        roster=s.get("roster"),
        items=s.get("items"),
        augments=s.get("active_augments") or s.get("augments"),
        routes=[
            {k: p.get(k) for k in ("name", "core", "missing", "target_level")}
            for p in book.get("routes", [])[:2]
        ],
        local_plan=r.get("panel", {}).get("headline"),
        failed=s.get("failed_gear"),
    )


class AdvisoryInbox:
    """Single reader, optional separate consumer of strategy tickets."""

    def __init__(self, *, ttl_ms=8500):
        self.lock = Lock()
        self.ttl = ttl_ms
        self.pending = None
        self.last_key = None
        self.last_offer = None
        self.last_frame = None
        self.last_decision = None
        self.epoch = 0
        self.reply = None
        self.dedupe = set()
        self.requested = 0
        self.rejected = 0
        self.accepted = 0
        self.closed = False

    def close(self):
        with self.lock:
            self.closed = True
            self.pending = self.reply = None

    def ticket(self):
        with self.lock:
            return deepcopy(self.pending)

    def submit(self, answer, *, now_ms=None):
        """Nonbinding note only. Ignore stale, out-of-order and duplicate replies."""
        now = perf_counter_ns() / 1e6 if now_ms is None else now_ms
        with self.lock:
            t = self.pending
            if (
                not t
                or self.closed
                or not isinstance(answer, dict)
                or answer.get("id") != t["id"]
                or not t["issued_ms"] <= now < t["expires_ms"]
                or not isinstance(answer.get("text"), str)
                or not answer["text"].strip()
            ):
                self.rejected += 1
                return False
            self.reply = dict(
                text=answer["text"].strip()[:128],
                id=t["id"],
                received_ms=now,
                elapsed_ms=round(now - t["issued_ms"], 3),
                expires_ms=t["expires_ms"],
            )
            self.pending = None
            self.accepted += 1
            return True

    def invalidate(self):
        with self.lock:
            self.last_key = None
            self.pending = self.reply = None
            self.epoch += 1

    def begin(self, state, now, gate=None):
        key = advisory_key(state)
        switch = (state.get("mode"), state.get("stage"))
        with self.lock:
            if self.last_key != key or blocked_reason(state, gate):
                self.last_key = key
                self.epoch += 1
                self.pending = self.reply = None
            if switch != self.last_offer:
                self.dedupe.clear()
                self.last_offer = switch
            if self.pending and self.pending["expires_ms"] <= now:
                self.pending = None
            if self.reply and self.reply["expires_ms"] <= now:
                self.reply = None

    def publish(self, state, result, now):
        why = _reason(state, result)
        offer = (why, tuple(map(str, state.get("offers") or []))) if why else None
        note_ids = tuple(
            n["id"] for n in state.get("human_messages") or [] if not n.get("reply")
        )
        if why == "装备连续未确认":
            offer = (why, tuple(sorted(state["failed_gear"])))
        request = False
        with self.lock:
            if (
                note_ids
                and not result.get("hold")
                and state.get("phase") in ("prepare", "combat", "choice")
                and ("人工提醒", note_ids) not in self.dedupe
            ):
                why = "人工提醒"
                offer = (why, note_ids)
            if offer and offer not in self.dedupe:
                self.dedupe.add(offer)
                self.requested += 1
                self.pending = dict(
                    id=uuid4().hex,
                    epoch=self.epoch,
                    reason=why,
                    issued_ms=now,
                    expires_ms=now + self.ttl,
                    context=deepcopy(_compact(state, result)),
                    brief=deepcopy(short_context(state, result)),
                    advisory_only=True,
                )
                request = True
            if self.reply:
                result["strategy_note"] = deepcopy(self.reply)
                result["panel"]["adapt"] = "复盘建议  " + self.reply["text"]
            waiting = self.pending is not None
        return request, waiting


class ReviewLane(AdvisoryInbox):
    """Synchronous compatibility path for single-snapshot callers."""

    def __init__(self, hub=None, *, ttl_ms=8500):
        super().__init__(ttl_ms=ttl_ms)
        self.hub = hub if hub is not None else RoundHub()

    def close(self):
        super().close()
        self.hub.close()

    def observe(self, state, *, now_ms=None, frame=None, gate=None):
        begin = perf_counter_ns()
        now = begin / 1e6 if now_ms is None else now_ms
        if self.closed:
            raise RuntimeError("复盘已结束")
        if self.last_frame is not None and now <= self.last_frame:
            return dict(
                queue=[],
                owner=None,
                read_only=True,
                hold="跳过重复或乱序帧",
                event="discard",
                ask=False,
                panel=dict(title="跳过重复或乱序帧"),
            )
        self.last_frame = now
        self.begin(state, now, gate)
        result = self.hub.evaluate(state, now_ms=now, frame=frame, gate=gate)
        done = perf_counter_ns()
        request, waiting = self.publish(state, result, now)
        decision = (
            self.epoch,
            json.dumps(result["owner"], sort_keys=True),
            result.get("hold"),
        )
        if result["owner"]:
            event = "local" if decision != self.last_decision else "same_proposal"
        elif result.get("hold"):
            event = "review"
        elif state.get("phase") not in ("prepare", "choice", "carousel"):
            event = "forecast"
        else:
            event = "observe"
        self.last_decision = decision
        result.update(
            ask=request,
            pending_review=waiting,
            event=event,
            epoch=self.epoch,
            timing=dict(
                local_ms=round((done - begin) / 1e6, 3),
                output_ms=round((perf_counter_ns() - begin) / 1e6, 3),
                requires_strategy_reply=False,
            ),
        )
        return result
