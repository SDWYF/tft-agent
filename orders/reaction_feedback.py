"""Offline receipts for an ordered stream of already stable observations.

The caller supplies the two-frame stability check. expect() binds one recorded
action to the last valid snapshot. No action is dispatched by this module.
"""

from collections import Counter, deque
from math import isfinite
from threading import Lock

import tft
from .engine import ITEMS, NEED, POS, RULE, UNITS, number, shop_ok
from .receipt import buy_receipt


def _time(v):
    return type(v) in (int, float) and 0 <= v <= 10**16 and isfinite(v)


def _inventory(items):
    if items is None:
        return None
    if not isinstance(items, (list, tuple)) or not all(
        isinstance(v, str) and v in ITEMS for v in items
    ):
        raise ValueError("物品栏待核实")
    return tuple(sorted(items))


def _roster(rows):
    if rows is None:
        return None
    if not isinstance(rows, dict):
        raise ValueError("名单待核实")
    result = {}
    for cell, p in rows.items():
        if isinstance(p, str):
            p = {"name": p}
        if (
            cell not in POS
            or not isinstance(p, dict)
            or not isinstance(p.get("name"), str)
            or p["name"] not in UNITS
        ):
            raise ValueError("未知弈子或格位")
        stars = p.get("stars")
        if stars is not None and not number(stars, 1, 3):
            raise ValueError("星级待核实")
        result[cell] = (p["name"], stars, _inventory(p.get("gear")))
    return result


def _stage(s):
    v = s.get("stage") or s.get("round")
    return v if isinstance(v, str) and v in tft.tab()["schedule"] else None


def _snapshot(s):
    stage = _stage(s)
    level = s.get("level")
    xp = s.get("xp")
    shop = s.get("shop")
    market = s.get("market_only") is True
    # A missing level must not create one, or turn an unknown phase into
    # preparation. Only the public shop and balance are used in this mode.
    if market:
        xp = None
    if (
        not stage
        or not (number(level, 1, 10) or (market and level is None))
        or not number(s.get("gold"))
        or not isinstance(shop, (tuple, list))
        or not shop_ok(list(shop))
        or (xp is not None and not number(xp, 0, (NEED[level] or 1) - 1))
        or not (
            s.get("phase") in ("prepare", "combat")
            or (market and s.get("phase") == "unknown")
        )
        or s.get("mode", "normal") not in ("normal", "standard", "Standard19")
        or any(
            s.get(k)
            for k in (
                "needs_recheck",
                "pending_changes",
                "stale",
                "dragging",
                "menu",
                "choice",
                "occluded",
                "pending_merge",
                "selected",
                "unknowns",
            )
        )
        or s.get("confirmed") is False
        or s.get("own_board") is False
        or not _time(s.get("age_ms", 0))
        or s.get("age_ms", 0) > 360
    ):
        return None
    try:
        return dict(
            stage=stage,
            phase=s["phase"],
            market_only=market,
            level=level,
            xp=xp,
            gold=s["gold"],
            shop=list(shop),
            roster=None if market else _roster(s.get("roster", s.get("pieces"))),
            items=None if market else _inventory(s.get("items")),
        )
    except ValueError:
        return None


