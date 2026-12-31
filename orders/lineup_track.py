"""Verified units, role coverage and next upgrades. Never infer a plan from HUD text."""

from __future__ import annotations
from collections import Counter
from copy import deepcopy
from .engine import UNITS, CELLS, ITEMS, BENCH
from .gear_rotation import _fit, _rank, TRAITS
from .strategy_refs import verified, advise
from .meta_rank import shortlist


def _row(slot, piece, rank):
    name = piece["name"]
    worn = piece.get("gear")
    role = rank["role"]
    known = isinstance(worn, (list, tuple)) and all(g in ITEMS for g in worn)
    complete = (
        [
            g
            for g in worn or ()
            if g in ITEMS and ITEMS[g]["category"] in ("可合成", "神器", "光明")
        ]
        if known
        else []
    )
    good = [g for g in complete if _fit(g, role) >= 24]
    return dict(
        pos=slot,
        name=name,
        stars=piece["stars"],
        role=role,
        strength=rank["strength"],
        gear_known=known,
        complete=complete if known else None,
        matched=good if known else None,
        needs=None if not known else max(0, 2 - len(good)),
    )


def track(s):
    if (
        s.get("mode") != "normal"
        or s.get("own_board") is False
        or s.get("stage") is None
        or s.get("phase") == "result"
        or s.get("health") == 0
        or s.get("stale")
        or s.get("pending_merge")
        or s.get("set") not in ("S19", "19", 19)
    ):
        return {}
    roster = s.get("roster") or {}
    field = {
        k: v
        for k, v in roster.items()
        if k in CELLS and k not in (s.get("blocked_cells") or ())
    }
    if not field or any(
        not isinstance(p, dict)
        or p.get("name") not in UNITS
        or p.get("stars") not in (1, 2, 3)
        or not p.get("confirmed", True)
        for p in field.values()
    ):
        return {}
    if (
        not s.get("level")
        or sum(UNITS[p["name"]]["slots"] for p in field.values()) > s["level"]
    ):
        return {}
    names = {p["name"] for p in field.values()}
    plan = s.get("plan") or {}
    guide = advise(s) if s.get("route_id") and verified(s) else {}
    specified = plan.get("core") or guide.get("carries") or []
    rank = _rank({"pieces": field, "goal": {"carries": specified}})
    rows = [_row(k, p, rank[k]) for k, p in field.items()]
    tanks = [r for r in rows if r["role"].endswith("坦克")]
    allies = [r for r in rows if r not in tanks]

    def pick(pool):
        if not pool:
            return None
        return max(
            pool,
            key=lambda r: (
                r["name"] in specified,
                r["strength"],
                len(r["matched"] or []),
                r["name"],
            ),
        )

    carry = pick(allies)
    tank = pick(tanks)
    count = Counter(t for n in names for t in UNITS[n]["traits"])
    for t, v in (
        (s.get("emblems") or {}).items() if isinstance(s.get("emblems"), dict) else ()
    ):
        if type(v) is int and v > 0:
            count[t] += v
    active = {
        t: n
        for t, n in count.items()
        if t in TRAITS and min(TRAITS[t]) > 1 and n >= min(TRAITS[t])
    }
    owned = names | {
        p["name"]
        for k, p in roster.items()
        if k in BENCH
        and k not in (s.get("blocked_cells") or ())
        and isinstance(p, dict)
        and p.get("name") in UNITS
        and p.get("confirmed", True)
    }
    accessible = owned | set(s.get("unlocked") or ()) | set(s.get("shop") or ())
    seen = []
    for n in sorted(accessible - names):
        if n not in UNITS or not UNITS[n].get("unlock"):
            continue
        relevant = sorted(set(UNITS[n]["traits"]) & set(active))
        if relevant or n in specified:
            seen.append(dict(name=n, via=relevant, on_sale=n in (s.get("shop") or [])))
    concerns = []
    for p, title in ((carry, "主力"), (tank, "前排")):
        if not p:
            concerns.append("缺" + title)
        elif p["needs"] is None:
            concerns.append(p["name"] + "持装待核")
        elif p["needs"]:
            concerns.append(f"{p['name']}缺{p['needs']}件适配装")
    if (
        carry
        and carry["needs"]
        and any(
            r["stars"] <= carry["stars"]
            and UNITS[r["name"]]["cost"] < UNITS[carry["name"]]["cost"]
            and any(_fit(g, carry["role"]) >= 30 for g in r["matched"] or ())
            for r in allies
            if r != carry
        )
    ):
        concerns.append("过渡装可交接，先核实拆卸器和栏位")
    return dict(
        carry=carry,
        tank=tank,
        traits=active,
        unlocked_candidates=seen,
        needs=concerns,
        target=list(specified),
        pending_unlock=[
            n
            for n in specified
            if n in UNITS and UNITS[n].get("unlock") and n not in accessible
        ],
        missing=[n for n in specified if n not in names],
        reference=guide.get("status") or ("unverified" if not verified(s) else "auto"),
        basis="explicit" if plan.get("core") else "guide" if specified else "field",
    )


