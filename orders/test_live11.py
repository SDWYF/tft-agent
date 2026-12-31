"""Offline checks for ordinary-game transitions in the tenth recording."""

from unittest import TestCase
from .test_market_lane import setup_market, piece
from .market_lane import resolve, snapshot
from .route_windows import windows, actionable_guide
from .route_guide import guide
from .round_coach import purchase_table
from .duplex import DuplexSession
from .standard_port import valid, after_gear_failure, compile_order


class OrdinaryTransitions(TestCase):
    def test_deadline_follows_guide_without_mutating_catalog(self):
        route = guide("tftez:431005", 4)
        s = dict(stage="2-3", roster={}, confirmed_rolls={"2-2": 2})
        note = windows(s, route["units"])[0]
        self.assertEqual(
            (note["remaining"], note["deadline"], note["client_verified"]),
            (2, "2-4", False),
        )
        s["stage"] = "2-5"
        s["confirmed_rolls"]["2-5"] = 4
        copy = actionable_guide(s, route)
        self.assertNotIn("萨勒芬妮", copy["units"])
        self.assertIn("萨勒芬妮", route["units"])
        self.assertNotIn("萨勒芬妮", copy["items"])
        self.assertEqual(purchase_table(s, ["萨勒芬妮"])["萨勒芬妮"]["priority"], 0)
        self.assertFalse(windows(dict(s, shop=["萨勒芬妮"]), route["units"]))
        self.assertFalse(windows(dict(s, seen_unlocks=["萨勒芬妮"]), route["units"]))
        self.assertFalse(windows(s, guide("tftez:431010", 4)["units"]))

    def test_only_spend_for_verified_count_and_available_cash(self):
        s, b = setup_market()
        b.update(core=[], economy=dict(decision="observe"))
        s.update(
            stage="2-3",
            phase="prepare",
            gold=28,
            level=4,
            roll_price=2,
            confirmed_route="tftez:431005",
            route_id="tftez:431005",
            confirmed_rolls={"2-2": 2},
        )

        def check(v):
            state = dict(s, **v)
            state["unlock_windows"] = windows(state, ["萨勒芬妮"])
            return resolve(
                state, dict(market_frame=snapshot(state, b)), [], 25, {"buy", "roll"}
            )["job"]

        self.assertIsNone(check({}))
        s.update(verified_unlock_rolls={"萨勒芬妮": 3})
        self.assertEqual(check({})["kind"], "roll")
        self.assertIsNone(check(dict(gold=26)))
        self.assertIsNone(check(dict(stage="2-4")))
        self.assertIsNone(check(dict(confirmed_rolls={"2-3": 3})))
        self.assertIsNone(check(dict(shop=["?"] * 5)))
        self.assertIsNone(check(dict(seconds_left=3)))

    def test_confirmed_guide_tracks_secondary_carry(self):
        s, _ = setup_market()
        s.update(
            stage="4-2",
            phase="prepare",
            level=7,
            confirmed_route="tftez:431010",
            roster_verified=True,
            roster=dict(
                r1c2=piece("伊芙琳", 2),
                b1=piece("伊芙琳", 2),
                b2=piece("伊芙琳"),
                r1c3=piece("奇亚娜", 2),
            ),
        )
        with DuplexSession() as d:
            r = d.intent(s)
            self.assertEqual(r["macro"]["control"]["focus"], "伊芙琳")
            self.assertFalse(s["macro_control"]["stop_chase"])
            self.assertEqual(s["macro_control"]["profile"], 7)
            s["roster"]["r1c2"]["stars"] = 3
            del s["roster"]["b1"], s["roster"]["b2"]
            self.assertTrue(d.intent(s)["macro"]["control"]["stop_chase"])

    def test_equipment_uncertainty_keeps_only_independent_deployment(self):
        s, _ = setup_market()
        s.update(
            phase="prepare",
            level=1,
            loc={"b7": (1, 1), "r1c6": (2, 2)},
            roster={"b7": piece("艾克", 2), "r1c6": piece("伊芙琳", 3)},
        )
        tail = ["f 12", "m b7 r2c2"]
        kept = after_gear_failure(tail, s, "r1c6")
        self.assertEqual(list(kept), ["f 12", "m b7 r2c2 艾克"])
        move = compile_order(kept[-1], s)
        self.assertFalse(valid(move, s))
        self.assertTrue(valid(move, dict(s, level=2)))
        self.assertFalse(valid(move, dict(s, level=2, roster={"b7": piece("凯南")})))
        self.assertEqual(list(after_gear_failure(tail, s, "b7")), ["f 12"])
        self.assertEqual(
            list(after_gear_failure(tail, dict(s, conflicts=["b7"]), "r1c6")), ["f 12"]
        )
        self.assertEqual(
            list(after_gear_failure(tail, dict(s, dummy_cells=["r2c2"]), "r1c6")),
            ["f 12"],
        )

    def test_scout_history_survives_restart_without_inheriting_input(self):
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        from pathlib import Path
        from .scout_lane import ScoutLane
        import json

        with TemporaryDirectory(dir=Path(__file__).resolve().parents[1] / "work") as td:
            lane = ScoutLane(Path(td))
            lane.token = 3
            lane.completed = 3
            lane.report(SimpleNamespace(competition={}), 12.3)
            lane.close()
            new = ScoutLane(Path(td))
            self.assertEqual((new.token, new.completed, new.active), (3, 3, False))
            self.assertEqual(
                json.loads((Path(td) / "scout_log.jsonl").read_text(encoding="utf-8"))[
                    "returned"
                ],
                3,
            )
            new.close()

    def test_dummy_is_not_a_move_destination(self):
        s, _ = setup_market()
        s.update(
            phase="prepare",
            dummy_cells=["r2c3"],
            loc={"b1": (1, 1)},
            roster={"b1": piece("凯南")},
        )
        self.assertFalse(valid(dict(kind="move", src="b1", dst="r2c3"), s))
        self.assertTrue(valid(dict(kind="move", src="b1", dst="r2c4"), s))
