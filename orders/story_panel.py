"""Live and recorded commentary share one panel, with no mouse interaction."""

from __future__ import annotations

from functools import lru_cache
import ctypes
import os
import re
import time
import sys
from PIL import Image, ImageDraw, ImageFont

from .trial_status import atomic, read_json, game

from .session_paths import D

D.mkdir(exist_ok=True, parents=True)
INFO = D / "commentary.json"
PANEL = D / "panel.png"
META = D / "panel.json"
W, H = 606, 246
SCALE = 2


def publish(
    title,
    detail,
    *,
    kind="plan",
    stage=None,
    gold=None,
    level=None,
    headline=None,
    reset=False,
):
    old = {} if reset else read_json(INFO)
    msg = dict(old, title=title, detail=detail, kind=kind, changed=time.time())
    for k, v in (
        ("stage", stage),
        ("gold", gold),
        ("level", level),
        ("headline", headline),
    ):
        if v is not None:
            msg[k] = v
    atomic(INFO, msg)
    import json

    with (D / "captions.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(msg, ensure_ascii=False) + "\n")


@lru_cache(None)
def font(size, bold=False):
    return ImageFont.truetype(
        __import__('os').getenv('WINDIR','.')+"/Fonts/" + ("msyhbd" if bold else "msyh") + ".ttc", size * SCALE
    )


def render(data):
    if data.get("single"):
        from .panel_layout import single

        return single(data)
    if data.get("dual") and data.get("assistant"):
        from .panel_layout import left

        return left(data)
    z = SCALE

    def box(*p):
        return tuple(int(x * z) for x in p)

    tile = Image.new("RGBA", (W * z, H * z))
    draw = ImageDraw.Draw(tile)
    tag, c = {
        "walk": ("拾取", "#75e4cd"),
        "buy": ("运营", "#ffd688"),
        "equip": ("装备", "#d1b8ff"),
        "arrange": ("站位", "#9ad0ff"),
        "fight": ("战斗", "#ffca95"),
        "draft": ("选择", "#ffdf93"),
        "done": ("结算", "#82e0cb"),
        "wait": ("复核", "#facfa6"),
    }.get(data.get("kind"), ("决策", "#7be5ce"))
    draw.rounded_rectangle(
        box(2, 2, W - 2, H - 2),
        radius=17 * z,
        fill=(8, 19, 35, 240),
        outline=(141, 183, 206, 185),
        width=z,
    )

    def write(x, y, text, size, color="#f6f9ff", bold=False, limit=554):
        f = font(size, bold)
        txt = str(text)
        if f.getlength(txt) > limit * z:
            while txt and f.getlength(txt + "…") > limit * z:
                txt = txt[:-1]
            txt += "…"
        draw.text(box(x, y), txt, fill=color, font=f, anchor="lt")

    stage = data.get("stage", "")
    m = re.fullmatch(r"([1-3])-(10|[1-9])", stage)
    progress = (
        (int(m[1]) - 1) * 10 + int(m[2])
        if m
        else (30 if data.get("kind") == "done" else 0)
    )
    draw.rounded_rectangle(box(22, 18, 94, 51), radius=7 * z, fill=c)
    write(35, 23, tag, 22, "#102437", True)
    write(108, 22, "云顶智能体", 23, "#e7f2ff", True)
    draw.line(box(242, 20, 242, 46), fill="#466077", width=2 * z)
    standard = data.get("mode") == "normal"
    write(
        260,
        23,
        (stage or "准备") if standard else (stage if m else "单人试炼"),
        21,
        c,
        True,
        97,
    )
    resources = "   ".join(
        t
        for t in (
            str(data["level"]) + " 级" if data.get("level") else "",
            str(data["gold"]) + " 金" if type(data.get("gold")) is int else "",
        )
        if t
    )
    write(365, 23, resources, 21, "#f3e0ad", True, 159)
    write(
        508,
        23,
        "普通局" if standard else (f"{progress:02d}/30" if progress else "准备中"),
        20,
        "#b9d1e6",
        True,
        83,
    )
    if data.get("dual"):
        draw.line(box(22, 59, W - 22, 59), fill="#435667", width=z)
        write(22, 68, data.get("title") or "等待对局信息", 22, bold=True)
        for j, (lab, key, tint) in enumerate(
            [
                ("经济", "economy", "#ffd688"),
                ("上场", "formation", "#8bd7ff"),
                ("配装", "gear", "#d1b8ff"),
                ("拾取", "loot", "#75e4cd"),
                ("进度", "headline", "#a8c3df"),
            ]
        ):
            y = 99 + 28 * j
            write(22, y, lab, 18, tint, True, 48)
            write(76, y, data.get(key) or "等待确认", 18, "#edf5ff", False, 509)
        return tile.resize((W, H), Image.Resampling.LANCZOS)
    if data.get("planning"):
        draw.line(box(22, 64, W - 22, 64), fill="#435667", width=z)
        write(23, 74, data.get("title", "复核当前局面"), 23, bold=True)
        for y, lab, key, tint in [
            (108, "方向", "route", "#8bd7ff"),
            (139, "经济", "economy", "#ffd688"),
            (170, "装备", "gear", "#d1b8ff"),
            (207, "状态", "headline", "#75e4cd"),
        ]:
            write(23, y, lab, 18, tint, True, 48)
            write(76, y, data.get(key) or "等待信息", 18, "#e1ecfb", False, 508)
        draw.line(box(22, 197, W - 22, 197), fill="#435667", width=z)
        return tile.resize((W, H), Image.Resampling.LANCZOS)
    for i in range(30):
        x = 23 + i * 18.65
        draw.rounded_rectangle(
            box(x, 65, x + 15, 69), radius=z, fill=c if i < progress else "#37495e"
        )
    write(23, 82, data.get("title", "读取本局状态"), 29, bold=True)
    rest = data.get("detail", "")
    for y in [125, 156]:
        f = font(22)
        n = 0
        while n < len(rest) and f.getlength(rest[: n + 1]) <= 556 * z:
            n += 1
        if n < len(rest) and rest[n] in "，。？、" and n > 2:
            n -= 1
        write(24, y, rest if y == 156 else rest[:n], 22, "#d7e3f1")
        rest = rest[n:]
    draw.line(box(24, 196, W - 24, 196), fill="#394d61", width=z)
    write(24, 209, "本轮", 19, c, True)
    write(
        80, 209, data.get("headline", "核对棋子、商店和道具"), 19, "#bed3e7", False, 495
    )
    return tile.resize((W, H), Image.Resampling.LANCZOS)


def render_right(data):
    if data.get("assistant"):
        from .panel_layout import right

        return right(data, data.get("layout", "A"))
    z = SCALE
    tile = Image.new("RGBA", (W * z, H * z))
    pen = ImageDraw.Draw(tile)
    pen.rounded_rectangle(
        (2 * z, 2 * z, (W - 2) * z, (H - 2) * z),
        radius=17 * z,
        fill=(8, 19, 35, 237),
        outline=(114, 200, 188, 218),
        width=z,
    )

    def label(x, y, text, sz=18, col="#eaf2fb", bold=False, lim=503):
        ft = font(sz, bold)
        line = str(text or "等待本局信息")
        if ft.getlength(line) > lim * z:
            while line and ft.getlength(line + "…") > lim * z:
                line = line[:-1]
            line += "…"
        pen.text((x * z, y * z), line, fill=col, font=ft, anchor="lt")

    label(
        22,
        18,
        data.get("tempo") or "阵容观察",
        18 if data.get("tempo") else 22,
        "#81ead8",
        True,
        315,
    )
    hp = data.get("health")
    rank = data.get("rank")
    label(
        342,
        19,
        (str(hp) + " 血  " if hp is not None else "")
        + ("第 " + str(rank) + " 名" if rank else "排名待核"),
        20,
        "#ffcd8e",
        True,
        241,
    )
    pen.line((21 * z, 51 * z, (W - 22) * z, 51 * z), fill="#435667", width=z)
    for i, (lab, key) in enumerate(
        [
            ("方向", "route"),
            ("场上", "board"),
            ("留牌", "watch"),
            ("装备", "needs"),
            ("强化", "perks"),
            ("下步", "upcoming")
            if data.get("upcoming")
            and not str(data.get("adapt", "")).startswith(("核对", "复盘建议"))
            else ("调整", "adapt"),
        ]
    ):
        y = 62 + i * 29
        label(22, y, lab, 18, "#8bd7ff" if i < 3 else "#d1b8ff", True)
        label(77, y, data.get(key))
    return tile.resize((W, H), Image.Resampling.LANCZOS)


def overlay():
    import win32gui as gui
    import win32con as wc
    import win32event
    import win32api

    m = win32event.CreateMutex(None, False, "Local\\TFTStoryOverlay_Run2")
    if win32api.GetLastError() == 183:
        return
    ctypes.windll.user32.SetProcessDPIAware()
    from PyQt5 import QtCore as C, QtGui as G, QtWidgets as Wd

    q = C.Qt
    app = Wd.QApplication([])
    app.setQuitOnLastWindowClosed(False)
    target = game()

    class Panel(Wd.QWidget):
        def __init__(self):
            super().__init__(
                None,
                q.Tool
                | q.WindowDoesNotAcceptFocus
                | q.WindowTransparentForInput
                | q.FramelessWindowHint
                | q.WindowStaysOnTopHint,
            )
            self.setAttribute(q.WA_ShowWithoutActivating)
            self.setAttribute(q.WA_TranslucentBackground)
            self.setAttribute(q.WA_TransparentForMouseEvents)
            self.setFixedSize(W, H)
            self.width_live = W
            self.h = int(self.winId())
            gui.SetWindowLong(
                self.h,
                wc.GWL_EXSTYLE,
                gui.GetWindowLong(self.h, wc.GWL_EXSTYLE) | 0x08000000 | 0x20 | 0x80000,
            )
            self.last = None
            from .coach_dialog import dialog

            self.editor = dialog(self, D, Wd, C)
            self.hotkey = False
            self.want_editor = 0
            self.allowed = False
            self.key_timer = C.QTimer(self)
            self.key_timer.timeout.connect(self.check_message)
            self.key_timer.start(35)
            self.timer = C.QTimer(self)
            self.timer.timeout.connect(self.tick)
            self.timer.start(95)
            self.tick()

        def check_message(self):
            if (
                not self.allowed
                or gui.GetForegroundWindow() != target
                or self.editor.isVisible()
            ):
                self.want_editor = 0
                return
            down = all(
                win32api.GetAsyncKeyState(k) & 0x8000 for k in (0x11, 0x12, 0x4D)
            )
            if down and not self.hotkey:
                self.want_editor = time.monotonic() + 3
            self.hotkey = down
            if self.want_editor > time.monotonic() and not down:
                pilot = read_json(D / "pilot.json")
                if (
                    (pilot.get("state") or {}).get("pending")
                    or pilot.get("pending")
                    or any(win32api.GetAsyncKeyState(k) & 0x8000 for k in (1, 2))
                ):
                    return
                self.want_editor = 0
                self.editor.present()

        def tick(self):
            if (D / "panel.stop").exists() or not gui.IsWindow(target):
                app.quit()
                return
            data = read_json(INFO)
            visible = gui.GetForegroundWindow() == target and not gui.IsIconic(target)
            self.allowed = bool(data.get("single") and data.get("can_message"))
            if (data.get("single") or data.get("dual")) and data.get("assistant"):
                # The observer runs faster than the user-facing text changes.
                key = (
                    visible,
                    *(
                        data.get(k)
                        for k in (
                            "stage",
                            "phase_text",
                            "level",
                            "health",
                            "rank",
                            "gold",
                            "economy",
                            "formation",
                            "watch",
                            "gear",
                            "loot",
                            "perks",
                            "assistant",
                            "checklist",
                            "layout",
                            "single",
                            "coach",
                            "can_message",
                            "ahead",
                            "blue",
                        )
                    ),
                )
            else:
                key = (data.get("changed"), visible)
            if self.last == key:
                return
            tile = render(data)
            view = tile
            width = W
            if data.get("dual") and not data.get("single"):
                width = 2224
                right = render_right(data)
                view = Image.new("RGBA", (width, H))
                view.paste(tile, (0, 0))
                view.paste(right, (width - W, 0))
                temp = D / "right.tmp.png"
                right.save(temp, compress_level=1)
                try:
                    temp.replace(D / "right.png")
                except PermissionError:
                    return
            client_width = gui.GetClientRect(target)[2]
            if 0 < client_width < 2500:
                ratio = client_width / 2560
                width = round(width * ratio)
                view = view.resize((width, round(H * ratio)), Image.Resampling.LANCZOS)
            if self.width_live != width:
                self.setFixedSize(width, view.height)
                self.width_live = width
            buf = view.tobytes()
            self.pic = G.QImage(
                buf, width, view.height, 4 * width, G.QImage.Format_RGBA8888
            ).copy()
            tmp = D / "panel.tmp.png"
            tile.save(tmp, compress_level=1)
            try:
                tmp.replace(PANEL)
            except PermissionError:
                return
            self.last = key
            if visible:
                x, y = gui.ClientToScreen(target, (0, 0))
                self.move(x + 18, y + 20)
                self.show()
                gui.SetWindowPos(
                    self.h,
                    wc.HWND_TOPMOST,
                    0,
                    0,
                    0,
                    0,
                    wc.SWP_NOMOVE | wc.SWP_NOSIZE | wc.SWP_NOACTIVATE,
                )
            else:
                self.hide()
            self.update()
            atomic(
                META, dict(pid=os.getpid(), visible=visible, hwnd=self.h, t=time.time())
            )

        def paintEvent(self, event):
            p = G.QPainter(self)
            p.drawImage(0, 0, self.pic)
            p.end()

    panel = Panel()
    app.exec_()
    atomic(META, dict(closed=True, pid=os.getpid()))
    del panel, m


if __name__ == "__main__":
    if sys.argv[1:] == ["show"]:
        try:
            overlay()
        except BaseException:
            import traceback

            (D / "panel_error.txt").write_text(traceback.format_exc(), encoding="utf-8")
    else:
        publish(*sys.argv[1:])
