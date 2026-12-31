"""Replay one closed game. No control device or foreground capture."""

from collections import Counter
from unittest.mock import Mock
import json
import cv2
import numpy as np

from .session_paths import session_path
from .standard_port import match_receipt, StandardPort
from .board_vision import detect, layout
from .game_gear import inventory
from .tactic_jobs import gear

D = session_path("normal07")
OUT = D.parents[2] / "outputs" / "普通匹配第六局"


def read(fn):
    return map(json.loads, (D / (fn + ".jsonl")).open(encoding="utf8"))


def load(fn):
    return json.loads((D / fn).read_text(encoding="utf-8"))


def actions():
    raw = load("game.json")
    assert raw["closed"] and load("one_game.json")["closed"]
    start = (
        raw["start"]
        + json.loads((OUT / "音画核验.json").read_text(encoding="utf-8"))[
            "queue_trim_s"
        ]
    )
    act = []
    manual = []
    for r in read("device"):
        if r["event"] == "accepted":
            act.append(
                r | {"k": r["job"]["kind"], "t": round(r["at"] - start, 3), "press": []}
            )
        elif r["event"] == "press" and isinstance(r.get("ticket"), str):
            manual.append(r["kind"])
        elif act and r.get("ticket") == act[-1]["ticket"]:
            if r["event"] == "press":
                act[-1]["press"].append(r["at"])
            elif r["event"] in ("confirmed", "sent", "unresolved", "failed"):
                act[-1].update(
                    outcome=r["event"], reason=r.get("why"), latency=r.get("elapsed")
                )
    for i, r in enumerate(act):
        assert r["press"] and r["outcome"]
        follow = act[i - 1]["job"].get("follow_gear") if i else None
        linked = (
            follow
            and all(
                r["job"].get(k) == follow[k] for k in ("kind", "pos", "item", "result")
            )
            and r["directive_id"] == act[i - 1]["directive_id"]
        )
        r["local"] = bool(not r["source"].startswith("directive") or linked)
        r["delay"] = r.get("seconds_since_directive")
        r["first"] = round(r["press"][0] - start, 3)
    return act, manual


def stats(a):
    if not a:
        return {}
    return dict(
        n=len(a),
        **{
            k: round(float(np.percentile(a, q)), 3)
            for k, q in [("p50", 50), ("p90", 90), ("max", 100)]
        },
        over5=sum(x > 5 for x in a),
    )


def metrics(act, manual):
    def summary(rows):
        return dict(
            count=len(rows),
            kind=Counter(r["k"] for r in rows),
            outcomes=Counter(r["reason"] for r in rows),
        )

    prep = [
        r
        for r in act
        if r["phase"] == "prepare"
        and r["k"] in ("buy", "sell", "level", "roll", "move", "equip")
    ]
    pairs = [(a, b) for a, b in zip(prep, prep[1:]) if a["stage"] == b["stage"]]

    def gaps(q):
        return stats([b["first"] - a["first"] for a, b in q])

    local = [r for r in act if r["local"]]
    slow = [r for r in local if (r["delay"] or 0) >= 10]
    chains = []
    for r in slow:
        if (
            not chains
            or chains[-1][-1]["ticket"] + 1 != r["ticket"]
            or r["first"] - chains[-1][-1]["first"] > 2
            or r["directive_id"] != chains[-1][-1]["directive_id"]
        ):
            chains.append([])
        chains[-1].append(r)
    return dict(
        all=summary(act),
        manual_presses=Counter(manual),
        local=summary(local),
        after10=summary(slow),
        prepare=gaps(pairs),
        same_directive=gaps(
            [(a, b) for a, b in pairs if a["directive_id"] == b["directive_id"]]
        ),
        new_directive=gaps(
            [(a, b) for a, b in pairs if a["directive_id"] != b["directive_id"]]
        ),
        fresh_ms={
            k: v
            for k, v in stats([r["obs_to_submit_ms"] for r in act]).items()
            if k != "over5"
        },
        stall=[
            (a["stage"], a["ticket"], b["ticket"], round(b["first"] - a["first"], 3))
            for a, b in pairs
            if b["first"] - a["first"] > 5
        ],
        chains=[
            dict(
                stage=c[0]["stage"],
                first=c[0]["ticket"],
                last=c[-1]["ticket"],
                since=c[0]["delay"],
                span=round(c[-1]["first"] - c[0]["first"], 3),
                **summary(c),
            )
            for c in chains
            if len(c) >= 3
        ],
        steps=[
            {
                k: r[k]
                for k in (
                    "ticket",
                    "stage",
                    "phase",
                    "gold",
                    "first",
                    "source",
                    "k",
                    "local",
                    "delay",
                    "latency",
                    "reason",
                    "job",
                )
            }
            for r in act
        ],
    )


