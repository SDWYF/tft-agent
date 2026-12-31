"""Controller-side strategy interface. Defaults to validation only. Never starts a game."""

import argparse
import json
import sys
import time
from .rolling_strategy import validate
from .session_paths import D, ASSETS
from .trial_status import atomic, read_json


def publish(folder, spec, title=""):
    """Single producer. The ordinary observer consumes the latest complete envelope."""
    validate(spec)
    cfg = read_json(folder / "one_game.json")
    recording = read_json(folder / "game.json")
    if (
        folder == ASSETS
        or cfg.get("mode") != "normal"
        or cfg.get("closed")
        or cfg.get("until", 0) <= time.perf_counter()
        or not recording
        or recording.get("closed")
        or not recording.get("hwnd")
        or not recording.get("game")
        or (cfg.get("hwnd"), cfg.get("pid")) != (recording["hwnd"], recording["game"])
        or (folder / "notes.stop").exists()
    ):
        raise ValueError("当前未绑定有效的普通局")
    previous = read_json(folder / "director.json")
    installed = read_json(folder / "pilot.json").get("control") or {}
    if spec["version"] <= max(
        installed.get("version", 0), (previous.get("strategy") or {}).get("version", 0)
    ):
        raise ValueError("请使用更高版本号")
    message = dict(id=str(time.time_ns()), time=time.time(), title=title, strategy=spec)
    atomic(folder / "director.json", message)
    return dict(published=message["id"], version=spec["version"])


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--status", action="store_true")
    mode.add_argument("--publish", action="store_true")
    cli.add_argument("--title", default="")
    args = cli.parse_args()
    if args.status:
        v = read_json(D / "pilot.json")
        result = {
            k: v.get(k)
            for k in (
                "wall",
                "control",
                "background",
                "state",
                "market_decision",
                "route_warning",
                "pending",
            )
        }
    else:
        spec = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        result = publish(D, spec, args.title) if args.publish else validate(spec)
    print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))


if __name__ == "__main__":
    main()
