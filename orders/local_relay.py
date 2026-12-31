"""Local normal-mode options. Pure proposals, never touch the keyboard or pointer."""

from collections import Counter
from .engine import UNITS, ITEMS, CELLS, BENCH
from .gear_rotation import GOLD, SINGLE, _rank, _candidates, _base, SUPPORTED
from .econ_comp import trait_counts, tier


def signature(piece):
    return (
        piece.get("name"),
        piece.get("stars"),
        tuple(sorted(piece.get("gear") or [])),
    )


def rotation(state):
    """Use shared allocation scoring, not trial-mode permission or tray indices."""
    from .gear_steward import templates

    bag = state.get("items") or []
    if (
        not state.get("normal_coordination")
        or state.get("mode") != "normal"
        or state.get("phase") != "prepare"
        or not {SINGLE, GOLD}.intersection(bag)
        or any(n not in ITEMS for n in bag)
        or len(bag) >= 10
    ):
        return
    pieces = state["roster"]
    if any(
        p.get("gear") is None
        or any(n not in ITEMS for n in p["gear"])
        or not p.get("confirmed", True)
        for p in pieces.values()
    ):
        return
    focus = set(state.get("lineup_focus") or ()) | set(
        (state.get("plan") or {}).get("core", ())
    )
    locked = [
        pos
        for pos, p in pieces.items()
        if p.get("protected") or p.get("gear_locked") or p.get("temporary")
    ]
    from .round_coach import priorities, carry_bonus

    snapshot = dict(
        pieces=pieces,
        normal_extra=("黎明圣盾", "纳沃利烁刃", "虚空之杖", "三相之力", "中娅悖论"),
        items=bag,
        goal=dict(carries=sorted(focus), gear_locked=locked, gear=priorities(state)),
    )
    rows = _rank(snapshot)
    for k, v in carry_bonus(state, pieces).items():
        rows[k]["strength"] += v
    # Leave unknown or incomplete recipes alone. Prefer immediate loose-item
    # placement before paying for a strip unless the whole transfer is better.
    choices = (
        c
        for c in _candidates(snapshot, rows)
        if c[1]
        and c[0][0]
        >= (24 if c[2] == SINGLE and state.get("remover_charges") in (-1, 1) else 9)
        and not (c[2] == SINGLE and state.get("remover_charges") == 0)
        and all(
            templates(g)
            and (_base(g) in SUPPORTED or _base(g) in snapshot["normal_extra"])
            for _, g in c[3]
        )
        and not (
            c[2] == SINGLE
            and pieces[c[1]]["name"] in state.get("guide_carries", [])
            and any(dst == c[1] for dst, g in c[3])
        )
    )
    best = max(choices, key=lambda c: c[0], default=None)
    if not best:
        return
    rank, src, tool, pairs = best

    def action(pos, item):
        return dict(
            kind="equip",
            name=pieces[pos]["name"],
            pos=pos,
            item=item,
            stars=pieces[pos]["stars"],
        )

    plan = [action(src, tool)] + [action(pos, item) for pos, item in pairs]
    return dict(
        steps=plan,
        score=min(99, 56 + rank[0]),
        rotation=True,
        reason="整套拆卸并按职责重分",
        name=tool,
        holders={pos: signature(pieces[pos]) for pos in {src, *(p for p, _ in pairs)}},
    )


def rotation_start(s, proposal, stable):
    if not (
        stable >= 2
        and (s.get("roster_verified") or (s.get("board_complete") and s.get("geometry_verified") and
             proposal["steps"][0]["pos"] in (s.get("verified_donors") or ()) and
             set(proposal["holders"])<=set(CELLS)&set(s.get("loc") or {})))
        and s.get("phase") == "prepare"
        and s.get("mode") == "normal"
        and s.get("normal_coordination")
        and not s.get("drops")
        and not s.get("pending_changes")
        and not s.get("pending_merge")
        and not set(proposal["holders"]).intersection(s.get("conflicts") or ())
        and not set(proposal["holders"]).intersection(s.get("uncertain") or ())
        and (s.get("seconds_left") or 0) >= 2.5 + 1.25 * len(proposal["steps"])
    ):
        return
    first, *rest = proposal["steps"]
    if first["item"] not in s["items"] or len(s["items"]) + len(rest) > 10:
        return
    for pos, stamp in proposal["holders"].items():
        p = s["roster"].get(pos)
        if (
            not p
            or not p.get("confirmed", True)
            or p.get("gear_locked")
            or p.get("protected")
            or signature(p) != stamp
        ):
            return
    if Counter(g["item"] for g in rest) != Counter(s["roster"][first["pos"]]["gear"]):
        return
    return dict(first, redistribute=rest)


