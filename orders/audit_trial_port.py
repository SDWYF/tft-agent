"""Offline reduction of one real single-player trial. Never reads the live window."""

import json
import csv
from collections import Counter
from pathlib import Path
import numpy as np
from .session_paths import session_path

D = session_path("port01")
OUT = Path(__file__).resolve().parents[1] / "outputs" / "训练营实机端口"
FINAL = ("E3", "E4", "E5", "E6")


def read(name):
    return json.loads((D / name).read_text(encoding="utf-8"))


def lines(name):
    return [
        json.loads(x)
        for x in (D / name).read_text(encoding="utf-8").splitlines()
        if x.strip()
    ]


def stats(arr):
    if not arr:
        return dict(n=0)
    return dict(
        n=len(arr),
        **dict(
            zip(
                ["min", "p50", "p75", "p95", "max"],
                np.round(np.percentile(arr, [0, 50, 75, 95, 100]), 2).tolist(),
            )
        ),
    )


def kind(j):
    if j["kind"] == "equip":
        return "拆卸" if j.get("strip") else "穿戴"
    if j["kind"] == "move":
        return "上场" if j["src"].startswith("b") else "下场"
    return {"buy": "购买", "sell": "卖出"}[j["kind"]]


def reduce():
    device = lines("device.jsonl")
    origin = read("test.json")["start"]
    batches = []
    ops = []
    for k in dict.fromkeys(x["batch"] for x in device):
        dev = [r for r in device if r["batch"] == k]
        frames = lines(k + ".jsonl")
        events = [e for r in frames for e in r["events"]]
        accepted = [e for e in events if e["status"] == "accepted"]
        sent = {e["revision"]: e for e in events if e["status"] == "sent"}
        confirmed = {e["revision"]: e for e in events if e["status"] == "confirmed"}
        head = [r["job"] for r in dev if r["event"] == "begin"]
        press = [
            r
            for r in dev
            if r["event"] == "press" and r["op"] in ("pick", "buy", "equip")
        ]
        assert len(press) == len(head) == len(accepted), k
        last = next((r for r in dev if r["event"] == "finish"), {})
        request = next((r for r in dev if r["event"] == "request"), {})
        seq = []
        for j, p, a in zip(head, press, accepted, strict=True):
            n = a["revision"]
            started = p["at"]
            sent_at = sent.get(n, {}).get("at_ms", -1)
            receipt = confirmed.get(n, {})
            finish = receipt.get("at_ms")
            ready = [
                r["preview"]
                for r in frames
                if r.get("preview", {}).get("follow")
                and a["at_ms"] <= r["preview"]["ready_ms"] <= sent_at
                and r["preview"]["first"]["kind"] == a["kind"]
            ]
            op = dict(
                batch=k,
                index=j["batch_step"] + 1,
                action=kind(j),
                unit=j["name"],
                item=(j.get("use") or [None])[0],
                src=j.get("src") or j.get("slot"),
                dst=j.get("dst") or j.get("pos"),
                at_s=round(started - origin, 5),
                gap_ms=round((started - press[len(seq) - 1]["at"]) * 1000, 2)
                if seq
                else None,
                confirmed=bool(receipt),
                evidence=receipt.get("scope"),
                to_confirm_ms=round(finish - started * 1000, 2) if finish else None,
                overlap=bool(ready),
                follow=len(ready[0]["follow"]) if ready else 0,
            )
            seq.append(op)
        ops.extend(seq)
        batches.append(
            dict(
                id=k,
                total=len(head),
                n_confirmed=len(confirmed),
                outcome=last.get("outcome", "interrupted"),
                first_s=seq[0]["at_s"],
                from_request_ms=round(
                    (press[0]["at"] - request["ts"] + request["wall"] - request["sent"])
                    * 1000,
                    2,
                )
                if request.get("sent")
                else None,
                duration_to_last_confirmation_ms=round(
                    max((e["at_ms"] for e in confirmed.values()), default=0)
                    - press[0]["at"] * 1000,
                    2,
                )
                if last.get("outcome") == "done"
                else None,
                frames=len(frames),
                frames_busy=sum(r["busy"] for r in frames),
                overlap=sum(x["overlap"] for x in seq),
                reuse=last.get("reused"),
                failure=last.get("err") or last.get("reason"),
                holds=[r["duration_ms"] for r in dev if r["event"] == "up"],
            )
        )
    return ops, batches


def summary(ops, batches, ids):
    s = [o for o in ops if o["batch"] in ids]
    bs = [b for b in batches if b["id"] in ids]
    pairs = [(x, y) for x, y in zip(s, s[1:]) if x["batch"] == y["batch"]]
    return dict(
        actions=len(s),
        attempted_by_kind=Counter(x["action"] for x in s),
        confirmed_by_kind=Counter(x["action"] for x in s if x["confirmed"]),
        confirmed=sum(o["confirmed"] for o in s),
        batches=len(bs),
        completed_batches=sum(b["outcome"] == "done" for b in bs),
        gap_ms=stats([y["gap_ms"] for x, y in pairs]),
        all_gaps_ms=stats([1000 * (y["at_s"] - x["at_s"]) for x, y in zip(s, s[1:])]),
        between_batches_ms=stats(
            [
                1000 * (y["at_s"] - x["at_s"])
                for x, y in zip(s, s[1:])
                if x["batch"] != y["batch"]
            ]
        ),
        no_gear_pairs_ms=stats(
            [y["gap_ms"] for x, y in pairs if not x["item"] and not y["item"]]
        ),
        by_previous_action_ms={
            key: stats([y["gap_ms"] for x, y in pairs if x["action"] == key])
            for key in sorted({x["action"] for x in s})
        },
        to_confirm_ms={
            key: stats(
                [x["to_confirm_ms"] for x in s if x["action"] == key and x["confirmed"]]
            )
            for key in sorted({x["action"] for x in s})
        },
        request_to_first_ms=stats(
            [b["from_request_ms"] for b in bs if b.get("from_request_ms") is not None]
        ),
        observed_frames=sum(b["frames"] for b in bs),
        frames_busy=sum(b["frames_busy"] for b in bs),
        preview_while_sending=sum(x["overlap"] for x, y in pairs),
        reuse=sum(b["reuse"] or 0 for b in bs),
        span_first_to_last_confirm_s=round(
            bs[-1]["first_s"]
            - bs[0]["first_s"]
            + bs[-1]["duration_to_last_confirmation_ms"] / 1000,
            3,
        ),
        hold_ms=stats([t for b in bs for t in b["holds"]]),
    )


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    ops, bs = reduce()
    data = dict(
        source="port01",
        unit="一次操作从首次实际按下计，包括后续被中止的尝试。只统计通过新执行端口的标准动作。",
        full=summary(ops, bs, [b["id"] for b in bs]),
        final=summary(ops, bs, FINAL),
        batches=bs,
    )
    (OUT / "实机统计.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    with (OUT / "逐步回执.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(ops[0]))
        w.writeheader()
        w.writerows(ops)
    for key in ("full", "final"):
        a = data[key]
        print(
            key,
            {
                k: v
                for k, v in a.items()
                if k not in ("by_previous_action_ms", "to_confirm_ms")
            },
        )
    print(
        {
            k: (v["n"], v.get("p50"))
            for k, v in data["final"]["by_previous_action_ms"].items()
        }
    )
    print(
        [
            (b["id"], b["duration_to_last_confirmation_ms"], b["overlap"], b["reuse"])
            for b in bs[-4:]
        ]
    )


if __name__ == "__main__":
    main()
