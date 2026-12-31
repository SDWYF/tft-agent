"""One standard-game session. The worker owns input, the observer owns receipts.
Only an explicit current-match ticket can arm the worker. All points are in
2048x1152 normalized client coordinates. No lobby/queue operations here.
"""

import time
import json
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from collections import Counter, deque
from math import dist
from .session_paths import D
from .trial_status import atomic, read_json
from .engine import UNITS, ITEMS, CELLS, BENCH
from .trial_run import GRID
from .roster_receipts import buy_delta
from .gear_steward import gloves, read_icons
from .avatar_lane import AvatarLane, PickupReader, clear, zone
from .positioning import PressureSide
from .handoff import Handoff, spare_bench
from .receipt_lane import MergeWatch, decisive
from .market_lane import resolve as resolve_market
from .rolling_strategy import RollingStrategy, authorize
from .state_bus import FrameStateBus
from .forecast_ledger import ForecastLedger
from .local_relay import BenchProbe, Distribution, funding_sale, rotation_start
from .shop_intent import ShopIntent
from .tempo import purchase_issue
from .combat_window import Evidence, overlay, clear_seats, seat
from .equip_motion import trajectory
from .game_gear import inventory
from .trial_window import TrialWindow
from .field_session import selection
from .match_movie import Shared
from .trial_port import selected_square
from . import match_rules as mr
from .anvil_lane import Anvils, cards as anvil_cards
from .fifth_features import anvils as recognizable_anvils
from .combat_window import carousel
from .carousel_intercept import DraftTracker
from .round_coach import purchase_table, trade_plan, surplus_sale, high_route
import cv2

clock = time.perf_counter


def lifted(before, after, src, xy):
    """Fallback when the lifted piece hides its own gold outline."""
    from .board_vision import detect, layout

    if not selection(after) or selection(before):
        return False
    a, _ = detect(layout(before))
    b, _ = detect(layout(after))
    return (
        src in a
        and dist(a[src], xy) <= 4
        and set(a) - set(b) == {src}
        and not set(b) - set(a)
        and all(dist(a[k], b[k]) < 5 for k in b)
    )


def enabled_for_match(cfg):
    """A single bound ordinary match can opt into automatic XP and rerolls."""
    enabled = set(
        cfg.get("auto", "want loot move buy sell equip position last_fight").split()
    )
    if cfg.get("mode") == "normal" and cfg.get("economy_auto") is True:
        enabled.update(("level", "roll"))
        if "auto" not in cfg:
            enabled.update(("probe", "scout"))
    return enabled


def emit(event, **data):
    with (D / "device.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(
            json.dumps(
                dict(at=clock(), wall=time.time(), event=event, **data),
                ensure_ascii=False,
                default=int,
            )
            + "\n"
        )


def icon_name(frame, loc, roster, pos):
    return [i["name"] for i in read_icons(frame, loc, roster).get(pos, [])]


def recover_tall_bench(s, loc, off, frame, pending):
    """Recover only a known two-star holder or the destination of its pending move."""
    if not (off and s.get("own_board") and s.get("geometry_verified")
            and s.get("phase") == "prepare" and not s.get("dragging")
            and not s.get("choice") and s.get("scout_rank") is None):
        return
    from .board_vision import layout
    import numpy as np

    job = (pending or {}).get("job") or {}
    candidates = {}
    for x, y in off:
        k = min(BENCH, key=lambda b: abs(x * 2048 / 852 - GRID[b][0]))
        if (k not in loc and k not in (s.get("anvil_slots") or ())
                and 293 <= y < 300 and abs(x * 2048 / 852 - GRID[k][0]) < 20):
            candidates.setdefault(k, []).append((x, y))
    for k, points in candidates.items():
        if len(points) != 1 or k in (s.get("conflicts") or ()):
            continue
        unit = s["roster"].get(k)
        if job.get("kind") == "move" and job.get("dst") == k:
            base = pending["base"]
            if (unit or job["src"] in loc or base.get("stage") != s.get("stage")
                    or k in base["loc"]):
                continue
            unit = base["roster"].get(job["src"])
        if not unit or unit.get("stars") != 2 or not unit.get("confirmed", True):
            continue
        gear = unit.get("gear")
        if not gear or "?" in gear or gloves(gear):
            continue
        x, y = points[0]
        b, g, r = cv2.split(layout(frame)[y-2:y+5, x-20:x-13].astype(np.int16))
        if np.count_nonzero((b > 125) & (g > 110) & (b - r > 18)) < 4:
            continue
        if Counter(icon_name(frame, {k: (x, y)}, {k: unit}, k)) == Counter(gear):
            loc[k] = (x, y)


def current_target(frame, j, s):
    """Only retain the proposed shop portrait or bench seat across the worker handoff."""
    if frame is None:
        return
    if j["kind"] == "buy":
        x = 612 + 216 * (j["slot"] - 1)
        tile = frame[1008:1090, x - 34 : x + 73]
        if tile.shape[:2] == (82, 107) and tile.std() >= 14:
            return cv2.resize(tile, (32, 24), interpolation=cv2.INTER_AREA)
    elif j["kind"] == "sell":
        return seat(frame, s["loc"][j["src"]])


def same_target(ref, tile):
    return bool(
        ref is not None
        and tile is not None
        and tile.shape == ref.shape
        and cv2.matchTemplate(tile, ref, cv2.TM_CCOEFF_NORMED)[0, 0] >= 0.83
    )


def match_receipt(a, b, j, f):
    k = j["kind"]
    if not b.get("stage") or b["stage"] != a["stage"] or b.get("dragging"):
        return
    r = deepcopy(a["roster"])
    new = set(b["loc"])
    g = b.get("gold")
    if k == "buy":
        q = (
            buy_delta(r, a, b, j["slot"], j["name"])
            if a.get("phase") == "prepare"
            else None
        )
        if q:
            return q["kind"], q["roster"]
        if (
            type(g) is int
            and a["gold"] - g == UNITS[j["name"]]["cost"]
            and len(b.get("shop") or ()) == 5
            and b["shop"][j["slot"] - 1] == "-"
        ):
            added = new - set(a["loc"])
            removed = set(a["loc"]) - new
            if a.get("phase") != "prepare":
                # Field models move during combat and cannot prove a merge.
                added &= set(BENCH)
                removed &= set(BENCH)
                # A bench bar can reappear as combat ends. Only credit a
                # seat that was independently seen empty before this buy.
                added &= set(a.get("free_seats") or ())
                removed -= set(r)
            pair = [
                k for k, u in r.items() if u["name"] == j["name"] and u["stars"] == 1
            ]
            if (
                a.get("phase") == "prepare"
                and len(pair) == 2
                and not any(
                    set(pair).intersection(b.get(q) or ())
                    for q in ("conflicts", "anvil_slots", "uncertain")
                )
                and sum(p["name"] == j["name"] and p["stars"] == 2 for p in r.values())
                < 2
                and len(removed) == 1
                and removed <= set(pair)
                and not added
            ):
                keep = next(iter(set(pair) - removed))
                gone = next(iter(removed))
                if (
                    keep in new
                    and not r[gone].get("gear")
                    and keep in CELLS
                    and gone in BENCH
                ):
                    r[keep]["stars"] = 2
                    del r[gone]
                    return "field_merge", r
            if (
                len(pair) < 2
                and len(added) == 1
                and added <= set(BENCH)
                and not removed
                and not added.intersection(r)
            ):
                r[next(iter(added))] = dict(name=j["name"], stars=1, gear=[])
                return "new_seat", r
            return "paid_only", r
    if (
        k == "roll"
        and type(g) is int
        and g == a["gold"] - (0 if j.get("free") else 2)
        and b["shop"] != a["shop"]
        and sum(n in UNITS for n in b["shop"]) >= 4
    ):
        return "new_shop", r
    if k == "level" and j.get("bank_xp"):
        if (
            type(g) is int
            and g == a["gold"] - 4
            and b.get("level") == a["level"]
            and type(a.get("xp")) is int
            and b.get("xp") == a["xp"] + 4
        ):
            return "banked_xp", r
        return
    if k == "level" and j.get("expected_level"):
        if (
            b.get("level") == j["expected_level"]
            and type(g) is int
            and a["gold"] - g == j.get("cost")
            and j["expected_level"] == a["level"] + 1
        ):
            return "xp", r
        return
    if k == "level" and (
        b.get("level") == a["level"] + 1
        or (
            type(g) is int
            and g < a["gold"]
            and b.get("xp") != a.get("xp")
            and b.get("xp") is not None
        )
    ):
        return "xp", r
    if k == "sell" and j["src"] not in new and g is not None and g > a["gold"]:
        if j.get("expected_price") and g - a["gold"] != j["expected_price"]:
            return
        if a.get("phase") == "combat" and (
            g - a["gold"] != UNITS[j["name"]]["cost"] or j["src"] not in clear_seats(f)
        ):
            return
        r.pop(j["src"], None)
        return "sold", r
    if k == "move":
        src, dst = j["src"], j["dst"]
        if dst not in new or src in new or src not in r or dst in a["loc"]:
            return
        r[dst] = r.pop(src)
        return "placed", r
    if k == "equip" and j["pos"] in r and j["pos"] in new:
        p = j["pos"]
        item = j["item"]
        before, after = Counter(a["items"]), Counter(b["items"])
        expected = j.get("result", item)
        if item in ("金制装备拆卸器", "装备拆卸器"):
            # A stack can lose a charge without losing a tray slot. Verify the
            # full multiset returned and the original holder on two frames.
            removed = before - after
            if (
                before[item]
                and r[p]["gear"]
                and "?" not in r[p]["gear"]
                and removed in (Counter(), Counter([item]))
                and after - before == Counter(r[p]["gear"])
                and not icon_name(f, b["loc"], {p: r[p]}, p)
            ):
                r[p]["gear"] = []
                return "returned", r
            return
        if before[item] <= after[item]:
            return
        # Gloves generate two temporary icons in addition to the permanent one.
        target = {p: dict(r[p], gear=None)} if gloves([expected]) else {p: r[p]}
        if icon_name(f, b["loc"], target, p).count(expected) > (
            r[p].get("gear") or []
        ).count(expected):
            gear = list(r[p]["gear"] or [])
            if j.get("result"):
                gear = [u for u in gear if ITEMS.get(u, {}).get("category") != "散件"]
            gear.append(expected)
            r[p]["gear"] = gear
            return "worn", r
    if k == "loot" and not b.get("drops"):
        return "clear", r


def after_gear_failure(jobs, base, holder):
    """Keep an independent level+deploy pair, never a move of the uncertain holder."""
    jobs = list(jobs)
    keep = deque()
    for index, raw in enumerate(jobs):
        parts = raw.split()
        if not parts:
            continue
        if parts[0] in ("d", "b", "f"):
            keep.append(raw)
        elif (
            parts[0] == "m"
            and len(parts) in (3, 4)
            and index == 1
            and jobs[0].split()[:1] == ["f"]
            and base.get("normal_coordination")
            and base.get("phase") == "prepare"
        ):
            src, dst = parts[1:3]
            unit = (base.get("roster") or {}).get(src) or {}
            blocked = set(base.get("uncertain") or ()) | set(
                base.get("conflicts") or ()
            )
            if (
                src in BENCH
                and dst in CELLS
                and holder not in (src, dst)
                and src in (base.get("loc") or {})
                and dst not in base["loc"]
                and dst not in (base.get("dummy_cells") or ())
                and not blocked.intersection((src, dst))
                and unit.get("confirmed", True)
                and unit.get("name") in UNITS
                and (len(parts) == 3 or unit["name"] == parts[3])
            ):
                keep.append(f"m {src} {dst} {unit['name']}")
    return keep


def compile_order(raw, s):
    from .atomic_ops import compile_command

    return compile_command(raw, s, clear_destination=clear_destination, emit=emit)


def clear_destination(s, point):
    """Keep a click off the unit and the ball. The avatar crosses the pickup radius."""
    if len(point) != 2:
        return None
    x, y = point
    forbidden = [(x, y, 84) for k, (x, y) in GRID.items() if k in s.get("loc", {})]
    forbidden += [
        (round(x * 2048 / 852), round(y * 2.4) + 59, 80)
        for x, y in (s.get("loc") or {}).values()
    ]
    forbidden += [
        (d["x"], d["y"], 58) for d in s.get("drops", []) if "x" in d and "y" in d
    ]
    candidates = [
        (x + dx, y + dy) for dx in range(-144, 145, 24) for dy in range(-144, 145, 24)
    ]
    for a, b in sorted(candidates, key=lambda z: dist(z, point)):
        if (
            397 <= a <= 1660
            and 153 <= b <= 755
            and all(dist((a, b), (gx, gy)) > radius for gx, gy, radius in forbidden)
        ):
            return [a, b]
    return None


