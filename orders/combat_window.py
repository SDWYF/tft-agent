"""Current-frame permissions for ordinary games. No client or input API."""

from math import dist
from collections import Counter
import cv2
import numpy as np
import tft
from .engine import UNITS, BENCH, CELLS
from .gear_steward import read_icons
from .tempo import blocked_reason


def carousel(stage):
    return tft.tab()["schedule"].get(stage) == "Carousel"


def overlay(s, *, movement=False):
    if movement and (
        s.get("pending_merge") or s.get("pending_changes") or s.get("needs_recheck")
    ):
        # Waiting for a roster receipt is not pointer ownership. Real selection,
        # modal/inspect windows and active gestures still block walking.
        s = dict(s, pending_merge=False, pending_changes=False, needs_recheck=False)
    return bool(
        blocked_reason(s)
        or s.get("focused") is False
        or s.get("user_takeover")
        or s.get("own_board") is not True
        or s.get("scout_rank") is not None
        or s.get("phase") in ("choice", "result", "carousel")
        or not s.get("stage")
        or any(
            s.get(k)
            for k in (
                "offers",
                "menu",
                "choice",
                "carousel",
                "needs_recheck",
                "in_motion",
            )
        )
        or carousel(s.get("stage"))
    )


class PhaseBridge:
    """A countdown reset after preparation can identify fights even without visible enemies."""

    def __init__(self):
        self.stage = None
        self.last = -1
        self.deadline = None
        self.saw_prepare = False
        self.battle = False
        self.reset = None
        self.confirmed = -1
        self.source = "raw"

    def resolve(self, stage, phase, seconds, ms, *, clear, shop_visible):
        self.source = "raw"
        if ms <= self.last:
            self.source = "out_of_order"
            return "unknown"
        if stage != self.stage or ms - self.last > 2800:
            self.__init__()
            self.stage = stage
        self.last = ms
        if (
            not stage
            or not clear
            or carousel(stage)
            or phase in ("choice", "carousel", "result")
        ):
            self.reset = None
            self.deadline = None
            self.confirmed = -1
            return phase
        timed = type(seconds) is int and 0 <= seconds <= 90
        if phase == "combat":
            self.battle = True
            self.confirmed = ms
            return phase
        if phase == "prepare" and not self.battle:
            self.saw_prepare = True
            self.confirmed = ms
            if timed:
                self.deadline = ms + seconds * 1000
            return phase
        if not shop_visible:
            self.source = "no_shop"
            return "unknown"
        if self.battle:
            # Do not force the board into the next preparation on a single
            # population cue at the end of a fight.
            if (
                timed
                and seconds > 1
                and (
                    ms - self.confirmed < 2200
                    or ms - self.confirmed < 8500
                    and seconds <= 32
                )
            ):
                self.source = "combat_continuity"
                self.confirmed = ms
                return "combat"
            self.source = "transition"
            return "unknown"
        if self.saw_prepare and self.deadline is not None and timed:
            remaining = (self.deadline - ms) / 1000
            if -12 < remaining <= 1.5 and 12 <= seconds <= 40:
                old = self.reset
                self.reset = (seconds, ms)
                if old and 50 <= ms - old[1] <= 650 and 0 <= old[0] - seconds <= 1:
                    self.source = "new_combat_clock"
                    self.confirmed = ms
                    self.battle = True
                    return "combat"
            if (
                0 < ms - self.confirmed <= 520
                and remaining > 3
                and abs(remaining - seconds) <= 1.25
            ):
                self.source = "prepare_continuity"
                return "prepare"
        self.source = "separate_windows"
        return "unknown"


def signature(p):
    return (p.get("name"), p.get("stars"), tuple(p.get("gear") or []))


def seat(f, xy):
    x, y = round(xy[0] * 2048 / 852), round(xy[1] * 2.4) + 64
    a = f[y - 30 : y + 22, x - 25 : x + 25]
    if a.shape[:2] != (52, 50) or a.std() < 14:
        return None
    return cv2.resize(a, (20, 20), interpolation=cv2.INTER_AREA)