def _meta_plan(s, primary, focus):
    """An explicit, eligible inexpensive carry may be chased at its own level."""
    plan = dict(core=focus)
    if primary["style"] in ("速8", "速9"):
        plan["target_level"] = int(primary["style"][-1])
        return plan
    if primary["style"] != "追三":
        return plan
    for n in primary["chase"]:
        cost = UNITS[n]["cost"]
        if cost > 3 or n not in focus or s["level"] > 5 + cost:
            continue
        copies = sum(
            3 ** (v["stars"] - 1)
            for k, v in s["roster"].items()
            if v.get("name") == n and k not in (s.get("blocked_cells") or ())
        )
        # Keep the rest of the tactical focus. The economy worker otherwise
        # interprets *every* cheap name in plan.core as a three-star target.
        if (
            3 <= copies < 9
            and (copies >= 6 or s["level"] <= 4 + cost)
            and s["gold"] >= 20
            and not s.get("at_risk_of_repeat_loss")
            and s["health"] > 24
        ):
            plan.update(
                core=[u for u in focus if u == n or UNITS[u]["cost"] >= 4], reroll=True
            )
            break
    return plan


def apply_intent(s):
    # Repeated calls on one working copy must not convert inferred targets
    # into manual orders. Never remove a changed or user-supplied plan.
    for key, old in (s.pop("_lineup_auto", None) or {}).items():
        if s.get(key) == old:
            s.pop(key, None)
    status = track(s)
    if not status:
        if not s.get("roster") and str(s.get("stage", "")).startswith("1-"):
            # No commitment or candidate orders in the opening.
            opening = shortlist(s)
            if opening.get("pivot"):
                return dict(
                    meta=opening,
                    focus=[],
                    carry=None,
                    tank=None,
                    basis="field",
                    unlocked_candidates=[],
                )
        return {}
    meta = shortlist(s)
    adopted = None
    generated = {}
    if (
        meta.get("status") == "supported"
        and not s.get("route_id")
        and not s.get("plan")
    ):
        primary = meta["pivot"][0]
        preferred = track(dict(s, route_id=primary["id"]))
        if (
            preferred.get("reference") == "matched"
            and preferred.get("basis") == "guide"
        ):
            status = preferred
            adopted = primary
            s["route_id"] = generated["route_id"] = primary["id"]
            meta["adopted"] = primary["id"]
    if meta:
        status["meta"] = meta
        if meta.get("pivot"):
            previous = s.get("previous_route")
            if isinstance(previous, dict):
                previous = previous.get("id")
            meta["previous_route"] = previous
            meta["switched"] = bool(previous and adopted and adopted["id"] != previous)
    status["manual_direction"] = bool(
        s.get("route") or (s.get("route_id") and not adopted)
    )
    # A shop appearance or a direct receipt is evidence. The community
    # prerequisite is merely a task to verify, never an unlock receipt.
    review = list(status["pending_unlock"])
    if adopted:
        future = adopted["future"].get("expansion") or {}
        review.extend(future.get("unlock") or {})
    status["unlock_checks"] = [
        dict(
            name=n,
            condition=UNITS[n]["unlock"]["condition"],
            min_level=UNITS[n]["unlock"].get("min_level"),
        )
        for n in dict.fromkeys(review)
    ]
    status["manual_adapt"] = bool(s.get("adapt"))
    if not s.get("plan") and (s.get("level", 0) >= 6 or adopted):
        # Give tactical workers a common focus only when backed by the field or a verified guide.
        if status["basis"] == "guide":
            target = [n for n in status["target"] if n not in status["pending_unlock"]]
        else:
            target = [
                r["name"]
                for r in [status["carry"], status["tank"]]
                if r and UNITS[r["name"]]["cost"] >= 3
            ]
        # A newly seen unlock is worth comparing even if it was absent from the last board.
        visible = [
            u["name"]
            for u in status["unlocked_candidates"]
            if u["on_sale"] and UNITS[u["name"]]["cost"] >= 4
        ]
        # Keep a proven high-cost piece in focus while forming its pair even
        # when a fully equipped transition unit currently ranks higher.
        follow = sorted(
            {
                p["name"]
                for cell, p in s["roster"].items()
                if cell in CELLS
                and p["stars"] == 1
                and UNITS[p["name"]]["cost"] >= 4
                and p["name"] in (s.get("shop") or [])
                and set(UNITS[p["name"]]["traits"]).intersection(status["traits"])
            }
        )
        if adopted and status.get("tank"):
            target.append(status["tank"]["name"])
        focus = list(dict.fromkeys(visible + target + follow))[:3]
        if focus:
            s["plan"] = _meta_plan(s, adopted, focus) if adopted else dict(core=focus)
            generated["plan"] = deepcopy(s["plan"])
            status["focus"] = focus
    status.setdefault("focus", list((s.get("plan") or {}).get("core") or ()))
    s["lineup_focus"] = list(status["focus"])
    generated["lineup_focus"] = list(status["focus"])
    s["_lineup_auto"] = generated
    return status


