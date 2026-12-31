"""Side-effect-free accounting. Observations own facts, tickets own short-lived predictions.

One writer per ReviewSession. PTS and TTL are seconds. No wall clock, UI or I/O.
"""

from collections import Counter
from copy import deepcopy
from math import isfinite

from . import atomic_ops
from .engine import (
    ITEMS,
    BENCH,
    POS,
    UNITS,
    equip,
    insert,
    number,
    occupancy,
    require,
    shop_ok,
)
from .state_bus import FrameStateBus


def _known(p):
    return (
        p.get("confirmed", True)
        and not p.get("uncertain")
        and isinstance(p.get("name"), str)
        and p.get("name") in UNITS
        and number(p.get("stars"), 1, 4)
    )


def _identity(p):
    uid = p.get("unit_id")
    return uid if type(uid) in (str, int) and uid not in ("", "?") else None


def _signature(p):
    gear = p.get("gear")
    return (
        p.get("name"),
        p.get("stars"),
        sorted(gear, key=str) if isinstance(gear, (list, tuple)) else None,
    )


def _identify(roster, previous, fresh, arrivals):
    """Match explicit IDs, stationary copies, then unambiguous relocations.

    Identical copies cannot prove a swap. A new star has a new local identity
    unless the source itself supplies the survivor's ID.
    """
    people = {k: dict(p) for k, p in roster.items() if isinstance(p, dict)}
    ids = Counter(_identity(p) for p in people.values())
    old = {
        pos: p
        for pos, p in previous.items()
        if _known(p) and _identity(p) is not None and _identity(p) not in ids
    }
    unmatched = {}
    for pos, p in people.items():
        uid = _identity(p)
        if not _known(p) or (uid is not None and ids[uid] > 1):
            p.update(unit_id=None, confirmed=False)
        elif uid is None:
            unmatched[pos] = p
    for stationary, exact in ((True, True), (False, True), (True, False)):
        for pos, p in list(unmatched.items()):
            if stationary:
                prior = old.get(pos)
                if not prior or _signature(prior)[:2] != _signature(p)[:2]:
                    continue
                if exact and _signature(prior) != _signature(p):
                    continue
                source = pos
            else:
                matches = [k for k, q in old.items() if _signature(q) == _signature(p)]
                if (
                    len(matches) != 1
                    or sum(_signature(q) == _signature(p) for q in unmatched.values())
                    != 1
                ):
                    continue
                source = matches[0]
            p["unit_id"] = old.pop(source)["unit_id"]
            unmatched.pop(pos)
    for pos, p in unmatched.items():
        # A purchase reserves a local ID. Bind only to an independently visible
        # matching arrival. A source ID, when present, always takes precedence.
        arrival = arrivals.get(pos)
        if (
            arrival
            and _signature(arrival) == _signature(p)
            and arrival["unit_id"] not in ids
        ):
            p["unit_id"] = arrival["unit_id"]
        else:
            p["unit_id"] = fresh()
    return people


def _paused(frame):
    return (
        frame.get("own_board") is not True
        or frame.get("phase") not in ("prepare", "combat")
        or frame.get("health") == 0
        or any(
            frame.get(k) for k in ("paused", "stale", "user_takeover", "stop_requested")
        )
    )


def _value(frame, key):
    return frame["roster"].get(key) if key in POS else frame.get(key)


