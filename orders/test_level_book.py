"""Exhaustive local snapshot contracts."""

from unittest import TestCase
from .engine import CELLS, ITEMS, UNITS
from .level_book import NOTES, REQUIRES, export_book, get_level, current_goals
from .route_guide import guide, book
from .route_windows import actionable_guide
from .specialists import cards
from .background_control import context, compile_plan
from .test_background_control import sample, answer


class LevelTests(TestCase):
    def test_population_matrix(self):
        data = export_book()
        self.assertEqual([r["rank"] for r in data["routes"]], list(range(1, 21)))
        for r in data["routes"]:
            rid = r["id"]
            prev = set()
            self.assertEqual(len(r["stages"]), 10)
            for lv, t in enumerate(r["stages"], 1):
                with self.subTest(rid=rid, lv=lv):
                    board = t["positions"]
                    self.assertEqual(len(board), lv)
                    self.assertEqual(len(set(board.values())), lv)
                    self.assertEqual({u["name"]: u["pos"] for u in t["units"]}, board)
                    self.assertEqual(set(t["added"]), set(board) - prev)
                    self.assertEqual(set(t["removed"]), prev - set(board))
                    self.assertEqual(guide(rid, lv)["positions"], board)
                    if lv >= 9:
                        self.assertTrue(set(book()[0][rid]["units"]) <= board.keys())
                    if lv == 4:
                        self.assertEqual(set(board), set(r["opener"]))
                    alt = set()
                    for u in t["units"]:
                        n = u["name"]
                        self.assertIn(u["pos"], CELLS)
                        self.assertEqual(u["cost"], UNITS[n]["cost"])
                        self.assertTrue(1 <= u["stars"] <= u["star_cap"] <= 3)
                        self.assertTrue(1 <= len(u["gear"]) <= 3)
                        self.assertTrue(
                            all(
                                g in ITEMS and not g.endswith("纹章") for g in u["gear"]
                            )
                        )
                        self.assertTrue(u["gear_source"] and u["slot_source"])
                        if UNITS[n]["unlock"]:
                            self.assertTrue(u["condition"])
                            self.assertIn(u["alternate"], UNITS)
                            self.assertNotIn(u["alternate"], alt | set(board))
                            self.assertFalse(UNITS[u["alternate"]]["unlock"])
                            alt.add(u["alternate"])
                        if u["policy"] == "主坦":
                            self.assertEqual(u["pos"][1], "1")
                        if u["policy"] == "主C" and UNITS[n]["stats"]["range"] >= 3:
                            self.assertEqual(u["pos"][1], "4")
                    prev = set(board)

    def test_compiled_all_routes_and_hero_augments(self):
        for rid, n in NOTES.items():
            s = sample(rid)
            if rid in REQUIRES:
                self.assertNotIn(rid, cards(s))
                s.update(augments=[REQUIRES[rid]])
            s["confirmed_route"] = rid
            b = context(s, {}, [])
            plan, _ = compile_plan(b, answer(b), s, 1)
            self.assertEqual((plan["route_id"], b["搜牌等级"]), (rid, n["level"]))
            self.assertIn(n["core"][0], plan["shop"]["must_buy"])
            self.assertEqual(len(b["本级站位与星级"]), s["level"])
            if rid == "tftez:431030":
                self.assertNotIn("希瓦娜", b["目标星级"])

    def test_unavailable_singer_and_cache(self):
        rid = "tftez:431005"
        g = guide(rid, 6)
        now = actionable_guide({"stage": "3-1"}, g)
        self.assertNotIn("萨勒芬妮", now["level_plan"]["positions"])
        self.assertIn("萨勒芬妮", get_level(rid, 6)["positions"])
        s = sample(rid)
        s["roster"] = {k: p for k, p in s["roster"].items() if p["name"] != "萨勒芬妮"}
        s.update(confirmed_route=rid, shop=["-"] * 5)
        b = context(s, {}, [])
        for k in ("本级站位与星级", "目标星级", "可选补位", "候选主力", "主装"):
            self.assertNotIn("萨勒芬妮", b[k])
        self.assertFalse(get_level(rid, 11))

    def test_bridge_budget(self):
        g = guide("tftez:431007", 4)
        roster = {"r4c1": dict(name="吉格斯")}
        early = current_goals(g["level_plan"], g["items"], roster)
        self.assertIn("鬼索的狂暴之刃", early["吉格斯"])
        self.assertNotIn("凯尔", early)
        roster["r4c7"] = dict(name="凯尔")
        late = current_goals(g["level_plan"], g["items"], roster)
        self.assertEqual(early["吉格斯"], late["凯尔"])
        self.assertNotIn("舞者纹章", late["凯尔"])
