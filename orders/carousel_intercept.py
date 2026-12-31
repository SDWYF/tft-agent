"""Shared draft on normalized 2048x1152 BGR. Offers are advisory until the port acknowledges."""

from collections import Counter, deque
from math import hypot, dist, atan2, sin, cos
from statistics import median
import cv2
import numpy as np
from . import carousel
from .engine import ITEMS, UNITS
from .game_gear import _library, _normalized
from .gear_reader import choices

# Grayscale feature of the eye above a draft item, normal08 2-4 at +10 s.
_EYE = np.frombuffer(
    bytes.fromhex(
        "26232323242223222324242422241a0c0c0a0c0b0c0b0b0a0b0c0b0e19090b090c0a0c0c0a0a0b0b0a0e180a0c0b1020313426120c0c0b0d18090c1436442f465240180b0b0c150b103a4e260e385254441a0b0c16081d4d4d1809152643562a0c0c150a1034502a0b0a1b4c3d160a0e16090d112b4537354338160c0b0e160c0b0c0b1426241b0e0a09090e16100e0a0a0b0a0a0a090c0b0c15"
    ),
    dtype=np.uint8,
).reshape(11, 14)


def icons(f):
    small = cv2.resize(
        cv2.cvtColor(f[84:574, 676:1372], cv2.COLOR_BGR2GRAY),
        (348, 245),
        interpolation=cv2.INTER_AREA,
    )
    corr = cv2.matchTemplate(small, _EYE, cv2.TM_CCOEFF_NORMED)
    yy, xx = np.where(
        (corr > 0.65) & (corr == cv2.dilate(corr, np.ones((13, 13), np.uint8)))
    )
    if len(xx) > 20 or not len(xx):
        return []
    XY = [(int(x * 2 + 690), int(y * 2 + 140)) for x, y in zip(xx, yy)]
    names, refs = _library()
    stack = np.stack(
        [
            cv2.resize(
                f[y + dy - 16 : y + dy + 16, x + dx - 16 : x + dx + 16],
                (16, 16),
                interpolation=cv2.INTER_AREA,
            )
            for x, y in XY
            for dx in (-1, 1)
            for dy in (-2, 0, 2)
        ]
    )
    scores = (
        np.einsum("ij,kj->ik", _normalized(stack), refs)
        .reshape(len(XY), -1, len(names))
        .max(axis=1)
    )
    rows = []
    for (x, y), v in zip(XY, scores):
        name, score, lead = choices(zip(names, v))
        rows.append(dict(x=x, y=y, item=name, score=float(score), margin=float(lead)))
    return rows


# Empirical icon ellipse in both sessions. Convert icons into floor contacts before aiming.
CENTER = (1031, 386)
RATIO = 0.65
FLOOR = (1024, 460)


def angle(c):
    return atan2((c["y"] - CENTER[1]) / RATIO, c["x"] - CENTER[0])


def ring_radius(c):
    return hypot((c["y"] - CENTER[1]) / RATIO, c["x"] - CENTER[0])


def floor(c, omega, sec):
    a = angle(c) + omega * sec
    r = ring_radius(c)
    return (FLOOR[0] + r * cos(a), FLOOR[1] + r * RATIO * sin(a))


def travel(a, b):
    return hypot((a[0] - b[0]) / 302.0, (a[1] - b[1]) / 190.0)


def intercept(avatar, pick, omega, latency_ms=300):
    # Earliest reachable point rather than chasing the item along the ring.
    lead = max(0, min(350, latency_ms)) * 0.001
    for i in range(1, 161):
        t = lead + i * 0.025
        dst = floor(pick, omega, t)
        if travel(avatar, dst) <= t - lead:
            return tuple(map(round, dst)), round(t * 1000)
    return None, None


