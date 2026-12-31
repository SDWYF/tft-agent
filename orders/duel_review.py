"""Closed-recording comparison. Never opens a live game or input device."""

from collections import Counter, defaultdict
import json
from .session_paths import BASE, session_path
from .normal07_replay import metrics

OUT = BASE.parent / "outputs/普通匹配第七局"
WORK = BASE / "review08"


def read(p):
    return json.loads(p.read_text(encoding="utf-8"))


def write(p, val):
    p.write_text(
        json.dumps(val, ensure_ascii=False, indent=2, default=int), encoding="utf-8"
    )


def audit(run, trim):
    D = session_path(run)
    game = read(D / "game.json")
    assert game["closed"]
    start = game["start"] + trim
    rows = []
    manual = []
    cmds = []
    for ln in (D / "device.jsonl").open(encoding="utf8"):
        r = json.loads(ln)
        if r["event"] == "directive":
            cmds.append(r)
        if r["event"] == "accepted":
            rows.append(
                r | {"k": r["job"]["kind"], "t": round(r["at"] - start, 3), "press": []}
            )
        elif r["event"] == "press" and isinstance(r.get("ticket"), str):
            manual.append(dict(t=round(r["at"] - start, 3), kind=r["kind"], xy=r["xy"]))
        elif rows and r.get("ticket") == rows[-1]["ticket"]:
            if r["event"] == "press":
                rows[-1]["press"].append(r["at"])
            elif r["event"] in ("confirmed", "sent", "unresolved", "failed"):
                rows[-1].update(
                    outcome=r["event"], reason=r.get("why"), latency=r.get("elapsed")
                )
    for i, r in enumerate(rows):
        pre = rows[i - 1] if i else {}
        follow = pre.get("job", {}).get("follow_gear")
        linked = (
            follow
            and all(
                r["job"].get(k) == follow.get(k)
                for k in ("kind", "pos", "item", "result")
            )
            and r["directive_id"] == pre.get("directive_id")
        )
        r["local"] = bool(not r["source"].startswith("directive") or linked)
        r["delay"] = r.get("seconds_since_directive")
        r["first"] = round((r["press"] or [r["at"]])[0] - start, 3)
        r.setdefault("latency", None)
        r.setdefault("reason", "no_receipt")
    result = metrics([r for r in rows if r["press"]], [r["kind"] for r in manual])
    result["manual"] = manual
    result["no_press"] = [r["ticket"] for r in rows if not r["press"]]
    result["actions_by_phase"] = {
        p: Counter(r["k"] for r in rows if r["phase"] == p)
        for p in ("prepare", "combat", "unknown", "choice")
    }
    stats = defaultdict(
        lambda: dict(
            seconds=Counter(),
            blocked=Counter(),
            ops=Counter(),
            samples=0,
            unknown_shop=0,
            unknown_xp=0,
            unknown_level=0,
            first=None,
            first_gold=None,
            seen=[],
            spent=0,
        )
    )
    frames = []
    prior = None
    pickups = []
    for ln in (D / "events.jsonl").open(encoding="utf8"):
        r = json.loads(ln)
        o = r["obs"]
        k = o["stage"]
        t = round(int(r["token"]) / 1000 - start, 3)
        if not k or t < 0:
            continue
        a = stats[k]
        phase = o.get("phase")
        panel = r["panel"]
        if a["first"] is None:
            a["first"] = t
        if a["first_gold"] is None and phase == "prepare":
            a["first_gold"] = o.get("g")
        if prior:
            dur = min(0.5, t - prior[0])
            b = stats[prior[1]]
            b["seconds"][prior[2]] += dur
            if prior[3]:
                b["blocked"][prior[3]] += dur
            for key, val in prior[4].items():
                if val is True:
                    b["ops"][key] += dur
        prior = t, k, phase, o.get("hold"), o.get("channels") or {}
        if phase == "prepare":
            a["samples"] += 1
            a["unknown_shop"] += int("?" in (o.get("shop") or []))
            a["unknown_xp"] += int(o.get("xp") is None)
            a["unknown_level"] += int(o.get("lv") is None)
        if k.startswith(("4-", "5-", "6-")) and (
            not frames or t - frames[-1]["t"] >= 0.55
        ):
            frames.append(
                dict(
                    t=t,
                    stage=k,
                    phase=phase,
                    gold=o.get("g"),
                    health=o.get("health"),
                    level=o.get("lv"),
                    xp=o.get("xp"),
                    seconds=o.get("seconds_left"),
                    hold=o.get("hold"),
                    items=o.get("gear") or [],
                    roster=r.get("roster", {}),
                    shop=o.get("shop") or [],
                    ops=o.get("channels") or {},
                    gear=panel.get("gear"),
                    economy=panel.get("economy"),
                    queue=r.get("queue"),
                    focus=(o.get("lineup") or {}).get("focus") or [],
                    pending=o.get("input_pending"),
                    pickup=o.get("pickup_state"),
                )
            )
        if (
            phase in ("combat", "prepare", "unknown")
            and k.endswith("-7")
            and (not pickups or t - pickups[-1]["t"] >= 0.5)
        ):
            pickups.append(
                dict(
                    t=t,
                    stage=k,
                    hp=o.get("health"),
                    phase=phase,
                    location=o.get("pickup_state"),
                )
            )
    for k, record in stats.items():
        for key in ("seconds", "blocked", "ops"):
            record[key] = {n: round(v, 2) for n, v in record[key].items()}
        actions = [r for r in rows if r["stage"] == k]
        record["actions"] = Counter(r["k"] for r in actions)
        record["roll_seconds"] = [
            round(r["first"] - record["first"], 2) for r in actions if r["k"] == "roll"
        ]
    result["stages"] = stats
    write(WORK / (run + "_frames.json"), frames)
    write(WORK / (run + "_pickup.json"), pickups)
    write(OUT / (run + "_对照.json"), result)
    return result


if __name__ == "__main__":
    for n, t in (("normal07", 154), ("normal08", 90)):
        x = audit(n, t)
        print(n, x["all"], x["local"], x["new_directive"], x["actions_by_phase"])
        for k, z in x["stages"].items():
            if k.startswith(("4-", "5-")):
                print(
                    k,
                    z["first"],
                    z["first_gold"],
                    z["seconds"],
                    z["roll_seconds"],
                    z["ops"].get("buy"),
                    z["ops"].get("equip"),
                    z["unknown_shop"],
                    z["samples"],
                )
