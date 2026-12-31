"""Feedback is an external observation. No machine interaction is involved."""

from copy import deepcopy
from pathlib import Path
import json
import unittest

from .engine import Guard, project, run
from .feedback import Controller, audit
from .test_orders import BUY, XP, example


def frame(i, state):
    return dict(frame=i, state=state)


def controller_for(*commands):
    case = example()
    return Controller(dict(state=case["state"], goal=case["goal"], commands=list(commands)))


class FeedbackTests(unittest.TestCase):
    def test_never_launch_from_an_unrequested_bare_state(self):
        self.assertEqual(run(dict(state=example()["state"]))["status"], "blocked")

    def test_level_macro_checks_total_cost_and_remaining_steps_before_spending(self):
        case = example()
        case["commands"] = [dict(op="level_to", level=8)]
        for gold, limit in [(36, 30), (84, 15)]:
            case["state"]["gold"] = gold
            case["goal"]["max_steps"] = limit
            result = run(case)
            self.assertEqual(result["status"], "blocked")
            self.assertEqual(result["log"], [])
        case["goal"]["max_steps"] = 16
        result = run(case)
        self.assertEqual(result["status"], "done")
        self.assertEqual((result["state"]["level"], result["state"]["gold"]), (8, 20))

    def test_full_examples_agree_with_stepwise_external_feedback(self):
        for key in ("search", "formation", "auto"):
            task = example(key)
            expected = run(task)
            shops = iter(task.pop("shops", []))
            actor = Controller(task)
            state = deepcopy(task["state"])
            event = actor.advance()
            for i, row in enumerate(expected["log"], 1):
                self.assertEqual(event["status"], "issue")
                self.assertEqual(event["command"], row["command"])
                self.assertEqual(event["rev"], state["rev"])
                c = event["command"]
                state = project(state, c, next(shops) if c["op"] == "roll" else None)
                wait = actor.advance(frame(i * 2 - 1, state))
                self.assertEqual(wait["status"], "wait")
                self.assertNotIn("command", wait)
                event = actor.advance(frame(i * 2, state))
            self.assertEqual(event["state"], expected["state"])
            self.assertEqual(event["status"], expected["status"])
            self.assertEqual(len(event["log"]), len(expected["log"]))

    def test_jsonl_hand_written_observations(self):
        path = Path(__file__).parent / "examples" / "feedback.jsonl"
        task, *rows = map(json.loads, path.read_text(encoding="utf-8").splitlines())
        actor = Controller(task)
        events = [actor.advance()] + [actor.advance(f) for f in rows]
        self.assertEqual(
            [e["status"] for e in events], "issue wait wait wait issue wait wait done".split()
        )
        self.assertEqual(events[4]["command"]["slot"], 3)
        self.assertEqual(events[-1]["state"]["gold"], 33)
        self.assertEqual([r["frame"] for r in events[-1]["log"]], [4, 7])

    def test_no_future_shops_or_simulated_receipts(self):
        for bad in (example("search"), example("auto"), example("failure")):
            with self.assertRaises(Guard):
                Controller(bad)

    def test_missing_frame_and_gap_restart_confirmation(self):
        a = controller_for(BUY, XP)
        a.advance()
        before = example()["state"]
        after = project(before, BUY)
        blank = dict(before, shop=after["shop"])
        for i, s in enumerate([before, blank, blank, after, None, after], 1):
            event = a.advance(frame(i, s))
            self.assertEqual(event["status"], "wait")
            self.assertNotIn("command", event)
        self.assertEqual(a.advance(frame(8, after))["stable"], 1)
        self.assertEqual(a.advance(frame(9, after))["command"], XP)
        result = a.advance()
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["state"], after)
        self.assertEqual(result["unconfirmed"]["op"], "xp")

    def test_old_frame_is_terminal_and_does_not_confirm(self):
        a = controller_for(BUY)
        a.advance()
        after = project(example()["state"], BUY)
        a.advance(frame(1, after))
        out = a.advance(frame(1, after))
        self.assertEqual(out["status"], "blocked")
        self.assertEqual(out["log"], [])
        self.assertEqual(a.advance(frame(2, after)), out)

    def test_phase_change_expiry_and_stop(self):
        s = example()["state"]
        for patch in [
            dict(phase="combat"),
            dict(round="4-1"),
            dict(hp=0),
            dict(stale=True),
            dict(stop_requested=True),
            dict(rev=500),
            dict(game="JCC"),
        ]:
            a = controller_for(BUY)
            a.advance()
            result = a.advance(frame(1, dict(s, **patch)))
            self.assertEqual(result["status"], "blocked")
            self.assertEqual(result["state"], s)
        a = controller_for(BUY)
        a.advance()
        a.session.started -= 10**12
        self.assertEqual(a.advance(frame(1, None))["status"], "blocked")
        a = controller_for(BUY)
        a.advance()
        self.assertEqual(a.advance(dict(stop=True))["status"], "stopped")

    def test_two_good_shop_frames_alone_cannot_certify_the_board(self):
        before = example()["state"]
        for after in [
            dict(project(before, BUY), pieces=before["pieces"]),
            dict(project(before, BUY), gold=31),
            dict(project(before, BUY), shop=["-"] * 5),
        ]:
            a = controller_for(BUY, XP)
            a.advance()
            a.advance(frame(1, after))
            out = a.advance(frame(2, after))
            self.assertEqual(out["status"], "blocked")
            self.assertEqual(out["state"], before)

    def test_changed_shop_requires_debit_and_all_five_new_cards(self):
        s = example()["state"]
        a = controller_for(dict(op="roll"))
        a.advance()
        for i, obs in enumerate(
            [
                dict(s, gold=34),
                dict(s, shop=["凯南"] * 5),
                dict(s, gold=34, shop=["凯南"] * 4 + ["-"]),
            ]
        ):
            for j in (1, 2):
                self.assertEqual(a.advance(frame(2 * i + j, obs))["status"], "wait")
        new = dict(s, gold=34, shop=["凯南"] * 5)
        a.advance(frame(7, new))
        self.assertEqual(a.advance(frame(8, new))["status"], "done")

    def test_auto_choice_stops_before_inferring_effect(self):
        case = example("formation")
        del case["commands"]
        case["goal"]["choice_priority"] = {"augment": ["好事成双"]}
        out = run(case)
        self.assertEqual(out["status"], "stopped")
        self.assertEqual([r["command"]["op"] for r in out["log"]], ["choose"])

    def test_shop_audit_does_not_grant_control(self):
        root = Path(__file__).resolve().parents[1]
        for code, indices in [("B", [12]), ("E", [11, 44, 71, 80, 84])]:
            tape = json.loads(
                (root / "data/vision_s19/receipts" / (code + ".json")).read_text(encoding="utf-8")
            )
            out = audit(tape)
            self.assertEqual([r["frame"] for r in out["log"]], indices)
            self.assertNotIn("pieces", out["state"])
            with self.assertRaises(Guard):
                Controller(tape)
