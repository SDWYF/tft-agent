"""Closed-game and simulation coordinator. No window, inputs, model process or filesystem writes."""

from collections import Counter
from math import dist
from copy import deepcopy

from . import carousel, choice_ahead, tactic_jobs
from .forecast_ledger import ForecastLedger
from .level_book import current_goals, allowed
from .route_windows import actionable_guide
from .engine import ITEMS, UNITS
from .review_knowledge import equipment_needs, rank_augments, route_evidence
from .state_bus import FrameStateBus, status_summary
from .strategy_refs import VERSION


def upgrade_cost(s):
    xp, cap = s.get("xp"), s.get("xp_needed")
    gain, price = s.get("xp_gain", 4), s.get("xp_cost", 4)
    if not all(type(v) is int for v in (xp, cap, gain, price)) or not (
        0 <= xp < cap and gain > 0 and price > 0
    ):
        return None
    return ((cap - xp + gain - 1) // gain) * price


def identified_ring(ring, observed):
    """Match only unambiguous confirmed names to visible items, in the same frame."""
    picks = ring.get("candidates") or []
    for row in observed or []:
        if (
            not row.get("confirmed")
            or row.get("name") not in UNITS
            or not carousel._point(carousel._xy(row))
        ):
            continue
        near = [
            x
            for x in picks
            if x.get("item") == row.get("item")
            and carousel._point(carousel._xy(x))
            and dist(carousel._xy(row), carousel._xy(x)) < 18
        ]
        if len(near) == 1:
            near[0].setdefault("_names", set()).add(row["name"])
    for p in picks:
        names = p.pop("_names", set())
        if p.get("name") in UNITS:
            names.add(p["name"])
        p["name"] = next(iter(names)) if len(names) == 1 else None
    return ring


def eligible_draft(ring, top, items):
    """Rank stable, distinct candidate identities, never infer a champion from an item."""
    bag = Counter(items or [])
    candidates = ring.get("candidates") or []
    ids = Counter(str(c.get("id")) for c in candidates)
    rows = []
    for c in candidates:
        uid = str(c.get("id"))
        if (
            not c.get("available", True)
            or c.get("claimed")
            or c.get("taken")
            or c.get("occluded")
            or not c.get("confirmed", True)
            or c.get("item") not in ITEMS
            or c.get("id") is None
            or ids[uid] != 1
            or not carousel._point(carousel._xy(c))
        ):
            continue
        value, why = carousel._priority(c, top, bag, {}, False)
        rows.append(
            dict(
                id=uid,
                name=c.get("name"),
                item=c["item"],
                cost=UNITS.get(c.get("name"), {}).get("cost"),
                value=value,
                reason=why,
            )
        )
    return sorted(rows, key=lambda x: (-x["value"], -(x["cost"] or 0), x["id"]))


class ReviewSession:
    """One per archived match. Only confirmed observations update facts."""

    def __init__(self):
        self.bus = FrameStateBus()
        self.ledger = ForecastLedger(self.bus)
        self.strategy = {}
        self.version = 0
        self.owner = None
        self.key = None
        self.ticket = 0
        self.choice = None
        self.used = False
        self.last = None
        self.gear_key = self.gear_basis = None
        self.gear_version = 0
        self.last_pts = None
        self.route_key = None
        self.needs = None
        self.prepared = None

    def set_strategy(
        self, *, version, route_id=None, focus=(), item_goals=None, floor=0
    ):
        if type(version) is not int or version <= self.version:
            raise ValueError("策略版本重复或过期")
        if type(floor) is not int or floor < 0 or not all(n in UNITS for n in focus):
            raise ValueError("预算或阵容名单无效")
        if route_id and not route_evidence({"set": "S19"}, route_id):
            raise ValueError("未知阵容")
        for n, items in (item_goals or {}).items():
            if (
                n not in UNITS
                or not isinstance(items, (list, tuple))
                or any(i not in ITEMS for i in items)
            ):
                raise ValueError("装备目标无效")
        self.strategy = deepcopy(
            dict(
                route_id=route_id,
                focus=list(focus),
                item_goals=item_goals or {},
                floor=floor,
            )
        )
        self.version = version
        self.ledger.invalidate("策略已更新")
        self.release()

    def release(self):
        self.key = self.owner = self.choice = None
        self.used = False

    def _enter(self, owner, key):
        if self.owner != owner or self.key != key:
            self.release()
            self.ticket += 1
            self.owner = owner
            self.key = deepcopy(key)

    def _special(self, s, policy):
        offers = s.get("offers")
        ring = s.get("carousel")
        if (
            s.get("own_board") is False
            or s.get("stale")
            or s.get("paused")
            or s.get("user_takeover")
            or s.get("stop_requested")
            or s.get("health") == 0
            or s.get("phase") == "result"
        ):
            self.release()
            return dict(owner=None, action="pause")
        if (
            s.get("phase") == "carousel"
            and isinstance(ring, dict)
            and not (ring.get("closed") or ring.get("picked"))
        ):
            ring = identified_ring(ring, s.get("draft_units"))
            rows = eligible_draft(
                ring, self.needs["priority"], self.needs["available_parts"]
            )
            # Coordinates change while the same candidate is moving. Preserve its priority.
            signature = tuple(sorted((r["id"], r["name"], r["item"]) for r in rows))
            key = (s.get("stage"), self.version, self.gear_version, signature)
            previous = (
                self.choice
                if self.owner == "carousel" and self.key[:3] == key[:3]
                else None
            )
            self._enter("carousel", key)
            if previous:
                self.choice = previous
            prior = (self.choice or {}).get("order", [])
            identities = (self.choice or {}).get("identities", {})
            prior = [
                uid
                for uid in prior
                if any(
                    r["id"] == uid and (r["name"], r["item"]) == identities.get(uid)
                    for r in rows
                )
            ]
            ids = [r["id"] for r in rows]
            order = prior + [uid for uid in ids if uid not in prior]
            response = dict(
                owner=self.owner,
                ticket=self.ticket,
                offers=rows,
                order=order,
                source="主控" if prior else "装备优先，同档参考费用",
                candidates=signature,
                action="wait",
            )
            if order:
                chosen = next(c for c in ring["candidates"] if str(c["id"]) == order[0])
                result = carousel.plan(
                    dict(
                        s,
                        top_items=self.needs["priority"],
                        items=self.needs["available_parts"],
                        policy=policy,
                        carousel=dict(ring, candidates=[chosen]),
                    )
                )
                response.update(
                    action=result["decision"],
                    target=order[0],
                    reason=result["reason"],
                    point=result.get("move"),
                    rotation=result.get("omega_rad_s"),
                )
            return response
        if (
            offers
            and s.get("offer_kind", "augment") == "augment"
            and s.get("phase") == "choice"
        ):
            flags = s.get("can_refresh")
            if not isinstance(flags, (list, tuple)) or len(flags) != len(offers):
                flags = [False] * len(offers)
            key = (
                s.get("stage"),
                tuple(offers),
                tuple(flags),
                self.version,
                self.gear_version,
            )
            self._enter("augment", key)
            rows = rank_augments(offers, self.prepared, self.route, flags)
            valid = (
                s.get("set") in (19, "19", "S19")
                and s.get("patch") in (None, "", VERSION)
                and len(rows) == 3
                and all(r.get("id") for r in rows)
                and len({r["id"] for r in rows}) == 3
            )
            pending = (
                "等待新候选或界面关闭"
                if self.used
                else "待主控决定" if valid else "候选未识全"
            )
            return dict(
                owner=self.owner,
                ticket=self.ticket,
                offers=rows,
                action="wait",
                reason=pending,
                reply_allowed=valid and not self.used,
                order=[
                    r["slot"] for r in sorted(rows, key=lambda x: x["local_rank"] or 99)
                ],
            )
        self.release()
        return dict(owner=None, action="none")

    def reply(self, ticket, action, *, slot=None, order=None):
        """A decision is scoped to this unresolved choice. Never mutate inventory on a proposal."""
        if not self.owner or ticket != self.ticket or self.used or not self.last:
            raise ValueError("过期或已处理的回复")
        view = self.last["special"]
        rows = view["offers"]
        if self.owner == "augment":
            if (
                not view["reply_allowed"]
                or type(slot) is not int
                or not 1 <= slot <= 3
                or action not in ("choose", "refresh")
            ):
                raise ValueError("候选无效")
            if action == "refresh" and not rows[slot - 1]["refreshable"]:
                raise ValueError("不能刷新该项")
            self.used = True
            return dict(
                simulated=True,
                kind=action,
                slot=slot,
                name=rows[slot - 1]["name"],
                ticket=ticket,
            )
        if (
            action != "order"
            or not isinstance(order, list)
            or not order
            or any(not isinstance(i, str) for i in order)
        ):
            raise ValueError("需要选秀顺序")
        identities = {r["id"]: (r["name"], r["item"]) for r in rows}
        if len(set(order)) != len(order) or not set(order) <= identities.keys():
            raise ValueError("选秀目标已变化")
        self.choice = dict(order=order.copy(), identities=identities)
        return dict(ticket=ticket, order=order.copy(), simulated=True)

    def _floor(self):
        if (
            not self.last
            or self.last["strategy"]["version"] != self.version
            or self.owner
            or self.last["special"]["action"] == "pause"
            or self.last["status"]["phase"] not in ("prepare", "combat")
        ):
            raise ValueError("当前不能模拟普通操作")
        return self.last["strategy"]["floor"]

    def preview(self, step, reserved=0):
        return self.ledger.preview(step, floor=self._floor(), reserved=reserved)

    def submit(self, step, *, reserved=0, ttl=2.0):
        """Simulate a submitted command. No real input is ever emitted."""
        result = self.ledger.submit(
            step, floor=self._floor(), reserved=reserved, ttl=ttl
        )
        self.last["forecast"] = self.ledger.snapshot()
        return result

    def observe(self, state, brief=None):
        b = brief or {}
        s = deepcopy(state)
        s.setdefault("mode", "normal")
        rid = self.strategy.get("route_id") or b.get("专精") or s.get("route_id")
        if (
            self.last
            and type(s.get("pts")) in (int, float)
            and self.last_pts is not None
            and s["pts"] <= self.last_pts
        ):
            return dict(deepcopy(self.last), discarded=True)
        if not allowed(rid, s):
            rid = None
        route_key = (rid, s.get("level"), s.get("set"), s.get("patch"))
        if self.route_key != route_key:
            self.route = route_evidence(s, rid)
            self.route_key = route_key
        s.update(
            route_id=self.route.get("id"), active_strategy=dict(version=self.version)
        )
        frame = self.ledger.observe(s)
        if frame.get("discarded"):
            return dict(deepcopy(self.last), discarded=True)
        s["roster"] = frame["roster"]
        active = actionable_guide(s, self.route) if self.route else {}
        plan = active.get("level_plan", {})
        if plan:
            s.update(
                guide_positions=active["positions"],
                guide_units=active["units"],
                guide_carries=active["carries"],
            )
        priority = (
            self.strategy.get("focus")
            or b.get("候选主力")
            or active.get("carries")
            or s.get("lineup_focus")
            or []
        )
        goals = {
            **current_goals(plan, active.get("items", {}), s.get("roster") or {}),
            **(s.get("item_goals") or {}),
            **self.strategy.get("item_goals", {}),
        }
        s.update(
            lineup_focus=priority,
            item_goals=goals,
            guide_augments=[x["name"] for x in self.route.get("augments", [])],
        )
        s["reserve"] = max(self.strategy.get("floor", 0), s.get("reserve") or 0)
        summary = status_summary(frame)
        sig = tactic_jobs.job_key("gear", s)
        status = (
            "版本匹配"
            if s.get("patch") == VERSION
            else "版本未核实" if not s.get("patch") else "版本不符"
        )
        want = (
            s.get("route_id"),
            priority,
            goals,
            s.get("roster"),
            s.get("items"),
            s.get("augments"),
            s.get("level"),
        )
        if sig != self.gear_key or self.gear_basis != want:
            self.prepared = choice_ahead.prepare(s)
            needs = equipment_needs(s, self.prepared, goals, priority)
            if needs != self.needs:
                self.gear_version += 1
                self.needs = needs
            self.gear_key = sig
            self.gear_basis = deepcopy(want)
        # A special screen cannot justify a trade or imply a fresh own board.
        if (
            s.get("phase") in ("carousel", "choice", "result")
            or s.get("own_board") is False
        ):
            trade, layout = {}, {}
        else:
            try:
                trade = tactic_jobs.market(s)["book"]
                layout = tactic_jobs.board(s, market_book=trade)["formation"]
            except ValueError as error:
                trade, layout = {"summary": "局面待复核 · " + str(error)}, {}
        special = self._special(s, trade.get("policy", {}))
        cost = upgrade_cost(s)
        after = (
            None if cost is None or type(s.get("gold")) is not int else s["gold"] - cost
        )
        budget = s["reserve"]
        report = dict(
            status=summary,
            forecast=self.ledger.snapshot(),
            strategy=dict(
                version=self.version,
                route=s.get("route_id"),
                name=self.route.get("name"),
                focus=priority,
                gear_goals=goals,
                floor=budget,
                reference=status,
                level_plan=plan,
                source_rank=self.route.get("source_rank"),
                update=self.route.get("snapshot_date"),
            ),
            market=dict(
                upgrade_cost=cost,
                after_level=after,
                affordable=after >= budget if after is not None else None,
                evaluation=trade.get("summary"),
                shop=trade.get("shop", []),
            ),
            board=dict(summary=layout.get("summary"), target=layout.get("target")),
            gear=self.needs,
            gear_version=self.gear_version,
            gear_changed=not self.last
            or self.last["gear_version"] != self.gear_version,
            special=special,
            changed=frame["changed"],
        )
        if frame["pts"] is not None:
            self.last_pts = frame["pts"]
        self.last = deepcopy(report)
        return deepcopy(report)
