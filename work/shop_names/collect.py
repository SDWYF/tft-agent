from pathlib import Path
import json, cv2, numpy as np
from collections import defaultdict
from orders.recordings import open_recording
from orders.engine import UNITS

P = Path(__file__).parent
F = Path("local/trials")


def source(n):
    if n == 5:
        return Path("work/trials/normal05c")
    return (F if n >= 8 else Path("work/trials")) / f"normal{n:02d}"


def shops(n):
    path = source(n)
    t0 = json.loads((path / "game.json").read_text(encoding="utf8"))["wall"]
    rows = defaultdict(list)
    with (path / "events.jsonl").open(encoding="utf8") as fp:
        for line in fp:
            r = json.loads(line)
            row = tuple(r["obs"].get("shop") or ())
            if len(row) == 5:
                rows[row].append(round(r["wall"] - t0, 2))
    return rows


def take(c, t):
    c.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
    ok, f = c.read()
    assert ok, (c, t)
    return f


def collect(n):
    c = open_recording(source(n) / "game.mkv")
    rows = shops(n)
    print(n, len(rows), set(UNITS).difference(*rows), flush=True)
    out = {}
    for row, ts in sorted(rows.items(), key=lambda k: -len(k[1])):
        if len(ts) < 3 or not set(row).intersection(UNITS).difference(out):
            continue
        t = ts[len(ts) // 2]
        f = take(c, t)
        for i, name in enumerate(row):
            if name in UNITS and name not in out:
                out[name] = (t, i + 1)
                x = 484 + round(i * 202.5)
                np.save(P / f"{n}_{name}.npy", f[1037:1075, x : x + 159])
    (P / f"{n}.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf8")
    c.release()


if __name__ == "__main__":
    for n in (8, 7, 6, 10):
        collect(n)
