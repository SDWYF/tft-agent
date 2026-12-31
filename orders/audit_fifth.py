"""Read-only instrumented normal06 audit. Match repeated sequence IDs by stream order."""

from .recordings import open_recording
from .finish_fifth import SRC, OUT
from .trial_status import read_json
from .rolling_audit import stats
from .game_gear import inventory
from .board_vision import detect, layout
from .gear_steward import read_icons
from collections import Counter, defaultdict
import cv2
import json
import csv
import numpy as np

start = read_json(SRC / "game.json")["start"]


def save(name, data):
    (OUT / name).write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def read(stem):
    with (SRC / (stem + ".jsonl")).open(encoding="utf-8") as fh:
        yield from map(json.loads, fh)


def actions():
    batch = 0
    active = None
    rows = []
    for r in read("device"):
        e = r["event"]
        if e == "directive":
            batch += 1
        if e == "accepted":
            assert active is None
            active = dict(
                ticket=r["ticket"],
                at=r["at"] - start,
                job=r["job"],
                source=r["source"],
                group=batch,
                stage=r["stage"],
                press=[],
                macro=r.get("macro"),
                hp=r["health"],
                gold=r["gold"],
            )
            rows.append(active)
        if e == "press":
            if isinstance(r["ticket"], str):
                rows.append(
                    dict(
                        ticket=r["ticket"],
                        at=r["ts"] - start,
                        job=dict(kind=r["kind"]),
                        source="manual",
                        group=-1,
                        stage=None,
                        press=[r],
                        status="direct",
                        reason="direct",
                        end=None,
                    )
                )
            else:
                assert active and r["ticket"] == active["ticket"]
                active["press"].append(r)
        if e in ("confirmed", "failed", "sent", "unresolved"):
            assert active and active["ticket"] == r["ticket"]
            active.update(status=e, reason=r["why"], end=r["at"] - start)
            active = None
    assert active is None
    return rows


def video():
    return open_recording(
        SRC / "game.mkv", cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 3]
    )


def take(cap, t):
    cap.set(1, round(30 * t))
    ok, p = cap.read()
    assert ok
    return cv2.resize(p, (2048, 1152), interpolation=cv2.INTER_AREA)


def extract():
    cv2.setNumThreads(2)
    cap = video()
    parts = []
    report = []
    for i, r in enumerate((x for x in actions() if x["job"]["kind"] == "equip"), 1):
        p = r["press"][0]
        t = p["ts"] - start
        x, y = p["dest"]
        f = take(cap, t - 0.14)
        g = take(cap, t + 0.69)

        def crop(q):
            return q[y - 78 : y - 16, x - 60 : x + 60]

        def tray(q):
            a, b = p["xy"]
            return cv2.resize(q[b - 25 : b + 25, a - 25 : a + 25], (62, 62))

        row = np.hstack([tray(f), crop(f), crop(g), tray(g)])
        cv2.putText(
            row,
            str(i),
            (64, 16),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (255, 255, 255),
            1,
            cv2.LINE_AA,
        )
        parts.append(row)
        loc = detect(layout(g))[0]
        cand = [
            k
            for k, (cx, cy) in loc.items()
            if abs(x - cx * 2048 / 852) < 25 and abs(y - cy * 2.4 - 72) < 30
        ]
        seen = read_icons(g, loc, {k: dict(gear=None) for k in cand})
        report.append(
            dict(
                index=i,
                time=round(t, 3),
                status=r["status"],
                job=r["job"],
                dest=p["dest"],
                before=inventory(f),
                after=inventory(g),
                icons=seen,
            )
        )
    strip = np.vstack([np.hstack(parts[i : i + 4]) for i in range(0, len(parts), 4)])
    cv2.imencode(".png", strip)[1].tofile(str(OUT / "装备拖动对照.png"))
    save("装备逐次复核.json", report)
    for t, name in [
        (1779.2, "七心之钢成型"),
        (1859.3, "决胜轮装备"),
        (1214.2, "八级搜牌"),
    ]:
        cap.set(1, round(t * 30))
        cv2.imencode(".png", cap.read()[1])[1].tofile(str(OUT / (name + ".png")))
    cap.release()


