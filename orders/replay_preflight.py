"""Re-read post-receipt frames in all slow windows. Do not issue game input."""

import json
import time
import cv2
from unittest.mock import Mock
from . import normal07_replay as prior
from . import standard_port as sp
from .duplex import DuplexSession
from .board_vision import detect, layout
from .game_gear import inventory
from .hud_2400 import read as hud, own_health
from .session_paths import BASE
from .engine import CELLS
from .relay_preflight import OUT

CACHE = BASE / "preflight08"


def extract():
    from .normal07_replay import actions, metrics, read, load
    from .combat_window import Evidence

    a, m = actions()
    out = {}
    start = load("game.json")["start"] + 154
    for st, t, n, d in metrics(a, m)["stall"]:
        r = a[t - 1]
        out[t] = dict(
            stage=st,
            first=r["first"],
            base=r["t"],
            end=a[n - 1]["first"],
            elapsed=r["latency"],
            gap=d,
            frames=[],
        )
    for r in read("events"):
        t = round(int(r["token"]) / 1000 - start, 3)
        for z in out.values():
            if z["first"] < t < z["end"] and r["obs"]["stage"] == z["stage"]:
                o = r["obs"]
                g = dict(
                    t=t,
                    roster=r["roster"],
                    **{
                        k: o.get(k)
                        for k in "phase health rank lv xp xp_needed g shop gear seconds_left hold menu input_pending bench_clear_slots".split()
                    },
                    focus=(o.get("lineup") or {}).get("focus"),
                    watch=r["panel"].get("watch"),
                )
                z["frames"].append(g)
    path = CACHE / "gaps.json"
    path.write_text(json.dumps(out, ensure_ascii=False), encoding="utf8")
    ds = [r for r in read("device") if r["event"] == "directive"]
    vid = cv2.VideoCapture(str(next(prior.OUT.glob("*.mp4"))))
    samples = {}
    for key, z in out.items():
        cfg = load("one_game.json")
        p = dict(
            want=cfg.get("want", ""),
            floor=0,
            auto=" ".join(sorted(sp.enabled_for_match(cfg))),
        )
        for r in ds:
            if r["at"] > start + z["first"]:
                break
            p.update({k: v for k, v in r["goals"].items() if k in p})
        z.update(p)
        z["previous"] = a[key - 1]["reason"]
        z["failed_name"] = (
            a[key - 1]["job"].get("name") if z["previous"] == "落点或余额待核" else None
        )
        # Anchor at the real receipt time, not at the next main instruction.
        prev = z["base"] + z["elapsed"]
        frames = []
        evidence = Evidence()
        for g in z.pop("frames"):
            t = g["t"]
            if (
                t < prev - 0.01
                or t > z["first"] + 2.12
                or (frames and t - frames[-1]["t"] < 0.071)
            ):
                continue
            if not frames:
                vid.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
            else:
                while vid.get(cv2.CAP_PROP_POS_FRAMES) < round(t * 30):
                    if not vid.grab():
                        raise RuntimeError(t)
            ok, raw = vid.read()
            assert ok
            f = cv2.resize(raw, (2048, 1152), interpolation=cv2.INTER_CUBIC)
            loc, off = detect(layout(f))[:2]
            from .local_relay import read_bench_panel

            g.update(
                loc={k: list(map(int, v)) for k, v in loc.items()},
                free=sp.clear_seats(f),
                detail=read_bench_panel(f),
                fresh_health=own_health(f),
                hud=hud(f),
                tray=inventory(f),
            )
            # Rebuild the ordinary, frame-local action permissions. The shared
            # shop no longer has a second watch path without visual evidence.
            current = state(g, z)
            evidence.update(current, f, t)
            g["channels"] = current.get("ops") or {}
            frames.append(g)
        z["frames"] = frames
        samples[key] = z
    vid.release()
    (CACHE / "samples.json").write_text(
        json.dumps(samples, ensure_ascii=False, default=int), encoding="utf8"
    )


