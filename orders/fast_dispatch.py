"""One latest read-only proposal and immediate evidence, without a model wait.

Timestamps for the short-lived proposal are monotonic observation milliseconds.
The optional operator timing dictionary uses UTC epoch milliseconds throughout.
This module does not send input, wait for an adviser, read files or start workers.
"""

from __future__ import annotations

from copy import deepcopy
from math import isfinite
from threading import Condition
from time import perf_counter

from .tempo import OWNERS, blocked_reason, purchase_issue, _valid_job

_SEGMENTS = (
    ("ready_to_read", "proposal_ready_ms", "consumer_read_ms"),
    ("read_to_model", "consumer_read_ms", "model_start_ms"),
    ("model", "model_start_ms", "model_end_ms"),
    ("model_to_input", "model_end_ms", "input_start_ms"),
    ("ready_to_input", "proposal_ready_ms", "input_start_ms"),
    ("input", "input_start_ms", "input_end_ms"),
    ("refresh", "input_end_ms", "refresh_end_ms"),
    ("refresh_to_marker", "refresh_end_ms", "marker_ms"),
    ("marker_to_feedback", "marker_ms", "feedback_ready_ms"),
    ("input_to_feedback", "input_start_ms", "feedback_ready_ms"),
)


def number(x):
    return type(x) in (float, int) and isfinite(x) and x >= 0


def segments(timing):
    """Missing marks stay missing. Totals overlap individual spans."""
    if not isinstance(timing, dict):
        return {}
    stamps = []
    for _, a, b in _SEGMENTS:
        for k in (a, b):
            if k not in stamps:
                stamps.append(k)
    values = [timing[k] for k in stamps if number(timing.get(k))]
    if any(x > y for x, y in zip(values, values[1:])):
        return {}
    return {
        key: round(timing[b] - timing[a], 3)
        for key, a, b in _SEGMENTS
        if number(timing.get(a)) and number(timing.get(b))
    }


def _head(state, display, gate):
    q = display.get("queue") or []
    owner = display.get("owner")
    if not q or not isinstance(owner, dict) or not isinstance(q[0], dict):
        return None
    j = q[0]
    k = j.get("kind")
    if k not in OWNERS or OWNERS[k] != owner.get("owner") or j.get("preview"):
        return None
    if (gate or {}).get("owner") not in (None, "", OWNERS[k]):
        return None
    if any(
        key in owner and owner[key] != j.get(key)
        for key in ("slot", "src", "dst", "pos", "point")
    ):
        return None
    phase = state.get("phase")
    if phase not in {"prepare", "choice", "combat", "carousel"}:
        return None
    if k in ("buy", "sell", "roll", "move", "level", "equip", "reforge"):
        if (
            phase != "prepare"
            or state.get("choice")
            or state.get("offers")
            or state.get("menu")
        ):
            return None
    if k in ("choose", "refresh") and (
        phase not in ("choice", "prepare") or not state.get("offers")
    ):
        return None
    if k == "carousel" and not state.get("carousel"):
        return None
    if k == "loot" and phase not in ("combat", "prepare"):
        return None
    if (
        state.get("mode") == "normal"
        and phase in ("prepare", "choice")
        and not state.get("carousel")
    ):
        left = state.get("seconds_left")
        pace = state.get("step_ms", 5300)
        steps = j.get("steps", 1)
        if (
            not number(left)
            or not number(pace)
            or not number(steps)
            or pace <= 0
            or steps < 1
        ):
            return None
        if left < steps * pace / 1000 + 1.2:
            return None
    if k == "buy" and purchase_issue(state, j):
        return None
    if k in ("buy", "sell", "level", "roll"):
        gold = state.get("gold")
        if not number(gold) or not number(j.get("cost", 0)) or gold < j.get("cost", 0):
            return None
    if not _valid_job(state, j):
        return None
    return {**deepcopy(j), "requires_recheck": True, "preview": False}


