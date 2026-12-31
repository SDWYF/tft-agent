"""Secondary templates for small right-aligned digits rendered at fractional UI scales."""

from functools import lru_cache
from pathlib import Path
import numpy as np
import cv2

BASE = Path(__file__).parent


def samples(code):
    for line in (BASE / "compact_scores.txt").read_text(encoding="utf-8").splitlines():
        if line.startswith(code + " "):
            _, t, *labels = line.split()
            yield float(t), labels


def vectors(tile):
    rows = tile.reshape(-1, 7).astype(np.float32)
    vec = rows.reshape(-1, 70)
    vec -= vec.mean(axis=1, keepdims=True)
    return vec / np.maximum(1, np.linalg.norm(vec, axis=1, keepdims=True))


def cells(p):
    # Keep the row baseline, including antialiasing on the top and bottom pixels.
    return p[1:11].reshape(10, 3, 7).transpose(1, 0, 2)


def frames(code):
    from orders.recordings import open_recording
    from orders.session_paths import session_path
    from .reader import strip

    v = open_recording(session_path("normal" + code) / "game.mkv")
    try:
        for t, labels in samples(code):
            v.set(0, t * 1000)
            ok, f = v.read()
            if not ok:
                raise ValueError(t)
            raw = cv2.resize(f, (2560, 1440))
            yield (
                labels,
                [
                    strip(raw),
                    strip(cv2.resize(raw, (2048, 1152), interpolation=cv2.INTER_AREA)),
                    strip(f),
                ],
            )
    finally:
        v.release()


def fit():
    from .reader import zones

    data = []
    for labels, views in frames("07"):
        me = labels.index("-")
        for panel in views:
            g = cv2.cvtColor(panel, 6)
            for i, text in enumerate(labels):
                if i == me:
                    continue
                p = zones(g, i, me, 0)[0]
                for d, c in zip(text, cells(p)[-len(text) :]):
                    if c.max() <= 222:
                        data.append((int(d), c))
    ids = np.array([d for d, _ in data])
    assert set(ids) == set(range(10))
    np.savez_compressed(
        BASE / "compact.npz",
        digits=ids,
        templates=vectors(np.stack([c for _, c in data])),
    )


@lru_cache(maxsize=1)
def bank():
    with np.load(BASE / "compact.npz", allow_pickle=False) as d:
        labels = d["digits"]
        a = d["templates"]
    return a, np.argsort(labels), np.cumsum(np.bincount(labels))[:-1]


def recover(p):
    if p.shape != (12, 21) or p.max() < 139:
        return
    tiles = cells(p)
    active = tiles.max(axis=(1, 2)) >= 125
    if not active[-1] or active[0] and not active[1]:
        return
    n = int(active.sum())
    refs, order, split = bank()
    s = cv2.gemm(refs, vectors(tiles[-n:]).T, 1, None, 0)[order]
    scores = np.maximum.reduceat(s, np.r_[0, split], axis=0)
    ds = np.argmax(scores, axis=0)
    best = np.sort(scores, axis=0)
    if best[-1].min() < 0.87 or np.min(best[-1] - best[-2]) < 0.045:
        return
    text = "".join(map(str, ds))
    value = int(text)
    if str(value) == text and value <= 100:
        return value


def evaluate():
    from .reader import number, zones
    from collections import Counter

    for code in ("07", "08"):
        counts = [Counter() for _ in range(3)]
        errors = []
        for j, (labels, views) in enumerate(frames(code)):
            me = labels.index("-")
            for z, panel in enumerate(views):
                g = cv2.cvtColor(panel, 6)
                for i, text in enumerate(labels):
                    if i == me:
                        continue
                    roi = zones(g, i, me, 0)[0]
                    old = number(roi, "small")
                    v = old if old is not None else recover(roi)
                    counts[z]["base"] += int(old == int(text))
                    counts[z]["correct"] += int(v == int(text))
                    if v is not None and v != int(text):
                        errors.append([j, i, z, text, v])
        print(code, counts, "errors", errors[:10])
        yield code, counts, errors


if __name__ == "__main__":
    import sys

    if "--fit" in sys.argv:
        fit()
    from orders.scene_audit import save

    save("血量核验.json", list(evaluate()))
