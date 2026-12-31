"""Causal in-memory loop: plan -> guarded asynchronous command -> new observations.

No video, process, keyboard, mouse or model. The rules are orders.engine.
Script time tests concurrency only, not expected game response.
"""

from copy import deepcopy
from collections import Counter
import json
from pathlib import Path
from threading import Lock
from time import perf_counter, sleep

from .engine import project, validate
from .duplex import DuplexSession

OUT = Path(__file__).resolve().parents[1] / "outputs" / "全双工"


def unit(name, stars=1, *items):
    return {"name": name, "stars": stars, "gear": list(items)}


def initial():
    return dict(
        game="TFT",
        set=19,
        mode="Standard19",
        phase="prepare",
        round="2-2",
        level=4,
        xp=6,
        gold=26,
        confirmed=True,
        rolls=0,
        locked=False,
        shop=["安妮", "佐伊", "妮蔻", "塔里克", "伊莉丝"],
        pieces={"r1c2": unit("安妮")},
        items=[],
        offers=[],
        chosen=[],
        rev=0,
    )


def loadout():
    return dict(
        initial(),
        round="4-3",
        level=6,
        xp=4,
        gold=0,
        shop=["-"] * 5,
        pieces={"r1c3": unit("艾克", 2, "锁子甲"), "r4c1": unit("赛娜", 2, "反曲之弓")},
        items=["拳套", "无用大棒"],
    )


class SandboxPort:
    """Own the world independently. Only send() can alter game state."""

    def __init__(self, world, kinds):
        validate(world)
        self.world = deepcopy(world)
        self.kinds = kinds
        self.lock = Lock()
        self.audit = []
        self.faults = []

    def snapshot(self):
        with self.lock:
            return deepcopy(self.world)

    def send(self, packet, guard):
        before = self.snapshot()
        job = packet["head"]
        k = job["kind"]
        if k not in self.kinds or not guard():
            return False
        if k == "equip":
            cmd = dict(op=k, dst=job["pos"], name=job["target"], item=job["use"][0])
            start = perf_counter()
            for i, step in enumerate(packet["motion"]["steps"]):
                sleep(max(0, step["at_ms"] / 1000 - (perf_counter() - start)))
                if not guard(i):
                    self.faults.append(("checkpoint", i))
                    return False
        else:
            cmd = {
                key: job[key]
                for key in ("src", "dst", "slot", "name", "stars")
                if key in job
            }
            cmd["op"] = k
            if k == "move" and cmd["dst"] in before["pieces"]:
                cmd.update(op="swap", other=before["pieces"][cmd["dst"]]["name"])
            # This controllable delay stands in for the independent input device.
            sleep(0.045)
            if not guard():
                self.faults.append(("preflight", k))
                return False
        try:
            after = project(before, cmd)
        except Exception as e:
            self.faults.append((str(e), cmd))
            return False
        with self.lock:
            self.world = after
            self.audit.append(dict(action=cmd, gold=after["gold"], rev=after["rev"]))
        return True


def obs(world, kinds):
    return dict(
        mode="normal",
        set=19,
        stage=world["round"],
        phase=world["phase"],
        health=80,
        level=world["level"],
        xp=world["xp"],
        gold=world["gold"],
        own_board=True,
        roster_verified=True,
        shop=world["shop"],
        items=world["items"],
        roster=world["pieces"],
        seconds_left=25,
        step_ms=1100,
        request_review=True,
        target_points={"r1c3": [862, 434], "r4c1": [603, 692]},
        blocked=sorted(
            {"roll", "move", "buy", "equip", "reforge", "sell", "level"} - kinds
        ),
    )


def exercise(world, kinds):
    sim = SandboxPort(world, kinds)
    trace = []
    during = idle = frames = 0
    start = perf_counter()
    with DuplexSession(port=sim) as client:
        while perf_counter() - start < 6:
            frames += 1
            row = client.tick(obs(sim.snapshot(), kinds), shared_clock=True)
            data = row["execution"]
            during += int(data["busy"])
            trace.extend(data["events"])
            idle = (
                idle + 1
                if not data["busy"] and not data["pending"] and not row["fast"]["head"]
                else 0
            )
            if sim.faults or idle >= 6:
                break
            sleep(0.020)
    counts = Counter(e["status"] for e in trace)
    return dict(
        actions=sim.audit,
        counts=counts,
        events=trace,
        final=sim.snapshot(),
        faults=sim.faults,
        frames=frames,
        frames_with_busy_port=during,
    )


def main():
    buy = exercise(initial(), {"buy", "move"})
    gear = exercise(loadout(), {"equip"})
    runs = {"market_and_board": buy, "gear": gear}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "因果沙盘.json").write_text(
        json.dumps(
            dict(synthetic=True, model_replies=0, results=runs),
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    for label, r in runs.items():
        print(label, r["counts"], r["frames_with_busy_port"], r["actions"], r["faults"])
    for r in runs.values():
        assert r["frames_with_busy_port"] >= 2 and not r["faults"]
        assert len(r["actions"]) == r["counts"]["confirmed"] == r["counts"]["accepted"]
    assert len(buy["actions"]) >= 2 and any(
        v["action"]["op"] in ("move", "swap") for v in buy["actions"]
    )
    assert len(gear["actions"]) == 2 and not gear["final"]["items"]
    assert sum(e.get("target_verified", False) for e in gear["events"]) == 2


if __name__ == "__main__":
    main()
