"""Read a normal game's original timeline, including any trimmed queue footage."""

import json
from pathlib import Path
import re

import cv2

from .session_paths import BASE, SECONDARY

INDEX = "game.replay.json"
HEAD = "game.prefix.mp4"


def _root(folder):
    folder = Path(folder).absolute()
    if folder.parent not in (BASE / "trials", SECONDARY) or not re.fullmatch(
        r"normal[0-9]+[a-z]?", folder.name
    ):
        raise ValueError(f"不是普通匹配目录 {folder}")
    return folder.parents[2]


def _local(path, root):
    path = Path(path).absolute()
    if not path.is_relative_to(root) or path.resolve(strict=True) != path:
        raise ValueError(f"拒绝链接或越界路径 {path}")
    for p in (path, *path.parents):
        if p.is_symlink() or p.is_junction():
            raise ValueError(f"拒绝链接 {p}")
    return path


def stamp(path):
    s = path.stat()
    return [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_nlink]


def _parts(folder, index):
    root = _root(folder)
    if index["version"] != 1 or index["run"] != folder.name:
        raise ValueError("录像索引与场次不符")
    relative = Path(index["movie"])
    if relative.anchor or ".." in relative.parts or relative.suffix.lower() != ".mp4":
        raise ValueError("成片路径异常")
    movie = _local(root / relative, root / "outputs")
    paths = [movie]
    if index["cut"]:
        paths.insert(0, _local(folder / HEAD, folder))
    if [stamp(p) for p in paths] != index["parts"]:
        raise ValueError(f"{folder.name} 录像已变动，请重新核验")
    return paths


def indexed(path):
    path = Path(path).absolute()
    if path.name != "game.mkv":
        return False
    try:
        root = _root(path.parent)
    except ValueError:
        return False
    sidecar = path.with_name(INDEX)
    return sidecar.is_file() and _local(sidecar, root).is_file()


def open_recording(path, *args):
    """Prefer a verified recording. Keep legacy and non-normal captures usable."""
    path = Path(path).absolute()
    sidecar = path.with_name(INDEX)
    if indexed(path):
        try:
            index = json.loads(sidecar.read_text(encoding="utf-8"))
            return _open(path.parent, index, *args)
        except (OSError, ValueError, KeyError, TypeError, cv2.error):
            if not path.is_file():
                raise
    return cv2.VideoCapture(str(path), *args)


def _open(folder, index, *args):
    paths = _parts(folder, index)
    if not args:
        args = (cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 2])
    caps = []
    try:
        for p in paths:
            c = cv2.VideoCapture(str(p), *args)
            caps.append(c)
            if not c.isOpened() or abs(c.get(cv2.CAP_PROP_FPS) - index["fps"]) > 0.001:
                raise ValueError(f"无法按原帧率读取 {p}")
        sizes = [int(c.get(cv2.CAP_PROP_FRAME_COUNT)) for c in caps]
        if sum(sizes) != index["frames"] or sum(sizes[:-1]) != index["cut"]:
            raise ValueError("录像帧数与索引不符")
        return _Timeline(caps, index)
    except Exception:
        for c in caps:
            c.release()
        raise


class _Timeline:
    """Subset of VideoCapture used by the offline readers. Global offsets in frames."""

    def __init__(self, caps, index):
        self.caps = caps
        self.cut = index["cut"]
        self.frames = index["frames"]
        self.fps = index["fps"]
        self.part = 0

    @property
    def current(self):
        return self.caps[self.part]

    def isOpened(self):
        return all(c.isOpened() for c in self.caps)

    def release(self):
        for cap in self.caps:
            cap.release()

    def get(self, prop):
        # MP4 average rates can be 30.00000686 due to final-frame rounding.
        # Use the original nominal rate only after the packet/time checks.
        if prop == cv2.CAP_PROP_FPS:
            return self.fps
        if prop == cv2.CAP_PROP_FRAME_COUNT:
            return self.frames
        value = self.current.get(prop)
        if self.part:
            if prop == cv2.CAP_PROP_POS_FRAMES:
                value += self.cut
            if prop == cv2.CAP_PROP_POS_MSEC:
                value += self.cut * 1000 / self.fps
        return value

    def set(self, prop, value):
        if prop == cv2.CAP_PROP_POS_MSEC:
            value = int(value * self.fps / 1000 + 0.5)
        elif prop != cv2.CAP_PROP_POS_FRAMES:
            return all(c.set(prop, value) for c in self.caps)
        frame = max(0, min(int(value), self.frames))
        self.part = int(self.cut > 0 and frame >= self.cut)
        return self.current.set(cv2.CAP_PROP_POS_FRAMES, frame - self.part * self.cut)

    def grab(self):
        if (
            self.cut
            and self.part == 0
            and self.get(cv2.CAP_PROP_POS_FRAMES) >= self.cut
        ):
            if not self.set(cv2.CAP_PROP_POS_FRAMES, self.cut):
                return False
        return self.current.grab()

    def retrieve(self):
        return self.current.retrieve()

    def read(self):
        return self.retrieve() if self.grab() else (False, None)