def _changes(frame, step, effect, fresh):
    """Only the resource keys returned here are reserved and reconciled."""
    kind = step["kind"]
    after = {}
    if "gold_after" in effect:
        after["gold"] = effect["gold_after"]
    if kind == "roll":
        require(not frame.get("locked"), "商店已锁定")
        after["shop"] = ["?"] * 5
        return after
    if kind == "level":
        lv, xp, cap, gain = (
            frame.get(k) for k in ("level", "xp", "xp_needed", "xp_gain")
        )
        require(
            number(lv, 1, 9) and number(xp) and number(cap, xp + 1) and number(gain, 1),
            "经验或等级未知",
        )
        after["xp"] = xp + gain
        if after["xp"] >= cap:
            after.update(level=lv + 1, xp=xp + gain - cap, xp_needed=None)
        return after
    require("roster" not in frame["unreliable"], "名单未核实")
    people = deepcopy(frame["roster"])
    if kind == "buy":
        require(len(frame["shop"]) == 5, "商店不完整")
        after["shop"] = frame["shop"].copy()
        after["shop"][effect["slot"] - 1] = "-"
        require(
            all(
                isinstance(p.get("gear"), list) and all(g in ITEMS for g in p["gear"])
                for p in people.values()
                if p["name"] == step["name"]
            ),
            "同名棋子装备未知",
        )
        reserved = set(frame.get("dummy_cells") or ()) | set(
            frame.get("anvil_slots") or ()
        )
        if frame.get("free_seats") is not None:
            reserved.update(set(BENCH) - set(frame["free_seats"]))
        insert(dict(pieces=people), step["name"], reserved=reserved)
        dst = next(pos for pos, p in people.items() if "unit_id" not in p)
        people[dst].update(unit_id=fresh(), confirmed=False)
        consumed = [
            p["unit_id"]
            for pos, p in frame["roster"].items()
            if pos not in people or pos == dst
        ]
        # A merge can retain another consumed copy's cell. A nominally
        # empty seat can hold a non-unit. Require actual evidence to rebind.
        candidates = [dst]
        if consumed:
            candidates += [
                pos
                for pos, p in frame["roster"].items()
                if p.get("unit_id") in consumed
                and pos != dst
                and p["stars"] == people[dst]["stars"] - 1
                and (pos in BENCH) == (dst in BENCH)
            ]
        elif frame.get("free_seats") is None:
            candidates += [
                pos for pos in BENCH if pos not in people and pos not in reserved
            ]
        effect.update(
            candidates=candidates,
            dst=dst,
            stars=people[dst]["stars"],
            consumed_ids=consumed,
            unit_id=people[dst]["unit_id"],
        )
    else:
        src = step.get("src", step.get("pos"))
        actor = people.get(src)
        require(
            actor and actor["name"] == step.get("name", actor["name"]), "棋子不一致"
        )
        effect.update(unit_id=actor["unit_id"], src=src)
        if kind == "move":
            dst = step["dst"]
            require(dst not in (frame.get("dummy_cells") or ()), "目标位置已占用")
            people.pop(src)
            if dst in people:
                people[src] = people[dst]
                effect["swap_id"] = people[src]["unit_id"]
            people[dst] = actor
            effect["dst"] = dst
            require(
                number(frame["level"], 1)
                and occupancy(dict(pieces=people)) <= frame["level"],
                "人口未知或不足",
            )
        elif kind == "sell":
            require(number(frame["gold"]), "金币未知")
            require(
                isinstance(actor.get("gear"), list)
                and all(g in ITEMS for g in actor["gear"]),
                "出售棋子的装备未知",
            )
            people.pop(src)
            price = actor.get("sell_price")
            after["gold"] = frame["gold"] + price if number(price, 1) else None
            effect["gold_after"] = after["gold"]
            if actor.get("gear"):
                require("items" not in frame["unreliable"], "装备栏未知")
                after["items"] = frame["items"] + actor["gear"]
        elif kind == "equip":
            require(
                "items" not in frame["unreliable"]
                and isinstance(actor.get("gear"), list)
                and all(g in ITEMS for g in actor["gear"]),
                "装备未知",
            )
            after["items"] = frame["items"].copy()
            equip(
                dict(pieces=people, items=after["items"]),
                dict(dst=src, name=actor["name"], item=step["item"]),
            )
            effect["result"] = actor["gear"][-1]
            require(
                step.get("result", effect["result"]) == effect["result"], "配方不符"
            )
    for pos in POS:
        if people.get(pos) != frame["roster"].get(pos):
            after[pos] = people.get(pos)
    return after


def _rebind(frame, entry, occupied):
    if entry["kind"] != "buy" or not frame["roster_verified"]:
        return
    e = entry["effect"]
    dst = e["dst"]
    expected = entry["after"][dst]
    if not entry.get("paid") and (
        frame.get("gold") != e["gold_after"]
        or not frame["shop"]
        or len(frame["shop"]) != 5
        or frame["shop"][e["slot"] - 1] != "-"
    ):
        return
    # Never infer the arrival from a copy already owned or a sale/move elsewhere.
    if (
        dst in frame["roster"]
        or dst in (frame.get("uncertain") or ())
        or dst in (frame.get("conflicts") or ())
    ):
        return
    matches = [
        pos
        for pos, p in frame["roster"].items()
        if pos in e["candidates"]
        and pos not in (frame.get("uncertain") or ())
        and pos not in (frame.get("conflicts") or ())
        and pos not in occupied
        and _known(p)
        and _signature(p) == _signature(expected)
        and (
            p["unit_id"] not in entry["prior_ids"] or p["unit_id"] in e["consumed_ids"]
        )
    ]
    if len(matches) != 1:
        return
    pos = matches[0]
    e.update(predicted_dst=dst, dst=pos, unit_id=frame["roster"][pos]["unit_id"])
    entry["after"][dst] = None
    entry["before"].setdefault(pos, None)
    entry["after"][pos] = dict(expected, unit_id=e["unit_id"])


