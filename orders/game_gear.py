"""Read the left trial item tray from an existing BGR image, without game input.

The returned slots are image positions, not persistent item IDs. Read again after
every removal because the tray compacts. None indicates an occupied or ambiguous
slot with no confident label. Caller must establish uninterrupted preparation.
"""

from __future__ import annotations

from functools import lru_cache
from hashlib import sha256

import cv2
import numpy as np

from vision.frames import DIR, ROOT, load

from .gear_reader import TRAY, choices, crop


def _tray(frame):
    if (
        not isinstance(frame, np.ndarray)
        or frame.dtype != np.uint8
        or frame.shape not in {(1152, 2048, 3), (1440, 2560, 3), (480, 852, 3)}
    ):
        raise ValueError("需要 2560×1440、2048×1152 或 852×480 的 uint8 BGR 截图")
    if frame.shape[0] == 480:
        return frame
    # Equivalent pixel grid to resize(frame, (852,480)) without decoding the board.
    return cv2.resize(
        frame[:, : frame.shape[1] // 4], (213, 480), interpolation=cv2.INTER_AREA
    )


@lru_cache(1)
def _library():
    refs = {}
    bank = []
    for fid, slot, name in TRAY:
        if fid not in refs:
            refs[fid] = load(DIR / "frames" / (fid + ".png"))
        bank.append((name, crop(refs[fid], slot).copy()))
    # The local tooltip reference can be replaced between games. Only take its
    # pixels if the file is the same one whose item identity was confirmed.
    for folder, samples in (("match", _TRIAL), ("run2", _RUN2)):
        for ref, names_and_slots, digest in samples:
            path = ROOT / "work" / folder / ref
            if path.is_file():
                data = path.read_bytes()
                if sha256(data).hexdigest() == digest:
                    raw = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
                    tray = _tray(raw)
                    for slot, name in names_and_slots:
                        bank.append((name, crop(tray, slot).copy()))
    # Confirmed by item tooltip and the preceding completed-item anvil.
    # Normal04, 1610s in the cut video. Restrict to the same strict matcher.
    bank.append(("巨龙之爪", load(ROOT / "orders" / "tray_claw.png")))
    # port05, trial 1-6: independently confirmed by tip7.png.
    bank.append(("金锅锅", load(ROOT / "orders" / "tray_pan_s19.png")))
    # Confirmed via Draven's item tooltip, port05 red_tooltip.png.
    bank.append(("红霸符", load(ROOT / "orders" / "icon_red_s19.png")))
    # normal07: the green spear was already on the holder before bow + belt.
    # Removal puts Shojin in slot 3 and Nashor in slot 4.
    for name, ref in (
        ("朔极之矛", "recovered3"),
        ("纳什之牙", "recovered4"),
        ("最后的轻语", "tray_whisper_s19"),
        ("光明版幸运装备宝箱", "tray_chest10"),
        ("泰坦的坚决", "tray_titan11"),
    ):
        bank.append((name, np.load(ROOT / "orders" / f"{ref}.npy", allow_pickle=False)))
    from .match_rules import templates

    extra = templates()
    for n, tile in zip(extra["labels"], extra["cards"], strict=True):
        bank.append((str(n), cv2.resize(tile, (16, 16), interpolation=cv2.INTER_AREA)))
    bank.extend(
        (str(n), tile)
        for n, tile in zip(extra["tray_names"], extra["tray9"], strict=True)
    )
    names, images = zip(*bank, strict=True)
    return names, _normalized(np.stack(images))


_TRIAL = (
    (
        "947330868564.jpg",
        [(8, "热情护符"), (9, "光明版朔极之矛")],
        "dd890a7e7d3fb0bb1c39b31e092fa1e35813ec4f011430cca56e640c5859b9c3",
    ),
    (
        "947330734404.jpg",
        [(8, "光明版离子火花")],
        "25384546a5d9a7fcfd01646c4774467cc2541a8b50b6be835851d553c2a86273",
    ),
    (
        "c947330580727.jpg",
        [(8, "英雄复制器"), (9, "冕卫")],
        "86b157d6c0ad011a354b6714c6be97611979f7941b2d11cc18fbabc8eadca110",
    ),
    (
        "947330122224.jpg",
        [(6, "无尽之刃"), (7, "鬼索的狂暴之刃")],
        "ef4be8eb46e478bd388e662c1f69000fa67adcc3b086bac4186c6a30a39c1ac3",
    ),
    (
        "947330081235.jpg",
        [(6, "无畏护符")],
        "10de3198556e26dd28990b010edfc81bba40c2775fc66b9e62dc70cc47edcfe2",
    ),
    (
        "947329798461.jpg",
        [(6, "元气护符")],
        "a10af55985656abb6117f95685c276a299b7c72ca1456c67f447b70ac50edb37",
    ),
    (
        "c947329548562.jpg",
        [(6, "适应性头盔"), (7, "朔极之矛")],
        "0b71e4b428e445a3f42326cb1bf0798cd3a28063b85c31b880040956058add00",
    ),
    (
        "947329566552.jpg",
        [(6, "珠光护手")],
        "c74749bb71af074777917d6ac2582b4203e1c255ee9fb075657a6ada69ef0145",
    ),
    (
        "947328265966.jpg",
        [
            (1, "金制装备拆卸器"),
            (2, "次级英雄复制器"),
            (4, "投机者之刃"),
            (5, "微型英雄复制器"),
        ],
        "a68bd9260e1e97d871956885c0f2b95330ac1774ed639f184a6e2701b3874204",
    ),
    (
        "947328401840.jpg",
        [(5, "装备重铸器"), (7, "金铲铲")],
        "574478e91692ec0454c37d28b2ae2dd5c1662d6b0301e35d170825c2b68412d2",
    ),
    (
        "947328450000.jpg",
        [(9, "巴德的旅者号角")],
        "661a4b3636051efac101e1bb08e8f96bffe43f652f7bc568b29e2524dcea0409",
    ),
)


_RUN2 = (
    (
        "947333025796.jpg",
        [(7, "日炎斗篷")],
        "331a8264ea8c1dbd4afd137dec1c9c8a0f977a6c965c0037ce0518f99f91b8cd",
    ),
    (
        "947334184107.jpg",
        [(3, "石像鬼石板甲")],
        "126a4719955e5b9953987c2ecfaba465e3a44b14c561c473a870f20acd8b25bd",
    ),
    (
        "947333727412.jpg",
        [(5, "大天使之杖")],
        "887bb5e0710d8d18cbada29af7d8166da9845747ed359f711964c43c859175b4",
    ),
    (
        "947334108759.jpg",
        [(5, "灭世者的死亡之帽")],
        "877ffcce7a41c4ee63c4ed8c636dccfd1e6020eed8a647805b91a82ff998bf65",
    ),
    (
        "947334156786.jpg",
        [(5, "窃贼手套")],
        "604ce391a81ee6321933fc61cd5b0276900d5de4aca42c1c5250318d1b487ecd",
    ),
    (
        "947334246417.jpg",
        [(4, "振奋盔甲")],
        "47cefdaa7240eed71ca8e6f9638e305075ecd63f24133d39245e00065c9777c3",
    ),
    (
        "947334302385.jpg",
        [(4, "光明版正义之手")],
        "9f442d753cfe70a2d9f58d1eb48cf21d5555ee0b583a785969f009a4e2791cf6",
    ),
    (
        "947334378455.jpg",
        [(3, "光明版圣盾使的誓约")],
        "979ffc1f7f044ff76ffcfee65e60729074e0867ab5f65407eb6b58fcc984bb12",
    ),
)


def _normalized(images):
    # TM_CCOEFF_NORMED with one mean per channel. Normalize all crops at once.
    data = images.astype(np.float32)
    data -= data.mean(axis=(-3, -2), keepdims=True)
    data = data.reshape(-1, 16 * 16 * 3)
    return data / np.maximum(np.linalg.norm(data, axis=1, keepdims=True), 1e-6)


def _scores(tray, indices):
    names, refs = _library()
    pieces = np.stack([crop(tray, i, 2) for i in indices])
    windows = np.lib.stride_tricks.sliding_window_view(pieces, (16, 16), axis=(1, 2))
    flat = _normalized(np.moveaxis(windows, 3, -1))
    sim = np.einsum("ij,kj->ik", flat, refs)
    for row in sim.reshape(len(indices), 25, -1).max(axis=1):
        yield choices((name, float(x)) for name, x in zip(names, row, strict=True))


def read_gear(frame):
    """Return occupied rows in display order, preserving holes and unknowns."""
    tray = _tray(frame)
    rows, indices = [], []
    for i in range(1, 11):
        tile = crop(tray, i)
        rows.append(dict(slot=i, name=None, score=0.0, lead=0.0))
        if tile.mean() >= 16 or tile.max() >= 58:
            indices.append(i)
    if not indices:
        return []
    for i, (name, best, lead) in zip(indices, _scores(tray, indices), strict=True):
        accepted = best >= 0.84 and lead >= 0.12
        rows[i - 1].update(name=name if accepted else None, score=best, lead=lead)
    return rows[: indices[-1]]


def inventory(frame):
    """Return one name or '?' per displayed slot, indexed from zero."""
    return [item["name"] or "?" for item in read_gear(frame)]
