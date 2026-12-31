"""Local S19 silhouette classification. Never convert a missing bar to a vacant slot."""

from __future__ import annotations

from collections import Counter
from functools import lru_cache

import numpy as np

from vision.frames import get

from .board_vision import SAMPLES, detect, texture
from .engine import BENCH, UNITS

# Calibration frames. Changing these never labels the input by source or timestamp.
EXTRA = [
    (
        "B",
        2174.5,
        {
            "b1": "俄洛伊",
            "r4c1": "凯隐",
            "r4c2": "芸阿娜",
            "b2": "伊莉丝",
            "b3": "韦鲁斯",
            "b4": "伊莉丝",
            "b6": "塔里克",
            "b8": "卡特琳娜",
            "b9": "卡特琳娜",
        },
    ),
    (
        "B",
        2185,
        {
            "b1": "伊泽瑞尔",
            "b3": "韦鲁斯",
            "b6": "塔里克",
            "r1c4": "俄洛伊",
            "r2c3": "伊莉丝",
            "r4c1": "芸阿娜",
            "b5": "凯隐",
            "b7": "瑟提",
            "b8": "瑟提",
            "b4": "伊莉丝",
            "b2": "卡特琳娜",
            "b9": "卡特琳娜",
        },
    ),
    (
        "B",
        2307.5,
        {
            "r1c4": "俄洛伊",
            "r1c5": "瑟提",
            "r4c6": "卡特琳娜",
            "r4c7": "卡蜜尔",
            "b1": "芸阿娜",
            "b2": "芸阿娜",
            "b8": "伊莉丝",
            "b9": "伊莉丝",
        },
    ),
    (
        "B",
        2315,
        {"r1c4": "俄洛伊", "r1c5": "瑟提", "r4c6": "佛耶戈", "r4c7": "卡特琳娜", "b6": "卡蜜尔"},
    ),
    (
        "A",
        270,
        {"r1c4": "瑟提", "b1": "佐伊", "b2": "纳尔", "b3": "奥拉夫", "b4": "韦鲁斯", "b5": "凯隐"},
    ),
    (
        "A",
        306.3,
        {
            "r1c3": "内瑟斯",
            "b1": "凯南",
            "b2": "纳尔",
            "b3": "奥拉夫",
            "b4": "凯南",
            "b5": "凯隐",
            "b6": "瑟提",
        },
    ),
    ("A", 1874.5, {"r4c1": "吉格斯", "b1": "斯维因"}),
    ("A", 1876, {"r1c4": "斯维因", "r4c1": "吉格斯"}),
    (
        "A",
        1916,
        {
            "r1c3": "可酷伯",
            "r1c4": "斯维因",
            "r4c1": "吉格斯",
            "b1": "芸阿娜",
            "b2": "伊莉丝",
            "b6": "凯南",
            "b7": "纳尔",
            "b8": "卡特琳娜",
        },
    ),
    ("C", 867.5, {"r4c1": "卡特琳娜", "b1": "瑟提", "b2": "凯南", "b3": "内瑟斯"}),
    ("C", 871.1, {"r1c4": "内瑟斯", "r4c1": "卡特琳娜", "b3": "纳尔", "b4": "纳尔"}),
    ("E", 1590, {"r1c4": "古拉加斯", "r1c5": "奥拉夫", "r1c6": "奥拉夫", "r2c7": "奇亚娜"}),
    (
        "E",
        1597,
        {"r1c5": "古拉加斯", "r1c6": "奥拉夫", "r2c7": "奇亚娜", "r4c7": "妮蔻", "b1": "奥拉夫"},
    ),
]


def descriptor(a):
    # Normalize BGR channels independently, as TM_CCOEFF_NORMED does.
    a = a.reshape(-1, 31 * 31, 3)
    a = a - a.mean(axis=1, keepdims=True)
    a = a.reshape(len(a), -1)
    return a / np.maximum(np.sqrt((a * a).sum(axis=1, keepdims=True)), 1e-8)


def windows(f, x, y):
    raw, edge = texture(f, x, y, 5)
    # Leave a small search area to tolerate irregular bars and idle animation.
    return np.hstack(
        [
            descriptor(
                np.lib.stride_tricks.sliding_window_view(a, (31, 31), axis=(0, 1))[1::2, 1::2]
                .transpose(0, 1, 3, 4, 2)
                .copy()
            )
            for a in (raw, edge)
        ]
    )


@lru_cache(maxsize=1)
def _exemplars():
    lib = []
    for c, t, names in [*SAMPLES, *EXTRA]:
        _, pts, f = next(get(c, [t]))
        loc, _ = detect(f)
        for k, n in names.items():
            if n not in UNITS or k not in loc or abs(pts - t) > 0.05:
                raise ValueError((c, t, k, n))
            x, y = loc[k]
            raw, edge = texture(f, x, y)
            lib.append(
                (c, round(pts, 4), k, n, y, np.hstack([descriptor(raw), descriptor(edge)])[0])
            )
    return lib