def _scope(s, j):
    if j is None:
        return None
    k = j["kind"]
    focus = (s.get("mode"), s.get("stage"), s.get("phase"), k)
    if k in ("buy", "roll", "level", "sell"):
        focus += (
            tuple(s.get("shop") or ()),
            s.get("gold"),
            s.get("level"),
            s.get("xp"),
            s.get("xp_needed"),
        )
    if k in ("move", "sell", "equip", "reforge"):
        roster = s.get("roster") or {}
        focus += (
            tuple(
                (p, repr(roster.get(p)))
                for p in (j.get("src"), j.get("dst"), j.get("pos"))
                if p
            ),
        )
    if k in ("equip", "reforge"):
        focus += (tuple(s.get("items") or ()),)
    if k in ("choose", "refresh"):
        focus += (repr(s.get("offers")), repr(s.get("can_refresh")))
    return focus + tuple(
        repr(j.get(a))
        for a in (
            "slot",
            "slots",
            "name",
            "src",
            "pos",
            "dst",
            "target",
            "point",
            "stars",
            "cost",
            "steps",
        )
    )


def _evidence(s):
    return (
        s.get("stage"),
        s.get("phase"),
        s.get("level"),
        s.get("gold"),
        tuple(s.get("shop") or ()),
    )


def _purchase(old, new):
    """Report only the visible transition, never assumed ownership or star rank."""
    if old is None or old[:3] != new[:3] or old[1] != "prepare":
        return None
    before, after = old[4], new[4]
    if len(before) != 5 or len(after) != 5 or not number(old[3]) or not number(new[3]):
        return None
    changes = [i for i, (a, b) in enumerate(zip(before, after)) if a != b]
    if len(changes) != 1:
        return None
    i = changes[0]
    if (
        before[i] in ("?", "-", None, "")
        or after[i] != "-"
        or not 0 < old[3] - new[3] <= 10
    ):
        return None
    return dict(
        kind="slot_cleared",
        slot=i + 1,
        name=before[i],
        gold_delta=new[3] - old[3],
        target_verified=False,
    )


def _intermediate(old, middle, new):
    """One cursor-obscured slot or one late cash tick, with no third value."""
    if old is None or middle is None or middle[:3] != old[:3]:
        return False
    if len(middle[4]) != 5 or middle[3] not in (old[3], new[3]):
        return False
    return middle != new and all(
        x in (a, b) or (x == "?" and a != b)
        for a, x, b in zip(old[4], middle[4], new[4], strict=True)
    )


def _text(head, feedback):
    if isinstance(feedback, dict):
        if feedback.get("kind") == "slot_cleared" and "slot" in feedback:
            return f"第{feedback['slot']}格已空 · 核实持牌"
        if feedback.get("status") in ("refilled", "removed"):
            return "装备栏变动 · 核对持有人"
    if not head:
        return ""
    tag = {
        "buy": "买入",
        "sell": "清位",
        "level": "升人口",
        "roll": "刷新",
        "move": "换位",
        "choose": "选择",
        "refresh": "换选项",
        "loot": "查掉落",
        "equip": "配装",
        "reforge": "重铸",
        "carousel": "选秀",
        "scout": "侦察",
    }
    j = head
    slot = f"第{j['slot']}格 " if "slot" in j else ""
    return f"{tag.get(j['kind'], '复核')} {slot}{j.get('name', '')} {j.get('target', '')}".strip()[
        :34
    ]


