"""Record only the TFT window. Native capture, shared latest frame, and a separate game-audio stem."""

from __future__ import annotations
import os
import mmap
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import threading
import time
import traceback

import cv2
import numpy as np

from .trial_status import game, atomic, read_json

from .session_paths import D, ASSETS

D.mkdir(exist_ok=True, parents=True)
sys.path.insert(0, str(ASSETS / "capturelib"))
MAP = "Local\\SoloTrialFrames02"
SIZE = 2560 * 1440 * 4 + 64
FPS = 30
CLOCK = time.perf_counter


class Shared:
    def __init__(self):
        self.block = mmap.mmap(-1, SIZE, tagname=MAP)
        self.a = np.ndarray(
            (1440, 2560, 4), dtype=np.uint8, buffer=self.block, offset=64
        )

    def pull(self):
        for _ in range(15):
            version, t, hwnd = struct.unpack_from("<QdQ", self.block, 0)
            if version % 2 == 0 and version and 0 <= CLOCK() - t < 0.3:
                bgr = cv2.cvtColor(self.a, cv2.COLOR_BGRA2BGR)
                if version == struct.unpack_from("<Q", self.block)[0]:
                    return bgr, t, hwnd
            time.sleep(0.003)
        raise RuntimeError("录制画面过期")

    def push(self, f, version, t, hwnd):
        struct.pack_into("<QdQ", self.block, 0, version * 2 - 1, t, hwnd)
        np.copyto(self.a, f)
        struct.pack_into("<Q", self.block, 0, version * 2)

    def close(self):
        del self.a
        self.block.close()


def write_preview(frame, path):
    cv2.imencode(".jpg", frame, [1, 93])[1].tofile(str(path))


def blend(img, art, x=14, y=15):
    # alpha is calculated only on commentary updates
    rgb, trans = art
    h, w = rgb.shape[:2]
    roi = img[y : y + h, x : x + w]
    roi[:] = cv2.add(rgb, cv2.multiply(roi, trans, scale=1 / 255.0))


def artwork(data):
    tile = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_UNCHANGED)
    if tile is None or tile.shape[2] != 4:
        raise ValueError("解说卡片不可用")
    tile = cv2.resize(tile, (455, 185), interpolation=cv2.INTER_AREA)
    alpha = cv2.merge([tile[:, :, 3]] * 3)
    return cv2.multiply(tile[:, :, :3].copy(), alpha, scale=1 / 255.0), cv2.bitwise_not(
        alpha
    )


class Capture:
    def __init__(self, h):
        from windows_capture import WindowsCapture

        self.h = h
        self.frame = None
        self.ready = threading.Event()
        self.error = None
        self.serial = 0
        self.last = 0.0
        self.cap = WindowsCapture(window_hwnd=h, cursor_capture=True)

        @self.cap.event
        def on_frame_arrived(frame, control):
            t = CLOCK()
            if t - self.last < 0.015:
                return
            self.last = t
            if frame.width < 1280 or abs(frame.width * 9 - frame.height * 16) > 40:
                return
            self.serial += 1
            self.frame = (frame.frame_buffer.copy(), self.serial, t)
            self.ready.set()

        @self.cap.event
        def on_closed():
            self.error = "游戏窗口已关闭"

        self.ctl = self.cap.start_free_threaded()
        if not self.ready.wait(7):
            raise RuntimeError("未收到游戏窗口画面")

    def close(self):
        self.ctl.stop()


