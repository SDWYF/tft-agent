"""A short, stage-bound commitment to named shop slots. No screen or input access."""

from .engine import UNITS


class ShopIntent:
    def __init__(self, request, now):
        self.remaining = []
        slots = request.get("buy_slots")
        shop = request.get("shop")
        stage = request.get("stage")
        gold = request.get("gold")
        if not (
            isinstance(slots, list)
            and 1 <= len(slots) <= 5
            and all(type(i) is int and 1 <= i <= 5 for i in slots)
            and len(set(slots)) == len(slots)
            and isinstance(shop, list)
            and len(shop) == 5
            and all(isinstance(n, str) and (n in UNITS or n == "-") for n in shop)
            and all(shop[i - 1] in UNITS for i in slots)
            and stage
            and type(gold) is int
            and gold >= 0
            and not request.get("jobs")
        ):
            return
        self.remaining = list(slots)
        self.stage = stage
        self.shop = list(shop)
        self.gold = gold
        self.expiry = now + min(4.0, max(0, request.get("ttl", 4)))
        self.tag = request.get("id")

    def cancel(self):
        self.remaining.clear()

    def offer(self, s, now, floor):
        if not self.remaining:
            return
        if (
            now > self.expiry
            or s.get("stage") != self.stage
            or s.get("phase") != "prepare"
            or s.get("shop") != self.shop
            or s.get("gold") != self.gold
            or (s.get("seconds_left") or 0) <= 4.5
            or s.get("pending_merge")
            or s.get("conflicts")
        ):
            self.cancel()
            return
        if not (
            s.get("geometry_verified")
            and s.get("ops", {}).get("buy")
            and (s.get("bench_clear_slots") or 0) >= len(self.remaining)
        ):
            return
        slot = self.remaining[0]
        name = self.shop[slot - 1]
        cost = UNITS[name]["cost"]
        if (
            self.gold - cost < floor
            or sum(
                p["name"] == name and p.get("stars") == 1 for p in s["roster"].values()
            )
            >= 2
        ):
            self.cancel()
            return
        return dict(
            kind="buy",
            slot=slot,
            name=name,
            cost=cost,
            follow_purchase=True,
            plan_id=self.tag,
        )

    def settle(self, job, status, reason):
        if not self.remaining:
            return
        if (
            status != "confirmed"
            or reason not in ("arrival", "new_seat")
            or job.get("plan_id") != self.tag
            or job.get("slot") != self.remaining[0]
        ):
            self.cancel()
            return
        self.shop[self.remaining.pop(0) - 1] = "-"
        self.gold -= job["cost"]
