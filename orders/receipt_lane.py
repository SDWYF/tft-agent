"""Local transaction evidence. Never predict the location of a sold or merged unit."""

from .engine import BENCH, CELLS, UNITS
from .combat_window import clear_seats, overlay


def exact_payment(base, now, job):
    """Wallet + one known slot. This is never evidence of arrival or star level."""
    before = base.get("shop") or []
    after = now.get("shop") or []
    slot = job.get("slot")
    if not (
        base.get("normal_coordination")
        and base.get("roster_verified")
        and now.get("own_board")
        and base.get("geometry_verified")
        and now.get("geometry_verified")
        and now.get("health")
        and base.get("stage") == now.get("stage")
        and base.get("phase") == now.get("phase") == "prepare"
        and not overlay(now)
        and not now.get("conflicts")
        and not now.get("dragging")
        and not any(
            now.get(k) for k in ("paused", "user_takeover", "stop_requested", "stale")
        )
        and type(slot) is int
        and 1 <= slot <= 5
        and len(before) == len(after) == 5
        and all(n in UNITS or n == "-" for n in before)
        and job.get("name") in UNITS
        and before[slot - 1] == job["name"]
        and type(base.get("gold")) is int
        and type(now.get("gold")) is int
    ):
        return False
    expected = list(before)
    expected[slot - 1] = "-"
    return (
        list(after) == expected
        and base["gold"] - now["gold"] == UNITS[job["name"]]["cost"]
    )


def decisive(base, now, job, result, frame):
    """Skip the second identical observation only for independent matching signals."""
    if result in ("xp", "banked_xp"):
        clicks = job.get("xp_clicks")
        xp = base.get("xp")
        cap = base.get("xp_needed")
        if not (
            base.get("normal_coordination")
            and base.get("phase") == now.get("phase") == "prepare"
            and now.get("stage") == base.get("stage")
            and now.get("own_board")
            and now.get("geometry_verified")
            and now.get("health")
            and not overlay(now)
            and type(clicks) is int
            and 1 <= clicks <= 16
            and all(
                type(v) is int
                for v in (
                    xp,
                    cap,
                    base.get("level"),
                    base.get("gold"),
                    now.get("gold"),
                    now.get("xp"),
                )
            )
            and 0 <= xp < cap
            and base["gold"] - now["gold"] == clicks * 4
            and base.get("xp_cost", 4) == 4
            and base.get("xp_gain", 4) == 4
        ):
            return False
        total = xp + 4 * clicks
        return now.get("level") == base["level"] + int(total >= cap) and now[
            "xp"
        ] == total - (cap if total >= cap else 0)
    if result == "new_shop":
        # A paid refresh changes the shop, never a board cell. The exact debit
        # and a new, fully legible shop replace repeated board comparisons.
        before, after = base.get("shop") or [], now.get("shop") or []
        return bool(
            base.get("normal_coordination")
            and base.get("phase") in ("prepare", "combat")
            and base["phase"] == now.get("phase")
            and base.get("stage") == now.get("stage")
            and now.get("geometry_verified")
            and now.get("health")
            and not overlay(now)
            and not job.get("free")
            and type(base.get("gold")) is int
            and type(now.get("gold")) is int
            and base["gold"] - now["gold"] == 2
            and len(before) == len(after) == 5
            and all(n in UNITS or n == "-" for n in before)
            and all(n in UNITS for n in after)
            and sum(a != b for a, b in zip(before, after)) >= 3
        )
    if not (
        base.get("normal_coordination")
        and base.get("phase") == "prepare"
        and now.get("phase") == "prepare"
        and base.get("stage") == now.get("stage")
        and base.get("roster_verified")
        and now.get("geometry_verified")
        and not overlay(now)
        and not now.get("conflicts")
        and type(now.get("gold")) is int
        and type(base.get("gold")) is int
    ):
        return False
    after = now.get("shop") or []
    before = base.get("shop") or []
    if len(after) != 5 or len(before) != 5 or "?" in after or "?" in before:
        return False
    diff = base["gold"] - now["gold"]
    old = set(base["loc"])
    new = set(now["loc"])
    if result in ("merge", "field_merge") and frame is not None:
        slot = job["slot"] - 1
        expected = list(before)
        expected[slot] = "-"
        gone = old - new
        pair = {
            k
            for k, p in base["roster"].items()
            if p["name"] == job["name"] and p["stars"] == 1 and p.get("confirmed", True)
        }
        return (
            len(pair) == 2
            and len(gone) == 1
            and gone <= pair
            and gone <= set(BENCH)
            and new <= old
            and pair - gone <= new
            and not (pair & _conflicts(now))
            and gone <= set(clear_seats(frame))
            and before[slot] == job["name"]
            and after == expected
            and diff == UNITS[job["name"]]["cost"]
        )
    if result in ("arrival", "new_seat"):
        slot = job["slot"] - 1
        expected = list(before)
        expected[slot] = "-"
        added = new - old
        return (
            before[slot] == job["name"]
            and after == expected
            and diff == UNITS[job["name"]]["cost"]
            and old <= new
            and len(added) == 1
            and added <= set(BENCH)
            and not added.intersection(now.get("anvil_slots", ()))
        )
    if result == "sold" and frame is not None:
        src = job["src"]
        return (
            new == old - {src}
            and src in old
            and before == after
            and job.get("expected_price") == -diff
            and src in clear_seats(frame)
        )
    return False


