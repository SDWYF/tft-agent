"""Read verified S19 regression intervals from compact fragmented MP4s.

The index is authoritative. The physical files preserve MP4 timing and
original AVC bytes; holes are ISO-BMFF free boxes. Never feed a sparse
file to an unguarded decoder for arbitrary timestamps, because a decoder
can silently jump across a hole. No input or network access is used.
"""

from __future__ import annotations

from bisect import bisect_right
from functools import lru_cache
from pathlib import Path
import json
import math

import cv2

BASE = Path(__file__).resolve().parents[1] / "data" / "vision_s19" / "hd_samples"


def index_path(code: str) -> Path:
    if code not in ("A", "B", "C", "E"):
        raise ValueError("未知高清分片")
    return BASE / code / "index.json"


def sample_path(code: str) -> Path:
    return index_path(code).with_name("gops.mp4")


@lru_cache(maxsize=4)
def _load(code):
    p = index_path(code)
    record = json.loads(p.read_text(encoding="utf-8"))
    if (
        record.get("schema") != "tft-s19-hd-gop-v1"
        or record.get("code") != code
        or record.get("file") != "gops.mp4"
        or record["bytes"] != sample_path(code).stat().st_size
    ):
        raise ValueError(f"{code} 样本文件与索引不符")
    intervals = tuple((float(lo), float(hi)) for lo, hi in record["requested"])
    if not intervals or any(
        lo < 0 or hi <= lo or i and lo <= intervals[i - 1][1]
        for i, (lo, hi) in enumerate(intervals)
    ):
        raise ValueError(f"{code} 样本区间不合法")
    return intervals, tuple(lo for lo, _ in intervals), record["fps"], record["count"]


class SampleCapture:
    """Read-only cv2.VideoCapture subset, on the original presentation timeline.

    Seeking outside the recorded coverage poisons the cursor until another
    valid seek. Missing samples raise LookupError rather than returning the
    previous scene or silently advancing to the next saved interval.
    """

    def __init__(self, code: str):
        self.code = code
        self._spans, self._starts, self._fps, self._count = _load(code)
        self._cap = cv2.VideoCapture(
            str(sample_path(code)), cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 4]
        )
        self._interval = None
        self._ready = False
        self._next = None
        if not self._cap.isOpened():
            raise OSError(f"{code} 高清样本无法解码")
        if self._cap.get(5) != self._fps or self._cap.get(7) != self._count:
            self.release()
            raise ValueError(f"{code} 样本时基与索引不匹配")
        if self._starts[0] == 0:
            self._interval = self._spans[0]
            self._next = 0

    def isOpened(self):
        return self._cap.isOpened()

    def get(self, prop):
        return self._cap.get(prop)

    def _reject(self, when):
        self._interval = None
        self._ready = False
        self._next = None
        t = "未定位" if when is None else f"{when:.6f} 秒"
        raise LookupError(
            f"{self.code} {t}不在可用高清回归区间。请查 {index_path(self.code)}"
        )

    def set(self, prop, value):
        if not self.isOpened():
            return False
        if prop not in (cv2.CAP_PROP_POS_MSEC, cv2.CAP_PROP_POS_FRAMES):
            raise ValueError("只支持按原片毫秒或按原帧号定位")
        self._interval = None
        self._next = None
        self._ready = False
        when = float(value) / (1000 if prop == cv2.CAP_PROP_POS_MSEC else self._fps)
        if not math.isfinite(when) or when < 0:
            raise ValueError("需要非负有限时间")
        i = bisect_right(self._starts, when) - 1
        if i < 0 or when > self._spans[i][1]:
            self._reject(when)
        # Delegate to the same FFmpeg backend, preserving the native SIDX,
        # edit lists, nonzero first PTS and OpenCV's fractional-fps rounding.
        if not self._cap.set(prop, float(value)):
            raise OSError(f"{self.code} 不能定位到 {when:.6f} 秒")
        self._interval = self._spans[i]
        self._next = when
        return True

    def grab(self):
        self._ready = False
        if not self.isOpened():
            return False
        if (
            self._interval is None
            or self._next is None
            or self._next > self._interval[1] + 1e-7
        ):
            self._reject(self._next)
        if not self._cap.grab():
            self._reject(self._next)
        pts = self._cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
        if (
            not self._interval[0] - 0.05 <= pts <= self._interval[1] + 0.05
            or abs(pts - self._next) > 0.05
        ):
            self._reject(pts)
        self._next = pts + 1 / self._fps
        self._ready = True
        return True

    def retrieve(self):
        if not self.isOpened():
            return False, None
        if not self._ready:
            self._reject(self._next)
        return self._cap.retrieve()

    def read(self):
        if not self.grab():
            return False, None
        return self.retrieve()

    def release(self):
        self._ready = False
        self._interval = None
        self._next = None
        self._cap.release()