def _support(entry, s):
    """Corroborate only the consumed cells. Never infer identity/gear from a bar."""
    e = entry["effect"]
    if (
        not e["consumed_ids"]
        or not s.get("geometry_verified")
        or s.get("phase") != "prepare"
    ):
        entry.pop("_witness", None)
        return
    gone = {k for k, v in entry["after"].items() if k in BENCH and v is None}
    live = set(s.get("loc") or ())
    free = set(s.get("free_seats") or ())
    dest = e["dst"]
    if (
        len(gone) != len(e["consumed_ids"]) - 1
        or not gone
        or not gone <= free
        or dest not in live
        or dest in free
        or gone & live
        or any(
            (gone | {dest}) & set(s.get(k) or ())
            for k in ("uncertain", "conflicts", "anvil_slots", "ambiguous_bars")
        )
    ):
        entry.pop("_witness", None)
        return
    ts = s.get("vision_pts", s["pts"])
    dt = ts - entry.setdefault("_witness", ts)
    if dt > 0.45:
        entry["_witness"] = ts
    elif dt >= 0.07:
        entry["witness"] = dict(dst=dest, cleared=sorted(gone), pts=ts)


def _check(frame, entry):
    """A partial receipt can wait. Contradiction invalidates only this ticket."""
    pending = False
    effect = entry["effect"]
    if frame["roster_verified"] and entry["kind"] in ("buy", "sell", "move"):
        # A copy observed elsewhere has not disappeared. In particular, income
        # alongside a move is not evidence that this unit has been sold.
        bound = (
            effect["consumed_ids"]
            if entry["kind"] == "buy"
            else [effect["unit_id"], effect.get("swap_id")]
        )
        for pos, p in frame["roster"].items():
            if _known(p) and pos not in entry["after"] and _identity(p) in bound:
                return "conflict", pos
    for key, expected in entry["after"].items():
        before = entry["before"][key]
        actual = _value(frame, key)
        if key in POS:
            if key in (frame["conflicts"] or ()):
                return "conflict", key
            if (
                not frame["roster_verified"]
                or key in (frame["uncertain"] or ())
                or (actual and not _known(actual))
            ):
                pending = True
                continue
            if actual and expected and _signature(actual) == _signature(expected):
                if entry["kind"] == "buy":
                    if (
                        actual["unit_id"] in entry["prior_ids"]
                        and actual["unit_id"] not in effect["consumed_ids"]
                    ):
                        return "conflict", key
                    continue
                if actual["unit_id"] == expected["unit_id"]:
                    continue
            if actual is None and expected is None:
                continue
            if (
                actual
                and before
                and _signature(actual) == _signature(before)
                and (actual["unit_id"] == before["unit_id"])
            ):
                pending = True
                continue
        elif key == "shop":
            if entry["kind"] == "roll":
                changed = (
                    shop_ok(actual)
                    and before
                    and any(
                        a not in ("?", None) and a != b for a, b in zip(before, actual)
                    )
                )
                if not changed:
                    pending = True
                continue
            slot = entry["effect"]["slot"] - 1
            if not actual or len(actual) != 5 or actual[slot] in ("?", None):
                pending = True
                continue
            before, actual, expected = before[slot], actual[slot], expected[slot]
        elif key == "items":
            if "items" in frame["unreliable"]:
                pending = True
                continue
            before, actual, expected = map(Counter, (before, actual, expected))
        elif key == "xp_needed":
            continue  # New XP threshold is unknown until observed.
        elif not number(actual):
            pending = True
            continue
        elif key == "gold" and expected is None and actual > before:
            continue  # Unknown sale proceeds, never substitute shop cost.
        if actual == expected:
            continue
        if actual != before:
            return "conflict", key
        pending = True
    return ("pending", None) if pending else ("confirmed", None)


