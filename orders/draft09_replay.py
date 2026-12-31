"""Replay only closed recordings. No pointer, desktop or client."""

from collections import Counter
import json
from pathlib import Path
import cv2
import numpy as np
from .recordings import open_recording
from .session_paths import session_path
from . import carousel_intercept as ci

OUT = Path(__file__).resolve().parents[1] / "outputs/普通匹配第八局/选秀"
OUT.mkdir(exist_ok=True, parents=True)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, x):
    path.write_text(json.dumps(x, ensure_ascii=False, indent=2), encoding="utf-8")


def metadata(run):
    root = session_path(run)
    game = read(root / "game.json")
    assert game["closed"]
    start = game["start"]
    result = {}
    for r in map(json.loads, (root / "events.jsonl").open(encoding="utf-8")):
        o = r["obs"]
        k = o.get("stage")
        if k in ("2-4", "3-4", "4-4", "5-4"):
            t = int(r["token"]) / 1000 - start
            ref = result.setdefault(
                k,
                dict(
                    stage=k,
                    hp=o.get("health"),
                    first=t,
                    items=o.get("gear", []),
                    roster=r["roster"],
                    actions=[],
                ),
            )
            if not ref["hp"]:
                ref["hp"] = o.get("health")
            ref["last"] = t
        elif k in ("2-5", "3-5", "4-5", "5-5"):
            ref = result.get(k[0] + "-4")
            if ref and "received" not in ref and o.get("gear"):
                diff = Counter(o["gear"]) - Counter(ref["items"])
                if diff:
                    ref["received"] = list(diff.elements())
    orders = {}
    for e in map(json.loads, (root / "device.jsonl").open(encoding="utf-8")):
        if e["event"] == "accepted" and e["job"].get("draft"):
            orders[e["ticket"]] = e
        elif e["event"] == "press" and e["ticket"] in orders:
            a = orders[e["ticket"]]
            source = a["at"] - a["obs_to_submit_ms"] / 1000
            result[a["stage"]]["actions"].append(
                dict(
                    ticket=e["ticket"],
                    goal=a["job"]["reason"],
                    point=e["xy"],
                    observed=round(source - start, 3),
                    pressed=round(e["at"] - start, 3),
                    to_submit=a["obs_to_submit_ms"],
                    to_press=round((e["at"] - source) * 1000, 2),
                )
            )
    return result


