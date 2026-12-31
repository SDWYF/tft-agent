"""Temporal, offline trial pickup proposals. No capture or input adapters.

The only input request is the next destination. The other legs are a preview.
Each subsequent observation must independently establish a current target.
"""

from __future__ import annotations

from copy import deepcopy
from math import dist, isfinite
from threading import Lock

import tft
from .sweep import detect_loot, waypoints


def arbitrate(requests, arbiter=None):
    """Pure single-owner selection. No reservation or input is performed."""
    gate = arbiter or {}
    if gate.get("paused") or gate.get("busy") or gate.get("stop_requested"):
        return None
    available = [
        r
        for r in requests
        if r
        and r.get("owner")
        and not r.get("read_only")
        and gate.get("owner") in (None, "", r["owner"])
    ]
    return deepcopy(max(available, key=lambda r: r.get("priority", 0), default=None))


def _point(p):
    return (
        isinstance(p, (list, tuple))
        and len(p) == 2
        and all(
            isinstance(v, (int, float))
            and not isinstance(v, bool)
            and isfinite(v)
            and 0 <= v < limit
            for v, limit in zip(p, (2048, 1152))
        )
    )


def _drops(state):
    return [
        dict(kind=d["kind"], x=d["x"], y=d["y"])
        for d in state.get("drops") or ()
        if isinstance(d, dict)
        and d.get("kind") in ("coin", "blue")
        and d.get("confirmed", True)
        and _point((d.get("x"), d.get("y")))
    ]


def _near(old, new):
    return len(old) == len(new) and all(
        any(
            a["kind"] == b["kind"] and dist((a["x"], a["y"]), (b["x"], b["y"])) < 35
            for b in new
        )
        for a in old
    )


def _clear(pts, avatar, drops, s):
    """Validate external same-frame route previews as well as sweep output."""
    if not isinstance(pts, (list, tuple)) or not 2 <= len(pts) <= 4:
        return False
    occupied = list(s.get("obstacles") or [])
    for x, y in (s.get("loc") or {}).values():
        occupied.extend(
            ((x * 2048 / 852, y * 2.4 + 8, 72), (x * 2048 / 852, y * 2.4 + 67, 73))
        )
    occupied.extend((d["x"], d["y"], 55) for d in drops)
    occupied.append((*avatar, 90))
    top = any(d["kind"] == "blue" and d["y"] < 166 for d in drops)
    prev = avatar
    crossed = False
    for p in pts:
        if not _point(p) or dist(p, prev) < 90:
            return False
        x, y = p
        if not (
            (top and y == 154 and 488 <= x <= 1510)
            or (205 <= y <= 725 and abs(x - 993) <= 393 + (y - 205) * 0.223)
        ):
            return False
        if any(dist(p, (u, v)) <= r for u, v, r in occupied):
            return False
        dx, dy = x - prev[0], y - prev[1]
        for d in drops:
            a, b = d["x"] - prev[0], d["y"] - prev[1]
            t = min(1, max(0, (a * dx + b * dy) / (dx * dx + dy * dy)))
            if (a - t * dx) ** 2 + (b - t * dy) ** 2 <= 80**2:
                crossed = True
        prev = p
    return crossed


