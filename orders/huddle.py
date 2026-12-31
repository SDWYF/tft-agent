"""Read-only team briefing from the operator's confirmed observations.

Accept JSON from stdin. Nothing in this adapter reads or controls a game window.
"""

from __future__ import annotations
import json
import sys
import time
from .round_hub import RoundHub
from .session_paths import D, ASSETS
from .trial_status import atomic, read_json
from .engine import UNITS


def parse_roster(roster):
    known = {}
    for k, v in roster.items():
        if not v:
            continue
        if isinstance(v, str):
            stars = int(v[-1]) if v[-1:] in ("1", "2", "3") else 1
            name = v[:-1] if v[-1:] in ("1", "2", "3") else v
            v = dict(name=name, stars=stars, gear=None)
        if v["name"] not in UNITS:
            raise ValueError("未确认 " + v["name"])
        known[k] = v
    return known


def brief(req):
    if D == ASSETS:
        raise ValueError("请使用独立的 TFT_TRIAL_RUN")
    D.mkdir(parents=True, exist_ok=True)
    notes = read_json(D / "observed.json")
    if req.pop("reset", False):
        notes = {}
    stage = req.get("stage")
    if stage and stage != notes.get("stage"):
        for k in (
            "gold",
            "level",
            "xp",
            "offers",
            "can_refresh",
            "shop",
            "pressure",
            "free_rolls",
            "choice",
            "streak",
        ):
            notes.pop(k, None)
    if "patch" in req:
        req["roster"] = dict(notes.get("roster", {}), **req.pop("patch"))
    for k in (
        "activity",
        "headline",
        "kind",
        "offers",
        "can_refresh",
        "choice",
        "shop",
    ):
        notes.pop(k, None)
    notes.update(req)
    notes["roster"] = parse_roster(notes.get("roster", {}))
    notes.setdefault("mode", "normal")
    notes.setdefault("phase", "combat")
    notes.setdefault("shop", ["-"] * 5)
    notes.setdefault("xp", None)
    notes.setdefault("items", [])
    atomic(D / "observed.json", notes)
    if any(notes.get(k) is None for k in ("stage", "level", "gold", "health")):
        old = read_json(D / "commentary.json") if not req.get("clear") else {}
        panel = dict(
            old,
            mode=notes["mode"],
            planning=True,
            stage=notes.get("stage", "准备"),
            title=notes.get("activity", "等待完整的回合、血量和经济信息"),
            headline=notes.get("headline", "缺少关键字段，等待下一帧"),
            kind="wait",
            gold=notes.get("gold"),
            level=notes.get("level"),
        )
        result = dict(panel=panel, owner=None)
    else:
        hub = RoundHub()
        try:
            result = hub.evaluate(notes)
        finally:
            hub.close()
    panel = result["panel"]
    panel["changed"] = time.time()
    atomic(D / "commentary.json", panel)
    atomic(D / "agenda.json", result)
    with (D / "agenda.jsonl").open("a", encoding="utf-8") as f:
        f.write(
            json.dumps(
                dict(
                    wall=time.time(),
                    observed=notes,
                    panel=panel,
                    choice=result.get("choice"),
                    shop=result.get("shop"),
                    owner=result.get("owner"),
                ),
                ensure_ascii=False,
            )
            + "\n"
        )
    return dict(
        title=panel["title"],
        routes=panel.get("route"),
        cash=panel.get("economy"),
        gear=panel.get("gear"),
        buy=[x["name"] for x in result.get("shop", [])],
        choice={
            k: v
            for k, v in (result.get("choice") or {}).items()
            if k in ["action", "slot", "name"]
        },
        items=[x["name"] for x in result.get("top_items", [])],
    )


if __name__ == "__main__":
    print(json.dumps(brief(json.load(sys.stdin)), ensure_ascii=False))
