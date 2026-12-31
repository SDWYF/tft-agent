"""Offline, label-free purchase screening on locally retained VODs."""

from pathlib import Path
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import json
import time
import cv2
from .stream_vision import StreamReader, _video_bank
from .video_stream import slot
from .engine import UNITS

BASE = Path(__file__).resolve().parents[1]
OUT = BASE / "outputs" / "连买与响应"
SOURCES = BASE / "data" / "vision_s19" / "sources"


def observe(frame):
    # A dim name plate is only a reason to inspect the underlying clip.
    return tuple(cv2.mean(slot(frame, i)[49:59])[1] for i in range(1, 6))


def verify(states, slot_id):
    a, b, c, d = states
    if (
        a["shop"] != b["shop"]
        or c["shop"] != d["shop"]
        or a["gold"] != b["gold"]
        or c["gold"] != d["gold"]
    ):
        return
    if type(b["gold"]) is not int or type(c["gold"]) is not int:
        return
    if len(b["shop"]) != 5 or len(c["shop"]) != 5:
        return
    shop = list(b["shop"])
    n = shop[slot_id]
    if (
        n not in UNITS
        or shop.count("?") > 1
        or b["gold"] - c["gold"] != UNITS[n]["cost"]
    ):
        return
    shop[slot_id] = "-"
    if shop != c["shop"]:
        return
    stages = set(r.get("round") for r in states if r.get("round"))
    if len(stages) != 1 or any(
        r.get("phase") in ("choice", "carousel", "result") for r in states
    ):
        return
    return dict(
        stage=next(iter(stages)),
        slot=slot_id + 1,
        name=n,
        gold=b["gold"],
        after=c["gold"],
        shop=b["shop"],
        level=b.get("level"),
        phase=b.get("phase"),
    )


def scan(path):
    stem = path.stem
    c = cv2.VideoCapture(str(path), cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 2])
    if not c.isOpened():
        raise RuntimeError(stem)
    expected = int(c.get(7))
    samples = deque(maxlen=8)
    reader = StreamReader()
    candidates = 0
    rows = []
    i = 0
    t0 = time.perf_counter()
    try:
        while c.grab():
            i += 1
            if i % 2:
                continue
            if i % 30000 == 0:
                print(
                    stem,
                    i,
                    expected,
                    round(time.perf_counter() - t0, 1),
                    len(rows),
                    flush=True,
                )
            ok, frame = c.retrieve()
            if not ok:
                raise RuntimeError(i)
            t = c.get(cv2.CAP_PROP_POS_MSEC) / 1000
            samples.append((t, observe(frame), frame))
            if len(samples) < 8:
                continue
            for k, v in enumerate(samples[-2][1]):
                if v > 12 or samples[-1][1][k] > 12 or samples[-3][1][k] <= 12:
                    continue
                prior = [m for m in list(samples)[:-2] if m[1][k] > 23]
                if len(prior) < 2:
                    continue
                candidates += 1
                group = prior[-2:] + list(samples)[-2:]
                hit = verify([reader.read(z[2], panel=False) for z in group], k)
                if hit:
                    rows.append(dict(time=round(group[2][0], 4), **hit))
    finally:
        c.release()
    if i < expected - 3:
        raise RuntimeError((stem, i, expected))
    out = dict(
        file=path.name, frames=i, sampled=i // 2, candidates=candidates, events=rows
    )
    (OUT / (stem + ".json")).write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("done", stem, i, candidates, len(rows), flush=True)


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True, parents=True)
    cv2.setNumThreads(1)
    _video_bank()
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(scan, sorted(SOURCES.glob("*.mp4"))))
