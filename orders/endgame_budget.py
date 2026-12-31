"""Normal match endgame planning. Only evidence and proposals, no input or capture."""

from __future__ import annotations

from math import isfinite


def danger_window(s, base):
    """Use two possible future losses as a planning horizon, not a damage forecast."""
    hp = s.get("health")
    stage = str(s.get("stage") or "").split("-")[0]
    if (
        s.get("mode") != "normal"
        or type(hp) is not int
        or hp <= 0
        or not stage.isdigit()
        or int(stage) < 4
    ):
        return {}
    # Current patch's base damage plus a modest allowance for surviving units.
    loss, age = s.get("recent_loss"), s.get("loss_age_ms")
    observed = (
        loss
        if (
            type(loss) is int
            and loss > 0
            and type(age) in (int, float)
            and 0 <= age <= 45000
        )
        else 0
    )
    estimate = max(10, base + 5, observed)
    if hp > 2 * estimate:
        return {}
    return dict(
        active=True,
        horizon=1 if hp <= estimate else 2,
        loss_reference=estimate,
        recent_loss=observed or None,
    )


def bench_clear_slots(frame):
    """Conservative count of tile-like empty bench regions in a calibrated 16:9 frame.

    A bench object may have no health bar. This only lowers the ledger's apparent
    vacancy count and never declares which object is sellable or who occupies it.
    """
    import cv2
    import numpy as np

    if (
        not isinstance(frame, np.ndarray)
        or frame.ndim != 3
        or frame.shape[2] != 3
        or frame.dtype != np.uint8
    ):
        return None
    h, w = frame.shape[:2]
    if (w, h) not in ((1920, 1080), (2048, 1152), (2560, 1440)):
        return None
    y1, y2 = round(h * 198 / 288), round(h * 214 / 288)
    span = round(w * 8.6 / 512)
    cells = np.stack(
        [
            cv2.resize(
                frame[y1:y2, x - span : x + span],
                (18, 16),
                interpolation=cv2.INTER_AREA,
            )
            for x in [round(w * (111 + 31.6 * i) / 512) for i in range(9)]
        ]
    ).astype(np.float32)
    texture = sum(
        np.mean(np.abs(np.diff(cells, axis=a)), axis=(1, 2, 3)) for a in (1, 2)
    )
    contrast = np.max(np.std(cells, axis=(1, 2)), axis=1)
    mean = np.mean(cells, axis=(1, 2, 3))
    # A uniformly dark tooltip, a blank image or a bright transition isn't an open slot.
    if np.all((mean < 60) | (mean > 210)) or np.max(contrast) < 5:
        return None
    return int(
        np.count_nonzero((texture < 11) & (contrast < 29) & (mean > 92) & (mean < 178))
    )


def action_slots(state):
    left = state.get("seconds_left")
    step = state.get("step_ms", 5300)
    if left is None and not state.get("clock_required"):
        left = 24
    if not all(type(n) in (int, float) and isfinite(n) and n > 0 for n in (left, step)):
        return 0
    return min(8, max(0, int((left - 1.2) * 1000 / step)))


def _vacant(s):
    ledger = sum(
        f"b{i}" not in s.get("roster", {})
        and f"b{i}" not in (s.get("blocked_cells") or ())
        for i in range(1, 10)
    )
    if s.get("bench_unknown") or (
        "bench_clear_slots" in s and type(s["bench_clear_slots"]) is not int
    ):
        return None
    return min(ledger, max(0, s.get("bench_clear_slots", 9)))


