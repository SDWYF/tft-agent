"""Read only closed-game footage. Reevaluate three formerly unresolved drags."""

import cv2
import json
from .recordings import open_recording
from .review_normal11 import D, OUT, load, stream
from .standard_port import match_receipt
from .board_vision import detect, layout
from .game_gear import inventory


def replay():
    game = load(D / "game.json")
    assert game["closed"] and load(D / "one_game.json")["closed"]
    actions = load(OUT / "操作流水.json")
    before = {}
    trials = [j for j in actions if j["job"]["kind"] == "equip"]
    accepted = {
        x["ticket"]: x for x in stream("device.jsonl") if x["event"] == "accepted"
    }
    requested = {
        round(
            (accepted[j["id"]]["at"] - accepted[j["id"]]["obs_to_submit_ms"] / 1000)
            * 1000
        ): j["id"]
        for j in trials
    }
    for e in stream("events.jsonl"):
        token = int(e["token"])
        near = min(requested, key=lambda v: abs(v - token))
        if (
            abs(near - token) < 100
            and ((e.get("decision_trace") or {}).get("selected") or {}).get("item")
            == accepted[requested[near]]["job"]["item"]
        ):
            o = e["obs"]
            before[requested[near]] = dict(
                stage=o["stage"], roster=e["roster"], items=o.get("gear") or []
            )
    assert not set(requested.values()) - before.keys(), (
        set(requested.values()) - before.keys()
    )
    cv2.setNumThreads(2)
    cap = open_recording(
        D / "game.mkv", cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 2]
    )
    results = []
    try:
        for j in trials:
            base = before[j["id"]]
            job = j["job"]
            hit = None
            first = j["press"][0]
            stop = min(
                [x["press"][0] for x in actions if x["id"] > j["id"] and x["press"]]
                or [first + 2]
            )
            cap.set(cv2.CAP_PROP_POS_FRAMES, round(first * 30))
            observations = []
            prev = None
            for i in range(1, 51):
                if first + i / 30 >= stop:
                    break
                if i % 3:
                    cap.grab()
                    continue
                ok, f = cap.read()
                assert ok
                f = cv2.resize(f, (2048, 1152), interpolation=cv2.INTER_AREA)
                live = detect(layout(f))[0]
                b = dict(stage=j["stage"], items=inventory(f), loc=live)
                q = match_receipt(base, b, job, f)
                observations.append([i, b["items"], q[0] if q else None])
                if q and prev == q:
                    hit = round(i / 30, 3)
                    break
                prev = q
            results.append(
                dict(
                    ticket=j["id"],
                    item=job["item"],
                    output=job.get("result"),
                    pos=job["pos"],
                    original=j.get("why"),
                    new_delay=hit,
                    observations=observations,
                )
            )
    finally:
        cap.release()
    (OUT / "装备回执逐帧复测.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print([(r["ticket"], r["new_delay"]) for r in results])


if __name__ == "__main__":
    replay()
