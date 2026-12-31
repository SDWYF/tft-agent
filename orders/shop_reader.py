"""Template-only baseline for already open, unscaled 852x480 S19 video shops.

Template selection uses only two games of Rain. Do not feed these partial
observations to the full-state controller. No screenshot or client capture.
"""

from collections import Counter
from pathlib import Path
from time import perf_counter_ns
import statistics
import sys
import cv2
import numpy as np

from vision.frames import DIR, ROOT, load, read, save
from .engine import UNITS
from .video_stream import Reader, anchor, digits, slot

CONFIG = Path(__file__).with_name("shop_anchors.json")
OUTPUT = ROOT / "outputs" / "指令验证" / "商店跨局.json"


def normalize(images):
    values = np.array(images, dtype=np.float32).reshape(len(images), -1)
    values -= values.mean(axis=1, keepdims=True)
    return values / np.maximum(1e-6, np.linalg.norm(values, axis=1, keepdims=True))


class ShopReader(Reader):
    max_error = 15
    min_lead = 8

    def __init__(self):
        config = read(CONFIG)
        ranges = {c: (lo, hi) for c, lo, hi in config["ranges"]}

        def sample(c, t):
            if c not in ("A", "B", "C") or not ranges[c][0] - 0.1 <= t < ranges[c][1]:
                raise ValueError("模板超出 R1 或 R2 范围")
            return anchor(c, t)

        self.portraits = {
            n: slot(sample(c, t), j)[1:44, 2:-2].copy() for n, c, t, j in config["cards"]
        }
        self.numbers = [(v, digits(sample(c, t)).copy()) for v, c, t in config["balances"]]
        if not self.portraits.keys() <= UNITS.keys() or len(self.portraits) != len(config["cards"]):
            raise ValueError("卡面名不在本地 S19 名单或存在重复")
        self.names = tuple(self.portraits)
        self.library = normalize([p[::2, ::2] for p in self.portraits.values()])
        # Single digits in T1 were rendered about half a pixel further right.
        self.numbers.extend(
            [
                (
                    v,
                    cv2.warpAffine(
                        arr,
                        np.float32([[1, 0, 0.4], [0, 1, 0]]),
                        (14, 10),
                        borderMode=cv2.BORDER_REPLICATE,
                    ),
                )
                for v, arr in self.numbers
                if v < 10
            ]
        )

    def match(self, crop):
        patches = normalize(
            [crop[y : y + 43 : 2, x : x + 75 : 2] for y in range(3) for x in range(5)]
        )
        scores = cv2.gemm(self.library, patches, 1, None, 0, flags=cv2.GEMM_2_T).max(axis=1)
        return [(float(scores[i]), self.names[i]) for i in np.argsort(scores)[-2:][::-1]]


def evaluate(reader):
    meta = {r["id"]: r["group"] for r in read(DIR / "frames.json")}
    results, elapsed = {}, []
    for group, labels, folder in [
        ("T1", "reference", "frames"),
        ("追加局", "extra_reference", "holdout"),
    ]:
        rows = []
        counts = Counter()
        for row in read(ROOT / "vision" / (labels + ".json")):
            if not row.get("shop") or meta.get(row["id"], "追加局") != group:
                continue
            image = load(DIR / folder / (row["id"] + ".png"))
            t = perf_counter_ns()
            prediction, stats = reader.observe(image)
            elapsed.append((perf_counter_ns() - t) / 1e6)
            truth = row["shop"]
            counts["rows"] += 1
            counts["full_match"] += prediction["shop"] == truth
            for card, readout in zip(truth, prediction["shop"], strict=True):
                kind = "empty" if card == "-" else "card"
                counts[kind] += 1
                status = "correct" if readout == card else "unknown" if readout == "?" else "wrong"
                counts[kind + "_" + status] += 1
                if kind == "card" and card not in reader.portraits:
                    counts["outside_library"] += 1
            if row.get("gold") is not None:
                counts["balances"] += 1
                counts[
                    "gold_"
                    + (
                        "correct"
                        if row["gold"] == prediction["gold"]
                        else "unknown"
                        if prediction["gold"] is None
                        else "wrong"
                    )
                ] += 1
            rows.append(
                dict(
                    id=row["id"],
                    shop=truth,
                    gold=row.get("gold"),
                    prediction=prediction,
                    best_and_runner_up=stats,
                )
            )
        results[group] = dict(counts=dict(counts), rows=rows)
    return dict(
        templates=dict(cards=len(reader.portraits), gold=len({v for v, _ in reader.numbers})),
        scope="模板来自 R1、R2，T1 与追加局分开复查。已知有商店的原图，仅测五格和有标签的余额。阈值沿用过往调试，非盲测。",
        timing=dict(
            scope="模板已加载，原图已解码。仅裁切与匹配，毫秒。",
            n=len(elapsed),
            median_ms=round(statistics.median(elapsed), 3),
            p95_ms=round(sorted(elapsed)[(len(elapsed) * 95 + 99) // 100 - 1], 3),
        ),
        groups=results,
    )


def main():
    import argparse
    import json

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--sample", action="store_true", help="按固定间隔重新抽取 20 张神超录像截图并独立预测"
    )
    parser.add_argument("image", nargs="*", type=Path, help="已确认打开商店的同版录像截图")
    args = parser.parse_args()
    reader = ShopReader()
    if args.sample:
        from vision.frames import get, img

        times = [1155 + 87 * i for i in range(20)]
        rows = []
        tiles = []
        for i, (t, pos, f) in enumerate(get("E", times)):
            prediction, stats = reader.observe(f)
            tile = np.zeros((112, 562, 3), np.uint8)
            tile[:, 12:] = f[368:, 115:665]
            cv2.putText(tile, str(i), (2, 18), 0, 0.56, (255, 255, 255), 2)
            tiles.append(tile)
            rows.append(
                dict(
                    id=i,
                    part="E",
                    time_s=t,
                    pts_s=round(pos, 6),
                    **prediction,
                    best_and_runner_up=stats,
                )
            )
        OUTPUT.parent.mkdir(parents=True, exist_ok=True)
        save(OUTPUT.with_name("固定间隔预测.json"), rows)
        img(
            OUTPUT.with_name("固定间隔画面.png"),
            np.vstack([np.hstack(tiles[i : i + 2]) for i in range(0, len(tiles), 2)]),
        )
        print(len(rows), "frames")
        return
    if args.image:
        for path in args.image:
            print(
                json.dumps(
                    dict(path=str(path), **reader.observe(load(path))[0]), ensure_ascii=False
                )
            )
        return
    data = evaluate(reader)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    save(OUTPUT, data)
    print(data["templates"], data["timing"])
    for name, result in data["groups"].items():
        print(name, result["counts"])
        for r in result["rows"]:
            if (
                r["shop"] != r["prediction"]["shop"]
                or r["gold"] is not None
                and r["gold"] != r["prediction"]["gold"]
            ):
                print(r["id"], r["shop"], r["gold"], r["prediction"])


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
