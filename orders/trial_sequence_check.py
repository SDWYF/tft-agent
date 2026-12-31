"""Re-feed the last confirmed observations of three trial batches. No OS input.

This checks continuity, not how quickly a game would accept a longer plan.
Names on occupied cells come from the verified initial ledger and the sale,
move, arrival and item receipts. Visible fields must match the actual logs.
"""

import json
from .audit_trial_port import OUT, lines
from .duplex import DuplexSession
from .duplex_executor import ReplayPort
from .rolling_plan import transition


def initial_case():
    requests = {
        x["batch"]: x["steps"] for x in lines("device.jsonl") if x["event"] == "request"
    }
    req = dict(
        id="offline18", steps=requests["E3"], then=[requests["E4"], requests["E5"]]
    )
    start = lines("E3.jsonl")[0]
    roster = {
        k: dict(name=v, stars=1, gear=[])
        for k, v in {
            "r1c2": "俄洛伊",
            "r4c6": "卡莎",
            "r4c4": "佐伊",
            "b1": "凯南",
            "b4": "瑟提",
            "b7": "斯维因",
            "b3": "佐伊",
        }.items()
    }
    roster["r4c6"]["gear"] = ["暴风大剑"]
    roster["r4c4"]["gear"] = ["暴风大剑"]
    assert set(roster) == set(start["loc"])
    st = dict(
        mode="trial",
        stage=start["stage"],
        level=start["level"],
        health=3,
        gold=start["gold"],
        roster=roster,
        items=start["items"],
        shop=start["shop"],
        own_board=True,
        phase="prepare",
        button=True,
        roster_verified=True,
        verify_arrival=True,
        seconds_left=45,
        step_ms=1100,
    )
    return req, st, start


def replay():
    req, st, start = initial_case()
    port = ReplayPort()
    marks = []
    waiting = 0.0
    previous = None
    removed = []

    def tick(state, r, batch=None):
        assert r["stage"] == state["stage"]
        assert r["gold"] == state["gold"] and r["shop"] == state["shop"]
        assert r["level"] == state["level"] and set(r["loc"]) == set(state["roster"])
        assert r["items"] == state["items"]
        seen = 1000 * (r["ts"] - start["ts"] - waiting)
        view = dict(
            state,
            seconds_left=45 - seen / 1000,
            target_points={
                k: [round(x * 2048 / 852), round(y * 2.4) + 72]
                for k, (x, y) in r["loc"].items()
            },
        )
        return session.tick(view, batch=batch, observed_ms=seen)

    with DuplexSession(port=port) as session:
        result = tick(st, start, req)
        completed = 0
        for k in ("E3", "E4", "E5"):
            rows = lines(k + ".jsonl")
            # The standalone recordings include operator deliberation between
            # the last receipt and next new request. A single-plan simulation
            # splices out those two intervals only, reporting their lengths.
            if previous is not None:
                delta = rows[0]["ts"] - previous["ts"]
                waiting += delta
                removed.append(round(delta, 4))
            previous = rows[-1]
            for index, row in enumerate(rows):
                for event in row["events"]:
                    if event["status"] != "confirmed":
                        continue
                    assert len(port.records) == completed + 1, (
                        k,
                        completed,
                        result["batch"],
                    )
                    head = port.records[-1]["head"]
                    assert (head["kind"], head["name"]) == (
                        event["kind"],
                        event["name"],
                    )
                    st = transition(st, head)
                    result = tick(st, rows[index - 1])
                    assert result["batch"]["confirmed"] == completed
                    result = tick(st, row)
                    completed += 1
                    assert result["batch"]["confirmed"] == completed, (
                        result["batch"],
                        completed,
                    )
                    marks.append(
                        dict(
                            step=completed,
                            source=k,
                            frame=row["frame"],
                            scope=event["scope"],
                            events=[e["status"] for e in result["execution"]["events"]],
                        )
                    )
        assert completed == 18 and result["batch"]["status"] == "done"
        return dict(
            source="port01 E3 E4 E5",
            simulated=True,
            real_inputs=0,
            requests=1,
            checked_observations=37,
            confirmed=completed,
            removed_external_wait_seconds=removed,
            checks=marks,
        )


if __name__ == "__main__":
    report = replay()
    OUT.mkdir(exist_ok=True, parents=True)
    (OUT / "跨批次回执验证.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(report["confirmed"], report["checks"][5], report["checks"][11])
