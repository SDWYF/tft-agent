"""Reproduce the normal03 review from local recordings only. No desktop or input."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from collections import Counter
import json
import cv2
import numpy as np
from .recordings import open_recording
from .round_timer import read_seconds, consensus
from .round_memory import Pace
from .tempo import purchase_issue, purchase_window
from . import field_session
from .field_session import gear_tooltip
from .stream_vision import _standard
from .choice_ahead import prepare
from .tempo import schedule
from .session_paths import session_path

D = session_path("normal03")
OUT = Path(__file__).resolve().parents[1] / "outputs/普通匹配第二局"
# Top bar manually read from a time-labelled contact sheet. Calibration used
# 312..338 and 1413 from this game, so this is a within-game check only.
labels = {
    **{t: 374 - t for t in range(356, 372)},
    **{t: 261 - t for t in range(215, 253, 3)},
    **{t: 1309 - t for t in range(1283, 1309, 2)},
    1309: 5,
    1311: 3,
    **{t: 1408 - t for t in range(1380, 1410, 3)},
    1410: 3,
    1416: 27,
    1419: 24,
    1422: 21,
    **{t: 1663 - t for t in range(1636, 1666, 3)},
    1666: 2,
    **{t: 1698 - t for t in range(1669, 1690, 3)},
    1690: None,
    1693: None,
    1696: 2,
}
confirmed_clicks = {52, 60, 136, 145, 170, 173, 208, 264, 274}


def lines(name):
    with (D / (name + ".jsonl")).open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream]


def summary(xs):
    return {
        k: round(float(np.percentile(xs, p)), 2)
        for k, p in (("median", 50), ("p75", 75), ("p95", 95))
    }


def clock_and_tray(notes, start, events):
    cap = open_recording(D / "game.mkv")

    def read(t):
        cap.set(cv2.CAP_PROP_POS_MSEC, 1000 * t)
        ok, f = cap.read()
        if not ok:
            raise RuntimeError(f"缺帧 {t}")
        return f

    checks = []
    tray = []
    # Visible population fractions vs. battle scenes, omitting obscured transitions.
    pos = {
        t
        for t in labels
        if 221 <= t <= 251
        or 1283 <= t <= 1303
        or 1383 <= t <= 1404
        or 1636 <= t <= 1657
    }
    pos -= {227, 248}  # the two new fraction templates
    neg = {
        t for t in labels if 356 <= t <= 371 or 1416 <= t <= 1422 or 1666 <= t <= 1687
    }
    samples = []
    times = np.array([int(e["token"]) / 1000 - start for e in events])
    try:
        for t, y in sorted(labels.items()):
            f = read(t)
            native = read_seconds(f)
            resized = cv2.resize(f, (2048, 1152), interpolation=cv2.INTER_AREA)
            reviewer = read_seconds(resized)
            if t in pos | neg:
                o = events[int(np.argmin(abs(times - t)))]["obs"]
                cue = _standard().preparation_evidence(resized, o.get("lv"))
                samples.append(
                    dict(
                        t=t,
                        expected=t in pos,
                        lv=o.get("lv"),
                        prior=o["phase"],
                        population=cue,
                    )
                )
            checks.append(
                dict(
                    t=t,
                    truth=y,
                    native=native,
                    reviewer=reviewer,
                    combined=consensus(native, reviewer),
                )
            )
        for i, m in enumerate(notes):
            a = m.get("action")
            if not isinstance(a, list) or len(a) != 4 or not 0 <= a[0] < 69:
                continue
            t = m["at"] - start + 0.300
            f = read(t)
            src = gear_tooltip(f, a[1])
            reviewer = gear_tooltip(
                cv2.resize(f, (2048, 1152), interpolation=cv2.INTER_AREA), a[1]
            )
            tray.append(
                dict(
                    index=i,
                    t=round(t, 3),
                    source=src,
                    reviewer=reviewer,
                    followed_by_target_click_and_tray_decrease=i in confirmed_clicks,
                )
            )
    finally:
        cap.release()
    evidence = dict(
        positive=len(pos),
        negative=len(neg),
        hits=sum(z["expected"] and z["population"] is not None for z in samples),
        prior_unknown_hits=sum(
            z["prior"] == "unknown" and z["expected"] and z["population"] is not None
            for z in samples
        ),
        false_positives=[
            z["t"] for z in samples if not z["expected"] and z["population"] is not None
        ],
        last_round=[
            z["t"] for z in samples if z["t"] >= 1636 and z["population"] is not None
        ],
        samples=samples,
    )
    return (
        evidence,
        dict(
            known=sum(z["truth"] is not None for z in checks),
            empty=sum(z["truth"] is None for z in checks),
            **{
                k: dict(
                    correct=sum(
                        z["truth"] is not None and z[k] == z["truth"] for z in checks
                    ),
                    errors=[
                        z["t"]
                        for z in checks
                        if z[k] is not None and z["truth"] != z[k]
                    ],
                    abstain=[
                        z["t"]
                        for z in checks
                        if z["truth"] is not None and z[k] is None
                    ],
                )
                for k in ("native", "reviewer", "combined")
            },
            samples=checks,
        ),
        dict(
            count=len(tray),
            source_visible=sum(z["reviewer"] for z in tray),
            positive_controls=sum(
                z["followed_by_target_click_and_tray_decrease"] for z in tray
            ),
            overlap=[
                z["index"]
                for z in tray
                if z["reviewer"] and z["followed_by_target_click_and_tray_decrease"]
            ],
            samples=tray,
        ),
    )


def state(o):
    return dict(
        shop=o.get("shop") or [],
        stage=o.get("stage"),
        level=o.get("lv"),
        gold=o.get("g"),
        phase=o.get("phase"),
        mode="normal",
    )


def stale_cases(events, notes, start):
    cases = []
    for i, slot in [(143, 4), (215, 1)]:
        before = notes[i - 1]
        after = notes[i]
        s = state(before["feedback"])
        j = dict(kind="buy", slot=slot, name=s["shop"][slot - 1])
        j["window"] = purchase_window(s, j)
        observed = [
            (int(e["token"]) / 1000, state(e["obs"]))
            for e in events
            if before["at"] < int(e["token"]) / 1000 <= after["at"] + 0.002
            and len(e["obs"]["shop"]) == 5
        ]
        first = next(
            (t, c)
            for t, c in observed
            if c["stage"]
            and c["stage"] != s["stage"]
            and c["shop"][slot - 1] not in ("-", "?")
        )
        spent = next(
            (t, c)
            for t, c in observed
            if t > first[0]
            and c["shop"][slot - 1] == "-"
            and c["gold"] is not None
            and c["gold"] < first[1]["gold"]
        )
        cases.append(
            dict(
                previous=s["stage"],
                stage=first[1]["stage"],
                slot=slot,
                target=j["name"],
                observed=first[1]["shop"][slot - 1],
                ms_before_change=round(1000 * (spent[0] - first[0])),
                first_new_shop=round(first[0] - start, 3),
                first_purchase_evidence=round(spent[0] - start, 3),
                before_gold=first[1]["gold"],
                after_gold=spent[1]["gold"],
                reason=purchase_issue(first[1], j),
            )
        )
    return cases


def timing(events, notes):
    pace = Pace()
    stage = None
    previous = []
    corrected = []
    phases = Counter()
    for e in events:
        o = e["obs"]
        phases[o["phase"]] += 1
        k = o.get("stage")
        x = pace.observe(
            int(e["token"]),
            same_scene=bool(k and k == stage),
            has_action=bool(e.get("action")),
        )
        if k:
            stage = k
        if e.get("action"):
            previous.append(o["step_ms"])
            corrected.append(x)
    actions = [m["at"] * 1000 for m in notes if m.get("action")]
    return dict(
        observations=len(events),
        phase_counts=phases,
        actions=len(actions),
        observation_gap_ms=summary(np.diff([int(e["token"]) for e in events])),
        input_record_gap_ms=summary(np.diff(actions)),
        old_estimator_ms=summary(previous),
        new_estimator_ms=summary(corrected),
        read_ms=summary([e["obs"]["timings"]["vision_ms"] for e in events]),
        local_ms=summary(
            [
                e["obs"]["timings"]["local_ms"]
                for e in events
                if "local_ms" in e["obs"]["timings"]
            ]
        ),
    )


def last_fight(events, start):
    """Feed actual recorded frames through the review path. Seed only the known roster and action pace."""
    output = []
    cap = open_recording(D / "game.mkv")
    try:
        with (
            TemporaryDirectory(dir=D, prefix="offline5_2_") as wd,
            patch.object(field_session, "D", Path(wd)),
        ):
            reader = field_session.Reviewer()
            try:
                for t in (
                    1636,
                    1636.25,
                    1636.50,
                    1636.75,
                    1637,
                    1675,
                    1675.25,
                    1675.50,
                ):
                    cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
                    ok, f = cap.read()
                    if not ok:
                        raise RuntimeError(t)
                    e = min(
                        events, key=lambda e: abs(int(e["token"]) / 1000 - start - t)
                    )
                    req = dict(
                        token=str(round(t * 1000)),
                        observed_ms=t * 1000,
                        width=0,
                        native_seconds=read_seconds(f),
                        set=dict(roster=e["roster"], step_ms=5933),
                    )
                    reader.read(
                        cv2.resize(f, (2048, 1152), interpolation=cv2.INTER_AREA), req
                    )
                    agenda = json.loads(
                        (Path(wd) / "agenda.json").read_text(encoding="utf-8")
                    )
                    record = json.loads(
                        (Path(wd) / "events.jsonl")
                        .read_text(encoding="utf-8")
                        .splitlines()[-1]
                    )
                    o = record["obs"]
                    output.append(
                        dict(
                            t=t,
                            **{
                                k: o.get(k)
                                for k in (
                                    "phase",
                                    "stage",
                                    "g",
                                    "health",
                                    "lv",
                                    "population_cue",
                                    "seconds_left",
                                    "error",
                                    "hold",
                                )
                            },
                            queue=agenda["queue"],
                        )
                    )
            finally:
                reader.close()
    finally:
        cap.release()
    return output


def main():
    cv2.setNumThreads(2)
    start = json.loads((D / "game.json").read_text(encoding="utf-8"))["start"]
    events = lines("events")
    notes = lines("director")
    result = dict(timing=timing(events, notes), stale=stale_cases(events, notes, start))
    result["pipeline"] = last_fight(events, start)
    result["population"], result["timer"], result["gear"] = clock_and_tray(
        notes, start, events
    )
    last = min(events, key=lambda e: abs(int(e["token"]) / 1000 - start - 1636))
    o = last["obs"]
    # Isolate gear scheduling, holding the phase and the remaining time fixed.
    s = dict(
        state(o),
        phase="prepare",
        health=o["health"],
        roster=last["roster"],
        items=o["gear"],
        clock_required=True,
        equip_steps=3,
        step_ms=5933,
        seconds_left=25,
    )
    result["scenario"] = dict(
        t=1636,
        assumed_budget_s=25,
        gear=schedule(s, prepare(s)["jobs"], step_ms=s["step_ms"]),
    )
    (OUT / "本局回放验证.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    for k in ("timer", "gear", "population"):
        result[k].pop("samples")
    pipeline = result.pop("pipeline")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if (
        any(z["reason"] != "回合已变或未知" for z in result["stale"])
        or result["timer"]["reviewer"]["errors"]
        or result["timer"]["combined"]["errors"]
        or result["population"]["false_positives"]
        or any(z["error"] or (z["t"] >= 1675 and z["queue"]) for z in pipeline)
        or not any(
            z["queue"] and z["queue"][0].get("target") == "艾克" and z["t"] < 1638
            for z in pipeline
        )
        or result["gear"]["overlap"]
    ):
        raise RuntimeError("检查回放差异")


if __name__ == "__main__":
    main()
