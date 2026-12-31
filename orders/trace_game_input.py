"""Separate in-game presses by timestamp, pointer and device side. Unassigned does not prove origin."""

import json
from .session_paths import D
from .trial_status import read_json, atomic
from math import dist


def attribute(folder=D):
    origin = read_json(folder / "game.json")["start"]

    def rows(name):
        with (folder / name).open(encoding="utf-8") as file:
            for line in file:
                try:
                    yield json.loads(line)
                except ValueError:
                    pass

    events = [e for e in rows("device.jsonl") if e["event"] == "press"]
    taken = set()
    presses = []
    open_press = {}
    for e in rows("interventions.jsonl"):
        if e.get("session", origin) != origin:
            continue
        k = e["action"]
        if not e["down"]:
            prior = open_press.pop(k, None)
            if prior:
                prior.update(
                    end=e["xy"], duration=round(e["t"] - origin - prior["t"], 3)
                )
            continue
        r = dict(t=round(e["t"] - origin, 3), action=k, xy=e["xy"])
        match = [
            (abs(e["t"] - a["at"]), i, a)
            for i, a in enumerate(events)
            if i not in taken
            and k in ("left", "right")
            and bool(a.get("right")) == (k == "right")
            and abs(e["t"] - a["at"]) < 0.17
            and dist(e["xy"], a["xy"]) < 10
        ]
        if match:
            _, i, a = min(match)
            r["ticket"] = a["ticket"]
            taken.add(i)
        open_press[k] = r
        presses.append(r)
    loose = [r for r in presses if "ticket" not in r]
    return dict(total=len(presses), correlated=len(taken), unassigned=loose)


if __name__ == "__main__":
    record = attribute()
    atomic(D / "input_review.json", record)
    print(record["total"], record["correlated"], record["unassigned"][-4:])
