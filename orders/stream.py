"""Offline resident replay engine. Only local files and JSON lines, no input backend."""

from __future__ import annotations

import argparse
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from queue import Empty, Full, Queue
import sys
from threading import Event, Thread
from time import perf_counter as now

import cv2
import numpy as np

from .stream_core import Coordinator, Ledger, digest, visible
from .stream_actions import compile_action, estimate_ms, simulate
from .stream_loot import objects
from .stream_vision import StreamReader, iter_frames


def ms(values):
    if not values:
        return {}
    return {
        field: round(float(x), 3)
        for field, x in zip(("p50", "p95", "max"), np.percentile(values, [50, 95, 100]))
    }


class FramePump:
    """One producer, one waiting frame. Replace stale frames only for paced playback."""

    def __init__(self, frames, cancel, *, speed=0, prepare=None):
        if not isinstance(speed, (int, float)) or not np.isfinite(speed) or speed < 0:
            raise ValueError("速度必须非负，0 为逐帧复算")
        self.frames = frames
        self.speed = speed
        self.prepare = prepare
        self.warm_ms = 0.0
        self.origin = None
        self.cancel = cancel
        self.done = Event()
        self.buffer = Queue(1)
        self.error = None
        self.produced = self.skipped = 0
        self.thread = Thread(target=self._produce, daemon=True, name="decoded-files")

    def _produce(self):
        first = None
        try:
            for idx, pts, frame in self.frames:
                if self.cancel.is_set():
                    break
                if first is None:
                    if self.prepare:
                        begin = now()
                        self.prepare(frame)
                        self.warm_ms = round(1000 * (now() - begin), 3)
                    first = (pts, now())
                    self.origin = first
                if self.speed and self.cancel.wait(
                    max(0, first[1] + (pts - first[0]) / self.speed - now())
                ):
                    break
                item = (idx, pts, now(), frame)
                self.produced += 1
                while not self.cancel.is_set():
                    try:
                        self.buffer.put(item, timeout=0 if self.speed else 0.03)
                        break
                    except Full:
                        if self.speed:
                            try:
                                self.buffer.get_nowait()
                                self.skipped += 1
                            except Empty:
                                pass
        except Exception as exc:
            self.error = exc
        finally:
            if hasattr(self.frames, "close"):
                self.frames.close()
            self.done.set()

    def __iter__(self):
        self.thread.start()
        try:
            while not self.cancel.is_set():
                if self.done.is_set() and self.buffer.empty():
                    break
                try:
                    yield self.buffer.get(timeout=0.02)
                except Empty:
                    continue
            if self.error:
                raise self.error
        finally:
            if not self.done.is_set():
                self.cancel.set()
            self.thread.join()


def enrich(frame, obs):
    obs["panel_stars"] = (obs.get("detail") or {}).get("stars")
    obs.update(objects(frame, obs))
    if obs["mode"] == "trial" and obs.get("ready"):
        # Compact appearance signatures for targeted invalidation. Never use them
        # to invent a name for an unrecognized card or a newly occupied cell.
        small = cv2.resize(frame, (852, 480), interpolation=cv2.INTER_LINEAR)
        obs["marks"] = {
            k: cv2.resize(
                small[y + 6 : y + 36, x - 14 : x + 14],
                (3, 3),
                interpolation=cv2.INTER_AREA,
            )
            .flatten()
            .tolist()
            for k, (x, y) in obs["loc"].items()
        }
    return obs


