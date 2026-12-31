"""Pair 1080p visual samples to the same moments in the original 480p VODs."""

from __future__ import annotations

import os
from pathlib import Path
import cv2
import numpy as np

from .frames import DIR, SOURCES, get


def local_hd_source(path):
    """Recognise only the project's four original names or reviewed sample packs."""
    p = Path(path)
    if p.suffix.lower() != ".mp4":
        return None
    if p.name != "gops.mp4" and not p.name.endswith("_1080p.mp4"):
        return None
    p = p.resolve()
    for code, stem in SOURCES.items():
        if p in (
            (DIR / "hd" / (stem + "_1080p.mp4")).resolve(),
            (DIR / "hd_samples" / code / "gops.mp4").resolve(),
        ):
            return code
    return None


def media(code, hd=True):
    folder, suffix = ("hd", "_1080p") if hd else ("sources", "")
    p = DIR / folder / (SOURCES[code] + suffix + ".mp4")
    if hd and (os.environ.get("TFT_HD_SAMPLES_ONLY") == "1" or not p.is_file()):
        from .hd_samples import index_path, sample_path

        if index_path(code).is_file() and sample_path(code).is_file():
            return sample_path(code)
        raise FileNotFoundError(f"缺少本地高清样本或原片 {code}")
    if not p.is_file() or not p.with_suffix(".json").is_file():
        raise FileNotFoundError(p)
    return p


def capture(code, hd=True):
    path = media(code, hd)
    if path.name == "gops.mp4":
        from .hd_samples import SampleCapture

        return SampleCapture(code)
    cap = cv2.VideoCapture(str(path), cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 4])
    if not cap.isOpened():
        raise ValueError("无法打开视频 " + str(path))
    return cap


def thumbnail(frame):
    return cv2.resize(frame, (213, 120), interpolation=cv2.INTER_AREA)


def paired(code, times):
    """Within 150ms, prefer the closest image. No ground-truth or prediction is consulted."""
    cap = capture(code)
    try:
        for t, orig, f in get(code, times):
            ref = thumbnail(f)
            cap.set(cv2.CAP_PROP_POS_MSEC, 1000 * max(0, orig - 0.15))
            best = None
            for _ in range(30):
                ok, h = cap.read()
                if not ok:
                    break
                pos = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
                if pos > orig + 0.151:
                    break
                if abs(pos - orig) > 0.151:
                    continue
                value = float(np.mean(cv2.absdiff(ref, thumbnail(h))))
                rank = value + abs(pos - orig) * 1.5
                if best is None or rank < best[0]:
                    best = rank, pos, h, value
            if not best or best[2].shape != (1080, 1920, 3):
                raise RuntimeError((code, t, "时间或尺寸不符"))
            yield t, orig, f, best[1], best[2], best[3]
    finally:
        cap.release()


def get_hd(code, times):
    for t, _, _, pos, h, _ in paired(code, times):
        yield t, pos, h


def crop_hd(f, x1, y1, x2, y2):
    """Bounds in the old layout, pixels from the native HD frame."""
    if f.shape != (1080, 1920, 3):
        raise ValueError("需要原生 1920×1080")
    return f[
        round(y1 * 1080 / 480) : round(y2 * 1080 / 480),
        round(x1 * 1920 / 852) : round(x2 * 1920 / 852),
    ]
