"""Offline only. Rebuild compact traces for the archived purchase cohort."""

import json
import re
from .session_paths import session_path
from .verify_specialists import OUT as BASE, GAMES, save

OUT = BASE.parent / "连续编排"
CACHE = BASE.parents[1] / "work" / "chain21"


def read(p):
    return json.loads(p.read_text(encoding="utf8"))


def extract(label, cohort):
    folder = session_path(label)
    game = read(folder / "game.json")
    if game.get("closed") is not True:
        raise ValueError("未结束")
    actions = []
    receipts = {}
    with (folder / "device.jsonl").open(encoding="utf8") as f:
        for line in f:
            a = json.loads(line)
            if a.get("event") == "accepted":
                actions.append(
                    {
                        k: a.get(k)
                        for k in (
                            "at",
                            "ticket",
                            "job",
                            "gold",
                            "stage",
                            "phase",
                            "verified",
                            "source",
                            "obs_to_submit_ms",
                        )
                    }
                )
            elif a.get("event") in ("confirmed", "failed", "unresolved", "sent"):
                receipts[a["ticket"]] = [a["at"], a.get("event"), a.get("why")]
    windows = []
    for i, a in enumerate(actions):
        t = a["ticket"]
        if t not in cohort:
            continue
        pts = round(a["at"] * 1000 - a["obs_to_submit_ms"])
        end = a["at"] + (22 if "settlement" not in cohort[t] else 4)
        windows.append(
            dict(
                game=label,
                job=a,
                prev=cohort[t],
                receipt=receipts.get(t),
                next=actions[i + 1 : i + 6],
                pts=pts,
                end=end,
                rows=[],
            )
        )
    with (folder / "events.jsonl").open(encoding="utf8") as f:
        for line in f:
            m = re.search(r'"token"\s*:\s*"?(\d+)', line[:160])
            ts = int(m[1])
            hits = [w for w in windows if w["pts"] - 55 <= ts <= w["end"] * 1000]
            if not hits:
                continue
            x = json.loads(line)
            o = x["obs"]
            row = dict(
                pts=ts / 1000,
                ms=x.get("ms") or 0,
                phase=x.get("phase"),
                stage=o.get("stage"),
                gold=o.get("g"),
                level=o.get("lv"),
                roster=x.get("roster") or {},
                shop=o.get("shop"),
                health=o.get("health"),
                own_board=True,
                roster_verified=True,
                items=o.get("gear"),
                xp=o.get("xp"),
                xp_needed=o.get("xp_needed"),
                hold=bool(o.get("hold") or o.get("error") or o.get("menu")),
            )
            for w in hits:
                w["rows"].append(row)
    CACHE.mkdir(parents=True, exist_ok=True)
    (CACHE / (label + ".json")).write_text(
        json.dumps(windows, ensure_ascii=False, separators=(",", ":")), encoding="utf8"
    )
    return windows


def traces(rebuild=False):
    data = read(BASE / "购买复核.json")
    for label in GAMES:
        cache = CACHE / (label + ".json")
        cohort = {x["ticket"]: x for x in data if x["game"] == label and "dst" in x}
        yield from (
            extract(label, cohort) if rebuild or not cache.exists() else read(cache)
        )


def video_signals(samples):
    """Only read archived video. Keep small per-cell observations, not screenshots."""
    import cv2
    from .audit_closed_strategy import source_video
    from .board_vision import detect, layout
    from .combat_window import clear_seats

    result = {}
    for label in GAMES:
        cases = [
            w for w in samples if w["game"] == label and "settlement" not in w["prev"]
        ]
        if not cases:
            continue
        folder = session_path(label)
        game = read(folder / "game.json")
        if game.get("closed") is not True:
            raise ValueError(label)
        stream = source_video(folder)
        try:
            for w in cases:
                start = w["job"]["at"]
                h = []
                n0 = round((start - game["start"]) * game["fps"])
                first = n0 - round(0.2 * game["fps"])
                stream.set(cv2.CAP_PROP_POS_FRAMES, first)
                for idx in range(first, n0 + round(2.2 * game["fps"])):
                    ok, img = stream.read()
                    if not ok:
                        raise ValueError([label, idx])
                    if (idx - first) % max(1, round(game["fps"] / 10)):
                        continue
                    img = cv2.resize(img, (2048, 1152), interpolation=cv2.INTER_AREA)
                    hits, amb = detect(layout(img))
                    h.append(
                        dict(
                            frame=idx,
                            offset=round((idx - n0) / game["fps"], 3),
                            bars=sorted(hits),
                            free=clear_seats(img),
                            ambiguous=sorted(amb),
                        )
                    )
                result[key(w)] = h
        finally:
            stream.release()
    OUT.mkdir(parents=True, exist_ok=True)
    save(OUT / "局部视觉.json", result)
    return result


def key(w):
    return w["game"] + "-" + str(w["job"]["ticket"])


