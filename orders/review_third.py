"""Audit two local sessions; report evidence only, without interacting with a client."""

from __future__ import annotations
import json
from collections import Counter
from .finish_third import D, OUT, CUT
from .normal_recap import timing
from .session_paths import session_path
from .tray_feedback import TrayEvidence


def rows(d, file):
    with (d / (file + ".jsonl")).open(encoding="utf-8") as f:
        return [json.loads(row) for row in f]


def clock(t):
    return f"{int(t) // 60:02}:{int(t) % 60:02}"


def review(d, cut):
    start = json.loads((d / "game.json").read_text(encoding="utf-8"))["start"] + cut
    entries = rows(d, "events")
    notes = rows(d, "director")
    stamps = {round(m["at"] * 1000): i for i, m in enumerate(notes)}
    stages = {}
    tray = TrayEvidence()
    found = []
    drags = 0
    trigger = None
    errors = Counter()
    for e in entries:
        a = e.get("action") or []
        o = e["obs"]
        stage = o.get("stage")
        ts = int(e["token"])
        if o.get("error"):
            errors[o["error"]] += 1
        if stage:
            r = stages.setdefault(
                stage, dict(video=clock(ts / 1000 - start), observations=0)
            )
            r["observations"] += 1
            for k in ["health", "g", "lv"]:
                if o.get(k) is not None:
                    r.setdefault(k + "_first", o[k])
                    r[k + "_last"] = o[k]
        if isinstance(a, list) and len(a) == 4 and a[0] < 69:
            drags += 1
            trigger = stamps.get(ts)
        change = tray.observe(
            stage, ts, o["gear"], a, visible=not o.get("selling") and not o.get("menu")
        )
        if change:
            found.append(
                dict(
                    stage=stage, video=clock(ts / 1000 - start), index=trigger, **change
                )
            )
    times = timing(entries, notes)
    times["recorded_estimator_ms"] = times.pop("old_estimator_ms")
    times.pop("new_estimator_ms")
    return dict(
        timing=times,
        tray_drags=drags,
        tray_changes=found,
        full_tray_refills=sum(c["status"] == "refilled" for c in found),
        errors=errors,
        population_cues=sum(
            o["obs"].get("population_cue") is not None for o in entries
        ),
        rounds=stages,
    )


def main():
    first = review(session_path("normal03"), 0)
    second = review(D, CUT)
    result = {"normal03": first, "normal04": second}
    # Reviewed transitions with known source positions in the original director logs.
    expected = {52, 60, 136, 145, 170, 173, 208, 264, 274}
    assert {c["index"] for c in first["tray_changes"]} == expected
    expected = {60, 77, 98, 105, 160, 170, 209, 231, 235, 288, 350}
    assert {c["index"] for c in second["tray_changes"]} == expected
    assert second["full_tray_refills"] == 2 and len(second["tray_changes"]) == 11
    assert not any(c["target_verified"] for c in second["tray_changes"])
    for run, r in result.items():
        print(
            run,
            r["timing"]["input_record_gap_ms"],
            r["tray_drags"],
            len(r["tray_changes"]),
            r["full_tray_refills"],
        )
    (OUT / "双局复核.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
