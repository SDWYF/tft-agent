"""Shadow decisions for historical observations. No client access and no injected actions."""

import json
import time
from collections import Counter
from pathlib import Path
from .audit_fifth import read, start, stats
from .combat_window import PhaseBridge, Evidence
from .avatar_lane import AvatarLane
from .standard_port import valid

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs/战斗协同"
SRC = ROOT / "work/combat"


def main():
    clips = {
        r["index"]: r
        for r in map(
            json.loads,
            (SRC / "filtered.jsonl").read_text(encoding="utf-8").splitlines(),
        )
    }
    bridge = PhaseBridge()
    evidence = Evidence()
    avatar = AvatarLane()
    wait = Counter()
    phases = Counter()
    count = Counter()
    cases = []
    timings = []
    sources = Counter()
    spans = Counter()
    prev = None
    for i, row in enumerate(read("events"), 1):
        o = row["obs"]
        stamp = int(row["token"])
        stage = o.get("stage")
        t = stamp / 1000 - start
        clear = (
            not o.get("selling")
            and not o.get("menu")
            and o.get("hold") not in ("非己方棋盘", "已结算", "观测已过期")
        )
        known = sum(n not in ("?", None) for n in (o.get("shop") or []))
        orig = o.get("phase")
        begin = time.perf_counter()
        phase = bridge.resolve(
            stage,
            orig,
            o.get("countdown_raw"),
            stamp,
            clear=clear,
            shop_visible=bool(known >= 4 and o.get("lv") and o.get("g") is not None),
        )
        phases[phase] += 1
        sources[bridge.source] += 1
        # Interface projection only. No visual holder evidence is invented.
        s = dict(
            phase=phase,
            clock_raw=o.get("countdown_raw"),
            health=o.get("health"),
            level=o.get("lv"),
            gold=o.get("g"),
            stage=stage,
            mode="normal",
            geometry_verified=True,
            own_board=clear,
            shop=o.get("shop"),
            roster=row.get("roster") or {},
            seconds_left=o.get("seconds_left"),
            loc={},
        )
        c = clips.get(i)
        if c:
            s.update(
                drops=c["drops"],
                avatar=c["avatar"],
                obstacles=c["obstacles"],
                drops_verified=bool(clear and c["avatar"] and c["drops"]),
            )
        evidence.update(s, None, t)
        timings.append(1000 * (time.perf_counter() - begin))
        if o.get("hold") == "等待明确阶段":
            wait["original"] += 1
            ops = s.get("ops") or {}
            if not stage:
                wait["no_round"] += 1
            elif phase in ("prepare", "combat"):
                wait[phase] += 1
            elif ops.get("forecast"):
                wait["partial"] += 1
            else:
                wait["no_evidence"] += 1
            if ops.get("buy"):
                wait["stable_market_clock"] += 1
            if (
                (phase in ("prepare", "combat") or ops.get("forecast"))
                and s["roster"]
                and s["level"]
                and s["health"]
                and s["gold"] is not None
            ):
                wait["has_planner_inputs"] += 1
        if not c:
            continue
        s.update(loc=c["loc"])
        j = avatar.observe(s, t)
        if not j or not valid(j, s):
            continue
        k = (stage, phase)
        count[k] += 1
        if not prev or prev[0] != stage or t - prev[1] > 1.2:
            cases.append(
                dict(
                    t=round(t, 2),
                    stage=stage,
                    phase=phase,
                    point=j["point"],
                    avatar=c["avatar"],
                    drops=c["drops"],
                )
            )
        prev = stage, t
        spans[phase] += 1
        avatar.issued(s, j["point"], t)
    info = dict(
        observations=sum(phases.values()),
        phases=phases,
        sources=sources,
        old_wait=wait,
        window_only_ms=stats(timings),
        visual_frames=len(clips),
        scan_ms=stats([a["ms"] for a in clips.values()]),
        pickup_proposals=spans,
        by_stage={f"{s} {p}": v for (s, p), v in count.items()},
        pickup_examples=cases,
    )
    OUT.mkdir(exist_ok=True)
    (OUT / "录像复核.json").write_text(
        json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print({k: v for k, v in info.items() if k not in ("by_stage", "pickup_examples")})
    print(info["by_stage"])


if __name__ == "__main__":
    main()
