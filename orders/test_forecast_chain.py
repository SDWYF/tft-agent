from unittest import TestCase
from copy import deepcopy
from threading import Event
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from .forecast_ledger import ForecastLedger
from .test_forecast_ledger import BUY, ROLL, piece
from .test_state_bus import observation
from .chain_lab import scene, simulate, autonomous, apply
from .receipt_lane import decisive, exact_payment
from .session_paths import BASE
from . import standard_port as sp


class ChainTests(TestCase):
    def test_rehearsal(self):
        rows = simulate()
        self.assertEqual((len(rows), rows[0]["plan"]["depth"]), (18, 12))
        self.assertGreaterEqual(rows[-1]["plan"]["hits"], 17)
        self.assertEqual(rows[-1]["plan"]["skips"], 0)

    def test_automatic_policy_is_equivalent_without_future_shop(self):
        for i in range(6):
            off, on = autonomous(i, False), autonomous(i, True)
            self.assertEqual(
                [(x["kind"], x["slot"]) for x in on],
                [(x["kind"], x["slot"]) for x in off],
            )
            self.assertEqual(on[-1]["reuse"], 5)
            self.assertEqual(on[-2]["kind"], "roll")

    def test_unknown_phase_allows_receipt_only(self):
        h = ForecastLedger()
        s = observation()
        h.observe(s)
        h.submit(BUY)
        s.update(pts=0.1, phase="unknown", gold=49, shop=["-", *s["shop"][1:]])
        h.observe(s)
        with self.assertRaises(ValueError):
            h.submit(ROLL)
        s["roster"]["b2"] = piece()
        h.observe(dict(s, pts=0.2))
        self.assertEqual(h.snapshot()["events"][0]["status"], "confirmed")
        self.assertEqual(h.bus.latest()["phase"], "unknown")

    def test_hold_cannot_authorize_new_job(self):
        h = ForecastLedger()
        h.observe(observation(), dict(hold=True))
        with self.assertRaises(ValueError):
            h.preview(BUY)

    def test_paid_then_roll_without_buying_same_copy_or_waiting_for_merge(self):
        h = ForecastLedger()
        s = dict(observation(), roll_price=2, roster=dict(b1=piece(), b2=piece()))
        h.observe(s)
        h.submit(BUY)
        s.update(gold=49, shop=["-", *observation()["shop"][1:]])
        for t in (0.1, 0.2):
            h.observe(dict(s, pts=t))
        self.assertTrue(h.snapshot()["pending"][0]["paid"])
        with self.assertRaises(ValueError):
            h.submit(dict(kind="buy", name="妮蔻"))
        h.submit(ROLL)
        s.update(gold=47, shop=["妮蔻", "凯南", "妮蔻", "凯南", "凯南"])
        h.observe(dict(s, pts=0.4))
        self.assertEqual(h.snapshot()["events"][0]["kind"], "roll")
        self.assertEqual(h.snapshot()["reserved"], 0)
        self.assertEqual(h.snapshot()["expected"]["gold"], 47)
        h.observe(dict(s, pts=0.5, roster={"b2": piece(stars=2)}))
        self.assertEqual(h.snapshot()["events"][0]["status"], "confirmed")

    def test_visual_support_does_not_fabricate_a_star(self):
        h = ForecastLedger()
        s = dict(observation(), roster=dict(r1c1=piece(), b2=piece()))
        h.observe(s)
        h.submit(BUY)
        s.update(
            gold=49,
            shop=["-", *s["shop"][1:]],
            loc=dict(r1c1=(0, 0)),
            free_seats=["b2"],
        )
        for t in (0.1, 0.2, 0.3):
            h.observe(dict(s, pts=t))
        self.assertEqual(h.snapshot()["pending"][0]["witness"]["dst"], "r1c1")
        self.assertEqual(h.bus.latest()["roster"]["r1c1"]["stars"], 1)
        h.observe(dict(s, pts=0.4, user_takeover=True))
        self.assertEqual(h.snapshot()["events"][0]["status"], "invalidated")

    def test_receipts_require_exact_cost_and_slot(self):
        s, _ = scene()
        j = dict(kind="buy", name="凯南", slot=1)
        now = dict(s, gold=79, shop=["-", *s["shop"][1:]])
        self.assertTrue(exact_payment(s, now, j))
        for bad in (
            dict(gold=78),
            dict(shop=["-"] * 5),
            dict(stage="4-5"),
            dict(phase="unknown"),
            dict(user_takeover=True),
        ):
            self.assertFalse(exact_payment(s, dict(now, **bad), j))
        xp = dict(kind="level", xp_clicks=1)
        self.assertTrue(decisive(s, dict(s, xp=0, level=8, gold=76), xp, "xp", None))
        self.assertFalse(decisive(s, dict(s, xp=4, level=8, gold=76), xp, "xp", None))

    def port(self, spec):
        td = TemporaryDirectory(dir=BASE)
        self.addCleanup(td.cleanup)
        for p in (patch.object(sp, "D", Path(td.name)), patch.object(sp, "emit")):
            p.start()
            self.addCleanup(p.stop)
        p = sp.StandardPort(Mock())
        self.addCleanup(p.close)
        p.enabled = {"roll", "buy", "sell", "equip", "level", "move"}
        self.assertTrue(p.strategy.install(spec))
        return p

    def test_compile_while_worker_busy_and_drop_on_change(self):
        s, spec = scene()
        port = self.port(spec)
        started, release = Event(), Event()

        def send(*_):
            started.set()
            release.wait(2)
            return sp.clock()

        port.device.send.side_effect = send
        self.addCleanup(release.set)
        port.submit(dict(s, pts=sp.clock()), dict(queue=[]))
        self.assertTrue(started.wait(1))
        port.prime_pending()
        self.assertEqual(port.strategy.chain.depth, 12)
        self.assertFalse(port.pending["future"].done())
        release.set()
        port.pending["future"].result(timeout=1)
        apply(s, port.pending["job"], port.pending)
        port.finish("confirmed", "arrival")
        port.prepare_strategy(s)
        chain = port.strategy.chain
        self.assertTrue(chain.trade(s, {}, port.enabled))
        for updates in (
            dict(gold=4),
            dict(shop=["-"] * 5),
            dict(phase="unknown"),
            dict(locked=True),
            dict(bench_clear_slots=0),
            dict(user_takeover=True),
        ):
            self.assertIsNone(chain.trade(dict(s, **updates), {}, port.enabled))
        self.assertIsNone(chain.trade(s, {"hold": True}, port.enabled))
        port.strategy.install(dict(version=2, cancel=True))
        self.assertEqual(port.strategy.chain.depth, 0)

    def test_actual_seat_can_resume_delayed_branch(self):
        s, spec = scene()
        p = self.port(spec)
        p.device.send.side_effect = lambda *args: sp.clock()
        p.submit(dict(s, pts=sp.clock()), dict(queue=[]))
        p.pending["future"].result(timeout=1)
        p.finish("confirmed", "paid_only")
        self.assertTrue(p.strategy.awaiting)
        s = deepcopy(s)
        s.update(shop=["-", *s["shop"][1:]], gold=79, pts=sp.clock())
        s["roster"]["b1"] = piece()
        s["loc"]["b1"] = (10, 10)
        p.submit(s, dict(queue=[]))
        self.assertEqual(p.pending["job"]["src"], "b1")
        self.assertEqual(p.pending["job"]["kind"], "move")

    def test_stale_recipe_never_moves_to_a_replacement(self):
        s, spec = scene()
        p = self.port(spec)
        p.device.send.side_effect = lambda *args: sp.clock()
        for _ in range(2):
            p.submit(dict(deepcopy(s), pts=sp.clock()), dict(queue=[]))
            p.pending["future"].result(timeout=1)
            reason = apply(s, p.pending["job"], p.pending)
            p.finish("confirmed", reason)
        s["roster"]["r1c4"] = piece("莉莉娅")
        p.prepare_strategy(s)
        self.assertFalse(list(p.strategy.propose(s, {}, sp.compile_order)))
        self.assertIn("装备目标", p.strategy.done[0])
