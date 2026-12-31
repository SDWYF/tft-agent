"""Timing of in-memory transactions, including real worker overlap. No game client."""

from collections import Counter
import json
from time import perf_counter, sleep
from .bench_dispatch import stats
from .duplex import DuplexSession
from .duplex_lab import SandboxPort, initial, obs, unit
from .finish_fourth import OUT
from .engine import UNITS


class SelectingPort(SandboxPort):
    selected = None
    picks = 0

    def pick(self, packet, guard):
        sleep(0.045)
        if not guard():
            return False
        with self.lock:
            self.selected = packet["head"]["src"]
            self.picks += 1
        return True

    def send(self, packet, guard):
        try:
            return super().send(packet, guard)
        finally:
            self.selected = None

    def observe(self):
        s = obs(self.snapshot(), self.kinds)
        k = self.selected
        if k and k in s["roster"]:
            s.update(
                selected=True,
                selected_cell=k,
                sale_price=UNITS[s["roster"][k]["name"]]["cost"],
            )
        return s


def setup():
    world = initial()
    world["pieces"]["b1"] = unit("奥拉夫")
    plan = dict(
        id="market-1",
        steps=[
            dict(kind="sell", src="b1", name="奥拉夫"),
            dict(kind="buy", slot=2, name="佐伊"),
            dict(kind="move", src="@buy", name="佐伊", dst="r4c1"),
            dict(kind="buy", slot=1, name="安妮"),
            dict(kind="buy", slot=4, name="塔里克"),
            dict(kind="move", src="@buy", name="塔里克", dst="r1c3"),
        ],
    )
    return world, plan


def run_one(*, explicit=True, interval=0.10, select=False):
    world, plan = setup()
    kinds = {"buy", "move", "sell"}
    port = (SelectingPort if select else SandboxPort)(world, kinds)
    events = []
    plans = {}
    start = perf_counter()
    busy = 0
    idle = 0
    first = True
    with DuplexSession(port=port) as session:
        while perf_counter() - start < 12:
            read = perf_counter()
            ready = session.planner.snapshot()
            if ready.get("ready"):
                plans[ready["version"]] = ready
            r = session.tick(
                port.observe() if select else obs(port.snapshot(), kinds),
                shared_clock=True,
                batch=plan if explicit and first else None,
            )
            first = False
            data = r["execution"]
            events.extend(data["events"])
            ahead = r["lookahead"]
            if ahead.get("ready"):
                plans[ahead["version"]] = ahead
            busy += int(data["busy"])
            if data.get("pending") or r["fast"].get("head"):
                idle = 0
            else:
                idle += 1
            if (
                explicit
                and r["batch"]["status"] in ("done", "cancelled")
                or not explicit
                and idle >= 3
            ):
                break
            sleep(max(0, interval - (perf_counter() - read)))
        # Query the worker directly in case it finished after the last snapshot.
        trace = session.planner.snapshot()
        if trace.get("ready"):
            plans[trace["version"]] = trace
        counters = dict(session.lane.flow.counts)
    accepted = [e for e in events if e["status"] == "accepted"]
    sent = {e["revision"]: e for e in events if e["status"] == "sent"}
    checked = [e for e in events if e["status"] == "confirmed"]
    pairs = list(zip(accepted, accepted[1:]))
    overlaps = []
    for i, a in enumerate(accepted, 1):
        t = sent.get(a["revision"], {}).get("at_ms")
        # Plan version numbers are not necessarily contiguous after pauses.
        evidence = [
            p
            for p in plans.values()
            if t is not None
            and p["follow"]
            and a["at_ms"] <= p["ready_ms"] <= t
            and p["first"]["kind"] == a["kind"]
        ]
        if evidence:
            overlaps.append(i)
    result = dict(
        batch=explicit,
        two_part=select,
        selections=getattr(port, "picks", 0),
        planned_requests=int(explicit),
        model_replies=0,
        tick_ms=round(interval * 1000, 2),
        duration_ms=round((perf_counter() - start) * 1000, 2),
        status_counts=Counter(e["status"] for e in events),
        gap_ms=stats([b["at_ms"] - a["at_ms"] for a, b in pairs]),
        receipt_to_next_ms=stats(
            [a["at_ms"] - c["at_ms"] for a, c in zip(accepted[1:], checked)]
        ),
        while_sending=overlaps,
        precomputed_reused=counters.get("precomputed", 0),
        frames_while_sending=busy,
        lookahead=list(plans.values()),
        flow=counters,
        timeline=events,
        actions=port.audit,
        faults=port.faults,
    )
    check = (result["status_counts"], result["faults"], r.get("batch"))
    assert not port.faults and len(accepted) == len(checked) == len(port.audit) > 0, (
        check
    )
    if explicit:
        assert r["batch"]["status"] == "done" and len(checked) == len(plan["steps"]), (
            check
        )
    return result


def main():
    runs = [run_one(explicit=x) for x in (True, False)] + [run_one(select=True)]
    for r in runs:
        print(
            {
                k: v
                for k, v in r.items()
                if k not in ("lookahead", "timeline", "actions", "flow", "faults")
            }
        )
        print([x["action"]["op"] for x in r["actions"]])
    OUT.mkdir(exist_ok=True, parents=True)
    (OUT / "滚动计划实测.json").write_text(
        json.dumps(
            dict(
                source="内存沙盘",
                input_delay_ms=45,
                real_input=False,
                video=False,
                runs=runs,
            ),
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