def analyze():
    rows = actions()
    data = []
    pre = []
    stages = defaultdict(list)
    for e in read("events"):
        o = e["obs"]
        if not o.get("stage"):
            continue
        ts = int(e["token"]) / 1000 - start
        data.append((ts, o))
        if o["phase"] == "prepare":
            pre.append(o)
            stages[o["stage"]].append(o)

    def score(values):
        return dict(
            n=len(values),
            hp=sum(x.get("health") is not None for x in values),
            rank=sum(x.get("rank") is not None for x in values),
            source=Counter(x.get("health_source") for x in values),
            unknown_xp=sum(x.get("xp") is None for x in values),
            known_shop=sum("?" not in x.get("shop", []) for x in values),
            unknown_time=sum(x.get("seconds_left") is None for x in values),
            macro=sum(x.get("strategy_revision") is not None for x in values),
            errors=sum(bool(x.get("worker_errors") or x.get("error")) for x in values),
        )

    summary = dict(
        stages={k: score(v) for k, v in stages.items()},
        prepare=score(pre),
        vision=stats([o["timings"]["vision_ms"] for o in pre]),
        local=stats(
            [
                o["timings"]["local_ms"]
                for o in pre
                if o["timings"].get("local_ms") is not None
            ]
        ),
    )
    joined = []
    presses = []
    for i, r in enumerate(rows):
        if r["source"] == "manual":
            r["stage"] = min(data, key=lambda q: abs(q[0] - r["at"]))[1]["stage"]
        shots = [x["ts"] - start for x in r["press"]]
        if shots:
            presses.extend(shots)
        joined.append(
            dict(
                n=i + 1,
                stage=r["stage"],
                time=round(r["at"], 3),
                source=r["source"],
                group=r["group"],
                kind=r["job"]["kind"],
                name=r["job"].get("name") or r["job"].get("item"),
                status=r["status"],
                why=r["reason"],
                first=round(shots[0], 3) if shots else None,
                count=len(shots),
                end=round(r["end"], 3) if r.get("end") else None,
                macro=bool(r.get("macro")),
            )
        )
    effective = [a for a in joined if a["first"] is not None]
    gaps = [
        (b["first"] - a["first"]) * 1000
        for a, b in zip(effective, effective[1:])
        if a["stage"] == b["stage"] and a["stage"]
    ]
    pairs = [
        (a, b)
        for a, b in zip(effective, effective[1:])
        if a["stage"] == b["stage"]
        and a["group"] == b["group"]
        and a["group"] >= 0
        and a["status"] == "confirmed"
        and b["status"] == "confirmed"
    ]
    summary.update(
        counts={
            k: Counter(a["status"] for a in joined if a["kind"] == k)
            for k in sorted(set(a["kind"] for a in joined))
        },
        sources=Counter(a["source"] for a in joined),
        physical_presses=len(presses),
        all_actions=len(joined),
        macro_attached=sum(a["macro"] for a in joined),
        same_round_ms=stats(gaps),
        within_directive_ms=stats([(b["first"] - a["first"]) * 1000 for a, b in pairs]),
        after_confirm_ms=stats([(b["first"] - a["end"]) * 1000 for a, b in pairs]),
        all_press_ms=stats((np.diff(presses) * 1000).tolist()),
        longest=sorted(
            [
                (round((b["first"] - a["first"]), 2), a["stage"], a["kind"], b["kind"])
                for a, b in zip(effective, effective[1:])
                if a["stage"] == b["stage"]
            ],
            reverse=True,
        )[:12],
    )
    with (OUT / "动作流水.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(joined[0]))
        w.writeheader()
        w.writerows(joined)
    save("普通局运行统计.json", summary)
    print(
        {k: v for k, v in summary.items() if k not in ("stages", "counts", "longest")}
    )


if __name__ == "__main__":
    analyze()
    extract()