def record(tag, audio=True, duration=4200):
    import win32process
    import win32event
    import win32api

    lock = win32event.CreateMutex(None, False, "Local\\SoloTrialRecorder02")
    if win32api.GetLastError() == 183:
        raise RuntimeError("录制已在进行")
    h = game()
    pid = win32process.GetWindowThreadProcessId(h)[1]
    cv2.setNumThreads(3)
    stop = D / (tag + ".stop")
    astop = D / (tag + ".astop")
    video = D / (tag + ".mkv")
    wav = D / (tag + ".wav")
    if any(p.exists() for p in (stop, astop, video, wav)):
        raise ValueError("该段已存在，拒绝覆盖")
    cap = Capture(h)
    frame = Shared()
    meta = dict(
        tag=tag,
        pid=os.getpid(),
        game=pid,
        hwnd=h,
        fps=FPS,
        frames=0,
        closed=False,
        sound=audio,
    )
    out = D / (tag + ".json")
    proc = audio_proc = None
    last_art = 0
    art = None
    prev = -1
    repeats = 0
    started = None
    with (D / (tag + ".fflog")).open("wb") as err:
        try:
            cmd = [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-nostdin",
                "-n",
                "-f",
                "rawvideo",
                "-video_size",
                "1920x1080",
                "-framerate",
                str(FPS),
                "-pix_fmt",
                "bgr24",
                "-i",
                "pipe:0",
                "-an",
                "-c:v",
                "h264_nvenc",
                "-profile:v",
                "high",
                "-preset",
                "p4",
                "-tune",
                "hq",
                "-rc",
                "vbr",
                "-cq",
                "19",
                "-b:v",
                "7M",
                "-maxrate",
                "13M",
                "-bufsize",
                "26M",
                "-g",
                "60",
                "-pix_fmt",
                "yuv420p",
                "-colorspace",
                "bt709",
                "-color_primaries",
                "bt709",
                "-color_trc",
                "bt709",
                "-vf",
                "scale=in_range=full:out_range=tv:out_color_matrix=bt709",
                "-cluster_time_limit",
                "1500",
                str(video),
            ]
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=err,
                creationflags=subprocess.CREATE_NO_WINDOW,
                bufsize=0,
            )
            if audio:
                binary = ASSETS / "audio_src/TFTProcessAudio.exe"
                audio_proc = subprocess.Popen(
                    [str(binary), "capture", str(pid), str(wav), str(astop)],
                    stdout=err,
                    stderr=err,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
                begin = CLOCK()
                while not Path(str(wav) + ".ready").exists():
                    if audio_proc.poll() is not None or CLOCK() - begin > 8:
                        raise RuntimeError("进程音频未就绪")
                    time.sleep(0.025)
            started = CLOCK()
            wall = time.time()
            meta.update(start=started, wall=wall)
            i = 0
            late = 0
            mark = 0
            right_art = None
            last_reset = started
            while not stop.exists() and CLOCK() - started < duration:
                if cap.error:
                    raise RuntimeError(cap.error)
                if audio_proc and audio_proc.poll() is not None:
                    raise RuntimeError("游戏音频意外结束")
                target = started + i / FPS
                delay = target - CLOCK()
                if delay > 0.001:
                    time.sleep(delay)
                raw, serial, t = cap.frame
                if CLOCK() - t > 2 and CLOCK() - last_reset > 4:
                    last_reset = CLOCK()
                    if game() != h:
                        raise RuntimeError("录制窗口已更换")
                    other = Capture(h)
                    cap.close()
                    cap = other
                    meta["restarts"] = meta.get("restarts", 0) + 1
                    raw, serial, t = cap.frame
                if serial == prev:
                    repeats += 1
                if i % 2 == 0:
                    shared = (
                        raw
                        if raw.shape[:2] == (1440, 2560)
                        else cv2.resize(
                            raw, (2560, 1440), interpolation=cv2.INTER_LINEAR
                        )
                    )
                    frame.push(shared, serial, t, h)
                    meta["native_size"] = list(raw.shape[1::-1])
                prev = serial
                picture = cv2.cvtColor(
                    cv2.resize(raw, (1920, 1080), interpolation=cv2.INTER_LINEAR),
                    cv2.COLOR_BGRA2BGR,
                )
                if i % 3 == 0:
                    try:
                        ts = (D / "panel.png").stat().st_mtime_ns
                        if ts != last_art:
                            art = artwork((D / "panel.png").read_bytes())
                            card = read_json(D / "commentary.json")
                            right_art = (
                                artwork((D / "right.png").read_bytes())
                                if card.get("dual")
                                and not card.get("single")
                                and (D / "right.png").is_file()
                                else None
                            )
                            last_art = ts
                            mark = card.get("kind", "")
                    except OSError:
                        pass
                if art is not None:
                    blend(picture, art, 14, 228 if mark == "done" else 15)
                if right_art is not None:
                    blend(picture, right_art, 1227, 228 if mark == "done" else 15)
                if i in (5, 60) or i % 600 == 599:
                    write_preview(picture, D / (tag + ".preview.jpg"))
                if -delay > 0.08:
                    late += 1
                if i % 30 == 0:
                    if shutil.disk_usage(D).free < 3 * 1024**3:
                        raise RuntimeError("剩余空间不足3GB")
                    meta.update(
                        frames=i,
                        age=round(CLOCK() - t, 3),
                        wall_now=time.time(),
                        duplicates=repeats,
                        late=late,
                    )
                    atomic(out, meta)
                buf = memoryview(picture).cast("B")
                while buf:
                    n = proc.stdin.write(buf)
                    if not n:
                        raise RuntimeError("视频编码管道已关闭")
                    buf = buf[n:]
                i += 1
            meta.update(
                frames=i, late=late, duplicates=repeats, elapsed=CLOCK() - started
            )
        except Exception:
            meta["failed"] = traceback.format_exc()
        finally:
            if audio_proc:
                astop.write_text("stop", encoding="utf-8")
            if proc:
                proc.stdin.close()
                meta["encode_exit"] = proc.wait(timeout=20)
            if audio_proc:
                meta["sound_exit"] = audio_proc.wait(timeout=20)
            meta["closed"] = True
            atomic(out, meta)
            frame.close()
            cap.close()
            del lock


if __name__ == "__main__":
    try:
        record(sys.argv[1], "--silent" not in sys.argv, float(sys.argv[2]))
    except Exception:
        (D / (sys.argv[1] + ".fatal")).write_text(
            traceback.format_exc(), encoding="utf-8"
        )
        raise
