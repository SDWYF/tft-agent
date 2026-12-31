"""Mine conservative evidence pairs. A sale, passive income or round transition is not an XP click."""

import json
import cv2
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import tft
from .engine import ITEMS, UNITS, NEED
from .mentor_scan import CACHE, SOURCES, OUT, read
from .gear_steward import read_icons
from .board_vision import layout, detect
from .game_gear import inventory
from .stream_vision import StreamReader


def candidate(a, b):
    if (
        not a["round"]
        or b["round"] != a["round"]
        or not a["level"]
        or not b["level"]
        or a["gold"] is None
        or b["gold"] is None
    ):
        return
    diff = a["gold"] - b["gold"]
    if len(a["shop"]) != 5 or len(b["shop"]) != 5 or diff <= 0:
        return
    changed = sum(x != y and "?" not in (x, y) for x, y in zip(a["shop"], b["shop"]))
    if (
        diff == 2
        and a["level"] == b["level"]
        and a["xp"] == b["xp"]
        and changed >= 4
        and sum(n in UNITS for n in b["shop"]) >= 4
    ):
        return "roll"
    if diff % 4 or b["shop"] != a["shop"] or a["shop"].count("?") > 1:
        return
    if a["xp"] is None or b["xp"] is None or a["level"] >= 10:
        return
    if b["level"] == a["level"] and b["xp"] - a["xp"] == diff:
        return "xp"
    if b["level"] == a["level"] + 1 and NEED[a["level"]] - a["xp"] + b["xp"] == diff:
        return "level"


def compact(r):
    return {
        k: r[k]
        for k in ("t", "gold", "level", "xp", "round", "phase", "shop", "items", "loc")
    }


def visual(c, t):
    c.set(0, t * 1000)
    ok, f = c.read()
    if not ok:
        raise RuntimeError(t)
    loc = detect(layout(f))[0]
    items = read_icons(
        cv2.resize(f, (2048, 1152)), loc, {k: dict(gear=None) for k in loc}
    )
    return {k: [p["name"] for p in v] for k, v in items.items()}, inventory(f)


def pinned(s):
    return (s["gold"], s["level"], s["xp"], tuple(s["shop"]), s["round"])


def verify_roll(c, t, reader):
    c.set(0, (t - 0.4) * 1000)
    prev = None
    stable = []
    for _ in range(39):
        ok, frame = c.read()
        if not ok:
            break
        s = reader.read(frame, panel=False)
        key = (s["gold"], s["level"], s["xp"], tuple(s["shop"]), s["round"])
        if key == prev and (not stable or key != stable[-1]):
            stable.append(key)
        prev = key
    return stable


def mine(file):
    cv2.setNumThreads(1)
    rows = read(file)
    c = cv2.VideoCapture(
        str(SOURCES / (file.stem + ".mp4")), cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 2]
    )
    out = []
    cut = {}
    reader = StreamReader().preload("standard")
    for i in range(1, len(rows) - 2):
        a = rows[i]
        b = rows[i + 1]
        kind = candidate(a, b)
        if kind == "roll":
            stable = verify_roll(c, a["t"], reader)
            if any(
                x == pinned(a) and y == pinned(b) for x, y in zip(stable, stable[1:])
            ):
                out.append(dict(kind="roll", before=a, after=b))
        if a["round"] and a["xp"] is not None and a["gold"] and i > cut.get("xp", 0):
            best = None
            for j in range(i + 1, min(i + 10, len(rows) - 1)):
                p, q = rows[j - 1 : j + 1]
                if (
                    p["round"] != q["round"]
                    or p["gold"] is None
                    or q["gold"] is None
                    or p["gold"] < q["gold"]
                    or (p["gold"] - q["gold"]) % 4
                    or p["shop"] != q["shop"]
                ):
                    break
                if j == i + 1 and p["gold"] == q["gold"]:
                    break
                if candidate(a, q) in ("xp", "level") and pinned(q) == pinned(
                    rows[j + 1]
                ):
                    best = j
            if best:
                q = rows[best]
                cut["xp"] = best
                out.append(dict(kind=candidate(a, q), before=a, after=q))
        if a["phase"] != "prepare" or not a["round"] or not a["level"]:
            continue
        prev = rows[i - 1]
        same_before = set(a["loc"]) == set(prev["loc"])
        for j in range(i + 1, min(i + 10, len(rows) - 1)):
            q, nxt = rows[j : j + 2]
            if (
                q["round"] != a["round"]
                or q["phase"] != "prepare"
                or q["level"] != a["level"]
            ):
                continue
            gone = set(a["loc"]) - set(q["loc"])
            added = set(q["loc"]) - set(a["loc"])
            if (
                i > cut.get("move", 0)
                and j - i <= 5
                and same_before
                and len(gone) == len(added) == 1
                and a["items"] == q["items"]
                and a["gold"] == q["gold"]
                and set(nxt["loc"]) == set(q["loc"])
                and all(k.startswith("r") for k in gone | added)
                and sum(k.startswith("r") for k in a["loc"]) == a["level"]
            ):
                src = next(iter(gone))
                dst = next(iter(added))
                left, _ = visual(c, a["t"])
                right, _ = visual(c, q["t"])
                out.append(
                    dict(
                        kind="move",
                        src=src,
                        dst=dst,
                        icons=left.get(src),
                        matched=bool(left.get(src) and left[src] == right.get(dst)),
                        before=a,
                        after=q,
                    )
                )
                cut["move"] = j
            if (
                i <= cut.get("gear", 0)
                or a["items"] != prev["items"]
                or q["items"] != nxt["items"]
                or "?" in a["items"] + q["items"]
            ):
                continue
            lost = list((Counter(a["items"]) - Counter(q["items"])).elements())
            if len(lost) not in (1, 2) or not all(
                ITEMS.get(g, {}).get("category") == "散件" for g in lost
            ):
                continue
            left, _ = visual(c, a["t"])
            right, _ = visual(c, q["t"])
            other, _ = visual(c, nxt["t"])
            for cell, icons in right.items():
                if cell not in a["loc"] or not cell.startswith("r"):
                    continue
                use = list(lost)
                if len(use) == 1:
                    first = [
                        v
                        for v in left.get(cell, [])
                        if ITEMS.get(v, {}).get("category") == "散件" and v not in icons
                    ]
                    if len(first) != 1:
                        continue
                    use += first
                result = tft.combine(*use)["name"]
                if (
                    result in icons
                    and result not in left.get(cell, [])
                    and result in other.get(cell, [])
                ):
                    out.append(
                        dict(
                            kind="gear",
                            cell=cell,
                            use=use,
                            lost=lost,
                            product=result,
                            worn_before=left,
                            worn_after=right,
                            before=a,
                            after=q,
                        )
                    )
                    cut["gear"] = j
                    break
    c.release()
    print(file.stem, Counter(x["kind"] for x in out), flush=True)
    return [dict(source=file.stem, **x) for x in out]


if __name__ == "__main__":
    with ProcessPoolExecutor(4) as pool:
        events = [x for q in pool.map(mine, sorted(CACHE.glob("BV*.jsonl"))) for x in q]
    (OUT / "录像事件.json").write_text(
        json.dumps(events, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(Counter(e["kind"] for e in events))
