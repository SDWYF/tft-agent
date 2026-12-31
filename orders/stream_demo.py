"""A self-contained, read-only replay walk-through. No graphics or input device needed."""

from __future__ import annotations

from time import perf_counter as now

from vision.frames import ROOT, read
from .bench_stream import PRACTICE, VIDEO, incident
from .stream import Resident


def demo():
    print("云顶之弈  /  常驻程序离线演示    只读本地素材，所有动作均为推演", flush=True)
    r = Resident()
    try:
        r.reset()
        warm = r.request(dict(cmd="warm", modes=["trial"]))
        print(f"\n[1/4] 试炼预热 {warm['preload_ms']:.0f} 毫秒。开始增量核对棋盘。")

        def frame(i, **context):
            return r.request(
                dict(cmd="frame", path=PRACTICE / f"trial{i:02d}.jpg", context=context)
            )

        def expect(action):
            return r.request(
                dict(
                    cmd="expect",
                    game_id=r.state["game_id"],
                    rev=r.state["rev"],
                    action=action,
                )
            )

        start = frame(6, selected="b1")
        print("  初始详情", start["detail"]["name"], "   计划", start["ops"])
        expect(dict(op="move", src="b1", dst="r4c4", name="妮蔻"))
        drag = frame(9)
        moved = frame(11)
        expect(dict(op="buy", slot=3, name="瑟提"))
        bought = frame(14)
        if (
            drag["ready"]
            or moved["receipt"] != "confirmed"
            or bought["receipt"] != "confirmed"
        ):
            raise RuntimeError("截图回读与已有动作记录不符")
        print(
            "  拖起时暂停。落位、买牌核对完成，账本",
            {k: v["name"] for k, v in r.state["pieces"].items()},
        )
        print("\n[2/4] 识别蓝球、规划空地路径。测试 1-4 的不同经济分支。")
        for i in (18, 29):
            row = frame(i)
            print(
                f"  {row['round']}  英雄 {row['avatar']}  目标 {[(v['x'], v['y']) for v in row['drops']]}  落点 {row['ops'][0]['route'] if row['ops'] else '无'}"
            )
        event = incident(r)
        for name, case in event["cases"].items():
            print(
                " ",
                name,
                "→",
                "、".join(x["reason"] for x in case["reason"]) or "不执行",
            )
        print(
            "  旧交易回读顺序",
            event["receipts"],
            "   最终瑟提星级",
            event["result"]["stars"],
        )
        print("\n[3/4] 已有标准模式样例。四项并发规划，共享金币、格位和装备。")
        card = read(ROOT / "orders/examples/auto.json")
        t = now()
        p = r.request(
            dict(cmd="decide", state=dict(card["state"], goal=card["goal"], ready=True))
        )
        print(f"  调度、规划、动作推演共 {(now() - t) * 1000:.2f} 毫秒，不含游戏响应。")
        for group in p["accepted"]:
            print(" ", group["owner"], "→", group["reason"])
        print("\n[4/4] 预热标准录像并原速播放 3 秒。仅观测，不发送输入。", flush=True)
        r.request(dict(cmd="warm", modes=["standard"]))
        last = []

        def update(row):
            val = (row["gold"], *row["shop"])
            if row["new_market"] and last[-1:] != [val]:
                print(
                    f"  {row['pts_s']:.2f} 秒   {val[0]} 金  {' / '.join(val[1:])}",
                    flush=True,
                )
                last.append(val)

        result = r.replay(VIDEO, start_s=2079, duration_s=3, speed=1, on_frame=update)
        print(
            f"  已读 {result['counts']['frames']} 帧，跳过 {result['skipped']} 帧，单帧处理 P95 {result['core_ms']['p95']:.2f} 毫秒。"
        )
        print("\n演示结束。游戏未连接，后台线程即将退出。")
    finally:
        r.close()
