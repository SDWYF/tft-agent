"""Trial-specific pixel evidence. All positions are measured in the 852x480 grid."""

from __future__ import annotations

import os
from hashlib import sha256
import cv2
import numpy as np

from vision.frames import ROOT, load
from .board_vision import BENCH, CENTERS, Eyes, detect, layout, ncc
from .shop_reader import CONFIG, ShopReader, normalize
from .trial_hud import BASE, REGIONS, TrialHUD, _patch
from .video_stream import gray, slot


def resize(f):
    if f.shape == (1152, 2048, 3):
        return f
    if f.shape == (1440, 2560, 3):
        return cv2.resize(f, (2048, 1152), interpolation=cv2.INTER_AREA)
    raise ValueError("试炼仅校准 2048×1152 和 2560×1440")


def sample(i):
    return resize(load(BASE / f"trial{i:02d}.jpg"))


def shop_cache():
    """Cache only reference templates. No gameplay images or predictions."""
    dest = (
        ROOT
        / "work"
        / ("trial_templates_" + sha256(CONFIG.read_bytes()).hexdigest()[:12] + ".npz")
    )
    if not dest.is_file():
        shop = ShopReader()
        tmp = dest.with_suffix(f".{os.getpid()}.npz")
        np.savez(
            tmp,
            names=np.array(shop.names),
            portraits=np.stack(list(shop.portraits.values())),
            values=np.array([n for n, _ in shop.numbers]),
            numbers=np.stack([b for _, b in shop.numbers]),
        )
        tmp.replace(dest)
    with np.load(dest, allow_pickle=False) as data:
        shop = ShopReader.__new__(ShopReader)
        shop.names = tuple(data["names"].tolist())
        shop.portraits = dict(zip(shop.names, data["portraits"], strict=True))
        shop.library = normalize([p[::2, ::2] for p in shop.portraits.values()])
        shop.numbers = list(zip(data["values"].tolist(), data["numbers"], strict=True))
    return shop


def detail(f, shop):
    panel = cv2.cvtColor(f[180:405, 1765:], cv2.COLOR_BGR2GRAY)
    crop = cv2.resize(
        panel, None, fx=1 / 3.15, fy=1 / 3.15, interpolation=cv2.INTER_AREA
    )[12:62, 38:87]
    a, b = sorted(
        ((ncc(crop, t[:, 30:72]), unit) for unit, t in shop.portraits.items()),
        reverse=True,
    )[:2]
    return dict(
        name=a[1] if a[0] >= 0.88 and a[0] - b[0] >= 0.14 else None,
        score=round(a[0], 3),
        lead=round(a[0] - b[0], 3),
    )


def locate(a):
    found, off = detect(a)
    remaining = []
    for x, y in off:
        # Tall bench models. Require both a bronze badge and an in-column bar.
        key = min(BENCH, key=lambda k: abs(CENTERS[k][0] - x))
        if 300 <= y <= 307 and abs(CENTERS[key][0] - x) <= 10 and key not in found:
            icon = a[y - 2 : y + 5, x - 21 : x - 14].astype(np.int16)
            b, g, r = cv2.split(icon)
            if np.count_nonzero((r - b > 45) & (r - g > 12) & (r > 85)) >= 2:
                found[key] = (x, y)
                continue
        remaining.append((x, y))
    return found, remaining


class TrialReader:
    def __init__(self):
        self.shop = shop_cache()
        self.numbers = normalize([a for _, a in self.shop.numbers])
        self.values = [v for v, _ in self.shop.numbers]
        self.hud = TrialHUD()
        ref = sample(15)
        for k in REGIONS:
            if k not in ("left", "right"):
                self.hud.templates[k].append(_patch(ref, k))
        self.empty = slot(gray(layout(ref)), 3)
        self.stages = []
        self.pop = []
        for i, stage, level, count in [
            (18, "1-2", 2, 1),
            (22, "1-2", 2, 1),
            (23, "1-2", 2, 2),
            (24, "1-2", 2, 2),
            (25, "1-3", 3, 2),
            (28, "1-3", 3, 3),
            (29, "1-4", 3, 3),
        ]:
            template = sample(i)
            self.stages.append(
                (
                    stage,
                    level,
                    {k: _patch(template, k) for k in ("round", "level", "label", "xp")},
                )
            )
            self.pop.append(
                (level, count, _patch(template, "left"), _patch(template, "right"))
            )
        self.anchors = [
            (x, y, ref[y : y + 80, x : x + 80].copy())
            for x, y in [(60, 480), (280, 90), (1290, 70), (1480, 530), (1220, 880)]
        ]

    def read(self, raw, panel=False):
        f = resize(raw)
        hud = self.hud.read(f)
        for stage, level, templates in self.stages:
            if min(ncc(_patch(f, k), t) for k, t in templates.items()) > 0.963:
                hud.update(round=stage, level=level, count=None, phase="unknown")
                matches = {
                    c
                    for l, c, a1, a2 in self.pop
                    if l == level
                    and ncc(_patch(f, "left"), a1) > 0.79
                    and ncc(_patch(f, "right"), a2) > 0.78
                }
                if (
                    len(matches) == 1
                    and hud["battle_button"]
                    and not hud["dragging"]
                    and hud["evidence"]["dark_fraction"] < 0.10
                ):
                    hud.update(count=matches.pop(), phase="prepare")
                break
        a = layout(f)
        g = gray(a)
        econ = Eyes.economy(self, a, g)
        for j, v in enumerate(econ["shop"]):
            if v != "?":
                continue
            # A pointer can cover the middle. Both edges and the price bar must match.
            card = slot(g, j + 1)
            edges = np.r_[0:14, 65:79]
            if (
                card[49:59].mean() < 12
                and np.percentile(card, 96) < 78
                and np.abs(card[:, edges].astype(float) - self.empty[:, edges]).mean()
                < 4
                and card.std() > 3
            ):
                econ["shop"][j] = "-"
        loc, off = locate(a)
        votes = sum(
            ncc(f[y : y + 80, x : x + 80], ref) > 0.80 for x, y, ref in self.anchors
        )
        on = sum(k.startswith("r") for k in loc)
        ready = (
            votes >= 4
            and hud["phase"] == "prepare"
            and hud["locked"] is False
            and not off
            and on == hud["count"]
            and econ["gold"] is not None
            and "?" not in econ["shop"]
        )
        return dict(
            round=hud["round"],
            count=hud["count"],
            level=hud["level"],
            button=hud["battle_button"],
            dragging=hud["dragging"],
            votes=votes,
            ready=ready,
            loc=loc,
            off=off,
            **econ,
            detail=detail(f, self.shop) if panel else None,
        )
