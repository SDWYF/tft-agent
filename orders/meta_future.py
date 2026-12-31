"""Stage-dependent score weights and compact replay inputs for local ranking."""

from __future__ import annotations

import json
from .engine import NEED, RULE, UNITS, CELLS

MAX_BUDGET = 30

# Candidate cap, intended commitment, field evidence, prior, future and inertia.
STAGES = {
    1: (5, "开放观察", 0.10, 2.6, 0.55, 0.0),
    2: (3, "保留三路", 0.23, 2.25, 1.15, 0.0),
    3: (2, "比较主线", 0.51, 1.55, 1.25, 2.0),
    4: (1, "确认主线", 0.85, 1.05, 1.10, 6.0),
    5: (1, "主线补强", 1.05, 0.65, 0.9, 9.0),
}


def profile(stage, urgent):
    try:
        phase = max(1, min(int(str(stage).split("-")[0]), 5))
    except (ValueError, TypeError):
        phase = 3
    cap, label, field, prior, future, inertia = STAGES[phase]
    if urgent:
        field = max(0.95, field)
        future *= 0.55
        prior = min(prior, 0.9)
    return dict(
        stage=phase,
        cap=cap,
        label=label,
        field=field,
        prior=prior,
        future=future,
        inertia=inertia,
    )


def snapshot(s):
    fields = (
        "mode",
        "set",
        "level",
        "gold",
        "xp",
        "xp_needed",
        "natural_xp",
        "xp_cost",
        "xp_gain",
        "reserve",
        "free_rolls",
        "reroll_cost",
        "shop",
        "unlocked",
        "verified_enemy_copies",
        "active_augments",
        "augments",
        "health",
        "stage",
        "previous_route",
    )
    data = {k: s[k] for k in fields if k in s}
    data["roster"] = {
        c: {k: p[k] for k in ("name", "stars", "confirmed") if k in p}
        for c, p in (s.get("roster") or {}).items()
        if c not in (s.get("blocked_cells") or ())
    }
    # The clock advances on every frame. Keep it out of all scoring keys.
    return json.dumps(
        data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=sorted
    )


def _coverage(board, field, owned):
    """Bench coverage helps, but is not equivalent to a deployed unit."""
    if not board:
        return 0.0
    return (len(board & field) + 0.5 * len((board & owned) - field)) / len(board)


def _cost(s, key, fallback):
    value = s.get(key)
    return value if type(value) is int and value > 0 else fallback


