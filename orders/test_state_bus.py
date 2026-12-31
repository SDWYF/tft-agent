"""Offline tests and optional closed-game benchmark (no desktop or input)."""

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from time import perf_counter_ns
from types import SimpleNamespace
from unittest import TestCase

from .state_bus import FrameStateBus


def observation():
    return dict(
        pts=0.0,
        stage="3-2",
        phase="prepare",
        seconds_left=20,
        level=6,
        gold=50,
        health=7,
        rank=5,
        xp=0,
        xp_needed=36,
        route_id="A",
        geometry_verified=True,
        own_board=True,
        tray_visible=True,
        roster_verified=True,
        field_verified=True,
        shop=["凯南", "-", "莉莉娅", "薇恩", "妮蔻"],
        items=["拳套"],
        roster={"b1": dict(name="凯南", stars=1, gear=[])},
        ops=dict(buy=True, seats=["b1"]),
        active_strategy=dict(version=1),
    )


class StateBusTests(TestCase):
    def setUp(self):
        self.bus = FrameStateBus()
        self.port = SimpleNamespace(pending=None, last_receipt=None)
        self.s = observation()

    def observe(self, **changes):
        self.s.update(changes)
        return self.bus.observe(self.s, {}, self.port)

    def test_independent_deltas_and_late_reader(self):
        self.assertIsNone(self.bus.latest())
        self.assertIsNone(self.bus.delta(0))
        first = self.observe()
        self.assertEqual(first["revision"], 1)
        self.assertEqual(first, self.bus.delta(0))
        self.assertFalse(first["unreliable"])
        self.assertFalse(self.observe(pts=1)["changed"])
        self.assertEqual(self.observe(pts=2, gold=49)["changed"], ["economy"])
        self.assertEqual(self.observe(pts=3, gold=50)["changed"], ["economy"])
        self.s["shop"][0] = "-"
        current = self.observe(pts=4)
        self.assertEqual(current["changed"], ["shop"])
        self.assertEqual(current["versions"]["economy"], 4)
        self.assertEqual(current["versions"]["roster"], 1)
        self.assertEqual(self.bus.delta(1)["changed"], ["economy", "shop"])
        self.assertEqual(self.bus.delta(4)["changed"], ["shop"])
        self.assertNotIn("economy", self.bus.delta(5)["changed"])
        self.assertNotIn("roster", self.bus.delta(4))
        self.assertEqual(self.bus.delta(999), self.bus.delta(0))
        self.assertEqual(
            {**first, **self.bus.delta(1), "changed": current["changed"]}, current
        )

    def test_no_buffer_retention_or_aliases(self):
        import weakref

        class Image:
            def __deepcopy__(self, memo):
                raise AssertionError("Image must never be copied")

        raw = Image()
        ref = weakref.ref(raw)
        self.port.pending = dict(id=4, job={"kind": "buy"}, base={"frame": raw})
        self.port.last_receipt = {
            "id": 3,
            "status": "confirmed",
            "detail": {"slots": [1]},
        }
        self.s["roster"]["b1"]["pixels"] = raw
        packet = self.observe(frame=raw, active_strategy=dict(version=7, extra=raw))
        self.assertEqual(packet["strategy_version"], 7)
        self.assertEqual(packet["pending"], dict(ticket=4, kind="buy"))
        self.s["roster"]["b1"]["gear"].append("拳套")
        self.port.last_receipt["detail"]["slots"].append(3)
        self.assertEqual(packet["last_receipt"]["detail"]["slots"], [1])
        self.assertEqual(packet["roster"]["b1"]["gear"], [])
        self.port.pending = None
        self.s.clear()
        del raw
        self.assertIsNone(ref())
        packet["ops"]["seats"].clear()
        self.bus.delta(0)["shop"].clear()
        self.bus.latest()["roster"].clear()
        snapshot = self.bus.latest()
        self.assertEqual(snapshot["ops"]["seats"], ["b1"])
        self.assertIn("b1", snapshot["roster"])
        self.assertEqual(len(snapshot["shop"]), 5)
        self.assertEqual(json.loads(json.dumps(snapshot, allow_nan=False)), snapshot)

    def test_partial_and_terminal_state_do_not_reuse_older_values(self):
        self.observe()
        second = self.observe(
            pts=1,
            health=0,
            gold=0,
            phase="result",
            rank=None,
            shop=["?"] * 5,
            items=None,
            roster_verified=False,
            uncertain={"b1"},
            seconds_left=float("nan"),
        )
        self.assertEqual(second["health"], 0)
        self.assertEqual(second["gold"], 0)
        self.assertIsNone(second["rank"])
        self.assertIsNone(second["seconds_left"])
        self.assertTrue(
            {"shop", "items", "roster", "rank"} <= set(second["unreliable"])
        )
        self.assertFalse({"gold", "health"} & set(second["unreliable"]))
        self.assertEqual(second["uncertain"], ["b1"])
        third = self.observe(pts=2, own_board=False)
        self.assertIn("frame", third["unreliable"])

    def test_duplicate_or_older_pts_cannot_publish_a_mixed_receipt(self):
        self.port.last_receipt = dict(ticket=8)
        first = self.observe(pts=2)
        self.port.last_receipt = dict(ticket=7)
        for ts in (1, 2):
            stale = self.observe(pts=ts, stage="2-7", gold=12)
            self.assertTrue(stale["discarded"])
            self.assertEqual(stale["last_receipt"], {"ticket": 8})
            self.assertEqual(first, self.bus.latest())
        self.assertEqual(self.observe(pts=3)["revision"], 2)

    def test_parallel_readers_get_whole_frames(self):
        gate = Barrier(3)
        self.observe(pts=0, gold=0, xp=0)

        def reader():
            gate.wait()
            for _ in range(300):
                result = self.bus.latest()
                self.assertEqual(result["gold"], result["xp"] * 2)

        with ThreadPoolExecutor(2) as pool:
            workers = [pool.submit(reader) for _ in range(2)]
            gate.wait()
            for i in range(1, 151):
                self.observe(pts=i, gold=i * 2, xp=i)
            for worker in workers:
                worker.result()
        self.assertEqual(self.bus.latest()["revision"], 151)


