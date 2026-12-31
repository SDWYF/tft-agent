"""Minimal offline purchase audit, one outstanding action at a time."""

UNKNOWN = {"", "?", "？", "未知", "未识别", "unknown", "null", "none"}


def known_shop(shop):
    return (
        isinstance(shop, list)
        and len(shop) == 5
        and all(isinstance(v, str) and v == v.strip() and v.casefold() not in UNKNOWN for v in shop)
    )


def buy_receipt(
    before_gold: int,
    cost: int,
    before_shop: list,
    slot: int,
    after_gold: int,
    after_shop: list,
    stable: int,
) -> str:
    """Only a stable target disappearance plus matching spend allows progress."""
    if not all(type(v) is int for v in (before_gold, cost, slot, after_gold, stable)):
        return "wait"
    if not (1 <= slot <= 5 and 0 < cost <= before_gold and 0 <= after_gold):
        return "conflict"
    if not all(known_shop(x) for x in (before_shop, after_shop)):
        return "wait"
    if before_shop[slot - 1] == "-":
        return "conflict"
    for idx, (a, b) in enumerate(zip(before_shop, after_shop), 1):
        if idx != slot and a != b:
            return "conflict"
        if idx == slot and b not in (a, "-"):
            return "conflict"
    if before_gold - after_gold not in (0, cost):
        return "conflict"
    if stable < 2 or before_gold - after_gold != cost or after_shop[slot - 1] != "-":
        return "wait"
    return "confirmed"