class LootAhead:
    """One state machine per ordered sequence, with detached read-only snapshots."""

    def __init__(self):
        self._lock = Lock()
        self._last = -1
        self._stage = None
        self._phase = None
        self._hints = []
        self._seen = -1
        self._empty = None
        self._waiting = False
        self._recent = []
        self._avoid = []
        self._panel_open = False

    def defer(self, now_ms):
        """A higher-priority job won. A proposal is not evidence of movement."""
        with self._lock:
            if self._recent and self._recent[-1][0] == now_ms:
                self._recent.pop()

    def status(self):
        with self._lock:
            return dict(
                read_only=True,
                round=self._stage,
                phase=self._phase,
                now_ms=self._last,
                pending=deepcopy(self._hints),
                input_request=None,
                waiting=self._waiting,
                avoid=deepcopy([p for _, p in self._avoid]),
            )

    def observe(self, s, *, now_ms, frame=None, arbiter=None):
        """Consume one observation. All times belong to a single millisecond clock."""
        if not isinstance(now_ms, (int, float)) or not isfinite(now_ms) or now_ms < 0:
            raise ValueError("观测时间必须是非负毫秒数")
        with self._lock:
            return self._observe(s, now_ms, frame, arbiter or {})

    def _answer(self, decision, reason, delay=None, route=None, request=None):
        return dict(
            decision=decision,
            reason=reason,
            route=deepcopy(route or []),
            next_check_ms=delay,
            input_request=deepcopy(request),
            pending=deepcopy(self._hints),
            read_only=request is None,
        )

    def _observe(self, s, now, frame, gate):
        if now <= self._last:
            return self._answer("review", "out_of_order", 120)
        self._last = now
        if s.get("stop_requested") or gate.get("stop_requested"):
            self._hints.clear()
            self._recent.clear()
            self._avoid.clear()
            self._panel_open = False
            self._waiting = False
            return self._answer("release", "stopped")
        if s.get("stale") or s.get("age_ms", 0) > 360:
            return self._answer("review", "stale", 80)
        stage = s.get("round") or s.get("stage")
        phase = s.get("phase") or "unknown"
        self._avoid = [(expiry, p) for expiry, p in self._avoid if now < expiry]
        carousel = (
            s.get("mode") in ("normal", "standard", "Standard19")
            and tft.tab()["schedule"].get(stage) == "Carousel"
        )
        if phase in ("carousel", "选秀", "result") or s.get("carousel") or carousel:
            self._recent.clear()
            self._hints.clear()
            self._phase = "carousel" if carousel else phase
            self._stage = stage
            self._waiting = False
            self._panel_open = False
            return self._answer("release", "other_scene")
        detail = s.get("detail")
        if s.get("detail_open") or (
            isinstance(detail, dict) and (detail.get("name") or detail.get("open"))
        ):
            # Quarantine the last proposed destination if it produced a
            # detail panel. Never click to close it, or retry under the panel.
            if not self._panel_open:
                point = s.get("detail_point")
                if (
                    not _point(point)
                    and self._recent
                    and now - self._recent[-1][0] < 3500
                ):
                    point = self._recent[-1][3]
                if _point(point):
                    self._avoid.append((now + 12000, list(point)))
                self._panel_open = True
                self._waiting = True
                self._empty = None
                return self._answer("review", "detail_open", 200)
            return self._answer("release", "detail_persistent", 400)
        self._panel_open = False
        if phase == "unknown" and s.get("button") is True and stage:
            phase = "prepare"
        menu = (
            any(s.get(k) for k in ("menu", "choice", "offers", "dragging", "selected"))
            or phase == "choice"
        )
        if phase != self._phase or (stage and self._stage != stage):
            self._waiting = True
            self._empty = None
            self._recent.clear()
        self._stage = stage or self._stage
        self._phase = phase
        self._recent = [r for r in self._recent if now - r[0] < 3500]
        expired = bool(self._hints and now - self._seen > 3500)
        if expired:
            self._hints.clear()
            self._waiting = True
        if menu:
            self._waiting = True
            self._empty = None
            return self._answer("release", "menu", 180)
        # A combat clue only requests another observation. Its coordinates
        # never enter the planner unless detected in a new preparation frame.
        current = dict(s)
        current["obstacles"] = [
            *(s.get("obstacles") or []),
            *[[*p, 115] for _, p in self._avoid],
        ]
        if frame is not None and phase in ("combat", "prepare"):
            current.update(detect_loot(frame, current))
        drops = _drops(current)
        if drops:
            self._hints = deepcopy(drops)
            self._seen = now
            self._waiting = True
            self._empty = None
        if phase == "combat":
            return self._answer(
                "release", "combat_hint" if self._hints else "combat", 250
            )
        if phase != "prepare" or s.get("button") is False or not stage:
            return self._answer("review", "transition", 120)
        if any(
            s.get(k)
            for k in ("occluded", "unit_occluded", "blocked_view", "pending_read")
        ):
            return self._answer("review", "occluded", 120)
        if not drops:
            if self._waiting:
                if self._empty is None:
                    self._empty = now
                if now - self._empty < 780:
                    return self._answer(
                        "review", "expired_hint" if expired else "settling", 160
                    )
            self._hints.clear()
            self._waiting = False
            self._recent.clear()
            return self._answer("release", "clear")
        avatar = current.get("avatar")
        if not _point(avatar):
            return self._answer("review", "avatar_unknown", 120)
        if (
            s.get("paused")
            or gate.get("paused")
            or gate.get("busy")
            or gate.get("owner") not in (None, "", "loot")
        ):
            return self._answer("review", "input_busy", 120)
        if s.get("moving") or gate.get("moving"):
            return self._answer("review", "moving", 120)
        attempts = [
            r for r in self._recent if dist(avatar, r[1]) < 42 and _near(r[2], drops)
        ]
        if attempts and now - attempts[-1][0] < 800:
            return self._answer("review", "await_motion", 150)
        if len(attempts) >= 2:
            return self._answer("review", "no_progress", 400)
        if attempts:
            current["obstacles"] = [
                *(current.get("obstacles") or []),
                [*attempts[-1][3], 95],
            ]
        pts = (
            waypoints(frame, current) if frame is not None else current.get("waypoints")
        )
        if not _clear(pts, avatar, drops, current):
            return self._answer(
                "review", "blocked_route" if not attempts else "repeated_route", 150
            )
        proposal = dict(owner="loot", point=list(pts[0]), priority=100)
        grant = arbitrate([*(gate.get("requests") or []), proposal], gate)
        if grant != proposal:
            return self._answer("review", "input_busy", 120)
        self._recent.append((now, list(avatar), drops, list(pts[0])))
        return self._answer(
            "plan", "alternate" if attempts else "fresh", 120, pts, proposal
        )