def promotion(s, book, name):
    """Check a single substitution including duplicate and emblem effects."""
    from .econ_comp import UNITS, FIELD, trait_counts, tier

    hero = UNITS[name]
    slots = hero["slots"]
    if (book.get("economy") or {}).get("open_seats", 0) >= slots:
        return dict(replace=None, gains=[], losses=[])
    if slots != 1 or hero["cost"] < 4:
        return None
    blocked = set(s.get("blocked_cells") or ())
    allies = {
        k: p for k, p in s.get("roster", {}).items() if k in FIELD and k not in blocked
    }
    keep = (
        set(book.get("core", ()))
        | set(s.get("protect") or ())
        | set(s.get("protected") or ())
    )
    before = trait_counts(allies.values())
    best = None
    for pos, p in allies.items():
        old = p["name"]
        if (
            p.get("gear") != []
            or p.get("stars") != 1
            or p.get("protected")
            or not p.get("confirmed", True)
            or old in keep
            or book["policy"][old]["owned"] % 3 == 2
        ):
            continue
        fee_gain = hero["cost"] - UNITS[old]["cost"]
        if fee_gain < 0 or ("坦克" in UNITS[old]["role"]) != ("坦克" in hero["role"]):
            continue
        after = trait_counts(
            [v for k, v in allies.items() if k != pos]
            + [dict(name=name, stars=1, gear=[])]
        )
        if any(tier(k, n) > tier(k, after.get(k, 0)) for k, n in before.items()):
            continue
        gains = sorted(
            k
            for k, n in after.items()
            if tier(k, n) > max(1, tier(k, before.get(k, 0)))
        )
        if not gains and fee_gain < 2:
            continue
        score = (len(gains), fee_gain, pos)
        if not best or score > best[0]:
            best = (score, dict(replace=pos, replace_name=old, gains=gains, losses=[]))
    return best[1] if best else None


