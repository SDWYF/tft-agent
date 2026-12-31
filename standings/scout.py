"""Conservative recognition of active traits on a verified opponent view."""

from __future__ import annotations

from collections import Counter
from functools import lru_cache
import json
import cv2
import numpy as np
from .reader import BASE


def unit(arr):
    x = arr.astype(np.float32).ravel()
    x -= x.mean()
    return x / max(cv2.norm(x), 0.001)


def parts(gray, row):
    y = 48 + 53 * row
    return gray[y - 12 : y + 13, 20:45], gray[y - 9 : y + 10, 63:78]


def build():
    from vision.hd_frames import capture

    samples = []
    refs = []
    digits = []
    for line in (BASE / "traits.txt").read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        key, *tokens = line.split()
        v = capture(key[0])
        try:
            v.set(0, int(key[1:]) * 1000)
            ok, f = v.read()
            assert ok
        finally:
            v.release()
        gray = cv2.cvtColor(f[235:820, 50:250], 6)
        if key in ("A1572", "B795"):
            refs.append(cv2.cvtColor(f[946:1007, 924:996], 6))
        for i, t in enumerate(tokens):
            a, b = parts(gray, i)
            samples.append((t[1:], unit(a)))
            digits.append((int(t[0]), unit(b)))
    np.savez_compressed(
        BASE / "traits.npz",
        names=[r[0] for r in samples],
        icons=[r[1] for r in samples],
        counts=[r[0] for r in digits],
        numbers=[r[1] for r in digits],
        buttons=refs,
    )


@lru_cache(maxsize=1)
def library():
    with np.load(BASE / "traits.npz", allow_pickle=False) as f:
        return dict(f)


def best(values, labels, cut):
    order = values.argsort()[::-1]
    top = order[0]
    if values[top] < cut:
        return None
    for j in order[1:]:
        if values[j] < values[top] - 0.065:
            break
        if labels[j] != labels[top]:
            return None
    return labels[top].item()


def traits(panel):
    lib = library()
    active = {}
    gray = cv2.cvtColor(panel, 6)
    for i in range(9):
        y = 48 + i * 53
        a, b = parts(gray, i)
        if a.mean() < 48 or b.max() < 160:
            break
        # Local alignment only. Higher offsets could pick up the name or the threshold text.
        icons = []
        digits = []
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                icons.append(unit(gray[y - 12 + dy : y + 13 + dy, 20 + dx : 45 + dx]))
                digits.append(unit(gray[y - 9 + dy : y + 10 + dy, 63 + dx : 78 + dx]))
        scores = cv2.gemm(lib["icons"], np.array(icons).T, 1, None, 0).max(axis=1)
        nums = cv2.gemm(lib["numbers"], np.array(digits).T, 1, None, 0).max(axis=1)
        name = best(scores, lib["names"], 0.64)
        count = best(nums, lib["counts"], 0.76)
        if name and count and name not in active:
            active[name] = count
    return active


def scan(frame, enemy):
    if not enemy["viewed"] or enemy["is_self"]:
        return None
    h, w = frame.shape[:2]
    if (w, h) != (1920, 1080):
        frame = cv2.resize(frame, (1920, 1080), interpolation=cv2.INTER_AREA)
    btn = cv2.cvtColor(frame[933:1020, 914:1006], 6)
    if max(cv2.matchTemplate(btn, ref, 5).max() for ref in library()["buttons"]) < 0.83:
        return None
    active = traits(frame[235:820, 50:250])
    return dict(id=enemy.get("id"), rank=enemy["rank"], traits=active, confirmed=False)


@lru_cache(maxsize=1)
def catalog():
    data = BASE.parent / "data"
    units = json.loads(
        (data / "season/normalized/champions.json").read_text(encoding="utf-8")
    )
    by_name = {u["name"]: u["traits"] for u in units}
    builds = json.loads((data / "meta/boards.json").read_text(encoding="utf-8"))[
        "boards"
    ]
    rows = []
    for b in builds:
        counts = Counter(t for u in set(b["units"]) for t in by_name.get(u, ()))
        rows.append((b["name"], b["units"], counts))
    return rows, by_name


def directions(active):
    # A partial view is evidence of a direction, never proof of exact units or copy counts.
    if max(active.values(), default=0) < 3:
        return []
    matches = []
    for name, units, counts in catalog()[0]:
        shared = sum(min(n, counts[t]) ** 2 for t, n in active.items())
        total = sum(n**2 for n in active.values())
        cost = sum(max(0, n - 1) ** 2 for t, n in counts.items() if t not in active)
        score = shared / (total + 0.25 * cost)
        if score >= 0.56:
            matches.append((score, name, units))
    picked = {}
    peak = max((x[0] for x in matches), default=0.0)
    for score, name, units in sorted(matches, reverse=True):
        if score < peak - 0.12:
            break
        if name not in picked:
            picked[name] = dict(name=name, similarity=round(score, 3), units=units)
            if len(picked) == 3:
                break
    return list(picked.values())


def competition(rows, profiles, now_ms, target_traits, core):
    """Only fresh, currently alive opponents count. Empty coverage does not mean uncontested."""
    rivals = []
    unseen = []
    shared_counts = Counter()
    for r in rows:
        if r["is_self"] or r["health"] == 0:
            continue
        pid = r.get("id")
        profile = profiles.get(pid) if pid else None
        if (
            not profile
            or r["health"] is None
            or not 0 <= now_ms - profile["ms"] <= 90000
        ):
            unseen.append(r["rank"])
            continue
        active = profile["traits"]
        shared = {
            t: n for t, n in active.items() if target_traits.get(t, 0) >= 2 and n >= 2
        }
        main = [t for t, n in shared.items() if n >= 3 and target_traits[t] >= 3]
        choices = directions(active)
        possible = {u for match in choices for u in match["units"] if u in core}
        shared_counts.update(main)
        rivals.append(
            dict(
                id=pid,
                rank=r["rank"],
                health=r["health"],
                age_ms=now_ms - profile["ms"],
                traits=active.copy(),
                shared=shared,
                shared_main=main,
                directions=[
                    dict(name=c["name"], similarity=c["similarity"]) for c in choices
                ],
                possible_overlap=sorted(possible),
                confirmed_copies=None,
                signal="主羁绊重合"
                if main
                else "部分重合"
                if shared
                else "未见明确重合",
            )
        )
    return dict(
        observed=len(rivals),
        unseen_ranks=unseen,
        shared_main_counts=dict(shared_counts),
        rivals=rivals,
        scope="仅比较已见羁绊，候选阵容及单卡重合为推测",
    )


if __name__ == "__main__":
    build()
