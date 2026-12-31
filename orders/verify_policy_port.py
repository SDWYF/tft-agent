"""Compare the same recorded ordinary frames with changed controller versions.

Only verify_bound_port's isolated mock input window is used. Real user input and
capture are never created. No write occurs inside either recorded game.
"""

from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sys
import cv2
from .recordings import open_recording
from . import verify_bound_port as bound
from .session_paths import BASE, session_path
from .trial_status import read_json

OUT = BASE.parent / "outputs" / "滚动主控验收"


def run(autonomous=False):
    if autonomous:
        raise RuntimeError("本机模型复测已停用，请使用 orders.audit_closed_strategy 导出离线子智能体样本")
    assert "orders.standard_port" not in sys.modules
    OUT.mkdir(exist_ok=True, parents=True)
    cases = [
        ("normal10", 1157.59, "4-3", "德莱文", "no_space"),
        ("normal10", 1190.327, "4-3", "德莱文", "roll"),
        ("normal10", 1453.592, "5-1", "崔斯特", "buy"),
        ("normal10", 1586.996, "5-3", None, "equip"),
        ("normal11", 1445.0, "4-5", "格雷福斯", "roll"),
        ("normal11", 1510.0, "4-6", "伊芙琳", "buy"),
    ]
    rows = []
    for label in ("normal10", "normal11"):
        source = session_path(label)
        game = read_json(source / "game.json")
        assert game["closed"] and read_json(source / "one_game.json")["closed"]
        chosen = {}
        with (source / "events.jsonl").open(encoding="utf-8") as f:
            for line in f:
                e = json.loads(line)
                t = round(int(e["token"]) / 1000 - game["start"], 3)
                for session, anchor, stage, name, action in cases:
                    if (
                        session != label
                        or abs(t - anchor) > 4
                        or e["obs"].get("stage") != stage
                    ):
                        continue
                    o = e["obs"]
                    if action == "buy" and (
                        name not in (o.get("shop") or []) or e["phase"] != "prepare"
                    ):
                        continue
                    if action == "roll" and (
                        e["phase"] != ("combat" if anchor == 1190.327 else "prepare")
                        or (o.get("seconds_left") or 0) < 6
                    ):
                        continue
                    if anchor not in chosen or abs(chosen[anchor][0] - anchor) > abs(
                        t - anchor
                    ):
                        chosen[anchor] = (t, e, stage, name, action)
        assert len(chosen) == sum(c[0] == label for c in cases), list(chosen)
        cap = open_recording(
            source / "game.mkv", cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 2]
        )
        try:
            for anchor, (t, e, stage, name, action) in chosen.items():
                cap.set(cv2.CAP_PROP_POS_FRAMES, round(t * game["fps"]))
                ok, raw = cap.read()
                assert ok
                lvl = e["obs"]["lv"]
                # Deliberately force a conflict: a high floor and no rolls,
                # followed by a new plan before leaving the initial pause.
                hold = dict(
                    version=1,
                    until_stage=stage,
                    ttl_s=45,
                    floor=150,
                    shop=dict(must_buy=[]),
                )
                go = dict(
                    version=2, until_stage=stage, ttl_s=45, floor=0, allow_level=False
                )
                rid = "tftez:431022" if label == "normal10" else "tftez:431010"
                if name:
                    go["shop"] = dict(
                        must_buy=[name],
                        target_stars={name: 3},
                        roll_level=lvl,
                        roll_limit=4,
                    )
                    go["rules"] = [
                        dict(
                            when=dict(stage=stage),
                            steps=[
                                dict(kind="buy", name=name)
                                if action == "buy"
                                else dict(kind="roll")
                            ],
                        )
                    ]
                else:
                    go["shop"] = dict(must_buy=[])
                settings = dict(
                    want="",
                    floor=0,
                    set=dict(confirmed_route=rid),
                    strategies=[hold, go],
                )
                with TemporaryDirectory(dir=BASE, prefix="policy_replay_") as d:
                    row = bound.verify(raw, e, Path(d), t, settings)
                row.update(
                    game=label,
                    expected=action,
                    expected_name=name,
                    shop=e["obs"]["shop"],
                )
                rows.append(row)
        finally:
            cap.release()
    name = "双局端口复测.json"
    (OUT / name).write_text(
        json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    for r in rows:
        assert r["versions_seen"] == [1, 2], r
        if r["expected"] == "no_space":
            assert (
                r["strategy"]["version"] == 2
                and "roll" not in r["press"]
                and r["market"]["block"] == "无空位，优先腾格"
            ), r
            continue
        assert (
            r["submitted_version"] == 2
            and r["revision"] >= 4
            and r["press"] == [r["expected"]]
            and not r["failed"]
        ), r
        if r["expected"] == "buy":
            assert r["target"] == r["expected_name"]
        if r["expected"] == "equip":
            assert r["item"] == "装备拆卸器" and len(r["follow"]) == 2
    print("verified", len(rows))


if __name__ == "__main__":
    run(autonomous="--autonomous" in sys.argv)