def clear_seats(frame):
    """Per-seat counterpart of bench_clear_slots for post-sale evidence."""
    free = []
    for i in range(9):
        x = 439 + 129 * i
        tile = cv2.resize(
            frame[792:856, x - 34 : x + 34], (18, 16), interpolation=cv2.INTER_AREA
        ).astype(np.float32)
        texture = sum(np.abs(np.diff(tile, axis=j)).mean() for j in (0, 1))
        if texture < 11 and tile.std(axis=(0, 1)).max() < 29 and 92 < tile.mean() < 178:
            free.append(f"b{i + 1}")
    return free


class Evidence:
    """Static home roster and live battle coordinates have different lifetimes."""

    def __init__(self):
        self.last = None
        self.stage = None
        self.anchors = {}
        self.positions = {}
        self.age = {}
        self.streak = 0
        self.gear_streak = 0
        self.paid_shop = False
        self.stamp = -1

    def worn(self, before, after, cell):
        """Advance identity after a verified item receipt, then require new stable frames."""
        ref = self.anchors.get(cell)
        xy = after.get("loc", {}).get(cell)
        if (
            before.get("phase") != "combat"
            or after.get("phase") != "combat"
            or self.stage != after.get("stage")
            or not ref
            or not xy
            or ref[0] != signature(before["roster"][cell])
            or dist(xy, ref[1]) > 4
        ):
            return
        new = signature(after["roster"][cell])
        if new[:2] == ref[0][:2]:
            self.anchors[cell] = (new, ref[1], ref[2])
            self.positions.pop(cell, None)
            self.age[cell] = 0

    def update(self, s, frame, now, *, shop_receipt=False):
        s.pop("ops", None)
        s["normal_coordination"] = True
        stage = s.get("stage")
        phase = s.get("phase")
        now = float(now)
        if now <= self.stamp:
            return
        if self.stage != stage or now - self.stamp > 0.9:
            self.stage = stage
            self.anchors.clear()
            self.positions.clear()
            self.age.clear()
            self.streak = self.gear_streak = 0
            self.last = None
        self.stamp = now
        loot = bool(
            s.get("drops_verified")
            and s.get("drops")
            and s.get("avatar")
            and s.get("health") != 0
        )
        if overlay(s) or not s.get("geometry_verified"):
            if loot and s.get("geometry_verified") and not overlay(s, movement=True):
                s["ops"] = dict(loot=True)
            if s.get("own_board") is not True or s.get("scout_rank") is not None:
                self.anchors.clear()
            self.positions.clear()
            self.streak = self.gear_streak = 0
            self.last = None
            return
        shop = tuple(s.get("shop") or ())
        items = tuple(s.get("items") or ())
        key = (stage, shop, s.get("gold"), s.get("level"), items)
        same = bool(self.last and self.last[:4] == key[:4])
        self.paid_shop = shop_receipt or (same and self.paid_shop)
        self.streak = self.streak + 1 if same else 1
        self.gear_streak = (
            self.gear_streak + 1 if self.last and self.last[4] == items else 1
        )
        self.last = key
        live = s.setdefault("loc", {})
        roster = s.get("roster") or {}
        cash = type(s.get("gold")) is int and s["gold"] >= 0
        visible = len(shop) == 5 and sum(n in UNITS or n == "-" for n in shop) >= 4
        clock = s.get("seconds_left")
        if clock is None:
            clock = s.get("clock_raw")
        timed = type(clock) in (int, float) and 2.5 < clock <= 60
        market = bool(
            cash
            and visible
            and type(s.get("level")) is int
            and 1 <= s["level"] <= 10
            and (self.paid_shop or self.streak >= 2)
            and timed
            and (s.get("health") or 0) > 0
        )
        if phase == "combat":
            # Combat hides the bench bars. Recover only the same confirmed
            # single unit at the same location, never by nearest neighbour.
            for pos, (name, xy, ref) in self.anchors.items():
                if (
                    pos not in BENCH
                    or pos in live
                    or pos not in roster
                    or name != signature(roster[pos])
                    or ref is None
                ):
                    continue
                tile = seat(frame, xy)
                if (
                    tile is not None
                    and cv2.matchTemplate(tile, ref, cv2.TM_CCOEFF_NORMED)[0, 0] >= 0.83
                ):
                    live[pos] = xy
        self.positions = {k: v for k, v in self.positions.items() if k in live}
        targets = []
        bench = []
        stable_roster = {
            k: p
            for k, p in roster.items()
            if p.get("name") in UNITS
            and p.get("confirmed", True)
            and p.get("stars") in (1, 2, 3)
            and p.get("gear") is not None
        }
        checks = {}
        if (
            phase == "combat"
            and self.gear_streak >= 2
            and items
            and s.get("tray_visible")
        ):
            checks = read_icons(
                frame,
                live,
                {
                    k: p
                    for k, p in stable_roster.items()
                    if k in CELLS and p.get("gear")
                },
            )
        for pos, p in stable_roster.items():
            xy = live.get(pos)
            if not xy:
                continue
            name = signature(p)
            prior = self.positions.get(pos)
            still = bool(
                prior
                and prior[0] == name
                and dist(xy, prior[1]) <= 2.2
                and now - prior[2] <= 0.49
            )
            self.age[pos] = self.age.get(pos, 0) + 1 if still else 1
            self.positions[pos] = (name, xy, now)
            if phase == "prepare" and still:
                self.anchors[pos] = (name, xy, seat(frame, xy))
            anchor = self.anchors.get(pos)
            if not anchor or anchor[0] != name or dist(xy, anchor[1]) > 4:
                continue
            if pos in BENCH and self.age[pos] >= 2:
                if phase == "prepare":
                    bench.append(pos)
                else:
                    patch = seat(frame, xy)
                    if (
                        patch is not None
                        and anchor[2] is not None
                        and cv2.matchTemplate(patch, anchor[2], cv2.TM_CCOEFF_NORMED)[
                            0, 0
                        ]
                        >= 0.77
                    ):
                        bench.append(pos)
            if pos not in CELLS or self.age[pos] < 3 or phase != "combat":
                continue
            # No moving melee targets. A visually identical holder must still
            # be in its home cell. Require gear identity or a unique body match.
            if UNITS[p["name"]]["stats"]["range"] < 3:
                continue
            if p["gear"]:
                observed = [v["name"] for v in checks.get(pos, ())]
                if Counter(observed) != Counter(p["gear"]):
                    continue
            else:
                patch = seat(frame, xy)
                if (
                    patch is None
                    or anchor[2] is None
                    or cv2.matchTemplate(patch, anchor[2], cv2.TM_CCOEFF_NORMED)[0, 0]
                    < 0.8
                ):
                    continue
            targets.append(pos)
        s["ops"] = dict(
            buy=market,
            roll=bool(
                market
                and phase == "combat"
                and clock > 4
                and (self.paid_shop or self.streak >= 3)
                and s.get("free_seats")
                and all(n in UNITS or n == "-" for n in shop)
            ),
            sell=market
            and phase in ("combat", "prepare")
            and self.streak >= 3
            and bool(bench),
            seats=sorted(bench),
            holders=sorted(targets),
            equip=bool(
                phase == "combat"
                and timed
                and clock > 4
                and targets
                and self.gear_streak >= 2
                and s.get("tray_visible")
                and s.get("health")
                and items
            ),
            loot=loot,
            forecast=bool(cash and visible and s.get("level") and s.get("health")),
        )
        s["phase_source"] = s.get("phase_source", "raw")