def bar(frame, hp, last):
    if type(hp) is not int or not 0 < hp <= 100:
        return
    x0, y0 = last or (1024, 760)
    x1 = max(620, x0 - 138)
    y1 = max(115, y0 - 128)
    roi = frame[y1 : min(873, y0 + 126), x1 : min(1440, x0 + 134)]
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    options = []
    for low, hi in [
        ((96, 76, 82), (117, 255, 255)),
        ((135, 107, 79), (157, 255, 255)),
        ((19, 135, 127), (29, 240, 246)),
        ((60, 90, 110), (90, 255, 255)),
        # The 1920x1080 green self bar is centered at hue 55. Keep the
        # existing width, border, location, motion and release checks.
        ((52, 130, 135), (63, 255, 255)),
    ]:
        mask = cv2.inRange(hsv, low, hi)
        for x, y, w, h, n in cv2.connectedComponentsWithStats(mask)[2][1:]:
            if not (
                11 <= h <= 19
                and abs(w - hp * 1.1) <= max(3.0, hp * 0.05)
                and n > w * h * 0.74
            ):
                continue
            x = int(x + x1)
            y = int(y + y1)
            if (
                np.median(frame[y - 4 : y, x : x + 109]) > 96
                or np.median(frame[y + 3 : y + 11, x + 111 : x + 115]) > 108
            ):
                continue
            if hp < 90 and np.median(frame[y + 3 : y + 11, x + w + 5 : x + 108]) > 84:
                continue
            point = (x + 44, y)
            if not last and (abs(point[0] - 1024) > 52 or not 670 <= point[1] <= 837):
                continue
            options.append(point)
    return min(options, key=lambda p: dist(p, (x0, y0)), default=None)


def route(avatar, target, others, omega, latency):
    aim, lead = intercept(avatar, target, omega, latency)
    if aim is None:
        return
    # A near-side player would collide with an intervening unit. Prefer the
    # shorter outside tangent and schedule another read as the avatar moves.
    launch = min(350, max(0, latency)) * 0.001
    for i in range(1, 16):
        t = i / 16
        at = launch + (lead * 0.001 - launch) * t
        p = (avatar[0] + t * (aim[0] - avatar[0]), avatar[1] + t * (aim[1] - avatar[1]))
        if travel(p, floor(target, omega, at)) < 0.29:
            break
        if any(
            travel(p, floor(o, omega, at)) < 0.32
            for o in others
            if (o["x"], o["y"]) != (target["x"], target["y"])
        ):
            side = 1 if aim[0] >= 1024 else -1
            # Tangent is a waypoint, not a pickup. Keep moving around the
            # perimeter if a near-side unit still cuts off the next leg.
            if abs(avatar[0] - 1024) > 235 and avatar[1] < 695:
                waypoint = (1024 + side * 342, round(max(260, min(560, aim[1] + 20))))
            else:
                waypoint = (1024 + side * 323, 660)
            return waypoint, lead, "绕开近侧目标"
    return aim, lead, "直线迎截"


def moving(point, recent, t_ms, omega):
    return any(
        dist(
            (point["x"], point["y"]),
            carousel._predict(
                (q["x"], q["y"]), CENTER, RATIO, omega, (t_ms - h["t_ms"]) / 1000
            ),
        )
        < 15
        for h in recent
        if t_ms - h["t_ms"] >= 400
        for q in h["tracks"]
    )


def geometric_rate(tracks, recent, t_ms):
    # Pairwise consensus among distinct eye markers is independent of item OCR.
    for h in reversed(recent):
        dt = (t_ms - h["t_ms"]) / 1000
        if dt < 0.45 or dt > 0.82:
            continue
        estimates = []
        for r in tracks:
            a = angle(r)
            rates = []
            for q in h["tracks"]:
                da = a - angle(q)
                w = atan2(sin(da), cos(da)) / dt
                if 0.19 < abs(w) < 0.55 and abs(ring_radius(r) - ring_radius(q)) < 24:
                    rates.append(w)
            if len(rates) == 1:
                estimates.append(rates[0])
        if len(estimates) >= 3:
            v = median(estimates)
            if 0.19 <= abs(v) <= 0.55 and median(abs(i - v) for i in estimates) < 0.1:
                return v


