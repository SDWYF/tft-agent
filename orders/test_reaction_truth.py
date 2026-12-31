"""Independent unit and counterexample tests. Media not required for scoring."""

from copy import deepcopy
import unittest

from .reaction_truth import clips, score, holdout


class TruthTests(unittest.TestCase):
    def test_coverage_and_fresh_copies(self):
        rows = clips()
        self.assertEqual((len(rows), sum(c["duration"] for c in rows)), (9, 48))
        self.assertEqual(sum(len(c["expected"]) for c in rows), 16)
        self.assertEqual(sum(not c["expected"] for c in rows), 3)
        self.assertTrue(
            {("R1", 83, 6), ("R1", 1053, 6), ("T1", 645, 6)}
            <= {(c["game"], c["start"], c["duration"]) for c in rows}
        )
        for c in rows:
            self.assertEqual(
                score(c, list(reversed(c["expected"])))["tp"], len(c["expected"])
            )
            for e in c["expected"]:
                self.assertLessEqual(c["start"], e["time_s"])
                self.assertLess(e["time_s"], c["start"] + c["duration"])
        rows[0]["expected"][0]["slot"] = 9
        self.assertEqual(clips()[0]["expected"][0]["slot"], 1)

    def test_no_purchase_even_if_gold_drops(self):
        for c in clips():
            if not c["expected"]:
                result = score(c, [])
                self.assertEqual((result["tp"], result["fp"], result["fn"]), (0, 0, 0))
                self.assertIsNone(result["recall"])
                self.assertIsNone(result["precision"])
        c = next(c for c in clips() if c["start"] == 595)
        r = score(c, [dict(time_s=596.883, slot=5, name="塔里克", gold=46)])
        self.assertEqual((r["tp"], r["fp"], r["fn"]), (0, 1, 0))

    def test_wrong_slot_same_champion_and_altered_fields(self):
        c = clips()[1]
        e = c["expected"][0]
        self.assertEqual(e["slot"], 3)
        for delta in [
            dict(slot=4),
            dict(gold=66),
            dict(name="佐伊"),
            dict(time_s=2.65),
            dict(time_s=e["time_s"] + 0.36),
        ]:
            r = score(c, [dict(e, **delta)])
            self.assertEqual((r["tp"], r["fp"], r["fn"]), (0, 1, 1))

    def test_duplicate_matches_closest_receipt(self):
        c = clips()[1]
        e = c["expected"][0]
        guesses = [
            dict(e, time_s=e["time_s"] + 0.2),
            dict(e, time_s=e["time_s"] + 0.03),
        ]
        before = deepcopy(guesses)
        found = score(c, guesses)
        self.assertEqual((found["tp"], found["fp"], found["fn"]), (1, 1, 0))
        self.assertEqual(found["matches"][0]["observed_index"], 1)
        self.assertEqual(guesses, before)

    def test_one_to_one_across_nearby_identical_events(self):
        e = dict(time_s=1.0, name="凯南", slot=5, gold=0)
        c = dict(start=0, duration=2, expected=[e, dict(e, time_s=1.35)])
        # Matching the first truth to the nearest would leave the second unmatched.
        found = score(c, [dict(e, time_s=1.02), dict(e, time_s=0.75)])
        self.assertEqual((found["tp"], found["fp"], found["fn"]), (2, 0, 0))

    def test_bad_and_out_of_range_predictions_count(self):
        e = dict(time_s=1.95, name="凯南", slot=5, gold=0)
        c = dict(start=1, duration=1, expected=[e])
        found = score(
            c,
            [
                {},
                dict(e, time_s=float("nan")),
                dict(e, time_s=2.0),
                dict(e, gold=False),
            ],
        )
        self.assertEqual((found["tp"], found["fp"], found["fn"]), (0, 4, 1))
        with self.assertRaises(ValueError):
            score(c, [], -1)

    def test_boundary_and_repeated_portraits(self):
        c = next(r for r in clips() if r["start"] == 121)
        self.assertEqual([e["slot"] for e in c["expected"]], [4, 5])
        self.assertEqual([e["name"] for e in c["expected"]], ["凯南", "凯南"])
        e = c["expected"][0]
        r = score(c, [dict(e, time_s=e["time_s"] + 0.35)])
        self.assertEqual((r["tp"], r["fp"], r["fn"]), (1, 0, 1))
        self.assertEqual(r["recall"], 0.5)


class SeparateHoldoutTests(unittest.TestCase):
    def test_holdout_count_sources_and_time(self):
        rows = holdout()
        self.assertEqual(len(rows), 4)
        self.assertEqual(sum(c["duration"] for c in rows), 20)
        self.assertEqual(sum(len(c["expected"]) for c in rows), 6)
        self.assertEqual(sum(not c["expected"] for c in rows), 2)
        self.assertFalse({c["source"] for c in clips()} & {c["source"] for c in rows})
        for c in rows:
            self.assertEqual(set(c), set(clips()[0]))
            self.assertTrue(c["source"].endswith(c["game"] + ".mp4"))
            self.assertEqual(score(c, c["expected"])["tp"], len(c["expected"]))
        rows[1]["expected"].clear()
        self.assertEqual(len(holdout()[1]["expected"]), 2)
        self.assertEqual(len(clips()), 9)

    def test_holdout_positives_and_negatives(self):
        first, pair, obscured, four = holdout()
        self.assertEqual([e["gold"] for e in pair["expected"]], [51, 49])
        self.assertEqual([e["slot"] for e in four["expected"]], [1, 2, 5, 3])
        self.assertEqual(score(four, four["expected"][1:])["fn"], 1)
        for c in (first, obscured):
            false_buy = dict(time_s=c["start"] + 1, slot=3, name="卡尔萨斯", gold=49)
            self.assertEqual(score(c, [false_buy])["fp"], 1)


if __name__ == "__main__":
    unittest.main()
