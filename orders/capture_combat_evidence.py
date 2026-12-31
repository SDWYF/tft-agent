"""Subsample the saved normal06 video according to real observer timestamps, no desktop."""

from .audit_fifth import video, read, start
from .avatar_lane import scan
from .board_vision import detect, layout
from .combat_window import carousel
from pathlib import Path
import cv2
import json
import time

WD = Path(__file__).resolve().parents[1] / "work/combat"


def main():
    cap = video()
    cv2.setNumThreads(1)
    pos = 0
    last = -1
    count = 0
    begin = time.perf_counter()
    with (WD / "scan.jsonl").open("w", encoding="utf-8") as fp:
        for num, r in enumerate(read("events"), 1):
            o = r["obs"]
            t = int(r["token"]) / 1000 - start
            if (
                not o["stage"]
                or carousel(o["stage"])
                or o["phase"] == "choice"
                or t - last < 0.19
            ):
                continue
            last = t
            i = round(t * 30)
            if i - pos > 160:
                cap.set(1, i)
                pos = i
            while pos < i:
                if not cap.grab():
                    raise RuntimeError(pos)
                pos += 1
            ok, x = cap.read()
            pos += 1
            if not ok:
                break
            f = cv2.resize(x, (2048, 1152), interpolation=cv2.INTER_AREA)
            loc, off = detect(layout(f))
            a = time.perf_counter()
            obj = scan(
                f,
                dict(loc=loc, off=off, mode="normal", phase=o["phase"]),
                o.get("health"),
            )
            ms = round((time.perf_counter() - a) * 1000, 3)
            fp.write(
                json.dumps(dict(index=num, t=t, ms=ms, loc=loc, **obj), default=int)
                + "\n"
            )
            count += 1
            if count % 500 == 0:
                fp.flush()
                print(num, count, round(time.perf_counter() - begin, 2), flush=True)
    print(count)
    cap.release()


if __name__ == "__main__":
    main()
