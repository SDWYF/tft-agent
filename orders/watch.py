"""Adaptive, read-only VOD replay. No client, input driver, network, or future shop feed."""

from __future__ import annotations

import argparse
import json
import math
from collections import Counter
from pathlib import Path

import cv2
import numpy as np

from vision.frames import DIR, SOURCES

from .board_vision import Eyes, layout, purchase_delta
from .engine import BENCH, shop_ok
from .feedback import Controller
from .video_stream import gray


def signature(f):
    # Cheap, local differences keep the timer, streamer camera and player list out.
    g = gray(f)
    tiles = [g[136:306, 195:650], g[302:365, 152:648], g[390:408, 403:446], g[112:352, 4:24]]
    tiles.extend(g[415:477, x : x + 82] for x in range(214, 660, 90))
    return [cv2.resize(t, (40, 20), interpolation=cv2.INTER_AREA) for t in tiles]


def changed(prev, cur):
    if prev is None:
        return True
    for i, (old, new) in enumerate(zip(prev, cur, strict=True)):
        delta = cv2.absdiff(old, new)
        # A moving mascot and idle particles should not keep the board at burst speed.
        if delta.mean() > 4 or np.count_nonzero(delta > 24) >= (23 if i == 0 else 9):
            return True
    return False


class Cadence:
    def __init__(self):
        self.due = -1
        self.last = -1
        self.burst = -1
        self.last_full = -1
        self.fingerprint = None
        self.phase = None

    def trigger(self, t):
        self.burst = max(self.burst, t + 0.48)
        self.due = min(self.due, t + 0.065)

    def inspect(self, t, f, hint):
        if not math.isfinite(t) or t <= self.last:
            raise ValueError("时间戳必须递增")
        self.last = t
        phase = hint["phase"]
        switched = phase != self.phase
        self.phase = phase
        if phase not in ("prepare", "prepare_hint"):
            self.fingerprint = None
            self.due = t + (0.85 if phase == "combat_hint" else 0.32)
            return False, "低频观察"
        sig = signature(f)
        motion = changed(self.fingerprint, sig)
        self.fingerprint = sig
        if phase == "prepare_hint":
            if switched or motion:
                self.trigger(t)
            self.due = t + (0.095 if t <= self.burst else 0.20)
            full = t <= self.burst or t - self.last_full >= 0.72
            if full:
                self.last_full = t
            return full, "未校准准备画面"
        if switched or motion:
            self.trigger(t)
        burst = t <= self.burst
        self.due = t + (0.065 if burst else 0.16)
        if burst or t - self.last_full >= 0.58:
            self.last_full = t
            return True, "变化" if motion else "加密复核" if burst else "定期复核"
        return False, "画面稳定"


def transition(prev, now):
    if not prev:
        return dict(kind="initial")
    a, b = prev["pieces"], now["pieces"]
    cells = {
        k: [a.get(k, {}).get("name"), b.get(k, {}).get("name")]
        for k in sorted(a.keys() | b.keys())
        if a.get(k) != b.get(k)
    }
    buys = purchase_delta(prev, now)
    kind = "reconcile"
    # Equal-name copies remain indistinguishable. Never assign individual instance IDs.
    if len(cells) == 2 and not buys and len(set(a) ^ set(b)) == 2:
        kind = "move"
    if len(cells) == 2 and not buys and set(a) == set(b):
        kind = "swap"
    if buys and len(buys) == len(cells) == 1:
        kind = "buy"
    return dict(kind=kind, bought=buys, changes=cells)