class PieceReader:
    """One frame in. Return only visible bars, named if a sufficiently clear example matches."""

    def __init__(self, exclude=None):
        if exclude not in (None, "A", "B", "C", "E"):
            raise ValueError("未知分 P")
        self.sources = [row[:5] for row in _exemplars() if row[0] != exclude]
        self.bank = np.array([row[5] for row in _exemplars() if row[0] != exclude], np.float32)
        self.names = sorted({s[3] for s in self.sources})

    def read(self, frame):
        if (
            not isinstance(frame, np.ndarray)
            or frame.dtype != np.uint8
            or frame.shape != (480, 852, 3)
        ):
            raise ValueError("仅支持原片 852×480 BGR 画面")
        loc, off = detect(frame)
        output = {}
        for key, (x, y) in loc.items():
            features = windows(frame, x, y)
            match = (self.bank @ features.T).max(axis=1) * 0.5
            by_name = {}
            for i, v in enumerate(match):
                c, t, k, n, h = self.sources[i]
                if key in BENCH and k in BENCH and abs(y - h) > 4:
                    continue
                if n not in by_name or v > by_name[n][0]:
                    by_name[n] = (float(v), i)
            first, other = sorted(by_name, key=by_name.get, reverse=True)[:2]
            score, i = by_name[first]
            lead = score - by_name[other][0]
            crowded = any(abs(u - x) < 28 and abs(v - y) < 24 for u, v in off)
            ok = score >= 0.58 and lead >= 0.10 and not crowded
            c, t, k, _, _ = self.sources[i]
            output[key] = dict(
                name=first if ok else None,
                score=round(max(0.0, min(1.0, score)), 4),
                candidate=first,
                lead=round(lead, 4),
                runner_up=other,
                crowded=crowded,
                template=[c, t, k],
            )
        return output


# Review labels are never consulted by PieceReader.read.
def evaluation_cases():
    initial = {"r4c1": "凯隐"}
    field = {**initial, "r4c2": "芸阿娜", "b1": "俄洛伊"}
    mid = dict(
        r1c4="俄洛伊",
        r2c3="伊莉丝",
        r4c1="芸阿娜",
        b2="卡特琳娜",
        b3="韦鲁斯",
        b4="伊莉丝",
        b5="凯隐",
        b6="塔里克",
        b9="卡特琳娜",
    )
    later = dict(r1c4="俄洛伊", r1c5="瑟提", b1="芸阿娜", b2="芸阿娜", b8="伊莉丝", b9="伊莉丝")
    a = dict(r1c4="斯维因", r4c1="吉格斯", b1="芸阿娜", b2="伊莉丝")
    c = dict(r4c1="卡特琳娜", b1="瑟提", b2="凯南")
    e = dict(r4c1="佐伊", b1="贝蕾亚")
    e5 = dict(r1c5="古拉加斯", r1c6="奥拉夫", r2c7="奇亚娜", r4c7="妮蔻")
    return [
        ("B", [2133.4, 2134.4, 2135.4], initial),
        ("B", [2136.95, 2137.35], dict(initial, b1="俄洛伊")),
        ("B", [2138.7, 2140.7, 2142.7, 2144.7, 2146.1], field),
        ("B", [2181.8, 2182.4, 2183.1], mid),
        ("B", [2184.7, 2185.4], dict(mid, b1="伊泽瑞尔", b7="瑟提", b8="瑟提")),
        ("B", [2308.1, 2308.7], dict(later, r4c6="卡特琳娜", r4c7="卡蜜尔")),
        (
            "B",
            [2311.3, 2312.3, 2313.3, 2314.3],
            dict(later, r4c6="佛耶戈", r4c7="卡特琳娜", b6="卡蜜尔"),
        ),
        ("A", [1874.2, 1874.8], dict(r4c1="吉格斯", b1="斯维因")),
        ("A", [1879.3, 1880.9, 1882.5, 1884.1, 1885.7], a),
        ("C", [867.9, 868.6], dict(c, b3="内瑟斯")),
        ("C", [877.2, 878.6, 880.1, 881.2], dict(c, r1c4="内瑟斯", b3="纳尔", b4="纳尔")),
        ("E", [1114.7, 1115.05], e),
        ("E", [1115.49], dict(e, b2="佐伊")),
        ("E", [1115.93], dict(e, r4c2="佐伊")),
        ("E", [1116.77], dict(e, r4c2="佐伊", b2="伊莉丝")),
        (
            "E",
            [1122.7, 1123.7, 1124.7],
            dict(
                r4c1="佐伊",
                r4c2="佐伊",
                b1="伊莉丝",
                b2="凯隐",
                b3="凯隐",
                b4="贝蕾亚",
                b5="卡特琳娜",
            ),
        ),
        ("E", [1598.1, 1598.7], dict(e5, b1="奥拉夫")),
        ("E", [1600.3, 1601.3, 1602.3, 1603.3, 1604.3, 1605.3], dict(e5, r1c4="奥拉夫")),
    ]


