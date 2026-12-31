"""Independent, read-only tactics for the round scheduler.

Each task consumes its own snapshot. Use job_key again when a result arrives,
then call briefing.combine on the current frame, never a cached queue.
"""

from __future__ import annotations

from copy import deepcopy

from . import choice_ahead, econ_comp, formation
from .tempo import blocked_reason
from .engine import ITEMS

_COMMON = (
    "mode",
    "stage",
    "level",
    "health",
    "roster",
    "blocked_cells",
    "anvil_slots",
    "normal_coordination",
)
_ECON = (
    "xp_banked",
    "temporary_bought",
    "macro_control",
    "lineup_focus",
    "set",
    "patch",
    "route_id",
    "rivals",
    "recent_loss",
    "loss_age_ms",
    "at_risk_of_repeat_loss",
    "gold",
    "xp",
    "xp_needed",
    "xp_cost",
    "xp_gain",
    "natural_xp",
    "shop",
    "rank",
    "items",
    "emblems",
    "augments",
    "plan",
    "unlocked",
    "pressure",
    "reserve",
    "free_rolls",
    "reroll_cost",
    "streak",
    "phase",
)
_GEAR = (
    "remover_charges",
    "augment_rules",
    "guide_carries",
    "item_goals",
    "guide_augments",
    "pressure",
    "phase",
    "plan",
    "lineup_focus",
    "rejected_slots",
    "gold",
    "xp",
    "items",
    "rank",
    "augments",
    "fight_seconds",
    "item_age_rounds",
    "reforge_outcomes",
    "reforge_outcomes_verified",
    "offers",
    "offer_kind",
    "can_refresh",
)
_BOARD = (
    "guide_units",
    "guide_carries",
    "guide_positions",
    "absent_bench",
    "plan",
    "routes",
    "policy",
    "protect",
    "protected",
    "top_items",
    "phase",
    "lineup_focus",
    "threat_side",
)


def _basis(name, s):
    """Project once by rule for both computation and invalidation."""
    if name not in TACTICS:
        raise KeyError(name)
    if s.get("mode") not in ("normal", "trial"):
        raise ValueError("模式未确认")
    fields = _COMMON
    if name == "gear":
        fields += _GEAR
        # Only the augment scores use shop-dependent paths. The tray, item
        # choices and current augment effects depend on confirmed holdings.
        if s.get("offers") and s.get("offer_kind", "augment") == "augment":
            fields += ("shop",)
    else:
        if name == "formation":
            fields += _BOARD
        if name == "market" or econ_comp.BENCH.issubset(
            set(s.get("roster") or {})
            | set(s.get("blocked_cells") or ())
            | set(s.get("anvil_slots") or ())
        ):
            fields += _ECON
        else:
            fields += ("gold",)
    out = {k: s[k] for k in fields if k in s}
    if name == "formation" and s.get("normal_coordination"):
        # Only a change across the window boundary invalidates cached formation work.
        out["carry_window"] = (s.get("seconds_left") or 0) >= 5
    if out.get("normal_coordination") and out.get("anvil_slots"):
        out["blocked_cells"] = sorted(
            set(s.get("blocked_cells") or ()) | set(out["anvil_slots"])
        )
    if "augments" in fields:
        a = s.get("active_augments") or s.get("augments") or []
        out["augments"] = [a] if isinstance(a, (str, dict)) else a
    if "fight_seconds" in fields and s.get("expected_fight_seconds") is not None:
        out["fight_seconds"] = s["expected_fight_seconds"]
    if "xp" in fields:
        out.setdefault("xp", None)
    # Hidden tray is unknown to the gear worker. The economy planner can
    # still price real cards, without crediting any unseen components.
    if name != "gear" and out.get("items") is None:
        out.pop("items", None)
    for field in ("blocked_cells", "protect", "protected", "unlocked"):
        if out.get(field) is None:
            out.pop(field, None)
    if "shop" in fields:
        shop = s.get("shop")
        if not isinstance(shop, (list, tuple)) or len(shop) != 5:
            out["shop"] = ["?"] * 5
        else:
            out["shop"] = [n if isinstance(n, str) else "?" for n in shop]
    out["roster"] = dict(sorted((s.get("roster") or {}).items()))
    out["hold"] = bool(blocked_reason(s)) or not isinstance(s.get("roster"), dict)
    out["overlay"] = bool(
        s.get("offers") or s.get("menu") or s.get("choice") or s.get("carousel")
    )
    return out


def _freeze(value):
    # Mixed integer/string tray indices and 1 vs True are distinct observations.
    tag = type(value).__name__
    if isinstance(value, dict):
        return tag, frozenset((_freeze(k), _freeze(v)) for k, v in value.items())
    if isinstance(value, (list, tuple)):
        return tag, tuple(map(_freeze, value))
    if isinstance(value, (set, frozenset)):
        return tag, frozenset(map(_freeze, value))
    return tag, value


def job_key(name, s):
    """Immutable dependencies only. Clock, loot and arbiter are checked at merge."""
    return name, _freeze(_basis(name, s))


def _verified(s):
    return all(
        isinstance(p, dict)
        and p.get("confirmed", True)
        and p.get("name") in econ_comp.UNITS
        and type(p.get("stars")) is int
        and 1 <= p["stars"] <= 3
        and k in econ_comp.FIELD | econ_comp.BENCH
        and k not in (s.get("blocked_cells") or ())
        for k, p in s["roster"].items()
    )


def _ready(s):
    return (
        not s["hold"]
        and bool(s.get("stage"))
        and type(s.get("level")) is int
        and 1 <= s["level"] <= 10
        and type(s.get("health")) is int
        and s["health"] > 0
        and type(s.get("gold")) is int
        and s["gold"] >= 0
        and _verified(s)
    )


