"""Synthetic guard checks plus optional local replay via python -m orders.test_equip_target."""

import json
from math import dist
from time import perf_counter_ns
from unittest.mock import Mock, patch
import unittest
import numpy as np
import cv2
from .recordings import open_recording
from .equip_target import evidence_points
from .equip_replay import load_lines, OUT, ROOT, stats


class TestEquipTarget(unittest.TestCase):
    def setUp(self):
        self.f = np.full((1152, 2048, 3), 112, np.uint8)
        self.f[374:380, 929:997] = [8, 170, 22]
        self.f[380:383, 929:997] = 0
        self.s = dict(
            stage="3-2",
            phase="prepare",
            health=75,
            mode="normal",
            level=6,
            own_board=True,
            roster={"r1c4": dict(name="伊莉丝", stars=2, gear=[], confirmed=True)},
        )
        self.reader = Mock()
        self.reader.preparation_evidence.return_value = 6
        ctx = patch("orders.equip_target._standard", return_value=self.reader)
        ctx.start()
        self.addCleanup(ctx.stop)

    def test_conservative_position(self):
        self.assertEqual(evidence_points(self.f, self.s), {"r1c4": [963, 446]})
        for d in (
            dict(age_ms=361),
            dict(own_board=False),
            dict(own_board=None),
            dict(phase="combat"),
            dict(scout_rank=1),
            dict(health=None),
            dict(health=0),
            dict(dragging=True),
            dict(pending_merge=True),
            dict(mode="trial"),
            dict(count=5),
            dict(blocked_cells=["r1c4"]),
        ):
            self.assertFalse(evidence_points(self.f, dict(self.s, **d)))

    def test_no_identity_inferred(self):
        self.s["roster"]["r1c4"].pop("confirmed")
        self.assertFalse(evidence_points(self.f, self.s))
        self.s["roster_verified"] = True
        self.assertTrue(evidence_points(self.f, self.s))
        self.s["roster"]["r1c4"]["confirmed"] = False
        self.assertFalse(evidence_points(self.f, self.s))

    def test_bar_and_population_required(self):
        self.reader.preparation_evidence.return_value = None
        self.assertFalse(evidence_points(self.f, self.s))
        self.reader.preparation_evidence.return_value = 6
        self.assertFalse(evidence_points(self.f[:790], self.s))
        self.f[374:380, 929:997] = [145, 10, 220]
        self.assertFalse(evidence_points(self.f, self.s))

    def test_overlap_abstains(self):
        self.f[410:416, 922:990] = [8, 170, 22]
        self.f[416:419, 922:990] = 0
        self.assertFalse(evidence_points(self.f, self.s))


def verify():
    # Index within the original director log. Only the reviewed cell and role
    # are supplied as fixtures. Coordinates come from the current video frame.
    refs = {
        "normal03": {
            29: "r1c4",
            52: "r1c5",
            115: "r4c6",
            116: "r4c6",
            145: "r4c1",
            162: "r1c4",
            170: "r4c6",
            173: "r4c6",
            251: "r1c4",
        },
        "normal04": {
            57: "r4c5",
            71: "r4c5",
            73: "r4c5",
            105: "r4c5",
            121: "r4c5",
            125: "r4c5",
            126: "r4c5",
            144: "r4c5",
            170: "r1c3",
            185: "r4c6",
            209: "r4c6",
            231: "r4c3",
            251: "r1c3",
            260: "r1c3",
            294: "r1c4",
            318: "r1c4",
        },
    }
    # Known battle shots used to challenge the population gate even if the caller
    # mistakenly claims preparation. These are original (uncut) video seconds.
    combat = {
        "normal03": [*range(356, 372), 1416, 1419, 1422, *range(1666, 1690, 3)],
        "normal04": [247, 342, 415, 420, 651, 662, 724, 777, 852, 948],
    }
    report = {}
    cv2.setNumThreads(1)
    for label, indices in refs.items():
        d = ROOT / "work/trials" / label
        start = json.loads((d / "game.json").read_text(encoding="utf-8"))["start"]
        notes = load_lines(d / "director.jsonl")
        events = {int(e["token"]): e for e in load_lines(d / "events.jsonl")}
        cap = open_recording(d / "game.mkv")
        seq = []
        controls = []
        times = []
        try:
            for index, pos in indices.items():
                note = notes[index]
                e = events[round(note["at"] * 1000)]
                o = e["obs"]
                cap.set(cv2.CAP_PROP_POS_MSEC, 1000 * (note["at"] - start - 0.25))
                ok, f = cap.read()
                assert ok
                # Explicit fixture, not a claim that the original controller
                # verified every identity and board view without assistance.
                s = dict(
                    stage=o["stage"],
                    phase=o["phase"],
                    health=o["health"],
                    mode="normal",
                    level=o["lv"],
                    own_board=True,
                    roster={pos: dict(e["roster"][pos], confirmed=True)},
                )
                projected = cv2.resize(f, (2048, 1152), interpolation=cv2.INTER_AREA)
                point = evidence_points(f, s).get(pos)
                before = perf_counter_ns()
                xy = evidence_points(projected, s).get(pos)
                times.append((perf_counter_ns() - before) / 1e6)
                endpoint = note["action"][2:]
                seq.append(
                    dict(
                        index=index,
                        stage=o["stage"],
                        pos=pos,
                        role=s["roster"][pos]["name"],
                        point_hd=point,
                        point=xy,
                        recorded=endpoint,
                        distance_px=round(dist(xy, endpoint), 1) if xy else None,
                    )
                )
            if label in combat:
                for t in combat[label]:
                    cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
                    ok, f = cap.read()
                    assert ok
                    e = events[min(events, key=lambda ms: abs(ms - (start + t) * 1000))]
                    s = dict(
                        stage=e["obs"]["stage"],
                        phase="prepare",
                        health=75,
                        mode="normal",
                        level=e["obs"]["lv"],
                        own_board=True,
                        roster=e["roster"],
                        roster_verified=True,
                    )
                    controls.append(dict(t=t, returned=evidence_points(f, s)))
        finally:
            cap.release()
        report[label] = dict(
            checked=len(seq),
            matched=sum(bool(x["point"]) for x in seq),
            hd_matched=sum(bool(x["point_hd"]) for x in seq),
            distance_px=stats([x["distance_px"] for x in seq if x["point"]]),
            compute_ms=stats(times),
            combat_checked=len(controls),
            combat_false_positives=[q["t"] for q in controls if q["returned"]],
            samples=seq,
            combat=controls,
        )
        print(
            label,
            {k: v for k, v in report[label].items() if k not in ("samples", "combat")},
        )
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "装备落点验证.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return report


if __name__ == "__main__":
    verify()
