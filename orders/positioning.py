"""One-step positional improvements. Called in the existing formation worker."""

from .engine import UNITS, CELLS, BENCH
from .econ_comp import TRAITS, trait_counts, tier


def _xy(k):
    return int(k[1]), int(k[3])


def _role(p):
    unit = UNITS[p["name"]]
    if unit["stats"]["range"] >= 3:
        return "carry"
    return "tank" if "坦克" in unit["role"] else "melee"


def _strength(p):
    return (
        1.75 * UNITS[p["name"]]["cost"]
        + 8 * (p["stars"] - 1)
        + 3 * len(p.get("gear") or ())
    )


def _objective(board, side, core, guide=None):
    # Minimize distance to useful range, clustering of backliners and
    # isolated carries. Compare whole-board cost to prevent oscillation.
    front = []
    back = []
    cost = 0
    leads = {
        role: max(
            (v for v in board.values() if _role(v) == role),
            key=lambda v: (_strength(v) + 5 * (v["name"] in core), v["name"]),
            default=None,
        )
        for role in ("carry", "tank")
    }
    for cell, p in board.items():
        row, col = _xy(cell)
        role = _role(p)
        desired = (guide or {}).get(p["name"])
        if desired in CELLS:
            r, c = _xy(desired)
            cost += (
                min(5, abs(r - row) * 2 + abs(c - col))
                if not side
                else min(2, abs(r - row))
            )
        if p is leads.get("tank"):
            cost += min(6, 3 * max(0, abs(col - 4) - 1))
        if p is leads.get("carry") and (
            p["name"] in core or (row == 4 and p.get("gear"))
        ):
            if row != 4 and UNITS[p["name"]]["stats"]["range"] >= 4:
                cost += 8
            cost += min(8, 3 * min(col - 1, 7 - col))
        if role == "carry":
            # A screened third-row carry is already in the back line. Charge
            # less for that row and let spacing decide whether to reposition.
            screened = row == 3 and any(
                _xy(k)[0] <= 2 and abs(_xy(k)[1] - col) <= 1 and _role(u) != "carry"
                for k, u in board.items()
            )
            cost += 2 if screened else max(0, 4 - row) * 7
            if (
                guide
                and row < 4
                and (
                    (desired and desired.startswith("r4"))
                    or (p.get("gear") and UNITS[p["name"]]["stats"]["range"] >= 4)
                )
            ):
                cost += 9
            back.append((col, p))
        elif role == "tank":
            cost += 6 * (row - 1)
            if row <= 2:
                front.append(col)
        else:
            cost += max(0, row - 2) * 6
            if row <= 2:
                front.append(col)
    for i, (col, p) in enumerate(back):
        lead = bool(
            p["name"] in core
            or len(p.get("gear") or []) >= 2
            or any(
                g in ("鬼索的狂暴之刃", "无尽之刃", "红霸符")
                for g in p.get("gear") or []
            )
        )
        if front and min(abs(c - col) for c in front) > 1:
            cost += 5 if lead else 2
        if lead and ((col <= 2 and side == "left") or (col >= 6 and side == "right")):
            cost += 5
        cost += 4 * sum(abs(c - col) <= 1 for c, _ in back[:i])
    if front and all(abs(c - 4) > 1 for c in front):
        cost += 4
    return cost


def _put(src, p, dst, prio, why):
    return dict(
        kind="move",
        src=src,
        dst=dst,
        name=p["name"],
        stars=p["stars"],
        priority=prio,
        reason=why,
    )


def protects_route(old, new, core):
    """Preserve a major vertical one unit from a planned breakpoint."""
    for tag, count in old.items():
        if count <= new.get(tag, 0):
            continue
        if tier(tag, count) > tier(tag, new.get(tag, 0)):
            return True
        if (
            count >= 4
            and count + 1 in TRAITS[tag]["breakpoints"]
            and sum(tag in UNITS[n]["traits"] for n in core if n in UNITS) >= 2
        ):
            return True
    return False


