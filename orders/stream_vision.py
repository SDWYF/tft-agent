"""Persistent, offline-only reader for trial screenshots and recorded S19 video.

Modes refer to calibrated image layouts. Neither the shape nor a successful
match identifies a user, an active game, or permission to act. Only local
regular image files and recorded videos are supported by the source adapter.
No camera, window, input or network adapters are imported.
"""

from __future__ import annotations

from collections import Counter
from copy import copy, deepcopy
from functools import lru_cache
from math import isfinite
from os import PathLike
from pathlib import Path
from time import perf_counter_ns

import cv2
import numpy as np

from vision.frames import load
from .recordings import indexed, open_recording
from .board_vision import Eyes, detect, layout, ncc
from .hud_reader import HudReader
from .trial_hud import REGIONS, _patch
from .trial_reader import TrialReader, locate, sample
from .shop_reader import normalize
from .video_stream import CARDS, anchor, gray, slot, digits

_IMAGES = {".jpeg", ".jpg", ".png", ".bmp", ".webp"}
_VIDEOS = {".mp4", ".avi", ".mkv", ".mov", ".webm"}
_TRIAL = {(1152, 2048), (1440, 2560)}
_STANDARD = {(480, 852), (1080, 1920)}


def _file(source):
    if not isinstance(source, (str, PathLike)):
        raise TypeError("只接受本地文件路径")
    path = Path(source)
    if str(path).startswith(("\\\\", "//")) or "://" in str(source):
        raise ValueError("不接受网络来源")
    if path.name.endswith("_1080p.mp4"):
        from vision.hd_frames import local_hd_source, media

        code = local_hd_source(path)
        if code:
            path = media(code)
    if indexed(path):
        return path.absolute()
    path = path.resolve(strict=True)
    if str(path).startswith(("\\\\", "//")) or not path.is_file():
        raise ValueError("只接受本地普通文件")
    return path


def iter_frames(source, *, start_s=0, duration_s=None, step=1, image_fps=1.0):
    """Yield (absolute zero-based index, presentation seconds, BGR frame).

    A single path may be an image or video. An iterable of paths represents a
    screenshot sequence in the supplied order, spaced at 1/image_fps seconds.
    The timestamp range is half-open. The first eligible frame is never
    skipped by step. Closing the generator also closes the decoder.
    """
    if (
        not isinstance(step, int)
        or isinstance(step, bool)
        or step < 1
        or not isfinite(start_s)
        or start_s < 0
        or (duration_s is not None and (not isfinite(duration_s) or duration_s <= 0))
        or not isfinite(image_fps)
        or image_fps <= 0
    ):
        raise ValueError("请检查起始时间、片段长度、采样步长和图像帧率")
    end_s = float("inf") if duration_s is None else start_s + duration_s
    if isinstance(source, (str, PathLike)):
        p = _file(source)
        if p.suffix.lower() in _VIDEOS:
            yield from _video(p, start_s, end_s, step)
            return
        source = (p,)
    count = 0
    for i, name in enumerate(source):
        t = i / image_fps
        if t >= end_s:
            break
        if t < start_s:
            continue
        count += 1
        if (count - 1) % step:
            continue
        p = _file(name)
        if p.suffix.lower() not in _IMAGES:
            raise ValueError("图像序列仅接受图片")
        frame = load(p)
        if frame is None:
            raise ValueError(f"图片解码失败 {p.name}")
        yield i, t, frame


def _video(path, start, end, step):
    # A checked media file only. Never accept an integer backend ID,
    # a playlist, a live stream, or a user-formatted pipeline.
    if path.name == "gops.mp4":
        from vision.hd_frames import local_hd_source

        code = local_hd_source(path)
    else:
        code = None
    if code:
        from vision.hd_samples import SampleCapture

        cap = SampleCapture(code)
    else:
        cap = open_recording(path, cv2.CAP_FFMPEG)
    try:
        if not cap.isOpened():
            raise ValueError(f"无法解码 {path.name}")
        if start and not cap.set(cv2.CAP_PROP_POS_MSEC, start * 1000):
            raise ValueError("无法定位输入时间")
        i = round(cap.get(cv2.CAP_PROP_POS_FRAMES))
        prev = -1.0
        count = 0
        while cap.grab():
            pts = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
            if not isfinite(pts) or pts <= prev:
                raise ValueError("录像时间戳异常")
            prev = pts
            if pts >= end - 1e-9:  # Exclude a final PTS equal to start + duration after rounding.
                break
            if pts >= start:
                if count % step == 0:
                    ok, f = cap.retrieve()
                    if not ok or f is None:
                        raise ValueError(f"无法解码第 {i} 帧")
                    yield i, pts, f
                count += 1
            i += 1
    finally:
        cap.release()


