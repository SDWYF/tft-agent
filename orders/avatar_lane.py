"""Normal-board pickup worker. Publishes destinations; never owns a pointer."""

from math import dist, hypot
from collections import Counter
import cv2
import numpy as np
from .sweep import detect_loot
from .combat_window import overlay


def player(frame, health, colour=None):
    # The width of the green fill is a percentage of the full player bar.
    # A trial's three discrete widths are not a standard-match locator.
    if type(health) is not int or not 0 < health <= 100:
        return None
    region = frame[70:753, 320:1730]
    hsv = cv2.cvtColor(region, cv2.COLOR_BGR2HSV)
    # The player tint changes between lobbies. A previous game's hint
    # cannot veto a fully verified border and health width in another colour.
    mask = cv2.inRange(hsv, (60, 54, 80), (93, 255, 255))
    mask |= cv2.inRange(hsv, (137, 100, 85), (159, 255, 255))
    mask |= cv2.inRange(hsv, (97, 72, 108), (112, 197, 255))
    mask |= cv2.inRange(hsv, (113, 125, 136), (122, 225, 255))
    mask |= cv2.inRange(hsv, (19, 135, 127), (29, 240, 246))
    matches = []
    for x, y, w, h, size in cv2.connectedComponentsWithStats(mask)[2][1:]:
        if not (
            10 <= h <= 18
            and abs(w - health * 1.1) <= max(2.5, health * 0.045)
            and size > w * h * 0.78
        ):
            continue
        x = int(x) + 320
        y = int(y) + 70
        # Borders and unfilled bar must be dark, including on a 4-HP bar.
        band = frame[y + 2 : y + h - 2, x - 4 : x + 115]
        if (
            band.size == 0
            or np.median(band[:, :3]) > 96
            or np.median(band[:, -2:]) > 95
        ):
            continue
        if w < 94 and np.median(band[:, int(w) + 7 : 111]) > 74:
            continue
        if np.median(frame[y - 3 : y, x : x + 107]) > 102:
            continue
        if np.median(frame[y - 2 : y + int(h) + 2, x - 23 : x - 5]) > 115:
            continue
        matches.append([x + 55, y + 112])
    return matches[0] if len(matches) == 1 else None


