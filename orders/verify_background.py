"""Real local inference, five reconstructed boards and a long slow call. No live I/O."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep, perf_counter
from unittest.mock import Mock, patch
import cv2
from . import standard_port as sp
from .duplex import DuplexSession
from .verify_rolling30 import OUT, simulate
from .local_brain import LocalModel
from .test_background_control import sample
from .session_paths import BASE


def transition(model, rid):
    records = []

    def capture(event, **data):
        records.append(dict(event=event, **data))

    with (
        TemporaryDirectory(dir=BASE) as td,
        patch.object(sp, "D", Path(td)),
        patch.object(sp, "emit", capture),
        DuplexSession() as engine,
    ):
        port = sp.StandardPort(Mock())
        try:
            port.enable_background(lambda b: model(b))
            s = sample(rid)
            # Vary economy, health and distance to the target level, not just the roster.
            cash, hp = {
                "tftez:431010": (32, 61),
                "tftez:431022": (57, 49),
                "tftez:431007": (41, 12),
                "tftez:431014": (64, 55),
                "tftez:431001": (86, 75),
            }[rid]
            s.update(gold=cash, health=hp)
            if rid == "tftez:431001":
                s.update(level=8, xp=64, xp_needed=68)
                s["roster"].pop("r2c2")
            port.plan_ahead(s, engine.intent(s))
            until = monotonic() + 42
            while port.background.busy and monotonic() < until:
                port.background.poll(port, s)
                sleep(0.01)
            b = port.background
            assert b.owned == 1 and not b.error, b.status()
            current = port.strategy.status()
            assert current["limits"]["route_id"] == rid, current
            s.update(stage="4-3", phase="prepare")
            t = perf_counter()
            b.poll(port, s)
            transfer = round((perf_counter() - t) * 1000, 3)
            assert b.owned == 2 and b.counts["advance"] == 1
            assert not port.device.send.called
            return dict(
                route=rid,
                transition_ms=transfer,
                events=records,
                current=current,
                following=port.strategy.status(),
            )
        finally:
            port.close()


def run():
    cv2.setNumThreads(1)
    OUT.mkdir(exist_ok=True, parents=True)
    model = LocalModel()
    try:
        result = simulate(
            seconds=30, money=110, hits=(12, 42), expected_rolls=42, model=model
        )
        (OUT / "自主主控30秒.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        print(result["metrics"], result["checks"], flush=True)
        assert all(result["checks"].values())
        rows = []
        for rid in (
            "tftez:431010",
            "tftez:431022",
            "tftez:431007",
            "tftez:431014",
            "tftez:431001",
        ):
            r = transition(model, rid)
            print(
                rid,
                r["transition_ms"],
                r["current"]["limits"].get("route_id"),
                flush=True,
            )
            rows.append(r)
        (OUT / "五套跨回合.json").write_text(
            json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8"
        )
    finally:
        model.close()


if __name__ == "__main__":
    run()
