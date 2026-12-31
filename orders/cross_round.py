"""Adaptive cross-round replay, with exactly one live proposal and no game I/O."""

from __future__ import annotations

import argparse
import json
import math
from collections import Counter
from copy import deepcopy
from pathlib import Path

import cv2

import tft
from vision.hd_frames import capture

from .feedback import Controller
from .planner import decide
from .table import TableReader
from .watch import Cadence

SCHEDULE = tuple(tft.tab()["schedule"])
PROFILES = {"A": "green", "B": "green", "C": "green", "E": "pink"}


class Advisor:
    """A diverging player's move cancels the proposal, never the visual observation.

    New recommendations require fresh evidence. A suspended proposal may not be
    acknowledged later, even if the player comes back to the same position.
    """

    def __init__(self, goal=None):
        self.goal = dict(opening_pairs=True, max_rolls=0, floor=0) if goal is None else dict(goal)
        if self.goal.get("max_rolls", 0) != 0:
            raise ValueError("还不能确定免费刷新次数，本次只读回放不建议刷新")
        self.last_t = None
        self.last_read = None
        self.rev = -1
        self.last_frame = 0
        self.last_suggested = None
        self.stage = None
        self.view_ok = False
        self.latest = None
        self.cache = None
        self.count = 0
        self.live = None
        self.since = None
        self.cooldown = -1
        self.events = []
        self.actions = []
        self.intervals = []
        self.changes = []
        self.samples = 0

    def cancel(self, t, reason):
        if self.live:
            self.live.advance()
            self.live = None
            self.actions.append(dict(t=t, status="cancelled", reason=reason))
            self.cooldown = t + 0.24

    def clear(self):
        self.cache = None
        self.count = 0

    def boundary(self, t, frame, probe):
        if (
            not math.isfinite(t)
            or self.last_t is not None
            and t <= self.last_t
            or frame <= self.last_frame
        ):
            raise ValueError("源帧或时间不递增")
        if self.last_t is not None and t - self.last_t > 0.81:
            self.cancel(t, "画面断流")
            self.clear()
        self.last_t, self.last_frame = t, frame
        if self.live and t - self.since > 1.6:
            self.cancel(t, "未在1.6秒内取得完整回执")
        phase = probe["hud"]["phase"]
        rnd = probe["hud"]["round"]
        home = probe["view"]["match"]
        if home != self.view_ok:
            self.changes.append(dict(t=t, arena_match=home))
            self.view_ok = home
        ok = home and phase == "prepare" and rnd in SCHEDULE
        if ok and self.stage and SCHEDULE.index(rnd) < SCHEDULE.index(self.stage):
            ok = False
        if not ok or self.stage != rnd:
            self.cancel(t, "场景、阶段或回合改变")
            self.clear()
            self.latest = None
        if ok and self.stage != rnd:
            self.stage = rnd
            self.intervals.append(dict(t=t, round=rnd))
        return ok

    def observe(self, t, frame, reading):
        self.samples += 1
        if self.last_read is not None and t - self.last_read > 0.32:
            self.clear()
            self.samples += 1
        self.last_read = t
        state = reading["candidate"]
        if not state or reading["issues"] or state.get("round") != self.stage or not self.view_ok:
            self.clear()
            if self.live:
                reply = self.live.advance(dict(frame=self.samples, state=None))
                if reply["status"] != "wait":
                    self.cancel(t, "观测不可用")
            return False
        if state == self.cache:
            self.count += 1
        else:
            self.count = 1
        self.cache = deepcopy(state)
        # The controller verifies all fields twice. A single trusted-looking
        # still is never turned into a command, or into two separate receipts.
        if self.live:
            reply = self.live.advance(dict(frame=self.samples, state=dict(state, confirmed=True)))
            if reply["status"] == "done":
                self.actions.append(dict(t=t, status="confirmed", receipt=reply["log"][0]))
                self.live = None
            elif reply["status"] != "wait":
                self.cancel(t, reply.get("reason", "局面冲突"))
            elif self.count >= 2 and state != self.latest:
                self.cancel(t, "玩家已执行其他操作")
        if self.count < 2:
            return True
        if state != self.latest:
            self.rev += 1
            self.latest = deepcopy(state)
            self.events.append(
                dict(t=t, frame=frame, state=dict(state, confirmed=True, rev=self.rev, rolls=0))
            )
        if self.live or state == self.last_suggested:
            return False
        if t < self.cooldown:
            return True
        if self.count < 3 and t - 0.6 < self.cooldown:
            return True
        ready = dict(state, confirmed=True, rev=self.rev, rolls=0)
        action = decide(ready, self.goal)
        self.last_suggested = deepcopy(state)
        self.cooldown = -1
        if action["op"] == "stop":
            self.actions.append(dict(t=t, rev=self.rev, status="hold", reason=action["reason"]))
            return False
        # Reuse the previous command validator and two-sample feedback checks.
        # No queued actions, planned cards, or future observations are passed in.
        actor = Controller(dict(state=ready, commands=[action], goal=self.goal))
        reply = actor.advance()
        if reply["status"] != "issue":
            self.actions.append(dict(t=t, status="hold", reason=reply["reason"]))
            return False
        self.actions.append(dict(t=t, **reply))
        self.live = actor
        self.since = t
        return True


