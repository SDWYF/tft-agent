"""Annotate operator-supplied screenshots and a manual roster. No input or window APIs."""

from __future__ import annotations
import time
import json
import os
import traceback
import cv2
import numpy as np
from .stream_vision import StreamReader
from .session_paths import D, ASSETS
from .trial_status import atomic, read_json
from .game_gear import inventory
from .game_policy import resolve_shop
from .match_hud import gold_of
from .sweep import detect_loot
from .duplex import DuplexSession
from .lineup_track import annotate_panel
from .standings_feed import StandingsFeed, FIELDS
from .huddle import parse_roster


def run():
    if D == ASSETS:
        raise ValueError("需要独立场次目录")
    cv2.setNumThreads(2)
    D.mkdir(exist_ok=True, parents=True)
    reader = StreamReader().preload("standard")
    hub = DuplexSession()
    last = ""
    start = time.monotonic()
    notes = dict(health=None, roster={}, mode="normal", items=[])
    standings = StandingsFeed()
    focus = {}
    atomic(D / "notes_status.json", dict(ready=True, pid=os.getpid()))
    while time.monotonic() - start < 3900 and not (D / "notes.stop").exists():
        req = read_json(D / "frame.json")
        if not req or req.get("token") == last:
            time.sleep(0.021)
            continue
        last = req["token"]
        try:
            start_frame = time.perf_counter()
            f = cv2.imdecode(np.fromfile(D / "current.jpg", np.uint8), 1)
            if f is None:
                raise ValueError("画面无效")
            change = dict(req.get("set") or {})
            board = standings.observe(
                f,
                start_frame * 1000,
                own_board=change.get("own_board"),
                target_traits=change.get("target_traits", focus.get("traits")),
                core=change.get("core", focus.get("carries")),
            )
            for key in FIELDS:
                change.setdefault(key, board.get(key))
            if board.get("health") == 0:
                change["health"] = 0
            if board.get("own_board") is False:
                change["own_board"] = False
                change.pop("patch", None)
                change.pop("roster", None)
            if f.shape[:2] != (1152, 2048):
                f = cv2.resize(f, (2048, 1152))
            x = change.pop("patch", {})
            notes["roster"] = parse_roster(dict(notes["roster"], **x))
            notes.update(change)
            notes["roster"] = parse_roster(notes["roster"])
            raw = reader.read(cv2.resize(f, (1920, 1080), interpolation=cv2.INTER_AREA))
            shop = resolve_shop(f, raw["shop"]) if "?" in raw["shop"] else raw["shop"]
            g = raw.get("gold")
            if g is None:
                g = gold_of(f)
            a = inventory(f)
            stage = change.get("stage") or raw.get("round")
            sn = detect_loot(f, dict(raw, obstacles=[])) if stage else {}
            targets = [(p["kind"], p["x"], p["y"]) for p in sn.get("drops", [])[:7]]
            obs = dict(
                health=notes.get("health"),
                rank=notes.get("rank"),
                alive_count=notes.get("alive_count"),
                stage=stage,
                gold=change.get("gold", g),
                level=change.get("level", raw.get("level")),
                xp=change.get("xp", raw.get("xp")),
                shop=change.get("shop", shop),
                phase=change.get("phase") or raw.get("phase"),
                items=change.get("items", a),
            )
            display = dict(read_only=True)
            panel = dict(
                title="复核回合、等级与余额", headline="等待有效画面", kind="wait"
            )
            if stage and notes["roster"] and obs["level"] and obs["gold"] is not None:
                try:
                    s = {**notes, **obs}
                    display = hub.tick(s, observed_ms=start_frame * 1000, shared_clock=True)
                    if not standings.away and not display.get("hold"):
                        focus = display.get("reference") or {}
                    panel = display["panel"]
                    if not display.get("hold"):
                        annotate_panel(panel, display["lineup"])
                except (TypeError, KeyError, ValueError) as e:
                    display["error"] = str(e)
            if change.get("title"):
                notes["title"] = change["title"]
            if notes.get("title"):
                panel["title"] = notes["title"]
            if change.get("headline"):
                panel["headline"] = change["headline"]
            if stage:
                panel["stage"] = stage
            panel.update(planning=True, mode="normal", changed=time.time())
            if obs["level"]:
                panel["level"] = obs["level"]
            if obs["gold"] is not None:
                panel["gold"] = obs["gold"]
            atomic(D / "commentary.json", panel)
            for key in (
                "offers",
                "can_refresh",
                "activity",
                "headline",
                "choice",
                "phase",
                "title",
                "shop",
                "gold",
                "xp",
                "level",
                "items",
                "offer_kind",
            ):
                notes.pop(key, None)
            if stage:
                notes["stage"] = stage
            if change.get("title"):
                panel["title"] = change["title"]
            atomic(D / "observed.json", notes)
            atomic(D / "agenda.json", display)
            summary = dict(
                s=stage,
                lv=obs["level"],
                x=obs["xp"],
                g=obs["gold"],
                cards=shop,
                items=a if any(y != "?" for y in a) else [],
                drops=targets,
                picks=[x["name"] for x in display.get("shop", [])],
                msg=display.get("panel", {}).get("economy", ""),
                offer=(display.get("choice") or {}).get("reason"),
            )
            ms = round((time.perf_counter() - start_frame) * 1000)
            with (D / "events.jsonl").open("a", encoding="utf8") as o:
                o.write(
                    json.dumps(
                        dict(
                            wall=time.time(),
                            token=last,
                            action=req.get("action"),
                            obs=obs,
                            roster=notes["roster"],
                            panel=panel,
                            ms=ms,
                            drops=targets,
                        ),
                        ensure_ascii=False,
                    )
                    + "\n"
                )
            w = req.get("width") or 576
            if w:
                tile = cv2.resize(
                    f, (w, round(w * 9 / 16)), interpolation=cv2.INTER_AREA
                )
                cv2.imencode(".jpg", tile, [cv2.IMWRITE_JPEG_QUALITY, 91])[1].tofile(
                    str(D / "mini.jpg")
                )
            atomic(
                D / "summary.json",
                dict(
                    token=last,
                    summary={
                        k: v for k, v in summary.items() if v not in (None, [], "")
                    },
                ),
            )
        except Exception as e:
            (D / "error.txt").write_text(traceback.format_exc(), encoding="utf8")
            atomic(D / "summary.json", dict(token=last, error=str(e)))
    hub.close()
    atomic(D / "notes_status.json", dict(ready=False, closed=True))


if __name__ == "__main__":
    run()
