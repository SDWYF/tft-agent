"""Manually labelled S19 standard-game purchase clips. No detector dependencies.

Times are presentation timestamps on data/vision_s19/games/{R1,T1}.mp4.
An event is the first frame showing both the empty target slot and payment.
No game window, media decoding or model access is needed to score predictions.
"""

from __future__ import annotations

from collections import defaultdict
from math import isfinite

TOLERANCE_S = 0.35
TIMEBASE = 16000
# (game, start, duration, human checks, ((local PTS, 1-based slot, name, post-gold),...)).
# Keep duplicate portraits distinct. Early darkening and drag ghosts do not count.
_CLIPS = (
    (
        "R1",
        83,
        6,
        "4 金起，第 3 格原本就空。连续买 4 张，余额依次 3、2、1、0。",
        (
            (1354751, 1, "佐伊", 3),
            (1358488, 2, "奥拉夫", 2),
            (1364361, 4, "韦鲁斯", 1),
            (1368632, 5, "凯隐", 0),
        ),
    ),
    (
        "R1",
        1053,
        6,
        "并列两张加里奥。第 3 格先变暗又恢复，到 66→63 时仅第 3 格售空。",
        ((16890399, 3, "加里奥", 63),),
    ),
    ("T1", 645, 6, "51 金，第 2、5 格从开头就空。其余三格保持原样。", ()),
    (
        "R1",
        116,
        5,
        "2 金买第 2 格内瑟斯，短暂暗槽先于扣款。随后浮层遮住商店。",
        ((1887034, 2, "内瑟斯", 0),),
    ),
    (
        "R1",
        121,
        5,
        "余额先从 0 增至 2，随后买相邻的两张凯南。",
        ((1977794, 4, "凯南", 1), (1981532, 5, "凯南", 0)),
    ),
    ("R1", 173, 5, "0 金，商店名称被浮层遮挡后又出现，未见扣款。", ()),
    (
        "T1",
        112,
        5,
        "开局 5 金清空五格，最后两次扣款间隔约 0.13 秒。该场景也见于旧回放。",
        (
            (1812800, 2, "佐伊", 4),
            (1830400, 1, "伊莉丝", 3),
            (1844800, 3, "凯隐", 2),
            (1849600, 4, "卡特琳娜", 1),
            (1851734, 5, "凯隐", 0),
        ),
    ),
    ("T1", 595, 5, "596.883 秒附近 50→46，五格布局保持不变，不能单凭扣款判买牌。", ()),
    (
        "T1",
        629,
        5,
        "原第 4 格空。先后扣 3、1、2 金。633.850 秒整店变化且余额升至 51。",
        (
            (10089334, 2, "德莱文", 43),
            (10095734, 5, "塔里克", 42),
            (10103200, 3, "贾克斯", 40),
        ),
    ),
)


def clips() -> list[dict]:
    """Return fresh dictionaries. Times are file-absolute, not clip-relative."""
    return [
        dict(
            game=game,
            start=start,
            duration=duration,
            note=note,
            source=f"data/vision_s19/games/{game}.mp4",
            expected=[
                dict(time_s=pts / TIMEBASE, slot=slot, name=name, gold=gold)
                for pts, slot, name, gold in events
            ],
        )
        for game, start, duration, note, events in _CLIPS
    ]


def _groups(events):
    grouped = defaultdict(list)
    for i, event in enumerate(events):
        if not isinstance(event, dict):
            continue
        t, slot, name, gold = (event.get(k) for k in ("time_s", "slot", "name", "gold"))
        if (
            type(t) not in (int, float)
            or not isfinite(t)
            or t < 0
            or type(slot) is not int
            or not 1 <= slot <= 5
            or not isinstance(name, str)
            or not name
            or name == "?"
            or type(gold) is not int
            or gold < 0
        ):
            continue
        grouped[slot, name, gold].append((t, i))
    return grouped