@lru_cache(maxsize=1)
def _bank():
    return TrialReader()


@lru_cache(maxsize=1)
def _standard():
    return HudReader()


@lru_cache(maxsize=1)
def _video_bank():
    # Union of pre-existing reviewed banks. Keep trial calibration unchanged.
    # Some extra anchors are from the same game, so this is not blind testing.
    bank = copy(_bank())
    bank.shop = copy(bank.shop)
    shop = bank.shop
    shop.portraits = dict(shop.portraits)
    for name, code, seconds, position in CARDS:
        if name not in shop.portraits:
            shop.portraits[name] = slot(anchor(code, seconds), position)[
                1:44, 2:-2
            ].copy()
    shop.names = tuple(shop.portraits)
    shop.library = normalize([p[::2, ::2] for p in shop.portraits.values()])
    return bank


@lru_cache(maxsize=1)
def _stars():
    return tuple(sample(i)[190:215, 1890:1940].copy() for i in (16, 34))


@lru_cache(maxsize=1)
def _portraits():
    return normalize([t[:, 30:72] for t in _bank().shop.portraits.values()])


def _panel(f, bank):
    tile = f[190:215, 1890:1940]
    one, two = (ncc(tile, t) for t in _stars())
    # A blank or ambiguous header is not a positive portrait identification.
    if max(one, two) <= 0.91 or abs(one - two) <= 0.17:
        return dict(name=None, score=None, lead=None, stars=None)
    # Same sliding NCC as trial_reader.detail: vectorize 64 candidate crops
    # against all calibrated portraits rather than making 64 OpenCV calls.
    panel = cv2.cvtColor(f[180:405, 1765:], cv2.COLOR_BGR2GRAY)
    crop = cv2.resize(
        panel, None, fx=1 / 3.15, fy=1 / 3.15, interpolation=cv2.INTER_AREA
    )[12:62, 38:87]
    views = np.lib.stride_tricks.sliding_window_view(crop, (43, 42)).reshape(64, -1)
    scores = np.einsum("ij,kj->ik", _portraits(), normalize(views), optimize=False).max(
        axis=1
    )
    other, first = np.argsort(scores)[-2:]
    score = float(scores[first])
    lead = score - float(scores[other])
    name = bank.shop.names[first] if score >= 0.88 and lead >= 0.14 else None
    return dict(
        name=name,
        score=round(score, 3),
        lead=round(lead, 3),
        stars=(1 if one > two else 2) if name else None,
    )


