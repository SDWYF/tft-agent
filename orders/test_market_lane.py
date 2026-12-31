"""No game access. Shared market scheduling and independent worker clocks."""

from unittest import TestCase
from unittest.mock import Mock
from threading import Event
from .market_lane import snapshot
from .standard_port import StandardPort, clock
from .test_postgame08 import board, piece


def setup_market():
    s = dict(
        board(),
        stage="4-3",
        level=7,
        phase="combat",
        health=89,
        gold=87,
        seconds_left=25,
        shop=["奎桑提", "加里奥", "奎桑提", "凯南", "加里奥"],
        ops=dict(buy=True, roll=True),
        guide_units=["卡莎", "布隆", "德莱文", "斯维因", "薇恩", "俄洛伊", "奥拉夫"],
        lineup_focus=["卡莎", "德莱文", "布隆", "斯维因"],
        route_id="demo",
        guide_chase=["卡莎", "德莱文", "布隆", "斯维因"],
        free_seats=["b3"],
        roster_verified=False,
        field_verified=False,
        bench_clear_slots=2,
        macro_control=None,
    )
    book = dict(
        core=s["lineup_focus"],
        economy=dict(
            decision="roll", reserve=50, roll_budget=34, roll_targets=s["lineup_focus"]
        ),
        routes=[dict(missing=["崔斯特"])],
    )
    return s, book


