"""A single visible TFT client. No keyboard hooks, memory access or focus stealing."""

from __future__ import annotations

import ctypes as ct
import time

import cv2
import numpy as np

from .trial_status import STOP, game


class TrialWindow:
    def __init__(self):
        import win32gui
        import win32api
        import win32process
        import win32ui

        self.gui, self.api, self.proc, self.ui = (
            win32gui,
            win32api,
            win32process,
            win32ui,
        )
        ct.windll.user32.SetProcessDPIAware()
        self.h = game()
        self.pid = self.proc.GetWindowThreadProcessId(self.h)[1]
        self.size = self.gui.GetClientRect(self.h)[2:]
        if self.size not in ((2560, 1440), (2048, 1152), (2400, 1350), (1920, 1080)):
            raise ValueError(f"未校准的窗口尺寸 {self.size}")
        self.origin = self.gui.ClientToScreen(self.h, (0, 0))
        self.deadline = 0
        self.prev = None
        self.last_frame = 0
        self.clicks = []

    def guard(self, active=False):
        h, g = self.h, self.gui
        if (
            not g.IsWindow(h)
            or not g.IsWindowVisible(h)
            or g.IsIconic(h)
            or self.proc.GetWindowThreadProcessId(h)[1] != self.pid
            or g.GetClientRect(h)[2:] != self.size
            or g.ClientToScreen(h, (0, 0)) != self.origin
        ):
            raise RuntimeError("对局已退出、最小化或窗口发生变化")
        if active:
            if time.monotonic() >= self.deadline or STOP.exists():
                raise RuntimeError("动作超时或已手动停止")
            if g.GetForegroundWindow() != h:
                raise RuntimeError("游戏已切到后台，停止输入")
            if any(
                self.api.GetAsyncKeyState(key) & 0x8000
                for key in (1, 2, 16, 17, 18, 27)
            ):
                raise RuntimeError("有按键或鼠标操作，停止输入")
            if (
                self.prev
                and max(abs(a - b) for a, b in zip(self.api.GetCursorPos(), self.prev))
                > 1
            ):
                raise RuntimeError("检测到鼠标移动，停止输入")

    def capture(self):
        self.guard()
        w, h = self.size
        ui, g = self.ui, self.gui
        dc = g.GetDC(self.h)
        src = ui.CreateDCFromHandle(dc)
        mem = src.CreateCompatibleDC()
        bmp = ui.CreateBitmap()
        bmp.CreateCompatibleBitmap(src, w, h)
        old = mem.SelectObject(bmp)
        try:
            if not ct.windll.user32.PrintWindow(self.h, mem.GetSafeHdc(), 3):
                raise RuntimeError("无法获取游戏窗口")
            raw = np.frombuffer(bmp.GetBitmapBits(True), np.uint8).reshape(h, w, 4)
            frame = cv2.cvtColor(raw, cv2.COLOR_BGRA2BGR)
            if self.size in ((2400, 1350), (1920, 1080)):
                frame = cv2.resize(frame, (2048, 1152), interpolation=cv2.INTER_AREA)
            self.last_frame = time.monotonic()
            return frame
        finally:
            mem.SelectObject(old)
            mem.DeleteDC()
            g.DeleteObject(bmp.GetHandle())
            g.ReleaseDC(self.h, dc)

    def point(self, x, y):
        """Coordinates normalized to a 2048 x 1152 client. No focus change."""
        self.guard(True)
        if not (0 < x < 2048 and 0 < y < 1152):
            raise ValueError("坐标越界")
        p = tuple(
            a + round(v * s / ref)
            for a, v, s, ref in zip(self.origin, (x, y), self.size, (2048, 1152))
        )
        if self.gui.WindowFromPoint(p) != self.h:
            raise RuntimeError("点击位置被其他窗口覆盖")
        self.api.SetCursorPos(p)
        self.prev = p
        time.sleep(0.038)
        self.guard(True)

    def click(self, x, y, right=False):
        self.point(x, y)
        if (
            self.gui.WindowFromPoint(self.prev) != self.h
            or time.monotonic() - self.last_frame > 0.55
        ):
            raise RuntimeError("画面已过期或鼠标位置不可用")
        down, up = (8, 16) if right else (2, 4)
        self.clicks.append(time.monotonic())
        self.api.mouse_event(down, 0, 0, 0, 0)
        try:
            time.sleep(0.034)
        finally:
            self.api.mouse_event(up, 0, 0, 0, 0)
        # Windows may update the asynchronous button state just after mouse_event returns.
        time.sleep(0.022)