# Reconstruct the pre-drag ledger at each transfer, keeping original orders intact.
BEFORE = {
    24: ["女神之泪"],
    34: ["无用大棒"],
    61: ["朔极之矛"],
    62: ["朔极之矛", "反曲之弓"],
    79: ["朔极之矛", "纳什之牙"],
    87: ["纳什之牙"],
    119: ["纳什之牙", "朔极之矛"],
    120: ["纳什之牙", "朔极之矛", "反曲之弓"],
    127: ["巨人腰带"],
    152: ["负极斗篷"],
    160: ["拳套"],
}


def replay(act):
    movie = next(OUT.glob("*.mp4"))
    capture = cv2.VideoCapture(str(movie))

    def frame(t):
        capture.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, f = capture.read()
        assert ok
        return cv2.resize(f, (2048, 1152), interpolation=cv2.INTER_CUBIC)

    rows = []
    for r in act:
        if r["k"] != "equip":
            continue
        j = r["job"]
        p = j["pos"]
        t = r["t"]
        ticket = r["ticket"]
        start = frame(t - 0.066)
        a = dict(
            stage=r["stage"],
            roster={p: dict(gear=BEFORE.get(ticket, []))},
            items=inventory(start),
        )
        delta = 1.47 if ticket == 79 else 0.695
        hits = []
        for offset in (delta, delta + 2 / 30):
            f = frame(t + offset)
            loc = detect(layout(f))[0]
            b = dict(stage=a["stage"], loc=loc, items=inventory(f))
            missing = list((Counter(a["items"]) - Counter(b["items"])).elements())
            actual = missing[0] if len(missing) == 1 else j["item"]
            raw = match_receipt(a, b, j, f)
            corr = (
                match_receipt(a, b, dict(j, item=actual), f)
                if actual != j["item"] and not j.get("result")
                else raw
            )
            hits.append((actual, raw and raw[0], corr and corr[0]))
        rows.append(
            dict(
                ticket=ticket,
                at=t,
                before=a["items"],
                after=b["items"],
                original=j["item"],
                live=r["reason"],
                observed=hits[0][0],
                same_order=all(q[1] for q in hits) and hits[0] == hits[1],
                observed_order=all(q[2] for q in hits) and hits[0] == hits[1],
            )
        )
    # Two reconstructions. The first rolls back the merge using the old bench,
    # shop and stage clock, without feeding the future upgrade to the planner.
    cases = []
    for moment, merged in [(1717, False), (1735, True)]:
        f = frame(moment)
        loc = detect(layout(f))[0]
        s = load("pilot.json")
        if not merged:
            s["roster"]["r4c3"]["stars"] = 1
            s["roster"]["b4"] = dict(name="金克丝", stars=1, gear=[])
            s["roster"]["b1"] = dict(name="拉克丝", stars=1, gear=[])

        def fields(z):
            return {k for k in z if k.startswith("r")}

        s.update(
            items=inventory(f),
            phase="prepare",
            loc=loc,
            mode="normal",
            set="S19",
            normal_coordination=True,
            level=8,
            own_board=True,
            health=9,
            gold=0 if merged else 6,
            field_verified=fields(loc) == fields(s["roster"]),
            roster_verified=set(loc) == set(s["roster"]),
            stage="5-5",
            seconds_left=3 if merged else 20,
            pts=1,
            shop=["布隆", "奎桑提", "俄洛伊", "-", "洛克"]
            if merged
            else ["盖伦", "妮蔻", "悠米", "布隆", "希瓦娜"],
        )
        view = gear(s)
        port = StandardPort(Mock())
        try:
            # Re-enable equipment for the post-merge counterfactual.
            port.enabled = {
                "equip",
                "want",
                "last_fight",
                "level",
                "roll",
                "loot",
                "sell",
            }
            port.wanted = ["格温", "金克丝"]
            port.stable = 3
            proposal = port.select(s, view)[0]
            from .standard_port import pressure_search

            cases.append(
                dict(
                    t=moment,
                    stars=s["roster"]["r4c3"]["stars"],
                    field_verified=s["field_verified"],
                    gear=s["items"],
                    roll_affordable=pressure_search(s, port.wanted, 0),
                    proposal=proposal and proposal[0],
                )
            )
        finally:
            port.close()
    capture.release()
    return dict(
        samples=rows,
        original_orders=sum(v["same_order"] for v in rows),
        observed_transfers=sum(v["observed_order"] for v in rows),
        reconstructed=cases,
    )


def main():
    act, manual = actions()
    report = metrics(act, manual)
    report["equipment"] = replay(act)
    (OUT / "操作与回放核验.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    report.pop("steps")
    report["equipment"]["samples"] = [
        r for r in report["equipment"]["samples"] if not r["same_order"]
    ]
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