class SharedMarket(TestCase):
    def setUp(self):
        self.p = StandardPort(Mock())
        self.addCleanup(self.p.close)
        self.p.enabled = {"roll", "buy", "sell", "want"}
        self.s, self.b = setup_market()

    def select(self, s, **kw):
        v = dict(market_frame=snapshot(s, self.b), queue=[])
        v.update(kw)
        pick = self.p.select(s, v)[0]
        return pick[0] if pick else {}

    def directive(self):
        self.p.jobs.clear()
        self.p.jobs.append("d")
        self.p.expiry = clock() + 5
        self.p.expect = None

    def test_missing_bench_or_board_is_not_a_global_lock(self):
        s = self.s
        self.p.arrivals["b1"] = ("佐伊", clock() + 15, 3)
        self.assertEqual(self.select(s)["kind"], "roll")
        self.assertEqual(self.select(dict(s, phase="prepare"))["kind"], "roll")
        self.assertFalse(self.select(dict(s, free_seats=[])))
        self.assertFalse(self.select(dict(s, phase="unknown")))
        self.assertFalse(self.select(dict(s, phase="prepare", bench_clear_slots=0)))
        s["roster"].update(b2=piece("卡莎"), r4c4=piece("卡莎"))
        self.assertEqual(
            self.select(dict(s, phase="prepare", bench_clear_slots=0))["kind"], "roll"
        )

    def test_forced_roll_must_not_drop_a_candidate(self):
        s = dict(
            self.s, phase="prepare", shop=["崔斯特", "纳尔", "-", "希瓦娜", "古拉加斯"]
        )
        self.b.update(shop=[dict(slot=1, name="崔斯特", action="buy", cost=5)])
        self.directive()
        chosen = self.select(s)
        self.assertEqual(
            (chosen["kind"], chosen["name"], chosen["slot"]), ("buy", "崔斯特", 1)
        )
        self.assertFalse(self.p.jobs)
        self.assertEqual(self.p.market_decision["protected"], [1])
        self.assertIn("崔斯特", self.p.market_decision["conditional"])
        self.directive()
        self.assertFalse(self.select(dict(s, bench_clear_slots=0)))
        self.assertNotIn("d", self.p.jobs)

    def test_during_receipt_only_same_name_is_suspended(self):
        s = dict(
            self.s,
            shop=["卡莎", "德莱文", "-", "纳尔", "卡蜜尔"],
            paid_reserve={"卡莎": 1},
        )
        self.assertEqual(self.select(s)["name"], "德莱文")
        self.assertFalse(
            self.select(dict(s, shop=["卡莎", "-", "-", "纳尔", "卡蜜尔"]))
        )

    def test_stale_snapshots_and_control(self):
        s = self.s
        frame = snapshot(s, self.b)
        for changes in (
            dict(stage="4-5"),
            dict(gold=88),
            dict(shop=["纳尔"] * 5),
            dict(phase="prepare"),
            dict(route_id="different"),
        ):
            self.directive()
            self.assertFalse(self.select(dict(s, **changes), market_frame=frame))
        self.p.jobs.clear()
        for change in [
            dict(ops={}),
            dict(health=0),
            dict(stale=True),
            dict(own_board=False),
            dict(paused=True),
            dict(shop=["?"] * 5),
            dict(locked=True),
            dict(gold=54),
            dict(seconds_left=3),
            dict(phase="result"),
        ]:
            self.assertFalse(self.select(dict(s, **change)), change)
        self.assertFalse(self.select(s, hold="暂停"))
        self.assertFalse(self.p.device.send.called)

    def test_five_cost_tactical_reserve(self):
        s = dict(
            self.s,
            level=9,
            phase="prepare",
            health=21,
            gold=41,
            shop=["崔斯特", "纳尔", "-", "希瓦娜", "古拉加斯"],
        )
        self.b.update(
            shop=[dict(slot=1, name="崔斯特", action="skip", cost=5)],
            policy={"崔斯特": dict(action="buy")},
            economy=dict(decision="observe", reserve=40),
        )
        self.directive()
        self.assertEqual(self.select(s)["name"], "崔斯特")
        self.p.floor = 40
        self.assertFalse(self.select(s))
        self.directive()
        self.assertFalse(self.select(s))

    def test_late_last_member_can_spend_soft_interest_but_not_a_hard_floor(self):
        s = dict(
            self.s,
            level=9,
            stage="5-6",
            health=54,
            phase="prepare",
            gold=41,
            market_limits=dict(floor=40),
            shop=["纳尔", "希瓦娜", "崔斯特", "卡蜜尔", "凯南"],
        )
        self.b.update(
            policy={"崔斯特": dict(action="buy")},
            economy=dict(decision="observe", reserve=40),
            shop=[dict(name="崔斯特", slot=3, cost=5, action="skip")],
        )
        self.directive()
        self.assertEqual(self.select(s)["name"], "崔斯特")
        for changes in (
            dict(market_limits={"invest_floor": 40}),
            dict(gold=39),
            dict(stage="4-5"),
        ):
            self.assertFalse(self.select(dict(s, **changes)))
        self.directive()
        self.assertFalse(self.select(dict(s, bench_clear_slots=0)))
        self.assertFalse(self.p.jobs)

    def test_opening_anvil_does_not_monopolize_dispatch(self):
        self.p.enabled.add("equip")
        s = dict(
            self.s,
            phase="prepare",
            anvil_slots=["b8"],
            shop=["卡莎", "纳尔", "凯南", "纳尔", "凯南"],
        )
        self.assertEqual(self.select(s)["name"], "卡莎")
        self.assertEqual(self.select(dict(s, shop=self.s["shop"]))["kind"], "anvil")
        self.assertEqual(self.select(dict(s, pts=s["pts"] + 0.88))["name"], "卡莎")

    def test_watch_is_not_a_second_planner(self):
        self.p.wanted = ["卡莎"]
        s = dict(self.s, shop=["卡莎", "纳尔", "纳尔", "纳尔", "凯南"])
        self.assertFalse(self.select(s, market_frame=None))
        self.assertFalse(self.select(s, market_frame=snapshot(self.s, self.b)))
        self.assertEqual(self.select(s)["name"], "卡莎")
        self.directive()
        self.assertFalse(self.select(dict(self.s, paused=True)))
        self.assertFalse(self.select(dict(self.s, shop=["?"] * 5)))

    def test_exact_refresh_can_buy_immediately_despite_unrelated_board_change(self):
        from .combat_window import Evidence
        from .receipt_lane import decisive

        before = self.s
        after = dict(
            before,
            gold=85,
            shop=["德莱文", "凯南", "纳尔", "凯南", "纳尔"],
            loc={},
            roster={},
            conflicts=["r1c1"],
        )
        job = dict(kind="roll")
        self.assertTrue(decisive(before, after, job, "new_shop", None))
        for delta in (
            dict(gold=84),
            dict(shop=["?"] * 5),
            dict(stage="4-5"),
            dict(phase="prepare"),
            dict(own_board=False),
            dict(paused=True),
        ):
            self.assertFalse(
                decisive(before, dict(after, **delta), job, "new_shop", None)
            )
        self.assertFalse(
            decisive(before, after, dict(job, free=True), "new_shop", None)
        )
        ev = Evidence()
        ev.update(after, None, 1, shop_receipt=True)
        self.assertTrue(after["ops"]["roll"])
        self.assertEqual(self.select(after)["name"], "德莱文")
        ev.update(after, None, 1.15)
        self.assertTrue(after["ops"]["roll"])
        after["gold"] = 84
        ev.update(after, None, 1.3)
        self.assertFalse(after["ops"]["buy"])

    def test_blocked_workers_do_not_delay_shop_or_overwrite_it(self):
        release = Event()

        def slow(_):
            if not release.wait(3):
                raise AssertionError("调度等待了慢模块")
            return {}

        from .flow_lane import FrameLane

        lane = FrameLane(budget_ms=15)
        with lane.flow as flow:
            flow.jobs.update(formation=slow, gear=slow)
            try:
                s = dict(
                    self.s,
                    phase="prepare",
                    xp=4,
                    route_id=None,
                    roster=dict(
                        r4c1=piece("卡莎"),
                        r4c4=piece("德莱文"),
                        r4c7=piece("薇恩"),
                        r1c1=piece("布隆"),
                        r1c2=piece("斯维因"),
                        r1c4=piece("奥拉夫"),
                        r1c5=piece("俄洛伊"),
                    ),
                    plan=dict(core=self.b["core"], reroll=True, target_level=7),
                )
                for i in range(4):
                    s["shop"] = ["凯南" if i % 2 else "奎桑提"] * 5
                    view = lane.observe(s, now_ms=1234 + i * 200)
                    self.assertEqual(view.get("ready"), ["market"])
                    self.assertEqual(self.p.select(s, view)[0][0]["kind"], "roll")
            finally:
                release.set()