def review_spending(s, result, jobs):
    """At dispatch time use the latest gold, seat evidence and clock, never a cached budget.

    Recheck after one action. Extra steps reserve time for a later new observation,
    never commit to another purchase or repeated rolls. No sale proceeds included.
    """
    if s.get("mode") != "normal":
        return jobs
    result.pop("endgame", None)
    financial = {"buy", "sell", "roll", "level"}
    remaining = [j for j in jobs if j["kind"] not in financial]
    hp, gold = s.get("health"), s.get("gold")
    if type(hp) is not int or hp <= 0 or type(gold) is not int or gold < 0:
        return remaining
    from .econ_comp import TABLES, UNITS, FIELD

    base = TABLES["base_player_damage"].get(str(s.get("stage", "")).split("-")[0], 0)
    budget = danger_window(s, base)
    vacant = _vacant(s)
    if not budget:
        # Unidentified objects also occupy seats. Do not infer their sell value.
        if s.get("phase") == "prepare" and "bench_clear_slots" in s and not vacant:
            if vacant is None:
                return [j for j in jobs if j["kind"] not in ("roll", "buy", "sell")]
            if any(j["kind"] in ("buy", "roll") for j in jobs):
                note = f"{hp}血 {gold}金 · 备战席缺空位，先核对闲牌与道具"
                result["endgame"] = dict(
                    active=True, horizon=None, action="clear", free=0, summary=note
                )
                if isinstance(result.get("panel"), dict):
                    result["panel"]["economy"] = note
            return [
                j
                for j in jobs
                if j["kind"] not in ("roll", "buy")
                or (j["kind"] == "buy" and j.get("merge"))
            ]
        return jobs
    book = result.get("book", {})
    e = book.get("economy") or {}
    ready = action_slots(s)
    price = e.get("reroll_cost", 2)
    reserve = s.get("reserve", 0)
    if type(reserve) is not int or reserve < 0:
        reserve = gold
    spare = max(0, gold - reserve)
    old = e.get("gold") != gold or e.get("health") != hp
    budget.update(
        steps=ready, free=vacant, cash=gold, available=spare, targets=[], cap=0
    )
    result["endgame"] = budget
    # Two independent position tweaks could otherwise outscore completing an
    # item or the last viable roll-and-buy window.
    remaining = [
        dict(j, priority=min(j.get("priority", 40), 30))
        if j["kind"] == "move" and j.get("src") in FIELD and j.get("dst") in FIELD
        else j
        for j in remaining
    ]

    def finish(action, why, extra=()):
        budget.update(action=action, summary=f"{hp}血 {gold}金 · {why}")
        if isinstance(result.get("panel"), dict):
            result["panel"]["economy"] = budget["summary"]
        return [*remaining, *extra]

    if s.get("phase") != "prepare":
        return finish("forecast", "预排升星和可合装备，回场复核")
    if (
        old
        or book.get("stage") != s.get("stage")
        or book.get("level") != s.get("level")
    ):
        return finish("review", "核对本轮余额和等级")
    if (
        s.get("pending_merge")
        or s.get("pending_changes")
        or s.get("busy")
        or s.get("stale")
    ):
        return finish("review", "等待上一项回执")
    if not ready:
        return finish("wait", "复核倒计时，暂停新支出")
    if vacant is None:
        return finish("review", "备战空位不明，先核对")
    shop = s.get("shop") or ()
    if len(shop) != 5:
        return finish("review", "商店不完整，先核对")
    planned = book.get("shop") or ()
    if len(planned) != 5 or any(r["name"] != shop[r["slot"] - 1] for r in planned):
        return finish("review", "商店已变，重新计算")
    policy = book.get("policy", {})
    field = {p.get("name") for k, p in s.get("roster", {}).items() if k in FIELD}
    pairs = [
        n
        for n in e.get("roll_targets", [])
        if policy.get(n, {}).get("owned", 0) % 3 == 2
    ]
    budget["targets"] = list(e.get("roll_targets", []))
    buys = [
        j
        for j in jobs
        if j["kind"] == "buy"
        and j["name"] in policy
        and j["cost"] <= spare
        and j["slot"] in range(1, 6)
        and shop[j["slot"] - 1] == j["name"]
    ]
    actual = []
    for row in buys:
        n = row["name"]
        info = policy[n]
        # The allocator can model two slots in sequence; do not treat a second
        # predicted purchase as a live merge until the first one is verified.
        if row.get("merge") and info["owned"] % 3 != 2:
            continue
        if row.get("merge") and (n in field or n in book.get("core", ())):
            actual.append(dict(row, urgent_market=235))
    if actual:
        actual.sort(key=lambda j: (j["name"] not in field, -j["cost"], j["slot"]))
        hit = actual[0]
        return finish("merge", f"第{hit['slot']}格{hit['name']}，成交后核星", [hit])
    if not vacant:
        sale = next((j for j in jobs if j["kind"] == "sell" and ready >= 2), None)
        return finish(
            "clear", "满席，先腾位或核对道具", [sale] if sale is not None else []
        )
    if budget["horizon"] == 1:
        # A known item finish beats a speculative reroll. Keep the market
        # window if there is enough time for both the item and its follow-up.
        from .choice_ahead import BASIC, RECIPES
        from .tempo import _valid_job, cost_steps

        for job in remaining:
            if (
                job["kind"] != "equip"
                or len(job.get("slots", ())) != 1
                or not _valid_job(s, job)
                or "equip" in (s.get("blocked") or ())
                or job.get("name") in (s.get("blocked") or ())
                or job["slots"][0] in (s.get("rejected_slots") or ())
            ):
                continue
            recipe = RECIPES.get(job.get("name"))
            pieces = [n for n in job["expected_gear"] if n in BASIC] + job["use"]
            needed = max(
                job.get("steps") or 1, cost_steps(job, s.get("equip_steps", 2))
            )
            if (
                recipe
                and sorted(recipe) == sorted(pieces)
                and needed <= ready < needed + (2 if pairs else 4)
            ):
                return finish("equip", f"先给{job['target']}合{job['name']}，再核余时")
    upgrades = []
    for j in buys:
        n = j["name"]
        row = policy[n]
        if row["owned"] or row.get("locked"):
            continue
        # Require a known immediate route to the field. Buying + selecting +
        # placing costs three interactions even before an extra position change.
        if ready >= 3 and (
            j["cost"] >= 4 or row.get("gains") or n in book.get("core", ())
        ):
            change = promotion(s, book, n)
            if change:
                why = (
                    f"换下{change['replace_name']}，不减已激活羁绊"
                    if change["replace"]
                    else "补已确认的上场空位"
                )
                upgrades.append(
                    dict(j, steps=3, urgent_market=174, reason=why, **change)
                )
    if upgrades:
        j = max(upgrades, key=lambda x: (x["name"] in book.get("core", ()), x["cost"]))
        budget["change"] = {
            k: j[k] for k in ("replace", "replace_name", "gains", "losses") if k in j
        }
        return finish("deploy", f"先拿{j['name']}，{j['reason']}", [j])
    if book.get("unknown_slots") or any(n not in UNITS and n != "-" for n in shop):
        return finish("review", "有未识别卡，先核牌，不盲刷")
    level = next(
        (
            j
            for j in jobs
            if j["kind"] == "level" and j.get("deploy") and j["cost"] <= spare
        ),
        None,
    )
    if level and ready >= 3:
        # XP must be affordable in one batch; do not depend on passive XP.
        return finish(
            "level",
            f"整级升人口后补{level['deploy']}",
            [dict(level, steps=3, urgent_market=177)],
        )
    # A second copy does not improve the next fight. Do not spend the final seat
    # on it if the remaining time cannot cover finding and buying its third copy.
    visible_pair = next(
        (
            j
            for j in buys
            if j["name"] in field and j["cost"] >= 4 and policy[j["name"]]["owned"] == 1
        ),
        None,
    )
    if (
        visible_pair
        and vacant >= 2
        and ready >= 2
        and not pairs
        and spare >= visible_pair["cost"] * 2
    ):
        if shop.count(visible_pair["name"]) >= 2:
            first = next(
                (
                    j
                    for j in buys
                    if j["name"] == visible_pair["name"] and not j.get("merge")
                ),
                None,
            )
            if first:
                return finish(
                    "pair",
                    f"同店两张{first['name']}，逐张复核",
                    [dict(first, steps=2, urgent_market=174)],
                )
        if (
            budget["horizon"] > 1
            and ready >= 3
            and spare >= visible_pair["cost"] * 2 + price
            and not s.get("locked")
        ):
            return finish(
                "pair",
                f"留{visible_pair['name']}对子并预留后手",
                [dict(visible_pair, steps=3, urgent_market=125)],
            )
    if s.get("locked"):
        return finish("review", "商店已锁，先核对保留目标")
    if not budget["targets"]:
        return finish("hold", "核心已够用，优先装备和有效换人")
    if not pairs and (
        vacant < 2
        or budget["horizon"] == 1
        and any(
            n in budget["targets"] and policy.get(n, {}).get("owned") == 1 for n in shop
        )
    ):
        # Do not roll away a live single to look for that same unit.
        return finish("hold", "无即时合星，先合装备或核对闲牌，勿追孤张")
    free_roll = e.get("free_rolls", 0) > 0
    roll_cost = 0 if free_roll else price
    ticket = e.get("ticket", 0)
    if type(ticket) is not int or ticket <= 0 or type(price) is not int or price <= 0:
        return finish("review", "核对目标价格及刷新费用")
    later = 1 if pairs else 3
    room = ready - later
    budget.update(
        ticket=ticket,
        followup_steps=later,
        cap=max(0, min(room, (spare - ticket) // price + int(free_roll))),
    )
    if not budget["cap"] or spare < ticket + roll_cost:
        return finish("hold", "不足以完成刷新与补强，先兑现已有战力")
    targets = pairs or budget["targets"]
    why = f"先刷一次找{'、'.join(targets[:2])}，保留{ticket}金"
    roll = dict(
        kind="roll",
        cost=roll_cost,
        priority=96,
        urgent_market=166 if pairs else 106,
        reason=why,
        steps=1 + later,
        requires_recheck=True,
    )
    return finish("roll", why, [roll])