def annotate_panel(panel, info):
    if not info or "basis" not in info:
        return
    pair = [p["name"] for p in (info["carry"], info["tank"]) if p]
    if pair and info["basis"] == "field":
        panel["adapt"] = (
            "场上核心 "
            + "、".join(pair)
            + " · "
            + ("，".join(info["needs"][:2]) or "复核站位和星级")
        )
    unlocked = [u["name"] for u in info["unlocked_candidates"] if u["on_sale"]]
    if unlocked:
        panel["watch"] = "已解锁并到店 " + "、".join(unlocked) + " · 核对换位"
    checks = info.get("unlock_checks") or []
    if (
        checks
        and not info.get("manual_adapt")
        and not str(panel.get("adapt", "")).startswith("复盘建议")
    ):
        q = checks[0]
        level = f"{q['min_level']}级 " if q.get("min_level") else ""
        panel["adapt"] = f"核对{q['name']} · {level}{q['condition']}"
    meta = info.get("meta") or {}
    routes = (meta.get("pivot") or []) + (meta.get("alternatives") or [])
    if not routes or info.get("manual_direction") or info["basis"] == "explicit":
        return
    lead = routes[0]
    if lead["held"] < 3 and meta.get("stage", 4) >= 4:
        return
    label = "历史对照" if meta["status"] == "historical" else "备选"
    if meta.get("adopted"):
        label = "推荐"
    panel["route"] = f"{label} {lead['name']} · 前四{lead['stats']['top4_pct']}% · " + (
        f"持{lead['held']}" if lead.get("comparison_level") else "暂无同级模板"
    )
    if checks:
        return
    if meta.get("stage", 4) < 4 and not str(panel.get("adapt", "")).startswith(
        "复盘建议"
    ):
        others = "、".join(v["name"] for v in routes[1 : meta["candidate_count"]])
        panel["adapt"] = f"{meta['commitment']} · {others or '等待下一轮来牌'}"
    if meta.get("adopted") and not unlocked:
        available = [n for n in lead["missing"] if n not in lead["pending"]]
        if available:
            panel["watch"] = "本级缺 " + "、".join(
                dict.fromkeys(lead["on_sale"] + available)
            )
        elif lead["pending"]:
            panel["watch"] = "待解锁 " + "、".join(lead["pending"])
    if (
        meta.get("adopted")
        and len(routes) > 1
        and not str(panel.get("adapt", "")).startswith("复盘建议")
    ):
        other = routes[1]
        detail = f" · 见{other['rivals']}家重合" if other["rivals"] else ""
        forecast = lead.get("future") or {}
        amount = forecast.get("effective_gain", forecast.get("gain"))
        hint = f"三轮可用+{amount:.1f}分" if amount is not None else "待核三轮投入"
        growth = forecast.get("expansion") or {}
        if growth.get("bench") and not growth["xp_known"]:
            hint = f"先核经验 · 升级可补{growth['bench'][0]}"
        elif growth.get("unlock") and not lead["missing"]:
            hint = "待核解锁 " + "、".join(growth["unlock"])
        panel["adapt"] = f"{hint} · 备选 {other['name']}{detail}"