def _expansion(s, route, board, field, owned, budget):
    """Compare one extra slot on its own budget. This never orders an XP click."""
    from .future_odds import forecast

    level = s["level"]
    next_board = route.board.get(level + 1)
    if not board or not next_board or level >= 10:
        return {}
    # Keep the list separate from the estimated marginal gain. A held bench
    # unit can actually fill a new slot. An unlock condition is not a purchase.
    staged = next_board - field
    occupied = sum(
        UNITS[p["name"]]["slots"] for pos, p in s["roster"].items() if pos in CELLS
    )
    ready = sorted(
        n for n in staged & owned if UNITS[n]["slots"] == 1 and occupied == level
    )
    seen = owned | set(s.get("unlocked") or ()) | set(s.get("shop") or ())
    locked = sorted(n for n in staged - seen if UNITS[n].get("unlock"))
    unlocks = {n: UNITS[n]["unlock"]["condition"] for n in locked}
    cap = _cost(s, "xp_needed", NEED[level])
    gain = _cost(s, "xp_gain", RULE["buy_xp_gain"])
    price = _cost(s, "xp_cost", RULE["buy_xp_cost"])
    xp = s.get("xp")
    known = type(xp) is int and 0 <= xp < cap
    # With no XP reading, quote the upper cost (start at zero). Do not
    # credit unconfirmed XP, a missing purchase, or a skipped level.
    cost = ((cap - (xp if known else 0) + gain - 1) // gain) * price
    result = dict(
        level=level + 1,
        add=sorted(next_board - board),
        bench=ready,
        unlock=unlocks,
        xp_known=known,
        immediate_cost=cost if known else None,
        max_cost=cost,
        need_xp=max(0, cap - budget // price * gain),
        gain=0.0,
    )
    supported = _coverage(next_board, field, owned)
    if not known:
        result["reason"] = "核实经验后再判断升人口"
    if supported < 0.4 or not (staged - set(locked)) or (not known and not ready):
        return result
    natural = s.get("natural_xp", RULE["natural_xp"])
    use_natural = (
        known and type(natural) is int and natural >= 0 and xp + natural * 3 >= cap
    )
    if use_natural:
        # Natural progression and the costed branch are alternatives, never
        # added together. No paid XP purchase inside the inner forecast.
        cost = 0
        upgraded = dict(s, xp_cost=MAX_BUDGET + 1)
    elif cost <= budget:
        upgraded = dict(s, level=level + 1, xp=None, xp_needed=None)
    else:
        return result
    if known:
        # The expansion plan prices the next template instead of crediting
        # every purchase from the current-level shopping plan a second time.
        projected = forecast(
            upgraded,
            core=route.carries,
            goals=tuple(sorted(next_board)),
            chase=tuple(sorted(route.chase)),
            budget=budget - cost,
        )
        purchase = projected.get("gain", 0.0) * (0.25 + 0.75 * supported)
        result.update(
            rolls=projected.get("rolls"),
            purchase_reserve=projected.get("purchase_reserve"),
        )
    else:
        # Even the worst-case XP bill fits. Score only a confirmed spare
        # piece and discount its value until the progress bar is read.
        purchase = 0.0
    spare = max(
        (
            0.45 * (0.9 + 0.35 * min(5, UNITS[n]["cost"]))
            for n in ready
            if UNITS[n]["slots"] == 1
        ),
        default=0.0,
    )
    result.update(
        quoted_xp=cost,
        natural=use_natural,
        seat=round(spare, 3),
        gain=round((purchase + spare) * (1.0 if known else 0.5), 3),
    )
    return result


def strategy(s, route, board, profile, viable):
    from .future_odds import forecast
    from .augment_impact import impact

    # TFTez is an independent endpoint check with no equivalent current-level goal.
    if not route.board:
        return {}, {}, 0
    effect = impact(
        s,
        linked=tuple(sorted(route.augments)),
        traits=tuple(sorted(route.traits)),
        units=tuple(sorted(route.units)),
        style=route.style,
    )
    if effect.get("conflicts"):
        return {}, effect, 0
    # Isolate the unspent-XP branch by pricing any purchase above its budget.
    # _expansion charges the actual XP price on its own branch.
    estimate = forecast(
        dict(s, xp_cost=MAX_BUDGET + 1),
        core=route.carries,
        goals=tuple(sorted(board)),
        chase=tuple(sorted(route.chase)),
        budget=MAX_BUDGET,
    )
    if board and profile["stage"] >= 2:
        field = {p["name"] for pos, p in s["roster"].items() if pos in CELLS}
        owned = {p["name"] for p in s["roster"].values()}
        coverage = _coverage(board, field, owned)
        useful = estimate.get("gain", 0.0) * (0.25 + 0.75 * coverage)
        expansion = _expansion(s, route, board, field, owned, estimate["budget"])
        estimate.update(
            coverage=round(coverage, 4),
            usable_gain=round(useful, 3),
            expansion=expansion,
            effective_gain=round(max(useful, expansion.get("gain", 0.0)), 3),
        )
    previous = s.get("previous_route")
    if isinstance(previous, dict):
        previous = previous.get("id")
    inertia = profile["inertia"] if previous == route.id and viable else 0
    return estimate, effect, inertia


def plan_shape(s, view, urgent):
    phase = profile(s.get("stage"), urgent)
    choices = view["pivot"]
    cap = phase["cap"]
    kind = phase["label"]
    if choices and phase["stage"] == 3:
        row = choices[0]
        margin = row["score"] - choices[1]["score"] if len(choices) > 1 else 100
        owned = row["owned_carry"] and row["held"] >= 3
        proof = bool(
            row["perks"]
            or row["emblems"]
            or row["equipped"] >= 2
            or row["augment"].get("bonus", 0) >= 6
        )
        if margin >= 6 and owned and proof:
            cap, kind = 1, "主线明确"
    return dict(
        stage=phase["stage"],
        commitment=kind,
        weights=phase,
        candidate_count=min(len(choices), cap),
        pivot=choices[:cap],
        alternatives=choices[cap : cap + 1],
    )
