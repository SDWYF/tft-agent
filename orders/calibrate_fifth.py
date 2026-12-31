"""Learn normalized templates from documented game video crops. No input device."""

from pathlib import Path
import cv2
import numpy as np
from .audit_fifth import OUT, video, take, read_json
from .shop_fallback import features
from .game_gear import _normalized
from .board_vision import layout, detect

BASE = Path(__file__).resolve().parent
# Visually checked numerators, denominators and level. Displayed costs changed.
XP = [
    (153, 2, 0, 2),
    (198, 3, 0, 6),
    (267, 3, 2, 6),
    (275, 4, 0, 10),
    (344, 4, 2, 10),
    (393, 4, 4, 10),
    (495, 5, 0, 20),
    (552, 5, 2, 20),
    (627, 5, 4, 20),
    (677, 5, 6, 20),
    (772, 6, 0, 36),
    (833, 6, 2, 36),
    (941, 6, 4, 36),
    (997, 6, 6, 36),
    (1068, 7, 0, 60),
    (1111, 7, 2, 60),
    (1201, 8, 0, 68),
    (1270, 8, 2, 68),
    (1361, 8, 4, 68),
    (1433, 8, 6, 68),
    (1505, 8, 8, 68),
    (1549, 8, 10, 68),
    (1613, 8, 12, 68),
    (1690, 8, 14, 68),
    (1778, 8, 16, 68),
    (1856, 8, 18, 68),
]
CARDS = [(1500, "厄斐琉斯"), (1703.1, "拉露恩")]
HOLDERS = {
    9: "薄暮法袍",
    11: "狂徒铠甲",
    24: "正义之手",
    26: "海妖之怒",
    28: "朔极之矛",
}


def calibrate():
    c = video()
    caps = []
    nums = []
    labels = []
    for t, lv, xp, cap in XP:
        f = take(c, t)
        g = f[948:961, 424:476].min(2) > 94
        x = 20 if cap < 10 else 10
        caps.append(np.pad(g[:, x + 8 : 42], ((0, 0), (0, x - 10))))
        nums.append(g[:, x - 10 : x + 8])
        labels.append((lv, xp, cap))
    text = []
    photos = []
    for t, n in CARDS:
        a, b = features(take(c, t), 5)
        text.append(a)
        photos.append(b)
    tiles = []
    samples = read_json(OUT / "装备逐次复核.json")
    for num, n in HOLDERS.items():
        row = samples[num - 1]
        f = take(c, row["time"] + 0.69)
        loc = detect(layout(f))[0]
        x, y = row["dest"]
        pos = row["job"]["pos"]
        if pos in loc:
            x, y = round(loc[pos][0] * 2048 / 852), round(loc[pos][1] * 2.4) + 72
        tile = f[y - 59 : y - 36, x - 41 : x - 18]
        tiles.append(cv2.resize(tile, (16, 16), interpolation=cv2.INTER_AREA))
    anvils = [
        cv2.cvtColor(take(c, t)[777:847, x : x + 51], cv2.COLOR_BGR2GRAY)
        for t, x in ((200, 543), (1619, 1058))
    ]
    c.release()
    np.savez_compressed(
        BASE / "hud_fifth.npz",
        labels=labels,
        caps=caps,
        nums=nums,
        cards=[n for t, n in CARDS],
        text=text,
        portraits=photos,
        items=list(HOLDERS.values()),
        icons=_normalized(np.stack(tiles)),
        anvils=anvils,
    )


if __name__ == "__main__":
    calibrate()