def propose(s, formation):
    roster = s.get("roster") or {}
    bad = set(s.get("blocked_cells") or []) | set(s.get("anvil_slots") or [])
    field = {k: p for k, p in roster.items() if k in CELLS and k not in bad}
    held = set(roster) | bad
    core = set((s.get("plan") or {}).get("core", ())) | set(s.get("lineup_focus") or ())
    side = s.get("threat_side")
    available = [k for k in CELLS if k not in held]
    if not available or not field and not roster:
        return {}
    population = sum(UNITS[p["name"]]["slots"] for p in field.values())
    bench = [
        k
        for k in BENCH
        if k in roster
        and k not in bad
        and k not in (s.get("absent_bench") or ())
        and roster[k].get("confirmed", True)
    ]
    picks = {p["src"] for p in formation.get("target", {}).values()}

    def objective(board):
        return _objective(board, side, core, s.get("guide_positions"))

    def best(p, board, free):
        return min(
            free,
            key=lambda dst: (
                objective({**board, dst: p}),
                abs(int(dst[3]) - 4),
                dst,
            ),
        )

    if population < s["level"]:
        subs = [
            k
            for k in bench
            if UNITS[roster[k]["name"]]["slots"] + population <= s["level"]
        ]
        if subs:
            src = max(subs, key=lambda k: (k in picks, _strength(roster[k]), k))
            return _put(
                src,
                roster[src],
                best(roster[src], field, available),
                96,
                "补空位，按射程选前后排",
            )
    # A vertical can be two substitutions away. Recompute after the first
    # receipt rather than reserving a second (possibly stale) bench coordinate.
    empty = next((k for k in BENCH if k not in held), None)
    if s.get("normal_coordination") and empty and population == s["level"] and core:
        old = trait_counts(field.values())
        offers = []
        potential = trait_counts(
            [*field.values(), *(roster[k] for k in bench if roster[k]["name"] in core)]
        )
        for b in bench:
            incoming = roster[b]
            if incoming["name"] not in core or any(
                p["name"] == incoming["name"] for p in field.values()
            ):
                continue
            for src, p in field.items():
                if (
                    p["name"] in core
                    or p.get("gear") != []
                    or p.get("protected")
                    or not p.get("confirmed", True)
                    or UNITS[p["name"]]["slots"] != UNITS[incoming["name"]]["slots"]
                ):
                    continue
                rest = {k: v for k, v in field.items() if k != src}
                new = trait_counts([*rest.values(), incoming])
                goal = any(
                    n > old.get(tag, 0) >= 3
                    and tier(tag, potential.get(tag, 0)) > tier(tag, old[tag])
                    and sum(tag in UNITS[u]["traits"] for u in core if u in UNITS) >= 2
                    for tag, n in new.items()
                )
                # A stronger scheduled frontliner can replace an expendable melee unit
                # even when the next vertical breakpoint is not yet reachable.
                tank_upgrade = bool(
                    incoming["name"] in (s.get("guide_units") or ())
                    and _role(incoming) == "tank"
                    and _role(p) == "melee"
                    and p["stars"] <= incoming["stars"]
                    and _strength(incoming) > _strength(p)
                    and not protects_route(old, new, core)
                )
                # A committed carry may replace an unequipped temporary marksman
                # if a lost small synergy is paid for by another active breakpoint.
                carry_upgrade = bool(
                    incoming["name"] in (s.get("guide_carries") or ())
                    and incoming["name"] in (s.get("guide_units") or ())
                    and _role(incoming) == _role(p) == "carry"
                    and p["name"] not in (s.get("guide_units") or ())
                    and p["stars"] <= incoming["stars"]
                    and UNITS[incoming["name"]]["cost"] > UNITS[p["name"]]["cost"]
                    and not any(
                        n >= 3
                        and new.get(tag, 0) < n
                        and (n > 3 or tier(tag, new.get(tag, 0)) < 2)
                        for tag, n in old.items()
                    )
                    and s.get("carry_window", (s.get("seconds_left") or 0) >= 5)
                )
                if not (goal or tank_upgrade or carry_upgrade):
                    continue
                if not carry_upgrade and any(
                    n >= 3
                    and new.get(t, 0) < n
                    and sum(t in UNITS[u]["traits"] for u in core if u in UNITS) >= 2
                    for t, n in old.items()
                ):
                    continue
                swing = sum(
                    tier(tag, new.get(tag, 0)) - tier(tag, old.get(tag, 0))
                    for tag in old.keys() | new.keys()
                )
                if carry_upgrade and swing < 0:
                    continue
                gain = _strength(incoming) - _strength(p) + 5 * swing
                if tank_upgrade:
                    gain += 5
                if gain >= -3 and (swing >= 0 or gain >= 4):
                    offers.append((gain, b, src))
        if offers:
            gain, b, src = max(offers)
            incoming = roster[b]
            dst = best(
                incoming,
                {k: v for k, v in field.items() if k != src},
                available + [src],
            )
            return dict(
                _put(src, field[src], empty, 88, "替换过渡位，补入主力或提升羁绊"),
                promote=_put(b, incoming, dst, 98, "补入核心"),
                restore=_put(empty, field[src], src, 99, "局面改变，补回原位"),
            )
    current = objective(field)
    plans = []
    for src, p in sorted(field.items()):
        rest = {k: v for k, v in field.items() if k != src}
        dst = best(p, rest, available)
        gain = current - objective({**rest, dst: p})
        if gain < 4:
            continue
        reason = {
            "tank": "主坦前移，覆盖后排",
            "melee": "近战靠近前线",
            "carry": "后排拉开，避开集中火力",
        }[_role(p)]
        plans.append((gain, _put(src, p, dst, 65, reason)))
    if plans:
        gain, move = max(plans, key=lambda a: a[0])
        return dict(move, gain=gain)
    # Only promote a meaningful, same-size upgrade. Never trade away a trait
    # breakpoint or a worn unit. The source is put back if promotion fails.
    if empty and population == s["level"]:
        old = trait_counts(field.values())
        for b in sorted(bench, key=lambda k: -_strength(roster[k])):
            if b not in picks:
                continue
            incoming = roster[b]
            for src, p in sorted(field.items(), key=lambda z: _strength(z[1])):
                if (
                    src in picks
                    or p["name"] in core
                    or p.get("gear") != []
                    or p.get("protected")
                ):
                    continue
                if UNITS[p["name"]]["slots"] != UNITS[incoming["name"]]["slots"]:
                    continue
                if _strength(incoming) - _strength(p) < 4:
                    continue
                rest = {k: v for k, v in field.items() if k != src}
                new = trait_counts([*rest.values(), incoming])
                if protects_route(old, new, core):
                    continue
                dst = best(incoming, rest, available + [src])
                return dict(
                    _put(src, p, empty, 87, "空装过渡位换高质量弈子"),
                    promote=_put(b, incoming, dst, 98, "补入新主力"),
                    restore=_put(empty, p, src, 99, "换入条件变化，恢复原阵"),
                )
    return {}


