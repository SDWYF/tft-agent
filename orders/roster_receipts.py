"""Match-local identity ledger. No right clicks on a healthy known position."""

from copy import deepcopy
from .engine import BENCH, UNITS, shop_ok


def known(p):
    return bool(
        p
        and p.get("name") in UNITS
        and type(p.get("stars")) is int
        and 1 <= p["stars"] <= 4
        and p.get("confirmed", True)
        and not p.get("uncertain")
    )


def stable_shop(shop):
    return shop_ok(shop) or (
        isinstance(shop, list)
        and len(shop) == 5
        and shop.count("?") == 1
        and all(v in ("-", "?") or v in UNITS for v in shop)
    )


def review(
    roster, visible, *, previous=None, stable=True, requested=None, conflicts=()
):
    """Only stable, ambiguous cells need a detail panel. Never infer an empty
    square from a battle frame. Occupancy is not identity by itself."""
    if not stable:
        return dict(check=[], reuse=[], missing=[], hold=True)
    visible = set(visible)
    unchanged = visible if previous is None else visible.intersection(previous)
    inspect = unchanged if requested is None else unchanged.intersection(requested)
    uncertain = set(conflicts) | {k for k in inspect if not known(roster.get(k))}
    return dict(
        check=sorted(inspect & uncertain),
        reuse=sorted(inspect - uncertain),
        missing=sorted(set(roster) - visible),
        hold=bool(visible - unchanged),
    )


def buy_delta(roster, before, after, slot, name):
    """Require purchase evidence plus a unique landing or a unique merge.
    Unrelated loot, equipped pair, chained stars or floating units stay pending.
    """
    if (
        type(slot) is not int
        or not 1 <= slot <= 5
        or name not in UNITS
        or not stable_shop(before["shop"])
        or before["shop"][slot - 1] != name
        or before.get("round") != after.get("round")
        or not before.get("round")
        or set(before["loc"]) != set(roster)
        or not all(known(x) for x in roster.values())
    ):
        return
    shop = list(before["shop"])
    shop[slot - 1] = "-"
    if after.get("shop") != shop or not all(
        type(a.get("gold")) is int for a in (before, after)
    ):
        return
    if before["gold"] - after["gold"] > UNITS[name]["cost"]:
        return
    old, new = set(roster), set(after["loc"])
    added = new - old
    gone = old - new
    pair = [k for k, p in roster.items() if p["name"] == name and p["stars"] == 1]
    if len(pair) < 2 and len(added) == 1 and added <= set(BENCH) and not gone:
        cell = next(iter(added))
        return dict(
            kind="arrival",
            cell=cell,
            stars=1,
            roster={**deepcopy(roster), cell: dict(name=name, stars=1, gear=[])},
        )
    if (
        len(pair) != 2
        or added
        or len(gone) != 1
        or not gone <= set(pair)
        or any(roster[k].get("gear") != [] for k in pair)
        or sum(p["name"] == name and p["stars"] == 2 for p in roster.values()) >= 2
    ):
        return
    keep = next(iter(set(pair) - gone))
    people = deepcopy(roster)
    people.pop(next(iter(gone)))
    people[keep]["stars"] = 2
    return dict(kind="merge", cell=keep, stars=2, roster=people)
