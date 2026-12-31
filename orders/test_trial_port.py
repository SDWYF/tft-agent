"""No input. Test live-transition edge cases with fixtures from the trial."""

from copy import deepcopy
from unittest import TestCase
from .action_batch import compile_batch
from .duplex_executor import _market
from .trial_sequence_check import initial_case, replay
from .rolling_plan import transition
from .audit_trial_port import D
from .trial_port import trial_start, selected_square
from vision.frames import load


class TrialChecks(TestCase):
    def test_three_explicit_groups(self):
        result = replay()
        self.assertEqual(result["confirmed"], 18)
        for i in (5, 11):
            self.assertEqual(
                result["checks"][i]["events"][:2], ["confirmed", "accepted"]
            )

    def test_trial_mode_required(self):
        q, s, _ = initial_case()
        for change in (
            dict(mode="normal"),
            dict(button=False),
            dict(verify_arrival=False),
        ):
            with self.assertRaises(ValueError):
                compile_batch(dict(s, **change), q)

    def test_check_last_step_before_sale(self):
        q, s, _ = initial_case()
        q["then"][-1][-1]["item"] = "反曲之弓"
        with self.assertRaises(ValueError):
            compile_batch(s, q)
        self.assertIn("b4", s["roster"])

    def test_cannot_append_unbounded_steps(self):
        q, s, _ = initial_case()
        q["then"].append(q["steps"])
        with self.assertRaises(ValueError):
            compile_batch(s, q)

    def test_reject_unproven_recipe_or_strip(self):
        _, s, _ = initial_case()
        for name in ("金制装备拆卸器", "锁子甲"):
            x = deepcopy(s)
            if name == "锁子甲":
                x["roster"]["r1c2"]["gear"] = ["暴风大剑"]
            with self.assertRaises(ValueError):
                compile_batch(
                    x,
                    dict(
                        id="x",
                        steps=[
                            dict(kind="equip", name="俄洛伊", pos="r1c2", item=name)
                        ],
                    ),
                )

    def test_gold_and_arrival_separate(self):
        q, s, _ = initial_case()
        p = compile_batch(s, q)
        old = transition(s, p[0][1])
        j = p[1][1]
        after = transition(old, j)
        self.assertIsNone(_market(old, dict(after, roster=old["roster"]), j))
        self.assertEqual(_market(old, after, j), ("confirmed", "shop_gold_bench"))

    def test_no_false_trial_for_settlement(self):
        import cv2

        self.assertTrue(trial_start(load(D / "start.png")))
        self.assertFalse(
            trial_start(
                cv2.resize(load(D.parent / "port02" / "probe.jpg"), (2048, 1152))
            )
        )

    def test_exclude_coin_glow(self):
        f = load(D / "B4-pick0.jpg")
        self.assertEqual(selected_square(f, {"r1c4", "r4c4", "b1", "b2", "b3"}), "b2")

    def test_late_gear_evidence_does_not_repeat_a_drag(self):
        import cv2
        from unittest.mock import Mock, patch
        from .trial_port import reconcile_release
        from .audit_trial_port import lines, read
        from .board_vision import layout
        from .game_gear import inventory
        import types

        video = cv2.VideoCapture(str(D / "test.mkv"))
        self.addCleanup(video.release)
        device = lines("device.jsonl")

        def frame(t):
            video.set(cv2.CAP_PROP_POS_FRAMES, round(t * 30))
            ok, f = video.read()
            self.assertTrue(ok)
            return f

        for bid, observed_late in [
            ("C3", True),
            ("C4", True),
            ("D1", False),
            ("D3", True),
        ]:
            with self.subTest(bid=bid):
                dev = [r for r in device if r["batch"] == bid]
                job = [r["job"] for r in dev if r["event"] == "begin"][-1]
                t = [r["at"] for r in dev if r["event"] == "press"][-1] - read(
                    "test.json"
                )["start"]
                orig = frame(t - 0.1)
                # Exact tray order prior to this particular interrupted drag.
                items = inventory(layout(orig))
                base = dict(
                    level=3,
                    gold=3,
                    items=items,
                    roster={
                        job["pos"]: dict(
                            name=job["name"], stars=1, gear=job["expected_gear"]
                        )
                    },
                )
                expected = deepcopy(base)
                expected["roster"][job["pos"]]["gear"] = []
                expected["items"] += job["expected_gear"]
                p = types.SimpleNamespace(
                    released=True,
                    dragging=False,
                    released_step=job["batch_step"],
                    before_image=orig,
                    event=Mock(),
                )
                m = types.SimpleNamespace(
                    w=types.SimpleNamespace(last_frame=t), check_run=Mock(), keep=Mock()
                )
                post = iter(frame(t + x) for x in (1.15, 1.28, 1.40, 1.53, 1.61))

                def read_frame(_):
                    try:
                        m.raw = next(post)
                    except StopIteration:
                        raise ValueError("end of observations")
                    m.w.last_frame += 0.09

                m.read = read_frame

                def obs(m, roster, stage):
                    return dict(
                        base,
                        roster=roster,
                        items=inventory(layout(m.raw)),
                        roster_verified=True,
                        focused=True,
                        own_board=True,
                        health=3,
                        selected=False,
                    )

                with patch("orders.trial_port.observed", side_effect=obs):
                    outcome = reconcile_release(m, p, (job, expected, base), "1-3")
                self.assertEqual(outcome, observed_late)
                self.assertEqual(m.keep.call_count, int(observed_late))