def run_video(code, start, end, reader, *, chosen=None, goal=None, hd=False):
    if not 0 <= start < end or not math.isfinite(end):
        raise ValueError("时间范围无效")
    profile = PROFILES[code]
    advisor = Advisor(goal)
    clock = Cadence()
    cap = capture(code, hd)
    total = full = 0
    stats = Counter()
    issues = Counter()
    rows = []
    try:
        if not cap.set(cv2.CAP_PROP_POS_MSEC, 1000 * start):
            raise ValueError("录像无法定位")
        t = -1
        while cap.grab():
            t = round(cap.get(cv2.CAP_PROP_POS_MSEC) / 1000, 6)
            if t < start - 0.0001:
                continue
            if t >= end:
                break
            total += 1
            if t < clock.due:
                continue
            ok, raw = cap.retrieve()
            if not ok:
                raise ValueError("解码失败")
            f, native, probe = reader.locate(raw, profile)
            allow = advisor.boundary(t, total, probe)
            hud = probe["hud"]
            if not probe["view"]["match"]:
                phase = "away"
            elif allow:
                phase = "prepare"
            elif hud["phase"] == "combat":
                phase = "combat_hint"
            else:
                phase = "unknown"
            deep, why = clock.inspect(t, f, dict(phase=phase))
            stats[phase] += 1
            obs = None
            if allow and deep:
                full += 1
                previous = (
                    advisor.latest
                    if advisor.latest and t - advisor.events[-1]["t"] <= 2.0
                    else None
                )
                obs = reader.read(f, probe, previous, chosen=chosen, hd=native)
                issues.update(obs["issues"])
                if advisor.observe(t, total, obs):
                    clock.trigger(t)
            rows.append(dict(t=t, frame=total, mode=phase, why=why, probe=probe, readout=obs))
        if not rows or rows[0]["t"] - start > 0.15 or t < end - 0.15:
            raise ValueError("录像区间不完整")
    finally:
        cap.release()
    advisor.cancel(rows[-1]["t"], "回放区间结束")
    return dict(
        part=code,
        hd=hd,
        start=start,
        end=end,
        profile=profile,
        goal=advisor.goal,
        known_choices=chosen,
        stats=dict(
            frames=total,
            probes=len(rows),
            full=full,
            modes=dict(stats),
            issues=dict(issues),
            actions=dict(Counter(x["status"] for x in advisor.actions)),
        ),
        rounds=advisor.intervals,
        view_changes=advisor.changes,
        events=advisor.events,
        actions=advisor.actions,
        samples=rows,
    )


def brief(r):
    s = r["stats"]
    print(
        r["part"],
        r["start"],
        r["end"],
        "源帧",
        s["frames"],
        "探测",
        s["probes"],
        "详细识别",
        s["full"],
        "局面",
        len(r["events"]),
    )
    for event in r["events"]:
        x = event["state"]
        print(
            event["t"],
            x["round"],
            x["gold"],
            "金",
            " ".join(f"{k}={p['name']}{p['stars']}星" for k, p in sorted(x["pieces"].items())),
        )
    for a in r["actions"]:
        print(a["t"], a["status"], a.get("command", a.get("reason", a.get("receipt"))))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("code", choices=sorted(PROFILES), nargs="?", default="B")
    cli.add_argument("--start", type=float, default=2133)
    cli.add_argument("--end", type=float, default=2187)
    cli.add_argument(
        "--hd", action="store_true", help="读取1080p原片，使用原生棋子模板及校准的HUD采样"
    )
    cli.add_argument("--out", type=Path)
    args = cli.parse_args()
    result = run_video(
        args.code,
        args.start,
        args.end,
        TableReader(native_parts="ABCE" if args.hd else None),
        hd=args.hd,
    )
    brief(result)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x", encoding="utf-8") as f:
            json.dump(result, f, indent=2, ensure_ascii=False)
            f.write("\n")
