"""Single-game short-term memory, no game input, no persistent player names."""

from __future__ import annotations
import math
from statistics import median

import cv2
import numpy as np
from .reader import from_panel, strip, empty, y_at


def identity(panel, i, me, viewed):
    # Right-aligned name and central portrait. Do not persist the actual name.
    x = -19 if viewed else 0
    y = y_at(i, me)
    zone = panel[y - 10 : y + 10, 54 + x : 126 + x]
    name = cv2.cvtColor(zone, 6).astype(np.float32)
    name = np.clip(name - 131, 0, 84)
    face = cv2.resize(
        panel[y - 14 : y + 14, 176 + x : 204 + x], (14, 14), interpolation=3
    )
    return name, face


def similarity(a, b):
    n, avatar = a
    ref, avatar0 = b
    score = float(
        cv2.matchTemplate(
            cv2.copyMakeBorder(n, 2, 2, 3, 3, 0), ref, cv2.TM_CCORR_NORMED
        ).max()
    )
    delta = float(cv2.absdiff(avatar, avatar0).mean())
    return score, delta


class PlayerIndex:
    def __init__(self):
        self.refs = {}

    def associate(self, panel, rows, me):
        samples = {
            i: identity(panel, i, me, r["viewed"])
            for i, r in enumerate(rows)
            if i != me
        }
        if not self.refs:
            # Names can be temporarily replaced by level-up notifications.
            self.refs = {f"p{n}": pair for n, pair in enumerate(samples.values(), 1)}
        claims = {}
        for i, sample in samples.items():
            by_face = sorted(
                (float(cv2.absdiff(sample[1], b[1]).mean()), pid)
                for pid, b in self.refs.items()
            )
            best, second = by_face[:2]
            if best[0] < 17 and second[0] - best[0] > 19:
                claims.setdefault(best[1], []).append(i)
                continue
            candidates = []
            for pid, ref in self.refs.items():
                name, diff = similarity(sample, ref)
                if name >= 0.78 or (name >= 0.43 and diff < 28):
                    candidates.append((name - 0.006 * min(70, diff), pid))
            candidates.sort(reverse=True)
            if candidates and (
                len(candidates) == 1 or candidates[0][0] - candidates[1][0] > 0.08
            ):
                claims.setdefault(candidates[0][1], []).append(i)
        for pid, indices in claims.items():
            if len(indices) == 1:
                i = indices[0]
                rows[i]["id"] = pid
                if (
                    not 30 <= cv2.countNonZero(self.refs[pid][0]) < 850
                    and 30 <= cv2.countNonZero(samples[i][0]) < 850
                ):
                    self.refs[pid] = (samples[i][0], self.refs[pid][1])


def situation(s, previous):
    me = s["rank"]
    rows = s["rows"]
    mine = rows[me - 1]
    hp = mine["health"]
    known = {r["id"]: r for r in rows if r.get("id")}
    for pid, r in known.items():
        old = previous.get(pid)
        if old and old["health"] is not None and r["health"] is not None:
            r["hp_change"] = r["health"] - old["health"]
            r["places_gained"] = old["rank"] - r["rank"]
    out = dict(
        eliminated=hp == 0,
        level=mine["level"],
        fourth_hp=None,
        margin_to_top4=None,
        tied_ranks=None,
        median_alive_hp=None,
        alive_below_30=None,
        recent_loss=None,
        at_risk_of_repeat_loss=None,
    )
    if hp > 0 and mine.get("hp_change", 0) < 0:
        out["recent_loss"] = -mine["hp_change"]
        out["at_risk_of_repeat_loss"] = hp <= out["recent_loss"]
    if s["complete"]:
        alive = [r["health"] for r in rows if r["health"] > 0]
        out.update(
            median_alive_hp=median(alive) if alive else None,
            alive_below_30=sum(v < 30 for v in alive),
        )
        if hp > 0:
            out["tied_ranks"] = [i + 1 for i, v in enumerate(alive) if hp == v]
            if len(alive) >= 4:
                out["fourth_hp"] = alive[3]
            if len(alive) > 4:
                out["margin_to_top4"] = hp - (alive[4] if me <= 4 else alive[3])
    return out, known


