"""Standalone synthetic example. Run as a separate process."""
from unittest.mock import patch
import tft


def main():
    fixture = {"champions": [{"name": "示例棋子", "cost": 3}], "items": [], "augments": []}
    with patch.object(tft, "season", fixture.__getitem__), \
         patch.object(tft, "guide", return_value={"economy": {}}), \
         patch.object(tft, "tab", return_value={"xp_to_next": {}}):
        from orders.atomic_ops import preview, compile_command, to_command
        from orders.receipt import buy_receipt

        shop = ["-", "示例棋子", "-", "-", "-"]
        state = dict(gold=13, shop=shop, roll_price=2)
        order = dict(kind="buy", name="示例棋子")
        raw = to_command(order)
        job = compile_command(raw, state)
        effect = preview(order, state, floor=10)["effect"]
        if job["slot"] != 2 or effect["gold_after"] != 10:
            raise RuntimeError("购买预判错误")
        print("合成局面 | 13 金，保留 10 金")
        print(f"购买第 {job['slot']} 格的示例棋子，预计剩余 {effect['gold_after']} 金")
        for gold, stable, expected, label in [
            (10, 1, "wait", "只有一帧，继续等待"),
            (9, 2, "conflict", "扣款不符，暂停"),
            (10, 2, "confirmed", "连续两帧空槽且扣款正确，确认成交"),
        ]:
            result = buy_receipt(13, effect["cost"], shop, job["slot"], gold, ["-"]*5, stable)
            if result != expected:
                raise RuntimeError(result)
            print(f"独立回执 | {result:9} | {label}")
        if compile_command(raw, dict(shop=["-"]*5)) is not None:
            raise RuntimeError("商店变化后旧指令应失效")
        try:
            preview(dict(kind="roll"), dict(state, gold=10), floor=10)
        except ValueError as exc:
            if str(exc) != "超过可用余额":
                raise
            print("成交后拒绝刷新 |", exc)
        else:
            raise RuntimeError("预算保护失效")
        print("离线演示通过")


if __name__ == "__main__":
    main()
