"""Observe shared BGR frames. Only a bound standard port can send ordinary game actions."""

from __future__ import annotations
import time
import os
import json
import traceback
import cv2
from .trial_status import atomic, read_json
from .session_paths import D, ASSETS
from .field_session import Reviewer
from .round_timer import read_seconds
from .fast_dispatch import segments
from .match_movie import Shared


def jpg(name, img):
    p = D / name
    tmp = p.with_suffix(".tmp.jpg")
    cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 90])[1].tofile(str(tmp))
    try:
        tmp.replace(p)
    except PermissionError:
        pass


def sample_period(detail, since_action):
    """More feedback frames after input, lower duty cycle while idle."""
    if detail.get("input_pending") in ("buy", "sell", "move", "roll"):
        return 0.05
    if (
        0 <= since_action < 1.5
        or detail.get("equip_feedback")
        or (detail.get("execution") or {}).get("pending")
        or detail.get("phase") in ("prepare", "choice")
    ):
        return 0.10
    return 0.20


def main(*, port=None, standard=None):
    if D == ASSETS:
        raise ValueError("请选择本局文件夹")
    cv2.setNumThreads(2)
    op = Reviewer(port=port)
    op.standard = standard
    if standard is not None and op.adviser.enabled:
        from .commander_bridge import ReplyBox

        op.adviser.box = ReplyBox(D / "commander_reply.json")
        op.adviser.bind_run(D, read_json(D / "game.json").get("start"))
    frames = Shared()
    if standard is not None:
        from .human_channel import Mailbox
        from .game_interventions import start_monitor

        session = read_json(D / "game.json").get("start")
        if session:
            op.mailbox = Mailbox(D, session).start()
            start_monitor(op.mailbox.stop)
    start = time.perf_counter()
    last = 0
    marker = ""
    last_action = -100.0
    info = {}
    from .scout_lane import ScoutLane

    scout = ScoutLane(D) if standard is not None else None
    atomic(D / "notes_status.json", dict(pid=os.getpid(), ready=True))
    try:
        while not (D / "notes.stop").exists() and time.perf_counter() - start < 4500:
            try:
                f, t, h = frames.pull()
            except RuntimeError:
                if read_json(D / "game.json").get("closed"):
                    break
                time.sleep(0.08)
                continue
            period = (
                0.05 if scout and scout.active else sample_period(info, t - last_action)
            )
            if t <= last or t - last < period:
                time.sleep(0.012)
                continue
            last = t
            try:
                if standard is not None:
                    window = getattr(standard.device, "w", None)
                    standard.input_suspended = bool(
                        window and window.gui.GetForegroundWindow() != window.h
                    )
                change = read_json(D / "director.json")
                fresh = bool(change.get("id")) and change["id"] != marker
                if scout:
                    scout.poll(op.standings, t)
                    if scout.active:
                        blocked = (
                            standard.input_suspended
                            or (D / "pause.flag").exists()
                            or any(
                                (change.get("set") or {}).get(k)
                                for k in ("paused", "stop_requested", "user_takeover")
                            )
                        )
                        if scout.advance(
                            standard, op.standings, f, t, urgent=fresh, paused=blocked
                        ):
                            scout.report(op.standings, t)
                            continue
                if fresh:
                    marker = change["id"]
                    if change.get("action"):
                        last_action = t
                setting = change.get("set", {}).copy()
                if standard is not None:
                    if fresh:
                        standard.request(change)
                    if "strategy" in change:
                        # The strategy channel never writes untrusted observation fields.
                        setting = {}
                if not fresh:
                    for key in (
                        "cursor_clear",
                        "selected_cell",
                        "sale_price",
                        "swap",
                        "roster_patch",
                        "target_points",
                        "roster_verified",
                        "roster",
                        "seconds_left",
                        "item_receipt",
                        "refresh_done",
                        "waypoints",
                        "geometry_verified",
                        "drops_verified",
                    ):
                        setting.pop(key, None)
                    if isinstance(setting.get("patch"), dict):
                        setting.pop("patch")
                age = time.time() - change.get("time", 0)
                if age > 38:
                    setting = {}
                if standard is not None:
                    setting.update(
                        own_board=not op.standings.away, geometry_verified=True, set=19
                    )
                    if not fresh:
                        setting = {
                            k: setting[k]
                            for k in ("own_board", "geometry_verified", "set")
                        }
                if age > 0.65:
                    for key in (
                        "stage",
                        "gold",
                        "xp",
                        "xp_needed",
                        "level",
                        "phase",
                        "offers",
                        "can_refresh",
                        "health",
                        "rank",
                    ):
                        setting.pop(key, None)
                native_seconds = read_seconds(f)
                native_frame = f
                f = cv2.resize(f, (2048, 1152), interpolation=cv2.INTER_AREA)
                timing = dict(change.get("operator_timing") or {}) if fresh else {}
                if fresh and isinstance(change.get("time"), (int, float)):
                    timing.setdefault("marker_ms", round(change["time"] * 1000))
                info = op.read(
                    f,
                    dict(
                        token=str(round(t * 1000)),
                        observed_ms=t * 1000,
                        native_seconds=native_seconds,
                        native_frame=native_frame,
                        shared_clock=True,
                        commander_paused=standard is not None
                        and (D / "pause.flag").exists(),
                        batch=change.get("batch")
                        if fresh and port is not None and 0 <= age <= 0.65
                        else None,
                        operator_timing=timing,
                        action=change.get("action", []) if fresh else [],
                        width=0,
                        set=setting,
                    ),
                )
                if (
                    scout
                    and not standard.input_suspended
                    and "scout" in standard.enabled
                ):
                    if not fresh and not info.get("error") and t - last_action > 1.2:
                        scout.offer(
                            standard, op.standings, native_frame, t, time.perf_counter()
                        )
                    scout.report(op.standings, t)
                ready_ms = round(time.time() * 1000)
                if standard is not None and standard.pending:
                    # Autonomous inputs have no new director marker. Sample
                    # their receipts at the same rate as supervised actions.
                    last_action = t
                if timing:
                    timing["feedback_ready_ms"] = ready_ms
                    info["segments_ms"] = segments(timing)
                if info.get("fast"):
                    atomic(
                        D / "fast.json",
                        dict(info["fast"], ready_ms=ready_ms, token=round(t * 1000)),
                    )
                if fresh:
                    with (D / "director.jsonl").open("a", encoding="utf-8") as file:
                        file.write(
                            json.dumps(
                                dict(
                                    change, feedback=info, at=t, operator_timing=timing
                                ),
                                ensure_ascii=False,
                            )
                            + "\n"
                        )
                fields = [
                    str(info.get(k) if info.get(k) is not None else "?")
                    for k in ("stage", "lv", "g", "health", "rank")
                ]
                fields += [
                    " ".join(info.get("shop", [])),
                    ",".join(info.get("gear", [])),
                ]
                if info.get("blue"):
                    fields.append(str(info["blue"]))
                if info.get("seconds_left") is not None:
                    fields.append(f"余量{info['seconds_left']}秒")
                if info.get("gear_note"):
                    fields.append(info["gear_note"])
                if (info.get("fast") or {}).get("note"):
                    fields.append(info["fast"]["note"])
                elif info.get("next"):
                    fields.append(info["next"][:22])
                if info.get("error"):
                    fields.append(info["error"][:65])
                messages = getattr(standard, "human_messages", [])
                if any(not n.get("reply") for n in messages):
                    fields.insert(0, "有人工提醒")
                atomic(
                    D / "glance.json",
                    dict(
                        t=time.time(),
                        ready_ms=ready_ms,
                        human=messages,
                        read=" | ".join(fields),
                        id=marker,
                        detail=info,
                    ),
                )
                jpg(
                    "board.jpg", cv2.resize(f, (512, 288), interpolation=cv2.INTER_AREA)
                )
                if change.get("large") and age < 7:
                    jpg(
                        "detail.jpg",
                        cv2.resize(f, (1024, 576), interpolation=cv2.INTER_AREA),
                    )
            except Exception:
                (D / "notes_error.txt").write_text(
                    traceback.format_exc(), encoding="utf-8"
                )
                time.sleep(0.06)
    finally:
        if scout:
            scout.close()
        if getattr(op, "mailbox", None):
            op.mailbox.close()
        op.close()
        frames.close()
        atomic(D / "notes_status.json", dict(pid=os.getpid(), closed=True))


if __name__ == "__main__":
    main()