def evaluate():
    import statistics
    import time

    from vision.frames import ROOT, save

    dest = ROOT / "outputs" / "第五轮" / "弈子"
    dest.mkdir(parents=True, exist_ok=True)
    evidence(dest)
    reader = PieceReader()
    omitted = {source: PieceReader(exclude=source) for source in "ABCE"}
    timings = []
    totals = {k: Counter() for k in ["full", "exclude_part"]}
    per_source = {k: {s: Counter() for s in "ABCE"} for k in totals}
    rows = []
    for code, times, label in evaluation_cases():
        for requested, t, f in get(code, times):
            assert not any(s == code and abs(t - pt) < 1 / 30 for s, pt, *_ in reader.sources)
            row = dict(part=code, t=requested, pts=round(t, 6), reference=label)
            for scope, model in (("full", reader), ("exclude_part", omitted[code])):
                start = time.perf_counter()
                out = model.read(f)
                if scope == "full":
                    timings.append((time.perf_counter() - start) * 1000)
                named = {k: d["name"] for k, d in out.items() if d["name"] is not None}
                match = sum(label.get(k) == v for k, v in named.items())
                metric = dict(
                    frames=1,
                    cells=len(label),
                    correct=match,
                    named_wrong=len(named) - match,
                    extra=len(named.keys() - label.keys()),
                    unknown=len(label.keys() - named.keys()),
                    full_match=int(named == label and set(out) == set(label)),
                    same_occupancy=int(set(out) == set(label)),
                    outside_library=sum(v not in model.names for v in label.values()),
                )
                totals[scope].update(metric)
                per_source[scope][code].update(metric)
                row[scope] = dict(metrics=metric, results=out)
            rows.append(row)
    output = dict(
        scope="已知有弈子的开发片段。单张外观验证，不含星级、装备、阶段与决策。exclude_part 按 A/B/C/E 去除对应分 P 所有模板，未排除同一主播其他分 P。两个分支均使用已看过的核对时点与开发阈值。",
        library=dict(count=len(reader.bank), names=reader.names, refs=reader.sources),
        total=totals,
        by_part=per_source,
        timing_ms=dict(median=round(statistics.median(timings), 2), samples=len(timings)),
        rows=rows,
    )
    save(dest / "外观核对.json", output)
    print(len(reader.bank), len(reader.names), output["timing_ms"])
    for k, m in totals.items():
        print(k, dict(m))
    for scope in totals:
        for row in rows:
            pred = row[scope]["results"]
            wrong = {
                k: [v["name"], row["reference"].get(k)]
                for k, v in pred.items()
                if v["name"] and v["name"] != row["reference"].get(k)
            }
            if wrong:
                print(scope, row["part"], row["t"], wrong)


def evidence(dest):
    import cv2

    from vision.frames import img

    def tiles(points, rect, cols, filename):
        x, y, w, h = rect
        cells = []
        for c, t in points:
            _, pts, f = next(get(c, [t]))
            v = np.zeros((h + 20, w, 3), np.uint8)
            v[20:] = f[y : y + h, x : x + w]
            cv2.putText(v, f"{c} {pts:.2f}", (3, 15), 0, 0.43, (230, 230, 230), 1, cv2.LINE_AA)
            cells.append(v)
        img(
            dest / filename,
            np.vstack([np.hstack(cells[i : i + cols]) for i in range(0, len(cells), cols)]),
        )

    tiles(
        [
            ("A", 1874),
            ("A", 1882),
            ("A", 1885),
            ("B", 2308.5),
            ("B", 2309.5),
            ("B", 2312),
            ("B", 2184.7),
            ("C", 868.5),
            ("C", 881),
            ("C", 882),
        ],
        (150, 260, 500, 116),
        2,
        "备战席遮挡核对.png",
    )
    tiles(
        [("B", t) for t in [2137, 2144, 2179.5, 2180.5, 2180.8, 2182.7]],
        (20, 109, 415, 268),
        3,
        "俄洛伊上场.png",
    )
    tiles(
        [
            ("B", t)
            for t in [2161.4, 2162.2, 2162.8, 2174.5, 2183.4, 2184.7, 2308.5, 2309.5, 2312, 2314]
        ],
        (148, 306, 518, 174),
        2,
        "购买与备战席.png",
    )


if __name__ == "__main__":
    evaluate()