class Resident:
    """Single ownership of recognition and scheduling. Results are dry-run data only."""

    def __init__(self):
        self.vision = StreamReader()
        self.planner = Coordinator()
        self.ledger = Ledger()
        self.cancel = Event()
        self.latest = {"phase": "idle"}
        self.stream_id = 0
        self.trace = deque(maxlen=24)
        self.state = None
        self.result = None
        self.review = self.review_id = None
        self.flow = self.flow_id = None
        self.duplex = None

    def _end_flow(self):
        if self.duplex is not None:
            self.duplex.close()
            self.duplex = None
            self.flow = self.flow_id = None
        elif self.flow is not None:
            self.flow.close()
            self.flow = self.flow_id = None

    def _flow(self, req):
        """One file/observation session per game. No input is sent to any app."""
        from .round_flow import RoundFlow

        gid, cmd = req.get("game_id"), req["cmd"]
        if not isinstance(gid, str) or not gid or self.flow_id not in (None, gid):
            raise ValueError("请标明 game_id，切换场次前先 reset")
        if cmd == "flow_reply":
            return dict(accepted=bool(self.flow and self.flow.reply(req.get("answer"))))
        if cmd == "flow_status":
            view = (
                self.flow.snapshot(req.get("after_receipt"))
                if self.flow
                else dict(read_only=True, hold="尚未开始")
            )
            if self.duplex:
                view["execution"] = self.duplex.executor.snapshot()
            return view
        if cmd == "flow_duplex":
            from .duplex import DuplexSession
            from .duplex_executor import ReplayPort
            from .flow_lane import FrameLane

            if self.flow is not None and not self.duplex:
                raise ValueError("不能向已有录像通道注入第二个观测源，请先 reset")
            if not self.flow:
                self.flow = RoundFlow(workers=req.get("workers", 2), live_view=True)
                self.flow_id = gid
                self.duplex = DuplexSession(
                    lane=FrameLane(self.flow), port=ReplayPort()
                )
            return self.duplex.tick(
                req["state"],
                observed_ms=req["pts_ms"],
                gate=req.get("gate"),
                receipt=req.get("receipt"),
                equip_feedback=req.get("equip_feedback"),
                batch=req.get("batch"),
            )
        if self.duplex is not None:
            raise ValueError("本场已使用双工回放，请沿用 flow_duplex 或先 reset")
        if cmd == "flow_expect":
            return dict(
                read_only=True,
                accepted=bool(
                    self.flow
                    and self.flow.expect(req["action"], req["pts_ms"], req["version"])
                ),
            )
        if cmd not in ("flow_feed", "flow_start", "flow_replay"):
            raise ValueError("未知观测请求")
        if self.flow is not None and cmd != "flow_feed":
            raise ValueError("开始新录像前请 reset")
        if self.flow is None:
            self.flow = RoundFlow(workers=req.get("workers", 2))
            self.flow_id = gid
        if cmd == "flow_feed":
            return self.flow.observe(
                req["state"], pts_ms=req.get("pts_ms"), gate=req.get("gate")
            )
        if cmd == "flow_replay":
            return self._flow_replay(req)

    def _flow_replay(self, req):
        from .reaction_stream import replay

        def update(row):
            self.latest = row

        return replay(
            req["source"],
            flow=self.flow,
            reader=self.vision,
            cancel=self.cancel,
            start_s=req.get("start_s", 0),
            duration_s=req.get("duration_s"),
            speed=req.get("speed", 1),
            fixture=req.get("fixture"),
            on_update=update,
        )

    def _end_review(self):
        if self.review is not None:
            self.review.close()
            self.review = self.review_id = None

    def reset(self):
        self._end_flow()
        self._end_review()
        self.stream_id += 1
        self.vision.reset()
        self.ledger.reset(f"replay-{self.stream_id}")
        self.trace.clear()
        self.latest = {"phase": "idle", "stream": self.stream_id}
        self.state = self.result = None

    def close(self):
        self.cancel.set()
        self._end_flow()
        self._end_review()
        self.planner.close()

    def _review(self, req):
        """Consume ordered offline observations. Expose only the latest proposal."""
        from .flow_lane import FrameLane

        key = req.get("game_id")
        if not isinstance(key, str) or not key:
            raise ValueError("离线复盘需标明 game_id")
        if req["cmd"] == "review_reply":
            accepted = bool(
                self.review_id == key
                and self.review is not None
                and self.review.submit(req.get("answer"))
            )
            return dict(accepted=accepted, read_only=True)
        series = req.get("states")
        if not isinstance(series, list) or not 1 <= len(series) <= 128:
            raise ValueError("每批提供 1 至 128 条完整观测")
        if self.review_id not in (None, key):
            raise ValueError("更换场次前请先 reset")
        if self.review is None:
            self.review = FrameLane()
            self.review_id = key
        counts = Counter()
        requested = False
        start = now()
        try:
            for state in series:
                if self.cancel.is_set():
                    raise ValueError("复盘已取消")
                r = self.review.observe(state, gate=req.get("gate"))
                requested |= r["ask"]
                counts[r["event"]] += 1
        except Exception:
            self._end_review()
            raise
        answer = dict(
            read_only=True,
            game_id=key,
            count=len(series),
            events=dict(counts),
            elapsed_ms=round(1000 * (now() - start), 3),
            last=r["event"],
            hold=r.get("hold"),
            queue=r["queue"],
            review_request=self.review.ticket()
            if req.get("include_request") or requested
            else None,
            pending=r["pending_review"],
            note=r.get("strategy_note"),
        )
        if req.get("panel"):
            answer["panel"] = r["panel"]
        return answer

    def process(self, frame, **meta):
        t = now()
        obs = enrich(frame, self.vision.read(frame))
        read = now()
        state, change = self.ledger.update(obs, **meta)
        result = self.planner.decide(state, origin=t, cancelled=self.cancel)
        self.state, self.result = state, result
        snap = dict(
            **visible(state),
            revision=state["rev"],
            ready=state["ready"],
            status=result["status"],
            avatar=state["avatar"],
            drops=state["drops"],
            occupied=sorted(state["loc"]),
            detail=obs.get("detail"),
            check=change["needs_check"],
            ops=[x["action"] for x in result["actions"]],
            workers=result["workers"],
            receipt=change["receipt"],
            read_ms=round(1000 * (read - t), 3),
            core_ms=round(1000 * (now() - t), 3),
        )
        self.latest = snap
        return snap

    def replay(
        self,
        source,
        *,
        start_s=0,
        duration_s=None,
        step=1,
        speed=0,
        image_fps=1,
        remaining_ms=10000,
        goal=None,
        on_frame=None,
    ):
        self.reset()
        frames = iter_frames(
            source,
            start_s=start_s,
            duration_s=duration_s,
            step=step,
            image_fps=image_fps,
        )

        def warm_first(frame):
            # Load the required layout before the playback clock starts, even
            # when the preceding request in this resident process was a trial.
            layout = (
                "trial"
                if frame.shape[:2] in {(1152, 2048), (1440, 2560)}
                else "standard"
            )
            self.vision.preload(layout)

        feed = FramePump(frames, self.cancel, speed=speed, prepare=warm_first)
        total, core, read, planning = (deque(maxlen=4096) for _ in range(4))
        counts = Counter()
        previous = None
        previous_market = None
        confirmed_market = None
        prior_time = None
        first = None
        start = now()
        for idx, pts, arrived, frame in feed:
            if self.cancel.is_set():
                break
            row = self.process(frame, remaining_ms=remaining_ms, goal=goal)
            market = (row["mode"], row["gold"], *row["shop"])
            stable = (
                market == previous_market
                and prior_time is not None
                and 0 < pts - prior_time <= 0.16
                and row["gold"] is not None
                and "?" not in row["shop"]
            )
            new_market = stable and market != confirmed_market
            if new_market:
                confirmed_market = market
                counts["shop_confirmations"] += 1
            previous_market, prior_time = market, pts
            row = dict(
                row,
                stable_shop=stable,
                new_market=new_market,
                index=idx,
                pts_s=round(pts, 5),
                dropped=feed.skipped,
                available_ms=round((now() - arrived) * 1000, 3),
            )
            self.latest = row
            if first is None:
                first = round((now() - start) * 1000, 3)
            counts[row["status"]] += 1
            counts["frames"] += 1
            total.append(row["available_ms"])
            core.append(row["core_ms"])
            read.append(row["read_ms"])
            planning.append(row["core_ms"] - row["read_ms"])
            if row["revision"] != previous or new_market:
                previous = row["revision"]
                self.trace.append(row)
            if on_frame:
                on_frame(row)
        elapsed = now() - start
        if not counts and not self.cancel.is_set():
            raise ValueError("选定时间范围没有可解码帧")
        return dict(
            source_frames=feed.produced,
            skipped=feed.skipped,
            counts=dict(counts),
            elapsed_ms=round(elapsed * 1000, 3),
            warm_ms=feed.warm_ms,
            first_ms=first,
            throughput_fps=round(counts["frames"] / max(0.000001, elapsed), 2),
            read_ms=ms(read),
            plan_and_book_ms=ms(planning),
            core_ms=ms(core),
            available_ms=ms(total),
            timing_window=len(core),
            cancelled=self.cancel.is_set(),
            reader=self.vision.stats(),
            ledger=self.ledger.stats,
            last=self.latest,
        )

    def request(self, req):
        cmd = req["cmd"]
        if cmd.startswith("flow_"):
            return self._flow(req)
        if cmd in ("review", "review_reply"):
            return self._review(req)
        if cmd == "transfer":
            from .trial_review import continue_transfer

            return continue_transfer(req["plan"], req["index"], req["state"])
        if cmd == "expect":
            # Attach a historical record, never an instruction to a device.
            s = self.state
            if (
                not s
                or not s["ready"]
                or s["game_id"] != req.get("game_id")
                or s["rev"] != req.get("rev")
                or self.ledger.pending
            ):
                raise ValueError("历史动作需要当前画面版本，且没有未确认的前一步")
            c = req["action"]
            if c.get("op") not in ("buy", "sell", "move"):
                raise ValueError("只接受可通过占位和经济变化核对的历史动作")
            prediction = simulate(s, c)
            require_detail = None
            if c["op"] == "buy":
                for cell, piece in prediction["pieces"].items():
                    if (
                        cell in s["pieces"]
                        and piece["stars"] != s["pieces"][cell]["stars"]
                    ):
                        require_detail = (cell, piece["name"], piece["stars"])
            self.ledger.expect(prediction, require_detail)
            return dict(waiting=True, detail_needed=require_detail)
        if cmd == "reset":
            self.reset()
            return self.latest
        if cmd == "warm":
            start = now()
            self.vision.preload(*req.get("modes", []))
            return {"preload_ms": round((now() - start) * 1000, 2)}
        if cmd == "frame":
            if req.get("reset"):
                self.reset()
            _, _, frame = next(iter_frames(req["path"]))
            return self.process(frame, **req.get("context", {}))
        if cmd == "decide":
            s = deepcopy(req["state"])
            return self.planner.decide(s, cancelled=self.cancel)
        if cmd == "fixed":
            s = deepcopy(req["state"])
            actions = req["actions"]
            if not isinstance(actions, list) or not 1 <= len(actions) <= 24:
                raise ValueError("固定动作须为 1 至 24 步")
            steps = []
            budget = s.get("remaining_ms", 10000) - 250
            for c in actions:
                budget -= estimate_ms(c, s)
                if budget < 0 or self.cancel.is_set():
                    raise ValueError("整段预算不足或已取消")
                prim = compile_action(s, c)
                s = simulate(s, c)
                steps.append(dict(action=c, primitives=prim, prediction=digest(s)))
            return dict(steps=steps)
        if cmd == "replay":
            return self.replay(req["source"], **req.get("options", {}))
        raise ValueError("未知请求")


