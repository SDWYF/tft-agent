"""S19 practice pool. Guide stats, final boards, gear and unlocks come from the local book."""

from collections import Counter
from .engine import UNITS
from .route_guide import book
from .strategy_refs import VERSION
from .route_windows import point

from .lineup_notes import NOTES
from .level_book import get_level, allowed
from .route_windows import windows

POOL = {
    rid: (
        n["level"],
        *n["core"],
        " ".join(n["opener"]),
        " ".join(n["bridge"]),
        n["mid"],
        n["late"],
    )
    for rid, n in NOTES.items()
}


def cards(s):
    if s.get("set") not in ("S19", "19", 19) or (
        s.get("patch") and s["patch"] != VERSION
    ):
        return {}
    rows, _ = book()
    pieces = list((s.get("roster") or {}).values())
    copies = Counter()
    inventory = set(x for x in s.get("items") or [] if isinstance(x, str))
    for p in pieces:
        copies[p.get("name")] += 3 ** ((p.get("stars") or 1) - 1)
        inventory.update(x for x in p.get("gear") or [] if isinstance(x, str))
    stage = point(s["stage"])[0]
    result = {}
    for rid, (lv, carry, second, tank, opener, bridge, mid, end) in POOL.items():
        r = rows.get(rid)
        if (
            not r
            or r["source_order"] > 20
            or not allowed(rid, s)
            or not set((carry, second, tank)) <= set(r["units"])
        ):
            continue
        owned = copies.keys() & set(r["units"])
        missed = {x["name"] for x in windows(s, r["units"]) if x["expired"]}
        score = (21 - r["source_order"]) / 5 + len(owned) * 1.5 - 4 * len(missed)
        score += sum(min(copies[n], 7) for n in [carry, second]) + min(copies[tank], 3)
        score += 1.5 * len(inventory.intersection(r["items"].get(carry, [])))
        score += len(copies.keys() & set(opener.split())) if stage <= 2 else 0
        if lv == 9 and s["level"] < 9 and (s["health"] < 50 or s["gold"] < 35):
            score -= 10
        if lv < s["level"] and lv < 8 and max(copies[carry], copies[second]) < 5:
            score -= 4
        if s.get("route_id") == rid:
            score += 3
        core = [carry, second, tank]
        equip = {n: r["items"].get(n, []) for n in core}
        unlocks = {n: u["condition"] for n in core if (u := UNITS[n].get("unlock"))}
        result[rid] = dict(
            name=r["name"],
            rank=r["source_order"],
            score=round(score, 2),
            level=lv,
            core=core,
            owned=sorted(owned),
            opens=opener.split(),
            bridge=bridge.split(),
            units=r["units"],
            mid=mid,
            end=end,
            gear=equip,
            unlocks=unlocks,
            missed=missed,
        )
    return dict(sorted(result.items(), key=lambda z: -z[1]["score"]))


def specialize(s, brief):
    rows = cards(s)
    if not rows or s.get("confirmed_route") and s["confirmed_route"] not in rows:
        return
    current = s.get("route_id")
    best = next(iter(rows))
    # Retain a committed line unless evidence beats it by a clear margin.
    if current in rows and rows[best]["score"] < rows[current]["score"] + 5:
        best = current
    play = rows[best]
    stage = point(s["stage"])[0]
    brief["专精候选"] = {r["name"]: [r["level"], r["score"]] for r in rows.values()}
    brief["可选路线"] = {}
    locked = s.get("confirmed_route") and not s.get("_background_route")
    if not locked and (stage < 3 or (len(play["owned"]) < 3 and current != best)):
        # Surface two openers without forcing a final comp on a few random units.
        brief["开局过渡"] = {v["name"]: v["opens"] for v in list(rows.values())[:2]}
        return
    if locked:
        best = s["confirmed_route"]
        play = rows[best]
    lv = play["level"]
    carry, second, tank = play["core"]
    copies = Counter()
    for p in s["roster"].values():
        copies[p["name"]] += 3 ** ((p.get("stars") or 1) - 1)
    template = get_level(best, s["level"])
    chase = book()[0][best].get("target_stars") or {}
    goals = {carry: 2, tank: 2}
    if lv < 8:
        # A late pivot can finish a nearly complete secondary even above its ideal shop level.
        for n in (carry, second):
            if (
                chase.get(n) == 3
                and (s["level"] <= lv or copies[n] >= 5)
                and (n == carry or UNITS[n]["cost"] + 4 <= max(lv, s["level"]))
            ):
                goals[n] = 3
            elif n == carry or UNITS[n]["cost"] <= 3:
                goals[n] = 2
        if (
            lv == 6
            and UNITS[second]["cost"] == 3
            and (copies[carry] >= 9 or (s["level"] >= 7 and copies[second] >= 5))
        ):
            lv = 7
            goals[carry] = 2 if copies[carry] < 6 else 3
        if any(copies[n] >= 9 for n in (carry, second)):
            # A finished carry frees the level cap unless the other is one pair away.
            for n in (carry, second):
                if copies[n] < 7:
                    goals[n] = 2
    elif lv == 9:
        goals[carry] = 1 if UNITS[carry]["cost"] >= 5 else 2
    for n in list(goals):
        if n in play["missed"] or (n != carry and UNITS[n]["cost"] >= 4 and lv < 7):
            goals.pop(n, None)
        elif UNITS[n]["cost"] >= 5:
            goals[n] = 1
    need = [n for n in goals if copies[n] < 3 ** (goals[n] - 1)]
    need.sort(key=lambda n: (goals[n] == 3 and copies[n] >= 6, copies[n]), reverse=True)
    if (
        lv == 7
        and carry == "德莱文"
        and s["level"] >= 8
        and not any(v == 3 for v in goals.values())
    ):
        lv = 8
    keep = list(
        dict.fromkeys(
            [
                *template.get("positions", {}),
                *template.get("next_add", []),
                *play["units"],
            ]
        )
    )
    keep = [n for n in keep if n not in play["missed"]]
    spots = {
        u["name"]: [u["pos"], u["stars"], u["policy"]]
        for u in template.get("units", [])
        if u["name"] not in play["missed"]
    }
    brief.update(
        {
            "专精": best,
            "本级站位与星级": spots,
            "下级增减": [
                [n for n in template.get("next_add", []) if n not in play["missed"]],
                template.get("next_remove", []),
            ],
            "转向条件": NOTES[best]["exit"],
            "路线名": play["name"],
            "搜牌等级": lv,
            "候选主力": need,
            "目标星级": goals,
            "可选补位": keep,
            "本轮建议": (
                NOTES[best]["early"]
                if stage <= 2
                else play["mid"] if s["level"] < lv or stage <= 3 else play["end"]
            ),
            "后续节点": play["end"],
            "主装": {n: v for n, v in play["gear"].items() if n not in play["missed"]},
            "解锁要求": play["unlocks"],
        }
    )
    if not locked and stage in (3, 4) and not current and len(play["owned"]) >= 3:
        for rid, row in list(rows.items())[1:3]:
            if row["score"] >= play["score"] - 2 and len(row["owned"]) >= 3:
                brief["可选路线"][rid] = [row["name"], row["level"], row["core"]]
