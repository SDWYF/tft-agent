"""Offline acceptance tests. Historical rates must never masquerade as game facts."""

from collections import Counter
from copy import deepcopy
from pathlib import Path
import unittest
from unittest.mock import patch

import kb

from .engine import CELLS
from .lineup_track import apply_intent, annotate_panel
from .meta_rank import _prior, _rank, catalog, shortlist
from .strategy_refs import VERSION
from .tactic_jobs import job_key, market


def tables():
    return catalog(str(kb.DB), kb.DB.stat().st_mtime_ns)


def demo(rid="pivot:swiftstriker-zeri", level=8):
    route = next(route for route in tables()["pivot"] if route.id == rid)
    units = sorted(route.board[level])
    return dict(
        mode="normal",
        set=19,
        patch=VERSION,
        own_board=True,
        stage="4-5",
        phase="prepare",
        level=level,
        health=80,
        gold=52,
        roster={k: dict(name=n, stars=2, gear=[]) for k, n in zip(CELLS, units)},
        shop=["-"] * 5,
        items=[],
        active_augments=["千刀万剐"],
    )


def leader(s):
    return shortlist(s)["pivot"][0]


class MetaRank(unittest.TestCase):
    def test_snapshot_and_sample_shrinkage(self):
        data = tables()
        self.assertEqual(
            {k: len(q) for k, q in data.items()}, {"tftez": 68, "pivot": 51}
        )
        self.assertEqual(sum(len(row.board) for row in data["pivot"]), 354)
        self.assertEqual(
            Counter(row.tier for row in data["tftez"]), dict(S=11, A=23, B=24, C=10)
        )
        strong = dict(top4_pct=60, avg_place=4.1, sample_count=500000)
        self.assertGreater(_prior(strong), _prior(dict(strong, sample_count=1000)))
        self.assertLess(_prior(dict(strong, top4_pct=30, avg_place=5)), 0)
        self.assertEqual(_prior(dict(strong, top4_pct=50, avg_place=4.5)), 0)

    def test_evidence_and_worker_integration(self):
        s = demo()
        old = deepcopy(s)
        q = apply_intent(s)
        self.assertEqual(s["route_id"], "pivot:swiftstriker-zeri")
        self.assertEqual(q["meta"]["adopted"], s["route_id"])
        self.assertIn("泽丽", s["plan"]["core"])
        self.assertEqual(s["plan"]["target_level"], 9)
        for k in ("gear", "market", "formation"):
            self.assertNotEqual(job_key(k, s), job_key(k, old))
        self.assertEqual(market(s)["book"]["guide"]["id"], s["route_id"])
        panel = {}
        annotate_panel(panel, q)
        self.assertIn("泽丽", panel["route"])
        self.assertIn("前四", panel["route"])
        self.assertIn("备选", panel["adapt"])

    def test_historical_and_mismatch_never_drive_strategy(self):
        s = demo()
        s.pop("patch")
        m = apply_intent(s)
        self.assertEqual(m["meta"]["status"], "historical")
        self.assertNotIn("route_id", s)
        panel = {}
        annotate_panel(panel, m)
        self.assertIn("历史", panel["route"])
        s["patch"] = "other"
        self.assertEqual(apply_intent(s)["meta"], dict(status="mismatch"))
        self.assertNotIn("route_id", s)
        for flag in [
            dict(mode="trial"),
            dict(set=18),
            dict(own_board=False),
            dict(health=0),
        ]:
            self.assertFalse(apply_intent(dict(s, **flag)))

    def test_ambiguity_and_human_override(self):
        s = demo()
        s["plan"] = {"core": ["凯尔"]}
        m = apply_intent(s)
        self.assertEqual(m["focus"], ["凯尔"])
        self.assertNotIn("route_id", s)
        p = {"route": "人工方向"}
        annotate_panel(p, m)
        self.assertEqual(p["route"], "人工方向")
        self.assertEqual(shortlist(dict(s, health=None))["status"], "weak")
        self.assertEqual(shortlist(dict(s, own_board=None))["status"], "weak")
        s["roster"]["b1"] = dict(name="?", stars=1, gear=[])
        self.assertEqual(shortlist(s)["status"], "unavailable")

    def test_reused_frame_cannot_freeze_old_route(self):
        s = demo()
        apply_intent(s)
        self.assertIn("route_id", s)
        s.update(roster={}, phase="unknown")
        self.assertFalse(apply_intent(s))
        self.assertFalse(set(s).intersection({"route_id", "plan", "lineup_focus"}))

    def test_distinguish_level_board_carry_unlock_and_bench(self):
        s = demo("pivot:true-damage-senna-reroll")
        cell = next(k for k, p in s["roster"].items() if p["name"] == "亚索")
        y = s["roster"].pop(cell)
        self.assertIn("亚索", leader(s)["pending"])
        s["shop"][0] = "亚索"
        self.assertIn("亚索", leader(s)["missing"])
        self.assertIn("亚索", leader(s)["on_sale"])
        self.assertNotIn("亚索", leader(s)["pending"])
        s["gold"] = 0
        self.assertNotIn("亚索", leader(s)["on_sale"])
        s["shop"][0] = "-"
        s["roster"]["b1"] = y
        self.assertNotIn("亚索", leader(s)["missing"])
        self.assertNotIn("亚索", leader(s)["pending"])

    def test_same_augment_only_counts_after_choice(self):
        s = demo()
        row = leader(s)
        self.assertEqual(row["perks"], ["千刀万剐"])
        s.update(active_augments=[], offers=["千刀万剐"])
        compare = leader(s)
        self.assertEqual(compare["perks"], [])
        self.assertGreater(row["augment"]["bonus"], 0)
        self.assertAlmostEqual(
            row["score"] - compare["score"], 3 + row["augment"]["bonus"]
        )
        s.update(emblems={"迅击鼓手": 1})
        self.assertEqual(leader(s)["emblems"], ["迅击鼓手"])

    def test_opponents_and_pressure_expire(self):
        s = demo()
        opponent = dict(id="r2", health=10, age_ms=3000, traits={"迅击鼓手": 3})
        before = leader(s)
        s.update(
            rivals=[opponent] * 2
            + [dict(opponent, id="r3", age_ms=90001), dict(opponent, id="r4", health=0)]
        )
        after = leader(s)
        self.assertEqual(after["rivals"], 1)
        self.assertAlmostEqual(before["score"] - after["score"], 2)
        s.update(health=33, recent_loss=20, loss_age_ms=4000)
        self.assertTrue(shortlist(s)["urgent"])
        s["loss_age_ms"] = 46000
        self.assertFalse(shortlist(s)["urgent"])

    def test_item_candidates_share_components(self):
        s = demo()
        s["items"] = ["暴风大剑", "拳套", "反曲之弓"]
        self.assertEqual(leader(s)["builds"], 1)
        s["items"].append("拳套")
        self.assertEqual(leader(s)["builds"], 2)
        s["items"] = []
        piece = next(v for v in s["roster"].values() if v["name"] == "泽丽")
        piece["gear"] = ["无尽之刃"]
        self.assertEqual(leader(s)["equipped"], 1)

    def test_cheap_reroll_target_only_on_evidence(self):
        s = demo("pivot:true-damage-senna-reroll", 6)
        apply_intent(s)
        self.assertTrue(s["plan"]["reroll"])
        self.assertEqual(s["plan"]["core"], ["赛娜"])
        s["health"] = 6
        apply_intent(s)
        self.assertFalse(s["plan"].get("reroll"))

    def test_cache_never_leaks_mutation_or_mixes_stale_patch(self):
        s = demo()
        item = leader(s)
        item["stats"]["sample_count"] = 0
        hit = _rank.cache_info().hits
        self.assertGreater(leader(dict(s, seconds_left=11))["stats"]["sample_count"], 0)
        self.assertGreater(_rank.cache_info().hits, hit)
        with patch.object(kb, "DB", Path("work") / "missing-path-not-created.sqlite"):
            self.assertEqual(shortlist(s)["status"], "unavailable")
