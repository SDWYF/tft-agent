"""Controlled comparison on the original S19 shop sample labels with no new labels."""

from __future__ import annotations

from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from vision.frames import DIR, ROOT, read, save
from vision.hd_frames import crop_hd, paired

from .board_vision import Eyes, layout
from .shop_reader import CONFIG
from .video_stream import gray

OUT = ROOT / "outputs" / "第五轮" / "联调"


def hd_gray(f, *box):
    return cv2.cvtColor(crop_hd(f, *box), cv2.COLOR_BGR2GRAY)


def card(f, slot):
    left = 216 + 90 * (slot - 1)
    return hd_gray(f, left, 416, left + 79, 476)


def slots_lanczos(f):
    if f.shape != (1080, 1920, 3):
        raise ValueError("需要 1920×1080")
    # y=384 is on the same pixel boundary in both layouts.
    panel = np.asarray(Image.fromarray(f[864:]).resize((852, 96), Image.Resampling.LANCZOS))
    result = layout(f)
    result[384:] = panel
    return result


def highest(pairs, threshold, margin):
    best = {}
    for name, score in pairs:
        best[name] = max(best.get(name, -1.0), score)
    a, b = sorted(best, key=best.get, reverse=True)[:2]
    return a if best[a] >= threshold and best[a] - best[b] >= margin else None


@lru_cache(maxsize=1)
def bank():
    cfg = read(CONFIG)
    shots = defaultdict(lambda: defaultdict(list))
    for n, c, t, i in cfg["cards"]:
        shots[c][t].append((n, i))
    for v, c, t in cfg["balances"]:
        shots[c][t].append((v, None))
    cards = {}
    gold = {}
    for c, ts in shots.items():
        for t, _, _, _, f, dist in paired(c, sorted(ts)):
            if dist > 14:
                raise ValueError(("模板时间差过大", c, t, dist))
            for n, i in ts[t]:
                if i is None:
                    gold[n] = hd_gray(f, 421, 394, 435, 404)[1:-1, 1:-1].copy()
                else:
                    # Keep the original position and field of view. Search ±4 HD pixels.
                    cards[n] = card(f, i)[3:98, 5:171].copy()
    return cards, gold


class NativeShop:
    def __init__(self):
        self.cards, self.gold = bank()

    def read(self, f):
        if f.shape != (1080, 1920, 3):
            raise ValueError("需要原生高清画面")
        panel = hd_gray(f, 420, 393, 436, 405)
        gold = highest(
            (
                (v, float(cv2.matchTemplate(panel, m, cv2.TM_CCOEFF_NORMED).max()))
                for v, m in self.gold.items()
            ),
            0.92,
            0.075,
        )
        shop = []
        for j in range(1, 6):
            region = card(f, j)
            if region[110:132].mean() < 20:
                shop.append("-" if region.mean() < 12 else "?")
            else:
                value = highest(
                    (
                        (n, float(cv2.matchTemplate(region[:101], m, cv2.TM_CCOEFF_NORMED).max()))
                        for n, m in self.cards.items()
                    ),
                    0.8,
                    0.15,
                )
                shop.append(value or "?")
        return dict(gold=gold, shop=shop)


def populations():
    fixed = read(Path(__file__).with_name("holdout_shop.json"))
    yield "E固定间隔", "E", {1155 + row["id"] * 87: row for row in fixed}
    prior = {v["id"]: v["time_s"] for v in read(DIR / "frames.json") if v["part"] == "E"}
    yield (
        "E已有参考",
        "E",
        {
            prior[v["id"]]: v
            for v in read(ROOT / "vision" / "reference.json")
            if v["id"] in prior and v["shop"]
        },
    )
    extra = {v["id"]: v["sec"] for v in read(DIR / "holdout" / "times.json")}
    yield (
        "A追加局",
        "A",
        {extra[v["id"]]: v for v in read(ROOT / "vision" / "extra_reference.json")},
    )


def evaluate(eyes, native=None, parts="EA"):
    groups = {}
    for key, src, labels in populations():
        if src not in parts:
            continue
        stats = defaultdict(Counter)
        rows = []
        for t, a, f, b, h, d in paired(src, sorted(labels)):
            label = labels[t]
            predictions = {}
            for mode, pixels in (
                ("480p", f),
                ("1080p_area", layout(h)),
                ("1080p_lanczos", slots_lanczos(h)),
            ):
                predictions[mode] = eyes.economy(pixels, gray(pixels))
            if native:
                predictions["1080p_native"] = native.read(h)
            for mode, p in predictions.items():
                s = stats[mode]
                if label["shop"] is None:
                    s["absent"] += 1
                    s["abstain"] += p["shop"] == ["?"] * 5 and p["gold"] is None
                    continue
                s["n"] += 1
                s["shop"] += p["shop"] == label["shop"]
                s["cell_wrong"] += sum(
                    v != "?" and v != z for v, z in zip(p["shop"], label["shop"], strict=True)
                )
                if label.get("gold") is not None:
                    s["gold_n"] += 1
                    s["gold"] += p["gold"] == label["gold"]
                    s["gold_wrong"] += p["gold"] is not None and p["gold"] != label["gold"]
                    s["both"] += p["gold"] == label["gold"] and p["shop"] == label["shop"]
            rows.append(
                dict(
                    t=t,
                    pts480=a,
                    pts1080=b,
                    mae=round(d, 3),
                    reference=label,
                    predictions=predictions,
                )
            )
        groups[key] = dict(counts=stats, rows=rows)
        print(key, {m: dict(s) for m, s in stats.items()}, flush=True)
    return groups


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True, parents=True)
    save(OUT / "高清商店.json", evaluate(Eyes(), NativeShop()))