class PressureSide:
    """Remember only the opening side concentration, never infer opponent identity."""

    def __init__(self):
        self.stage = None
        self.samples = []
        self.previous = None
        self.started = 0

    def observe(self, s, f, now):
        import cv2

        if not s.get("stage") or not s.get("own_board"):
            return
        if self.stage != s["stage"]:
            self.previous = None
            if len(self.samples) >= 2 and self.samples.count(self.samples[0]) >= max(
                2, len(self.samples) - 1
            ):
                self.previous = self.samples[0]
            self.stage = s["stage"]
            self.samples = []
            self.started = None
        if s.get("phase") != "combat" or len(self.samples) >= 5:
            return self.previous
        if self.started is None:
            self.started = now
        if now - self.started > 2.4:
            return self.previous
        crop = f[185:495, 440:1600]
        red = cv2.inRange(crop, (0, 0, 105), (55, 55, 255))
        xs = [
            x + w // 2
            for x, y, w, h, a in cv2.connectedComponentsWithStats(red)[2][1:]
            if 42 <= w <= 85 and 3 <= h <= 9 and a > w * h * 0.67
        ]
        if len(xs) >= 3:
            left = sum(x < 530 for x in xs)
            right = sum(x > 630 for x in xs)
            self.samples.append(
                "left" if left - right >= 2 else "right" if right - left >= 2 else None
            )
        return self.previous


def deployment(s, seat):
    """Validate an actual or prospective incoming seat against the same position solver."""
    move = propose(s, {"target": {"next": {"src": seat}}})
    if (move.get("promote") or move).get("src") == seat:
        return move


def preview_purchase(s, j, allowed):
    if (
        s.get("phase") != "prepare"
        or not s.get("roster_verified")
        or s.get("conflicts")
        or (s.get("seconds_left") or 0) <= 5
        or "move" not in allowed
        or not s.get("level")
    ):
        return False
    roster = s["roster"]
    if any(p["name"] == j["name"] for p in roster.values()):
        return False
    slot = next(
        (k for k in BENCH if k not in roster and k not in (s.get("anvil_slots") or ())),
        None,
    )
    if not slot:
        return False
    if (
        sum(UNITS[p["name"]]["slots"] for k, p in roster.items() if k in CELLS)
        >= s["level"]
        and "position" not in allowed
    ):
        return False
    trial = {**roster, slot: dict(name=j["name"], stars=1, gear=[])}
    return bool(deployment(dict(s, roster=trial), slot))
