"""Ordinary board, screen-only anvils and card selection with two independent reads."""

import numpy as np
from pathlib import Path
from .engine import ITEMS, UNITS, CELLS, BENCH
from .match_rules import templates, score, package_bonus
from .combat_window import overlay, carousel


WOOD = np.load(Path(__file__).with_name("anvil_wood10.npy"), allow_pickle=False)

SILVER = np.load(Path(__file__).with_name("anvil_silver10.npy"), allow_pickle=False)


def visible(frame, occupied=()):
    if frame is None or frame.shape[:2] != (1152, 2048):
        return []
    bank = templates()
    ans = []
    for i in range(9):
        k = f"b{i + 1}"
        if k in occupied:
            continue
        x = 439 + 129 * i
        patch = frame[731:863, x - 51 : x + 52]
        if (
            score(patch, SILVER) > 0.92
            or score(patch, WOOD) > 0.92
            or any(
                score(patch, bank[ref]) > 0.9
                for ref in ("anvil", "normal_anvil", "late_anvil")
            )
        ):
            ans.append(k)
    return ans


def cards(f):
    if (
        f is None
        or f.shape[:2] != (1152, 2048)
        or score(f[867:949, 919:1130], templates()["header"]) < 0.86
    ):
        return []
    labels = templates()["labels"].tolist()
    icons = templates()["cards"]
    candidates = []
    for n in (4, 5):
        row = []
        for i in range(n):
            x = round(1024 + (i - (n - 1) / 2) * 257)
            p = f[945:1039, x - 44 : x + 44]
            ranks = sorted(
                [(score(p, t), label) for t, label in zip(icons, labels)], reverse=True
            )
            val, label = ranks[0]
            if val > 0.85 and val - ranks[1][0] > 0.07:
                row.append((label, x))
        if len(row) == n and len(set(name for name, _ in row)) == n:
            candidates.append(row)
    return candidates[0] if len(candidates) == 1 else []


def fit(name, role):
    from .gear_rotation import _fit

    if name == "纳沃利烁刃":
        return 62 if role.endswith("射手") else 38 if role.endswith("术师") else 0
    if name == "黎明圣盾":
        return 60 if "坦克" in role else 0
    if name == "虚空护手":
        return 41 if "坦克" in role else 0
    if name == "三相之力":
        return 43 if "战士" in role else 26
    if name == "中娅悖论":
        return 40 if "术师" in role else 23
    if name == "连指手套":
        return 37 if "战士" in role else 10
    if name == "虚空之杖":
        return 48 if "术师" in role else 0
    return _fit(name, role)


def suggest(s, row):
    bag = s.get("items") or ()
    goals = s.get("item_goals") or {}
    candidates = []
    for name, x in row:
        if name not in ITEMS:
            continue
        for k, p in s.get("roster", {}).items():
            n = p["name"]
            worn = p.get("gear")
            if (
                k not in CELLS
                or n not in UNITS
                or worn is None
                or len(worn) >= 3
                or name in worn
                or not p.get("confirmed", True)
                or p.get("gear_locked")
            ):
                continue
            u = UNITS[n]
            points = fit(name, u["role"])
            if ITEMS[name]["category"] == "散件":
                points = 6
                for result in goals.get(n, []):
                    parts = list(ITEMS.get(result, {}).get("components") or [])
                    if name in parts and result not in worn:
                        parts.remove(name)
                        points = max(
                            points,
                            70 if any(t in bag or t in worn for t in parts) else 32,
                        )
                if any(
                    name in it.get("components", [])
                    and len(it["components"]) == 2
                    and any(
                        g in bag or g in worn for g in it["components"] if g != name
                    )
                    and fit(q, u["role"]) >= 34
                    for q, it in ITEMS.items()
                    if it.get("components")
                ):
                    points = max(points, 45)
            if not points:
                continue
            value = (
                points
                + package_bonus(s, n, name, worn)
                + 3 * p["stars"]
                + 2 * u["cost"]
                + 8 * (n in (s.get("guide_carries") or []))
            )
            candidates.append((value, name, x, n))
    if candidates:
        _, name, x, n = max(candidates)
        return dict(
            kind="choose",
            point=[x, 995],
            item=name,
            anvil_choice=True,
            options=row,
            reason=f"锻造器优先{name}，候选持有人{n}",
        )


class Anvils:
    def __init__(self):
        self.reset()

    def reset(self):
        self.key = None
        self.pending = None
        self.last = None
        self.started = None
        self.status = ""

    def observe(self, s, f, t):
        if self.pending and (self.pending != s.get("stage") or t - self.started > 12):
            self.reset()
        if self.pending:
            r = cards(f)
            self.key = r if r and r == self.last else None
            self.last = r
            self.status = "核对装备选项" if self.key else "装备选项未读齐"

    def sent(self, s, j, t):
        if j.get("open_anvil"):
            self.pending = s["stage"]
            self.started = t
            self.key = self.last = None
        elif j.get("anvil_choice"):
            self.reset()

    def offer(self, s):
        if (
            s.get("mode") != "normal"
            or not s.get("own_board")
            or not s.get("geometry_verified")
            or not s.get("stage")
            or carousel(s.get("stage"))
            or any(
                s.get(k)
                for k in (
                    "user_takeover",
                    "stale",
                    "dragging",
                    "selected",
                    "paused",
                    "stop_requested",
                    "offers",
                    "menu",
                    "detail_open",
                )
            )
            or s.get("scout_rank") is not None
            or s.get("health") == 0
        ):
            return
        if self.pending:
            if self.key and self.pending == s["stage"]:
                return suggest(s, self.key)
            return
        if (
            overlay(s)
            or s.get("phase") not in ("prepare", "combat")
            or not s.get("health")
            or (s.get("seconds_left") or 0) < 6
            or len(s.get("items") or []) >= 9
        ):
            return
        for slot in s.get("anvil_slots") or ():
            if (
                slot in BENCH
                and slot not in s["roster"]
                and slot not in s["loc"]
                and slot not in (s.get("uncertain") or ())
            ):
                return dict(
                    kind="anvil",
                    src=slot,
                    open_anvil=True,
                    reason="处理已核实的备战席锻造器",
                )