def _action(raw, before):
    """Keep a small allowlist. Never retain reasons, raw ids, images or account ids."""
    if not isinstance(raw, dict):
        return None
    op = raw.get("op") or raw.get("kind")
    if op not in ("buy", "sell", "move", "swap", "equip", "roll", "xp", "level"):
        return None
    if raw.get("stage", raw.get("round", before["stage"])) != before["stage"]:
        return None
    a = dict(kind=op, name=None, slot=None)
    if op == "buy":
        slot = raw.get("slot")
        if not number(slot, 1, 5):
            return None
        name = before["shop"][slot - 1]
        if (
            name not in UNITS
            or raw.get("name", name) != name
            or before["gold"] < UNITS[name]["cost"]
            or raw.get("cost", UNITS[name]["cost"]) != UNITS[name]["cost"]
        ):
            return None
        a.update(slot=slot, name=name)
    elif op in ("sell", "move", "swap", "equip"):
        src = raw.get("src")
        dst = raw.get("dst")
        cell = dst if op == "equip" else src
        if cell not in POS:
            return None
        pieces = before["roster"]
        if pieces is not None and cell not in pieces:
            return None
        unit = pieces[cell] if pieces else None
        name = raw.get("name", unit[0] if unit else None)
        if not isinstance(name, str) or name not in UNITS or (unit and unit[0] != name):
            return None
        a.update(name=name)
        if op == "equip":
            item = raw.get("item")
            if (
                not isinstance(item, str)
                or item not in ITEMS
                or (before["items"] is not None and item not in before["items"])
            ):
                return None
            a.update(item=item, dst=dst)
        elif op == "sell":
            if unit and raw.get("stars", unit[1]) != unit[1]:
                return None
            a.update(src=src)
        else:
            if (
                dst not in POS
                or dst == src
                or (pieces is not None and (dst in pieces) != (op == "swap"))
            ):
                return None
            if (
                op == "swap"
                and pieces
                and raw.get("other", pieces[dst][0]) != pieces[dst][0]
            ):
                return None
            a.update(src=src, dst=dst)
    elif op in ("level", "xp") and (
        before["level"] == 10 or before["gold"] < RULE["buy_xp_cost"]
    ):
        return None
    elif op == "roll" and before["gold"] < RULE["reroll_cost"]:
        return None
    return a


def _copies(r):
    counts = Counter()
    for name, stars, _ in r.values():
        if stars is None:
            return None
        counts[name] += 3 ** (stars - 1)
    return counts


def _buy_roster(left, right, name):
    if left is None or right is None:
        return None
    a, b = _copies(left), _copies(right)
    if a is not None and b is not None:
        a[name] += 1
        return a == b
    added = right.keys() - left.keys()
    return (
        len(added) == 1
        and right[next(iter(added))][0] == name
        and all(right.get(k) == v for k, v in left.items())
    )


def _equip_ok(a, b, c):
    key, item = c["dst"], c["item"]
    if a["items"] is None or b["items"] is None or a["roster"][key][2] is None:
        return None
    if Counter(a["items"]) != Counter(b["items"]) + Counter([item]):
        return False
    name, stars, worn = a["roster"][key]
    gear = list(worn)
    if ITEMS[item]["category"] == "散件":
        comp = next((v for v in gear if ITEMS[v]["category"] == "散件"), None)
        if comp:
            matches = [
                n
                for n, q in ITEMS.items()
                if q["category"] == "可合成"
                and Counter(q["components"]) == Counter([comp, item])
            ]
            if len(matches) != 1:
                return None
            gear.remove(comp)
            item = matches[0]
    expect = dict(a["roster"])
    expect[key] = (name, stars, tuple(sorted(gear + [item])))
    return expect == b["roster"]


