"""Local, no-focus, click-through HUD. Never sends input or takes screenshots."""

from __future__ import annotations

import ctypes as ct
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "work"
STATE = WORK / "trial_status.json"
INFO = WORK / "trial_overlay.json"
HISTORY = WORK / "trial_events.jsonl"
STOP = WORK / "trial_stop.flag"


def atomic(dest, data):
    temp = dest.with_suffix(f".{os.getpid()}.tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False) + "\n", encoding="utf-8")
    for i in range(6):
        try:
            temp.replace(dest)
            return
        except PermissionError:
            if i == 5:
                raise
            time.sleep(0.01)


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def status(step, detail, summary=None, mode="work", ttl=150):
    WORK.mkdir(exist_ok=True)
    state = dict(
        step=step,
        detail=detail,
        summary=summary if summary is not None else read_json(STATE).get("summary", ""),
        mode=mode,
        time=time.time(),
        ttl=ttl,
    )
    atomic(STATE, state)
    with HISTORY.open("a", encoding="utf-8") as f:
        f.write(json.dumps(state, ensure_ascii=False) + "\n")


def game():
    import win32gui as gui
    import win32process
    import psutil

    h = gui.FindWindow("UnrealWindow", "TFT  ")
    if not h:
        raise RuntimeError("未找到 TFT 对局窗口")
    pid = win32process.GetWindowThreadProcessId(h)[1]
    if psutil.Process(pid).name().lower() != "tfttencentclient-win64-shipping.exe":
        raise RuntimeError("窗口进程不匹配")
    return h


def show():
    import win32gui as gui
    import win32con as wc
    import win32api
    import win32event

    _handle = win32event.CreateMutex(None, False, "Local\\TFTTrialStatusE")
    if win32api.GetLastError() == 183:
        return
    STOP.unlink(missing_ok=True)
    ct.windll.user32.SetProcessDPIAware()
    from PyQt5 import QtCore as C, QtGui as G, QtWidgets as W

    Q = C.Qt
    app = W.QApplication([])
    app.setQuitOnLastWindowClosed(False)
    target = game()
    birth = time.time()

    class Strip(W.QWidget):
        def __init__(self):
            super().__init__(
                None,
                Q.FramelessWindowHint
                | Q.Tool
                | Q.WindowStaysOnTopHint
                | Q.WindowTransparentForInput
                | Q.WindowDoesNotAcceptFocus,
            )
            self.setWindowTitle("云顶 · 试炼状态")
            self.setAttribute(Q.WA_ShowWithoutActivating)
            self.setAttribute(Q.WA_TranslucentBackground)
            self.setAttribute(Q.WA_TransparentForMouseEvents)
            self.setFixedSize(460, 104)
            self.hwnd = int(self.winId())
            flags = gui.GetWindowLong(self.hwnd, wc.GWL_EXSTYLE)
            gui.SetWindowLong(
                self.hwnd, wc.GWL_EXSTYLE, flags | 0x08000000 | 0x20 | 0x80000
            )
            self.timer = C.QTimer(self)
            self.timer.timeout.connect(self.tick)
            self.timer.start(180)
            self.last = None
            self.tick()

        def tick(self):
            if not gui.IsWindow(target) or (
                STOP.exists() and STOP.stat().st_mtime >= birth
            ):
                app.quit()
                return
            d = read_json(STATE)
            self.age = max(0, int(time.time() - d.get("time", birth)))
            self.d = d
            visible = gui.GetForegroundWindow() == target and not gui.IsIconic(target)
            if visible:
                x, y = gui.ClientToScreen(target, (0, 0))
                width = gui.GetClientRect(target)[2]
                self.move(x + max(12, int(width * 0.075)), y + 22)
                if not self.isVisible():
                    self.show()
                    gui.SetWindowPos(
                        self.hwnd,
                        wc.HWND_TOPMOST,
                        0,
                        0,
                        0,
                        0,
                        wc.SWP_NOMOVE | wc.SWP_NOSIZE | wc.SWP_NOACTIVATE,
                    )
            elif self.isVisible():
                self.hide()
            key = (visible, d.get("time"))
            if self.last != key:
                self.last = key
                atomic(
                    INFO,
                    dict(
                        pid=os.getpid(),
                        hwnd=self.hwnd,
                        game=target,
                        visible=visible,
                        changed=time.time(),
                    ),
                )
                self.grab().save(str(WORK / "trial_strip.png"))
            if visible:
                self.update()

        def paintEvent(self, ev):
            p = G.QPainter(self)
            p.setRenderHint(G.QPainter.Antialiasing)
            d = self.d
            mode = d.get("mode", "idle")
            expired = self.age > d.get("ttl", 120) and mode not in (
                "idle",
                "done",
                "pause",
            )
            if expired:
                mode = "pause"
            label, color = {
                "work": ("处理中", "#76ceff"),
                "act": ("执行中", "#62f3ca"),
                "wait": ("等待中", "#ffd17c"),
                "pause": ("已暂停", "#ffbc78"),
                "done": ("已完成", "#62f3ca"),
            }.get(mode, ("待命", "#b3cbe1"))
            p.setPen(G.QPen(G.QColor("#465467"), 1))
            p.setBrush(G.QColor(10, 18, 32, 234))
            p.drawRoundedRect(1, 1, 457, 101, 13, 13)
            p.setPen(Q.NoPen)
            p.setBrush(G.QColor(color))
            p.drawEllipse(16, 16, 8, 8)

            def line(x, y, w, t, size, rgb, bold=False):
                f = G.QFont("Microsoft YaHei UI")
                f.setPixelSize(size)
                f.setBold(bold)
                p.setFont(f)
                p.setPen(G.QColor(rgb))
                p.drawText(x, y, p.fontMetrics().elidedText(t, Q.ElideRight, w))

            line(
                33,
                25,
                338,
                "试炼助手   /   "
                + label
                + "   ·   "
                + ("状态更新超时" if expired else d.get("step", "准备就绪")),
                15,
                color,
                True,
            )
            line(383, 25, 67, f"{self.age // 60:02}:{self.age % 60:02}", 15, "#cfe2f6")
            line(
                16,
                57,
                430,
                "等待新指令，上次为 " + d.get("step", "")
                if expired
                else d.get("detail", "等待读取游戏窗口"),
                18,
                "#ffffff",
                True,
            )
            line(16, 86, 430, d.get("summary") or "仅限单人试炼", 15, "#aec4db")
            p.end()

    _strip = Strip()
    app.exec_()
    atomic(INFO, dict(pid=os.getpid(), visible=False, closed=True))


if __name__ == "__main__":
    if sys.argv[1:] == ["show"]:
        try:
            show()
        except Exception:
            import traceback

            (WORK / "trial_overlay_error.txt").write_text(
                traceback.format_exc(), encoding="utf-8"
            )
            raise
    elif sys.argv[1:] == ["stop"]:
        STOP.write_text("stop\n", encoding="utf-8")
    else:
        status(*sys.argv[1:])
