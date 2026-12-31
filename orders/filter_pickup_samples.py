"""Apply the same color checks to cached real detections without retaining image crops."""

import json
import cv2
from .audit_coordination import SRC
from .audit_fifth import video
from .avatar_lane import plausible


def refresh():
    c = video()
    pos = 0
    cv2.setNumThreads(1)
    with (
        (SRC / "scan.jsonl").open(encoding="utf-8") as src,
        (SRC / "filtered.jsonl").open("w", encoding="utf-8") as out,
    ):
        for line in src:
            row = json.loads(line)
            if row["drops"]:
                i = round(row["t"] * 30)
                if i - pos > 110:
                    c.set(1, i)
                    pos = i
                while pos < i:
                    if not c.grab():
                        raise RuntimeError(pos)
                    pos += 1
                ok, f = c.read()
                pos += 1
                if not ok:
                    raise RuntimeError(pos)
                b = cv2.resize(f, (2048, 1152), interpolation=cv2.INTER_AREA)
                row["drops"] = [d for d in row["drops"] if plausible(b, d)]
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
    c.release()


if __name__ == "__main__":
    refresh()