def preferences(s, view):
    lineup = view.get("lineup") or {}
    meta = lineup.get("meta") or {}
    fit = next(
        (
            r
            for r in meta.get("pivot") or []
            if r.get("id") and r.get("id") == meta.get("adopted")
        ),
        {},
    )
    ref = view.get("reference") or {}
    goal = (
        (s.get("plan") or {}).get("gear")
        or fit.get("goals")
        or (ref.get("items") if ref.get("status") == "matched" else {})
        or {}
    )
    held = Counter(
        g for p in (s.get("roster") or {}).values() for g in p.get("gear") or []
    )
    picks = []
    if isinstance(goal, dict):
        for vals in goal.values():
            if not isinstance(vals, (list, tuple)):
                continue
            for n in vals:
                if held[n]:
                    held[n] -= 1
                else:
                    picks.append(n)
    picks += carousel._names(view.get("top_items") or s.get("top_items"))
    top = list(dict.fromkeys(n for n in picks if isinstance(n, str) and n in ITEMS))[
        :16
    ]
    bag = [n for n in s.get("items") or [] if n in ITEMS]
    counts = Counter(
        p.get("name") for p in (s.get("roster") or {}).values() if p.get("stars") == 1
    )
    core = set(s.get("lineup_focus") or []) | set((s.get("plan") or {}).get("core", []))
    policy = {
        n: dict(priority=80 if n in core else 0, owned=counts[n])
        for n in core | set(counts)
        if n in UNITS
    }
    return dict(top_items=top, items=bag, policy=policy)


def _blank(reason):
    return dict(
        decision="observe",
        move=None,
        reason=reason,
        primary=None,
        backup=None,
        input_request=None,
        read_only=True,
    )