class VisibleChanges:
    """Track the visible set when the complete-state gate refuses to open.
    A missing bar may be obscured. This layer cannot name its new location or give orders.
    """

    def __init__(self):
        self.last = None
        self.stable = None
        self.time = -1
        self.changes = []

    def push(self, t, hint, obs):
        if not hint["phase"].startswith("prepare"):
            self.last = self.stable = None
            return
        if not obs:
            return
        old = self.stable
        if old and old["round"] != hint["round"]:
            old = self.stable = None
        if obs["unplaced"] or obs["gold"] is None or not shop_ok(obs["shop"]):
            self.last = None
            return
        view = dict(
            round=hint["round"], gold=obs["gold"], shop=obs["shop"], visible=sorted(obs["details"])
        )
        same = self.last == view and t - self.time <= 0.34
        self.last, self.time = view, t
        if not same or view == old:
            return
        self.stable = view
        appeared = sorted(set(view["visible"]) - set(old["visible"])) if old else []
        lost = sorted(set(old["visible"]) - set(view["visible"])) if old else []
        bought = purchase_delta(old, view)
        row = dict(t=t, **view, appeared=appeared, not_visible=lost, bought=bought, confirmed=False)
        if bought and len(bought) == len(appeared) == 1 and not lost and appeared[0] in BENCH:
            row["possible_purchase"] = {appeared[0]: bought[0]}
        self.changes.append(row)


class Timeline:
    """Only matched, consecutive sampled states reach the strategy. The observer continues
    independently after a player deviates, but the original controller stays frozen."""

    def __init__(self, goal=None):
        self.goal = dict(opening_pairs=True) if goal is None else dict(goal)
        self.snapshot = None
        self.candidate = None
        self.last_t = -1
        self.last_observation = None
        self.last_frame = -1
        self.revision = -1
        self.serial = 0
        self.actor = None
        self.pending_since = None
        self.decisions = []
        self.events = []
        self.hypotheses = []
        self.last_guess = None
        self.rejections = Counter()
        self.closed = False

    def freeze(self, t, reason):
        if self.actor and not self.closed:
            result = self.actor.advance()
            self.decisions.append(
                dict(t=t, status="blocked", reason=reason, confirmed=len(result["log"]))
            )
            self.closed = True

    def _accept(self, t, reply):
        if reply["status"] == "wait":
            return
        if self.actor.session.log:
            n = len(self.actor.session.log)
            if n > sum(r["status"] == "confirmed" for r in self.decisions):
                self.decisions.append(
                    dict(t=t, status="confirmed", receipt=self.actor.session.log[-1])
                )
        if reply["status"] == "issue":
            self.pending_since = t
            self.decisions.append(dict(t=t, **reply))
        else:
            self.closed = True
            self.decisions.append(dict(t=t, status=reply["status"], reason=reply["reason"]))

    def push(self, t, frame, hint, obs):
        if not math.isfinite(t) or t <= self.last_t or frame <= self.last_frame:
            raise ValueError("重复或倒退的源帧")
        if self.pending_since is not None and t - self.pending_since > 1.6:
            self.freeze(t, "录像中超过1.6秒未见匹配回执")
        gap = t - self.last_t
        self.last_t, self.last_frame = t, frame
        if gap > 0.32:
            self.candidate = None
            self.last_guess = None
            self.serial += 1
            if gap > 0.8:
                self.freeze(t, "采样间隔过长")
        if hint["phase"] != "prepare" or hint["round"] != "1-3":
            self.candidate = None
            self.last_guess = None
            self.serial += 1
            self.freeze(t, "离开可确认的准备画面")
            if hint["round"] != "1-3" or hint["phase"] == "combat_hint":
                self.snapshot = None
            return False
        if obs is None:
            return False
        if self.last_observation is not None and t - self.last_observation > 0.32:
            # Cheap phase probes in between two distant reads are not confirmations.
            self.candidate = None
            self.last_guess = None
            self.serial += 1
        self.last_observation = t
        self.serial += 1
        state = obs["state"]
        guess = obs.get("tentative")
        if (
            guess
            and guess == self.last_guess
            and (not self.hypotheses or self.hypotheses[-1]["pieces"] != guess)
        ):
            self.hypotheses.append(dict(t=t, frame=frame, pieces=guess, confirmed=False))
        self.last_guess = guess
        if not state:
            self.rejections.update(obs["issues"])
        stable = bool(state and state == self.candidate)
        self.candidate = state
        if stable and state != self.snapshot:
            self.revision += 1
            event = transition(self.snapshot, state)
            self.events.append(dict(t=t, frame=frame, rev=self.revision, **event, state=state))
            self.snapshot = state
        if self.closed:
            return False
        if not self.actor:
            if not stable:
                return False
            self.actor = Controller(
                dict(state=dict(state, rev=self.revision, rolls=0), goal=self.goal)
            )
            self._accept(t, self.actor.advance())
            return True
        # The Controller independently checks the shop, balance and entire piece map twice.
        # Its frame number counts observations, not skipped codec frames.
        reply = self.actor.advance(dict(frame=self.serial, state=state))
        self._accept(t, reply)
        if stable and reply["status"] == "wait":
            old = self.actor.session.state
            if state["pieces"] != old["pieces"] and state["shop"] == old["shop"]:
                self.freeze(t, "实际棋盘先发生其他变化，不能沿用待确认动作")
        return reply["status"] == "issue"


