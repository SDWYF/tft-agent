"""Opening economy: cash, protected pairs, and verified one-gold sales."""

from __future__ import annotations

from collections import Counter
from time import monotonic, sleep

from .engine import RULE
from .trial_reader import layout, resize, sample, ncc
from .trial_run import UNITS, BENCH, CELLS, key, summary


def threshold(gold):
    """Standard-mode reference only. Trial interest payouts are unverified."""
    return (
        min(gold // RULE["interest_per"], RULE["interest_cap"]) * RULE["interest_per"]
    )


def funding(s, roster, stars, reserve=0):
    """Choose at most one upgrade that leaves the configured cash floor intact."""
    if (
        not s["ready"]
        or roster.keys() != s["loc"].keys()
        or reserve < 0
        or not all(name in UNITS for name in roster.values())
    ):
        return None
    copies = Counter(roster.values())
    field = {k: v for k, v in roster.items() if k in CELLS}
    active = {t for n in field.values() for t in UNITS[n]["traits"]}
    # The roster contains occupied slots only. A blacksmith's anvil is not for sale.
    spare = sorted(
        k
        for k, n in roster.items()
        if k in BENCH
        and copies[n] == 1
        and UNITS[n]["cost"] == 1
        and stars.get(k) == 1
        and not active.intersection(UNITS[n]["traits"])
        and n not in s["shop"]
    )
    picks = []
    for j, name in enumerate(s["shop"], 1):
        if name not in field.values() or copies[name] != 2:
            continue
        pair = [k for k, v in roster.items() if name == v and stars.get(k) == 1]
        front = [k for k in pair if k in CELLS]
        back = [k for k in pair if k in BENCH]
        if len(front) != 1 or len(back) != 1:
            continue
        cost = UNITS[name]["cost"]
        need = cost + reserve - s["gold"]
        if need > 1 or (need == 1 and (not spare or s["gold"] >= cost)):
            continue
        sale = spare[0] if need == 1 else None
        after = s["gold"] + int(bool(sale)) - cost
        if after < reserve:
            continue
        priority = (threshold(after) < threshold(s["gold"]), bool(sale), -cost, j)
        picks.append((priority, ("upgrade", j, name, front[0], back[0], sale)))
    return min(picks)[1] if picks else None


def sale_ok(a, b, cell):
    return (
        cell in BENCH
        and cell in a["loc"]
        and a["ready"]
        and b["ready"]
        and key(a)[:3] == key(b)[:3]
        and b["gold"] == a["gold"] + 1
        and b["shop"] == a["shop"]
        and b["loc"].keys() == a["loc"].keys() - {cell}
    )


def merge_ok(a, b, slot, name, field, bench):
    shop = a["shop"].copy()
    if not 1 <= slot <= 5 or shop[slot - 1] != name or name not in UNITS:
        return False
    shop[slot - 1] = "-"
    return (
        field in CELLS
        and bench in BENCH
        and {field, bench} <= a["loc"].keys()
        and a["ready"]
        and b["ready"]
        and key(a)[:3] == key(b)[:3]
        and a["gold"] - b["gold"] == UNITS[name]["cost"]
        and shop == b["shop"]
        and b["loc"].keys() == a["loc"].keys() - {bench}
    )


class Trade:
    def __init__(self):
        from .gear_reader import GearReader

        self.gear = GearReader()
        self.stars = [sample(i)[190:215, 1890:1940].copy() for i in (16, 34)]
        self.price = sample(31)[1033:1096, 830:1060].copy()

    def panel_star(self, raw):
        tile = resize(raw)[190:215, 1890:1940]
        a, b = [ncc(tile, p) for p in self.stars]
        if max(a, b) > 0.91 and abs(a - b) > 0.17:
            return 1 if a > b else 2

    def price_ok(self, raw):
        return ncc(resize(raw)[1033:1096, 830:1060], self.price) > 0.965

    def eligible(self, raw, cell):
        piece = self.gear.read(layout(resize(raw)))["pieces"].get(cell, {})
        return (
            piece.get("stars") == 1
            and piece.get("gear") == []
            and self.panel_star(raw) == 1
        )

    def upgrade(self, run, roster, stars, slot, name, field, bench, sale):
        start = monotonic()
        for cell in (field, bench):
            run.inspect(cell, name)
            if self.panel_star(run.frame) != 1:
                raise RuntimeError("两张一星牌未确认")
        if sale:
            run.inspect(sale, roster[sale])
            a = run.last
            if (
                not self.eligible(run.frame, sale)
                or sale not in BENCH
                or UNITS[roster[sale]]["cost"] != 1
                or a["shop"][slot - 1] != name
                or a["gold"] + 1 != UNITS[name]["cost"]
            ):
                raise RuntimeError("销售条件变化或星级、装备未确认")
            if run.end - monotonic() < 2.8:
                raise RuntimeError("时间不足以完成卖出和升星，保留原牌")
            run.message(
                "出售闲置牌",
                f"卖 {roster[sale]} 换 1 金，补齐 {name}",
                summary(a),
                "act",
                4,
            )
            x, y = a["loc"][sale]
            run.win.click(round(x * 2048 / 852), round(y * 2.4) + 59)
            sleep(0.16)
            selected = run.poll()
            if (
                not selected["dragging"]
                or selected["votes"] < 4
                or selected["round"] != a["round"]
                or selected["gold"] != a["gold"]
                or selected["loc"].keys() != a["loc"].keys() - {sale}
                or not self.price_ok(run.frame)
            ):
                raise RuntimeError("选中格或售价不符，未点击出售区")
            run.win.click(952, 1064)
            run.win.point(1460, 895)
            s = run.stable(lambda s: sale_ok(a, s, sale))
            run.record("sell", start, s, name=roster.pop(sale), cell=sale, price=1)
            stars.pop(sale, None)
            run.expected = key(s)
        a = run.before(
            lambda s: s["shop"][slot - 1] == name and s["gold"] >= UNITS[name]["cost"]
        )
        run.message("补第三张", f"买入 {name}，等待升星", summary(a), "act", 4)
        run.win.click(612 + (slot - 1) * 216, 1060)
        run.win.point(1460, 895)
        s = run.stable(lambda s: merge_ok(a, s, slot, name, field, bench), timeout=2.1)
        run.expected = key(s)
        run.inspect(field, name)
        if self.panel_star(run.frame) != 2:
            raise RuntimeError("购买已扣款，二星详情未确认")
        roster.pop(bench)
        stars.pop(bench, None)
        stars[field] = 2
        run.record(
            "upgrade", start, run.last, slot=slot, name=name, stars=2, cell=field
        )
