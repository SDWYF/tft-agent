"""Offline tactical timing study with a very small supported-action Q table.

Unit of observation is a chain of drags to one goal, not a match. Unobserved
alternatives are not assigned fictitious wins. No game interaction.
"""

import json
import math
import statistics as st
from pathlib import Path
from collections import defaultdict

ROOT = Path(__file__).resolve().parents[1]


def drag(x):
    a = x.get("action") or []
    return len(a) == 4 and type(a[0]) is int and a[0] < 65 and a[3] > 0


def next_action(n, old):
    a = n.get("action") or []
    if len(a) != 4 or type(a[0]) != int or a[2:] != [0, 0]:
        return False
    return math.dist(a[:2], old["action"][2:]) <= 72


def transitions(rows):
    output = []
    fails = 0
    for i in range(1, len(rows) - 1):
        u, x, y = rows[i - 1 : i + 2]
        if not drag(x):
            continue
        if not (
            drag(u)
            and math.dist(x["action"][2:], u["action"][2:]) <= 72
            and abs(u["action"][1] - x["action"][1]) <= 20
        ):
            fails = 0
        confirm = next_action(y, x) and y["wall"] - x["wall"] < 12
        tm = (y if confirm else x)["wall"] - u["wall"]
        before = x["obs"]["items"]
        after = y["obs"]["items"]
        if (
            not before
            or not after
            or len(before) != len(u["obs"]["items"])
            or x["obs"]["stage"] != y["obs"]["stage"]
            or tm > 17
        ):
            continue
        ok = int(confirm and len(before) - len(after) == 1)
        output.append(
            dict(
                phase=x["obs"]["stage"],
                id=i,
                retries=min(2, fails),
                cost=round(tm, 3),
                clicked=confirm,
                change=ok,
            )
        )
        fails = 0 if ok else fails + 1
    return output


def learn(data, penalty=0.022, discount=0.94):
    # Backward fitted Q over remaining seconds. Defer has value zero by design.
    # Sparse states abstain. No cross-session online exploration.
    bins = defaultdict(list)
    for r in data:
        bins[r["retries"]].append(r)
    q = {}
    for left in range(31):
        for k in range(3):
            if len(bins[k]) < 3 or left < 5:
                q[left, k] = None
                continue
            vals = []
            for row in bins[k]:
                after = left - math.ceil(row["cost"])
                future = max(0, q.get((after, min(k + 1, 2))) or 0)
                success = row["change"] if after >= 0 else 0
                value = (
                    success - penalty * row["cost"] + discount * (1 - success) * future
                )
                vals.append(value)
            q[left, k] = round(st.mean(vals), 4)
    return q


def analyze():
    p = ROOT / "work/trials/normal01/events.jsonl"
    rows = [json.loads(t) for t in p.read_text(encoding="utf8").splitlines()]
    scope = rows[21:312]
    trans = transitions(rows)
    train = [t for t in trans if int(t["phase"].split("-")[0]) <= 3]
    valid = [t for t in trans if int(t["phase"].split("-")[0]) > 3]
    delay = [y["wall"] - x["wall"] for x, y in zip(scope, scope[1:])]

    def quant(seq):
        return [
            round(st.median(seq), 3),
            round(sorted(seq)[math.ceil(0.9 * len(seq)) - 1], 3),
        ]

    report = dict(
        log_entries=len(rows),
        scope=[21, 311],
        scope_count=len(scope),
        rpc_actions=sum(1 for x in scope if x["action"]),
        phase_unknown=sum(x["obs"]["phase"] == "unknown" for x in scope),
        processing_ms_p50_p90=quant([x["ms"] for x in scope]),
        observation_gap_s_p50_p90=quant(delay),
        gear_drags=sum(map(drag, scope)),
        last_four_s=round(rows[307]["wall"] - rows[303]["wall"], 2),
        traces=trans,
        training=len(train),
        later=len(valid),
        proxy_change=[sum(t["change"] for t in a) for a in (train, valid)],
        cost_study={},
    )
    for rate in [0.012, 0.022, 0.04]:
        q = learn(train, rate)
        report["cost_study"][rate] = {
            str(t): [q[t, i] for i in range(3)] for t in (5, 10, 15, 20, 25, 30)
        }
    dst = ROOT / "outputs/首局普通匹配/响应与离线学习.json"
    dst.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print({k: v for k, v in report.items() if k not in ("traces", "cost_study")})
    print(report["cost_study"][0.022])


if __name__ == "__main__":
    analyze()
