"""Read complete names first, then use legacy text and portrait agreement."""

from functools import lru_cache
from pathlib import Path
import numpy as np
import cv2
from .shop_names import read_names

BANK = Path(__file__).with_name("shop_additional.npz")


def features(f, slot):
    h, w = f.shape[:2]
    if (w, h) not in ((1920, 1080), (2048, 1152), (2560, 1440)) or not 1 <= slot <= 5:
        raise ValueError("商店版式未经校准")

    def tile(left, t, r, b, shape):
        x = (slot - 1) * 216
        a = f[
            round(t * h / 1152) : round(b * h / 1152),
            round((left + x) * w / 2048) : round((r + x) * w / 2048),
        ]
        a = cv2.resize(a, shape, interpolation=cv2.INTER_AREA).astype(np.float32)
        a -= a.mean()
        return (a / max(1.0, float(np.linalg.norm(a)))).ravel()

    return tile(516, 1108, 603, 1144, (36, 14)), tile(614, 1009, 694, 1098, (24, 26))


@lru_cache(maxsize=1)
def load():
    from .fifth_features import bank as load_fifth

    from .match_rules import templates

    z = templates()
    extra = load_fifth()
    with (
        np.load(BANK, allow_pickle=False) as bank,
        np.load(BANK.with_name("card_vayne10.npz"), allow_pickle=False) as new,
        np.load(BANK.with_name("card_mel10.npz"), allow_pickle=False) as mel,
    ):
        return (
            bank["names"].tolist()
            + extra["cards"].tolist()
            + ["卡蜜尔", "阿利斯塔", "薇恩", "梅尔"],
            np.vstack(
                (
                    bank["text"],
                    extra["text"],
                    z["letters9"],
                    new["letter"],
                    mel["letter"],
                )
            ),
            np.vstack(
                (
                    bank["portraits"],
                    extra["portraits"],
                    z["faces9"],
                    new["face"],
                    mel["face"],
                )
            ),
        )


def classify(f, slot):
    names, letters, photos = load()
    a, b = features(f, slot)
    text = (letters * a).sum(axis=1)
    face = (photos * b).sum(axis=1)
    i = int(face.argmax())
    if names[i] != names[int(text.argmax())] or face[i] < 0.87 or text[i] < 0.80:
        return None
    rank = 0.55 * face + 0.45 * text
    if rank[i] - max(r for r, n in zip(rank, names) if n != names[i]) < 0.10:
        return None
    return names[i]


def recover(f, shop):
    out = list(shop)
    missing = [i for i, value in enumerate(out, 1) if value == "?"]
    names = read_names(f, missing)
    for i in missing:
        out[i - 1] = names.get(i) or classify(f, i) or "?"
    return out
