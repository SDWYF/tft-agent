"""Offline S19 coaching observations from already retained videos, no UI."""

from concurrent.futures import ProcessPoolExecutor
import json
import time
import cv2
from .study_shop_speed import SOURCES, BASE
from .stream_vision import StreamReader
from .game_gear import inventory

CACHE = BASE / "work" / "mentor"
OUT = BASE / "outputs" / "运营学习与十秒协同"


def scan(path):
    cv2.setNumThreads(1)
    reader = StreamReader().preload("standard")
    cap = cv2.VideoCapture(str(path), cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 2])
    if not cap.isOpened():
        raise RuntimeError(path.name)
    i = 0
    begin = time.perf_counter()
    with (CACHE / (path.stem + ".jsonl")).open("w", encoding="utf-8") as log:
        while cap.grab():
            i += 1
            if i % 12:
                continue
            ok, f = cap.retrieve()
            if not ok:
                raise RuntimeError(i)
            ts = round(cap.get(cv2.CAP_PROP_POS_MSEC) / 1000, 4)
            s = reader.read(f, panel=False)
            row = {
                k: s[k]
                for k in ("gold", "round", "level", "xp", "phase", "loc", "shop")
            }
            row.update(t=ts, items=inventory(f) if s.get("round") else [])
            log.write(json.dumps(row, ensure_ascii=False, default=int) + "\n")
            if i % 12000 == 0:
                log.flush()
                print(path.stem, i, round(time.perf_counter() - begin, 2), flush=True)
    cap.release()
    return i


def read(path):
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.endswith("\n")]


if __name__ == "__main__":
    CACHE.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(4) as pool:
        print(list(pool.map(scan, sorted(SOURCES.glob("*.mp4")))))
