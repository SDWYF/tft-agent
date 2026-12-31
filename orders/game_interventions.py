"""Record only in-match board button transitions and non-text game commands. No global hooks."""

import ctypes
from threading import Thread
import win32event
import win32process
import time
import json
import win32gui as g
import win32api as api
from .trial_status import read_json
from .session_paths import D


def _heartbeat(session, status, **fields):
    try:
        with (D / "intervention_status.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(dict(session=session, t=time.perf_counter(),
                                    status=status, **fields)) + "\n")
    except OSError:
        pass  # Diagnostics must never stop the input observer.


def _binding(recording, start, cfg, current, pid):
    if recording.get("closed") or current.get("closed") or pid != cfg["pid"]:
        return "closed"
    if recording.get("start") not in (None, start) or any(
        k in current and current[k] != cfg[k] for k in ("hwnd", "pid")
    ):
        return "changed"
    if not recording.get("start") or not current:
        return "unreadable"
    return "ok"


def start_monitor(stop):
    # Recording is best-effort and cannot block the game loop.
    def background():
        try:
            main(stop)
        except Exception as exc:
            _heartbeat(read_json(D / "game.json").get("start"), "error",
                       error=type(exc).__name__)
            try:
                (D / "interventions_error.txt").write_text(
                    type(exc).__name__, encoding="utf-8"
                )
            except OSError:
                pass

    worker = Thread(target=background, name="board-input-observer", daemon=True)
    worker.start()
    return worker


def main(stop=None):
    if stop is None:
        ctypes.windll.user32.SetProcessDPIAware()
    cfg = read_json(D / "one_game.json")
    h = cfg.get("hwnd")
    if (
        not h
        or cfg.get("closed")
        or not g.IsWindow(h)
        or win32process.GetWindowThreadProcessId(h)[1] != cfg.get("pid")
    ):
        return
    mutex = win32event.CreateMutex(None, False, "Local\\TFTBoardNotes_" + str(h))
    if api.GetLastError() == 183:
        return
    start = read_json(D / "game.json").get("start")
    if not start:
        return
    chat = False
    enter = False
    keys = {
        1: "left",
        2: "right",
        27: "esc",
        68: "refresh",
        70: "xp",
        69: "sell",
        87: "field",
    }
    last = set()
    resuming = False
    held = set()
    with (D / "interventions.jsonl").open("a", encoding="utf-8") as sink:
        next_check = next_beat = 0
        misses = polls = edges = 0
        reason = "window_or_session_end"
        while (
            (stop is None or not stop.is_set())
            and time.perf_counter() < cfg["until"]
            and g.IsWindow(h)
        ):
            t = time.perf_counter()
            if t > next_check:
                next_check = t + 0.4
                state = _binding(read_json(D / "game.json"), start, cfg,
                                 read_json(D / "one_game.json"),
                                 win32process.GetWindowThreadProcessId(h)[1])
                if (D / "notes.stop").exists() or state in ("closed", "changed"):
                    reason = "stop" if state == "ok" else state
                    break
                if state == "unreadable":
                    # Pause collection while a file is temporarily unavailable.
                    # Never bind an existing monitor to a new match.
                    misses += 1
                    _heartbeat(start, state, misses=misses)
                    if misses >= 5:
                        reason = state
                        break
                    resuming = True
                    last.clear()
                    time.sleep(0.08)
                    next_check = 0
                    continue
                misses = 0
                if t >= next_beat:
                    _heartbeat(start, "running", polls=polls, edges=edges)
                    next_beat = t + 5
            if g.GetForegroundWindow() == h:
                pt = g.ScreenToClient(h, api.GetCursorPos())
                w, height = g.GetClientRect(h)[2:]
                if w > 0 and height > 0 and 0 <= pt[0] < w and 0 <= pt[1] < height:
                    polls += 1
                    enter_now = bool(api.GetAsyncKeyState(13) & 32768)
                    if enter_now and not enter and not resuming:
                        chat = not chat
                    enter = enter_now
                    ignore = chat or any(
                        api.GetAsyncKeyState(k) & 32768 for k in (17, 18)
                    )
                    down = {
                        k
                        for k in keys
                        if (k in (1, 2, 27) or not ignore)
                        and api.GetAsyncKeyState(k) & 32768
                    }
                    # Ignore the key that closed the note editor until it is released.
                    if resuming:
                        held = down.copy()
                        resuming = False
                    held.intersection_update(down)
                    down.difference_update(held)
                    if 27 in down:
                        chat = False
                    for k in down ^ last:
                        edges += 1
                        if k == 27 and k in down:
                            (D / "pause.flag").write_text("ESC", encoding="utf-8")
                        sink.write(
                            json.dumps(
                                dict(
                                    t=t,
                                    session=start,
                                    action=keys[k],
                                    down=k in down,
                                    xy=[
                                        round(2048 * pt[0] / w),
                                        round(1152 * pt[1] / height),
                                    ],
                                )
                            )
                            + "\n"
                        )
                        sink.flush()
                    last = down
            else:
                last = set()
                resuming = True
            time.sleep(0.008 if g.GetForegroundWindow() == h else 0.06)
    _heartbeat(start, "ended", reason=reason, polls=polls, edges=edges)
    mutex.Close()


if __name__ == "__main__":
    main()