class DraftTracker:
    """One match, one ring at a time. No inputs except through the caller's arbiter."""

    def __init__(self):
        self.hp = None
        self.pref = dict(top_items=[], items=[], policy={})
        self.stage = None
        self.reset(None)

    def reset(self, stage):
        self.stage = stage
        self.history = deque(maxlen=10)
        self.omegas = deque(maxlen=9)
        self.last_bar = None
        self.barrier = 0
        self.empty = 0
        self.gate = False
        self.sent = 0
        self.last_at = None
        self.last_point = None
        self.target = None
        self.chosen = None
        self.done = False
        self.last_t = -1
        self.lit_since = None
        self.proposed_kind = None
        self.proposed_actor = None
        self.sent_kind = None
        self.sent_actor = None
        self.contact = 0
        self.last_seen = None
        self.blind_frames = 0

    def prime(self, s, view):
        if s.get("mode") != "normal" or s.get("own_board") is False or s.get("stale"):
            return
        if self.stage is not None:
            self.reset(None)
        if type(s.get("health")) is int:
            self.hp = s["health"]
        if (
            view.get("top_items")
            or s.get("top_items")
            or (s.get("plan") or {}).get("gear")
        ):
            self.pref = preferences(s, view)

    def issued(self, point, t_ms):
        self.sent += 1
        self.last_at = t_ms
        self.last_point = tuple(point)
        self.target = self.chosen
        self.sent_kind = self.proposed_kind
        self.sent_actor = self.proposed_actor
        self.contact = 0
        self.last_seen = t_ms

    def observe(self, f, s, t_ms):
        from .combat_window import carousel as is_carousel

        stage = s.get("stage")
        if not (
            s.get("mode") == "normal"
            and is_carousel(stage)
            and isinstance(f, np.ndarray)
            and f.shape == (1152, 2048, 3)
        ):
            return _blank("等待选秀画面")
        if stage != self.stage:
            self.reset(stage)
        if self.done or self.sent >= 5 or self.last_t >= t_ms:
            return _blank("选秀已结束或等待下一帧")
        if (
            s.get("health") == 0
            or s.get("own_board") is False
            or s.get("scout_rank") is not None
            or s.get("focused") is False
            or (s.get("age_ms") or 0) > 340
            or any(
                s.get(k)
                for k in (
                    "paused",
                    "stale",
                    "stop_requested",
                    "dragging",
                    "selected",
                    "menu",
                    "user_takeover",
                    "choice",
                    "offers",
                    "detail_open",
                    "occluded",
                    "picked",
                )
            )
        ):
            return _blank("暂停、已选中或遮挡")
        self.last_t = t_ms
        if type(s.get("health")) is int:
            self.hp = s["health"]
        hp = self.hp
        anchor = bar(f, hp, self.last_bar)
        if anchor:
            self.last_bar = anchor
        floor_glow = float((f[892:964, 962:1086].min(2) > 130).mean())
        seen = icons(f)
        # The fourth-stage ring is wider. Even a weak item match is an
        # obstacle until its trajectory leaves the ring.
        tracks = [x for x in seen if 184 <= ring_radius(x) <= 301]
        stable = [x for x in tracks if x["score"] >= 0.80 and x["margin"] >= 0.09]
        if len(tracks) >= 5 and anchor and anchor[1] > 668 and floor_glow > 0.40:
            if self.lit_since is None:
                self.lit_since = t_ms
            if t_ms - self.lit_since >= 450:
                self.barrier += 1
        elif self.barrier < 2:
            self.lit_since = None
            self.barrier = 0
        # A locked ring changes colour; require the floor glow to vanish twice.
        self.empty = self.empty + 1 if self.barrier >= 2 and floor_glow < 0.19 else 0
        if (
            self.empty >= 2
            and not self.gate
            and anchor
            and anchor[1] >= 650
            and abs(anchor[0] - 1024) < 62
        ):
            self.gate = True
        ring = dict(t_ms=t_ms, center=CENTER, candidates=stable, tracks=tracks)
        recent = [h for h in self.history if 275 <= t_ms - h["t_ms"] <= 1100]
        w = carousel._velocity(dict(ring, history=recent), CENTER, RATIO)
        self.history.append(ring)
        if w is not None and 0.18 <= abs(w) <= 0.61:
            self.omegas.append(w)
        if w is None or not 0.18 <= abs(w) <= 0.61:
            motion = geometric_rate(tracks, recent, t_ms)
            if motion is not None:
                self.omegas.append(motion)
        if not anchor or not tracks or not recent or len(self.omegas) < 2:
            return _blank("等待自身血条和旋转证据")
        omega = median(self.omegas)
        avatar = (anchor[0], anchor[1] + 133)
        # 206–210 ms from observation through the input log, plus movement
        # onset and server sampling. Accept caller measurements when present.
        latency = max(80, min(350, int(s.get("draft_latency_ms") or 300)))
        if self.sent:
            since = t_ms - self.last_at
            remaining = dist(avatar, self.last_point)
            # Reaching the ring edge is necessary but insufficient evidence.
            # Only finish a direct leg when the requested item was nearby.
            if self.sent_kind == "直线迎截":
                near = any(
                    r["item"] == self.target and travel(avatar, floor(r, 0, 0)) <= 0.40
                    for r in stable
                )
                if near:
                    self.contact += 1
                if self.contact and remaining < 60:
                    self.done = True
                    return _blank("接近目标并抵达落点，等回盘核验")
            if since < 230:
                return _blank("等待移动反馈")
        # Remove stationary or kidnapped icons even when they overlap the ellipse.
        candidates = []
        for c in stable:
            if any(
                q["item"] == c["item"]
                and dist(
                    (c["x"], c["y"]),
                    carousel._predict(
                        (q["x"], q["y"]),
                        CENTER,
                        RATIO,
                        omega,
                        (t_ms - h["t_ms"]) / 1000.0,
                    ),
                )
                < 16
                for h in recent
                if t_ms - h["t_ms"] >= 400
                for q in h["candidates"]
            ):
                candidates.append(c)
        if s["stage"].startswith("5-"):
            # A weak template can look like a component at a completed-item draft.
            candidates = [
                r
                for r in candidates
                if ITEMS.get(r["item"], {}).get("category") != "散件"
            ]
        if not candidates:
            self.blind_frames += 1
            if self.gate and self.blind_frames >= 2:
                candidates = [
                    dict(r, item="未辨认装备")
                    for r in tracks
                    if moving(r, recent, t_ms, omega)
                ]
            if not candidates:
                return _blank("等待未被抢走的目标")
        else:
            self.blind_frames = 0
        # Optional independently confirmed current unit observations only.
        for u in s.get("draft_units") or []:
            if u.get("confirmed") and u.get("name") in UNITS and u.get("item"):
                for c in candidates:
                    if (
                        u.get("item") == c["item"]
                        and dist((u["x"], u["y"]), (c["x"], c["y"])) < 18
                    ):
                        c["name"] = u["name"]
        if not self.pref["top_items"] and not self.gate:
            return _blank("等待装备预案")
        scored = []
        for c in candidates:
            pts, why = carousel._priority(
                c,
                self.pref["top_items"],
                Counter(self.pref["items"]),
                self.pref["policy"],
                hp <= 30,
            )
            if pts < 50:
                if c["item"] == "未辨认装备":
                    why = "图标不明，仅按稳定轨迹接近"
                elif ITEMS.get(c["item"], {}).get("category") == "可合成":
                    pts += 45
                    why = "没有首选，优先可直接使用的成装"
                else:
                    pts += 25
                    why = "就近补充可用散件"
            path = route(avatar, c, tracks, omega, latency)
            if path:
                aim, lead, kind = path
                scored.append(
                    (
                        pts
                        - 0.008 * lead
                        - (32 if kind == "绕开近侧目标" else 0)
                        + (12 if c["item"] == self.target else 0),
                        why,
                        aim,
                        lead,
                        kind,
                        c,
                    )
                )
        if not scored:
            return _blank("没有可达目标")
        scored.sort(key=lambda r: -r[0])
        score, why, aim, lead, kind, pick = scored[0]
        out = dict(
            _blank(why),
            omega_rad_s=round(omega, 3),
            lead_ms=lead,
            primary=pick,
            backup=scored[1][-1] if len(scored) > 1 else None,
            avatar=avatar,
            released=self.gate,
            ranking=[
                dict(item=x[-1]["item"], score=round(x[0], 2), ms=x[3], path=x[4])
                for x in scored
            ],
        )
        if not self.gate:
            out.update(decision="wait", reason="等待屏障消失 · " + pick["item"])
            return out
        if self.last_at is not None:
            distance = dist(avatar, self.last_point)
            close = dist(aim, self.last_point) < 50
            if self.sent_kind == "绕开近侧目标" and self.target == pick["item"]:
                # Re-evaluate every incoming frame, without spamming the waypoint.
                if (distance > 90 or close) and (
                    since < 700
                    or self.sent_actor
                    and dist(avatar, self.sent_actor) > 14
                ):
                    return out
            elif self.sent_kind == "直线迎截":
                # The avatar itself occludes the intended icon just before contact.
                # Don't divert the final approach on a one-frame disappearance.
                if any(c["item"] == self.target for c in candidates):
                    self.last_seen = t_ms
                grace = 650 if distance < 60 else 320
                if self.contact or (distance < 115 and t_ms - self.last_seen <= grace):
                    return out
                if (
                    self.target == pick["item"]
                    and kind == "绕开近侧目标"
                    and distance < 175
                ):
                    return out
                if self.target == pick["item"] and close:
                    if (
                        since < 730
                        or distance < 42
                        or self.sent_actor
                        and dist(avatar, self.sent_actor) > 16
                    ):
                        return out
            if close and self.target == pick["item"] and distance < 42:
                return out
        if s.get("input_busy"):
            return out
        # Do not overwrite the issued intent while its command is in flight.
        self.chosen = pick["item"]
        self.proposed_kind = kind
        self.proposed_actor = avatar
        out.update(
            decision="move",
            read_only=False,
            move=list(aim),
            reason=kind + " · " + pick["item"] + " · " + why,
            input_request=dict(owner="carousel", point=list(aim), priority=110),
        )
        return out
