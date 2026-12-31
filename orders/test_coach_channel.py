"""Offline, session-local tests. No window enumeration, monitoring or physical input."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
import time
from .session_paths import BASE
from .human_channel import Mailbox, post, reply, publish_review, TTL
from .intervention_review import build
from .trial_status import atomic, read_json
from .review_lane import AdvisoryInbox
from .test_market_lane import setup_market
from .story_panel import render
from . import standard_port as sp


class CoachTest(TestCase):
    def setUp(self):
        t = TemporaryDirectory(dir=BASE)
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name)
        self.t0 = time.perf_counter() - 10
        atomic(self.dir / "game.json", dict(start=self.t0, closed=False))
        self.box = Mailbox(self.dir, self.t0)
        self.owner = SimpleNamespace(mailbox=self.box)

    def test_interaction(self):
        for txt in ("   ", "条" * 121, None):
            with self.assertRaises(ValueError):
                post(self.dir, "阵容", txt, self.t0)
        a = post(self.dir, "装备", "肉装优先给约里克", self.t0, "4-2")
        b = post(self.dir, "经济", "d d d 留30金", self.t0, "4-2")
        self.box._cycle()
        notes = self.box.poll()
        self.assertEqual(len(notes), 2)
        publish_review(self.owner, self.dir, {}, notes, "4-2")
        self.assertTrue(read_json(self.dir / "brief.json")["attention"])
        self.assertFalse((self.dir / "director.json").exists())
        self.assertFalse((self.dir / "pause.flag").exists())
        self.assertTrue(read_json(self.dir / "review_request.json")["advisory_only"])
        self.assertEqual(
            read_json(self.dir / "brief.json")["human"][0]["text"], a["text"]
        )
        reply(self.dir, b["id"], "本轮留金")
        self.box._cycle()
        notes = self.box.poll()
        self.assertNotIn("reply", notes[0])
        self.assertEqual(notes[1]["reply"], "本轮留金")
        with self.assertRaises(ValueError):
            reply(self.dir, "old", "收到")
        publish_review(self.owner, self.dir, dict(id="later"), notes, "4-2")
        self.box._cycle()
        self.assertEqual(
            len(
                (self.dir / "coach_receipts.jsonl")
                .read_text(encoding="utf8")
                .splitlines()
            ),
            2,
        )
        self.assertFalse(self.box.poll(time.perf_counter() + TTL + 1))

    def test_dedup_and_old_sessions(self):
        with self.assertRaises(ValueError):
            post(self.dir, "阵容", "上一局", self.t0 - 1)
        post(self.dir, "阵容", "本局", self.t0)
        path = self.dir / "coach_messages.jsonl"
        text = path.read_text(encoding="utf8")
        path.write_text("bad\n" + text + text, encoding="utf8")
        self.box._cycle()
        self.assertEqual(len(self.box.poll()), 1)
        other = Mailbox(self.dir, self.t0 + 1)
        other._cycle()
        self.assertFalse(other.poll())
        atomic(self.dir / "game.json", dict(start=self.t0, closed=True))
        with self.assertRaises(ValueError):
            post(self.dir, "其他", "关闭后", self.t0)

    def test_attention_changes_once_and_does_not_hide_gear(self):
        s, _ = setup_market()
        lane = AdvisoryInbox()
        self.addCleanup(lane.close)
        s.update(human_messages=[post(self.dir, "装备", "补主坦", self.t0)])
        lane.begin(s, 100)
        self.assertTrue(lane.publish(s, {}, 100)[0])
        self.assertEqual(lane.ticket()["reason"], "人工提醒")
        self.assertEqual(lane.ticket()["brief"]["human"][0]["text"], "补主坦")
        self.assertFalse(lane.publish(s, {}, 101)[0])
        s["failed_gear"] = {"凯尔": 2}
        self.assertTrue(lane.publish(s, {}, 102)[0])
        self.assertEqual(lane.ticket()["reason"], "装备连续未确认")

    def test_capture_does_not_present_device_as_human(self):
        with self.assertRaises(ValueError):
            build(self.dir)

        def write(name, rows):
            (self.dir / name).write_text(
                "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in rows),
                encoding="utf8",
            )

        write(
            "interventions.jsonl",
            [
                dict(t=self.t0 + 1, down=True, action="left", xy=[612, 1065]),
                dict(t=self.t0 + 1.05, down=False, action="left", xy=[612, 1065]),
                dict(t=self.t0 + 2, down=True, action="left", xy=[55, 359]),
                dict(t=self.t0 + 2.4, down=False, action="left", xy=[672, 433]),
            ],
        )
        write(
            "device.jsonl",
            [dict(at=self.t0 + 1.02, event="press", ticket=1, xy=[612, 1065])],
        )
        write(
            "events.jsonl",
            [
                dict(
                    token=str(round(1000 * (self.t0 + i))),
                    obs=dict(stage="4-1", g=30, gear=["反曲之弓"] if i < 2 else []),
                )
                for i in (1.8, 3.2)
            ],
        )
        post(self.dir, "阵容", "关注凯尔", self.t0)
        atomic(self.dir / "game.json", dict(start=self.t0, closed=True))
        log = build(self.dir)
        self.assertEqual(log["aligned_device"], 1)
        self.assertEqual(len(log["samples"]), 2)
        self.assertEqual(log["samples"][0]["change"], ["items"])
        self.assertFalse(log["samples"][0]["auto_train"])
        self.assertEqual(log["samples"][1]["source"], "message")

    def test_focus_guard_and_panel(self):
        with patch.object(sp, "D", self.dir), patch.object(sp, "emit"):
            p = sp.StandardPort(Mock())
            self.addCleanup(p.close)
            s, _ = setup_market()
            p.input_suspended = True
            with patch.object(
                p, "select", side_effect=AssertionError("输入中不应下发动作")
            ):
                p.submit(dict(s, pts=sp.clock()), {})
            p.device.send.assert_not_called()
        pic = render(
            dict(
                single=True,
                dual=True,
                assistant=dict(
                    owner="装备", action="合成" * 180, status="等候", route="阵容" * 200
                ),
                stage="4-2",
                gold=0,
                can_message=True,
            )
        )
        self.assertEqual(pic.size, (606, 246))
        self.assertEqual(pic.mode, "RGBA")

    def test_return_from_note_editor_ignores_held_escape(self):
        from . import game_interventions as monitor

        atomic(
            self.dir / "one_game.json",
            dict(hwnd=10, pid=11, until=time.perf_counter() + 60),
        )
        # An initial IsWindow check precedes the per-frame foreground polls.
        frames = iter([(20, False)] * 2 + [(10, True), (10, False)] * 2)
        current = [20, False]

        def next_frame(*_):
            current[:] = next(frames, None) or [0, False]
            return bool(current[0])

        with (
            patch.object(monitor, "D", self.dir),
            patch.object(monitor, "g") as gui,
            patch.object(monitor, "api") as api,
            patch.object(monitor, "win32event"),
            patch.object(monitor, "win32process") as ps,
            patch.object(monitor.time, "sleep"),
        ):
            api.GetLastError.return_value = 0
            ps.GetWindowThreadProcessId.return_value = (1, 11)
            gui.IsWindow.side_effect = next_frame
            gui.GetForegroundWindow.side_effect = lambda: current[0]
            gui.ScreenToClient.return_value = (52, 88)
            gui.GetClientRect.return_value = (0, 0, 2048, 1152)
            api.GetAsyncKeyState.side_effect = lambda k: (
                32768 if k == 27 and current[1] else 0
            )
            monitor.main(SimpleNamespace(is_set=lambda: False))
        events = [
            json.loads(x)
            for x in (self.dir / "interventions.jsonl")
            .read_text(encoding="utf8")
            .splitlines()
        ]
        self.assertEqual(
            [(e["action"], e["down"]) for e in events], [("esc", True), ("esc", False)]
        )
        self.assertTrue((self.dir / "pause.flag").exists())
