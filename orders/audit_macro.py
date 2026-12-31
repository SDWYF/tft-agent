"""Read-only event replay and same-trial telemetry. No capture, key or mouse APIs."""

from collections import Counter
from time import perf_counter
import json
from .meta_match05 import views
from .duplex import DuplexSession
from .macro_plan import StageDirector, LABEL, itinerary, style_level
from .rolling_audit import stats, OUT
from .session_paths import session_path
from .engine import tft
from .tactic_jobs import market


def save(name, obj):
    (OUT / name).write_text(
        json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def events(run, name):
    with (session_path(run) / (name + ".jsonl")).open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def normal():
    rows = []
    waits = []
    joint = []
    market_ms = []
    summary = Counter()
    changes = []
    last = None
    trace = []
    with DuplexSession() as analysis:
        director = StageDirector()
        for i, e, old, s in views(trace):
            o = e["obs"]
            # Reconstruct the planner interface from the saved self roster. No
            # inference of client patch, live input permission or actual wins.
            s.update(own_board=True, roster_verified=not o.get("hold"), rank=o["rank"])
            start = perf_counter()
            info = analysis.intent(s)
            joint.append((perf_counter() - start) * 1000)
            start = perf_counter()
            m = director.observe(s, info)
            waits.append((perf_counter() - start) * 1000)
            if not m:
                summary["skipped"] += 1
                continue
            assert not m["route"] and m["revision"] == info["macro"]["revision"]
            summary[s["phase"]] += 1
            if s["health"] is None:
                summary["missing_health"] += 1
            if o.get("hold"):
                summary["held"] += 1
            if "macro_control" in s:
                start = perf_counter()
                book = market(s)["book"]
                market_ms.append((perf_counter() - start) * 1000)
                econ = book["economy"]
                summary["market_replay"] += 1
                if econ.get("tempo"):
                    summary["market_consumed"] += 1
            code = (m["stage"], m["control"]["weak"], m["control"]["paid"], m["reason"])
            if code != last:
                changes.append(
                    dict(
                        line=i,
                        phase=s["phase"],
                        stage=s["stage"],
                        hp=s["health"],
                        rank=s["rank"],
                        label=m["label"],
                        reason=m["reason"],
                        next=m["next"],
                        revision=m["revision"],
                    )
                )
                last = code
            rows.append(m["revision"])
    c = tft.read("meta/comps.json")["comps"]
    out = dict(
        source="normal05c events + controls，沿用已留存的有候选帧。己方及名单标志为离线重建，未知补丁不授权使用历史路线。",
        observations=len(joint),
        rounds=len({r["stage"] for r in changes}),
        revisions=max(rows),
        counts=summary,
        macro_only_ms=stats(waits),
        lineup_plus_macro_ms=stats(joint),
        market_only_ms=stats(market_ms),
        no_live_inputs=True,
        catalog=Counter(LABEL[style_level(r["style"])] for r in c),
        changes=changes,
        examples={LABEL[p]: itinerary(p) for p in LABEL},
    )
    save("整局计划核验.json", out)
    print({k: v for k, v in out.items() if k not in ("changes", "examples", "source")})


def trial():
    act = events("port04", "actions")
    a = [r for r in act if r["kind"] == "transit"]
    d = events("port04", "device")
    g = events("port05", "device")
    legs = [r for r in a if r["event"] == "input"]
    confirmed = [r for r in a if r["event"] == "confirmed"]
    buy = [r["press"] for r in legs if r["request"] == "Star4"]
    move = next(
        r["at"] for r in d if r["batch"] == "Star4Next" and r["event"] == "press"
    )
    steps = [r for r in g if r["event"] == "begin"]
    times = [r["at"] for r in g if r["event"] == "press"]
    summary = dict(
        transit=Counter(r["event"] for r in a),
        attempted=Counter(r["op"] for r in legs),
        confirmed=Counter(r["op"] for r in confirmed),
        receipts_ms=stats([r["ms"] for r in confirmed]),
        while_walking=sum(r["leg"] is not None for r in legs),
        reused=sum(r["kind"] == "identity_reused" for r in act),
        first_buy_to_second_ms=round((buy[1] - buy[0]) * 1000),
        second_buy_to_move_start_ms=round((move - buy[1]) * 1000),
        trials={
            run: [
                dict(
                    batch=r["batch"],
                    confirmed=r["count"],
                    outcome=r["outcome"],
                    error=r["reason"],
                )
                for r in rows
                if r["event"] == "finish"
            ]
            for run, rows in (("port04", d), ("port05", g))
        },
        automated_gear=[
            dict(
                batch=r["batch"],
                target=r["job"]["target"],
                use=r["job"]["use"],
                result=r["job"].get("result"),
            )
            for r in steps
        ],
        equipment_gap_ms=stats([(b - a) * 1000 for a, b in zip(times, times[1:])]),
        automatic_gear_s=round(
            next(r["ts"] for r in reversed(g) if r["event"] == "finish") - g[0]["ts"], 3
        ),
    )
    save("拾取与合成实测.json", summary)
    print({k: v for k, v in summary.items() if k not in ("trials", "automated_gear")})


if __name__ == "__main__":
    trial()
    normal()
