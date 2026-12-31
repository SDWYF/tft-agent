"""Read only closed historical recordings. No capture, controller or input imports."""

import argparse
from collections import Counter
import json
from pathlib import Path
import re

import cv2
from orders.recordings import open_recording
from orders.hud_2400 import own_health, read

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "commander" / "outputs"
GAMES = {
    "normal07": ROOT / "work/trials/normal07",
    "normal08": ROOT / "local/trials/normal08",
}


def candidates(path, start, stats):
    # Select online, without choosing good results retrospectively.
    first, last, count = {}, {}, Counter()
    prev = -1
    with path.open(encoding="utf-8") as lines:
        for line in lines:
            stats["events"] += 1
            e = json.loads(line)
            o, phase = e.get("obs") or {}, e.get("phase")
            stage = o.get("stage")
            if phase not in ("combat", "prepare") or not re.fullmatch(
                r"[2-9]-[1-7]", stage or ""
            ):
                continue
            t = round(float(e["token"]) / 1000 - start, 3)
            if t <= prev or t < 0:
                continue
            prev = t
            key = stage, phase
            age = t - first.setdefault(key, t)
            if age < 0.85 or t - last.get(key, -100) < 3 or count[key] >= 6:
                continue
            if o.get("error") or o.get("input_pending") or o.get("menu"):
                continue
            if type(o.get("g")) is not int or not 0 <= o["g"] <= 999:
                continue
            last[key] = t
            count[key] += 1
            lineup = o.get("lineup") or {}
            roles = {}
            for role in ("carry", "tank"):
                p = lineup.get(role) or {}
                if p.get("name"):
                    roles[role] = [p["name"], p.get("stars"), p.get("complete", [])]
            yield dict(
                t=t,
                stage=stage,
                phase=phase,
                gold=o["g"],
                hp=o.get("health"),
                level=o.get("lv"),
                seconds=o.get("seconds_left"),
                roles=roles,
                targets=lineup.get("target") or [],
                needs=lineup.get("needs") or [],
                route=(e.get("panel") or {}).get("route"),
                shop=o.get("shop"),
                tray=o.get("gear"),
                seats=o.get("bench_clear_slots"),
            )


def check(frame, row, pts):
    if abs(pts - row["t"]) > 0.11:
        return "misaligned"
    scaled = cv2.resize(frame, (2048, 1152), interpolation=cv2.INTER_AREA)
    hud = read(scaled)
    hp = own_health(scaled)
    row["video"] = dict(
        pts=round(pts, 3), hp=hp, level=hud["level"], phase=hud["phase"]
    )
    if hp is None:
        return "hp_unreadable"
    if (row["hp"] is not None and hp != row["hp"]) or not 0 < hp <= 100:
        return "hp_conflict"
    row["filled"] = [k for k in ("hp", "level") if row[k] is None]
    row["hp"] = hp
    if row["level"] is None:
        row["level"] = hud["level"]
    if type(row["level"]) is not int or not 1 <= row["level"] <= 10:
        return "level_unreadable"
    if hud["level"] is not None and hud["level"] != row["level"]:
        return "level_conflict"
    if hud["phase"] and hud["phase"] != row["phase"]:
        return "phase_conflict"
    return "accepted"


def extract(game):
    folder = GAMES[game]
    meta = json.loads((folder / "game.json").read_text(encoding="utf-8"))
    if meta.get("closed") is not True or meta.get("encode_exit") != 0:
        raise ValueError("仅允许已正常结束的录像")
    stats, samples = Counter(), []
    cap = open_recording(
        folder / "game.mkv", cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 3]
    )
    try:
        if not cap.isOpened() or abs(cap.get(cv2.CAP_PROP_FPS) - meta["fps"]) > 0.01:
            raise ValueError("录像缺失或帧率不符")
        for row in candidates(folder / "events.jsonl", meta["start"], stats):
            cap.set(cv2.CAP_PROP_POS_MSEC, row["t"] * 1000)
            ok, f = cap.read()
            result = (
                check(f, row, cap.get(cv2.CAP_PROP_POS_MSEC) / 1000)
                if ok
                else "decode_error"
            )
            row["status"] = result
            stats[result] += 1
            samples.append(row)
    finally:
        cap.release()
    if not stats["accepted"]:
        raise ValueError("没有通过画面核验的样本")
    OUT.mkdir(exist_ok=True)
    data = dict(game=game, frames=meta["frames"], stats=stats, samples=samples)
    (OUT / f"{game}.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(game, len(samples), dict(stats), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("game", choices=[*GAMES, "all"], default="all", nargs="?")
    args = parser.parse_args()
    cv2.setNumThreads(1)
    for game in GAMES if args.game == "all" else [args.game]:
        extract(game)
