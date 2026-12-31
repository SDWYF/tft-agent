"""Offline regression tests. No live windows, input or recording."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch
import json
import numpy as np
from . import standard_port as port
from .game_interventions import _binding
from .intervention_review import build
from .trial_status import atomic, read_json


class RankedReview(TestCase):
    def test_yellow_green_self_bar_requires_health_and_position(self):
        from .carousel_intercept import bar
        import cv2
        f = np.zeros((1152, 2048, 3), np.uint8)
        f[751:764,981:1041] = cv2.cvtColor(
            np.uint8([[[55, 182, 185]]]), cv2.COLOR_HSV2BGR)[0, 0]
        self.assertEqual(bar(f, 56, None), (1025, 751))
        self.assertIsNone(bar(f, 90, None))
        self.assertIsNone(bar(np.roll(f, 80, axis=1), 56, None))

    def test_draft_updates_pilot_and_retains_title(self):
        with TemporaryDirectory() as tmp, patch.object(port, "D", Path(tmp)):
            p = port.StandardPort(Mock())
            self.addCleanup(p.close)
            p.draft_view = {"reason": "旋转待核"}
            p.human_messages = [{"id": "reminder"}]
            panel = {}
            p.panel(dict(stage="3-4", phase="unknown", roster={}), panel)
            v = read_json(Path(tmp) / "pilot.json")
            self.assertEqual(v["stage"], "3-4")
            self.assertEqual(v["human"], p.human_messages)
            self.assertEqual(v["draft"]["reason"], "旋转待核")
            self.assertIn("选秀", panel["title"])

    def test_binding_distinguishes_read_failure_from_closed_or_changed(self):
        cfg = dict(pid=3, hwnd=12)
        for recording, current, result in [
            ({}, cfg, "unreadable"), ({"start": 4}, cfg, "ok"),
            ({"start": 4}, {}, "unreadable"), ({"start": 5}, cfg, "changed"),
            ({"start": 4}, dict(cfg, hwnd=14), "changed"),
            ({"closed": True}, cfg, "closed"),
        ]:
            self.assertEqual(_binding(recording, 4, cfg, current, 3), result)

    def test_missing_tail_not_counted_as_human(self):
        with TemporaryDirectory() as tmp:
            d = Path(tmp)
            atomic(d / "game.json", dict(start=10, closed=True))
            item = dict(event="press", at=12.1, ts=12, xy=[510, 400], ticket=1)
            (d / "device.jsonl").write_text(
                json.dumps(item)+"\n"+json.dumps(dict(item, at=44, ts=44, ticket=2)),
                encoding="utf-8")
            atomic(d / "interventions.jsonl", dict(t=12, xy=item["xy"], action="left", down=True))
            data = build(d)
            self.assertEqual(data["samples"], [])
            self.assertEqual(data["coverage"]["later_device_presses"], 1)

    def test_high_bench_needs_badge_equipment_and_unique_location(self):
        unit = dict(name="内瑟斯", stars=2, gear=["圣盾使的誓约"])
        s = dict(phase="prepare", own_board=True, geometry_verified=True,
                 stage="4-6", roster={"b8": unit})
        f = np.zeros((480, 852, 3), dtype=np.uint8)
        xy = (556, 296)
        def locate(state=s, off=(xy,), pending=None):
            result = {}
            port.recover_tall_bench(state, result, off, f, pending)
            return result
        with patch.object(port, "icon_name", return_value=unit["gear"]) as icons:
            self.assertEqual(locate(), {})
            f[294:301,536:543] = (190,160,120)
            self.assertEqual(locate(), {"b8": xy})
            self.assertEqual(locate(off=[xy,xy]), {})
            self.assertEqual(locate(dict(s, phase="combat")), {})
            self.assertEqual(locate(dict(s, own_board=False)), {})
            self.assertEqual(locate(dict(s, roster={})), {})
            move = dict(job=dict(kind="move", src="r1c3", dst="b8"),
                        base=dict(stage="4-6", roster={"r1c3":unit}, loc={"r1c3":(346,144)}))
            self.assertEqual(locate(dict(s, roster={}), pending=move), {"b8":xy})
            icons.return_value = ["锁子甲"]
            self.assertEqual(locate(), {})