class FastDispatch:
    """Single-slot, one-consumer contract. A take returns advice only.

    Each new observation invalidates stale revisions. Identical proposals
    renew freshness but do not re-arm a prior take. A stale packet read by
    another process must also be checked against expires_ms and revision.
    """

    def __init__(self, *, ttl_ms=360):
        if not number(ttl_ms) or not 0 < ttl_ms <= 360:
            raise ValueError("过期时间须介于 0 和 360 毫秒之间")
        self.ttl = ttl_ms
        self._lock = Condition()
        self._key = self._taken = self._prev = None
        self._prior = None
        self._prior_ms = -1
        self._pts = -1
        self._rev = 0
        self._packet = None

    def observe(
        self,
        state,
        display,
        *,
        now_ms=None,
        feedback=None,
        action=None,
        gate=None,
        timing=None,
    ):
        ms = perf_counter() * 1000 if now_ms is None else now_ms
        if not number(ms):
            raise ValueError("需要递增的非负毫秒数")
        age = state.get("age_ms", 0)
        if age is None:
            age = 0
        stage = state.get("stage")
        head = None
        evidence = None
        try:
            unavailable = (
                not number(age)
                or age >= self.ttl
                or not stage
                or state.get("mode") not in ("normal", "trial")
                or not number(state.get("health"))
                or state.get("health") == 0
                or bool(
                    display.get("error")
                    or display.get("hold")
                    or display.get("needs_recheck")
                    or state.get("needs_recheck")
                )
                or bool(blocked_reason(state, gate))
            )
            if not unavailable:
                head = _head(state, display, gate)
                evidence = _evidence(state)
        except (KeyError, ValueError, TypeError, IndexError, AttributeError):
            unavailable = True
            head = evidence = None
        key = _scope(state, head)
        with self._lock:
            if ms <= self._pts:
                return self._empty("discard", ms)
            receipt = deepcopy(feedback)
            if not receipt and evidence and ms - self._pts <= 640:
                receipt = _purchase(self._prev, evidence)
                if (
                    not receipt
                    and ms - self._prior_ms <= 640
                    and self._prior
                    and self._prev
                ):
                    possible = _purchase(self._prior, evidence)
                    if possible and _intermediate(self._prior, self._prev, evidence):
                        receipt = possible
            self._prior, self._prior_ms = (
                (self._prev, self._pts) if evidence and not receipt else (None, -1)
            )
            self._prev = evidence
            self._pts = ms
            if receipt and head and head["kind"] in ("equip", "reforge"):
                head = key = None
            changed = key != self._key
            # A new landing point can invalidate a preview, but never rearm
            # the receipt of an already consumed equipment proposal.
            if head and head["kind"] == "equip" and self._packet and self._taken != key:
                old_motion = self._packet.get("motion") or {}
                motion = display.get("motion") or {}
                changed = changed or any(
                    old_motion.get(k) != motion.get(k) for k in ("ready", "target_xy")
                )
            if (
                changed
                or self._packet is None
                or not self._packet["expires_ms"] > ms
                or receipt
                or action
            ):
                self._rev += 1
            self._key = key
            if key is not None and key == self._taken:
                head = None
            follow = []
            if head:
                for q in display.get("queue", [])[1:3]:
                    if isinstance(q, dict):
                        follow.append(
                            dict(
                                kind=q.get("kind"),
                                name=q.get("name"),
                                preview=True,
                                requires_recheck=True,
                            )
                        )
            event = (
                "feedback"
                if receipt
                else "proposal"
                if changed and head
                else "same"
                if head
                else "hold"
                if unavailable
                else "observe"
            )
            valid_age = age if number(age) else self.ttl
            self._packet = dict(
                event=event,
                revision=self._rev,
                stage=stage,
                observed_ms=ms,
                age_ms=valid_age,
                expires_ms=ms + self.ttl - valid_age,
                lease_ms=self.ttl - valid_age,
                head=head,
                follow=follow,
                feedback=receipt,
                note=_text(head, receipt),
                read_only=True,
                segments_ms=segments(timing),
            )
            if head and head["kind"] == "equip" and display.get("motion"):
                self._packet["motion"] = deepcopy(display["motion"])
            if changed or receipt or action:
                self._lock.notify_all()
            return deepcopy(self._packet)

    def _empty(self, event, ms):
        return dict(
            event=event,
            revision=self._rev,
            stage=None,
            observed_ms=ms,
            age_ms=0,
            lease_ms=0,
            expires_ms=ms,
            head=None,
            follow=[],
            feedback=None,
            note="",
            read_only=True,
            segments_ms={},
        )

    def _read(self, ms):
        if (
            not number(ms)
            or not self._packet
            or ms < self._pts
            or ms >= self._packet["expires_ms"]
        ):
            return self._empty("expired", ms)
        out = deepcopy(self._packet)
        out.update(
            lease_ms=out["expires_ms"] - ms, age_ms=out["age_ms"] + ms - self._pts
        )
        if self._key and self._key == self._taken and out["head"]:
            out.update(event="consumed", head=None, follow=[], note="")
            out.pop("motion", None)
        return out

    def snapshot(self, *, now_ms=None):
        with self._lock:
            return self._read(perf_counter() * 1000 if now_ms is None else now_ms)

    def wait_for_update(self, revision, *, timeout=0.25):
        """Optional consumer wake-up. Never waits inside observe or on model I/O.

        Use only when observe is called with perf_counter() * 1000 time.
        """
        if not number(timeout) or timeout > 2:
            raise ValueError("消费者等待上限为两秒")
        with self._lock:
            changed = self._lock.wait_for(
                lambda: self._rev != revision, timeout=timeout
            )
            return self._read(perf_counter() * 1000) if changed else None

    def take(self, revision, *, now_ms=None):
        with self._lock:
            out = self._read(perf_counter() * 1000 if now_ms is None else now_ms)
            if type(revision) is not int or revision != self._rev or not out["head"]:
                return None
            self._taken = self._key
            return out