def extract(run):
    clips = metadata(run)
    cap = open_recording(session_path(run) / "game.mkv")
    step = 3 if run == "normal09" else 5
    f = np.zeros((1152, 2048, 3), np.uint8)
    for k, d in clips.items():
        cap.set(0, 1000 * d["first"])
        last = None
        rows = []
        for i in range(round((d["last"] - d["first"]) * 30 / step)):
            ok, raw = cap.read()
            if not ok:
                break
            f[:, 576:1472] = cv2.resize(
                raw[:, 540:1380], (896, 1152), interpolation=cv2.INTER_CUBIC
            )
            anchor = ci.bar(f, d["hp"], last)
            if anchor:
                last = anchor
            glow = float((f[892:964, 962:1086].min(2) > 130).mean())
            rows.append([round(i * step / 30, 3), anchor, round(glow, 3), ci.icons(f)])
            for _ in range(step - 1):
                cap.grab()
        d["rows"] = rows
        print(run, k, d["first"], d["hp"], d.get("received"), d["actions"], flush=True)
    cap.release()
    (OUT / (run + "_轨迹.json")).write_text(
        json.dumps(clips, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )


def demo(d, goal, delay=300):
    from unittest.mock import patch

    f = np.zeros((1152, 2048, 3), np.uint8)
    tr = ci.DraftTracker()
    tr.prime(
        dict(mode="normal", health=d["hp"], items=d["items"]), dict(top_items=goal)
    )
    gate = next(t for t, a, g, j in d["rows"] if t > 6 and g < 0.19)
    with patch.object(ci, "bar") as b, patch.object(ci, "icons") as icons:
        for t, a, g, js in d["rows"]:
            b.return_value = a
            icons.return_value = [q.copy() for q in js]
            f[892:964, 962:1086] = 0
            f[892 : 892 + round(g * 72), 962:1086] = 255
            v = tr.observe(
                f,
                dict(
                    mode="normal",
                    stage=d["stage"],
                    health=d["hp"],
                    draft_latency_ms=delay,
                ),
                round(t * 1000),
            )
            if v.get("move"):
                return dict(
                    gate=gate,
                    t=t,
                    lag=round(t - gate, 3),
                    chosen=v["primary"]["item"],
                    point=v["move"],
                    plan=v["reason"],
                    lead=v["lead_ms"],
                    omega=v["omega_rad_s"],
                    primary=v["primary"],
                )
    return dict(gate=gate, lag=None, plan=v.get("reason"))


def case_demo():
    results = {}
    for name in ("normal09", "normal08", "normal07"):
        for stage, d in read(OUT / (name + "_轨迹.json")).items():
            goal = [
                "鬼索的狂暴之刃",
                "朔极之矛",
                "珠光护手",
                "狂徒铠甲",
                "巨龙之爪",
                "纳什之牙",
            ]
            if name == "normal09":
                goal = [
                    {
                        "2-4": "巨人腰带",
                        "3-4": "锁子甲",
                        "4-4": "负极斗篷",
                        "5-4": "荆棘背心",
                    }[stage]
                ]
            q = demo(d, goal)
            print(name, stage, q["lag"], q["plan"], q.get("point"))
            results[name + "_" + stage] = q
    return results


def trajectory(d, goal, delay=300, lag=300, step=2, steal=False):
    """Use observed ring markers with a virtual avatar. Other players are not re-simulated."""
    from unittest.mock import patch

    f = np.zeros((1152, 2048, 3), np.uint8)
    tr = ci.DraftTracker()
    tr.prime(
        dict(mode="normal", health=d["hp"], items=d["items"]), dict(top_items=goal)
    )
    gate = next(t for t, a, g, j in d["rows"] if t > 6 and g < 0.19)
    commands = []
    actor = None
    taken = None
    closest = 99
    hit = None
    fired = None
    prev = 0.0
    with patch.object(ci, "bar") as b, patch.object(ci, "icons") as icons:
        for i, (t, a, g, js) in enumerate(d["rows"]):
            if t > gate + 6:
                break
            if commands:
                now = prev
                for event in commands:
                    at = event["time"] + lag / 1000
                    if at > t:
                        break
                    if at > now and fired:
                        dest = np.array(fired["aim"])
                        actor += (dest - actor) * min(
                            1, (at - now) / max(ci.travel(actor, dest), 0.001)
                        )
                    fired = event
                    now = max(at, now)
                if fired:
                    dest = np.array(fired["aim"])
                    actor += (dest - actor) * min(
                        1, (t - now) / max(ci.travel(actor, dest), 0.001)
                    )
                if steal and t > commands[0]["time"] + 0.7:
                    taken = commands[0]["item"]
                for c in js:
                    if c["item"] == taken or not 184 <= ci.ring_radius(c) <= 301:
                        continue
                    scaled = ci.travel(actor, ci.floor(c, 0, 0))
                    if c["item"] == commands[0]["item"]:
                        closest = min(closest, scaled)
                    if scaled < 0.25:
                        hit = dict(
                            t=t,
                            item=c["item"]
                            if c["score"] >= 0.8 and c["margin"] > 0.09
                            else None,
                            observed_score=round(c["score"], 3),
                        )
                        break
                if hit:
                    break
                a = (float(actor[0]), float(actor[1]) - 133)
            prev = t
            if i % step:
                continue
            b.return_value = a
            icons.return_value = [q.copy() for q in js if q["item"] != taken]
            f[892:964, 962:1086] = 0
            f[892 : 892 + round(g * 72), 962:1086] = 255
            v = tr.observe(
                f,
                dict(
                    mode="normal",
                    stage=d["stage"],
                    health=d["hp"],
                    draft_latency_ms=delay,
                    input_busy=bool(commands and t < commands[-1]["time"] + 0.44),
                ),
                round(t * 1000),
            )
            if v.get("move"):
                if actor is None:
                    actor = np.array(v["avatar"], dtype=float)
                tr.issued(v["move"], round(t * 1000) + 420)
                commands.append(
                    dict(
                        time=t,
                        aim=v["move"],
                        item=v["primary"]["item"],
                        reason=v["reason"],
                    )
                )
    return dict(
        stage=d["stage"],
        lag_ms=lag,
        steal=steal,
        commands=commands,
        hit=hit,
        closest=round(closest, 3),
        gate=gate,
    )


def times(d):
    gate = next(t for t, a, g, j in d["rows"] if t > 6 and g < 0.19)
    rows = d["rows"]
    out = dict(
        stage=d["stage"],
        start=round(d["first"], 3),
        release=gate,
        received=d.get("received"),
        input=d["actions"],
    )
    if not d["actions"]:
        return out
    a = d["actions"][0]
    first = a["pressed"] - d["first"]
    initial = next(r[1] for r in rows if r[0] >= gate and r[1])
    motion = next(
        (t for t, pt, g, js in rows if t > first and pt and ci.dist(pt, initial) > 5),
        None,
    )
    final = next(
        (pt for t, pt, g, js in rows if pt and first + 2.7 <= t <= first + 3.4), None
    )
    if motion and final:
        arrival = next(
            t for t, pt, g, js in rows if pt and t >= motion and ci.dist(pt, final) <= 6
        )
        out.update(
            onset=motion,
            endpoint=arrival,
            first_motion_ms=round(1000 * (motion - (a["observed"] - d["first"]))),
            travel_from_press_ms=round(1000 * (arrival - first)),
            terminal_bar=final,
        )
    return out


def rollouts():
    baseline = read(OUT / "normal09_轨迹.json")
    observed = [times(d) for d in baseline.values()]
    save(OUT / "触发与落点.json", observed)
    goals = {"2-4": "巨人腰带", "3-4": "锁子甲", "4-4": "负极斗篷", "5-4": "荆棘背心"}
    rows = [
        trajectory(d, [goals[d["stage"]]], lag=lag, steal=steal)
        for d in baseline.values()
        for lag in [150, 300, 450]
        for steal in [False, True]
    ]
    save(OUT / "行进与改道模拟.json", rows)
    for r in rows:
        print(
            r["stage"],
            r["lag_ms"],
            int(r["steal"]),
            [(c["time"], c["item"], c["aim"]) for c in r["commands"]],
            r["hit"],
            r["closest"],
        )


if __name__ == "__main__":
    import sys

    cv2.setNumThreads(2)
    if "--extract" in sys.argv:
        for n in ("normal09", "normal08", "normal07"):
            extract(n)
    save(OUT / "新决策定目标复测.json", case_demo())
    rollouts()
