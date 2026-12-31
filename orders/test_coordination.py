"""Deterministic cases on the same standard scheduler, no game access."""

from unittest import TestCase
from unittest.mock import Mock, patch
from threading import Event
from copy import deepcopy
import time
import numpy as np
from .standard_port import StandardPort, valid, match_receipt
from .avatar_lane import AvatarLane, PickupReader, miss
from .combat_window import Evidence, PhaseBridge
from .tactic_jobs import market, board, gear
from .duplex import DuplexSession
from .test_macro_plan import state
from .positioning import propose


def unit(n, stars=1, items=()):
    return dict(name=n, stars=stars, gear=list(items))


def data():
    s = state("伊泽瑞尔", 6)
    s.update(
        geometry_verified=True,
        phase="prepare",
        free_seats=["b4"],
        shop=["伊泽瑞尔", "-", "-", "-", "-"],
        tray_visible=True,
        normal_coordination=True,
        seconds_left=17,
        clock_raw=18,
        loc={"r4c2": (303, 251), "b3": (289, 312)},
        roster={"r4c2": unit("伊泽瑞尔", 2, ["女神之泪"]), "b3": unit("佐伊")},
        items=["暴风大剑"],
    )
    return s


def setup_lane(s):
    s.update(
        avatar=[540, 590],
        drops=[dict(x=878, y=500, kind="white")],
        drops_verified=True,
        ops={"loot": True},
        obstacles=[],
    )


