"""Rebuild the digit bank from local A/B footage. Never used by inference."""

from collections import defaultdict
import numpy as np
import cv2
from .reader import BASE, cut, zones
from vision.hd_frames import capture

# seconds, one-based self position, health, levels by scoreboard row. ? = skip
CAL = {
    "A": [
        (270, 2, "100 100 100 100 100 100 100 100", "22222222"),
        (425, 1, "100 100 100 100 96 96 95 94", "43433333"),
        (680, 1, "100 100 100 90 84 84 ? 76", "555645?4"),
        (1080, 4, "91 87 82 78 78 58 55 37", "76776777"),
        (1165, 3, "91 78 78 76 70 50 44 37", "76767777"),
        (1460, 6, "68 55 49 40 37 36 ? 19", "878878?8"),
        (1590, 6, "68 44 40 37 35 22 19 0", "87878888"),
        (1690, 7, "59 44 37 35 30 19 13 0", "87?88988"),
        (2275, 2, "100 96 96 95 92 91 89 85", "54444444"),
        (2645, 5, "95 92 91 84 75 70 59 53", "66665666"),
        (3015, 8, "70 69 66 61 60 50 43 32", "76888776"),
        (3237, 8, "61 52 51 43 41 38 17 9", "88876776"),
    ],
    "C": [(314, 3, "40 20 8 0 0 0 0 0", "98999898")],
    "E": [
        (1165, 6, "100 100 100 100 100 100 100 100", "33333333"),
        (1276, 6, "100 100 100 100 100 95 94 94", "44444333"),
        (1498, 7, "100 97 97 96 95 87 83 82", "55555444"),
        (1609, 7, "100 97 96 90 86 81 72 68", "55555455"),
        (1868, 6, "97 96 86 81 69 51 46 39", "76766666"),
        (2201, 6, "97 85 69 64 57 29 19 17", "87888887"),
        (2682, 7, "85 37 31 30 ? ? 0 0", "88998?88"),
    ],
    "B": [
        (55, 7, "100 100 100 100 100 100 100 100", "43333433"),
        (425, 3, "100 95 94 92 91 84 83 77", "54554444"),
        (795, 2, "100 84 ? 76 73 69 56 51", "66?66657"),
        (1535, 4, "67 43 28 26 24 17 ? 0", "797889?9"),
        (1757, 6, "42 31 24 5 2 0 0 0", "89997889"),
        (3015, 4, "100 86 82 68 58 53 40 40", "77777778"),
        (3385, 4, "63 60 52 46 40 38 24 19", "87888888"),
    ],
}


def build():
    samples = defaultdict(list)
    bank = {}
    for c, spec in CAL.items():
        v = capture(c)
        try:
            for t, pos, hps, levels in spec:
                v.set(0, t * 1000)
                ok, f = v.read()
                assert ok
                g = cv2.cvtColor(f[140:820, 1690:], 6)
                if (c, t) == ("A", 270):
                    bank["hundred"] = f[274:294, 1789:1828].min(axis=2)
                if (c, t) == ("A", 1080):
                    bank["badge"] = g[285:323, 82:100].copy()
                if (c, t) == ("B", 795):
                    bank["arrow"] = g[211:249, 209:].copy()
                for i, (hp, lv) in enumerate(zip(hps.split(), levels, strict=True)):
                    a, b = zones(g, i, pos - 1, 0)
                    for roi, kind, s in (
                        (a, "me" if pos == i + 1 else "small", hp),
                        (b, "my_level" if pos == i + 1 else "small", lv),
                    ):
                        if s == "?":
                            continue
                        glyphs = cut(roi, kind)
                        if len(glyphs) == len(s):
                            for d, x in zip(s, glyphs):
                                samples[kind, int(d)].append(x)
        finally:
            v.release()
    for kind in ["me", "small", "my_level"]:
        k = 64
        arr = np.zeros((10, k, 56 if kind == "small" else 216), np.float32)
        for d in range(10):
            ss = samples[kind, d]
            if not ss:
                continue
            q = np.array(ss)
            corr = q @ np.median(q, axis=0)
            if kind != "small":
                q = q[corr.argsort()[::-1]]
                q = q[(q @ q[0]) > 0.55]
            arr[d, : min(len(q), k)] = q[:k]
        bank[kind] = arr
    np.savez_compressed(BASE / "glyphs.npz", **bank)


if __name__ == "__main__":
    build()
