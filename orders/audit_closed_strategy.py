"""Retrospective audit of three finished logs. No live frames or control port."""

import json
from pathlib import Path
import cv2

from .background_control import context
from .session_paths import session_path
from .engine import UNITS
from .duplex import DuplexSession
from .replay_experience import read_frame
from .round_review import ReviewSession

OUT = Path(__file__).resolve().parents[1] / "outputs" / "滚动主控验收"
STAGES = "2-1 2-3 2-5 3-1 3-2 3-5 3-7 4-1 4-2 4-5 4-6 5-1 5-2 5-5 6-1 6-2".split()


def samples(label):
    folder = session_path(label)
    if (
        json.loads((folder / "game.json").read_text(encoding="utf-8")).get("closed")
        is not True
    ):
        raise ValueError("仅支持已结束的日志")
    seen = set()
    with (folder / "events.jsonl").open(encoding="utf-8") as fh:
        for i, raw in enumerate(fh, 1):
            row = json.loads(raw)
            o = row["obs"]
            stage = o.get("stage")
            if stage in seen or stage not in STAGES or row.get("phase") != "prepare":
                continue
            roster = row.get("roster")
            if not roster or any(
                p.get("name") not in UNITS or p.get("stars") not in (1, 2, 3)
                for p in roster.values()
            ):
                continue
            if (
                o.get("menu")
                or o.get("hold")
                or o.get("error")
                or o.get("input_pending")
            ):
                continue
            if not all(type(o.get(k)) is int for k in ("g", "lv", "health")):
                continue
            if not 1 <= o["health"] <= 100 or not 1 <= o["lv"] <= 10 or o["g"] < 0:
                continue
            seen.add(stage)
            yield i, dict(
                replay_token=int(row["token"]),
                mode="normal",
                set="S19",
                stage=stage,
                phase="prepare",
                level=o["lv"],
                gold=o["g"],
                health=o["health"],
                rank=o.get("rank"),
                xp=o.get("xp"),
                xp_needed=o.get("xp_needed"),
                roster=roster,
                shop=o.get("shop"),
                items=o.get("gear"),
                pts=int(row["token"]) / 1000,
            )


def source_video(folder):
    path = folder / "game.mkv"
    if (folder / "game.replay.json").is_file():
        from .recordings import open_recording

        stream = open_recording(path)
    else:
        stream = cv2.VideoCapture(
            str(path), cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 2]
        )
    if not stream.isOpened():
        raise ValueError("未找到历史录像")
    return stream


def export(label, *, destination=None):
    """Offline reports only. No model process, input worker or active sessions."""
    import re

    if not re.fullmatch(r"normal[0-9]+[a-z]?", label):
        raise ValueError("只允许历史对局编号")
    folder = session_path(label)
    game = json.loads((folder / "game.json").read_text(encoding="utf8"))
    if game.get("closed") is not True:
        raise ValueError("只允许已结束的对局")
    stream = source_video(folder)
    result = []
    review = ReviewSession()
    try:
        with DuplexSession() as desk:
            for line, s in samples(label):
                t = s.pop("replay_token") / 1000 - game["start"]
                stream.set(cv2.CAP_PROP_POS_FRAMES, round(t * game["fps"]))
                ok, frame = stream.read()
                if not ok:
                    raise ValueError(f"无法读取 {label} 第 {line} 行对应画面")
                img = cv2.resize(frame, (2048, 1152), interpolation=cv2.INTER_AREA)
                before = s["xp"], s["xp_needed"]
                obs = read_frame(img, s["level"])
                conflict = obs and any(
                    a is not None and a != b for a, b in zip(before, obs)
                )
                if conflict:
                    source = "冲突待复核"
                    s["xp"], s["xp_needed"] = None, None
                elif obs:
                    s["xp"], s["xp_needed"] = obs
                    source = "录像"
                elif None not in before:
                    source = "原日志"
                else:
                    source = "未知"
                    s["xp"], s["xp_needed"] = None, None
                s.update(own_board=True, normal_coordination=True)
                info = context(s, desk.intent(s), [])
                for k in ("可执行", "留金选项", "节奏建议", "升一级后余额"):
                    info.pop(k, None)
                snapshot = review.observe(s, info)
                cost = snapshot["market"]["upgrade_cost"]
                result.append(
                    dict(
                        game=label,
                        line=line,
                        t=round(t, 3),
                        source=source,
                        logged=before,
                        visible=obs,
                        upgrade_cost=cost,
                        after_level=snapshot["market"]["after_level"],
                        review=snapshot,
                        brief=info,
                    )
                )
    finally:
        stream.release()
    out = destination if destination is not None else OUT.parent / "经验与模型对照"
    out.mkdir(exist_ok=True, parents=True)
    (out / f"{label}复盘题.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    return result


if __name__ == "__main__":
    import sys

    for label in sys.argv[1:] or ("normal07", "normal08", "normal09"):
        print(label, len(export(label)), flush=True)
