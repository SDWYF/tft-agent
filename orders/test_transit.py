"""No desktop inputs. Selective identity checks and pre-budgeted walking."""

from unittest import TestCase
from copy import deepcopy
from .roster_receipts import review, buy_delta
from .transit import resolve, receipt, safe, choose_path, validate
from .engine import UNITS


class LedgerAndTransit(TestCase):
    def setUp(self):
        self.roster = {
            k: dict(name=n, stars=1, gear=[])
            for k, n in [("b3", "妮蔻"), ("b4", "妮蔻"), ("r4c4", "佐伊")]
        }
        self.before = dict(
            button=True,
            round="1-3",
            loc=dict.fromkeys(self.roster),
            shop=["-", "-", "妮蔻", "-", "-"],
            gold=1,
            xp=0,
            level=3,
        )
        self.after = deepcopy(self.before)
        self.after["shop"][2] = "-"
        self.after["gold"] = 0
        self.after["loc"].pop("b4")

    def test_stable_known_no_rechecks(self):
        s = review(self.roster, self.roster)
        self.assertEqual(s["check"], [])
        self.assertEqual(len(s["reuse"]), 3)
        self.assertFalse(review(self.roster, [], stable=False)["missing"])

    def test_only_new_stable_or_conflicted(self):
        visible = list(self.roster) + ["b7"]
        self.assertEqual(
            review(self.roster, visible, previous=self.roster)["check"], []
        )
        self.assertEqual(
            review(self.roster, visible, previous=visible)["check"], ["b7"]
        )
        self.assertEqual(
            review(self.roster, visible, requested=["r4c4"], conflicts=["r4c4"])[
                "check"
            ],
            ["r4c4"],
        )

    def test_clean_merge_during_income(self):
        s = buy_delta(self.roster, self.before, dict(self.after, gold=3), 3, "妮蔻")
        self.assertEqual((s["cell"], s["stars"]), ("b3", 2))
        self.assertEqual(self.roster["b3"]["stars"], 1)

    def test_block_uncertain_merge(self):
        self.assertIsNone(
            buy_delta(
                self.roster, self.before, dict(self.after, round="1-4"), 3, "妮蔻"
            )
        )
        self.assertIsNone(
            buy_delta(
                self.roster,
                self.before,
                dict(self.after, loc={"b6": 0, "r4c4": 0}),
                3,
                "妮蔻",
            )
        )
        self.roster["b4"]["gear"] = ["锁子甲"]
        self.assertIsNone(buy_delta(self.roster, self.before, self.after, 3, "妮蔻"))

    def test_gold_reserve_and_protection(self):
        self.assertIsNone(resolve(dict(op="roll"), self.before, self.roster, 0))
        s = dict(self.before, gold=4)
        self.assertIsNone(resolve(dict(op="xp"), s, self.roster, 1))
        self.assertIsNone(resolve(dict(op="roll", protect=["妮蔻"]), s, self.roster, 0))
        self.assertEqual(
            resolve(dict(op="star", names=["妮蔻"]), s, self.roster, 0)["slot"], 3
        )

    def test_unknown_different_slot_not_blocking(self):
        s = dict(self.before, shop=["-", "-", "妮蔻", "-", "?"])
        after = dict(self.after, shop=["-", "-", "-", "-", "?"])
        cmd = resolve(dict(op="star", names=["妮蔻"]), s, self.roster, 0)
        self.assertEqual(receipt(cmd, self.roster, s, after, 0, 0)["stars"], 2)
        self.assertIsNone(resolve(dict(op="roll"), dict(s, gold=10), self.roster, 0))

    def test_roll_reveals_new_uncertain_champion(self):
        a = dict(
            self.before, shop=["古拉加斯", "伊莉丝", "瑟提", "斯维因", "吉格斯"], gold=3
        )
        b = dict(a, shop=["布隆", "芸阿娜", "凯南", "瑟提", "?"])
        self.assertTrue(all(x in UNITS for x in b["shop"][:4]))
        cmd = dict(op="roll", cost=2)
        self.assertEqual(receipt(cmd, self.roster, a, b, 0, 0)["kind"], "new_shop")
        self.assertIsNone(
            receipt(cmd, self.roster, a, dict(b, shop=a["shop"][:4] + ["?"]), 0, 0)
        )

    def test_safe_top_sweep(self):
        scan = dict(
            avatar=[1388, 560],
            drops=[dict(x=1298, y=158, kind="blue")],
            obstacles=[[1185, 157, 75], [1194, 210, 73]],
        )
        path = choose_path(None, None, scan)
        self.assertEqual(len(path), 2)
        self.assertTrue(all(safe(p, scan) for p in path))
        self.assertLess(min(p[0] for p in path), 1298)
        self.assertGreater(max(p[0] for p in path), 1298)

    def test_excludes_unbounded_or_conflicting_orders(self):
        for arg in (
            dict(tasks=[dict(op="xp")] * 9),
            dict(tasks=[dict(op="sell")]),
            dict(path=[[1, 2]] * 5),
        ):
            with self.assertRaises(ValueError):
                validate(dict(transit=arg))