class Session:
    """Construct a new instance for every game. Inputs are one sequence of native BGR frames."""

    def __init__(self):
        self.index = PlayerIndex()
        self.last_ms = None
        self.key = None
        self.prior = {}
        self.loss = None
        self.last_full = None
        self.scout_key = None
        self.profiles = {}
        self.pending_ms = None
        self.board_key = None

    def observe(self, frame, ms, *, target_traits=None, core=None):
        from .scout import scan, competition

        if not isinstance(ms, (int, float)) or not math.isfinite(ms) or ms < 0:
            raise ValueError("ms 应为本局单调递增的非负毫秒时间")
        result = dict(
            confirmed=False,
            patch={},
            situation=None,
            scout=None,
            competition=None,
            observed_ms=ms,
            read_only=True,
        )
        if self.last_ms is not None and ms <= self.last_ms:
            return dict(result, **empty("丢弃重复或乱序帧"))
        gap = ms - self.last_ms if self.last_ms is not None else float("inf")
        self.last_ms = ms
        panel = strip(frame)
        s = from_panel(frame, panel)
        result.update(s)
        if not s["rank"]:
            self.scout_key = None
            self.board_key = None
            k = (None, s["health"])
            if s["health"] is None or gap > 650 or self.key != k:
                self.pending_ms = ms
            elif ms - self.pending_ms >= 70:
                result["patch"] = {"health": s["health"]}
            self.key = k
            return result
        me = s["rank"] - 1
        for i, r in enumerate(s["rows"]):
            r["id"] = "self" if i == me else None
        self.index.associate(panel, s["rows"], me)
        key = (me, s["health"])
        board = tuple(r["health"] for r in s["rows"])
        same_board = board == self.board_key
        self.board_key = board
        if gap > 650 or key != self.key:
            self.pending_ms = ms
            self.key = key
            self.scout_key = None
            return result
        if ms - self.pending_ms < 70:
            return result
        result["confirmed"] = True
        if self.last_full is not None and ms - self.last_full > 60000:
            self.prior = {}
        result["situation"], known = situation(s, self.prior)
        if result["situation"]["recent_loss"] is not None:
            self.loss = (ms, result["situation"]["recent_loss"])
        if self.loss and ms - self.loss[0] <= 45000 and s["health"] > 0:
            result["situation"].update(
                recent_loss=self.loss[1],
                loss_age_ms=ms - self.loss[0],
                at_risk_of_repeat_loss=s["health"] <= self.loss[1],
            )
        if not self.prior or any(
            r.get("hp_change", 0) != 0 or r.get("places_gained", 0) != 0
            for r in known.values()
        ):
            self.prior = {pid: r.copy() for pid, r in known.items()}
        self.last_full = ms
        # Feed only the confirmed data. A tie is not a release signal.
        result["patch"] = {
            k: s[k]
            for k in ("health", "rank", "alive_count", "tied")
            if s[k] is not None
        }
        if not same_board:
            result["patch"].pop("alive_count", None)
            result["patch"].pop("tied", None)
        if s["scout_rank"]:
            enemy = s["rows"][s["scout_rank"] - 1]
            result["scout"] = scan(frame, enemy)
            obs = result["scout"]
            if obs and enemy["id"] and enemy["health"] and obs["traits"]:
                k = (enemy["id"], tuple(sorted(obs["traits"].items())))
                if self.scout_key == k and gap <= 500 and ms - self.scout_ts >= 70:
                    self.profiles[enemy["id"]] = dict(
                        ms=ms, traits=obs["traits"].copy()
                    )
                    obs["confirmed"] = True
                if self.scout_key != k or gap > 500:
                    self.scout_ts = ms
                self.scout_key = k
            else:
                self.scout_key = None
        else:
            self.scout_key = None
        self.profiles = {
            k: v
            for k, v in self.profiles.items()
            if ms - v["ms"] <= 90000 and known.get(k, {}).get("health") != 0
        }
        result["competition"] = competition(
            s["rows"], self.profiles, ms, target_traits or {}, core or []
        )
        return result