def _check(a, b, c, bound):
    """Return verdict and whether the roster independently corroborates it."""
    op = c["kind"]
    spent = a["gold"] - b["gold"]
    same = a["shop"] == b["shop"]
    left, right = a["roster"], b["roster"]
    if op not in ("level", "xp") and (
        (a["level"] is not None and b["level"] is not None and a["level"] != b["level"])
        or (a["xp"] is not None and b["xp"] is not None and a["xp"] != b["xp"])
    ):
        return "conflict", False
    if op == "buy":
        price = UNITS[c["name"]]["cost"]
        verdict = buy_receipt(
            a["gold"], price, a["shop"], c["slot"], b["gold"], b["shop"], 2
        )
        if verdict != "confirmed":
            return verdict, False
        verified = _buy_roster(left, right, c["name"])
        if verified is False:
            if not bound and left == right:
                # A stale manual roster cannot substantiate the observed debit.
                return "confirmed", False
            return ("wait" if left == right else "conflict"), False
        return "confirmed", bool(verified)
    if op == "roll":
        if spent not in (0, RULE["reroll_cost"]):
            return "conflict", False
        return (
            "confirmed" if spent and not same and "-" not in b["shop"] else "wait"
        ), False
    if not same:
        return "conflict", False
    if op in ("level", "xp"):
        if a["xp"] is None or b["xp"] is None:
            return "wait", False
        if spent not in (0, RULE["buy_xp_cost"]):
            return "conflict", False
        level = a["level"]
        xp = a["xp"] + RULE["buy_xp_gain"]
        while level < 10 and xp >= NEED[level]:
            xp -= NEED[level]
            level += 1
        if level == 10:
            xp = 0
        if not spent or (a["level"], a["xp"]) == (b["level"], b["xp"]):
            return "wait", False
        ok = (level, xp) == (b["level"], b["xp"]) and (
            op != "level" or level > a["level"]
        )
        return ("confirmed" if ok else "conflict"), False
    if left is None or right is None or left == right:
        return "wait", False
    if op == "equip":
        ok = _equip_ok(a, b, c)
        if ok is None or (not ok and a["items"] == b["items"]):
            return "wait", False
        ok = ok and spent == 0
    else:
        src = c["src"]
        expected = dict(left)
        unit = expected.pop(src)
        if op == "sell":
            if unit[1] != 1 or spent == 0:
                return "wait", False
            ok = spent == -UNITS[unit[0]]["cost"] and expected == right
            if (
                unit[2] is not None
                and a["items"] is not None
                and b["items"] is not None
            ):
                ok = ok and Counter(a["items"] + unit[2]) == Counter(b["items"])
        else:
            dst = c["dst"]
            if op == "swap":
                expected[src] = expected[dst]
            expected[dst] = unit
            ok = spent == 0 and expected == right
    return ("confirmed" if ok else "conflict"), bool(ok)


def _candidate(a, b):
    """Infer only an isolated change, never manufacture a recorded command."""
    diff = [j for j, (x, y) in enumerate(zip(a["shop"], b["shop"]), 1) if x != y]
    if diff:
        if len(diff) == 1 and b["shop"][diff[0] - 1] == "-":
            return _action(dict(op="buy", slot=diff[0]), a)
        if (
            len(diff) >= 2
            and "-" not in b["shop"]
            and not (a["market_only"] or b["market_only"])
        ):
            return _action(dict(op="roll"), a)
        return None
    if a["market_only"] or b["market_only"]:
        return None
    if a["gold"] - b["gold"] == RULE["buy_xp_cost"]:
        return _action(dict(op="level" if b["level"] > a["level"] else "xp"), a)
    left, right = a["roster"], b["roster"]
    if left is None or right is None:
        return None
    out = left.keys() - right.keys()
    added = right.keys() - left.keys()
    if len(out) == 1 and len(added) <= 1:
        src = next(iter(out))
        if added:
            return _action(dict(op="move", src=src, dst=next(iter(added))), a)
        return _action(dict(op="sell", src=src), a)
    if out or added:
        return None
    changed = sorted(k for k in left if left[k] != right[k])
    if len(changed) == 2:
        return _action(dict(op="swap", src=changed[0], dst=changed[1]), a)
    if len(changed) == 1 and a["items"] is not None and b["items"] is not None:
        used = list((Counter(a["items"]) - Counter(b["items"])).elements())
        if len(used) == 1:
            return _action(dict(op="equip", item=used[0], dst=changed[0]), a)