def market(s):
    """Allocate actual visible slots jointly, including copies and bench space."""
    state = deepcopy(_basis("market", s))
    if not _ready(state):
        return dict(
            book=dict(unknown_slots=[1, 2, 3, 4, 5], economy={}, routes=[], policy={}),
            shop=[],
        )
    book = econ_comp.plan(state)
    candidates = []
    if state.get("phase") == "prepare" and not state["overlay"]:
        candidates = [r for r in book["shop"] if r["action"] in ("buy", "temporary")]
        candidates.sort(
            key=lambda r: (r["action"] == "buy", book["policy"][r["name"]]["priority"]),
            reverse=True,
        )
    result = dict(book=book, shop=candidates)
    if state.get("normal_coordination") and not state["overlay"]:
        # A single useful pair is an option, never a reason to roll down.
        # Keep a spare bench and the current interest tier for non-core cards.
        held = {
            p["name"]: p for k, p in state["roster"].items() if k in econ_comp.FIELD
        }
        targets = []
        for r in book["shop"]:
            if r["action"] != "buy":
                continue
            name = r["name"]
            if (
                r.get("merge")
                or name in book["core"]
                or name in state.get("lineup_focus", ())
            ):
                targets.append(r)
                continue
            p = held.get(name)
            if (
                p
                and p["stars"] == 1
                and (p.get("gear") or "坦克" in econ_comp.UNITS[name]["role"])
                and sum(v["name"] == name for v in state["roster"].values()) == 1
                and state["gold"] - r["cost"] >= min(50, state["gold"] // 10 * 10)
            ):
                targets.append(dict(r, optional_pair=True))
        targets.sort(key=lambda r: (bool(r.get("optional_pair")), not r.get("merge")))
        result["combat_shop"] = targets
    return result


def gear(s):
    """Rank items, components and real offers without waiting for a market book."""
    state = deepcopy(_basis("gear", s))
    safe = not state["hold"] and _verified(state)
    if not safe:
        state["paused"] = True
    prepared = choice_ahead.prepare(state)
    choice = None
    if state.get("offers"):
        if not _ready(state):
            prepared["ready"] = False
        choice = choice_ahead.decide(
            prepared,
            state["offers"],
            state.get("offer_kind", "augment"),
            state.get("can_refresh"),
        )
    from .gear_steward import inventory_report, proposals

    ready = bool(
        safe
        and state.get("normal_coordination")
        and not state["overlay"]
        and state.get("items")
    )
    allocations = (
        proposals(dict(state, items=[n for n in state["items"] if n in ITEMS]))[0]
        if ready
        else []
    )
    if ready:
        from .local_relay import rotation

        proposal = rotation(state)
        if proposal:
            allocations.append(proposal)
            allocations.sort(key=lambda row: -row["score"])
    return dict(
        allocations=allocations,
        equipment=inventory_report(state) if _verified(state) else None,
        gear_jobs=prepared["jobs"] if safe and not state["overlay"] else [],
        gear_summary=prepared["gear_summary"],
        top_items=prepared["top_items"][:10],
        augment_plan=prepared["augment_plan"],
        choice=choice,
        crafts=prepared.get("crafts"),
        reforge=prepared.get("reforge"),
        item_policy=prepared.get("item_policy"),
        transfer=prepared.get("transfer") if safe and not state["overlay"] else None,
    )


def board(s, *, market_book=None):
    """Score holdings directly. A full bench also requires current sale evidence."""
    state = deepcopy(_basis("formation", s))
    if not _ready(state):
        return dict(
            formation=dict(jobs=[], target={}, summary="先核对本轮信息和棋子身份")
        )
    # formation.plan normally backfills a missing policy from the economy
    # planner. Omit shop for ordinary layouts so rerolls cannot evict a piece.
    allow_sale = False
    if "shop" in state and not state["overlay"]:
        # A synchronous review can share the same frame's economic result.
        book = market_book if market_book is not None else econ_comp.plan(state)
        # Do not let a missing market result make a merge look like a sale.
        # Revalidate against the same visible shop even if a prior policy exists.
        protect = set(state.get("protect", ())) | set(book["core"])
        for n, row in (state.get("policy") or {}).items():
            if row.get("action") == "buy" or row.get("gains"):
                protect.add(n)
        if state.get("routes"):
            protect.update(state["routes"][0].get("core", ()))
        state.update(policy=book["policy"], routes=book["routes"], protect=protect)
        allow_sale = (
            not book["unknown_slots"]
            and any(n in econ_comp.UNITS for n in state["shop"])
            and not any(row.get("merge") for row in book["shop"])
            and not (
                set(state.get("blocked_cells", ()))
                - set(state.get("anvil_slots") or ())
            )
            and (
                state.get("phase") == "prepare"
                or (state.get("phase") == "combat" and state.get("normal_coordination"))
            )
        )
    else:
        state.pop("shop", None)
    result = formation.plan(state)
    extra = {}
    if state.get("normal_coordination") and not state["overlay"]:
        from .positioning import propose

        extra["position"] = propose(state, result)
        if allow_sale:
            extra["sale"] = next(
                (j for j in result["jobs"] if j["kind"] == "sell"), None
            )
    if state["overlay"]:
        result["jobs"] = []
    elif not allow_sale:
        result["jobs"] = [j for j in result["jobs"] if j["kind"] != "sell"]
    return dict(formation=result, **extra)


TACTICS = {"market": market, "gear": gear, "formation": board}