def _pair(truth, observed, tol):
    """Maximize cardinality, then minimize total time error per exact identity."""
    # On a timeline optimal matches of an identical slot/name/gold need not cross.
    # A cell holds (count, negative total error, tuple of matched original indices).
    prev = [(0, 0.0, ())] * (len(observed) + 1)
    obs = sorted(observed)
    for t, ei in sorted(truth):
        row = [(0, 0.0, ())]
        for j, (u, oi) in enumerate(obs):
            best = max(row[-1], prev[j + 1])
            if abs(u - t) <= tol + 1e-9:
                count, cost, pairs = prev[j]
                best = max(best, (count + 1, cost - abs(u - t), pairs + ((ei, oi),)))
            row.append(best)
        prev = row
    return prev[-1][2]


def score(clip: dict, observed: list[dict], tolerance_s: float = TOLERANCE_S) -> dict:
    """Score a clip's predictions with exact slot/name/balance and bounded timing.

    Duplicates, malformed predictions, and out-of-window timestamps count as FP.
    Undefined precision/recall are None. Predictions are never edited in place.
    """
    if (
        type(tolerance_s) not in (int, float)
        or not isfinite(tolerance_s)
        or tolerance_s < 0
    ):
        raise ValueError("时间容差须为非负有限秒数")
    expected = clip["expected"]
    seen = list(observed)
    truth = _groups(expected)
    guesses = _groups(seen)
    start = clip["start"]
    end = start + clip["duration"]
    if sum(map(len, truth.values())) != len(expected) or any(
        not start <= e["time_s"] < end for e in expected
    ):
        raise ValueError("标注字段或时段不合法")
    matches = []
    for key, group in truth.items():
        candidates = [x for x in guesses[key] if start <= x[0] < end]
        for i, j in _pair(group, candidates, tolerance_s):
            matches.append(
                dict(
                    expected_index=i,
                    observed_index=j,
                    delta_s=round(seen[j]["time_s"] - expected[i]["time_s"], 7),
                )
            )
    matches.sort(key=lambda x: x["expected_index"])
    good = {x["observed_index"] for x in matches}
    hit = {x["expected_index"] for x in matches}
    n = len(matches)
    return dict(
        tp=n,
        fp=len(seen) - n,
        fn=len(expected) - n,
        precision=n / len(seen) if seen else None,
        recall=n / len(expected) if expected else None,
        tolerance_s=tolerance_s,
        matches=matches,
        false_positives=[x for i, x in enumerate(seen) if i not in good],
        missed=[x for i, x in enumerate(expected) if i not in hit],
    )


def holdout() -> list[dict]:
    """Four separately selected periods of Rain's other two source files.

    Local PTS in each source file, not relative to the 5-second clip.
    These labels were fixed without using detections or development scores.
    """
    samples = (
        ("p2", 2619, "余额 30→40，整店换牌，未见购买。", ()),
        (
            "p2",
            2861,
            "先增至 55 金，再买 4 费和 2 费。随后回升至 51 金。",
            ((45820267, 5, "约里克", 51), (45826133, 3, "卡尔萨斯", 49)),
        ),
        ("p2", 3154, "50 金，浮层反复覆盖五格，遮挡结束后原商店仍在。", ()),
        (
            "p3",
            1964,
            "41 金起，按一、二、五、三格次序连买四张，第四格保留。",
            (
                (31441067, 1, "烬", 37),
                (31447467, 2, "梅尔", 33),
                (31452800, 5, "弗拉基米尔", 28),
                (31457600, 3, "奎桑提", 25),
            ),
        ),
    )
    return [
        dict(
            game=f"BV14U1fzCEnx_{part}",
            start=start,
            duration=5,
            note=note,
            source=f"data/vision_s19/sources/BV14U1fzCEnx_{part}.mp4",
            expected=[
                dict(time_s=pts / TIMEBASE, slot=slot, name=name, gold=gold)
                for pts, slot, name, gold in events
            ],
        )
        for part, start, note, events in samples
    ]
