"""Regression checks at the Python and JSON command boundaries. Offline only."""
from collections import Counter
from copy import deepcopy
from itertools import product
import json
from pathlib import Path
import subprocess
import sys
import unittest

from .engine import Guard, Session, run
from .receipt import buy_receipt
from .test_orders import BUY, ROLL, XP, example


ROOT = Path(__file__).resolve().parents[1]


def invoke(raw, *flags):
    return subprocess.run(
        [sys.executable, "-X", "utf8", "-B", "-m", "orders", "run", "-", *flags],
        cwd=ROOT, input=raw, capture_output=True, encoding="utf-8", timeout=15,
    )


class SafetyTests(unittest.TestCase):
    def assert_rejected_before_spend(self, task):
        original = deepcopy(task)
        try:
            result = run(task)
        except Guard:
            self.assertEqual(task, original)
            return
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["log"], [])
        self.assertEqual(result["state"]["gold"], original["state"]["gold"])
        self.assertEqual(result["state"]["rev"], original["state"]["rev"])
        self.assertEqual(task, original)

    def test_misspelled_stop_cannot_launch_auto(self):
        task = example()
        del task["commands"]
        task["command"] = [{"op": "stop"}]
        self.assert_rejected_before_spend(task)

    def test_misspelled_floor_cannot_remove_budget(self):
        task = example()
        del task["goal"]["floor"]
        task["goal"]["floot"] = 35
        self.assert_rejected_before_spend(task)

    def test_check_static_parameters_before_action_one(self):
        for bad in (dict(op="lock", locked="false"), dict(op="level_to", level=True),
                    dict(op="roll_for", targets={"纳尔": 1}, max_rolls=False),
                    dict(op="roll_for", targets={"纳尔": 0}, max_rolls=1),
                    dict(op="sell", src="b1", name="纳尔", stars=True),
                    dict(BUY, slot=6)):
            with self.subTest(command=bad):
                self.assert_rejected_before_spend(dict(example(), commands=[BUY, bad]))

    def test_public_action_cannot_bypass_guards(self):
        for meta in (dict(rev=999), dict(round="9-7"), dict(id="used")):
            with self.subTest(meta=meta):
                actor = Session(example())
                actor.dispatch(dict(XP, id="used"))
                state, log = deepcopy(actor.state), deepcopy(actor.log)
                action = getattr(actor, "act", actor.dispatch)
                try:
                    action(dict(XP, **meta))
                except Guard:
                    pass
                self.assertEqual(actor.state, state)
                self.assertEqual(actor.log, log)

    def test_round_roll_limit_already_consumed(self):
        task = example()
        task["state"]["rolls"] = task["goal"]["max_rolls"]
        for command in (ROLL, dict(op="roll_for", targets={"纳尔": 1}, max_rolls=1)):
            with self.subTest(command=command):
                self.assert_rejected_before_spend(dict(task, commands=[command]))

    def test_last_round_roll_uses_first_unseen_shop_once(self):
        task = example()
        task["state"]["rolls"] = task["goal"]["max_rolls"] - 1
        result = run(dict(task, commands=[ROLL, ROLL]))
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(len(result["log"]), 1)
        self.assertEqual(result["state"]["rolls"], task["goal"]["max_rolls"])
        self.assertEqual(result["state"]["shop"], task["shops"][0])
        self.assertEqual(result["state"]["gold"], 34)

    def test_trace_cli_handles_rejected_pieces(self):
        for pieces in ([1], {"b1": None}, {"b1": {"name": "纳尔"}}):
            with self.subTest(pieces=pieces):
                task = example()
                task["state"]["pieces"] = pieces
                proc = invoke(json.dumps(task, ensure_ascii=False), "--trace")
                self.assertEqual(proc.returncode, 2, proc.stderr)
                self.assertIn("blocked", proc.stdout)
                self.assertNotIn("Traceback", proc.stderr)

    def test_receipt_exhaustive_confirmation(self):
        # Duplicate names make an empty non-target slot easy to confuse with the target.
        before = ["凯隐", "凯隐", "纳尔", "-", "佐伊"]
        counts = Counter()
        for slot, cost, gold, stable in product(range(1, 6), (1, 2), (None, 0, 1, 2, 3, 4), range(4)):
            expected_shop = tuple(before[:slot-1] + ["-"] + before[slot:])
            can_confirm = stable >= 2 and gold == 3-cost and before[slot-1] != "-"
            for shop in product(("凯隐", "纳尔", "-", "佐伊", "?"), repeat=5):
                verdict = buy_receipt(3, cost, before, slot, gold, list(shop), stable)
                counts[verdict] += 1
                if (verdict == "confirmed") != (can_confirm and shop == expected_shop):
                    self.fail((slot, cost, gold, stable, shop, verdict))
        self.assertEqual(sum(counts.values()), 750_000)
        self.assertEqual(counts["confirmed"], 16)
        self.assertEqual(set(counts), {"wait", "confirmed", "conflict"})

    def test_session_execute_keeps_declared_commands(self):
        for commands in ([], [{"op": "stop"}], [BUY], None):
            with self.subTest(commands=commands):
                task = dict(example(), commands=commands)
                try:
                    direct = Session(task).execute()
                except Guard:
                    if commands is not None:
                        raise
                    continue
                if commands is None:
                    self.assertEqual(direct["status"], "blocked")
                    self.assertEqual(direct["log"], [])
                    self.assertEqual(direct["state"]["gold"], 36)
                else:
                    self.assertEqual(direct, run(task))
                    self.assertEqual(len(direct["log"]), 1 if commands == [BUY] else 0)

    def test_missing_trust_or_resource_fields(self):
        for field in ("game", "confirmed", "locked", "rolls"):
            with self.subTest(field=field):
                task = example()
                del task["state"][field]
                self.assert_rejected_before_spend(task)

    def test_malformed_observation_flags(self):
        for patch in (dict(stop_requested=None), dict(stale=None), dict(stale=0),
                      dict(unknowns={}), dict(unknowns=False), dict(confirmed=1)):
            with self.subTest(patch=patch):
                task = example()
                task["state"].update(patch)
                self.assert_rejected_before_spend(task)

    def test_cli_rejects_duplicate_keys_at_all_depths(self):
        raw = json.dumps(dict(example(), commands=[BUY]), ensure_ascii=False)
        for field, extra in (("commands", '[{"op":"stop"}]'), ("floor", "35"), ("slot", "3")):
            with self.subTest(field=field):
                key = f'"{field}":'
                self.assertEqual(raw.count(key), 1)
                proc = invoke(raw.replace(key, f"{key}{extra},{key}"))
                self.assertEqual(proc.returncode, 2, proc.stderr)
                output = json.loads(proc.stdout)
                self.assertEqual(output["status"], "blocked")
                self.assertFalse(output.get("log"))
                self.assertNotIn("Traceback", proc.stderr)

    def test_unknown_shop_placeholders_cannot_confirm(self):
        for marker in ("？", "unknown", "未识别"):
            with self.subTest(marker=marker):
                before = [marker, "凯隐", "纳尔", "凯隐", "凯隐"]
                after = ["-", *before[1:]]
                self.assertEqual(buy_receipt(11, 1, before, 1, 10, after, 2), "wait")
                before[0] = "佐伊"
                before[1] = after[1] = marker
                self.assertEqual(buy_receipt(11, 1, before, 1, 10, after, 2), "wait")
