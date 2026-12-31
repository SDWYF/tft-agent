"""Post-game regressions with the normal port and a disconnected device."""

from unittest import TestCase
from unittest.mock import Mock, patch
from copy import deepcopy
from .standard_port import (
    StandardPort,
    checkpoint_level,
    enabled_for_match,
    match_receipt,
    pressure_search,
    valid,
    clock,
)
from .gear_steward import unexpected_icons
from .positioning import protects_route
from .tactic_jobs import job_key


def piece(name, stars=1, *gear):
    return dict(name=name, stars=stars, gear=list(gear))


def snapshot():
    roster = dict(
        r1c3=piece("伊莉丝"),
        r1c4=piece("加里奥"),
        r1c5=piece("安妮"),
        r4c2=piece("芸阿娜"),
        r4c5=piece("纳尔", 2, "朔极之矛"),
        b1=piece("贾克斯"),
        b6=piece("贝蕾亚"),
    )
    return dict(
        mode="normal",
        stage="3-2",
        level=5,
        health=93,
        xp=10,
        xp_needed=20,
        gold=53,
        phase="prepare",
        seconds_left=16,
        own_board=True,
        roster_verified=True,
        field_verified=True,
        macro_control=dict(profile=8, stage="3-2", ceiling=6, floor=50),
        loc={k: (1, 1) for k in roster},
        roster=roster,
        items=[],
        shop=["贾克斯", "伊莉丝", "卡蜜尔", "佛耶戈", "伊泽瑞尔"],
        pts=clock(),
        normal_coordination=True,
    )


