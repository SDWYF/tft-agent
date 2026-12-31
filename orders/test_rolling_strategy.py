"""Version ordering, conflicts and receipts through the ordinary command stream."""

from unittest import TestCase
from unittest.mock import Mock, patch
from tempfile import TemporaryDirectory
from pathlib import Path
import time
from . import standard_port as sp
from .test_market_lane import setup_market, piece
from .rolling_strategy import RollingStrategy, validate
from .session_paths import BASE


def policy(**kw):
    base = dict(
        version=1,
        ttl_s=60,
        until_stage="4-5",
        floor=20,
        allow_level=False,
        shop=dict(
            must_buy=["卡莎"],
            optional_buy=["德莱文"],
            roll_level=7,
            roll_limit=3,
            target_stars={"卡莎": 2},
        ),
    )
    return dict(base, **kw)


class PolicyPortTests(TestCase):
    def setUp(self):
        td = TemporaryDirectory(dir=BASE)
        self.addCleanup(td.cleanup)
        patcher = patch.object(sp, "D", Path(td.name))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.p = sp.StandardPort(Mock())
        self.addCleanup(self.p.close)
        self.p.enabled = {"buy", "roll", "move", "sell", "level", "equip"}
        s, b = setup_market()
        self.s = dict(
            s,
            phase="prepare",
            pts=sp.clock(),
            roster_verified=True,
            roster={"b1": piece("卡莎"), "b3": piece("凯南")},
            loc={"b1": (1, 1), "b3": (3, 3)},
            macro_control=dict(stop_chase=True, paid=False, floor=80),
        )
        self.i = 0

    def send(self, spec):
        self.i += 1
        return self.p.request(dict(time=time.time(), id=str(self.i), strategy=spec))

    def pick(self, **changes):
        x = self.p.select(dict(self.s, **changes), dict(queue=[], market_frame=None))[0]
        return x[0] if x else {}

    def test_old_recommendation_cannot_override_stars_or_budget(self):
        self.assertTrue(self.send(policy()))
        self.assertEqual(self.pick()["kind"], "roll")
        self.assertEqual(
            self.pick(shop=["凯南", "卡莎", "德莱文", "凯南", "卡莎"])["slot"], 2
        )
        self.assertFalse(self.pick(gold=22))
        self.assertFalse(self.pick(phase="combat", free_seats=[]))
        self.assertFalse(self.pick(phase="unknown"))
        self.assertFalse(self.pick(shop=["?"] * 5))
        self.assertFalse(self.pick(own_board=False))
        self.assertFalse(self.pick(paused=True))
        self.assertFalse(self.pick(level=8))
        self.assertFalse(self.pick(roster={"r1c2": piece("卡莎", 2)}))
        self.assertTrue(self.p.market_decision["targets_met"])
        self.assertFalse(self.pick(paid_reserve={"卡莎": 2}))
        self.assertFalse(self.p.market_decision["targets_met"])
        self.assertFalse(self.pick(health=0))
        self.assertEqual(self.p.strategy.state, "expired")

    def test_policy_supersedes_legacy_and_stale_updates(self):
        self.p.jobs.extend(["d", "b 卡莎"])
        self.send(policy(version=8))
        self.assertFalse(self.p.jobs)
        self.assertFalse(self.send(policy(version=7, floor=0)))
        self.assertFalse(self.send(policy(version=8)))
        self.assertFalse(self.send(policy(version=10, arbitrary="anything")))
        self.assertEqual(self.p.strategy.version, 8)
        self.assertFalse(self.pick(gold=21))
        self.assertTrue(self.send(policy(version=9, floor=0)))
        self.assertEqual(self.pick(gold=19)["kind"], "roll")
        self.assertFalse(self.pick(stage="4-6"))
        self.assertEqual(self.p.strategy.state, "expired")
        self.assertFalse(self.pick())
        self.assertTrue(self.send(dict(version=10, cancel=True)))
        self.assertIsNone(self.p.strategy.plan)

    def test_legacy_level_veto_does_not_hold_market(self):
        self.send(policy())
        self.p.request(dict(id="manual", time=time.time(), jobs=["f 1", "d"]))
        self.assertEqual(self.pick()["kind"], "roll")
        self.assertFalse(self.p.jobs)
        self.assertIn(["directive", "level", "主控要求留级"], self.p.strategy.blocked)

    def test_unavailable_step_does_not_block_an_independent_branch(self):
        self.send(
            policy(
                rules=[
                    dict(steps=[dict(kind="move", src="b9", dst="r1c7", name="卡莎")]),
                    dict(
                        when=dict(phase="prepare"),
                        steps=[dict(kind="move", src="b3", dst="r1c1", name="凯南")],
                    ),
                ]
            )
        )
        self.assertEqual(self.pick()["rule_index"], 1)
        self.assertEqual(self.pick(phase="combat")["kind"], "roll")
        self.p.enabled.discard("move")
        self.assertEqual(self.pick()["kind"], "roll")

    def test_inflight_does_not_advance_new_version(self):
        rules = [
            dict(
                steps=[
                    dict(kind="move", src="b3", dst="r1c1", name="凯南"),
                    dict(kind="move", src="r1c1", dst="r1c2", name="凯南"),
                ]
            )
        ]
        self.send(policy(rules=rules))
        self.p.device.send.side_effect = lambda *a: sp.clock()
        self.p.submit(dict(self.s, pts=sp.clock()), dict(queue=[]))
        self.p.pending["future"].result(timeout=2)
        self.assertEqual(self.p.pending["origin"], "strategy")
        self.send(policy(rules=rules, version=2))
        self.p.submit(dict(self.s, pts=sp.clock()), dict(queue=[]))
        self.assertEqual(self.p.device.send.call_count, 1)
        self.p.finish("confirmed", "placed")
        self.assertEqual(self.p.last_receipt["version"], 1)
        self.assertEqual(self.p.strategy.cursors, [0])
        self.assertEqual(self.p.strategy.version, 2)

    def test_dispatch_receipt_unlocks_followup_only_on_success(self):
        self.send(
            policy(
                rules=[
                    dict(
                        steps=[
                            dict(kind="move", src="b3", dst="r1c1", name="凯南"),
                            dict(kind="move", src="r1c1", dst="r1c2", name="凯南"),
                        ]
                    )
                ]
            )
        )
        self.p.device.send.side_effect = lambda *a: sp.clock()
        self.p.submit(dict(self.s, pts=sp.clock()), dict(queue=[]))
        self.p.pending["future"].result(timeout=2)
        self.assertEqual(self.p.strategy.cursors, [0])
        self.p.finish("confirmed", "placed")
        self.assertEqual(self.p.strategy.cursors, [1])
        self.assertEqual(
            self.pick(loc={"r1c1": (2, 2)}, roster={"r1c1": piece("凯南")})["dst"],
            "r1c2",
        )
        self.pick(stage="4-5")
        self.assertIn(0, self.p.strategy.done)

    def test_unknown_receipt_never_moves_an_unverified_bench_unit(self):
        self.send(
            policy(
                rules=[
                    dict(
                        steps=[
                            dict(kind="buy", name="卡莎"),
                            dict(kind="move", src="b2", dst="r1c1", name="卡莎"),
                        ]
                    )
                ]
            )
        )
        self.p.device.send.side_effect = lambda *a: sp.clock()
        self.p.submit(dict(self.s, pts=sp.clock(), shop=["卡莎"] * 5), dict(queue=[]))
        self.p.pending["future"].result(timeout=2)
        self.p.finish("confirmed", "paid_only")
        self.assertEqual(self.p.strategy.done[0], "已付款待定位")

    def test_receipt_binds_actual_seat_before_deployment(self):
        rules = [
            dict(
                steps=[
                    dict(kind="buy", name="卡莎"),
                    dict(kind="move", src="@buy", dst="r1c1", name="卡莎"),
                ]
            )
        ]
        self.send(policy(rules=rules))
        self.p.device.send.side_effect = lambda *a: sp.clock()
        self.p.submit(dict(self.s, pts=sp.clock(), shop=["卡莎"] * 5), dict(queue=[]))
        self.p.pending["future"].result(timeout=2)
        self.p.pending["verified_seat"] = "b6"
        self.p.finish("confirmed", "new_seat")
        j = self.pick(
            loc=dict(self.s["loc"], b6=(234, 100)),
            roster=dict(self.s["roster"], b6=piece("卡莎")),
        )
        self.assertEqual((j["kind"], j["src"], j["dst"]), ("move", "b6", "r1c1"))
        self.assertNotEqual(self.pick()["kind"], "move")
        self.assertIn(0, self.p.strategy.done)

    def test_invalid_version_does_not_consume_budget(self):
        self.send(policy())
        self.p.strategy.rolls = 3
        self.assertFalse(self.pick())
        self.assertFalse(
            self.send(
                policy(
                    version=2,
                    rules=[
                        dict(
                            steps=[
                                dict(kind="move", src="@buy", dst="r1c1", name="卡莎")
                            ]
                        )
                    ],
                )
            )
        )
        self.assertEqual(self.p.strategy.rolls, 3)
        self.assertEqual(self.pick(shop=["卡莎"] * 5)["kind"], "buy")

    def test_publish_refuses_closed_or_mismatched_session(self):
        from .control_plan import publish
        from .trial_status import atomic

        cfg = dict(mode="normal", hwnd=4, pid=9, until=sp.clock() + 10, closed=True)
        atomic(sp.D / "one_game.json", cfg)
        atomic(sp.D / "game.json", dict(hwnd=4, game=9, closed=False))
        with self.assertRaises(ValueError):
            publish(sp.D, policy())
        atomic(sp.D / "one_game.json", dict(cfg, closed=False, pid=5))
        with self.assertRaises(ValueError):
            publish(sp.D, policy())
        self.assertFalse((sp.D / "director.json").exists())
        atomic(sp.D / "one_game.json", dict(cfg, closed=False))
        self.assertEqual(publish(sp.D, policy())["version"], 1)
        with self.assertRaises(ValueError):
            publish(sp.D, policy())

    def test_program_schema(self):
        for spec in (
            policy(floor=-1),
            policy(until_stage=""),
            policy(ttl_s=True),
            policy(shop=dict(must_buy=["x"])),
            policy(rules=[dict(steps=[dict(kind="walk", point=[2, 3])])]),
            policy(rules=[dict(steps=[dict(kind="level", xp_clicks=1)])]),
            policy(
                rules=[
                    dict(
                        steps=[dict(kind="sell", src="b1", name="凯南")],
                        when=dict(script="bad"),
                    )
                ]
            ),
        ):
            with self.assertRaises(ValueError):
                validate(spec)
        self.assertFalse(RollingStrategy().install(policy(), age=61))