def _trial_projection(raw):
    if raw.shape[:2] == (1152, 2048):
        return raw
    # All boundaries align to 4 normalized / 5 source pixels, so the AREA
    # filter has exactly the same support as a full-size resize. Keep every
    # region consumed below: board, shop, portrait, map landmarks, HUD count.
    f = np.zeros((1152, 2048, 3), np.uint8)
    for x, y, u, v in (
        (0, 288, 2048, 828),
        (280, 936, 1760, 1152),
        (1764, 180, 2048, 408),
        (280, 88, 360, 172),
        (1288, 68, 1372, 152),
        (1220, 880, 1300, 960),
        (760, 4, 792, 32),
        (960, 244, 1188, 288),
    ):
        cv2.resize(
            raw[y * 5 // 4 : v * 5 // 4, x * 5 // 4 : u * 5 // 4],
            (u - x, v - y),
            dst=f[y:v, x:u],
            interpolation=cv2.INTER_AREA,
        )
    return f


def _trial_hud(f, bank):
    hud = bank.hud.read(f)
    # Same sparse stage/occupancy checks as TrialReader. In particular,
    # never turn a bar count into an inferred population digit.
    parts = {
        k: _patch(f, k) for k in ("round", "level", "label", "xp", "left", "right")
    }
    for stage, level, templates in bank.stages:
        if not all(ncc(parts[k], t) > 0.963 for k, t in templates.items()):
            continue
        hud.update(round=stage, level=level, count=None, phase="unknown", xp=None)
        counts = {
            num
            for lv, num, lft, rgt in bank.pop
            if lv == level
            and ncc(parts["left"], lft) > 0.79
            and ncc(parts["right"], rgt) > 0.78
        }
        if (
            len(counts) == 1
            and hud["battle_button"]
            and not hud["dragging"]
            and hud["evidence"]["dark_fraction"] < 0.10
        ):
            hud.update(count=counts.pop(), phase="prepare")
        break
    return {
        k: hud[k]
        for k in ("round", "level", "count", "xp", "locked", "phase", "dragging")
    } | {"button": hud["battle_button"]}


def balance_parts(examples):
    """Reviewed two-digit balances share two fixed glyph positions."""
    labels = [(str(v), tile) for v, tile in examples if 10 <= v < 100]
    return [
        (
            np.array([int(v[i]) for v, _ in labels]),
            normalize([z[:, i * 7 : i * 7 + 7] for _, z in labels]),
        )
        for i in range(2)
    ]


@lru_cache(maxsize=1)
def _parts():
    return balance_parts(_video_bank().shop.numbers)


def split_balance(tile, parts=None):
    if tile.shape != (10, 14):
        return None
    total = 0
    for i, (labels, bank) in enumerate(parts if parts is not None else _parts()):
        scores = bank @ normalize([tile[:, i * 7 : i * 7 + 7]])[0]
        best = int(scores.argmax())
        others = scores[labels != labels[best]]
        if not len(others) or scores[best] < 0.96 or scores[best] - others.max() < 0.09:
            return None
        total = 10 * total + int(labels[best])
    return total


def _economy(a, bank, trial):
    g = gray(a)
    econ = Eyes.economy(bank, a, g)
    if not trial and econ["gold"] is None:
        econ["gold"] = split_balance(digits(g))
    # A masked image must not look like five sold cards. Reject individual
    # dark, completely flat slots too. The trial cursor exception below is
    # restricted to a textured slot with matching edges and a dark price row.
    for j, v in enumerate(econ["shop"], 1):
        card = slot(g, j)
        if v == "-" and card.std() < 1:
            econ["shop"][j - 1] = "?"
        if not trial or v != "?":
            continue
        edges = np.r_[0:14, 65:79]
        if (
            card[49:59].mean() < 12
            and np.percentile(card, 96) < 78
            and np.abs(card[:, edges].astype(float) - bank.empty[:, edges]).mean() < 4
            and card.std() > 3
        ):
            econ["shop"][j - 1] = "-"
    return econ


class StreamReader:
    """One serial consumer per source. Templates are shared read-only.

    reset() clears all per-stream state. Caches retain only the last frame
    and the last exact dependent regions, never a prediction keyed by time,
    input filename, or round. Results are separate copies for downstream use.
    """

    def __init__(self, *, incremental=True):
        self.incremental = incremental
        self.reset()

    def preload(self, *modes):
        for mode in modes or ("trial", "standard"):
            if mode not in ("trial", "standard"):
                raise ValueError("未知布局")
            _bank()
            if mode == "trial":
                _stars()
                _portraits()
            else:
                _standard()
                _video_bank()
        return self

    def reset(self):
        self._last = None
        self._result = None
        self._cache = {}
        self._seen = Counter()
        self._hits = Counter()
        self._timing = Counter()
        self._shape = None

    def stats(self):
        n = self._seen["frames"]
        return dict(
            frames=n,
            duplicates=self._seen["duplicates"],
            trial=self._seen["trial"],
            standard=self._seen["standard"],
            ready=self._seen["ready"],
            cache_hits=dict(self._hits),
            computed={
                k: v
                for k, v in self._seen.items()
                if k not in {"frames", "duplicates", "trial", "standard", "ready"}
            },
            mean_ms=round(self._timing["total"] / max(1, n) / 1e6, 3),
            max_ms=round(self._timing["max"] / 1e6, 3),
        )

    def _component(self, name, regions, compute):
        if self.incremental and name in self._cache:
            prior, result = self._cache[name]
            if all(
                cv2.norm(a, b, cv2.NORM_INF) == 0
                for a, b in zip(regions, prior, strict=True)
            ):
                self._hits[name] += 1
                return result
        result = compute()
        self._seen[name] += 1
        if self.incremental:
            self._cache[name] = (tuple(r.copy() for r in regions), result)
        return result

    def read(self, frame, *, panel=True):
        t0 = perf_counter_ns()
        if (
            not isinstance(frame, np.ndarray)
            or frame.dtype != np.uint8
            or frame.ndim != 3
            or frame.shape[2] != 3
            or frame.shape[:2] not in _TRIAL | _STANDARD
        ):
            raise ValueError("仅接收已校准尺寸的 BGR uint8 帧")
        mode = "trial" if frame.shape[:2] in _TRIAL else "standard"
        signature = frame.shape, bool(panel)
        if self._shape != signature:
            self._last = None
            self._cache.clear()
            self._shape = signature
        if self._last is not None and cv2.norm(frame, self._last, cv2.NORM_INF) == 0:
            self._seen["duplicates"] += 1
        else:
            self._result = (
                self._trial(frame, panel) if mode == "trial" else self._vod(frame)
            )
            if self.incremental:
                self._last = frame.copy()
        self._seen["frames"] += 1
        self._seen[mode] += 1
        self._seen["ready"] += int(self._result["ready"])
        result = deepcopy(self._result)
        elapsed = perf_counter_ns() - t0
        self._timing["total"] += elapsed
        self._timing["max"] = max(self._timing["max"], elapsed)
        return result

    def _trial(self, raw, panel):
        bank = _bank()
        f = _trial_projection(raw)
        areas = [f[y:v, x:u] for x, y, u, v in REGIONS.values()]
        areas.append(f[450:726, 580:1430])
        hud = self._component("hud", areas, lambda: _trial_hud(f, bank))
        refs = [f[y : y + 80, x : x + 80] for x, y, _ in bank.anchors]
        votes = self._component(
            "anchors",
            refs,
            lambda: sum(
                ncc(r, a) > 0.8 for r, (_, _, a) in zip(refs, bank.anchors, strict=True)
            ),
        )

        # Aligned crop boundaries give exactly 5 output rows per 12 input rows.
        # Do not rescale the entire board just to reread the shop and gold.
        def down(y, v):
            tile = np.zeros((480, 852, 3), np.uint8)
            tile[y:v] = cv2.resize(
                f[y * 12 // 5 : v * 12 // 5], (852, v - y), interpolation=cv2.INTER_AREA
            )
            return tile

        econ = self._component(
            "economy",
            [f[944:972, 1008:1048], f[996:1144, 516:1576]],
            lambda: _economy(down(390, 480), bank, True),
        )
        loc, off = self._component("bars", [f[288:828]], lambda: locate(down(120, 345)))
        d = (
            self._component("detail", [f[180:405, 1765:]], lambda: _panel(f, bank))
            if panel
            else None
        )
        count = sum(k.startswith("r") for k in loc)
        ready = (
            votes >= 4
            and hud["phase"] == "prepare"
            and hud["locked"] is False
            and not off
            and count == hud["count"]
            and econ["gold"] is not None
            and "?" not in econ["shop"]
        )
        if votes < 4:
            hud = dict(hud, phase="unknown")
        return dict(
            mode="trial",
            ready=ready,
            votes=votes,
            loc=loc,
            off=off,
            detail=d,
            **hud,
            **econ,
        )

    def _vod(self, raw):
        a = layout(raw)
        g = gray(a)
        econ = self._component(
            "economy",
            [g[394:404, 421:435], g[416:476, 216:655]],
            lambda: _economy(a, _video_bank(), False),
        )
        loc, off = self._component("bars", [a[120:342, 145:680]], lambda: detect(a))
        hud = _standard().read(a)
        hud.pop("evidence", None)
        return dict(
            mode="standard",
            ready=False,
            votes=0,
            loc=loc,
            off=off,
            detail=None,
            button=False,
            dragging=False,
            **hud,
            **econ,
        )