class Distribution:
    """An observed return creates a transaction. Never speculate on which slots moved."""

    def __init__(self):
        self.pending = []
        self.used_stage = None

    def settled(self, base, job, status, why):
        if not (job.get("redistribute") or job.get("distribution_step")):
            return
        self.used_stage = base["stage"]
        if status != "confirmed":
            self.pending = []
            return
        if job.get("redistribute") and why == "returned":
            self.pending = job["redistribute"].copy()
            self.expected = {
                j["pos"]: signature(base["roster"][j["pos"]]) for j in self.pending
            }
            self.expected[job["pos"]] = (job["name"], job["stars"], ())
        elif self.pending and why == "worn":
            step = self.pending.pop(0)
            pos = step["pos"]
            name, stars, gear = self.expected[pos]
            self.expected[pos] = (name, stars, tuple(sorted((*gear, step["item"]))))
        else:
            self.pending = []

    def offer(self, s):
        if not self.pending:
            return
        if s.get("stage") != self.used_stage or s.get("phase") != "prepare":
            self.pending = []
            return
        if not (s.get("field_verified") or (s.get("board_complete") and s.get("geometry_verified") and
                self.pending[0]["pos"] in CELLS)) or not s.get("own_board"):
            return
        step = self.pending[0]
        pos = step["pos"]
        piece = s["roster"].get(pos)
        if (
            not piece
            or not piece.get("confirmed", True)
            or piece.get("gear_locked")
            or signature(piece) != self.expected[pos]
            or pos in (s.get("conflicts") or ())
            or len(piece["gear"]) >= 3
            or step["item"] not in s["items"]
            or pos not in s["loc"]
            or pos in (s.get("uncertain") or ())
        ):
            self.pending = []
            return
        return dict(step, distribution_step=True, continuation=True)


def funding_sale(s, wanted, floor, excluded=()):
    """Sell a verified idle single only for actual space, an immediate buy, or interest."""
    if not (
        s.get("normal_coordination")
        and s.get("mode") == "normal"
        and s.get("phase") == "prepare"
        and s.get("roster_verified")
        and s.get("own_board")
        and (s.get("seconds_left") or 0) > 3
        and type(s.get("gold")) is int
        and s.get("health")
        and not s.get("pending_merge")
        and not s.get("pending_changes")
        and not s.get("conflicts")
        and len(s.get("shop", [])) == 5
        and all(n in UNITS or n == "-" for n in s["shop"])
        and any(n in UNITS for n in s["shop"])
    ):
        return
    roster = s["roster"]
    field = [p for k, p in roster.items() if k in CELLS]
    if sum(UNITS[p["name"]]["slots"] for p in field) != s["level"]:
        return
    unique = Counter(p["name"] for p in roster.values())
    target = (
        set(wanted)
        | set(s.get("lineup_focus") or ())
        | set((s.get("plan") or {}).get("core", ()))
    )
    live = trait_counts(field)
    protected = (
        target
        | set(s.get("protect") or ())
        | set(s.get("protected") or ())
        | set(s["shop"])
    )
    for n, policy in (s.get("policy") or {}).items():
        if policy.get("action") == "buy" or policy.get("gains"):
            protected.add(n)
    space = len(set(BENCH) - set(s["loc"]) - set(s.get("anvil_slots") or ()))
    cash = s["gold"]
    prices = [
        UNITS[n]["cost"]
        for n in target.intersection(s["shop"])
        if n in UNITS
        and not any(q["name"] == n and q["stars"] >= 2 for q in roster.values())
    ]
    if any(unique[n] >= 2 for n in target.intersection(s["shop"])):
        return
    hard = max(floor, s.get("reserve") or 0)
    candidates = []
    for pos, p in roster.items():
        n = p["name"]
        cost = UNITS[n]["cost"]
        if (
            pos not in BENCH
            or pos not in s["loc"]
            or pos in excluded
            or pos in (s.get("uncertain") or ())
            or pos in protected
            or n in protected
            or pos in (s.get("anvil_slots") or ())
            or not p.get("confirmed", True)
            or p.get("gear") != []
            or p["stars"] != 1
            or unique[n] != 1
            or p.get("protected")
            or p.get("temporary")
            or cost >= 4
        ):
            continue
        traits = trait_counts([*field, p])
        if any(
            tier(tag, num) > max(1, tier(tag, live.get(tag, 0)))
            for tag, num in traits.items()
        ):
            continue
        buy = any(cash < price + hard <= cash + cost for price in prices)
        interest = (
            space <= 3
            and cash < 50
            and (cash + cost) // 10 > cash // 10
            and s["health"] > 30
        )
        if not (buy or space <= 1 or interest):
            continue
        if (
            not buy
            and space > 1
            and any(live.get(t, 0) >= 2 for t in UNITS[n]["traits"])
        ):
            continue
        why = "补足目标牌差额" if buy else "备战席留位" if space <= 1 else "跨利息档"
        candidates.append((not buy, cost, pos, n, why))
    if candidates:
        _, cost, pos, n, why = min(candidates)
        return dict(
            kind="sell",
            name=n,
            src=pos,
            expected_price=cost,
            reason=why,
            follow_purchase=True,
        )


