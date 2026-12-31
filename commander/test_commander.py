import json
import unittest

from .core import Commander
from .replay import BASE, OUT, GAMES, run


def pair(stage, t, hp, **changes):
    row = dict(
        stage=stage,
        phase="prepare",
        hp=hp,
        status="accepted",
        gold=33,
        level=7,
        seconds=22,
        roles={},
        targets=[],
        shop=[],
    )
    row.update(changes)
    return [dict(row, t=i) for i in (t, t + 3)]


class Checks(unittest.TestCase):
    def setUp(self):
        self.c = Commander("x")
        self.start = pair("3-2", 1, 90) + pair("3-3", 61, 80)
        for row in self.start:
            self.c.observe(row)
        self.a = dict(
            game="x",
            id=self.c.plan["id"],
            at=64,
            advice="优先核对前排",
            stop="不确定就停",
        )

    def feed(self, *rows):
        for row in rows:
            self.c.observe(row)
        return self.c.events[-1]

    def test_wrong_game_duplicate_and_invalid(self):
        for args in (
            dict(game="y"),
            dict(id="?"),
            dict(at=63),
            dict(at=65),
            dict(jobs=["sell"]),
            dict(stop=""),
        ):
            self.assertFalse(self.c.reply(dict(self.a, **args)))
        self.assertTrue(self.c.reply(self.a))
        self.assertFalse(self.c.reply(self.a))

    def test_do_not_apply_with_new_lineup(self):
        self.c.reply(self.a)
        e = self.feed(*pair("3-5", 123, 76, level=8))
        self.assertEqual(e["source"], "本地规则")
        self.assertNotIn("优先核对前排", e["text"])

    def test_no_loss(self):
        self.assertEqual(self.feed(*pair("3-5", 122, 80))["kind"], "撤销")
        self.assertFalse(self.c.reply(self.a))

    def test_expiry(self):
        self.assertFalse(self.c.reply(self.a, now=215))
        e = self.feed(*pair("3-5", 215, 75))
        self.assertEqual(e["kind"], "缺测")
        self.assertIsNone(self.c.plan)

    def test_uncertain_frame_no_action(self):
        self.feed(*pair("3-5", 130, 63, status="hp_conflict"))
        self.feed(pair("3-5", 140, 70)[0], pair("3-5", 140, 60)[1])
        self.assertEqual(len(self.c.history), 2)
        e = self.feed(pair("3-5", 145, 65, phase="combat")[0])
        self.assertEqual(e["kind"], "撤销")

    def test_late_window(self):
        e = self.feed(*pair("3-5", 130, 76, seconds=4))
        self.assertEqual(e["kind"], "撤销")

    def test_between_frames(self):
        data = dict(game="x", samples=self.start + pair("3-5", 130, 76, gold=6))
        c, rejected = run(data, [dict(self.a, at=132), dict(self.a, at=134)])
        self.assertEqual(rejected, 1)
        self.assertEqual(c.events[-1]["source"], "会话意见")
        self.assertEqual(c.events[-1]["cap"], 0)

    def test_same_round_no_repeat(self):
        self.feed(*pair("3-3", 68, 70))
        self.assertEqual(len(self.c.history), 2)
        self.assertEqual(len(self.c.events), 1)

    def test_prefix_isolation(self):
        for game in GAMES:
            data = json.loads((OUT / (game + ".json")).read_text(encoding="utf-8"))
            full, _ = run(data)
            for e in full.events:
                if e["kind"] == "预案":
                    prefix, _ = run(data, until=e["t"])
                    self.assertEqual(prefix.events[-1], e)
                    self.assertTrue(
                        all(p["t"] <= e["t"] for p in e["request"]["memory"])
                    )

    def test_real_examples(self):
        opinions = json.loads((BASE / "opinions.json").read_text(encoding="utf-8"))
        for game in GAMES:
            data = json.loads((OUT / (game + ".json")).read_text(encoding="utf-8"))
            c, n = run(data, [a for a in opinions if a["game"] == game])
            self.assertEqual(n, 0)
            self.assertEqual(sum(e.get("source") == "会话意见" for e in c.events), 1)
            self.assertIsNone(c.plan)
            self.assertEqual(
                sum(e["kind"] == "预案" for e in c.events),
                sum(e["kind"] in ("撤销", "稳场复核", "紧急复核") for e in c.events),
            )
            for r in data["samples"]:
                if r["status"] == "accepted":
                    self.assertEqual(r["video"]["hp"], r["hp"])
                    self.assertLessEqual(abs(r["video"]["pts"] - r["t"]), 0.11)


if __name__ == "__main__":
    unittest.main()