class Coordination(TestCase):
    def setUp(self):
        self.s = data()
        self.e = Evidence()
        self.frame = np.random.default_rng(21).integers(
            0, 240, (1152, 2048, 3), dtype=np.uint8
        )
        self.port = StandardPort(Mock())
        self.addCleanup(self.port.close)
        self.port.enabled = set("buy sell equip loot position move".split())

    def evidence(self, phase="combat"):
        for t in (1, 1.12):
            self.e.update(self.s, self.frame, t)
        self.s.update(phase=phase)
        for t in (1.3, 1.42):
            self.e.update(self.s, self.frame, t)

    def test_phase_clock_reset(self):
        b = PhaseBridge()

        def see(p, n, t, stage="2-3"):
            return b.resolve(stage, p, n, t, clear=True, shop_visible=True)

        self.assertEqual(see("prepare", 5, 1), "prepare")
        self.assertEqual(see("unknown", 5, 220), "prepare")
        self.assertEqual(see("unknown", 3, 2010), "unknown")
        self.assertEqual(see("prepare", 1, 4000), "prepare")
        self.assertEqual(see("unknown", 29, 5680), "unknown")
        self.assertEqual(see("unknown", 29, 5800), "combat")
        self.assertEqual(see("unknown", 28, 6200), "combat")
        self.assertEqual(see("unknown", 26, 6300, "2-4"), "unknown")
        self.assertEqual(see("unknown", 20, 7000, "2-5"), "unknown")

    def test_steady_market_while_phase_unknown(self):
        self.evidence("unknown")
        self.assertTrue(self.s["ops"]["forecast"])
        self.assertTrue(valid(dict(kind="buy", name="伊泽瑞尔", slot=1), self.s))
        for k in ("sell", "equip", "roll", "move", "level"):
            self.assertFalse(valid(dict(kind=k), self.s))
        self.s["shop"][0] = "阿狸"
        self.e.update(self.s, self.frame, 1.55)
        self.assertFalse(self.s["ops"]["buy"])

    def test_partial_flows_through_workers(self):
        self.evidence("unknown")
        with DuplexSession() as engine:
            v = engine.tick(self.s, observed_ms=1)
            self.assertFalse(v.get("hold"), v)
            engine.lane.flow.drain()
            result = engine.lane.flow.snapshot()
            self.assertFalse(result.get("errors"))
            self.assertTrue(result.get("combat_shop"), result.get("hold"))

    def test_existing_battle_tasks_and_sale_protection(self):
        self.evidence()
        self.assertTrue(valid(dict(kind="buy", name="伊泽瑞尔", slot=1), self.s))
        j = dict(kind="sell", name="佐伊", src="b3")
        self.assertTrue(valid(j, self.s))
        self.s["roster"]["b2"] = unit("佐伊")
        self.assertFalse(valid(j, self.s))
        for k in ("level", "move", "roll"):
            self.assertFalse(valid(dict(kind=k), self.s))

    def test_hidden_bench_bar_requires_repeated_visual_match(self):
        for t in (1, 1.11):
            self.e.update(self.s, self.frame, t)
        self.s["phase"] = "combat"
        for t in (1.3, 1.51):
            self.s["loc"].pop("b3", None)
            self.e.update(self.s, self.frame, t)
        self.assertIn("b3", self.s["ops"]["seats"])
        self.s["loc"].pop("b3")
        self.e.update(self.s, np.zeros_like(self.frame), 1.64)
        self.assertNotIn("b3", self.s["ops"]["seats"])

    def test_gold_from_pickup_alone_is_not_sale(self):
        self.evidence()
        b = deepcopy(self.s)
        del b["loc"]["b3"]
        b["gold"] += 1
        job = dict(kind="sell", src="b3", name="佐伊")
        self.assertIsNone(match_receipt(self.s, b, job, self.frame))
        self.assertEqual(
            match_receipt(self.s, b, job, np.full_like(self.frame, 123))[0], "sold"
        )

    def test_shop_never_authorizes_position_while_fighting(self):
        self.evidence()
        self.s["roster_verified"] = True
        self.s["field_verified"] = True
        self.port.stable = 5
        view = dict(
            position=dict(kind="move", src="r4c2", dst="r4c4", name="伊泽瑞尔"),
            combat_shop=market(self.s)["combat_shop"],
        )
        out = list(self.port.candidates(self.s, view))
        self.assertEqual([j["kind"] for j, _ in out], ["buy"])

    def test_one_component_can_complete_item_in_battle(self):
        with patch(
            "orders.combat_window.read_icons",
            return_value={"r4c2": [dict(name="女神之泪")]},
        ):
            self.evidence()
            ideas = gear(self.s)["allocations"]
            j = ideas[0]["steps"][0]
            self.assertEqual(j["result"], "朔极之矛")
            self.assertTrue(valid(j, self.s))
            self.assertEqual(
                next(self.port.candidates(self.s, dict(allocations=ideas)))[1],
                "combat_gear",
            )
            self.s["loc"]["r4c2"] = (333, 219)
            self.e.update(self.s, self.frame, 1.66)
            self.assertFalse(valid(j, self.s))

    def test_no_spurious_activation(self):
        self.evidence()
        j = dict(kind="buy", name="伊泽瑞尔", slot=1)
        for patch_s in [
            dict(stale=True),
            dict(choice=True),
            dict(health=0),
            dict(own_board=False),
            dict(scout_rank=3),
            dict(phase="carousel"),
            dict(paused=True),
            dict(phase="choice"),
            dict(dragging=True),
            dict(stage="2-4"),
        ]:
            self.assertFalse(valid(j, dict(self.s, **patch_s)), patch_s)

    def test_formation_correction_and_no_repetition(self):
        s = self.s
        s.update(
            level=2,
            roster={"r4c3": unit("布隆", 2), "r4c6": unit("伊泽瑞尔", 2)},
            loc={"r4c3": (370, 255), "r4c6": (548, 260)},
        )
        decision = board(s)["position"]
        self.assertEqual(decision["src"], "r4c3")
        self.assertTrue(decision["dst"].startswith("r1"))
        self.port.stable = 3
        self.assertTrue(valid(decision, s))
        self.assertEqual(
            next(self.port.candidates(s, dict(position=decision)))[1], "position"
        )
        s["roster"][decision["dst"]] = s["roster"].pop("r4c3")
        second = propose(s, {})
        if second:
            self.assertNotEqual(second["dst"], "r4c3")

    def test_bench_first_and_blocked_cell(self):
        s = self.s
        s["blocked_cells"] = ["r1c4"]
        p = propose(s, dict(target={"r1c4": dict(src="b3")}))
        self.assertEqual(p["src"], "b3")
        self.assertNotEqual(p["dst"], "r1c4")

    def test_pickup_suppresses_repeat_not_other_work(self):
        s = self.s
        self.evidence()
        setup_lane(s)
        a = AvatarLane()
        self.assertFalse(a.observe(s, 1))
        j = a.observe(s, 1.2)
        self.assertTrue(valid(j, s))
        self.assertLess(miss(s["avatar"], j["point"], s["drops"][0]), 68)
        a.issued(s, j["point"], 1.22)
        self.assertFalse(a.observe(s, 1.31))
        s["ops"]["buy"] = True
        self.assertTrue(valid(dict(kind="buy", name="伊泽瑞尔", slot=1), s))
        s["drops"] = []
        a.observe(s, 1.5)
        a.observe(s, 1.68)
        self.assertEqual(a.counts["cleared"], 1)

    @patch("orders.standard_port.emit")
    def test_blocked_position_does_not_block_loot(self, _emit):
        s = self.s
        self.evidence()
        setup_lane(s)
        self.port.request(dict(id="demo", time=time.time(), jobs=["m b3 r4c3 佐伊"]))
        self.port.avatar.observe(s, 1)
        self.port.walk_job = self.port.avatar.observe(s, 1.21)
        self.assertEqual(
            next(self.port.candidates(s, dict(hold="余额未知")))[1], "avatar"
        )
        self.assertEqual(len(self.port.jobs), 1)

    def test_busy_vision_worker_cannot_pause_or_reuse_old_result(self):
        reader = PickupReader()
        release = Event()
        self.addCleanup(reader.close)
        self.addCleanup(release.set)

        def delayed(*args):
            release.wait(1)
            return dict(avatar=[123, 321])

        with patch("orders.avatar_lane.scan", delayed):
            self.assertEqual(reader.sample(self.frame, {}, 51, "2-1", 0), {})
            self.assertEqual(reader.sample(self.frame, {}, 51, "2-1", 100), {})
            reader.invalidate()
            release.set()
            reader.task.result(timeout=1)
            self.assertEqual(reader.sample(self.frame, {}, 51, "2-2", 200), {})

    def test_stale_pickup_frames_and_hidden_player(self):
        s = self.s
        setup_lane(s)
        a = AvatarLane()
        self.assertIsNone(a.observe(s, 1))
        self.assertIsNone(a.observe(dict(s, pickup_ms=None), 1.2))
        self.assertIsNotNone(a.observe(dict(s, pickup_ms=1100), 1.1))
        self.assertIsNone(a.observe(dict(s, avatar=None), 1.25))
        self.assertIsNone(a.observe(s, 1.37))
        self.assertIsNone(a.observe(s, 2.1))
        self.assertIsNotNone(a.observe(s, 2.2))

    def test_guard_shop_and_sale_at_input(self):
        from .standard_port import current_target, same_target

        for cmd in [dict(kind="buy", slot=1), dict(kind="sell", src="b3")]:
            a = current_target(self.frame, cmd, self.s)
            self.assertTrue(
                same_target(a, current_target(self.frame.copy(), cmd, self.s))
            )
            self.assertFalse(
                same_target(a, current_target(255 - self.frame, cmd, self.s))
            )
            self.assertFalse(same_target(None, a))

    @patch("orders.standard_port.emit")
    def test_battle_queued_buy_passes_only_reposition(self, _emit):
        self.evidence()
        s = self.s
        move = "m r4c2 r4c4 伊泽瑞尔"
        self.port.last_frame = self.frame
        self.port.request(dict(id="t1", time=time.time(), jobs=[move, "b 伊泽瑞尔"]))
        self.port.device.send.return_value = time.perf_counter()
        s["pts"] = time.perf_counter()
        self.port.submit(s, {})
        self.assertEqual(self.port.pending["job"]["kind"], "buy")
        self.assertEqual(list(self.port.jobs), [move])
        self.assertIsNotNone(self.port.pending["base"]["_target"])
        self.port.pending["future"].result(timeout=1)
        self.port.finish("confirmed", "new_seat")
        self.assertEqual(list(self.port.candidates(dict(s, stage="6-1"), {})), [])
        self.assertEqual(len(self.port.jobs), 0)
        self.port.request(
            dict(id="t2", time=time.time(), jobs=[move, "d", "b 伊泽瑞尔"])
        )
        self.assertEqual(list(self.port.candidates(s, {})), [])

    @patch("orders.standard_port.emit")
    def test_one_pointer_can_buy_while_walking(self, _emit):
        s = self.s
        self.evidence()
        setup_lane(s)
        s["ops"]["buy"] = True
        self.port.last_frame = self.frame
        now = time.perf_counter()
        self.port.avatar.observe(s, now - 0.25)
        self.port.walk_job = self.port.avatar.observe(s, now - 0.05)
        self.port.device.send.side_effect = lambda *args: time.perf_counter()
        s["pts"] = time.perf_counter()
        view = dict(combat_shop=market(s)["combat_shop"])
        self.port.submit(s, view)
        self.assertEqual(self.port.pending["job"]["kind"], "loot")
        self.port.pending["future"].result(timeout=1)
        self.port.submit(s, view)
        self.assertEqual(self.port.device.send.call_count, 1)
        self.port.finish("sent", "walking")
        self.port.walk_job = self.port.avatar.observe(s, time.perf_counter())
        self.port.submit(s, view)
        self.assertIsNotNone(self.port.avatar.motion)
        self.port.pending["future"].result(timeout=1)
        self.assertEqual(
            [x.args[0]["kind"] for x in self.port.device.send.call_args_list],
            ["loot", "buy"],
        )

    def test_battle_does_not_invent_field_merge(self):
        self.evidence()
        s = self.s
        s["round"] = s["stage"]
        s["roster"]["r4c2"] = unit("伊泽瑞尔")
        s["roster"]["b3"] = unit("伊泽瑞尔")
        b = deepcopy(s)
        b["shop"][0] = "-"
        b["gold"] -= 1
        del b["loc"]["r4c2"]
        q = match_receipt(s, b, dict(kind="buy", name="伊泽瑞尔", slot=1), self.frame)
        self.assertTrue(q is None or q[0] == "paid_only")

    def test_only_walking_can_ignore_roster_receipt(self):
        self.evidence()
        s = self.s
        setup_lane(s)
        s.update(pending_merge=True, needs_recheck=True)
        self.e.update(s, self.frame, 1.59)
        self.assertEqual(s["ops"], dict(loot=True))
        a = self.port.avatar
        a.observe(s, 1.59)
        self.port.walk_job = a.observe(s, 1.79)
        j, source = next(self.port.candidates(s, dict(hold="等待合星或变动确认")))
        self.assertEqual(source, "avatar")
        self.assertTrue(valid(j, s))
        for barrier in (
            "paused",
            "choice",
            "dragging",
            "stale",
            "user_takeover",
            "detail_open",
        ):
            self.assertFalse(valid(j, dict(s, **{barrier: True})), barrier)

    @patch("orders.standard_port.emit")
    def test_delayed_arrival_requires_one_matching_slot(self, emit):
        s = self.s
        s["free_seats"] = []
        self.port.stable = 2
        self.port.arrivals = {"b1": ("阿木木", 43, 7)}
        s["loc"].update(b1=(180, 320), b2=(220, 320))
        self.port.reconcile_arrivals(s, 3)
        self.assertNotIn("b1", s["roster"])
        del s["loc"]["b2"]
        self.port.reconcile_arrivals(dict(s, phase="combat"), 4)
        self.assertNotIn("b1", s["roster"])
        self.port.reconcile_arrivals(s, 5)
        self.assertEqual(s["roster"]["b1"]["name"], "阿木木")
        self.assertEqual(self.port.arrivals, {})
        emit.assert_called_once()

    def test_battle_full_bench_sale_runs_without_other_workers(self):
        names = "纳尔 纳尔 凯隐 吉格斯 吉格斯 佐伊 佐伊 妮蔻 奥拉夫".split()
        roster = {f"b{i}": unit(n) for i, n in enumerate(names, 1)}
        roster.update(r1c1=unit("塔里克", 3), r4c1=unit("烬", 3))
        self.s = dict(
            level=2,
            stage="3-2",
            health=85,
            phase="prepare",
            mode="normal",
            xp=None,
            gold=42,
            roster=roster,
            plan=dict(core=["妮蔻", "纳尔"]),
            shop=["安妮"] * 5,
            seconds_left=14,
            own_board=True,
            geometry_verified=True,
            items=[],
            loc={k: (180 + 54 * i, 312) for i, k in enumerate(roster)},
        )
        self.evidence()
        proposal = board(self.s)
        j, origin = next(self.port.candidates(self.s, proposal))
        self.assertEqual(origin, "bench")
        self.assertEqual(j["kind"], "sell")
        self.assertNotIn(j["name"], ["妮蔻", "纳尔", "吉格斯", "佐伊"])
        self.assertTrue(valid(j, self.s))
        self.s["roster"][j["src"]]["gear"] = ["暴风大剑"]
        self.assertFalse(valid(j, self.s))

    def test_opportunistic_pair_preserves_interest_and_space(self):
        s = self.s
        self.evidence()
        s.update(shop=["阿木木"] + ["-"] * 4, roster={"r1c4": unit("阿木木")}, gold=26)
        offer = dict(name="阿木木", slot=1, cost=3, action="buy")
        with patch(
            "orders.tactic_jobs.econ_comp.plan",
            return_value={"core": [], "shop": [offer]},
        ):
            v = market(s)
            self.assertTrue(v["combat_shop"][0]["optional_pair"])
            self.assertFalse(list(self.port.candidates(s, v)))
            s["free_seats"] = ["b1", "b2", "b6"]
            self.assertTrue(list(self.port.candidates(s, v)))
            self.port.bought_pair = True
            self.assertFalse(list(self.port.candidates(s, v)))
            self.assertFalse(market(dict(s, gold=21))["combat_shop"])

    @patch("orders.standard_port.emit")
    def test_battle_recipe_has_two_separate_receipts(self, emit):
        s = self.s
        s["roster"]["r4c2"]["gear"] = []
        s["items"] = ["女神之泪", "暴风大剑"]
        self.evidence()
        plans = gear(s)["allocations"]
        j, origin = next(self.port.candidates(s, dict(allocations=plans)))
        self.assertEqual(origin, "combat_recipe")
        self.assertTrue(valid(j, s))
        self.assertFalse(valid(j, dict(s, seconds_left=6)))
        self.assertFalse(valid(j, dict(s, items=[j["item"]])))
        self.assertFalse(valid(dict(j, follow_gear=None), s))
        b = deepcopy(s)
        b["items"].remove(j["item"])
        with patch("orders.standard_port.icon_name", return_value=[j["item"]]):
            receipt = match_receipt(s, b, j, self.frame)
        self.assertEqual(receipt[0], "worn")
        b["roster"] = receipt[1]
        self.e.worn(s, b, j["pos"])
        nxt = j["follow_gear"]
        with patch(
            "orders.combat_window.read_icons",
            return_value={"r4c2": [dict(name=j["item"])]},
        ):
            self.e.update(b, self.frame, 1.55)
            self.assertFalse(valid(nxt, b))
            self.e.update(b, self.frame, 1.68)
            self.e.update(b, self.frame, 1.81)
            self.assertTrue(valid(nxt, b))
        c = deepcopy(b)
        c["items"] = []
        with patch("orders.standard_port.icon_name", return_value=[nxt["result"]]):
            self.assertEqual(
                match_receipt(b, c, nxt, self.frame)[1]["r4c2"]["gear"], ["朔极之矛"]
            )
