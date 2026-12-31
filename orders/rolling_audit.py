"""Join independent frame receipts and real device starts for trial port03."""

from pathlib import Path
import csv
from collections import Counter
import json
import numpy as np
from .session_paths import session_path

D = session_path("port03")
OUT = Path(__file__).resolve().parents[1] / "outputs" / "训练营滚动调度"


def read_json(name):
    return json.loads((D / name).read_text(encoding="utf-8"))


def records(name):
    return [json.loads(t) for t in (D / name).read_text(encoding="utf-8").splitlines()]


def stats(xs):
    return (
        dict(
            n=len(xs),
            **dict(
                zip(
                    ("min", "p50", "p95", "max"),
                    np.round(np.percentile(xs, [0, 50, 95, 100]), 3).tolist(),
                )
            ),
        )
        if xs
        else {"n": 0}
    )


def action(j):
    if j["kind"] == "move":
        if j["src"].startswith("b"):
            return "上场"
        if j["dst"].startswith("b"):
            return "下场"
        return "换位"
    if j["kind"] == "equip":
        return "拆卸" if j.get("strip") else "穿戴"
    return {"buy": "买入", "sell": "卖出"}[j["kind"]]


def analyze():
    all_devices = records("device.jsonl")
    origin = read_json("test.json")["start"]
    sessions = []
    moves = []
    joins = []
    for bid in dict.fromkeys(x["batch"] for x in all_devices):
        dev = [r for r in all_devices if r["batch"] == bid]
        req = dev[0]
        assert req["event"] == "request"
        frames = records(bid + ".jsonl")
        press = [
            x
            for x in dev
            if x.get("op") in ("pick", "buy", "equip") and x["event"] == "press"
        ]
        accepted = [
            (r, x) for r in frames for x in r["events"] if x["status"] == "accepted"
        ]
        confirmed = {
            x["revision"]: (r, x)
            for r in frames
            for x in r["events"]
            if x["status"] == "confirmed"
        }
        assert all(not x["simulated"] for _, x in accepted)
        assert len(press) == len(accepted) == len(confirmed) == dev[-1]["count"]
        ok = {x["step"]: x for x in dev if x["event"] == "begin"}
        rolling = bool(req.get("rolling"))
        handoffs = []
        session = []
        for i, ((r, evt), p) in enumerate(zip(accepted, press)):
            j = r["head"]
            assert j["batch_step"] == i
            if i in ok:
                assert j == ok[i]["job"]
            else:
                assert bid == "Roll1" and i in (1, 7)
            assert evt["kind"] == j["kind"]
            expected = "pick" if j["kind"] in ("move", "sell") else j["kind"]
            assert p["op"] == expected
            row, ev = confirmed[evt["revision"]]
            assert ev["kind"] == j["kind"] and ev["name"] == j["name"]
            t = p["at"]
            gap = round((t - press[i - 1]["at"]) * 1000, 3) if i else None
            start = evt["at_ms"] / 1000
            end = ev["at_ms"] / 1000
            one = dict(
                batch=bid,
                step=i + 1,
                action=action(j),
                unit=j["name"],
                src=j.get("src") or j.get("slot"),
                dst=j.get("pos") or j.get("dst"),
                item=(j.get("use") or [None])[0],
                input_s=round(t - origin, 5),
                gap_ms=gap,
                elapsed_ms=round((end - t) * 1000, 2),
                confirmation=ev["scope"],
                revision=ev["revision"],
                accepted_frame=r["frame"],
                confirmed_frame=row["frame"],
                device_begin=i in ok,
            )
            if i and i % 6 == 0:
                prior = confirmed[accepted[i - 1][1]["revision"]]
                receipt = prior[1]["at_ms"] / 1000
                choices = [
                    x
                    for x in dev
                    if x["event"] == "prepared"
                    and x["after"] == i
                    and x["steps"]
                    and x["ts"] <= start + 0.002
                ]
                if rolling:
                    assert choices, (bid, i)
                last = choices[-1] if choices else None
                link = dict(
                    batch=bid,
                    boundary=f"{i}→{i + 1}",
                    dynamic=rolling,
                    from_action=session[-1]["action"],
                    to_action=one["action"],
                    gap_ms=gap,
                    receipt_to_accept_ms=round(1000 * (start - receipt), 3),
                    receipt_to_press_ms=round(1000 * (t - receipt), 3),
                    same_frame=prior[0]["frame"] == r["frame"],
                    original_lead_ms=round((receipt - choices[0]["ready"]) * 1000, 2)
                    if last
                    else None,
                    lead_ms=round((receipt - last["ready"]) * 1000, 2)
                    if last
                    else None,
                    plan_ms=round((last["ready"] - last["start"]) * 1000, 2)
                    if last
                    else None,
                    revision=last.get("revision", 0) if last else None,
                    replaced=bool(last and last.get("replacement")),
                    prepared_after=last.get("confirmed") if last else None,
                )
                if rolling:
                    assert choices[0]["start"] > press[i - 6]["at"]
                    assert link["lead_ms"] > 0
                handoffs.append(link)
            session.append(one)
        joins.extend(handoffs)
        moves.extend(session)
        sessions.append(
            dict(
                id=bid,
                rolling=rolling,
                initial_steps=len(req["steps"]),
                n=len(session),
                actions=Counter(r["action"] for r in session),
                start_s=session[0]["input_s"],
                end_s=round(end - origin, 3),
                seconds=round(end - press[0]["at"], 3),
                intervals_ms=stats([r["gap_ms"] for r in session[1:]]),
                frames=len(frames),
                busy_frames=sum(r["busy"] for r in frames),
                proposals=[
                    r for r in dev if r["event"] in ("prepared", "revision_requested")
                ],
                reused=dev[-1]["reused"],
                outcome=dev[-1]["outcome"],
            )
        )
    dynamic = [s["id"] for s in sessions if s["rolling"]]
    rolling = [j for j in joins if j["dynamic"]]
    facts = dict(
        run="port03",
        all_steps=len(moves),
        all_actions=Counter(x["action"] for x in moves),
        dynamic_requests=dynamic,
        dynamic_steps=sum(r["batch"] in dynamic for r in moves),
        dynamic_actions=Counter(x["action"] for x in moves if x["batch"] in dynamic),
        gap_ms=stats([x["gap_ms"] for x in rolling]),
        next_input_after_receipt_ms=stats([x["receipt_to_press_ms"] for x in rolling]),
        final_plan_lead_ms=stats([x["lead_ms"] for x in rolling]),
        compute_ms=stats([x["plan_ms"] for x in rolling]),
        same_frame_count=sum(x["same_frame"] for x in rolling),
        new_targets=sum(x["replaced"] for x in rolling),
        original_intervals_ms=stats(
            [
                x["gap_ms"]
                for x in moves
                if x["batch"] in dynamic and x["gap_ms"] is not None
            ]
        ),
        before_after_bench_ms=stats(
            [
                x["gap_ms"]
                for x, y in zip(moves[1:], moves)
                if x["batch"] == y["batch"]
                and x["batch"] in dynamic
                and not x["item"]
                and not y["item"]
            ]
        ),
        preflight=read_json("refusals.json"),
        groups=sessions,
        handoffs=joins,
    )
    return facts, moves


def main():
    facts, moves = analyze()
    OUT.mkdir(exist_ok=True, parents=True)
    for title, rows in [("逐次操作", moves), ("跨批交接", facts["handoffs"])]:
        with (OUT / (title + ".csv")).open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    (OUT / "滚动实机统计.json").write_text(
        json.dumps(facts, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        {k: v for k, v in facts.items() if k not in ("groups", "handoffs", "preflight")}
    )
    for g in facts["groups"]:
        print(g["id"], g["n"], g["seconds"], g["intervals_ms"].get("p50"), g["actions"])


if __name__ == "__main__":
    main()
