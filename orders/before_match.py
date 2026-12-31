"""Run in a standalone Python process before a match. Cannot launch the game."""

from collections import Counter
import json
import statistics
import time
import cv2
from . import normal07_replay as prior
from . import replay_preflight
from .local_relay import readiness, BenchProbe, read_bench_panel
from .relay_preflight import OUT, simulation
from .standard_port import enabled_for_match


def panels():
    # Recorded deliberate inspections, plus negative samples after the panel closed.
    v = cv2.VideoCapture(str(next(prior.OUT.glob("*.mp4"))))
    results = []
    try:
        for t, seat, expected in [
            (65, "b1", "加里奥"),
            (406, "b7", "内瑟斯"),
            (878, "b1", "卡蜜尔"),
            (1099, "b6", "德莱文"),
            (72, "b1", None),
            (416, "b7", None),
            (888, "b1", None),
            (1488, "b6", None),
        ]:
            v.set(0, t * 1000)
            state = dict(
                stage="test",
                loc={seat: (300, 315)},
                phase="prepare",
                own_board=True,
                roster={},
            )
            probe = BenchProbe()
            probe.opened(state, seat, 0)
            for i in range(2):
                ok, raw = v.read()
                if not ok:
                    raise RuntimeError("录像读取失败")
                f = cv2.resize(raw, (2048, 1152), interpolation=cv2.INTER_CUBIC)
                probe.observe(state, f, (i + 1) * 0.1)
                if not i and state["roster"]:
                    raise AssertionError("单帧写入")
            unit = state["roster"].get(seat, {})
            results.append(
                dict(
                    t=t,
                    expected=expected,
                    actual=unit.get("name"),
                    stars=unit.get("stars"),
                    detail=read_bench_panel(f),
                )
            )
    finally:
        v.release()
    return results


def run():
    OUT.mkdir(exist_ok=True, parents=True)
    t = time.monotonic()
    result = readiness(enabled_for_match(dict(mode="normal", economy_auto=True)))
    from .session_paths import recording_space

    result["recording"] = recording_space()
    errors = result["errors"]
    if result["restricted"]:
        errors.append("自动权限有缺项")
    result["panels"] = panels()
    if any(row["expected"] != row["actual"] for row in result["panels"]):
        errors.append("详情遮挡核对未通过")
    replay_preflight.run()
    rows = json.loads((OUT / "十四段录像复测.json").read_text(encoding="utf-8"))
    result["windows"] = {}
    for key in ("standard", "recorded"):
        times = [r[key]["t"] for r in rows if r[key]["t"] is not None]
        result["windows"][key] = dict(
            total=len(rows),
            under_two=sum(t < 2 for t in times),
            unresolved=[r["ticket"] for r in rows if r[key]["t"] is None],
            median=statistics.median(times) if times else None,
            maximum=max(times, default=None),
        )
    if len(rows) != 14 or result["windows"]["standard"]["under_two"] < 11:
        errors.append("录像长间隔可覆盖数退化")
    result["simulations"] = []
    for single in (False, True):
        trial = simulation(single_board=single)
        (OUT / ("连续商店十秒.json" if single else "主控停顿十秒.json")).write_text(
            json.dumps(trial, ensure_ascii=False, indent=2), encoding="utf8"
        )
        confirmations = Counter(x["why"] for x in trial["receipts"])
        expected = (
            {"new_shop": 1, "arrival": 1}
            if single
            else {
                "xp": 1,
                "sold": 1,
                "placed": 3,
                "returned": 1,
                "worn": 3,
                "new_shop": 1,
            }
        )
        for kind, n in expected.items():
            if confirmations[kind] < n:
                errors.append("缺少回执 " + kind)
        if trial["max_gap"] >= 2 or not trial["while_busy"]:
            errors.append("操作停顿或执行时未读帧")
        if len(trial["calls"]) != len(trial["receipts"]) or any(
            r["why"]
            not in (
                "xp",
                "placed",
                "sold",
                "arrival",
                "new_seat",
                "new_shop",
                "returned",
                "worn",
                "merge",
            )
            for r in trial["receipts"]
        ):
            errors.append("存在未确认动作")
        result["simulations"].append(
            dict(
                single_board=single,
                receipts=confirmations,
                **{
                    k: trial[k]
                    for k in ("frames", "count", "while_busy", "max_gap", "done")
                },
            )
        )
    result["duration"] = round(time.monotonic() - t, 2)
    (OUT / "赛前验收.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(result["windows"], result["simulations"], errors)
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    run()
