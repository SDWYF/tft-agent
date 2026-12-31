"""Reproduce two manually anchored shop replays, offline only."""

import csv

import cv2
import numpy as np

from vision.frames import DIR, ROOT, SOURCES, get, img, save
from .receipt import buy_receipt
from .feedback import audit


DEST = DIR / "receipts"
REPORT = ROOT / "outputs" / "指令录像核验.md"
# Human annotations: initial cards (unneeded names are anonymous), intended
# purchases, and clear exemplars of each balance from the very same clip.
CLIPS = {
    "B": (
        2309,
        range(61),
        ["莉莉娅", "佐伊", "佛耶戈", "伊泽瑞尔", "烈娜塔·戈拉斯克"],
        [(3, 3)],
        {0: 15, 15: 12},
    ),
    "E": (
        1115,
        range(1, 91),
        ["伊莉丝", "佐伊", "凯隐", "卡特琳娜", "凯隐"],
        [(2, 1), (1, 1), (3, 1), (4, 1), (5, 1)],
        {1: 5, 15: 4, 48: 3, 72: 2, 80: 1, 89: 0},
    ),
}
# Independently read from playback, used only AFTER evaluating the stream.
EXPECTED = {"B": [11], "E": [10, 43, 70, 79, 83]}


def replay(code):
    start, indices, cards, orders, labels = CLIPS[code]
    frames = {}
    for i, (_, pos, f) in zip(indices, get(code, [start + i / 30 for i in indices])):
        if f.shape[:2] != (480, 852) or abs((pos - start) * 30 - i) > 0.5:
            raise ValueError((code, i, pos, f.shape))
        frames[i] = (pos, f[389:480, 210:660].copy())
    if len(frames) != len(indices):
        raise ValueError("Missing frames")
    gray = {i: cv2.cvtColor(f, cv2.COLOR_BGR2GRAY) for i, (_, f) in frames.items()}
    digits = {i: g[5:15, 211:225] for i, g in gray.items()}
    rows, events = [], []
    previous, stable = None, 0
    before, balance = cards.copy(), labels[indices.start]
    for i, g in gray.items():
        means = [g[76:86, x : x + 79].mean() for x in range(6, 440, 90)]
        shop = ["-" if m < 20 else name for name, m in zip(cards, means)]
        distances = sorted((cv2.absdiff(digits[i], digits[j]).mean(), v) for j, v in labels.items())
        error, nearest = distances[0]
        gold = nearest if error <= 12 and distances[1][0] - error >= 5 else None
        state = (gold, shop)
        stable = 0 if gold is None else stable + 1 if state == previous else 1
        previous = state
        result, slot = "idle", None
        if len(events) < len(orders):
            slot, cost = orders[len(events)]
            result = buy_receipt(balance, cost, before, slot, gold, shop, stable)
            if result == "confirmed":
                events.append((i - stable + 1, i, slot, cards[slot - 1], balance, gold))
                before, balance = shop.copy(), gold
        rows.append(
            [
                code,
                i,
                round(frames[i][0], 6),
                *[round(v, 2) for v in means],
                round(error, 2),
                round(distances[1][0], 2),
                gold,
                slot,
                stable,
                result,
            ]
        )

    if [(e[0], e[1]) for e in events] != [(i, i + 1) for i in EXPECTED[code]]:
        raise AssertionError((code, events))
    if any(r[-1] == "conflict" for r in rows):
        raise AssertionError("Unexpected conflict")
    # A transient blank and a delayed debit must both remain pending.
    checks = (range(5, 8), None, 3) if code == "B" else (range(40, 43), 4, 1)
    pending, expected_gold, target = checks
    for i in pending:
        r = rows[i - indices.start]
        if r[2 + target] >= 20 or r[-4] != expected_gold or r[-1] != "wait":
            raise AssertionError((code, "premature debit or missing transient blank", i))
    keep = {0, 5, 6, 7, 8} if code == "B" else {1, 7, 8, 41, 42}
    keep.update(i for event in events for i in event[:2])
    strips = []
    for i in sorted(keep):
        _, crop = frames[i]
        row = rows[i - indices.start]
        panel = np.full((91, 605, 3), 22, np.uint8)
        panel[:, 155:] = crop
        for line, label in enumerate(
            [
                f"{code} #{i}  {row[2]:.3f}s",
                f"gold {row[-4] if row[-4] is not None else '?'}  x{row[-2]}",
                row[-1],
            ]
        ):
            cv2.putText(
                panel,
                label,
                (6, 21 + line * 26),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.45,
                (195, 245, 210),
                1,
                cv2.LINE_AA,
            )
        strips.append(panel)
    img(DEST / (code + ".png"), np.vstack(strips))
    return rows, events


