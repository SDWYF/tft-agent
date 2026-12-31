"""Normal-match commitments shared by the economy, choice, equipment and input paths."""

from functools import lru_cache
from collections import Counter
from pathlib import Path
import cv2
import numpy as np
import tft
from .engine import UNITS, ITEMS, BENCH, CELLS


@lru_cache(maxsize=1)
def augment_catalog():
    rows = tft.season("augments")
    counts = Counter(r["name"] for r in rows)
    return {r["name"]: r for r in rows if counts[r["name"]] == 1}


def rules(s):
    labels = s.get("active_augments") or s.get("augments") or []
    if isinstance(labels, (str, dict)):
        labels = [labels]
    result = []
    for row in labels:
        name = row.get("name") if isinstance(row, dict) else row
        if not isinstance(name, str):
            continue
        item = augment_catalog().get(name, {})
        desc = item.get("description")
        action = "按原文检查触发条件，未核实奖励不入账"
        if name in ("投资", "投资+", "投资++"):
            action = (
                "回合结算前比较60、70、80金档，优先用界面确认的免费刷新，危急时可破档"
            )
        elif name in ("物尽其用", "物尽其用+"):
            action = "玩家战斗结束前处置非消耗品，优先开锻造器及给主力合装，额外经验以新读数为准"
        elif name.startswith("战时补给"):
            action = "预留配方，追踪额外散件到账，未出现时不写库存"
        result.append(dict(name=name, effect=desc, action=action))
    names = {r["name"] for r in result}
    invest = bool(names & {"投资", "投资+", "投资++"})
    clear = bool(names & {"物尽其用", "物尽其用+"})
    stage = s.get("stage") or ""
    pvp = not (stage.startswith("1-") or stage.endswith(("-4", "-7")))
    tray = [
        g
        for g in s.get("items") or ()
        if g not in ("装备拆卸器", "金制装备拆卸器", "装备重铸器", "巴德的旅者号角")
    ]
    gold = s.get("gold") or 0
    save = 0
    if (
        invest
        and gold >= 60
        and (s.get("health") or 0) > 35
        and not s.get("pressure")
        and (s.get("alive_count") or 8) > 2
    ):
        save = min(80, gold // 10 * 10)
    return dict(
        contracts=result,
        invest=invest,
        save=save,
        expected_refresh=max(0, min(3, gold // 10 - 5)) if invest else 0,
        clear=bool(clear and pvp),
        needs_clear=bool(clear and pvp and (tray or s.get("anvil_slots"))),
        loose=tray,
        free_verified=s.get("free_rolls", 0),
    )


@lru_cache(1)
def templates():
    with np.load(Path(__file__).with_name("normal_ui.npz"), allow_pickle=False) as z:
        return dict(z)


def score(patch, reference):
    return float(cv2.matchTemplate(patch, reference, cv2.TM_CCOEFF_NORMED).max())


def refresh(f):
    if f is None or f.shape[:2] != (1152, 2048):
        return None
    # Price and icon must agree. The badge number can change, so only spend one at a time.
    z = templates()
    price = f[1105:1134, 322:349]
    icon = f[1080:1130, 439:482]
    if score(price, z["zero"]) > 0.88 and score(icon, z["blue"]) > 0.82:
        return 0
    if score(price, z["two"]) > 0.88 and score(icon, z["yellow"]) > 0.82:
        return 2
    return None


def opening(f, stage, level, loc):
    if (
        f is not None
        and f.shape[:2] == (1152, 2048)
        and stage in ("1-2", "1-3", "1-4")
        and level in (1, 2, 3)
        and len(set(loc or {}) & set(CELLS)) < level
    ):
        # Blue population warning. Validate against the specific denominator, never a timer alone.
        return score(f[224:352, 950:1194], templates()["cap" + str(level)]) > 0.59
    return False


def arrival_deploy(s, job, roster):
    # Bind the planned deployment to evidence from the receipt, not the first empty seat prediction.
    if not (
        s.get("normal_coordination")
        and s.get("mode") == "normal"
        and s.get("phase") == "prepare"
        and s.get("own_board")
        and s.get("level")
        and s.get("geometry_verified")
        and len(set(s.get("loc", {})) & set(CELLS)) < s["level"]
    ):
        return
    diff = (set(roster) - set(s["roster"])) & set(BENCH)
    if len(diff) != 1:
        return
    k = next(iter(diff))
    if roster[k]["name"] == job["name"] and roster[k].get("confirmed", True):
        return s["stage"], k, job["name"]


def next_opening(s, allowed):
    if not (
        s.get("opening_verified")
        and s.get("phase") == "prepare"
        and s.get("own_board")
        and "buy" in allowed
        and "move" in allowed
        and not s.get("drops")
        and s.get("health")
        and not s.get("pending_merge")
        and not s.get("conflicts")
        and not s.get("dragging")
        and (s.get("seconds_left") or 0) > 2.4
        and type(s.get("gold")) is int
        and len(set(s["loc"]) & set(CELLS)) < s.get("level", 0)
    ):
        return
    bench = set(BENCH) & set(s["loc"])
    if len(bench) >= 8 or any(k in s["roster"] for k in bench):
        return
    shop = s.get("shop") or ()
    pool = [
        n
        for n in shop
        if n in UNITS
        and UNITS[n]["cost"] <= min(2, s["gold"])
        and UNITS[n]["slots"] == 1
    ]
    if not pool:
        return
    n = max(
        pool,
        key=lambda n: (
            shop.count(n) >= 3,
            "坦克" in UNITS[n]["role"],
            shop.count(n),
            -UNITS[n]["cost"],
        ),
    )
    return dict(
        kind="buy",
        name=n,
        slot=shop.index(n) + 1,
        opening=True,
        reason="前期缺人，成交后绑定新增席位补场",
    )


def release(s, watched, keep=()):
    """Released transition units on a full board. Do not assume a victory gold award."""
    if not (
        s.get("normal_coordination")
        and s.get("mode") == "normal"
        and s.get("phase") == "prepare"
        and s.get("roster_verified")
        and s.get("own_board")
        and s.get("health")
        and not s.get("pending_merge")
        and not s.get("pending_changes")
        and not s.get("conflicts")
        and (s.get("seconds_left") or 0) > 2.5
        and type(s.get("gold")) is int
        and s.get("level")
    ):
        return
    roster = s["roster"]
    field = [p for k, p in roster.items() if k in CELLS]
    if sum(UNITS[p["name"]]["slots"] for p in field) < s["level"]:
        return
    final = set(s.get("guide_units") or ())
    protect = (
        set(watched)
        | set(keep)
        | set(s.get("protected") or ())
        | set(s.get("protect") or ())
        | set(s.get("chase") or ())
        | set((s.get("plan") or {}).get("core") or ())
        | set(s.get("lineup_focus") or ())
    )
    if len(final) < 5:
        return
    have = {p["name"] for p in field}
    covered = len(have & final)
    early = (s["stage"] or "")[:1] in ("1", "2", "3")
    gold = s["gold"]
    targets = []
    spares = []
    for k in sorted(set(BENCH) & set(roster)):
        p = roster[k]
        n = p["name"]
        u = UNITS[n]
        if (
            n in have
            and n in final
            and n not in set(s.get("guide_chase") or [])
            and not (s.get("plan") or {}).get("reroll")
            and any(v["name"] == n and v["stars"] >= 2 for v in field)
            and p.get("stars") == 1
            and s.get("level", 0) >= 8
            and k not in protect
            and n not in (s.get("protect") or ())
            and n not in (s.get("protected") or ())
            and k in s["loc"]
            and k not in (s.get("uncertain") or ())
            and k not in (s.get("anvil_slots") or ())
            and p.get("confirmed", True)
            and not p.get("protected")
            and p.get("gear") == []
            and u["cost"] < 5
        ):
            targets.append((False, u["cost"], n, k, 1))
            continue
        if (
            n in protect
            or k in protect
            or k not in s["loc"]
            or n in have
            or n in final
            or k in (s.get("uncertain") or ())
            or k in (s.get("anvil_slots") or ())
            or p.get("gear") != []
            or p.get("protected")
            or not p.get("confirmed", True)
            or p.get("stars") not in (1, 2)
            or u["cost"] > 4
            or sum(v["name"] == n for v in roster.values()) > 1
        ):
            continue
        # A high-cost temporary reserve is only disposable after the entire
        # planned field is in place, with low liquidity and a verified open seat.
        emergency_spare = bool(
            not early
            and s["level"] >= 8
            and covered >= s["level"]
            and gold < 20
            and (s["health"] <= 40 or len(set(roster) & set(BENCH)) >= 8)
            and p["stars"] == 1
            and n not in (s.get("guide_keep") or ())
            and n not in (s.get("shop") or ())
            and not (s.get("plan") or {}).get("reroll")
            and not s.get("pending_read")
            and s.get("field_verified")
            and (s.get("ops") or {}).get("sell")
            and k in s["ops"].get("seats", ())
        )
        if u["cost"] > 3 and not emergency_spare:
            continue
        retired = emergency_spare or (
            not early and covered >= max(5, s["level"] - 1) and u["cost"] <= 2
        )
        if p["stars"] == 2 and not (retired and u["cost"] == 1):
            continue
        price = u["cost"] if p["stars"] == 1 else 3
        interest = gold < 50 and gold // 10 < (gold + price) // 10
        near = (
            gold < 49
            and (gold + 1) // 10 < (gold + 1 + price) // 10
            and (s.get("streak") or 0) >= 2
        )
        if (
            gold < 50
            and p["stars"] == 1
            and price <= 2
            and n not in (s.get("guide_keep") or ())
            and n not in (s.get("shop") or ())
            and not (s.get("plan") or {}).get("reroll")
            and (s.get("ops") or {}).get("sell")
            and k in s["ops"].get("seats", ())
        ):
            spares.append((price, n, k))
        if not (retired or interest or near and price <= 2):
            continue
        if early and (n in (s.get("guide_keep") or ()) or n in (s.get("shop") or ())):
            continue
        targets.append((not interest, price, n, k, p["stars"]))
    if not targets and len(spares) >= 2 and s["seconds_left"] >= 5:
        from itertools import combinations

        # Only the first sale is sent. Rebuild from actual revenue before the next.
        gap = 10 - gold % 10
        packages = [
            combo
            for size in (2, 3)
            for combo in combinations(spares, size)
            if sum(p for p, _, _ in combo) == gap
        ]
        if packages:
            price, n, k = max(min(packages, key=len))
            targets.append((False, price, n, k, 1))
    if targets:
        _, price, n, k, stars = min(targets)
        return dict(
            kind="sell",
            src=k,
            name=n,
            stars=stars,
            release=True,
            follow_purchase=True,
            expected_price=price,
            reason="已替代过渡卡或可跨利息档",
        )


def package_bonus(s, name, item, gear):
    if s.get("mode") != "normal" or not s.get("normal_coordination"):
        return 0
    goals = (s.get("item_goals") or {}).get(name, ())
    useful = sum(g in goals for g in gear)
    return (
        (6 if goals and len(gear) < 3 else 0)
        + min(10, 5 * useful)
        + (12 if item in goals else 0)
    )


@lru_cache(maxsize=1)
def _charge_digits():
    with np.load(Path(__file__).with_name("remover_counts.npz"), allow_pickle=False) as z:
        return z["digits"]


def charges(f, items):
    """Gold is unlimited (None). A detected tool with an unreadable badge is -1."""
    if not items:
        return 0
    if "金制装备拆卸器" in items:
        return None
    if "装备拆卸器" not in items:
        return 0
    if (
        not isinstance(f, np.ndarray)
        or f.dtype != np.uint8
        or f.shape != (1152, 2048, 3)
        or items.count("装备拆卸器") != 1
        or len(items) > 10
    ):
        return -1
    # Same 24/480 pitch as gear_reader.crop, after coordinate normalization.
    y = 279 + round(items.index("装备拆卸器") * 24 * 1152 / 480)
    readings = sorted(
        (score(f[y:y+21, 12:38], ref), i)
        for i, ref in enumerate(_charge_digits(), 1)
    )
    return (
        readings[-1][1]
        if readings[-1][0] > 0.92 and readings[-1][0] - readings[-2][0] > 0.035
        else -1
    )


def recover_holder(p, icons, previous):
    """Only adopt a complete, consecutive, high-confidence set. Never remove an unseen item."""
    from .gear_steward import gloves

    old = p.get("gear")
    if (
        not p.get("confirmed", True)
        or old is None
        or gloves(old)
        or not icons
        or any(i.get("score", 0) < 0.89 for i in icons)
        or p.get("temporary")
    ):
        return
    new = [i["name"] for i in icons]
    if (
        len(new) > 3
        or len(new) < len(old)
        or [i["slot"] for i in icons] != list(range(1, len(new) + 1))
        or new != previous
        or gloves(new)
        or Counter(old) == Counter(new)
    ):
        return
    missing = Counter(old) - Counter(new)
    gained = Counter(new) - Counter(old)
    if not missing:
        return new
    if len(new) == 3 and "?" in old and not (missing - Counter({"?": 3})):
        return new
    # A known component was consumed on the holder.
    if (
        sum(missing.values()) == 1
        and sum(gained.values()) == 1
        and next(iter(missing))
        in (ITEMS.get(next(iter(gained)), {}).get("components") or ())
    ):
        return new


def direct_goal(s, unit):
    return unit in (s.get("guide_carries") or ()) or unit in (s.get("item_goals") or {})