def read_bench_panel(frame):
    """Read a positive star + portrait; never infer empty gear from absent icons."""
    from .stream_vision import _panel, _bank
    import numpy as np

    if frame is None or frame.shape[:2] != (1152, 2048):
        return None
    detail = _panel(frame, _bank())
    if detail["name"] not in UNITS or detail["stars"] not in (1, 2):
        return (None, None, False) if detail.get("score") is not None else None
    slots = [frame[586:632, x : x + 44] for x in (1819, 1896, 1973)]
    empty = all(
        12 <= np.mean(q) <= 24 and q.max() < 34 and q.std(axis=(0, 1)).max() < 3
        for q in slots
    )
    return detail["name"], detail["stars"], empty


class BenchProbe:
    """One scoped inspection of a previously unknown seat. Never sell off one reading."""

    def __init__(self):
        self.stage = None
        self.seen = set()
        self.active = None
        self.candidate = None
        self.close_ready = False

    def propose(self, s, frame, stable):
        if self.stage != s.get("stage"):
            self.seen.clear()
            self.stage = s.get("stage")
        if (
            self.active
            or len(self.seen) >= 3
            or stable < 2
            or s.get("phase") != "prepare"
            or not s.get("geometry_verified")
            or not s.get("board_complete")
            or s.get("detail_open")
            or s.get("pending_merge")
            or s.get("pending_changes")
            or (s.get("seconds_left") or 0) < 5
            or not s.get("health")
            or not s.get("own_board")
            or s.get("scout_rank") is not None
        ):
            return
        extra = (
            (set(s["loc"]) & set(BENCH))
            - s["roster"].keys()
            - self.seen
            - set(s.get("anvil_slots") or ())
        )
        if not extra or frame is None or read_bench_panel(frame):
            return
        pos = min(extra)
        x, y = s["loc"][pos]
        if (
            not 295 <= y <= 330
            or abs(round(x * 2048 / 852) - (439 + 129 * (int(pos[1:]) - 1))) > 26
        ):
            return
        return dict(
            kind="inspect",
            probe=pos,
            point=[round(x * 2048 / 852), round(y * 2.4) + 59],
        )

    def opened(self, base, pos, now):
        self.active = (base["stage"], pos, now, base["loc"][pos])
        self.seen.add(pos)
        self.candidate = None
        self.close_ready = False

    def observe(self, s, frame, now):
        from math import dist

        if not self.active:
            return
        stage, pos, ts, xy = self.active
        if (
            now - ts > 1.35
            or stage != s.get("stage")
            or not s.get("own_board")
            or s.get("phase") not in ("prepare", "unknown")
            or s.get("scout_rank") is not None
            or s.get("user_takeover")
            or s.get("paused")
            or s.get("stop_requested")
            or s.get("choice")
            or s.get("menu")
            or s.get("dragging")
        ):
            self.active = None
            return
        q = read_bench_panel(frame)
        if not q or q != self.candidate:
            self.candidate = q
            self.close_ready = False
            return
        self.close_ready = True
        if (
            q[2]
            and pos not in s["roster"]
            and pos in s["loc"]
            and dist(s["loc"][pos], xy) <= 3
            and not s.get("pending_merge")
            and not s.get("pending_changes")
            and pos not in (s.get("anvil_slots") or ())
            and not s.get("uncertain")
        ):
            s["roster"][pos] = dict(name=q[0], stars=q[1], gear=[], confirmed=True)


def readiness(permissions):
    """Fast local readiness report before binding a Device; never override a permission."""
    from .gear_steward import templates
    from .tactic_jobs import TACTICS
    from .trial_run import GRID

    errors = []
    for worker in ("formation", "market", "gear"):
        if not callable(TACTICS.get(worker)):
            errors.append(worker)
    if not (set(BENCH) | set(CELLS)) <= GRID.keys():
        errors.append("缺少可操作格位")
    unavailable = [
        name for name in sorted(SUPPORTED) if name in ITEMS and not templates(name)
    ]
    return dict(
        errors=errors,
        restricted=sorted(
            {"position", "move", "sell", "equip", "level", "roll"} - permissions
        ),
        workers=sorted(TACTICS),
        missing_templates=unavailable,
    )