def main():
    DEST.mkdir(parents=True, exist_ok=True)
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    rows, summary = [], []
    for code in CLIPS:
        trace, events = replay(code)
        rows.extend(trace)
        _, indices, cards, orders, labels = CLIPS[code]
        tape = dict(
            initial=dict(gold=labels[indices.start], shop=cards),
            commands=[dict(op="buy", slot=j, name=cards[j - 1]) for j, _ in orders],
            frames=[
                dict(
                    frame=r[1],
                    gold=r[-4],
                    shop=["-" if m < 20 else n for m, n in zip(r[3:8], cards)],
                )
                for r in trace
            ],
        )
        checked = audit(tape)
        if checked["status"] != "done" or [v["frame"] for v in checked["log"]] != [
            e[1] for e in events
        ]:
            raise AssertionError(checked)
        save(DEST / (code + ".json"), tape)
        for first, ack, slot, card, before, gold in events:
            t = trace[ack - CLIPS[code][1].start][2]
            summary.append(f"|{code}|{slot} · {card}|{before} → {gold}|{first}|{ack}|{t:.3f}|")
    with (DEST / "trace.csv").open("w", encoding="utf-8", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(
            [
                "clip",
                "frame",
                "pts_s",
                "gray1",
                "gray2",
                "gray3",
                "gray4",
                "gray5",
                "best_mae",
                "second_mae",
                "gold",
                "slot",
                "stable",
                "receipt",
            ]
        )
        writer.writerows(rows)
    report = f"""# 购买回执录像核验

两段本地无声录像共 {len(rows)} 帧。在人工给定初始商店、购买顺序、价格和金币样本后，
`orders.receipt.buy_receipt` 按顺序确认了 {len(summary)} 笔，确认帧均为扣款与目标空槽同时出现的下一帧。
本次只验证回执逻辑。录像没有指令发送时间，不能据此计算操作延迟或断言购买由程序发起。

|片段|槽位与人工标注|金币|首次同时满足的帧|确认帧|确认时源视频秒数|
|---|---|---|---:|---:|---:|
{chr(10).join(summary)}

## 容易误判的帧

- B 第 5～7 帧第三格名条连续变暗，卡片上移遮挡金币，程序将余额记为未知，三帧均返回 `wait`。第 8 帧恢复原卡和 15 金币。第 11 帧才出现 12 金币及空槽，第 12 帧确认。
- E 第 7 帧第二格短暂变暗，第 8 帧恢复。第 40～42 帧第一格名条已暗，余额仍为 4，即使连续多帧也需等待。第 43 帧变为 3，第 44 帧确认。第三、第五格的同名凯隐按槽位区分。

## 复核口径

两段均为 852×480、30 帧/秒。B 取 {SOURCES["B"]} 的 2309～2311 秒，E 取 {SOURCES["E"]} 的 1115～1118 秒。
帧号按相对起点的秒数乘以 30 四舍五入，B 从 0 开始，E 的第 0 帧时间戳略早于起点，故从 1 开始。
每帧用原图左上角为原点，在 x 从 216 起每隔 90 像素、y 为 465 的五块 79×10 名条上取灰度均值，低于 20 视作空槽。
非空槽沿用人工标注的原身份，无法排除同槽换卡。金币取 (421,394) 起 14×10 灰度块，与同片段人工读数样本比较平均绝对误差。
最佳误差超过 12，或次佳与最佳相差不足 5，余额记为未知。余额与五格状态同时连续一致才累计稳定帧，未知余额清零。

人工金币样本以帧号对应余额。B 为 0→15、15→12。E 为 1→5、15→4、48→3、72→2、80→1、89→0。
模板包含后续画面，阈值按这两段画面选取。此结果不代表独立测试准确率、通用文字识别能力或实机验收。

在项目根目录运行 `python -X utf8 -B -m orders.replay` 可复现。脚本按时间顺序读取状态，最后用人工核对过的扣款帧检查结果。
[B 关键帧](../data/vision_s19/receipts/B.png) · [E 关键帧](../data/vision_s19/receipts/E.png) · [逐帧记录](../data/vision_s19/receipts/trace.csv)
"""
    REPORT.write_text(report, encoding="utf-8")
    print(len(rows), "frames", *summary, sep="\n")


if __name__ == "__main__":
    main()