class AfterMatch(TestCase):
    def setUp(self):
        self.s = snapshot()
        self.p = StandardPort(Mock())
        self.addCleanup(self.p.close)
        self.p.enabled = enabled_for_match(dict(mode="normal", economy_auto=True))
        self.p.stable = 3
        self.p.floor = 37

    def test_checkpoint_before_speculation(self):
        s = self.s
        speculative = dict(
            kind="buy", action="temporary", name="贾克斯", slot=1, cost=2
        )
        offer, _ = self.p.select(s, dict(queue=[speculative]))
        self.assertEqual(offer[2], "checkpoint")
        j = offer[0]
        self.assertEqual((j["xp_clicks"], j["cost"], j["deploy"]), (3, 12, "贾克斯"))
        self.assertFalse(valid(j, dict(s, xp=14)))
        self.assertFalse(valid(j, dict(s, xp_needed=36)))
        self.assertTrue(valid(j, s))
        self.assertEqual(
            match_receipt(s, dict(s, level=6, xp=2, gold=41), j, None)[0], "xp"
        )
        self.assertIsNone(checkpoint_level(s, 42))
        for change in (
            dict(xp=None),
            dict(xp=18),
            dict(health=0),
            dict(own_board=False),
            dict(phase="combat"),
            dict(seconds_left=3),
            dict(gold=51),
            dict(roster_verified=False),
            dict(pending_merge=True),
            dict(mode="trial"),
            dict(macro_control=dict(s["macro_control"], profile=6)),
            dict(shop=["?"] * 5),
        ):
            self.assertIsNone(checkpoint_level(dict(s, **change), 0), change)
        self.p.enabled = enabled_for_match(dict(mode="normal"))
        self.assertIsNone(self.p.select(s, {})[0])

    def test_critical_purchase_first(self):
        self.p.wanted = ["伊莉丝"]
        j = self.p.select(self.s, {})[0]
        self.assertEqual(j[0]["name"], "伊莉丝")
        self.assertEqual(j[2], "watch")

    def test_temporary_survives_replanning(self):
        self.p.enabled = {"buy"}
        row = dict(kind="buy", action="temporary", name="贾克斯", cost=2, slot=1)
        self.assertIsNotNone(self.p.select(self.s, dict(queue=[row]))[0])
        self.p.temporary_stage = self.s["stage"]
        self.assertIsNone(self.p.select(self.s, dict(queue=[row]))[0])
        self.assertNotEqual(
            job_key("market", self.s),
            job_key("market", dict(self.s, temporary_bought=True)),
        )
        self.assertIsNotNone(
            self.p.select(self.s, dict(queue=[dict(row, action="buy")]))[0]
        )

    def test_saving_final_copy(self):
        s = dict(self.s, health=9, level=8, gold=6, stage="5-5")
        names = ["金克丝", "格温"]
        self.assertFalse(pressure_search(s, names, 0))
        s["roster"].update(r4c3=piece("金克丝"), b4=piece("金克丝"))
        self.assertTrue(pressure_search(s, names, 0))
        self.assertFalse(pressure_search(s, names, 1))
        self.assertFalse(
            pressure_search(dict(s, shop=["金克丝"] + ["-"] * 4), names, 0)
        )
        self.assertFalse(pressure_search(dict(s, phase="combat"), names, 0))

    def test_protect_near_vertical(self):
        c = {"安妮", "希瓦娜", "阿萝拉"}
        self.assertTrue(protects_route({"离子火花": 6}, {"离子火花": 5}, c))
        self.assertFalse(protects_route({"离子火花": 6}, {"离子火花": 5}, set()))
        self.assertTrue(protects_route({"离子火花": 7}, {"离子火花": 6}, set()))
        self.assertFalse(protects_route({"离子火花": 6}, {"离子火花": 6}, c))

    def test_icon_order_and_quantity(self):
        names = ["纳什之牙", "朔极之矛"]
        icons = [dict(name=g, slot=2 - i) for i, g in enumerate(names)]
        self.assertFalse(unexpected_icons(names, icons))
        self.assertFalse(unexpected_icons(names, icons[:1]))
        self.assertTrue(
            unexpected_icons(names, [icons[0], dict(name=names[0], slot=1)])
        )
        self.assertTrue(unexpected_icons(names, [dict(name=names[0], slot=3)]))
        self.assertFalse(unexpected_icons(["窃贼手套"], icons))

    def test_stacked_remover_and_multiplicity(self):
        s = self.s
        s["roster"]["r4c5"]["gear"] = ["狂徒铠甲"] * 2
        s["items"] = ["装备拆卸器"]
        j = dict(kind="equip", pos="r4c5", item="装备拆卸器")
        b = deepcopy(s)
        with patch("orders.standard_port.icon_name", return_value=[]) as icons:
            b["items"].append("狂徒铠甲")
            self.assertIsNone(match_receipt(s, b, j, None))
            b["items"].append("狂徒铠甲")
            self.assertEqual(match_receipt(s, b, j, None)[0], "returned")
            icons.return_value = ["狂徒铠甲"]
            self.assertIsNone(match_receipt(s, b, j, None))

    def test_local_conflict(self):
        self.p.enabled = {"equip"}
        self.s.update(conflicts=["r4c5"], items=["最后的轻语"])
        j = dict(kind="equip", item="最后的轻语", pos="r4c2")
        job = self.p.select(self.s, dict(allocations=[dict(steps=[j], score=80)]))[0]
        self.assertEqual(job[2], "gear")
        self.assertFalse(valid(dict(j, pos="r4c5"), self.s))
        self.s["roster"]["r4c2"]["gear"] = ["窃贼手套"]
        self.assertFalse(valid(j, self.s))

    def test_disconnected_device_receives_level_and_roll(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        # Replace the whole device and its log directory. The real game is never opened.
        with (
            TemporaryDirectory(dir=Path("work").resolve()) as folder,
            patch("orders.standard_port.D", Path(folder)),
            patch("orders.standard_port.emit"),
        ):
            self.s["pts"] = clock()
            self.p.submit(self.s, {})
            q = self.p.pending
            q["future"].result(timeout=1)
            self.assertEqual(q["origin"], "checkpoint")
            self.assertEqual(q["job"]["xp_clicks"], 3)
            self.p.finish("confirmed", "xp")
            self.p.floor = 0
            self.p.wanted = ["金克丝", "格温"]
            roster = dict(r4c3=piece("金克丝"), b4=piece("金克丝"), b2=piece("格温"))
            s = dict(
                self.s,
                stage="5-5",
                health=9,
                level=8,
                roster=roster,
                gold=6,
                pts=clock(),
                roster_verified=False,
                macro_control=None,
            )
            self.p.submit(s, {})
            q = self.p.pending
            q["future"].result(timeout=1)
            self.assertEqual(q["origin"], "pressure_search")
            self.assertEqual(
                [c.args[0]["kind"] for c in self.p.device.send.call_args_list],
                ["level", "roll"],
            )
            self.p.finish("confirmed", "new_shop")