def video(source, start, end, eyes, goal=None):
    if not (math.isfinite(start) and math.isfinite(end) and 0 <= start < end):
        raise ValueError("时间范围无效")
    path = DIR / "sources" / (SOURCES[source] + ".mp4")
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise OSError(path)
    clock = Cadence()
    track = Timeline(goal)
    visible = VisibleChanges()
    rows = []
    total = 0
    try:
        if not cap.set(cv2.CAP_PROP_POS_MSEC, 1000 * start):
            raise ValueError("定位失败")
        while cap.grab():
            t = round(cap.get(cv2.CAP_PROP_POS_MSEC) / 1000, 6)
            if t < start - 0.0001:
                continue
            if t >= end:
                break
            total += 1
            if t < clock.due:
                continue
            ok, f = cap.retrieve()
            if not ok:
                raise ValueError("录像解码失败")
            f = layout(f)
            hint = eyes.probe(f)
            full, why = clock.inspect(t, f, hint)
            obs = eyes.observe(f, hint, track.snapshot) if full else None
            visible.push(t, hint, obs)
            if track.push(t, total, hint, obs):
                clock.trigger(t)
            if obs and obs["state"] and obs["state"] != track.snapshot:
                clock.trigger(t)
            if obs and obs["state"]:
                # Raw samples on disk are not ready-to-run tasks. Only events and
                # decisions carry a temporally verified state or receipt.
                obs = dict(obs, state=dict(obs["state"], confirmed=False))
            rows.append(dict(t=t, frame=total, **hint, why=why, observation=obs))
        if not rows or rows[0]["t"] - start > 0.15 or t < end - 0.15:
            raise ValueError("片段为空、定位异常或结束过早")
    finally:
        cap.release()
    track.freeze(rows[-1]["t"], "录像结束，未收到完整回执")
    return dict(
        source=source,
        start=start,
        end=end,
        goal=track.goal,
        stats=dict(
            frames=total,
            probes=len(rows),
            full=sum(r["observation"] is not None for r in rows),
            phases=dict(Counter(r["phase"] for r in rows)),
            rejections=dict(track.rejections),
        ),
        events=track.events,
        decisions=track.decisions,
        hypotheses=track.hypotheses,
        visible_changes=visible.changes,
        samples=rows,
    )


def brief(result):
    print(
        result["source"],
        result["start"],
        result["end"],
        {k: v for k, v in result["stats"].items() if k != "rejections"},
    )
    for e in result["events"]:
        print(
            e["t"],
            e["kind"],
            e["state"]["gold"],
            "金",
            {k: p["name"] for k, p in e["state"]["pieces"].items()},
        )
    for r in result["decisions"]:
        print(r["t"], r["status"], r.get("command", r.get("receipt", r.get("reason"))))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("part", choices=sorted(SOURCES), nargs="?", default="E")
    cli.add_argument("--start", type=float, default=1114.6)
    cli.add_argument("--end", type=float, default=1148)
    cli.add_argument("--out", type=Path)
    cli.add_argument("--base-policy", action="store_true", help="关掉开局优先留对子")
    args = cli.parse_args()
    result = video(
        args.part, args.start, args.end, Eyes(), dict(opening_pairs=not args.base_policy)
    )
    brief(result)
    if args.out:
        args.out.parent.mkdir(exist_ok=True, parents=True)
        with args.out.open("x", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
            f.write("\n")