def _conflicts(s):
    return set().union(
        *(
            s.get(k) or ()
            for k in (
                "conflicts",
                "uncertain",
                "anvil_slots",
                "blocked_cells",
                "new_loot_seats",
            )
        )
    )


def _copies(roster, name):
    """Only same-name copies affect the carry and the risk of a chained upgrade."""
    return {
        k: (p.get("stars"), tuple(p.get("gear") or ()))
        for k, p in roster.items()
        if p.get("name") == name
    }


class _PaidCopy:
    """Resolve a paid_only receipt on fresh preparation frames without issuing input.

    arm() is called *after* the port confirms payment. The ledger may have gaps
    elsewhere. Never treat a missing bar as evidence that a seat is empty.
    """

    def __init__(self):
        self.pending = self.anchor = None

    def arm(self, base, job, stamp, ticket=None):
        self.pending = self.anchor = None
        name = job.get("name")
        if not (
            base.get("normal_coordination")
            and base.get("phase") in ("prepare", "combat", "unknown")
            and base.get("geometry_verified")
            and not overlay(base)
            and job.get("kind") == "buy"
            and name in UNITS
        ):
            return
        roster = base.get("roster") or {}
        live = set(base.get("loc") or ())
        copies = _copies(roster, name)
        singles = {k for k, (stars, _) in copies.items() if stars == 1}
        if any(not self._known(roster[k]) for k in copies) or (
            singles & _conflicts(base)
            or (not singles <= live and not base.get("roster_verified"))
            or len(singles) > 2
        ):
            return
        free = set()
        if len(singles) == 2:
            if (
                not singles.intersection(BENCH)
                or not singles <= set(BENCH) | set(CELLS)
                or (base["phase"] != "prepare" and not base.get("roster_verified"))
                or sum(stars == 2 for stars, _ in copies.values()) >= 2
                or any(roster[k]["gear"] != [] for k in singles.intersection(BENCH))
            ):
                return
        else:
            if base["phase"] != "prepare":
                return
            free = (set(base.get("free_seats") or ()) & set(BENCH)) - (
                live | set(roster) | _conflicts(base)
            )
            if not free or job.get("merge") or base.get("drops"):
                return
        self.pending = (stamp, base["stage"], name, ticket)
        self.copies, self.singles, self.free = copies, singles, free
        self.old = live | set(roster)
        self.observed = set()
        self.last = stamp

    @staticmethod
    def _known(p):
        return (
            type(p.get("stars")) is int
            and 1 <= p["stars"] <= 3
            and p.get("confirmed", True)
            and not p.get("uncertain")
            and isinstance(p.get("gear"), list)
        )

    def intervene(self, job):
        """An overlapping action interrupts attribution, an unrelated roll does not."""
        if not self.pending or job.get("kind") in ("roll", "level"):
            return
        if (
            self.free
            or job.get("name") == self.pending[2]
            or any(job.get(k) in self.singles for k in ("src", "dst", "pos"))
            or job.get("kind") in ("loot", "scout", "choose", "anvil")
        ):
            self.pending = self.anchor = None

    def _candidate(self, s, frame):
        live = set(s.get("loc") or ())
        added = (live - self.old - set(s["roster"])) & set(BENCH)
        if self.free:
            # Never disambiguate two possible arrivals by a later bar dropout.
            self.observed.update(added)
            if len(self.observed) > 1 or not added <= self.free:
                self.pending = None
                return
            if not added or added & _conflicts(s):
                return
            dst = next(iter(added))
            if dst not in clear_seats(frame):
                return None, dst
            return
        # An unaccounted new bench bar could be an unmerged purchase.
        gone = self.singles - live
        if added or len(gone) != 1 or self.singles & _conflicts(s):
            return
        src = next(iter(gone))
        dst = next(iter(self.singles - gone))
        if src in BENCH and src in clear_seats(frame):
            return src, dst

    def apply(self, s, frame, ts):
        if not self.pending:
            return
        stamp, stage, name, ticket = self.pending
        roster = s.get("roster") or {}
        if (
            ts - stamp > (2 if self.free else 6)
            or ts < self.last
            or s.get("stage") != stage
            or any(
                s.get(k)
                for k in ("paused", "stop_requested", "user_takeover", "dragging")
            )
            or s.get("scout_rank") is not None
            or s.get("own_board") is False
            or s.get("focused") is False
            or s.get("phase") in ("choice", "result", "carousel")
            or (self.free and (s.get("drops") or self.free.intersection(roster)))
            or _copies(roster, name) != self.copies
            or any(not self._known(roster[k]) for k in self.copies)
        ):
            self.pending = self.anchor = None
            return
        self.last = ts
        candidate = None
        if (
            s.get("phase") == "prepare"
            and not overlay(s)
            and s.get("geometry_verified")
            and frame is not None
        ):
            candidate = self._candidate(s, frame)
        if not candidate:
            self.anchor = None
            return
        if not self.anchor or self.anchor[0] != candidate or ts - self.anchor[1] > 0.45:
            self.anchor = candidate, ts
            return
        if ts - self.anchor[1] < 0.07:
            return
        src, dst = candidate
        current = dict(roster)
        receipt = dict(name=name, pos=dst, stars=2 if src else 1)
        if ticket is not None:
            receipt["ticket"] = ticket
        if src:
            del current[src]
            current[dst] = dict(current[dst], stars=2)
            receipt["removed"] = src
        else:
            current[dst] = dict(name=name, stars=1, gear=[])
            receipt["cell"] = dst
        s["roster"] = current
        s["absent_bench"] = sorted((set(current) & set(BENCH)) - set(s["loc"]))
        self.pending = self.anchor = None
        return receipt


class MergeWatch:
    """Track distinct paid pairs independently. Publish at most one receipt per call."""

    def __init__(self):
        self.pending = {}

    def intervene(self, job):
        for name, watch in list(self.pending.items()):
            watch.intervene(job)
            if not watch.pending:
                del self.pending[name]

    def arm(self, base, job, stamp, ticket=None):
        self.intervene(job)
        watch = _PaidCopy()
        watch.arm(base, job, stamp, ticket)
        if watch.pending:
            self.pending[job["name"]] = watch

    def apply(self, s, frame, ts):
        for name, watch in list(self.pending.items()):
            receipt = watch.apply(s, frame, ts)
            if not watch.pending:
                del self.pending[name]
            if receipt:
                return receipt
