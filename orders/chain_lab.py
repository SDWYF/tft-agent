"""A closed-loop, no-device rehearsal. Mock observations never come from the predictor."""

from copy import deepcopy
from tempfile import TemporaryDirectory
from pathlib import Path
from time import perf_counter_ns
from unittest.mock import Mock, patch
from . import standard_port as sp
from .engine import BENCH, UNITS
from .session_paths import BASE
from .test_market_lane import setup_market, piece


def scene():
    s, _ = setup_market()
    names = ["凯南", "莉莉娅", "奥拉夫", "妮蔻", "吉格斯"]
    gear = ["石像鬼石板甲", "狂徒铠甲", "饮血剑", "朔极之矛", "珠光护手"]
    s.update(
        stage="4-3",
        phase="prepare",
        level=7,
        gold=80,
        xp=16,
        xp_needed=20,
        items=gear[:],
        shop=names[:],
        roster={"b9": dict(piece("纳尔"), sell_price=1)},
        loc={"b9": (1, 1)},
        tray_visible=True,
        roster_verified=True,
        field_verified=True,
        roll_price=2,
        bench_clear_slots=8,
        free_seats=list(BENCH[:-1]),
        lineup_focus=names[:],
        guide_units=names[:],
        guide_chase=[],
        plan={},
        route_id=None,
    )
    steps = []
    for i, name in enumerate(names):
        dst = ("r1c4", "r1c2", "r1c6", "r4c7", "r4c1")[i]
        steps.extend(
            [
                dict(kind="buy", name=name),
                dict(kind="move", src="@buy", name=name, dst=dst),
                dict(kind="equip", pos=dst, item=gear[i]),
            ]
        )
    steps.extend(
        [
            dict(kind="sell", src="b9", name="纳尔"),
            dict(kind="level", xp_clicks=1),
            dict(kind="roll"),
        ]
    )
    goals = names + ["凯尔"]
    return s, dict(
        version=1,
        ttl_s=60,
        until_stage=s["stage"],
        floor=25,
        allow_level=True,
        shop=dict(
            must_buy=goals,
            target_stars={n: 1 for n in goals},
            roll_level=8,
            roll_limit=1,
        ),
        rules=[dict(when=dict(phase="prepare"), steps=steps)],
    )


def apply(s, job, pending):
    k = job["kind"]
    if k == "buy":
        name = job["name"]
        slot = job["slot"] - 1
        assert s["shop"][slot] == name
        s["shop"][slot] = "-"
        s["gold"] -= UNITS[name]["cost"]
        dst = next(pos for pos in BENCH if pos not in s["roster"])
        s["roster"][dst] = piece(name)
        pending["verified_seat"] = dst
    elif k == "move":
        assert job["dst"] not in s["roster"]
        s["roster"][job["dst"]] = s["roster"].pop(job["src"])
    elif k == "equip":
        s["items"].remove(job["item"])
        s["roster"][job["pos"]]["gear"].append(job["item"])
    elif k == "sell":
        s["gold"] += s["roster"].pop(job["src"])["sell_price"]
    elif k == "level":
        s.update(gold=s["gold"] - 4, xp=0, xp_needed=68, level=8)
    elif k == "roll":
        s.update(gold=s["gold"] - 2, shop=["凯尔", "凯南", "莉莉娅", "奥拉夫", "妮蔻"])
    else:
        raise ValueError(k)
    s.update(
        loc={pos: (1, 1) for pos in s["roster"]},
        free_seats=[p for p in BENCH if p not in s["roster"]],
    )
    s["bench_clear_slots"] = len(s["free_seats"])
    return dict(
        buy="arrival",
        move="placed",
        equip="worn",
        sell="sold",
        level="xp",
        roll="new_shop",
    )[k]


def simulate():
    s, spec = scene()
    with TemporaryDirectory(dir=BASE) as path, patch.object(
        sp, "D", Path(path)
    ), patch.object(sp, "emit"):
        p = sp.StandardPort(Mock())
        try:
            p.enabled = {"roll", "move", "buy", "equip", "sell", "level"}
            p.device.send.side_effect = lambda *args: sp.clock()
            assert p.strategy.install(spec)
            rows = []
            for idx, step in enumerate(spec["rules"][0]["steps"]):
                s["pts"] = sp.clock()
                t = perf_counter_ns()
                p.submit(deepcopy(s), dict(queue=[]))
                ms = (perf_counter_ns() - t) / 1e6
                assert p.pending, (idx, p.note, p.strategy.status(), p.market_decision)
                p.pending["future"].result(timeout=1)
                p.prime_pending()
                j = p.pending["job"]
                assert (
                    p.pending["origin"] == "strategy" and j["kind"] == step["kind"]
                ), (idx, j, p.pending["origin"])
                reason = apply(s, j, p.pending)
                rows.append(
                    dict(
                        index=idx + 1,
                        kind=j["kind"],
                        ms=round(ms, 3),
                        plan=p.strategy.chain.status(),
                    )
                )
                p.finish("confirmed", reason)
            assert (
                p.strategy.done[0] == "完成"
                and not s["items"]
                and s["gold"] == 70
                and len(s["roster"]) == 5
            )
            return rows
        finally:
            p.close()