def checkpoint_level(s, floor):
    """Offer a full milestone only when a verified bench piece can use it now."""
    from .econ_comp import trait_counts, tier

    m = s.get("macro_control") or {}
    lv, gold, xp, cap = (s.get(k) for k in ("level", "gold", "xp", "xp_needed"))
    if not (
        s.get("mode") == "normal"
        and s.get("phase") == "prepare"
        and s.get("roster_verified")
        and s.get("own_board")
        and m.get("stage") == s.get("stage")
        and m.get("profile") in (8, 9)
        and not m.get("early")
        and not m.get("focus")
        and all(type(x) is int for x in (lv, gold, xp, cap))
        and 5 <= lv < min(8, m.get("ceiling") or 0)
        and 0 <= xp < cap - 2
        and (s.get("health") or 0) > 0
        and not any(
            s.get(k)
            for k in (
                "stale",
                "dragging",
                "stop_requested",
                "pending_merge",
                "pending_changes",
                "choice",
                "paused",
                "locked",
                "conflicts",
            )
        )
        and len(s.get("shop", ())) == 5
        and all(n == "-" or n in UNITS for n in s["shop"])
        and any(n in UNITS for n in s["shop"])
        and s.get("xp_gain", 4) == s.get("xp_cost", 4) == 4
    ):
        return
    roster = s["roster"]
    if any(
        p.get("name") not in UNITS
        or not p.get("confirmed", True)
        or p.get("stars") not in (1, 2, 3)
        for p in roster.values()
    ):
        return
    board = [p for pos, p in roster.items() if pos in CELLS]
    if sum(UNITS[p["name"]]["slots"] for p in board) != lv:
        return
    cost = 4 * ((cap - xp + 3) // 4)
    if cost > 64 or (s.get("seconds_left") or 0) < 4 + cost / 16:
        return
    before = trait_counts(board)
    core = set(s.get("lineup_focus") or ()) | set((s.get("plan") or {}).get("core", ()))
    choices = []
    for pos, p in roster.items():
        if (
            pos not in BENCH
            or pos in s.get("anvil_slots", ())
            or pos in (s.get("uncertain") or ())
        ):
            continue
        n = p["name"]
        if UNITS[n]["slots"] != 1 or any(q["name"] == n for q in board):
            continue
        after = trait_counts([*board, p])
        gains = [
            t
            for t, v in after.items()
            if tier(t, v) > max(1, tier(t, before.get(t, 0)))
        ]
        if gains or (p["stars"] >= 2 or UNITS[n]["cost"] >= 4) and n in core:
            choices.append(
                (len(gains), n in core, p["stars"], UNITS[n]["cost"], pos, n)
            )
    if not choices:
        return
    gains, focus, stars, price, pos, name = max(choices)
    # At most one tier of interest, except when the stage plan itself calls for stabilizing.
    minimum = max(
        floor,
        s.get("reserve") or 0,
        m.get("bank_after_level") or 0,
        min(m.get("floor", 50), 40 if gains or focus else 50),
    )
    if gold - cost < minimum:
        return
    return dict(
        kind="level",
        expected_level=lv + 1,
        expected_cap=cap,
        cost=cost,
        xp_clicks=cost // 4,
        deploy=name,
        bench_src=pos,
        reason="到达计划人口，备战席可立即补强",
    )


def wants_copy(s, n):
    if (s.get("macro_control") or {}).get("stop_chase") or s.get("guide_units"):
        return bool(purchase_table(s, [n]).get(n, {}).get("priority"))
    return (
        n in s.get("chase", ())
        or ((s.get("plan") or {}).get("reroll") and n in s["plan"].get("core", ()))
        or not any(
            p.get("name") == n and p.get("stars", 0) >= 2 for p in s["roster"].values()
        )
    )


def pressure_search(s, wanted, reserve):
    """Pre-authorized last-fight search. Never roll through a wanted or unknown card."""
    if not (
        s.get("phase") == "prepare"
        and s.get("own_board")
        and s.get("field_verified")
        and 0 < (s.get("health") or 0) <= 15
        and (s.get("seconds_left") or 0) > 3.5
        and (s.get("level") or 0) >= 7
        and not any(
            s.get(k)
            for k in (
                "stale",
                "locked",
                "dragging",
                "choice",
                "pending_merge",
                "stop_requested",
                "paused",
                "pending_changes",
            )
        )
        and len(s.get("shop", [])) == 5
        and len((set(s.get("loc", {})) | set(s.get("anvil_slots", ()))) & set(BENCH))
        < 8
        and all(n in UNITS or n == "-" for n in s["shop"])
        and any(n in UNITS for n in s["shop"])
    ):
        return False
    targets = [
        n
        for n in wanted
        if n in UNITS
        and not any(
            p.get("name") == n and p.get("stars", 0) >= 2
            for p in s.get("roster", {}).values()
        )
    ]
    if not targets or any(n in s["shop"] and wants_copy(s, n) for n in wanted):
        return False
    # Last life: when a deployed carry is one copy from upgrading, a more
    # expensive speculative target must not block the final affordable roll.
    pairs = [
        n
        for n in targets
        if any(pos in CELLS and p.get("name") == n for pos, p in s["roster"].items())
        and sum(
            p.get("name") == n and p.get("stars") == 1 and p.get("confirmed", True)
            for p in s["roster"].values()
        )
        == 2
    ]
    return (s.get("gold") or 0) >= reserve + 2 + max(
        UNITS[n]["cost"] for n in (pairs or targets)
    )


def battle_recipe(j, s):
    """Both components must already exist. The second drag still needs a new receipt."""
    import tft

    nxt = j.get("follow_gear") or {}
    cell = j.get("pos")
    p = s["roster"].get(cell) or {}
    seconds = s.get("seconds_left")
    if seconds is None:
        seconds = s.get("clock_raw")
    components = [j.get("item"), nxt.get("item")]
    if (
        not seconds
        or seconds < 9
        or not nxt.get("result")
        or nxt.get("pos") != cell
        or nxt.get("name") != p.get("name")
        or p.get("gear") is None
        or len(p["gear"]) >= 3
        or any(ITEMS.get(n, {}).get("category") == "散件" for n in p["gear"])
        or any(ITEMS.get(n, {}).get("category") != "散件" for n in components)
        or Counter(components) - Counter(s.get("items") or [])
    ):
        return False
    return tft.combine(*components)["name"] == nxt["result"]


def completes_third(job, worn):
    if len(worn) != 3 or not job.get("result") or any(g not in ITEMS for g in worn):
        return False
    parts = [g for g in worn if ITEMS[g].get("category") == "散件"]
    if len(parts) != 1 or ITEMS.get(job.get("item"), {}).get("category") != "散件":
        return False
    import tft

    recipe = tft.combine(parts[0], job["item"])
    return bool(recipe and recipe.get("name") == job["result"])


def valid(j, s):
    k = j["kind"]
    if (
        s.get("health") == 0
        or not s.get("own_board")
        or s.get("phase") == "result"
        or s.get("stale")
    ):
        return False
    if j.get("draft") and (
        not carousel(s.get("stage"))
        or j.get("stage") != s.get("stage")
        or any(
            s.get(k)
            for k in (
                "choice",
                "menu",
                "dragging",
                "user_takeover",
                "paused",
                "stop_requested",
                "selected",
                "offers",
            )
        )
    ):
        return False
    if j.get("anvil_choice"):
        return (
            k == "choose"
            and j.get("options")
            and (j["item"], j["point"][0]) in j["options"]
            and j["point"][1] == 995
            and not s.get("dragging")
            and not s.get("paused")
            and not s.get("user_takeover")
        )
    if k == "anvil":
        return bool(
            j.get("open_anvil")
            and not overlay(s)
            and j["src"] in s.get("anvil_slots", ())
            and j["src"] not in s.get("loc", {})
            and j["src"] not in s["roster"]
        )
    if k in ("walk", "choose", "close", "inspect"):
        x, y = j["point"]
        return 100 < x < 1840 and 75 < y < 990
    if overlay(s, movement=k == "loot") or k in (s.get("blocked") or ()):
        return False
    ops = s.get("ops") or {}
    phase = s.get("phase")
    if k == "loot":
        return bool(
            s.get("mode") == "normal"
            and (
                ops.get("loot")
                or (
                    j.get("park")
                    and not s.get("drops")
                    and s.get("phase") in ("combat", "prepare")
                )
            )
            and s.get("geometry_verified")
            and s.get("drops_verified")
            and s.get("avatar")
            and (s.get("drops") or j.get("park"))
            and clear(j["point"], zone(s))
            and dist(j["point"], s["avatar"]) >= 90
        )
    if phase != "prepare":
        if (
            s.get("mode") != "normal"
            or phase not in ("combat", "unknown")
            or not ops.get(k)
        ):
            return False
        if k == "sell":
            if phase != "combat" or j.get("src") not in ops.get("seats", ()):
                return False
        elif k == "equip":
            if (
                phase != "combat"
                or j.get("pos") not in ops.get("holders", ())
                or j.get("item") in ("金制装备拆卸器", "装备拆卸器")
                or (
                    not j.get("result")
                    and ITEMS.get(j.get("item"), {}).get("category") != "可合成"
                    and not battle_recipe(j, s)
                )
                or j.get("pos") in (s.get("conflicts") or ())
            ):
                return False
        elif k == "roll":
            if (
                phase != "combat"
                or not j.get("planned")
                or not s.get("free_seats")
                or (s.get("seconds_left") or 0) <= 4
            ):
                return False
        elif k != "buy":
            return False
    if (
        not s.get("stage")
        or s.get("dragging")
        or s.get("choice")
        or s.get("seconds_left") is not None
        and s["seconds_left"] <= 1
    ):
        return False
    if not s.get("health") or (k != "equip" and type(s.get("gold")) is not int):
        return False
    if k == "buy":
        i = j["slot"] - 1
        return (
            (phase == "prepare" or bool(s.get("free_seats")))
            and 0 <= i < 5
            and s["shop"][i] == j["name"]
            and j["name"] in UNITS
            and s["gold"] >= UNITS[j["name"]]["cost"]
            and (
                not set(BENCH)
                <= (set(s["loc"]) | set(s.get("anvil_slots", ())) | set(s["roster"]))
                or sum(
                    v["name"] == j["name"] and v["stars"] == 1
                    for v in s["roster"].values()
                )
                == 2
            )
        )
    if k == "level":
        if j.get("bank_xp"):
            return bool(
                s.get("mode") == "normal"
                and s.get("level") in (5, 6, 7)
                and (s.get("macro_control") or {}).get("surplus_xp")
                and s.get("roster_verified")
                and j.get("xp_clicks") == 1
                and j.get("cost") == 4
                and s["gold"] >= 58
                and type(s.get("xp")) is int
                and type(s.get("xp_needed")) is int
                and s["xp_needed"] - s["xp"] > 4
                and (s.get("seconds_left") or 0) > 5
            )
        return (
            s.get("level")
            and s["level"] < 10
            and 1 <= j["xp_clicks"] <= 16
            and s["gold"] >= 4 * j["xp_clicks"]
            and (
                "expected_level" not in j
                or (
                    j["expected_level"] == s["level"] + 1
                    and j.get("expected_cap") == s.get("xp_needed")
                    and type(s.get("xp_needed")) is int
                    and type(s.get("xp")) is int
                    and (s["xp_needed"] - s["xp"] + 3) // 4 == j["xp_clicks"]
                    and j.get("cost") == 4 * j["xp_clicks"]
                )
            )
        )
    if k == "roll":
        return (s["gold"] >= 2 or (s.get("verified_free") and j.get("free"))) and all(
            n in UNITS or n == "-" for n in s["shop"]
        )
    if k == "equip":
        return (
            j["pos"] in s["loc"]
            and j["pos"] not in (s.get("conflicts") or ())
            and j["pos"] in s["roster"]
            and (j.get("stars") is None or j["stars"] == s["roster"][j["pos"]].get("stars"))
            and (j.get("unit_id") is None or j["unit_id"] == s["roster"][j["pos"]].get("unit_id"))
            and j["item"] in s["items"]
            and j["item"] in ITEMS
            and (
                not gloves(s["roster"][j["pos"]].get("gear"))
                or j["item"] in ("金制装备拆卸器", "装备拆卸器")
            )
            and (not j.get("name") or s["roster"][j["pos"]]["name"] == j["name"])
        )
    if k in ("move", "sell"):
        p = s["roster"].get(j["src"])
        if (
            j["src"] not in s["loc"]
            or j["src"] in (s.get("conflicts") or ())
            or not p
            or (j.get("name") and j["name"] != p["name"])
            or (j.get("stars") and j["stars"] != p.get("stars"))
        ):
            return False
        if k == "sell":
            return (
                j["src"] in BENCH
                and (
                    p["stars"] == 1
                    or (
                        p["stars"] == 2
                        and j.get("release")
                        and j == mr.release(s, [])
                        and phase == "prepare"
                    )
                )
                and p.get("gear") == []
                and p.get("confirmed", True)
                and not p.get("protected")
                and (
                    p["name"] not in (s.get("plan") or {}).get("core", ())
                    or (j.get("release") and j == mr.release(s, []))
                )
                and (
                    phase == "prepare"
                    or sum(r["name"] == p["name"] for r in s["roster"].values()) == 1
                )
                and (
                    p["name"] not in s.get("lineup_focus", [])
                    or (j.get("release") and j == mr.release(s, []))
                )
            )
        return (
            j["dst"] in GRID
            and j["dst"] not in (s.get("dummy_cells") or ())
            and j["dst"] not in s["loc"]
            and j["dst"] not in s.get("anvil_slots", ())
            and (
                j["src"] in CELLS
                or j["dst"] in BENCH
                or len(set(s["loc"]) & set(CELLS)) < (s.get("level") or 0)
            )
        )
    return False


class Device:
    def __init__(self):
        self.w = TrialWindow()
        self.stream = Shared()
        self.key = (self.w.h, self.w.pid)
        self.w.deadline = time.monotonic() + 4200

    def ensure(self):
        w = self.w
        v = read_json(D / "game.json")
        if (
            v.get("closed")
            or (v.get("hwnd"), v.get("game")) != self.key
            or (D / "pause.flag").exists()
            or (D / "notes.stop").exists()
        ):
            raise RuntimeError("录制或对局状态变化")
        if self.w.gui.GetForegroundWindow() != w.h:
            raise RuntimeError("非游戏前台")

    def live(self):
        raw, t, h = self.stream.pull()
        if h != self.w.h or clock() - t > 0.30:
            raise RuntimeError("捕获过期")
        self.w.last_frame = time.monotonic() - (clock() - t)
        return cv2.resize(raw, (2048, 1152), interpolation=cv2.INTER_AREA)

    def send(self, j, s, ticket):
        self.ensure()
        if (
            self.w.gui.GetClientRect(self.w.h)[2:] != self.w.size
            or self.w.gui.ClientToScreen(self.w.h, (0, 0)) != self.w.origin
        ):
            new = TrialWindow()
            if (new.h, new.pid) != self.key:
                raise RuntimeError("窗口发生变化")
            new.deadline = self.w.deadline
            self.w = new
            emit("resize", size=new.size)
        k = j["kind"]
        w = self.w
        if clock() - s["pts"] > 0.38:
            raise RuntimeError("画面过期")
        w.prev = None
        w.guard(True)
        fresh = self.live()
        if k == "roll" and j.get("screen_free") and mr.refresh(fresh) != 0:
            raise RuntimeError("免费刷新已变化")
        if k == "roll" and j.get("planned"):
            from .match_hud import read_round

            if (
                read_round(fresh) != s["stage"]
                or not s.get("_shop_tiles")
                or any(
                    not same_target(
                        ref, current_target(fresh, dict(kind="buy", slot=i), s)
                    )
                    for i, ref in s["_shop_tiles"].items()
                )
            ):
                raise RuntimeError("预排刷新前商店变化")
        if j.get("draft"):
            from .match_hud import read_round

            if read_round(fresh) != s["stage"] or clock() - s["pts"] > 0.34:
                raise RuntimeError("选秀阶段或落点时效变化")
        if k in ("buy", "sell") and (
            s.get("phase") != "prepare" or j.get("follow_purchase")
        ):
            if not same_target(s.get("_target"), current_target(fresh, j, s)):
                raise RuntimeError("商店或备战席发生变化")
        if (
            j.get("probe")
            and k == "inspect"
            and not same_target(s.get("_target"), seat(fresh, s["loc"][j["probe"]]))
        ):
            raise RuntimeError("核对前格位已变")

        def click(pt, right=False):
            self.ensure()
            w.click(*pt, right)
            emit("press", ticket=ticket, kind=k, xy=pt, ts=w.clicks[-1], right=right)

        if k == "anvil":
            from .board_vision import detect, layout

            source = j["src"]
            live = detect(layout(fresh))[0]
            if (
                source not in recognizable_anvils(fresh, live)
                or selection(fresh)
                or anvil_cards(fresh)
            ):
                raise RuntimeError("锻造器已变化")
            x, y = GRID[source]
            w.point(x, y)
            w.guard(True)
            now = clock()
            w.api.mouse_event(2, 0, 0, 0, 0)
            try:
                emit(
                    "press",
                    ticket=ticket,
                    kind=k,
                    xy=[x, y],
                    dest=[950, 1060],
                    ts=time.monotonic(),
                )
                for i in range(1, 11):
                    time.sleep(0.018)
                    self.ensure()
                    if (
                        w.api.GetAsyncKeyState(27) & 0x8000
                        or dist(w.api.GetCursorPos(), w.prev) > 2
                    ):
                        raise RuntimeError("中止拖动锻造器")
                    pt = tuple(
                        o + round((a + (b - a) * i / 10) * sz / ref)
                        for o, a, b, sz, ref in zip(
                            w.origin, (x, y), (950, 1060), w.size, (2048, 1152)
                        )
                    )
                    if w.gui.WindowFromPoint(pt) != w.h:
                        raise RuntimeError("目标遮挡")
                    w.api.SetCursorPos(pt)
                    w.prev = pt
            finally:
                w.api.mouse_event(4, 0, 0, 0, 0)
            time.sleep(0.05)
        elif j.get("anvil_choice"):
            if anvil_cards(fresh) != j["options"]:
                raise RuntimeError("锻造器选项已变化")
            click(j["point"])
        elif k == "scout":
            from .scout_lane import click_guard

            point = click_guard(fresh, j)
            if not point or (D / "pause.flag").exists() or clock() - s["pts"] > 0.33:
                raise RuntimeError("侦察前证据已变")
            click(point)
        elif k == "buy":
            click((612 + 216 * (j["slot"] - 1), 1065))
        elif k == "roll":
            click((385, 1100))
        elif k == "level":
            for n in range(j["xp_clicks"]):
                if n:
                    f = self.live()
                    from .hud_2400 import read

                    lv = read(f).get("level")
                    if lv and lv != s["level"]:
                        break
                click((385, 1019))
        elif k in ("move", "sell"):
            p = j["src"]
            x, y = s["loc"][p]
            click((round(x * 2048 / 852), round(y * 2.4) + 59))
            start = clock()
            evidence = 0
            while clock() - start < 0.5:
                f = self.live()
                if selection(f) and selected_square(f, set(s["loc"])) == p:
                    break
                evidence = (
                    evidence + 1
                    if s.get("phase") == "prepare" and lifted(fresh, f, p, (x, y))
                    else 0
                )
                if evidence >= 2:
                    emit("lifted", ticket=ticket, src=p)
                    break
                time.sleep(0.017)
            else:
                raise RuntimeError("选取待核")
            click(GRID[j["dst"]] if k == "move" else (956, 1060))
        elif k == "equip":
            p = j["pos"]
            x, y = s["loc"][p]
            dest = (round(x * 2048 / 852), round(y * 2.4) + 72)
            i = j.get("verified_slot") or s["items"].index(j["item"]) + 1
            if not 1 <= i <= len(s["items"]) or s["items"][i - 1] != j["item"]:
                raise ValueError("目标槽位变化")
            path = trajectory(i, dest, profile="trial")
            current = self.live()
            if inventory(current) != s["items"]:
                raise RuntimeError("装备栏变更")
            if (
                s.get("phase") == "combat"
                or j.get("redistribute")
                or j.get("distribution_step")
            ):
                from .board_vision import detect, layout

                live = detect(layout(current))[0]
                if p not in live or dist(live[p], s["loc"][p]) > 2:
                    raise RuntimeError("持有人移动，撤销本次穿戴")
                if Counter(icon_name(current, live, {p: s["roster"][p]}, p)) != Counter(
                    s["roster"][p].get("gear") or []
                ):
                    raise RuntimeError("当前持装已变化")
            w.point(*path["source"])
            self.ensure()
            w.guard(True)
            now = clock()
            w.api.mouse_event(2, 0, 0, 0, 0)
            try:
                emit(
                    "press",
                    ticket=ticket,
                    kind=k,
                    xy=path["source"],
                    dest=dest,
                    ts=time.monotonic(),
                )
                for a in path["steps"][2:]:
                    ms = (a["at_ms"] - path["steps"][1]["at_ms"]) * 0.82
                    time.sleep(max(0, now + ms / 1000 - clock()))
                    w.guard()
                    if (
                        w.gui.GetForegroundWindow() != w.h
                        or dist(w.api.GetCursorPos(), w.prev) > 1.5
                        or w.api.GetAsyncKeyState(27) & 0x8000
                        or (D / "pause.flag").exists()
                    ):
                        raise RuntimeError("中止拖动")
                    pt = tuple(
                        o + round(c * u / r)
                        for o, c, u, r in zip(w.origin, a["xy"], w.size, (2048, 1152))
                    )
                    if w.gui.WindowFromPoint(pt) != w.h:
                        raise RuntimeError("目标遮挡")
                    w.api.SetCursorPos(pt)
                    w.prev = pt
            finally:
                w.api.mouse_event(4, 0, 0, 0, 0)
            time.sleep(0.04)
        elif k in ("loot", "walk", "choose", "close", "inspect"):
            click(j["point"], k in ("loot", "walk", "inspect"))
        else:
            raise ValueError(k)
        w.point(1460, 895)
        return clock()


class StandardPort:
    def __init__(self, device):
        self.device = device
        self.worker = ThreadPoolExecutor(1, thread_name_prefix="standard-input")
        self.pending = None
        self.last_frame = None
        self.planning_busy = True
        self.expect = None
        self.jobs = deque()
        self.count = Counter()
        self.stage = None
        self.last = {}
        self.limit = 0
        prior = read_json(D / "pilot.json")
        self.serial = int(prior.get("serial") or 0)
        self.confirmed_rolls = Counter(prior.get("confirmed_rolls") or {})
        self.seen_unlocks = set(prior.get("seen_unlocks") or ())
        self.note = "等待普通局开场"
        self.history = []
        self.rid = None
        self.directed_at = None
        self.enabled = set()
        self.wanted = []
        self.floor = 0
        self.last_loot = 0
        self.fail = set()
        self.stable = 0
        self.hint = None
        self.gear_key = None
        self.gear_jobs = []
        self.market_signature = None
        self.draft = DraftTracker()
        self.draft_view = {}
        self.loot_slots = {}
        self.loot_time = -100.0
        self.control = None
        self.route_key = None
        self.free_ui = None
        self.recent_worn = {}
        self.failed_roll = None
        self.anvil_lane = Anvils()
        self.trade_count = 0
        self.bought_pair = False
        self.arrivals = {}
        self.paid_counts = {}
        self.merge_watch = MergeWatch()
        self.market_decision = {}
        self.background = None
        self.strategy = RollingStrategy()
        previous = prior.get("control") or {}
        if previous.get("version"):
            self.strategy.version = previous["version"]
            if previous.get("state") != "legacy":
                # Do not replay steps or repurchase an old budget after a restart.
                self.strategy.plan = {"until_stage": "1-1"}
                self.strategy.state = "expired"
        self.bus = FrameStateBus()
        self.ledger = ForecastLedger(self.bus)
        self.frame_state = {}
        self._gear_binding = None
        self.last_receipt = None
        self.plan_at = 0
        self.inputs = []
        self.round_ttl = 0
        self.stage_mode = None
        self.expiry = 0
        self.busy_read = 0
        self.free = 0
        self.search_stage = None
        self.banner = {}
        self.anvils = []
        self.anvil_sample = set()
        self.last_anvil_time = 0
        self.evidence = Evidence()
        self.avatar = AvatarLane()
        self.reader = PickupReader()
        self.enemy = PressureSide()
        self.handoff = Handoff()
        self.intent = ShopIntent({}, 0)
        self.walk_job = None
        self.position = {}
        self.promoting = None
        self.adjustments = 0
        self.last_position = None
        self.banked_stage = None
        self.distribution = Distribution()
        self.probe = BenchProbe()
        self.sale_stage = None
        self.permission_warning = []
        self.panel_style = "A"
        self.human_note = ""
        self.note_until = 0
        self.note_stage = None
        self.steady_board = 0
        self.deploy_next = None
        self.blocked_since = None
        self.temporary_stage = None
        self.temp_arrival = None

    def enable_background(self, model=None):
        from .background_control import BackgroundControl
        if self.background is None:
            self.background = BackgroundControl(model, log=emit)

    def plan_ahead(self, s, lineup):
        if self.background:
            self.background.offer(self, s, lineup)

    def close(self):
        if self.background:
            self.background.close()
        self.worker.shutdown(wait=True)
        self.reader.close()
        self.device.stream.close()

    def request(self, req, *, background=False):
        if (
            not req
            or req.get("id") == self.rid
            or time.time() - req.get("time", 0) > 12
        ):
            return
        if "strategy" in req:
            if set(req) - {"strategy", "title", "time", "id"}:
                self.strategy.rejection = "策略信封不可混入旧动作或权限"
                emit("strategy_rejected", id=req["id"], reason=self.strategy.rejection)
                return False
            if not self.strategy.install(req["strategy"], time.time() - req["time"]):
                emit("strategy_rejected", id=req["id"], reason=self.strategy.rejection)
                return False
            if self.background and not background:
                self.background.manual_override(req["strategy"].get("cancel"))
            self.jobs.clear()
            self.intent.cancel()
            self.control = None
            self.blocked_since = None
            self.rid = req["id"]
            self.directed_at = clock()
            self.human_note = req.get("title") or "主控策略已更新"
            self.note = self.human_note
            self.note_until = clock() + 6
            self.note_stage = None
            emit("directive", id=self.rid, goals=req)
            return True
        self.rid = req["id"]
        self.blocked_since = None
        self.directed_at = clock()
        self.intent = ShopIntent(
            req, clock() - max(0, time.time() - req.get("time", 0))
        )
        self.banner.update(
            {
                k: v
                for k, v in req.get("set", {}).items()
                if k in ("route", "watch", "needs", "perks")
            }
        )
        if "free" in req and type(req["free"]) is int and 0 <= req["free"] <= 20:
            self.free = req["free"]
        self.search_stage = req.get("search")
        if "auto" in req:
            self.enabled = set(req["auto"].split())
            self.permission_warning = sorted(
                {"level", "sell", "position", "equip", "move", "roll"} - self.enabled
            )
        if "want" in req:
            self.wanted = req["want"].split()
        if "floor" in req:
            self.floor = req["floor"]
        self.jobs = deque(req.get("jobs") or [])
        self.expiry = clock() + min(15, req.get("ttl", 9))
        self.expect = req.get("stage")
        if req.get("retry"):
            self.fail.clear()
        self.stage_mode = req.get("prep")
        self.round_ttl = clock() + min(18, req.get("window", 9))
        self.note = req.get("title") or "按当前来牌调整"
        self.human_note = req.get("human_message") or req.get("title") or ""
        self.note_stage = req.get("stage") or self.stage
        self.note_until = clock() + min(15, req.get("ttl", 9))
        if req.get("panel_style") in ("A", "B", "C", "D"):
            self.panel_style = req["panel_style"]
        emit("directive", id=self.rid, goals=req)

    def finish(self, status, what):
        self.prime_pending()
        p = self.pending
        k = p["job"]["kind"]
        self.last_receipt = dict(
            ticket=p["id"],
            kind=k,
            status=status,
            why=what,
            version=p.get("strategy_version"),
        )
        self.strategy.settle(p, status, what)
        self.distribution.settled(p["base"], p["job"], status, what)
        if status == "sent" and (k == "anvil" or p["job"].get("anvil_choice")):
            self.anvil_lane.sent(p["base"], p["job"], clock())
        if k == "inspect" and p["job"].get("probe") and status == "sent":
            self.probe.opened(p["base"], p["job"]["probe"], clock())
        if k == "close" and p["job"].get("probe"):
            self.probe.active = None
        if status == "confirmed" and k == "level" and p["job"].get("bench_src"):
            self.deploy_next = (
                p["base"]["stage"],
                p["job"]["bench_src"],
                p["job"]["deploy"],
            )
        if p.get("origin") == "funding":
            self.sale_stage = p["base"]["stage"]
        if p.get("origin") == "shop_intent":
            self.intent.settle(p["job"], status, what)
        self.handoff.record(
            p["job"], p["base"], status, what, self.last.get("pts", clock())
        )
        if (
            k == "walk"
            and p["job"].get("draft")
            and status == "sent"
            and self.draft.stage == p["base"]["stage"]
        ):
            self.draft.issued(p["job"]["point"], int(clock() * 1000))
        if k == "loot" and status == "sent":
            if p["job"].get("park"):
                self.avatar.parked = True
                self.avatar.state = "空闲回到左下"
            else:
                self.avatar.issued(p["base"], p["job"]["point"], clock())
        if status == "confirmed" and p.get("origin") == "position":
            self.last_position = (
                p["base"]["stage"],
                p["job"],
                p["base"].get("threat_side"),
            )
        if (
            k == "move"
            and status == "confirmed"
            and p["job"].get("src") in CELLS
            and p["job"].get("dst") in BENCH
        ):
            self.recent_worn.pop(p["job"]["src"], None)
        if k == "move" and p["job"].get("promote") and status == "confirmed":
            self.promoting = (
                p["base"]["stage"],
                p["job"]["promote"],
                p["job"]["restore"],
            )
        if k == "move" and p["job"].get("continuation"):
            if status == "confirmed" or p["job"].get("recovery"):
                self.promoting = None
            elif self.promoting:
                self.promoting = (self.promoting[0], None, self.promoting[2])
        if status == "confirmed" and k == "equip" and what == "worn":
            self.recent_worn[p["job"]["pos"]] = (p["base"]["stage"], clock())
        if status == "confirmed" and k == "roll":
            self.failed_roll = None
            if p["base"].get("stage") and what == "new_shop":
                self.confirmed_rolls[p["base"]["stage"]] += 1
        if p["job"].get("free") and status != "confirmed":
            self.search_stage = None
        self.count[status] += 1
        self.note = (
            {
                "confirmed": "已核实",
                "unresolved": "待核",
                "failed": "停止该步",
                "sent": "已输入",
            }.get(status, status)
            + " "
            + p["label"]
        )
        emit(
            status,
            ticket=p["id"],
            kind=k,
            why=what,
            elapsed=round(clock() - p["start"], 3),
        )
        if status in ("failed", "unresolved"):
            if k == "roll":
                self.failed_roll = (
                    p["base"]["stage"],
                    tuple(p["base"].get("shop") or ()),
                    clock(),
                )
            else:
                self.fail.add(p["key"])
            self.note += " " + str(what)[:22]
            if k == "equip":
                # A failed level cancels its suffix. A successful level still
                # requires a visible free destination and the same named unit.
                self.jobs = after_gear_failure(
                    self.jobs, p["base"], p["job"].get("pos")
                )
                self.expect = p["base"]["stage"]
            elif k != "loot":
                self.jobs.clear()
        self.pending = None

    def reconcile_paid(self, s, ts, purchase=None):
        """Reserve paid copies only in the shopping budget. Never infer a holder or star."""
        if purchase or self.paid_counts:
            counts = {}
            for p in s["roster"].values():
                if p.get("stars") in (1, 2, 3):
                    name = p["name"]
                    counts[name] = counts.get(name, 0) + 3 ** (p["stars"] - 1)
            if purchase:
                name, before = purchase
                total = sum(
                    3 ** (p["stars"] - 1)
                    for p in before.values()
                    if p.get("name") == name and p.get("stars") in (1, 2, 3)
                )
                old, until = self.paid_counts.get(name, (0, 0))
                self.paid_counts[name] = (
                    max(total, old if ts < until else 0) + 1,
                    ts + 12,
                )
            reserved = {}
            for name, (goal, until) in list(self.paid_counts.items()):
                missing = goal - counts.get(name, 0)
                if ts >= until or missing <= 0:
                    del self.paid_counts[name]
                else:
                    reserved[name] = missing
            s["paid_reserve"] = reserved
        else:
            s.pop("paid_reserve", None)

    def reconcile_arrivals(self, s, ts):
        """A paid slot with no visible bar can settle on later frames without a new click."""
        for cell, (name, expiry, ticket) in list(self.arrivals.items()):
            if (
                ts > expiry
                or cell in s["roster"]
                or cell in s.get("anvil_slots", ())
                or cell in s.get("free_seats", ())
                or s.get("scout_rank") is not None
            ):
                del self.arrivals[cell]
                continue
            if (
                self.pending
                or overlay(s)
                or self.stable < 1
                or s.get("phase") != "prepare"
            ):
                continue
            delta = set(s["loc"]) - set(s["roster"])
            if (
                cell not in delta
                or not delta.issubset(self.arrivals)
                or set(s["roster"]) - set(s["loc"])
                or not s.get("geometry_verified")
            ):
                continue
            if (
                sum(p["name"] == name and p["stars"] == 1 for p in s["roster"].values())
                < 2
            ):
                s["roster"][cell] = dict(name=name, stars=1, gear=[])
                emit("late_arrival", ticket=ticket, name=name, cell=cell)
            del self.arrivals[cell]

    def reconcile(self, s, raw, f, ts):
        self.prime_pending()
        self.last_frame = f
        paid = None
        shop_receipt = False
        s["remover_charges"] = mr.charges(f, s.get("items") or [])
        cost = mr.refresh(f)
        s["roll_price"] = cost
        s["verified_free"] = bool(cost == 0 and self.free_ui == (s["stage"], 0))
        self.free_ui = (s["stage"], cost)
        if s["verified_free"]:
            s["free_rolls"] = 1
        elif cost == 2:
            s["free_rolls"] = 0
        self.draft_view = {}
        if "loot" in self.enabled and carousel(s.get("stage")):
            self.draft_view = self.draft.observe(
                f, dict(s, input_busy=bool(self.pending or self.jobs)), int(ts * 1000)
            )
        loc = raw.get("loc") or {}
        # Verified stationary dummies occupy a cell but do not consume unit cap.
        neutral = (set(s.get("dummy_cells") or ()) & set(CELLS)) - set(s["roster"])
        if neutral and s.get("own_board") and s.get("mode") == "normal":
            loc = {k: v for k, v in loc.items() if k not in neutral}
            s["blocked_cells"] = sorted(set(s.get("blocked_cells") or ()) | neutral)
        self.anvil_lane.observe(s, f, ts)
        if (
            s.get("phase") in ("prepare", "combat")
            and s.get("own_board")
            and not s.get("dragging")
        ):
            if ts - self.last_anvil_time >= 0.25:
                from .fifth_features import anvils

                found = set(anvils(f, loc))
                self.anvils = sorted(found & self.anvil_sample)
                self.anvil_sample = found
                self.last_anvil_time = ts
        else:
            self.anvil_sample = set()
            self.anvils = []
        s["anvil_slots"] = self.anvils.copy()
        if self.anvils and s.get("bench_clear_slots") is not None:
            s["bench_clear_slots"] = min(
                s["bench_clear_slots"], len(set(BENCH) - set(loc) - set(self.anvils))
            )
        for x, y in raw.get("off") or []:
            key = "b" + str(1 + round((x * 2048 / 852 - 439) / 129))
            if (
                key in BENCH
                and 300 <= y <= 326
                and abs(x * 2048 / 852 - GRID[key][0]) < 27
            ):
                loc.setdefault(key, (x, y))
        recover_tall_bench(s, loc, raw.get("off"), f, self.pending)
        s.update(loc=dict(loc), pts=ts, round=s["stage"], button=True)
        s["absent_bench"] = sorted((set(s["roster"]) & set(BENCH)) - set(loc))
        s["xp_banked"] = self.banked_stage == s["stage"]
        s["temporary_bought"] = self.temporary_stage == s["stage"]
        if (
            s.get("phase") in ("combat", "unknown")
            and s.get("stage")
            and s.get("own_board")
        ):
            s["free_seats"] = sorted(
                set(clear_seats(f))
                - set(s["roster"])
                - set(loc)
                - set(s.get("anvil_slots", ()))
            )
        if s["stage"] and s["stage"] != self.stage:
            self.adjustments = 0
            self.promoting = None
            self.stage = s["stage"]
            self.fail.clear()
            self.trade_count = 0
            self.bought_pair = False
            self.gear_key = None
            self.recent_worn.clear()
            self.failed_roll = None
            self.limit = 0
        if (
            self.stage_mode == s["stage"]
            and self.stage_mode
            and clock() < self.round_ttl
            and s.get("phase") == "unknown"
            and not s.get("choice")
            and not s.get("dragging")
        ):
            s.update(phase="prepare", seconds_left=round(self.round_ttl - clock(), 2))
        if s["phase"] == "prepare" and (s.get("seconds_left") or 0) > 0:
            self.limit = clock() + s["seconds_left"]
        elif (
            s["phase"] == "prepare"
            and s["seconds_left"] is None
            and self.last.get("stage") == s["stage"]
            and self.last.get("phase") == "prepare"
            and clock() < self.limit
        ):
            s["seconds_left"] = round(self.limit - clock(), 2)
        self.stable = (
            self.stable + 1
            if (s["stage"], sorted(loc))
            == (self.last.get("stage"), sorted(self.last.get("loc", {})))
            else 0
        )
        board = set(loc) & set(CELLS)
        self.steady_board = (
            self.steady_board + 1
            if s.get("stage") == self.last.get("stage")
            and board == set(self.last.get("loc", {})) & set(CELLS)
            else 0
        )
        s["board_complete"] = bool(
            self.steady_board >= 2
            and board
            and board == set(s["roster"]) & set(CELLS)
            and s.get("own_board")
            and s.get("geometry_verified")
            and not s.get("dragging")
            and not s.get("pending_merge")
            and s.get("phase") == "prepare"
        )
        self.last = s
        p = self.pending
        if p and not p["future"].done():
            self.busy_read += 1
        if p and p["future"].done():
            try:
                end = p["future"].result()
            except Exception as exc:
                self.finish("failed", str(exc))
            else:
                k = p["job"]["kind"]
                if k in ("walk", "choose", "close", "inspect", "anvil"):
                    self.finish("sent", "operator")
                elif k == "loot":
                    self.finish("sent", "walking")
                elif ts > end:
                    q = match_receipt(p["base"], s, p["job"], f)
                    # Exact slot disappearance plus exact cost on two frames already
                    # settles payment. The positional watcher owns any remaining uncertainty.
                    paid_seen = (
                        q
                        and q[0] == "paid_only"
                        and p["base"].get("normal_coordination")
                        and p["base"].get("geometry_verified")
                        and s.get("own_board")
                        and not overlay(s)
                        and s.get("health")
                        and p["base"].get("shop", [])[p["job"]["slot"] - 1]
                        == p["job"]["name"]
                        and s.get("geometry_verified")
                    )
                    strong = q and decisive(p["base"], s, p["job"], q[0], f)
                    if paid_seen and self.strategy.chain.independent(p):
                        from .receipt_lane import exact_payment

                        strong = exact_payment(p["base"], s, p["job"])
                    if (
                        q
                        and (q == p.get("check") or strong)
                        and (q[0] != "paid_only" or paid_seen or ts - end > 0.65)
                    ):
                        if q[0] != "paid_only":
                            shop_receipt = bool(strong and q[0] == "new_shop")
                            if k not in ("roll", "level"):
                                s["roster"] = q[1]
                            if k == "buy" and q[0] in ("new_seat", "arrival"):
                                seats = (set(q[1]) - set(p["base"]["roster"])) & set(
                                    BENCH
                                )
                                if len(seats) == 1:
                                    p["verified_seat"] = next(iter(seats))
                                follow = (
                                    None
                                    if p.get("origin") == "strategy"
                                    else mr.arrival_deploy(p["base"], p["job"], q[1])
                                )
                                if follow:
                                    self.deploy_next = follow
                                if p["job"].get("action") == "temporary":
                                    if len(seats) == 1:
                                        self.temp_arrival = (
                                            s["stage"],
                                            seats.pop(),
                                            p["job"]["name"],
                                            ts + 4,
                                        )
                            if q[0] == "worn":
                                self.evidence.worn(p["base"], s, p["job"]["pos"])
                        elif p["base"].get("phase") != "prepare" and "free_seats" in s:
                            consumed = set(p["base"].get("free_seats", ())) - set(
                                s["free_seats"]
                            )
                            if len(consumed) == 1 and consumed == p.get("lost_free"):
                                cell = next(iter(consumed))
                                self.arrivals[cell] = (
                                    p["job"]["name"],
                                    ts + 45,
                                    p["id"],
                                )
                        if q[0] == "paid_only" and s.get("normal_coordination"):
                            paid = p["job"]["name"], p["base"]["roster"]
                            self.merge_watch.arm(
                                p["base"], p["job"], ts, ticket=p["id"]
                            )
                        self.finish("confirmed", q[0])
                    elif clock() - end > (1.65 if k == "equip" else 1.15):
                        self.finish("unresolved", "落点或余额待核")
                    else:
                        p["check"] = q
                        p["lost_free"] = (
                            set(p["base"].get("free_seats", ())) - set(s["free_seats"])
                            if q and q[0] == "paid_only" and "free_seats" in s
                            else None
                        )
        if not self.pending and self.merge_watch.pending:
            merged = self.merge_watch.apply(s, f, ts)
            if merged:
                emit(
                    "late_merge" if "removed" in merged else "late_arrival",
                    stage=s["stage"],
                    **merged,
                )
        self.reconcile_arrivals(s, ts)
        self.reconcile_paid(s, ts, paid)
        if s.get("own_board") and not overlay(s):
            self.seen_unlocks.update(
                n
                for n in (s.get("shop") or [])
                if n in UNITS and UNITS[n].get("unlock")
            )
        s["confirmed_rolls"] = dict(self.confirmed_rolls)
        s["seen_unlocks"] = sorted(self.seen_unlocks)
        if s.get("drops_verified") and s.get("drops"):
            self.loot_time = ts
        if (
            ts - self.loot_time <= 4
            and not self.arrivals
            and not self.pending
            and s.get("phase") == "prepare"
        ):
            for k in set(loc) & set(BENCH) - set(s["roster"]):
                self.loot_slots.setdefault(k, ts)
        self.loot_slots = {
            k: t for k, t in self.loot_slots.items() if ts - t < 9 and k in loc
        }
        s["new_loot_seats"] = list(self.loot_slots)
        if self.probe.active and not self.pending:
            if "probe" in self.enabled:
                self.probe.observe(s, f, ts)
            else:
                self.probe.active = None
        s["roster_verified"] = bool(
            s.get("own_board")
            and set(s["roster"]) == set(loc)
            and self.stable >= 1
            and not s.get("dragging")
            and not s.get("pending_merge")
        )
        s["field_verified"] = bool(
            s["roster_verified"]
            or (
                s.get("own_board")
                and self.stable >= 2
                and not s.get("dragging")
                and (set(s["roster"]) & set(CELLS)) == (set(loc) & set(CELLS))
                and set(s["roster"]) <= set(loc)
            )
        )
        s["threat_side"] = self.enemy.observe(s, f, ts)
        self.evidence.update(s, f, ts, shop_receipt=shop_receipt)
        scan_time = s.get("pickup_ms")
        self.walk_job = (
            self.avatar.observe(s, scan_time / 1000 if scan_time is not None else ts)
            if "loot" in self.enabled
            else None
        )
        s["step_ms"] = 650
        if self.background:
            self.background.poll(self, s)
        self.prepare_strategy(s)

    def prepare_strategy(self, s):
        self.strategy.bind(s)

    def candidates(self, s, view):
        allowed = self.enabled
        market = self.market_decision
        managed = (s.get("active_strategy") or {}).get("shop") is not None
        shared = "market_frame" in view and bool(s.get("normal_coordination"))
        trade = market.get("job") if shared else None
        phase = s.get("phase")
        ops = s.get("ops") or {}
        self.position = view.get("position") or {}
        self.gear_jobs = view.get("allocations") or []
        if (
            self.draft_view.get("decision") == "move"
            and not self.pending
            and not self.jobs
            and "loot" in allowed
            and self.draft.stage == s.get("stage")
        ):
            yield (
                dict(
                    kind="walk",
                    point=self.draft_view["move"],
                    draft=True,
                    stage=s["stage"],
                    reason=self.draft_view["reason"],
                ),
                "carousel",
            )
            return
        if (
            "equip" in allowed
            and not self.pending
            and not self.jobs
            and not self.probe.active
            and not self.distribution.pending
            and not self.promoting
            and not self.arrivals
        ):
            candidate = self.anvil_lane.offer(s)
            if candidate:
                yield candidate, "anvil"
                # Only a visible choice owns the pointer. An unopened anvil
                # competes with this frame's trades and confirmed transfers.
                if not candidate.get("open_anvil"):
                    return
        if (
            self.anvil_lane.pending
            and not self.jobs
            and (self.anvil_lane.last or clock() - self.anvil_lane.started < 1.3)
        ):
            return
        if self.probe.active:
            if (
                self.probe.close_ready
                and not self.pending
                and "probe" in allowed
                and not s.get("paused")
                and not s.get("stop_requested")
                and not s.get("user_takeover")
                and s.get("focused") is not False
                and not s.get("choice")
                and not s.get("menu")
            ):
                xy = clear_destination(s, (1480, 690))
                if xy:
                    yield (
                        dict(kind="close", point=xy, probe=self.probe.active[1]),
                        "probe",
                    )
            return
        if (
            self.deploy_next
            and not self.pending
            and phase == "prepare"
            and s.get("opening_verified")
            and "move" in allowed
            and not self.jobs
            and not overlay(s)
        ):
            scene, src, name = self.deploy_next
            if (
                scene == s["stage"]
                and src in s["loc"]
                and s["roster"].get(src, {}).get("name") == name
                and not s.get("off")
                and self.stable >= 1
            ):
                preferred = (
                    ("r4c1", "r4c7", "r4c3", "r4c5")
                    if UNITS[name]["stats"]["range"] >= 3
                    else ("r1c4", "r1c3", "r1c5", "r2c4")
                )
                for dst in preferred:
                    j = dict(
                        kind="move", name=name, src=src, dst=dst, continuation=True
                    )
                    if valid(j, s):
                        yield j, "formation"
                        return
        if (
            self.deploy_next
            and not self.pending
            and phase == "prepare"
            and s.get("roster_verified")
        ):
            stage, src, name = self.deploy_next
            if (
                stage == s["stage"]
                and "move" in allowed
                and not self.jobs
                and not view.get("hold")
                and s["roster"].get(src, {}).get("name") == name
                and len(set(s["loc"]) & set(CELLS)) < s["level"]
            ):
                from .positioning import propose

                move = propose(s, dict(target={"next": dict(src=src)}))
                if move.get("src") == src and valid(move, s):
                    yield dict(move, continuation=True), "formation"
                    return
            self.deploy_next = None
        if (
            not self.pending
            and "equip" in allowed
            and not overlay(s)
            and not view.get("hold")
        ):
            follow = self.distribution.offer(s)
            if follow and valid(follow, s):
                yield follow, "redistribute"
                return
        if (
            self.temp_arrival
            and not self.pending
            and not self.jobs
            and not self.promoting
        ):
            stage, seat, name, expires = self.temp_arrival
            if (
                stage != s.get("stage")
                or s["pts"] > expires
                or s["roster"].get(seat, {}).get("name") != name
            ):
                self.temp_arrival = None
            elif (
                s.get("roster_verified")
                and phase == "prepare"
                and not overlay(s)
                and not view.get("hold")
                and self.stable >= 1
                and not s.get("conflicts")
                and (s.get("seconds_left") or 0) > 5
                and "position" in allowed
                and "move" in allowed
            ):
                from .positioning import deployment

                proposal = deployment(s, seat)
                if proposal and valid(proposal, s):
                    yield proposal, "position"
                    return
                self.temp_arrival = None
        if self.jobs and self.expect is None and s.get("stage"):
            self.expect = s["stage"]
        if self.jobs and (
            clock() > self.expiry or (self.expect and self.expect != s["stage"])
        ):
            self.jobs.clear()
        if (
            self.promoting
            and not self.pending
            and phase == "prepare"
            and (s.get("roster_verified") or s.get("board_complete"))
        ):
            stage, job, restore = self.promoting
            if stage == s["stage"]:
                if (
                    job
                    and valid(job, s)
                    and job["src"] not in (s.get("uncertain") or ())
                ):
                    yield dict(job, continuation=True), "formation"
                elif valid(restore, s):
                    yield dict(restore, continuation=True, recovery=True), "formation"
                else:
                    self.promoting = None
                if self.promoting:
                    return
        if (
            self.walk_job
            and not self.walk_job.get("park")
            and "loot" in allowed
            and self.jobs
            and not self.promoting
            and not self.pending
            and clock() - self.avatar.since > 1.2
            and self.jobs[0].split()[:1] in (["f"], ["d"])
        ):
            yield self.walk_job, "avatar"
        if self.jobs and not self.pending:
            while self.jobs:
                raw = self.jobs[0]
                if self._gear_binding and raw is self._gear_binding[0]:
                    _, pos, uid = self._gear_binding
                    actor = (self.frame_state.get("roster") or {}).get(pos) or {}
                    if uid is None or uid != actor.get("unit_id") or not actor.get("confirmed",True):
                        self._gear_binding = None
                        self.jobs.popleft()
                        self.note = "交接目标变化，取消旧装备指令"
                        continue
                j = compile_order(raw, s)
                if (
                    j
                    and self.strategy.plan
                    and (
                        veto := authorize(
                            self.strategy, s, market, j, "directive", allowed
                        )
                    )
                ):
                    self.strategy.blocked.append(["directive", j["kind"], veto])
                    self.jobs.clear()
                    self.note = veto
                    break
                if shared and j and j["kind"] == "roll":
                    if not market.get("current"):
                        # No speculative refresh while the market result belongs to an earlier shop.
                        if self.walk_job and "loot" in allowed:
                            yield self.walk_job, "avatar"
                        return
                    if market.get("protected") or (trade and trade["kind"] == "buy"):
                        # A buy invalidates the original D and any dependent suffix.
                        self.jobs.clear()
                        self.note = "刷新改为先处理当前商店"
                        if trade and trade["kind"] == "buy":
                            yield trade, "market_first"
                            return
                        break
                    j = dict(j, planned=True)
                if j and valid(j, s):
                    self.blocked_since = None
                    yield j, "directive"
                    return
                if (
                    j
                    and j["kind"] in ("move", "equip", "sell")
                    and phase == "prepare"
                    and not s.get("dragging")
                    and self.stable >= 1
                ):
                    if (j.get("src") or j.get("pos")) not in s["roster"]:
                        self.jobs.popleft()
                        continue
                if j is None:
                    self.jobs.popleft()
                    continue
                # Keep dependent steps in order, but an unavailable field
                # instruction must not suppress a separate market or loot lane.
                if (
                    phase in ("combat", "unknown")
                    and j["kind"] == "move"
                    and ops.get("buy")
                ):
                    # Bypass only pure repositioning. Do not reorder across
                    # refreshes, sales, promotions, gear or other purchases.
                    for index, cmd in enumerate(self.jobs):
                        parts = cmd.split()
                        if (
                            len(parts) >= 3
                            and parts[0] == "m"
                            and parts[1] in CELLS
                            and parts[2] in CELLS
                        ):
                            continue
                        if index and len(parts) == 2 and parts[0] == "b":
                            buy = compile_order(cmd, s)
                            if (
                                buy
                                and valid(buy, s)
                                and not any(
                                    r["name"] == buy["name"] and r["stars"] == 1
                                    for r in s["roster"].values()
                                )
                            ):
                                yield dict(buy, queue_index=index), "directive_later"
                        break
                break
        if not allowed or overlay(s, movement=True):
            self.intent.cancel()
            return
        if (
            not managed
            and not self.pending
            and self.intent.remaining
            and "buy" in allowed
        ):
            if overlay(s) or self.arrivals:
                self.intent.cancel()
            else:
                batch = self.intent.offer(s, clock(), self.floor)
                if batch and valid(batch, s) and not view.get("hold"):
                    yield batch, "shop_intent"
                    return
        if self.walk_job and "loot" in allowed and not self.promoting:
            yield self.walk_job, "avatar"
        if (
            not self.pending
            and not self.jobs
            and not overlay(s)
            and self.stable >= 2
            and not self.arrivals
        ):
            early = None if managed else mr.next_opening(s, allowed)
            if early:
                yield early, "opening"
        if overlay(s) or view.get("hold"):
            return
        if (
            trade
            and not self.pending
            and not self.promoting
            and not self.distribution.pending
            and not self.jobs
            and (trade["kind"] == "buy" or self.trade_count < 24 or managed)
        ):
            yield trade, "market_first" if trade["kind"] == "buy" else "policy"
        if self.jobs and phase == "prepare":
            # Drop a blocked batch together, never advance to a dependent suffix.
            if self.pending or self.stable < 1 or not s.get("normal_coordination"):
                return
            if self.blocked_since is None:
                self.blocked_since = clock()
            if clock() - self.blocked_since < 0.4:
                return
            self.note = "批次首步条件已变化，按当前局面重排"
            self.jobs.clear()
            self.blocked_since = None
        prepare = phase == "prepare"
        if prepare and (s.get("seconds_left") or 0) <= 1.4:
            return
        q = view.get("queue", [])
        independent = None if managed else view.get("independent_market")
        if (
            independent
            and not independent.get("preview")
            and s.get("roster_verified")
            and not self.arrivals
            and not self.promoting
            and not s.get("locked")
            and not any(
                not row.get("preview")
                and row["kind"] in ("sell", "roll", "level", "buy")
                for row in q
            )
        ):
            if independent["kind"] == "buy":
                if (
                    not purchase_issue(s, independent)
                    and (s.get("bench_clear_slots") or 0) > 0
                ):
                    q = [*q, dict(independent, follow_purchase=True)]
            elif independent["kind"] in ("level", "roll") and s.get("macro_control"):
                q = [*q, independent]

        def failed_buy(n, slot):
            return (s.get("stage"), "buy", slot, None, None, None, n) in self.fail

        if (
            "level" in allowed
            and prepare
            and self.trade_count < 8
            and self.stable >= 2
            and not self.arrivals
            and not self.promoting
            and not any(
                not row.get("preview")
                and (
                    row.get("kind") == "level"
                    or row.get("kind") == "buy"
                    and "buy" in allowed
                    and not failed_buy(row.get("name"), row.get("slot"))
                    and row.get("action") != "temporary"
                )
                for row in q
            )
            and not any(
                n in s["shop"]
                and wants_copy(s, n)
                and not failed_buy(n, s["shop"].index(n) + 1)
                for n in self.wanted
            )
        ):
            checkpoint = checkpoint_level(s, self.floor)
            if checkpoint:
                yield checkpoint, "checkpoint"
        if "want" in allowed and not shared and s.get("gold") is not None:
            for n in self.wanted:
                if (
                    n in s["shop"]
                    and n in UNITS
                    and s["gold"] - UNITS[n]["cost"] >= self.floor
                    and wants_copy(s, n)
                ):
                    yield dict(kind="buy", name=n, slot=s["shop"].index(n) + 1), "watch"
        if (
            s.get("normal_coordination")
            and (prepare or phase == "combat")
            and not self.arrivals
            and not self.promoting
            and not self.distribution.pending
            and not self.jobs
            and (self.stable >= 2 if prepare else ops.get("buy"))
            and all(
                p.get("name") in UNITS and p.get("stars") in (1, 2, 3)
                for p in s["roster"].values()
            )
        ):
            if "sell" in allowed and not self.pending:
                keep = {
                    self.position.get("src"),
                    (self.position.get("promote") or {}).get("src"),
                }
                keep.update(row.get("src") for row in q if row.get("kind") == "move")
                keep.update(
                    step.get("pos") for o in self.gear_jobs for step in o["steps"]
                )
                extra = mr.release(s, self.wanted, keep) or surplus_sale(
                    s, self.wanted, keep
                )
                if extra:
                    yield extra, "interest"
            if (
                not shared
                and (
                    self.trade_count < 14
                    or s.get("verified_free")
                    or self.trade_count < 24
                    and (s.get("health") or 100) <= 30
                    and self.wanted
                )
                and (s.get("macro_control") or s.get("guide_keep") or self.wanted)
            ):
                table = purchase_table(s, self.wanted)
                job = trade_plan(s, table, self.floor, allowed)
                if job and not (
                    job["kind"] == "roll"
                    and (
                        self.free
                        or any(
                            not r.get("preview") and r["kind"] in ("level", "buy")
                            for r in q
                        )
                    )
                ):
                    yield job, "policy"
        sale = view.get("sale")
        if (
            not sale
            and prepare
            and "sell" in allowed
            and self.stable >= 2
            and self.sale_stage != s["stage"]
            and not self.arrivals
            and not self.promoting
            and not self.distribution.pending
            and not self.pending
        ):
            keep = {
                self.position.get("src"),
                (self.position.get("promote") or {}).get("src"),
            }
            keep.update(row.get("src") for row in q if row.get("kind") == "move")
            keep.update(step.get("pos") for o in self.gear_jobs for step in o["steps"])
            extra = funding_sale(s, self.wanted, self.floor, keep)
            if extra:
                yield extra, "funding"
        if (
            "sell" in allowed
            and sale
            and sale["name"] not in self.wanted
            and (prepare and s.get("roster_verified") or ops.get("sell"))
        ):
            yield sale, "bench"
        if not prepare:
            if (
                not managed
                and "buy" in allowed
                and ops.get("buy")
                and self.trade_count < 8
            ):
                for row in view.get("combat_shop", []):
                    if row.get("optional_pair") and (
                        self.bought_pair or len(s.get("free_seats", ())) < 3
                    ):
                        continue
                    if s["gold"] - row["cost"] >= self.floor:
                        yield dict(row, kind="buy"), "combat_market"
            if "equip" in allowed and ops.get("equip"):
                for o in self.gear_jobs:
                    if o.get("rotation"):
                        continue
                    if len(o["steps"]) == 1 and o["score"] >= 52:
                        yield o["steps"][0], "combat_gear"
                    elif (
                        not self.jobs
                        and len(o["steps"]) == 2
                        and (
                            o["score"] >= 65
                            or o["score"] >= 54
                            and (s.get("augment_rules") or {}).get("needs_clear")
                            and o["steps"][0]["pos"] in ops.get("holders", ())
                        )
                    ):
                        first, second = o["steps"]
                        pair = dict(first, follow_gear=second)
                        if battle_recipe(pair, s):
                            yield pair, "combat_recipe"
            return
        if (
            not managed
            and "last_fight" in allowed
            and "want" in allowed
            and self.free == 0
            and self.trade_count < 14
            and pressure_search(s, self.wanted, self.floor)
        ):
            yield dict(kind="roll", planned=True), "pressure_search"
        if (
            not managed
            and "buy" in allowed
            and self.trade_count < 8
            and 1 <= self.handoff.chain < (4 if s.get("roster_verified") else 2)
            and self.handoff.same_shop(s, s.get("pts", clock()))
            and s.get("geometry_verified")
            and ops.get("buy")
            and s["seconds_left"] > 4.5
            and (s.get("bench_clear_slots") or 0) >= 2
            and not self.arrivals
            and not (
                s.get("roster_verified")
                and any(j.get("kind") == "buy" and not j.get("preview") for j in q)
            )
        ):
            # An independent fresh market result can precede a low-urgency
            # move. Never turn a preview or a paid-only receipt into a command.
            for job in view.get("current_buys", ()):
                if (
                    not job.get("merge")
                    and not job.get("preview")
                    and (s.get("roster_verified") or spare_bench(s, job))
                    and job["name"] in UNITS
                    and job["cost"] == UNITS[job["name"]]["cost"]
                    and not purchase_issue(s, job)
                    and s["gold"] - job["cost"] >= self.floor
                ):
                    yield dict(job, follow_purchase=True), "fresh_market"
                    break
        for j in q:
            k = j["kind"]
            if managed and k in ("roll", "buy"):
                continue
            if k not in allowed or j.get("preview") or k in (s.get("blocked") or []):
                continue
            if (
                k == "buy"
                and (
                    self.trade_count < 8
                    or (
                        self.trade_count < 16
                        and j.get("merge")
                        and s.get("normal_coordination")
                        and s.get("mode") == "normal"
                        and (s.get("ops") or {}).get("buy")
                        and purchase_table(s, self.wanted)
                        .get(j["name"], {})
                        .get("priority")
                        == 120
                    )
                )
                and s.get("roster_verified")
                and s["gold"] - j["cost"] >= self.floor
            ):
                yield j, "market"
            if (
                k == "move"
                and (
                    s.get("roster_verified")
                    or (
                        s.get("field_verified")
                        and self.stable >= 2
                        and (s["roster"].get(j["src"]) or {}).get("name")
                        == j.get("name")
                        and (s["roster"].get(j["src"]) or {}).get("confirmed", True)
                        and not s.get("conflicts")
                        and j["src"] not in s.get("anvil_slots", ())
                        and j["src"] not in (s.get("uncertain") or ())
                    )
                )
                and j["src"] in BENCH
                and j["dst"] in CELLS
            ):
                yield j, "formation"
            if (
                k in ("level", "roll")
                and s.get("macro_control")
                and s.get("roster_verified")
                and (
                    self.trade_count < 8
                    or (
                        k == "roll"
                        and self.trade_count < 14
                        and s.get("normal_coordination")
                        and s.get("mode") == "normal"
                        and 0 < (s.get("health") or 0) <= 25
                        and j.get("urgent_market")
                        and s["macro_control"].get("paid")
                        and self.stable >= 2
                        and s.get("seconds_left", 0) > 4
                        and not self.arrivals
                        and not self.jobs
                        and not s.get("locked")
                        and not s.get("pending_changes")
                        and not s.get("pending_merge")
                        and s["gold"] >= self.floor + 7
                    )
                )
            ):
                if (
                    k == "level"
                    and not (j.get("bank_xp") and self.banked_stage == s["stage"])
                    and s.get("xp_needed")
                    and s.get("xp") is not None
                    and j["xp_clicks"] <= max(1, (s["seconds_left"] - 1) * 5)
                    and s["gold"] - j["cost"] >= self.floor
                ):
                    yield j, "economy"
                elif (
                    k == "roll"
                    and s["gold"] - 2 >= self.floor
                    and not any(
                        n in s["shop"] and wants_copy(s, n) for n in self.wanted
                    )
                ):
                    yield dict(j, planned=True), "economy"
        if (
            not managed
            and "roll" in allowed
            and self.free > 0
            and self.search_stage == s["stage"]
            and s["level"] >= 8
            and s["seconds_left"] > 3
            and s["gold"] >= 5
            and len((set(s["loc"]) | set(s.get("anvil_slots", ()))) & set(BENCH)) < 8
            and not any(n in s["shop"] and wants_copy(s, n) for n in self.wanted)
            and s["shop"] != ["-"] * 5
            and all(n in UNITS or n == "-" for n in s["shop"])
        ):
            yield dict(kind="roll", free=True), "free_search"
        if (
            "equip" in allowed
            and (s.get("field_verified") or s.get("board_complete"))
            and self.gear_jobs
            and "equip" not in (s.get("blocked") or [])
            and (self.stable >= 2 or s.get("board_complete"))
            and s["seconds_left"] > 2.8
        ):
            for o in self.gear_jobs:
                field_only = s.get("board_complete") and all(
                    step["pos"] in CELLS for step in o["steps"]
                )
                stable = (
                    max(self.stable, self.steady_board) if field_only else self.stable
                )
                if stable < 2:
                    continue
                if not s.get("field_verified") and any(
                    step["pos"] not in CELLS
                    or step["pos"] in (s.get("uncertain") or ())
                    or not s["roster"].get(step["pos"], {}).get("confirmed", True)
                    for step in o["steps"]
                ):
                    continue
                if o.get("rotation"):
                    if (
                        self.distribution.used_stage != s.get("stage")
                        and not self.pending
                        and not self.jobs
                        and (not self.arrivals or field_only)
                        and not self.promoting
                    ):
                        start = rotation_start(s, o, stable)
                        if start:
                            yield start, "redistribute"
                    continue
                if any(
                    step["pos"] in (s.get("conflicts") or ()) for step in o["steps"]
                ):
                    continue
                if o["score"] < 52:
                    continue
                if len(o["steps"]) == 1:
                    yield o["steps"][0], "gear"
                elif len(o["steps"]) == 2 and s["seconds_left"] > 4:
                    yield dict(o["steps"][0], follow_gear=o["steps"][1]), "gear"

        # Unrelated bench changes cannot substitute for evidence at either endpoint.
        if (
            self.position.get("promote")
            and not s.get("roster_verified")
            and s.get("board_complete")
            and self.stable >= 2
            and self.last_frame is not None
        ):
            outgoing = self.position
            inc = outgoing["promote"]
            if (
                outgoing["dst"] in clear_seats(self.last_frame)
                and inc["src"] in s["loc"]
                and s["roster"].get(inc["src"], {}).get("name") == inc["name"]
                and inc["src"] not in self.arrivals
                and inc["src"] not in (s.get("uncertain") or ())
                and not s.get("conflicts")
                and "position" in allowed
                and self.adjustments < 3
                and s["seconds_left"] >= 5
            ):
                yield outgoing, "position"
        if (
            self.position
            and "position" in allowed
            and s.get("roster_verified")
            and self.stable >= 2
            and self.adjustments < 3
        ):
            time_needed = 4 if self.position.get("promote") else 2.2
            if self.last_position:
                stage, old, side = self.last_position
                if (
                    stage == s["stage"]
                    and side == s.get("threat_side")
                    and self.position.get("name") == old.get("name")
                    and self.position.get("src") == old.get("dst")
                    and self.position.get("dst") == old.get("src")
                    and self.position.get("gain", 0) < 8
                ):
                    return
            if s["seconds_left"] >= time_needed:
                yield self.position, "position"

    def select(self, s, view):
        offers = []
        self.prepare_strategy(s)
        self.strategy.blocked = []
        if s.get("active_strategy") and "market_frame" not in view:
            view = dict(view, market_frame=None)
        shared = "market_frame" in view and s.get("normal_coordination")
        self.market_decision = (
            self.strategy.chain.trade(s, view, self.enabled)
            or resolve_market(
                s,
                view,
                self.wanted,
                (s.get("active_strategy") or {}).get("floor", self.floor),
                self.enabled,
            )
            if shared
            and all(
                p.get("name") in UNITS and p.get("stars") in (1, 2, 3)
                for p in (s.get("roster") or {}).values()
            )
            else {}
        )
        market = self.market_decision
        seen_trades = set()
        for j, origin in self._offers(s, view):
            veto = authorize(self.strategy, s, market, j, origin, self.enabled)
            if veto:
                self.strategy.blocked.append([origin, j["kind"], veto])
                continue
            if shared and j["kind"] in ("buy", "roll"):
                if not market.get("usable"):
                    continue
                if j["kind"] == "buy" and origin not in (
                    "directive",
                    "directive_later",
                ):
                    if j.get("name") in (s.get("paid_reserve") or {}):
                        continue
                    if j.get("slot") in market["protected"] and origin not in (
                        "shop_intent",
                        "strategy",
                        "market_first",
                    ):
                        continue
            if shared and j["kind"] == "roll":
                if market.get("protected") or any(
                    n not in UNITS and n != "-" for n in s["shop"]
                ):
                    continue
                if market.get("job") and market["job"]["kind"] == "buy":
                    continue
                if (
                    origin
                    not in (
                        "directive",
                        "directive_later",
                        "pressure_search",
                        "strategy",
                        "free_search",
                    )
                    and market.get("job") is None
                    and market.get("block")
                ):
                    continue
                if not s.get("verified_free") and s["gold"] - 2 < max(
                    (s.get("active_strategy") or {}).get("floor", self.floor),
                    s.get("reserve") or 0,
                    (s.get("macro_control") or s.get("market_limits") or {}).get(
                        "invest_floor"
                    )
                    or 0,
                ):
                    continue
                j = dict(j, planned=True)
            if (
                j["kind"] == "buy"
                and j.get("name") in (s.get("paid_reserve") or {})
                and origin not in ("directive", "directive_later")
                and not wants_copy(s, j["name"])
            ):
                continue
            if (
                j["kind"] == "buy"
                and origin
                not in ("directive", "directive_later", "market_first", "strategy")
                and (s.get("macro_control") or {}).get("stop_chase")
                and not wants_copy(s, j["name"])
            ):
                continue
            if (
                j["kind"] == "buy"
                and origin
                not in ("directive", "directive_later", "market_first", "strategy")
                and s.get("guide_units")
                and (s.get("level") or 0) >= 8
            ):
                table = purchase_table(s, self.wanted)
                if (
                    j["name"] in table
                    and not table[j["name"]]["priority"]
                    and not j.get("merge")
                    and not (
                        j.get("action") == "temporary"
                        and len(set(s["loc"]) & set(CELLS)) < s["level"]
                    )
                ):
                    continue
            if j.get("action") == "temporary":
                if self.temporary_stage == s.get("stage"):
                    continue
                if (
                    s.get("normal_coordination")
                    and s.get("guide_units")
                    and not j.get("merge")
                    and j.get("name") not in s["guide_units"]
                ):
                    from .positioning import preview_purchase

                    if self.adjustments >= 3 or not preview_purchase(
                        s, j, self.enabled
                    ):
                        continue
            if (
                j["kind"] == "roll"
                and not shared
                and origin not in ("directive", "directive_later")
                and not j.get("free")
                and not s.get("verified_free")
                and s.get("gold") is not None
            ):
                if s["gold"] - 2 < max(
                    self.floor, (s.get("macro_control") or {}).get("invest_floor") or 0
                ):
                    continue
            if j["kind"] == "roll" and s.get("verified_free") and not j.get("free"):
                j = dict(j, free=True, cost=0, screen_free=True)
            if not valid(j, s):
                continue
            k = j["kind"]
            if (
                k == "roll"
                and origin not in ("directive", "directive_later")
                and self.failed_roll
            ):
                stage, old, stamp = self.failed_roll
                if stage == s["stage"] and (
                    tuple(s["shop"]) == old or clock() - stamp < 0.20
                ):
                    continue
            if (
                k == "equip"
                and j["item"] not in ("装备拆卸器", "金制装备拆卸器")
                and len(s["roster"][j["pos"]].get("gear") or []) >= 3
                and not completes_third(j, s["roster"][j["pos"]].get("gear") or [])
            ):
                continue
            if (
                k == "equip"
                and origin not in ("directive", "directive_later")
                and j.get("item") == "装备拆卸器"
                and j["pos"] in self.recent_worn
            ):
                continue
            if (
                k == "equip"
                and origin == "redistribute"
                and j.get("redistribute")
                and j["pos"] in self.recent_worn
            ):
                continue
            key = (
                s["stage"],
                k,
                j.get("slot"),
                j.get("src"),
                j.get("pos"),
                j.get("item"),
                j.get("name"),
            )
            if (
                k == "roll"
                and not shared
                and origin not in ("directive", "directive_later")
                and (s.get("guide_units") or s.get("lineup_focus"))
            ):
                table = purchase_table(s, self.wanted)
                if any(
                    n in table
                    and table[n]["priority"] >= 80
                    and table[n]["cost"] <= s["gold"]
                    for n in s["shop"]
                ):
                    continue
            if (
                k == "sell"
                and origin not in ("directive", "directive_later")
                and not j.get("release")
                and j.get("name") in (s.get("guide_keep") or ())
            ):
                continue
            if (
                k == "equip"
                and origin != "directive"
                and any(x[:6] == key[:6] for x in self.fail)
            ):
                continue
            if (
                k == "buy"
                and origin not in ("directive", "directive_later", "watch", "strategy")
                and j.get("action") != "temporary"
                and (s.get("guide_keep") or s.get("lineup_focus"))
                and high_route(s)
                and s.get("normal_coordination")
                and j["name"] in UNITS
            ):
                n = j["name"]
                if (
                    UNITS[n]["cost"] <= 2
                    and not j.get("merge")
                    and any(p["name"] == n for p in s["roster"].values())
                    and not (purchase_table(s, self.wanted)[n]["priority"])
                ):
                    continue
            if key in self.fail and origin != "directive":
                continue
            if shared and k in ("buy", "roll"):
                if key in seen_trades:
                    continue
                seen_trades.add(key)
            offers.append((j, key, origin))
            if origin in ("directive", "directive_later", "strategy") or j.get(
                "continuation"
            ):
                break
        if (
            not offers
            and not self.pending
            and not self.jobs
            and not self.promoting
            and "probe" in self.enabled
            and not self.arrivals
            and not self.distribution.pending
            and not view.get("hold")
            and not overlay(s)
            and s.get("mode") == "normal"
        ):
            inspect = self.probe.propose(s, self.last_frame, self.stable)
            if inspect and valid(inspect, s):
                offers.append(
                    (inspect, (s["stage"], "probe", inspect["probe"]), "probe")
                )
        return self.handoff.pick(offers, s, s["pts"]), len(offers)

    def _offers(self, s, view):
        if (
            self.strategy.state == "active"
            and not self.pending
            and not self.promoting
            and not self.distribution.pending
            and not self.probe.active
            and not self.anvil_lane.pending
            and not self.jobs
            and not overlay(s)
            and not view.get("hold")
            and not view.get("error")
            and (s.get("phase") in ("prepare", "combat") and s.get("geometry_verified"))
        ):
            yield from self.strategy.propose(s, self.market_decision, compile_order)
        yield from self.candidates(s, view)

    def submit(self, s, view):
        self.prime_pending()
        self.prepare_strategy(s)
        self.frame_state = self.ledger.observe(s, view, self)
        if self.strategy.awaiting and not self.frame_state.get("discarded"):
            self.strategy.late_arrival(self.ledger.snapshot()["events"], self.frame_state)
        reuse_after_walk = (
            self.frame_state.get("discarded")
            and self.frame_state.get("pts") == s["pts"]
            and self.last_receipt
            and self.last_receipt["ticket"] == self.serial
            and self.last_receipt["kind"] == "loot"
            and self.last_receipt["status"] == "sent"
            and self.avatar.motion
            and not self.pending
        )
        if getattr(self, "input_suspended", False):
            self.hint = None
            return
        if self.frame_state.get("discarded") and not reuse_after_walk:
            return
        if s.get("normal_coordination") and any(
            k in view for k in ("revision", "fast", "hold", "error")
        ):
            # During a suspended frame do not fall back to the legacy watch/D planner.
            view.setdefault("market_frame", None)
        route = s.get("route_id") if s.get("guide_units") else None
        if route and self.route_key != route:
            self.wanted = [n for n in self.wanted if n in s["guide_keep"]]
            self.control = None
            self.intent.cancel()
        self.route_key = route
        if not carousel(s.get("stage")) and "loot" in self.enabled:
            plan = dict(s.get("plan") or {})
            if s.get("item_goals"):
                plan["gear"] = s["item_goals"]
            self.draft.prime(dict(s, plan=plan), view)
        if s.get("macro_control") and s.get("phase") == "prepare":
            self.control = (
                s["stage"],
                s.get("level"),
                s.get("route_id"),
                s["macro_control"].copy(),
            )
        elif (
            not s.get("active_strategy")
            and self.control
            and self.control[:3] == (s.get("stage"), s.get("level"), s.get("route_id"))
            and s.get("phase") == "combat"
            and not s.get("macro_control")
        ):
            s["macro_control"] = self.control[3]
        self.planning_busy = bool(
            view.get("hold")
            or view.get("pending")
            or view.get("errors")
            or view.get("error")
            or any(
                not r.get("preview")
                and not (
                    r.get("kind") == "move"
                    and r.get("src") in CELLS
                    and r.get("dst") in CELLS
                )
                for r in view.get("queue") or ()
            )
        )
        ident, eligible = self.select(s, view)
        self.hint = ident[0] if ident else None
        self.strategy.preview = (
            self.market_decision.get("job") if self.pending else self.hint
        )
        if self.strategy.state == "active":
            self.strategy.note = self.market_decision.get("block") or ""
        if (
            ident is None
            or self.pending
            or (D / "pause.flag").exists()
            or clock() - s["pts"] > 0.36
        ):
            return
        j, key, origin = ident
        k = j["kind"]
        if reuse_after_walk and k != "buy":
            return
        if origin != "shop_intent" and k not in ("walk", "loot"):
            self.intent.cancel()
        if j.get("free") and not j.get("screen_free"):
            self.free = max(0, self.free - 1)
        if origin == "position":
            self.adjustments += 1
        if origin == "formation":
            self.deploy_next = None
        if j.get("bank_xp"):
            self.banked_stage = s["stage"]
        if origin == "directive":
            self.jobs.popleft()
        if origin == "directive_later":
            del self.jobs[j["queue_index"]]
        if j.get("follow_gear"):
            nxt = j["follow_gear"]
            self.jobs.appendleft(
                (
                    "e " + nxt["item"] + " " + nxt["pos"] + " " + nxt.get("result", "")
                ).strip()
            )
            holder = self.frame_state["roster"].get(nxt["pos"]) or {}
            self._gear_binding = (self.jobs[0], nxt["pos"], nxt.get("unit_id",holder.get("unit_id")))
            self.expect = s["stage"]
            self.expiry = clock() + 3.5
        if k == "loot":
            self.last_loot = clock()
        if k in ("buy", "roll", "level"):
            self.trade_count += 1
        if j.get("action") == "temporary":
            self.temporary_stage = s["stage"]
        if j.get("optional_pair"):
            self.bought_pair = True
        self.serial += 1
        label = (
            dict(
                buy="买入",
                move="换位",
                sell="出售",
                equip="装备",
                walk="走位",
                loot="拾取",
                roll="刷新",
                level="预购经验" if j.get("bank_xp") else "升级",
                choose="选择",
                anvil="开启锻造器",
                close="关闭",
                inspect="核对",
            )[k]
            + " "
            + str(j.get("item") or j.get("name") or j.get("pos") or "")
        )
        p = dict(
            id=self.serial,
            origin=origin,
            job=deepcopy(j),
            base=deepcopy(s),
            key=key,
            start=clock(),
            label=label,
        )
        if k in ("buy", "sell") and (
            s.get("phase") != "prepare" or j.get("follow_purchase")
        ):
            p["base"]["_target"] = current_target(self.last_frame, j, s)
        if k == "roll" and j.get("planned"):
            p["base"]["_shop_tiles"] = {
                i: current_target(self.last_frame, dict(kind="buy", slot=i), s)
                for i, n in enumerate(s["shop"], 1)
                if n in UNITS
            }
        if k == "buy" and s.get("phase") == "prepare" and self.last_frame is not None:
            p["base"]["free_seats"] = sorted(
                set(clear_seats(self.last_frame))
                - set(s["loc"])
                - set(s["roster"])
                - set(s.get("anvil_slots") or ())
            )
        if k == "inspect" and j.get("probe"):
            p["base"]["_target"] = seat(self.last_frame, s["loc"][j["probe"]])
        emit(
            "accepted",
            ticket=self.serial,
            strategy_version=self.strategy.version,
            frame_revision=self.frame_state.get("revision"),
            directive_id=self.rid,
            seconds_since_directive=round(clock() - self.directed_at, 3)
            if self.directed_at is not None
            else None,
            obs_to_submit_ms=round(1000 * (clock() - s["pts"]), 2),
            verified=s.get("roster_verified"),
            job=j,
            source=origin,
            eligible=eligible,
            market_chain=self.handoff.same_shop(s, s["pts"]),
            phase=s.get("phase"),
            phase_source=s.get("phase_source"),
            stage=s["stage"],
            gold=s.get("gold"),
            health=s.get("health"),
            macro=s.get("macro_control"),
        )
        self.note = label
        self.merge_watch.intervene(j)
        if self.background and k == "roll":
            self.background.spent[s["stage"]] += 1
        self.strategy.sent(p)
        p["future"] = self.worker.submit(self.device.send, j, p["base"], p["id"])
        self.pending = p
        self.ledger.track_job(j,p['id'])
        p["warm_chain"] = self.strategy.state == "active"

    def prime_pending(self):
        # First observation while the device is active, or before its receipt.
        # Avoid doing speculative CPU work on the worker's dispatch path.
        p = self.pending
        if (
            p
            and p.pop("warm_chain", False)
            and p.get("strategy_version") == self.strategy.version
        ):
            self.strategy.chain.build(self.ledger, p, self.strategy, self.enabled)

    def panel(self, s, p):
        if clock() >= self.note_until or (
            self.note_stage and s.get("stage") != self.note_stage
        ):
            self.human_note = ""
        p.update(self.banner)
        if self.market_decision.get("current"):
            m = self.market_decision
            p["watch"] = "  ".join(m["watch"]) or "本店暂无必留"
            if m["conditional"]:
                p["watch"] += " · 条件留 " + " ".join(m["conditional"])
            if not self.pending and not self.hint and m.get("block"):
                p["economy"] = m["block"]
        if self.strategy.state == "active":
            plan = self.strategy.plan
            cap = (plan.get("shop") or {}).get("roll_limit")
            hint = f"策略{self.strategy.version} · 留{plan['floor']}金"
            if cap is not None:
                hint += f" · 刷新{self.strategy.rolls}/{cap}"
            p["economy"] = (
                hint
                + " · "
                + (
                    self.strategy.note
                    or ("可升级" if plan["allow_level"] else "保持等级")
                )
            )
        elif self.strategy.state == "expired":
            p["economy"] = self.strategy.note
        if self.draft_view:
            p["loot"] = self.draft_view["reason"]
            p["title"] = "选秀 · " + p["loot"]
            # Keep publishing the same session snapshot throughout the draft.
        elif s.get("stage") and not s.get("choice") and not s.get("carousel"):
            if "loot" in self.enabled:
                p["loot"] = self.avatar.state
            if self.position:
                p["formation"] = (
                    ("战后 " if s.get("phase") != "prepare" else "")
                    + self.position["reason"]
                    + " "
                    + self.position["name"]
                    + " → "
                    + self.position["dst"]
                )
            if s.get("phase") == "combat" and not self.pending:
                ready = [
                    t
                    for k, t in (
                        ("buy", "买"),
                        ("sell", "卖"),
                        ("roll", "搜牌"),
                        ("equip", "装"),
                        ("loot", "捡"),
                    )
                    if s.get("ops", {}).get(k)
                ]
                p["title"] = "战斗中 · " + (
                    "可处理 " + "、".join(ready)
                    if ready
                    else "预排站位与装备，追踪掉落"
                )
            elif not s.get("stage") or p.get("title") == "等待明确阶段":
                p["title"] = "过场 · 观察商店和法球，暂缓站位"
        elif p.get("title") == "等待明确阶段":
            p["title"] = "等待棋盘和回合信息"
        if not self.draft_view and self.anvil_lane.pending:
            p["gear"] = self.anvil_lane.status
        elif not self.draft_view and self.anvils:
            p["gear"] = "、".join(self.anvils) + " 有装备锻造器 · 选散件再配装"
        if self.distribution.pending:
            p["gear"] = "分装待回执 · " + "、".join(
                x["item"] + "给" + x["name"] for x in self.distribution.pending
            )
        p["headline"] = (
            f"动作{self.serial} · 回执{self.count['confirmed']} · 预排{len(self.jobs)} · {self.note}"
        )
        if self.pending:
            p["title"] = self.pending["label"] + " · 同步观察和规划"
        atomic(
            D / "pilot.json",
            dict(
                stage=s["stage"],
                phase=s["phase"],
                health=s.get("health"),
                level=s.get("level"),
                gold=s.get("gold"),
                xp=s.get("xp"),
                seconds=s.get("seconds_left"),
                shop=s.get("shop"),
                tray=s.get("items"),
                loc=list(s.get("loc", [])),
                roster=s["roster"],
                count=self.count,
                serial=self.serial,
                position=self.position,
                channels=s.get("ops"),
                avatar_status=self.avatar.state,
                avatar_counts=dict(self.avatar.counts),
                pending_seats=sorted(self.arrivals),
                anvils=self.anvils,
                anvil_status=self.anvil_lane.status,
                removers=s.get("remover_charges"),
                remover_count_uncertain=s.get("remover_charges") == -1,
                holder_updates=s.get("holder_updates"),
                market_decision=self.market_decision,
                control=self.strategy.status(),
                background=self.background.status() if self.background else None,
                frame_revision=self.frame_state.get("revision"),
                human=getattr(self, "human_messages", []),
                state=self.frame_state,
                forecast=self.ledger.snapshot(),
                route_warning=(s.get("commander") or {}).get("route_warning"),
                confirmed_rolls=dict(self.confirmed_rolls),
                seen_unlocks=sorted(self.seen_unlocks),
                unlock_windows=s.get("unlock_windows"),
                refresh_price=s.get("roll_price"),
                note=self.note,
                pending=self.pending["label"] if self.pending else None,
                auto=sorted(self.enabled),
                free=self.free,
                waiting=list(self.jobs),
                restricted=self.permission_warning,
                redistribution=self.distribution.pending,
                checking=self.probe.active and self.probe.active[1],
                route_id=self.route_key,
                review=getattr(self, "last_report", {}).get("alerts", []),
                buy_slots=self.intent.remaining,
                focus=s.get("lineup_focus"),
                hint=self.hint,
                frames_busy=self.busy_read,
                draft=self.draft_view or None,
                idle_blockers=[
                    name
                    for name, v in dict(
                        planning=self.planning_busy,
                        gesture=self.avatar.motion,
                        unstable=self.stable < 3,
                        roster=not s.get("roster_verified"),
                        blocked=s.get("blocked"),
                        uncertain=s.get("uncertain"),
                        drops=s.get("drops"),
                        conflicts=s.get("conflicts"),
                        deploy=self.deploy_next,
                        promote=self.promoting,
                        anvil=self.anvils,
                        waiting=self.walk_job,
                    ).items()
                    if v
                ],
                seen=self.rid,
                wall=time.time(),
            ),
        )


if __name__ == "__main__":
    from .record_notes import main
    import traceback
    import win32api
    import win32event

    try:
        lock = win32event.CreateMutex(None, False, "Local\\TFTStandardPlayer")
        if win32api.GetLastError() == 183:
            raise RuntimeError("已有普通局输入端")
        cfg = read_json(D / "one_game.json")
        if (
            cfg.get("closed")
            or cfg.get("mode") != "normal"
            or clock() >= cfg.get("until", 0)
        ):
            raise RuntimeError("会话已关闭或已过期")
        from .local_relay import readiness

        check = readiness(enabled_for_match(cfg))
        from .session_paths import recording_space

        check["recording"] = recording_space()
        atomic(D / "preflight.json", check)
        if check["errors"]:
            raise RuntimeError("赛前自检失败：" + "、".join(check["errors"]))
        device = Device()
        if (
            (cfg.get("hwnd"), cfg.get("pid")) != device.key
            or cfg.get("mode") != "normal"
            or clock() > cfg["until"]
        ):
            raise RuntimeError("未核实本局")
        device.ensure()
        op = StandardPort(device)
        op.reader.colour = cfg.get("avatar_colour")
        op.enabled = enabled_for_match(cfg)
        if cfg.get("panel_style") in ("A", "B", "C", "D"):
            op.panel_style = cfg["panel_style"]
        op.permission_warning = check["restricted"]
        op.wanted = cfg.get("want", "").split()
        try:
            # Offline agent decisions are reviewed separately. Never spawn a local model here.
            main(standard=op)
        finally:
            op.close()
    except Exception:
        (D / "port.fatal").write_text(traceback.format_exc(), encoding="utf-8")
        raise
