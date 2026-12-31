"""Arbitrate independent, already validated ordinary-game actions. No I/O."""

from .engine import BENCH, CELLS, UNITS


def worker_order(names, s):
    """Keep one of two workers available for a bench bottleneck or a vacant field."""
    if not s.get("normal_coordination") or set(names) != {
        "market",
        "formation",
        "gear",
    }:
        return names
    roster = s.get("roster") or {}
    occupied = set(roster) | set(s.get("anvil_slots") or ())
    full = set(BENCH) <= occupied
    vacant = s.get("phase") == "prepare" and sum(
        UNITS.get(p.get("name"), {}).get("slots", 1)
        for k, p in roster.items()
        if k in CELLS
    ) < (s.get("level") or 0)
    if full or (vacant and set(roster).intersection(BENCH)):
        return ("formation", "market", "gear")
    return names


def signature(s, j):
    return (
        s.get("stage"),
        j["kind"],
        j.get("name"),
        j.get("slot"),
        j.get("pos"),
        j.get("src"),
        j.get("dst"),
        j.get("item"),
        tuple(j.get("point", ())),
    )


def spare_bench(s, job):
    """Allow one low-cost non-merge despite one unrelated unknown bench unit."""
    if (
        not s.get("field_verified")
        or s.get("phase") != "prepare"
        or s.get("pending_merge")
    ):
        return False
    roster = s.get("roster") or {}
    missing = set(s.get("loc", {})) - set(roster) - set(s.get("anvil_slots") or ())
    return (
        len(missing) == 1
        and missing <= set(BENCH)
        and set(roster) <= set(s.get("loc", {}))
        and 0 < (s.get("gold") or 0) < 10
        and (s.get("bench_clear_slots") or 0) >= 3
        and job.get("cost") == 1
        and not job.get("merge")
        and all(p.get("name") != job.get("name") for p in roster.values())
    )


class Handoff:
    def __init__(self):
        self.seen = {}
        self.receipt = None
        self.chain = 0
        self.last = -1

    def record(self, job, base, status, why, now):
        # Keep affinity for one *newly validated* purchase on this exact shop.
        if (
            status == "confirmed"
            and job["kind"] == "move"
            and job.get("src") in CELLS
            and job.get("dst") in CELLS
            and self.same_shop(base, now)
        ):
            return
        if (
            job["kind"] != "buy"
            or status != "confirmed"
            or why not in ("arrival", "new_seat")
        ):
            self.receipt = None
            self.chain = 0
            return
        shop = list(base["shop"])
        follows = self.same_shop(base, now)
        shop[job["slot"] - 1] = "-"
        self.chain = self.chain + 1 if follows else 1
        self.receipt = (base.get("stage"), tuple(shop), now)

    def same_shop(self, s, now):
        if not self.receipt:
            return False
        stage, shop, t = self.receipt
        return (
            s.get("stage") == stage
            and tuple(s.get("shop") or ()) == shop
            and 0 <= now - t <= 0.85
        )

    def pick(self, offers, s, now):
        if now - self.last > 0.9 or now < self.last:
            self.seen.clear()
        self.last = now
        choices = list(offers)
        self.seen = {
            signature(s, j): self.seen.get(signature(s, j), now)
            for j, k, src in choices
        }
        if not choices:
            return None
        for row in choices:
            j, _, src = row
            if src in ("directive", "directive_later") or j.get("continuation"):
                return row
        # A refresh must never invalidate a valid purchase on the visible shop.
        if any(j["kind"] == "buy" for j, _, _ in choices):
            choices = [x for x in choices if x[0]["kind"] != "roll"]
        # Opening an anvil covers the shop. Its accumulated waiting time
        # cannot outrank an actionable protected purchase or a ready transfer.
        if any(src in ("market_first", "redistribute") for _, _, src in choices):
            choices = [row for row in choices if not row[0].get("open_anvil")]
        seconds = s.get("seconds_left")
        urgent = seconds is not None and seconds <= 4.5
        chain = (
            not urgent
            and 1 <= self.chain < (5 if s.get("roster_verified") else 2)
            and self.same_shop(s, now)
        )

        def priority(row):
            j, _, src = row
            k = j["kind"]
            waited = now - self.seen[signature(s, j)]
            age = min(42, max(0, waited - 0.3) * 20)
            if k == "anvil":
                return 80 + age
            if k == "sell":
                return 104 + age
            if k == "move":
                if j.get("src") in BENCH and j.get("dst") in CELLS:
                    return (140 if urgent else 85) + age
                return (74 if j.get("promote") else 47) + age
            if k == "buy":
                base = (
                    112
                    if j.get("merge")
                    else 89
                    if src in ("watch", "market_first")
                    else 72
                    if j.get("optional_pair") or j.get("action") == "temporary"
                    else 82
                )
                return base + age + (18 if chain else 0)
            if k == "loot":
                if j.get("park"):
                    return 1
                return max(91, j.get("priority", 0)) + age
            if k == "equip":
                if src == "redistribute":
                    return 99 + age
                if (
                    0 < (s.get("health") or 0) <= 15
                    and not j.get("follow_gear")
                    and not j.get("result")
                ):
                    from .engine import ITEMS

                    if ITEMS.get(j.get("item"), {}).get("category") == "可合成":
                        return 101 + age
                return (102 if urgent and not j.get("follow_gear") else 76) + age
            if src == "policy" and k == "roll":
                return (96 if (s.get("health") or 100) <= 40 else 78) + age
            if src == "checkpoint":
                return 84 + age
            if src == "pressure_search":
                return 97 + age
            return 70 + age

        best = max(choices, key=priority)
        # Change only a discretionary paid roll, never interrupt an existing chain.
        if (
            s.get("stabilize")
            and not urgent
            and not chain
            and best[2] == "policy"
            and best[0]["kind"] == "roll"
            and not best[0].get("free")
            and not s.get("verified_free")
        ):
            from .engine import ITEMS

            for row in sorted(choices, key=priority, reverse=True):
                j = row[0]
                if (
                    j["kind"] == "equip"
                    and j.get("pos") in CELLS
                    and j["pos"] in s["stabilize"]
                    and (s.get("roster") or {}).get(j["pos"], {}).get("name")
                    == s["stabilize"][j["pos"]]
                    and (
                        j.get("follow_gear")
                        or j.get("result")
                        or ITEMS.get(j.get("item"), {}).get("category")
                        in ("可合成", "神器", "光明")
                    )
                ):
                    return row
        return best