def state(g, z):
    f = g["hud"]
    level = g["lv"]
    xp, cap = (
        (f["xp"], f["xp_needed"])
        if f["level"] == level and f.get("xp") is not None
        else (g["xp"], g["xp_needed"])
    )
    focus = g.get("focus") or []
    return dict(
        set=19,
        mode="normal",
        own_board=True,
        normal_coordination=True,
        geometry_verified=True,
        detail_open=bool(g["detail"]),
        stage=z["stage"],
        round=z["stage"],
        phase=g["phase"],
        level=level,
        gold=g["g"],
        xp=xp,
        xp_needed=cap,
        health=g["health"] if g["health"] is not None else g["fresh_health"],
        rank=g["rank"],
        loc=g["loc"],
        roster=g["roster"],
        items=g["tray"],
        shop=g["shop"],
        seconds_left=g["seconds_left"],
        bench_clear_slots=g["bench_clear_slots"],
        menu=g["menu"],
        ops=g.get("channels") or {},
        free_seats=sorted(set(g["free"]) - set(g["roster"]) - set(g["loc"])),
        plan=dict(core=focus) if focus else {},
        lineup_focus=focus,
    )


def check(z, base_permissions):
    port = sp.StandardPort(Mock())
    port.enabled = (
        sp.enabled_for_match(dict(mode="normal", economy_auto=True))
        if base_permissions
        else set(z["auto"].split())
    )
    port.wanted = z["want"].split()
    port.floor = z["floor"]
    port.stage = z["stage"]
    if z["failed_name"]:
        port.fail.add(
            (
                z["stage"],
                "buy",
                z["frames"][0]["shop"].index(z["failed_name"]) + 1,
                None,
                None,
                None,
                z["failed_name"],
            )
        )
    last = None
    info = {}
    probe = None
    with DuplexSession() as d:
        try:
            for g in z["frames"]:
                if g.get("input_pending"):
                    continue
                s = state(g, z)
                before = time.perf_counter()
                port.stable = port.stable + 1 if last == set(s["loc"]) else 0
                last = set(s["loc"])
                s.update(
                    pts=before,
                    roster_verified=port.stable >= 1 and set(s["roster"]) == last,
                )
                board = (last & set(CELLS)) == (set(s["roster"]) & set(CELLS))
                s["field_verified"] = s["roster_verified"] or (
                    port.stable >= 2 and board and set(s["roster"]) <= last
                )
                s["absent_bench"] = sorted((set(s["roster"]) & set(sp.BENCH)) - last)
                s["board_complete"] = bool(
                    port.stable >= 2 and board and s["phase"] == "prepare"
                )
                lineup = d.intent(s)
                v = d.tick(
                    s, observed_ms=before * 1000, shared_clock=True, lineup=lineup
                )
                if v.get("error") or v.get("errors"):
                    raise ValueError((v.get("error"), v.get("errors")))
                from unittest.mock import patch

                port.last_frame = object()
                with (
                    patch.object(sp, "clear_seats", return_value=g["free"]),
                    patch(
                        "orders.local_relay.read_bench_panel", return_value=g["detail"]
                    ),
                ):
                    choice, _ = port.select(s, v)
                spent = time.perf_counter() - before
                info = dict(
                    hold=v.get("hold"),
                    phase=s["phase"],
                    missing=sorted(set(s["roster"]) - last),
                    extra=sorted(last - set(s["roster"])),
                    hp=s["health"],
                    ready=v.get("ready"),
                    gear=len(v.get("allocations", [])),
                    stance=(v.get("position") or {}).get("name"),
                )
                if choice:
                    j, _, source = choice
                    if source == "probe" and probe is None:
                        probe = dict(
                            t=round(g["t"] - z["first"] + spent, 3), pos=j["probe"]
                        )
                    if j["kind"] not in (
                        "level",
                        "equip",
                        "roll",
                        "sell",
                        "buy",
                        "move",
                    ):
                        continue
                    return dict(
                        t=round(g["t"] - z["first"] + spent, 3),
                        source=source,
                        job=j,
                        evidence=info,
                    )
            return dict(t=None, evidence=info, probe=probe)
        finally:
            port.close()


def run():
    cv2.setNumThreads(2)
    CACHE.mkdir(exist_ok=True)
    OUT.mkdir(exist_ok=True, parents=True)
    extract()
    rows = json.loads((CACHE / "samples.json").read_text(encoding="utf-8"))
    report = []
    for key, z in rows.items():
        row = dict(
            ticket=int(key),
            stage=z["stage"],
            original=z["gap"],
            mask=z["auto"],
            recorded=check(z, False),
            standard=check(z, True),
        )
        report.append(row)
        p = row["standard"]
        print(
            key,
            row["recorded"]["t"],
            p["t"],
            p.get("source"),
            str(p.get("job", p["evidence"]))[:143],
        )
    (OUT / "十四段录像复测.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False, default=int), encoding="utf-8"
    )


if __name__ == "__main__":
    run()