def benchmark(label):
    """Read every structured observation. Time bus calls only, ignoring disk reads."""
    from .session_paths import session_path

    folder = session_path(label)
    for name in ("game.json", "one_game.json"):
        if not json.loads((folder / name).read_text(encoding="utf-8")).get("closed"):
            raise ValueError("仅复测已结束的会话")
    bus = FrameStateBus()
    port = SimpleNamespace(pending=None, last_receipt=None)
    costs = []
    with (folder / "events.jsonl").open(encoding="utf-8") as events:
        for line in events:
            e = json.loads(line)
            o = e["obs"]
            frame = dict(
                pts=int(e["token"]) / 1000,
                stage=o.get("stage"),
                phase=e["phase"],
                gold=o.get("g"),
                health=o.get("health"),
                rank=o.get("rank"),
                level=o.get("lv"),
                xp=o.get("xp"),
                xp_needed=o.get("xp_needed"),
                seconds_left=o.get("seconds_left"),
                shop=o.get("shop"),
                roster=e.get("roster"),
                items=o.get("gear"),
                ops=o.get("channels"),
                route_id=(e.get("decision_trace") or {}).get("guide"),
            )
            port.pending = (
                {"job": {"kind": o["input_pending"]}}
                if o.get("input_pending")
                else None
            )
            view = dict(hold=o.get("hold"), error=o.get("error"))
            t0 = perf_counter_ns()
            r = bus.observe(frame, view, port)
            t1 = perf_counter_ns()
            delta = bus.delta(r["revision"] - 1)
            t2 = perf_counter_ns()
            assert not r.get("discarded") and r["changed"] == delta["changed"]
            full = len(
                json.dumps(r, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            )
            diff = len(
                json.dumps(delta, separators=(",", ":"), ensure_ascii=False).encode(
                    "utf-8"
                )
            )
            costs.append(((t1 - t0) / 1e6, (t2 - t1) / 1e6, full, diff))
    print(label, len(costs))
    for key, column in zip(
        ("observe_ms", "delta_ms", "full_bytes", "delta_bytes"), zip(*costs)
    ):
        v = sorted(column)
        print(
            key,
            dict(
                p50=round(v[len(v) // 2], 5), p95=round(v[(len(v) - 1) * 95 // 100], 5)
            ),
        )


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--benchmark":
        benchmark(sys.argv[2])
    else:
        import unittest

        unittest.main()