def verify(w, video):
    from .forecast_ledger import ForecastLedger

    a = w["job"]
    start = a["at"]
    first = min(
        (r for r in w["rows"] if r["pts"] <= start),
        key=lambda r: abs(r["pts"] * 1000 - w["pts"]),
    )
    assert (
        abs(first["pts"] * 1000 - w["pts"]) <= 50
        and first["gold"] == a["gold"]
        and a["verified"]
    )
    ledger = ForecastLedger()
    ledger.observe(first)
    ledger.track_job(a["job"], a["ticket"])
    f = ledger.snapshot()
    effect = f["pending"][0]["effect"]
    cut = w["next"][0]["at"] if w["next"] else start + 2
    result = dict(
        case=key(w),
        name=a["job"]["name"],
        baseline=w["prev"].get("settlement"),
        original=effect["dst"],
        stars=effect["stars"],
        status="unresolved",
        receipt=w["receipt"][2],
    )
    from .board_vision import CENTERS

    for r in w["rows"]:
        pts = r["pts"]
        if pts <= start:
            continue
        if pts >= cut or pts - first["pts"] >= 2:
            break
        if r["phase"] == "unknown":
            result["phase_gap"] = True
        signals = [z for z in video if z["offset"] <= pts - start]
        if signals:
            signal = signals[-1]
            uncertain = {
                k
                for x, y in signal["ambiguous"]
                for k, (cx, cy) in CENTERS.items()
                if abs(cx - x) < 22 and abs(cy - y) < 23
            }
            r = dict(
                r,
                loc=dict.fromkeys(signal["bars"]),
                free_seats=signal["free"],
                geometry_verified=True,
                ambiguous_bars=uncertain,
                vision_pts=start + signal["offset"],
            )
        ledger.observe(r, dict(hold=r["hold"]))
        snap = ledger.snapshot()
        ms = round(1000 * (pts - start))
        if snap["events"]:
            event = snap["events"][0]
            result.update(
                status=event["status"], destination=event.get("dst"), elapsed=ms
            )
            if event["status"] == "confirmed":
                result.setdefault("paid_ms", ms)
            break
        active = snap["pending"][0]
        if active.get("paid"):
            result.setdefault("paid_ms", ms)
        if active.get("witness"):
            result.setdefault("witness", active["witness"])
    if not result["baseline"]:
        obs = []
        for r in w["rows"]:
            if r["pts"] <= start:
                continue
            if r["stage"] != first["stage"]:
                break
            p = r["roster"].get(effect["dst"]) or {}
            if (
                p.get("name") == result["name"]
                and p.get("stars") == effect["stars"]
                and p.get("confirmed", True)
            ):
                result["later_log_ms"] = round((r["pts"] - start) * 1000)
                break
        for z in video:
            if z["offset"] < 0.5:
                continue
            obs.append(set(z["free"]))
        if obs:
            result["stable_freed"] = sorted(
                set.intersection(*obs[-5:]) & set(first["roster"])
            )
    if w["next"]:
        nxt = w["next"][0]
        result.update(
            next=nxt["job"]["kind"],
            interval=round((cut - start) * 1000),
            handoff=round((cut - w["receipt"][0]) * 1000),
        )
    return result


def audit(rebuild=False):
    samples = list(traces(rebuild))
    video = video_signals(samples) if rebuild else read(OUT / "局部视觉.json")
    rows = [verify(w, video.get(key(w), [])) for w in samples]
    save(OUT / "购买对照.json", rows)
    return rows


def run(rebuild=True):
    from collections import Counter
    from statistics import median, mean
    from math import ceil
    from .chain_lab import benchmark, simulate, autonomous

    rows = audit(rebuild)
    stats = Counter(x["status"] for x in rows)
    reviews = {r["case"]: r for r in rows}
    intervals = [b for w in traces() if (b := benchmark(w, reviews[key(w)]))]

    def distribution(samples):
        return dict(
            n=len(samples),
            mean=round(mean(samples), 4),
            median=round(median(samples), 4),
            p95=round(sorted(samples)[ceil(0.95 * len(samples)) - 1], 4),
            maximum=round(max(samples), 4),
        )

    sim = simulate()
    cpu = [[], []]
    for seed in range(50):
        results = {}
        for flag in (seed % 2, 1 - seed % 2):
            r = autonomous(seed, bool(flag))
            cpu[flag].extend(x["ready_ms"] for x in r[1:6])
            results[flag] = [(x["kind"], x["name"], x["slot"]) for x in r]
        assert results[0] == results[1]
    report = dict(
        cases=len(rows),
        confirmed=stats["confirmed"],
        paid=sum("paid_ms" in x for x in rows),
        recovered=sum(x["status"] == "confirmed" and not x["baseline"] for x in rows),
        lost=sum(x["status"] != "confirmed" and bool(x["baseline"]) for x in rows),
        witness=sum(bool(x.get("witness")) for x in rows),
        later=sum(
            bool(x.get("later_log_ms")) and x["status"] != "confirmed" for x in rows
        ),
        frames=sum(len(seq) for seq in read(OUT / "局部视觉.json").values()),
        original=distribution([p["original_ms"] for p in intervals]),
        modeled=distribution([p["modeled_ms"] for p in intervals]),
        reasons=Counter(p["reason"] for p in intervals),
        local_off=distribution(cpu[0]),
        local_on=distribution(cpu[1]),
        simulation=dict(
            steps=len(sim),
            depth=max(r["plan"]["depth"] for r in sim),
            hits=sim[-1]["plan"]["hits"],
            skips=sim[-1]["plan"]["skips"],
        ),
    )
    save(OUT / "操作间隔.json", intervals)
    save(OUT / "十八步模拟.json", sim)
    save(OUT / "汇总.json", report)
    print(report)
    if report["lost"]:
        raise AssertionError("旧样本出现退化")


if __name__ == "__main__":
    import sys

    run("--reuse" not in sys.argv)