def white_orbs(frame):
    small = cv2.resize(
        frame[126:780, 396:1652], (628, 327), interpolation=cv2.INTER_AREA
    )
    white = cv2.inRange(small, (207, 207, 207), (255, 255, 255))
    white = cv2.morphologyEx(white, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    points = []
    for x, y, w, h, n in cv2.connectedComponentsWithStats(white)[2][1:]:
        if not (
            19 <= w <= 42 and 19 <= h <= 42 and abs(w - h) <= 5 and n < w * h * 0.69
        ):
            continue
        i, j = round(x + w / 2), round(y + h / 2)
        patch = white[y : y + h, x : x + w]
        yy, xx = np.ogrid[:h, :w]
        rr = ((xx - w / 2) / w) ** 2 + ((yy - h / 2) / h) ** 2
        rim = patch[(rr > 0.135) & (rr < 0.262)]
        if np.mean(rim > 0) < 0.52 or np.mean(patch[rr < 0.08] > 0) > 0.58:
            continue
        if np.mean(small[j - 5 : j + 5, i - 5 : i + 5]) > 204:
            continue
        points.append(dict(kind="white", x=396 + i * 2, y=126 + j * 2))
    return points


def plausible(frame, d):
    x, y = d["x"], d["y"]
    tile = frame[y - 23 : y + 23, x - 23 : x + 23]
    if tile.shape[:2] != (46, 46):
        return False
    b, g, r = cv2.split(tile)
    if d["kind"] == "blue":
        return (
            np.count_nonzero((b > 133) & (g > 182) & (r < 153)) >= 195
            and np.count_nonzero((b > 130) & (g < 158) & (r < 130)) >= 540
            and np.count_nonzero((r > 195) & (b < 100) & (g > 125)) < 180
        )
    if d["kind"] == "coin":
        # Reject projectiles, arena decorations and the bright gold burst
        # over the middle of the board as the combat portal opens.
        return (
            np.count_nonzero((r > 195) & (b < 100) & (g > 125)) >= 370
            and np.count_nonzero((r > 130) & (r > 2 * g.astype(np.uint16)) & (b < 85))
            < 160
            and np.count_nonzero((r > 242) & (b > 130) & (g > 205)) < 140
            and float(r.mean()) < 214
        )
    return d["kind"] == "white"


def scan(frame, raw, health):
    result = detect_loot(frame, raw)
    result["drops"] = [d for d in result["drops"] if plausible(frame, d)]
    # Keep the standard player anchor independent from any enemy avatar.
    result["avatar"] = player(frame, health, raw.get("avatar_colour"))
    result["drops"].extend(white_orbs(frame))
    return result


def zone(s):
    obstacles = [tuple(v) for v in s.get("obstacles", []) if len(v) == 3]
    for x, y in (s.get("loc") or {}).values():
        x, y = round(x * 2048 / 852), round(y * 2.4)
        obstacles.extend([(x, y, 83), (x, y + 67, 90)])
    for drop in s.get("drops") or ():
        obstacles.append((drop["x"], drop["y"], 67))
    return obstacles


def clear(p, obs):
    x, y = p
    return (
        455 <= x <= 1565
        and 151 <= y <= 744
        and not (x < 610 and y < 363)
        and all((x - a) ** 2 + (y - b) ** 2 > (r + 5) ** 2 for a, b, r in obs)
    )


def miss(a, b, d):
    x, y = d["x"] - a[0], d["y"] - a[1]
    u, v = b[0] - a[0], b[1] - a[1]
    t = max(0, min(1, (u * x + v * y) / max(1, u * u + v * v)))
    return hypot(x - u * t, y - v * t)


def next_point(s, targets, avoid):
    a = s["avatar"]
    obs = zone(s) + [(x, y, 108) for x, y in avoid]
    # Evaluate empty perimeter destinations first. If an edge orb cannot
    # be crossed from here, take a flank from which the next leg can do so.
    candidates = [(x, y) for y in (157, 214, 678, 731) for x in range(492, 1561, 68)]
    candidates += [(x, y) for x in (470, 570, 1475, 1550) for y in range(215, 694, 55)]
    pts = [p for p in candidates if dist(a, p) > 105 and clear(p, obs)]

    def score(p):
        value = 0
        for d in targets:
            gap = miss(a, p, d)
            if gap < 68:
                value += (
                    3 if d["kind"] == "blue" else 2 if d["kind"] == "white" else 1
                ) * (1 - gap / 120)
        return value - dist(a, p) / 5000

    if not pts:
        return
    best = max(pts, key=score)
    if score(best) > 0:
        return best
    for d in targets:
        edges = sorted(pts, key=lambda p: dist((d["x"], d["y"]), p))[:12]
        for p in edges:
            if any(miss(p, b, d) < 60 for b in pts if dist(p, b) > 165):
                return p


class AvatarLane:
    def __init__(self):
        self.stage = None
        self.prev = []
        self.motion = None
        self.avoid = []
        self.serial = 0
        self.counts = Counter()
        self.state = "观察掉落"
        self.since = 0
        self.last = -1
        self.after_choice = False
        self.returning = False
        self.parked = False
        self.quiet_since = None

    def issued(self, s, point, now):
        self.motion = (now, s["avatar"], point)
        self.counts["legs"] += 1
        self.state = "行进中，鼠标可交给其他任务"
        self.serial += 1

    def observe(self, s, now):
        if s.get("choice") or s.get("phase") == "choice":
            self.after_choice = True
        if "pickup_ms" in s and s["pickup_ms"] is None:
            if overlay(s, movement=True) or self.stage != s.get("stage"):
                self.prev = []
                self.motion = None
                self.state = "场景切换或输入占用"
            return
        if now <= self.last:
            return
        dt = now - self.last
        self.last = now
        if self.stage != s.get("stage") or dt > 1.1:
            if self.stage != s.get("stage"):
                self.parked = False
                self.returning = str(s.get("stage", "")).endswith("-7")
                self.quiet_since = None
            self.stage = s.get("stage")
            self.prev = []
            self.motion = None
            self.avoid = []
        if (
            overlay(s, movement=True)
            or not s.get("geometry_verified")
            or (s.get("seconds_left") is not None and s["seconds_left"] <= 1)
        ):
            self.prev = []
            self.motion = None
            self.state = "场景切换或输入占用"
            return
        if self.after_choice:
            self.returning = True
            self.parked = False
            self.after_choice = False
        if dt > 0.55:
            self.prev = []
        if not s.get("avatar"):
            self.prev = []
            self.state = "定位小小英雄"
            return
        raw = [
            d
            for d in s.get("drops", [])
            if d.get("kind") in ("blue", "white", "coin")
            and d.get("confirmed", True)
            and not (s.get("stage") == "1-1" and s.get("phase") == "unknown")
        ]
        active = [
            d
            for d in raw
            if any(
                d["kind"] == q["kind"]
                and abs(q["x"] - d["x"]) <= 34
                and abs(q["y"] - d["y"]) <= 34
                for q in self.prev
            )
        ]
        if raw:
            self.quiet_since = None
            self.returning = True
            self.parked = False
        if not raw and not self.prev:
            if self.motion:
                self.counts["cleared"] += 1
            self.motion = None
            self.since = now
            self.state = "当前未见待拾取物"
            if self.quiet_since is None:
                self.quiet_since = now
            if (
                self.returning
                and not self.parked
                and now - self.quiet_since > 0.65
                and s.get("drops_verified")
                and s.get("normal_coordination")
                and not s.get("arrivals")
                and not s.get("pending_merge")
                and not s.get("pending_changes")
            ):
                # Empty perimeter near the spawn pad; never click the augment tower.
                for xy in ((457, 668), (468, 629), (469, 691), (501, 661)):
                    if dist(xy, s["avatar"]) < 130:
                        self.parked = True
                        break
                    if clear(xy, zone(s)):
                        return dict(
                            kind="loot",
                            point=list(xy),
                            park=True,
                            priority=1,
                            reason="空闲回到左下",
                        )
        elif not self.prev:
            self.since = now
        self.prev = raw
        if not active or not s.get("drops_verified"):
            return
        active = [d for d in active if dist(s["avatar"], (d["x"], d["y"])) > 58]
        if not active:
            return
        self.avoid = [(t, p) for t, p in self.avoid if now < t]
        if self.motion:
            t, a, p = self.motion
            elapsed = now - t
            if elapsed < 0.48:
                return
            if dist(a, s["avatar"]) < 24 and elapsed < 0.84:
                return
            if (
                dist(s["avatar"], p) > 85
                and dist(a, s["avatar"]) >= 24
                and elapsed < min(3, 0.48 + dist(a, p) / 338)
            ):
                return
            self.avoid.append((now + 5, p))
            self.motion = None
        if len(self.avoid) >= 4:
            self.state = "目标仍在，暂停重复走位"
            return
        p = next_point(s, active, [q for _, q in self.avoid])
        if p:
            self.state = f"待捡{len(active)}处，沿空地穿过"
            return dict(
                kind="loot",
                point=list(p),
                priority=108 if now - self.since > 1 else 97,
                reason=self.state,
            )
        self.state = "等待空地"


class PickupReader:
    """At most one scan in flight. A covered or changed scene retires its result."""

    def __init__(self):
        from concurrent.futures import ThreadPoolExecutor

        self.pool = ThreadPoolExecutor(1, thread_name_prefix="normal-pickup")
        self.task = None
        self.key = None
        self.generation = 0
        self.errors = 0

    def close(self):
        self.pool.shutdown(wait=True, cancel_futures=True)

    def invalidate(self):
        self.generation += 1
        self.key = None

    def sample(self, frame, raw, health, stage, stamp):
        result = {}
        if self.task:
            if not self.task.done():
                return result
            gen, old, t = self.key or (None, None, stamp)
            if gen == self.generation and old == stage and 0 < stamp - t <= 320:
                try:
                    result = dict(self.task.result(), pts_ms=t)
                except (ValueError, KeyError, cv2.error):
                    self.errors += 1
        self.key = (self.generation, stage, stamp)
        snapshot = {k: raw.get(k) for k in ("mode", "phase", "choice", "off", "loc")}
        snapshot["avatar_colour"] = getattr(self, "colour", None)
        self.task = self.pool.submit(scan, frame, snapshot, health)
        return result