class FeedbackLedger:
    """One pending historical action at a time. Calls use a single ms clock."""

    def __init__(self, timeout_ms=2500):
        if not _time(timeout_ms) or not timeout_ms:
            raise ValueError("需要正数毫秒数")
        self.timeout_ms = timeout_ms
        self._lock = Lock()
        self._ids = deque(maxlen=128)
        self._last = self._at = -1
        self._base = None
        self._pending = None
        self._clean = False

    @property
    def pending(self):
        with self._lock:
            return self._pending is not None

    def expect(self, action, now_ms):
        """Bind a historical action. False means no valid association was made."""
        with self._lock:
            if (
                not _time(now_ms)
                or now_ms < self._last
                or self._pending
                or not self._base
                or not self._clean
                or self._base["market_only"]
                or now_ms - self._at > self.timeout_ms
            ):
                return False
            c = _action(action, self._base)
            if not c:
                return False
            ident = action.get("id")
            if ident is not None:
                if type(ident) not in (int, str) or (
                    isinstance(ident, str) and not ident.strip()
                ):
                    return False
                token = hash((type(ident), ident))
                if token in self._ids:
                    return False
                self._ids.append(token)
            self._pending = c
            self._last = self._at = now_ms
            return True

    def _event(self, c, status, reason, after=None, verified=False):
        a = self._base
        bound = self._pending is not None
        ev = dict(
            reason=reason,
            stage=a["stage"],
            gold_before=a["gold"],
            gold_after=after["gold"] if after else None,
            roster_available=bool(
                after and a["roster"] is not None and after["roster"] is not None
            ),
            roster_verified=verified,
            action_recorded=bound,
            market_only=bool(a["market_only"] or (after and after["market_only"])),
            phase_before=a["phase"],
            phase_after=after["phase"] if after else None,
        )
        if after:
            ev["changed_slots"] = [
                i for i, (x, y) in enumerate(zip(a["shop"], after["shop"]), 1) if x != y
            ]
            if c["kind"] == "buy":
                ev.update(
                    cost=UNITS[c["name"]]["cost"],
                    scope="shop_gold_roster" if verified else "shop_gold",
                )
            if c["kind"] in ("level", "xp"):
                ev.update(
                    level_before=a["level"],
                    level_after=after["level"],
                    xp_before=a["xp"],
                    xp_after=after["xp"],
                )
        return dict(
            **c,
            status=status,
            source="recorded" if bound else "inferred",
            evidence=ev,
            read_only=True,
        )

    def observe(self, s, now_ms):
        """Return only newly resolved receipts. No caller objects are retained."""
        with self._lock:
            if not _time(now_ms) or now_ms <= self._last:
                return []
            self._last = now_ms
            raw = s if isinstance(s, dict) else {}
            b = _snapshot(raw)
            self._clean = b is not None
            a = self._base
            market = bool(a and b and (a["market_only"] or b["market_only"]))
            reset = None
            if raw.get("stop_requested") or raw.get("phase") == "result":
                reset, b = "stopped", None
            elif raw.get("mode", "normal") not in ("normal", "standard", "Standard19"):
                reset = "mode_changed"
            elif a and _stage(raw) and _stage(raw) != a["stage"]:
                reset = "stage_changed"
            elif (
                a
                and raw.get("phase")
                in ("prepare", "combat", "carousel", "armory", "augment")
                and raw.get("phase") != a["phase"]
                and not (market and not self._pending)
            ):
                reset = "phase_changed"
            elif now_ms - self._at > self.timeout_ms:
                reset = "timeout"
            events = []
            if reset:
                if self._pending:
                    events.append(self._event(self._pending, "uncertain", reset))
                self._base = self._pending = None
            elif b is None or (b["market_only"] and self._pending):
                return []
            elif a and b != a:
                c = self._pending or _candidate(a, b)
                if market and c and c["kind"] != "buy":
                    c = None
                if c:
                    verdict, verified = _check(a, b, c, self._pending is not None)
                    if verdict == "confirmed":
                        events.append(
                            self._event(
                                c,
                                "confirmed" if self._pending else "possible",
                                "matched",
                                b,
                                verified,
                            )
                        )
                    elif self._pending:
                        if verdict == "wait":
                            return []
                        events.append(self._event(c, "rejected", "conflict", b))
                self._pending = None
            elif self._pending:
                return []
            self._base, self._at = b, now_ms
            return events