def benchmark(w, review):
    """Counterfactual: the next recorded action is given in advance, not inferred."""
    from .forecast_ledger import ForecastLedger
    from .rolling_strategy import RollingStrategy, authorize
    from .receipt_lane import exact_payment

    a = w["job"]
    if not w["next"]:
        return
    b = w["next"][0]
    delay = round((b["at"] - a["at"]) * 1000)
    j = b["job"]
    if (
        delay > 2000
        or j["kind"] not in ("level", "buy", "roll")
        or b["phase"] != "prepare"
        or a["stage"] != b["stage"]
    ):
        return
    out = dict(
        case=review["case"],
        kind=j["kind"],
        original_ms=delay,
        modeled_ms=delay,
        reason="无可复用动作",
    )
    if j.get("free") or (j["kind"] == "level" and j["xp_clicks"] != 1):
        out["reason"] = "免费刷新或批量经验，保留原间隔"
        return out
    first = min(
        (v for v in w["rows"] if v["pts"] <= a["at"]),
        key=lambda v: abs(v["pts"] * 1000 - w["pts"]),
    )

    def state(row):
        return dict(
            row,
            geometry_verified=True,
            mode="normal",
            normal_coordination=True,
            ops=dict(buy=True, roll=True),
            tray_visible=True,
            roll_price=2,
            bench_clear_slots=9 - len(set(row["roster"]) & set(BENCH)),
            loc={k: (1, 1) for k in row["roster"]},
        )

    spec = [
        dict(kind="buy", name=a["job"]["name"]),
        {k: j[k] for k in ("kind", "name", "xp_clicks") if k in j},
    ]
    runtime = RollingStrategy()
    if not runtime.install(
        dict(
            version=1,
            until_stage=first["stage"],
            allow_level=True,
            rules=[dict(steps=spec)],
        )
    ):
        return out
    ledger = ForecastLedger()
    pre = state(first)
    runtime.bind(pre)
    ledger.observe(pre)
    ledger.track_job(a["job"], a["ticket"])
    p = dict(
        id=a["ticket"],
        origin="strategy",
        base=pre,
        job=dict(a["job"], rule_step=0, rule_index=0),
    )
    runtime.sent(p)
    enabled = {"roll", "level", "buy"}
    runtime.chain.build(ledger, p, runtime, enabled)
    if not runtime.chain.steps:
        return out
    runtime.settle(p, "confirmed", w["receipt"][2])
    for r in w["rows"]:
        if r["pts"] <= a["at"]:
            continue
        if r["pts"] >= b["at"] or r["stage"] != first["stage"]:
            break
        now = state(r)
        runtime.bind(now)
        ledger.observe(now, dict(hold=r["hold"]))
        if (
            r["phase"] != "prepare"
            or r["hold"]
            or not exact_payment(pre, now, a["job"])
        ):
            continue
        if not all(n in UNITS or n == "-" for n in r["shop"]):
            continue
        if j["kind"] == "buy" and review.get("status") != "confirmed":
            continue
        t = perf_counter_ns()
        ready = next(runtime.propose(now, {}, sp.compile_order), None)
        if not ready or not runtime.chain.hits:
            continue
        candidate = ready[0]
        if not sp.valid(candidate, now) or authorize(
            runtime, now, {}, candidate, "strategy", enabled
        ):
            continue
        if j["kind"] == "buy" and candidate["slot"] != j["slot"]:
            continue
        cpu = (perf_counter_ns() - t) / 1e6
        receipt_ms = (w["receipt"][0] - a["at"]) * 1000
        # Preserve actual first-device receipt, capture time and measured local work.
        available = (r["pts"] - a["at"]) * 1000 + r["ms"]
        if j["kind"] == "buy":
            available = max(available, review["elapsed"] + r["ms"])
        proposed = max(receipt_ms, available) + cpu
        out.update(
            reason="预排通过" if proposed < delay else "原间隔更短",
            lookup_ms=round(cpu, 4),
            modeled_ms=min(delay, round(proposed)),
            receipt_ms=round(receipt_ms),
        )
        break
    return out


def autonomous(shuffle=0, use_chain=True):
    """No rule list. Only targets, floor, level and a single refresh grant."""
    from random import Random

    s, spec = scene()
    s["level"] = 8
    spec.pop("rules")
    Random(shuffle).shuffle(s["shop"])
    with TemporaryDirectory(dir=BASE) as path, patch.object(
        sp, "D", Path(path)
    ), patch.object(sp, "emit"):
        p = sp.StandardPort(Mock())
        rows = []
        try:
            p.enabled = {"buy", "roll"}
            assert p.strategy.install(spec)
            chain = p.strategy.chain
            if not use_chain:
                chain.build = lambda *args: None
            sent = []

            def accept(*args):
                sent.append(perf_counter_ns())
                return sp.clock()

            p.device.send.side_effect = accept
            for _ in range(7):
                s["pts"] = sp.clock()
                state = deepcopy(s)
                start = perf_counter_ns()
                p.submit(state, dict(queue=[]))
                if p.pending is None:
                    break
                p.pending["future"].result(timeout=1)
                job = p.pending["job"]
                rows.append(
                    dict(
                        kind=job["kind"],
                        name=job.get("name"),
                        slot=job.get("slot"),
                        source=p.pending["origin"],
                        ready_ms=round((sent[-1] - start) / 1e6, 4),
                        reuse=chain.hits,
                    )
                )
                p.finish("confirmed", apply(s, job, p.pending))
            assert [r["kind"] for r in rows] == ["buy"] * 5 + ["roll", "buy"], rows
            assert [r["name"] for r in rows if r["kind"] == "buy"] == spec["shop"][
                "must_buy"
            ]
            assert s["gold"] == 69 and p.strategy.rolls == 1
            return rows
        finally:
            p.close()