class ForecastLedger:
    def __init__(self, bus=None):
        self.bus = bus if bus is not None else FrameStateBus()
        self._uid = self._ticket = 0
        self._seen_ids = set()
        self._identity_basis = {}
        self._pending = []
        self._events = []

    def _fresh(self):
        self._uid += 1
        while f"obs:{self._uid}" in self._seen_ids:
            self._uid += 1
        return f"obs:{self._uid}"

    def _finish(self, entry, status, reason):
        self._pending.remove(entry)
        self._events.append(
            dict(
                ticket=entry["ticket"],
                dst=entry["effect"].get("dst"),
                predicted_dst=entry["effect"].get("predicted_dst"),
                device_ticket=entry.get("device_ticket"),
                kind=entry["kind"],
                status=status,
                reason=reason,
            )
        )

    def invalidate(self, reason="人工干预"):
        for entry in self._pending.copy():
            self._finish(entry, "invalidated", reason)

    def observe(self, state, view=None, port=None):
        previous = self.bus.latest() or {}
        s = dict(state)
        s.setdefault("xp_cost", 4)
        s.setdefault("xp_gain", 4)
        if s.get("own_board") is False:
            s.update(roster={}, roster_verified=False, field_verified=False)
        roster = s.get("roster") or {}
        pts = s.get("pts")
        # A missing phase label cannot authorize an input. Already submitted
        # purchases can still have an unambiguous receipt in this same round.
        phase = s.get("phase")
        anchor = getattr(self, "_last_known_phase", None)
        reading = phase == "unknown" and anchor in ("prepare", "combat")
        changed = (
            _paused(dict(s, phase=anchor) if reading else s)
            or s.get("stage") != previous.get("stage")
            or (not reading and phase != anchor)
            or (s.get("active_strategy") or {}).get("version")
            != previous.get("strategy_version")
            or s.get("scout_rank") is not None
            or s.get("focused") is False
            or any(s.get(k) for k in ("menu", "choice", "dragging"))
            or (view or {}).get("error")
        )
        arrivals = {
            p["effect"]["dst"]: p["after"][p["effect"]["dst"]]
            for p in self._pending
            if p["kind"] == "buy"
            and not changed
            and type(pts) in (int, float)
            and pts < p["expires"]
        }
        if (
            type(pts) in (int, float)
            and previous.get("pts") is not None
            and pts <= previous["pts"]
        ):
            return dict(previous, discarded=True, changed=[])
        self._seen_ids.update(
            _identity(p) for p in roster.values() if isinstance(p, dict)
        )
        s["roster"] = _identify(roster, self._identity_basis, self._fresh, arrivals)
        frame = self.bus.observe(s, view or {}, port)
        if frame.get("discarded"):
            return frame
        if not reading:
            self._last_known_phase = phase
        # Used only to name copies seen again after occlusion. Never project a
        # cached piece, a missing cell or a scout's observation into the bus.
        if (
            frame["own_board"]
            and not frame["stale"]
            and "roster" not in frame["unreliable"]
        ):
            self._identity_basis = deepcopy(frame["roster"])
        self._events = []
        if changed:
            self.invalidate("人工干预、暂停或局面切换")
        for entry in self._pending.copy():
            if reading and entry["kind"] != "buy":
                self._finish(entry, "invalidated", "阶段暂不可读")
                continue
            receipt = frame.get("last_receipt") or {}
            if (
                entry.get("device_ticket") is not None
                and receipt.get("ticket") == entry["device_ticket"]
                and receipt.get("status") in ("failed", "rejected", "cancelled")
            ):
                self._finish(entry, "invalidated", "设备回执失败")
                continue
            if frame["pts"] is None or frame["pts"] >= entry["expires"]:
                self._finish(entry, "expired", "时间戳缺失或超时")
                continue
            _rebind(
                frame,
                entry,
                {k for p in self._pending if p is not entry for k in p["after"]},
            )
            status, reason = _check(frame, entry)
            if status != "pending":
                self._finish(entry, status, reason)
            elif entry["kind"] == "buy" and not entry.get("paid"):
                # Preserve the location ticket while freeing only the settled
                # wallet and shop. A later refresh cannot erase this debit.
                e = entry["effect"]
                shop = frame.get("shop") or []
                matched = (
                    frame["gold"] == e["gold_after"]
                    and len(shop) == 5
                    and shop[e["slot"] - 1] == "-"
                    and all(
                        a == b or "?" in (a, b)
                        for a, b in zip(shop, entry["after"]["shop"])
                    )
                )
                trusted = (
                    entry.get("device_ticket") is not None
                    and receipt.get("ticket") == entry["device_ticket"]
                    and receipt.get("status") == "confirmed"
                )
                if matched and (entry.get("_debit_seen") or trusted):
                    entry["paid"] = True
                    entry["after"].pop("gold")
                    entry["after"].pop("shop")
                entry["_debit_seen"] = matched
            if status == "pending" and entry.get("paid"):
                _support(entry, s)
        return frame

    def _reserved(self, frame):
        return sum(
            p["effect"].get("cost", 0)
            for p in self._pending
            if not p.get("paid") and frame.get("gold") != p["after"].get("gold")
        )

    def preview(self, step, *, floor=0, reserved=0):
        frame = self.bus.latest()
        require(
            frame
            and not _paused(frame)
            and not frame.get("hold")
            and not frame.get("error"),
            "当前不能预演",
        )
        require(isinstance(step, dict) and number(reserved), "动作或预留金额无效")
        step = step.copy()
        if "unit_id" in step:
            actor = frame["roster"].get(step.get("src", step.get("pos"))) or {}
            uid = step.pop("unit_id")
            require(type(uid) in (int, str) and uid == _identity(actor), "棋子身份变化")
        return atomic_ops.preview(
            step, frame, floor=floor, reserved=reserved + self._reserved(frame)
        )

    def submit(self, step, *, floor=0, reserved=0, ttl=2.0):
        """Reserve only independent effects. Never send a command or spend a forecast sale."""
        result = self.preview(step, floor=floor, reserved=reserved)
        frame = self.bus.latest()
        require(
            type(ttl) in (float, int)
            and isfinite(ttl)
            and ttl > 0
            and frame["pts"] is not None,
            "需有效时间戳和期限",
        )
        step = step.copy()
        step.pop("unit_id", None)
        atomic_ops.to_command(step)
        require(step["kind"] not in (frame["blocked"] or ()), "动作已暂停")
        after = _changes(frame, step, result["effect"], self._fresh)
        require(
            not any(after.keys() & p["after"].keys() for p in self._pending),
            "同一资金或目标仍待核验",
        )
        require(
            not any(
                p.get("paid")
                and (
                    step["kind"] == "buy"
                    or any(
                        step.get(k) in p["effect"]["candidates"]
                        for k in ("src", "dst", "pos")
                    )
                )
                for p in self._pending
            ),
            "落位仍待核实",
        )
        self._ticket += 1
        result.update(ticket=self._ticket, expires=frame["pts"] + ttl)
        self._pending.append(
            dict(
                **deepcopy(result),
                before={k: _value(frame, k) for k in after},
                after=after,
                prior_ids={_identity(p) for p in frame["roster"].values()},
            )
        )
        return result

    def track_job(self, job, ticket):
        """Mirror only accepted, representable atomic jobs for diagnostics."""
        from .atomic_ops import _ACTIONS

        spec = _ACTIONS.get(job.get("kind"))
        if not spec:
            return
        step = {
            k: job[k]
            for k in ("kind", *spec.fields, spec.optional, "unit_id")
            if k in job and job[k] is not None
        }
        try:
            if step["kind"] == "buy" and job.get("slot") is not None:
                preview = self.preview(step)
                if preview["effect"]["slot"] != job["slot"]:
                    return
            self.submit(step)
        except ValueError:
            # Incomplete facts, a multi-click job or a busy resource has no single-step projection.
            return
        self._pending[-1]["device_ticket"] = ticket

    def snapshot(self):
        frame = self.bus.latest() or {}
        expected = {
            k: frame.get(k)
            for k in ("gold", "shop", "roster", "items", "level", "xp", "xp_needed")
        }
        pending = []
        for entry in self._pending:
            pending.append(
                {
                    k: v
                    for k, v in entry.items()
                    if k
                    not in ("before", "after", "prior_ids", "_debit_seen", "_witness")
                }
            )
            for key, value in entry["after"].items():
                if key in POS:
                    if value is None:
                        expected["roster"].pop(key, None)
                    else:
                        expected["roster"][key] = value
                elif key == "shop" and entry["kind"] == "buy":
                    if expected["shop"] and len(expected["shop"]) == 5:
                        expected["shop"][entry["effect"]["slot"] - 1] = "-"
                elif (
                    key == "gold"
                    and value is None
                    and number(frame["gold"])
                    and (frame["gold"] > entry["before"]["gold"])
                ):
                    continue
                else:
                    expected[key] = value
        return deepcopy(
            dict(
                revision=frame.get("revision"),
                pending=pending,
                expected=expected,
                reserved=self._reserved(frame),
                events=self._events,
            )
        )