def serve():
    """A single JSONL connection. Playback is interruptible from the same input."""
    resident = Resident()
    job = None

    def send(data):
        print(
            json.dumps(dict(offline=True, **data), ensure_ascii=False, allow_nan=False),
            flush=True,
        )

    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="replay") as worker:
        try:
            for line in sys.stdin:
                tag = None
                try:
                    req = json.loads(line)
                    tag = req.get("id")
                    cmd = req["cmd"]
                    busy = bool(job and not job.done())
                    if cmd == "shutdown":
                        resident.cancel.set()
                        send(dict(id=tag, ok=True, status="closed"))
                        break
                    if cmd == "status":
                        answer = dict(running=busy, last=resident.latest)
                    elif cmd == "cancel":
                        resident.cancel.set()
                        if resident.flow:
                            resident.flow.suspend("复盘已取消")
                        if not busy:
                            resident._end_flow()
                            resident._end_review()
                        answer = {"cancel_requested": busy}
                    elif cmd == "join":
                        if job is None:
                            raise ValueError("没有回放任务")
                        answer = job.result()
                        job = None
                    elif cmd in ("flow_status", "flow_reply"):
                        answer = resident.request(req)
                    elif busy:
                        raise ValueError("回放中，可查看状态、取消或等待完成")
                    elif cmd == "trace":
                        answer = list(resident.trace)
                    elif cmd == "details":
                        answer = dict(state=resident.state, proposal=resident.result)
                    else:
                        resident.cancel.clear()
                        if cmd == "start":
                            job = worker.submit(
                                resident.replay, req["source"], **req.get("options", {})
                            )
                            answer = dict(running=True)
                        elif cmd == "flow_start":
                            resident._flow(req)
                            job = worker.submit(resident._flow_replay, req)
                            answer = dict(running=True, read_only=True)
                        else:
                            answer = resident.request(req)
                    send(dict(id=tag, ok=True, result=answer))
                except Exception as exc:
                    send(dict(id=tag, ok=False, error=str(exc)))
        finally:
            resident.cancel.set()
            if job is not None:
                job.exception()
            resident.close()


def main():
    for io in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(io, "reconfigure"):
            io.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(
        description="本地文件回放，不提供游戏、桌面或键鼠接口"
    )
    parser.add_argument(
        "--serve", action="store_true", help="以 UTF-8 JSONL 常驻，直至 shutdown 或 EOF"
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="用试炼截图、交易记录和 3 秒原速录像做离线演示",
    )
    parser.add_argument("--start", type=float, default=0)
    parser.add_argument("--seconds", type=float)
    parser.add_argument("--step", type=int, default=1)
    parser.add_argument(
        "--speed", type=float, default=0, help="0 逐帧处理，1 原速，仅保留最新待处理帧"
    )
    parser.add_argument("path", nargs="*")
    args = parser.parse_args()
    if args.demo:
        from .stream_demo import demo

        demo()
    elif args.serve:
        serve()
    elif args.path:
        r = Resident()
        try:
            report = r.replay(
                args.path if len(args.path) > 1 else args.path[0],
                start_s=args.start,
                duration_s=args.seconds,
                step=args.step,
                speed=args.speed,
            )
            print(json.dumps(report, ensure_ascii=False, indent=2))
        finally:
            r.close()
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
