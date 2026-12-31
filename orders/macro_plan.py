"""Per-game tempo for standard play. Milestones are conditional budgets, never clicks."""

from collections import Counter
from copy import deepcopy
from functools import lru_cache
import re
import kb
from .engine import UNITS
from .strategy_refs import verified, _route

LABEL = {
    0: "弹性运营",
    5: "一费追三",
    6: "二费追三",
    7: "三费追三",
    8: "四费速八",
    9: "高费速九",
}
WINDOW = {0: "4-2", 5: "3-2", 6: "3-2", 7: "3-5", 8: "4-2", 9: "5-2"}
STAGES = (
    "1-1",
    "2-1",
    "2-2",
    "2-5",
    "3-1",
    "3-2",
    "3-5",
    "4-1",
    "4-2",
    "4-5",
    "5-1",
    "5-2",
    "5-5",
    "6-1",
)


def point(stage):
    return tuple(map(int, stage.split("-")))


def style_level(style, chase=()):
    m = re.search(r"([567])级追三|([123])费追三|速([89])", style or "")
    if m:
        return int(m[1] or m[3] or 4 + int(m[2]))
    if "追三" in (style or ""):
        return next(
            (
                4 + UNITS[n]["cost"]
                for n in chase
                if n in UNITS and UNITS[n]["cost"] <= 3
            ),
            0,
        )
    return 0


@lru_cache(maxsize=6)
def _itinerary(profile):
    slow = profile in (5, 6, 7)
    early = profile == 5
    limit = profile if slow else 8

    def line(stage, level, goal):
        return dict(stage=stage, level=min(level, limit) if level else None, goal=goal)

    return [
        line("1-1", None, "看散件、对子、前后排，保留多条路线"),
        line(
            "2-1",
            None if early else 4,
            "留一费主力，不抢人口" if early else "有强补位才升四，连败守息",
        ),
        line("2-2", None, "看强化和来牌，留三条方向，逐档存息"),
        line(
            "2-5",
            None if early else 5,
            "保留自然经验，存钱" if early else "强场可升五，弱场少掉血",
        ),
        line(
            "3-1",
            4 if early else None,
            "四级且已有六张才小搜" if early else "算升人口总价，保留主力对子",
        ),
        line(
            "3-2",
            6,
            "到目标等级慢搜，余钱买核心"
            if profile in (5, 6)
            else "评估升六，收敛一至两条方向",
        ),
        line(
            "3-5",
            7,
            "守息追主力，同行多就复评"
            if profile in (5, 6)
            else "能补强再升七，三费可启动"
            if profile == 7
            else "强势可升七，留够下阶段启动金",
        ),
        line(
            "4-1",
            7,
            "重算追三缺口和同行，劣势先稳场"
            if slow
            else "补七稳场，核对装备、转职与主坦",
        ),
        line(
            "4-2",
            8,
            "只追指定核心，达标转人口"
            if slow
            else "八级找过渡主力，不稳先搜"
            if profile == 9
            else "评估升八，先找主力和主坦",
        ),
        line(
            "4-5", 8, "低血优先补即时战力" if slow else "补八并补关键质量，稳定就收手"
        ),
        line(
            "5-1",
            8,
            "主力成型补羁绊，按需转装" if slow else "主力够用就停搜，评估替换与上限",
        ),
        line(
            "5-2",
            8,
            "稳场且升完有启动金再升九"
            if profile == 9
            else "看血量、排名、对手调整站位",
        ),
        line(
            "5-5",
            8,
            "九级找高费主力，保留买牌金"
            if profile == 9
            else "补关键质量，强补位才升人口",
        ),
        line("6-1", None, "按剩余容错分配现金，不追全员两星"),
    ]


def itinerary(profile):
    rows = [r.copy() for r in _itinerary(profile)]
    if profile == 9:
        for r in rows:
            if r["stage"] in ("5-2", "5-5"):
                r["level"] = 9
    return rows


def _candidates(meta):
    rows = []
    for r in (meta.get("pivot") or [])[:3]:
        level = style_level(r.get("style"), r.get("chase") or ())
        rows.append(
            dict(
                id=r["id"],
                name=r.get("name"),
                profile=level,
                style=LABEL[level],
                window=WINDOW[level],
                core=r.get("carry", []),
                activation=next(
                    x for x in itinerary(level) if x["stage"] == WINDOW[level]
                ),
            )
        )
    return rows


def _select(s, info):
    plan = s.get("plan") or {}
    guide = info.get("guide")
    if guide and s.get("guide_keep"):
        return (
            guide["profile"] or 0,
            s["lineup_focus"],
            guide["chase"],
            guide["id"],
            "主控锁定攻略",
        )
    manual = bool(plan and "plan" not in (s.get("_lineup_auto") or {}))
    meta = info.get("meta") or {}
    rid = s.get("route_id")
    if not manual and rid and verified(s) and info.get("reference") == "matched":
        row = next((r for r in meta.get("pivot", []) if r["id"] == rid), None)
        if not row:
            try:
                row = _route(kb.DB.stat().st_mtime_ns, rid)
            except (OSError, LookupError, ValueError):
                row = {}
        chase = row.get("chase") or [
            n for n, v in (row.get("target_stars") or {}).items() if v == 3
        ]
        profile = style_level(row.get("style"), chase)
        core = list(
            dict.fromkeys(
                [
                    *(row.get("carry") or row.get("carries") or []),
                    *chase,
                    *plan.get("core", []),
                ]
            )
        )
        return profile, core, chase, rid, "已核版阵容"
    if manual:
        core = list(plan.get("core") or [])
        chase = (
            [n for n in core if n in UNITS and UNITS[n]["cost"] <= 3]
            if plan.get("reroll")
            else []
        )
        lv = style_level("追三", chase) if chase else plan.get("target_level")
        if not lv and core:
            lv = 9 if any(UNITS.get(n, {}).get("cost", 0) >= 5 for n in core) else 8
        return lv if lv in LABEL else 0, core, chase, None, "指定方向"
    return 0, list(info.get("focus") or []), [], None, "场面运营"


def _decision(s, info):
    stage = s["stage"]
    now = point(stage)
    lv = s.get("level") or 1
    gold = s.get("gold")
    hp = s.get("health")
    rank = s.get("rank")
    streak = s.get("streak") or 0
    urgent = bool(
        s.get("pressure")
        or (hp is not None and hp <= 20)
        or (
            s.get("at_risk_of_repeat_loss")
            and type(s.get("recent_loss")) is int
            and hp is not None
            and hp <= s["recent_loss"]
            and type(s.get("loss_age_ms")) in (int, float)
            and 0 <= s["loss_age_ms"] <= 45000
        )
    )
    weak = urgent or (
        hp is not None and (hp <= 35 or (rank and rank >= 6 and hp <= 55))
    )
    counts = Counter()
    for k, p in (s.get("roster") or {}).items():
        if (
            k not in (s.get("blocked_cells") or ())
            and p.get("confirmed", True)
            and p.get("stars") in (1, 2, 3)
        ):
            counts[p["name"]] += 3 ** (p["stars"] - 1)
    meta = info.get("meta") or {}
    profile, core, chase, rid, source = _select(s, info)
    # Independent evidence for a provisional tempo, even if the historical
    # ranking is not eligible to select a lineup on this client.
    lead = info.get("carry") or {}
    n = lead.get("name")
    if (
        source == "场面运营"
        and n in UNITS
        and now >= (3, 1)
        and lead.get("matched")
        and s.get("roster_verified") is True
    ):
        cost = UNITS[n]["cost"]
        if cost <= 3 and 6 <= counts[n] < 9 and lv <= 4 + cost:
            profile, chase, source = 4 + cost, [n], "来牌与持装"
        elif cost == 4 and now >= (3, 5) and lv >= 7:
            profile, source = 8, "来牌与持装"
        if profile:
            core = list(dict.fromkeys([n, *core]))
    pending = set(info.get("pending_unlock") or ())
    focus = [n for n in core if n in UNITS and n not in pending]
    # When the planned low-cost roll level is behind us, consider a nearly
    # completed second carry from the same guide before abandoning the route.
    if profile in (5, 6) and lv == profile + 1 and lv <= 7 and s.get("guide_units"):
        alternatives = [
            n
            for n in chase
            if n in focus and UNITS[n]["cost"] == lv - 4 and 6 <= counts[n] < 9
        ]
        if alternatives and not any(
            n in focus and UNITS[n]["cost"] == profile - 4 and 6 <= counts[n] < 9
            for n in chase
        ):
            profile, chase, source = lv, alternatives, "同阵容转追已接近三星的副核"
    chase = [n for n in chase if n in focus and UNITS[n]["cost"] == profile - 4]
    main = max(chase, key=lambda n: counts[n], default=None)
    copies = counts[main]
    traffic = next(
        (r.get("rivals", 0) for r in meta.get("pivot", []) if r["id"] == rid), 0
    )
    if s.get("guide_units"):
        from .meta_rank import _opposition

        counts_by_trait = Counter(
            t for n in set(s["guide_units"]) if n in UNITS for t in UNITS[n]["traits"]
        )
        leaders = {
            t
            for n in s.get("guide_carries") or []
            if n in UNITS
            for t in UNITS[n]["traits"]
        }
        important = {
            t for t, num in counts_by_trait.items() if num >= 3 and t in leaders
        }
        traffic = sum(bool(important.intersection(group)) for group in _opposition(s))
    slow = profile in (5, 6, 7)
    complete = bool(main and copies >= 9)
    contested = bool(traffic >= 2 and copies < 6)
    abandon = bool(
        slow
        and not complete
        and (
            not main
            or (now >= (3, 2) and copies < 3)
            or (lv > profile and copies < 6)
            or (lv > profile + 1)
            or contested
        )
    )
    active = 0 if abandon or complete else profile
    slow = active in (5, 6, 7)
    schedule = itinerary(active)
    current = next(row for row in reversed(schedule) if point(row["stage"]) <= now)
    remaining = [row for row in schedule if point(row["stage"]) > now]
    if active == 9:
        for r in schedule:
            if r["stage"] in ("5-2", "5-5"):
                r["level"] = 8 if weak else 9
    by_now = max(
        (r["level"] or 0 for r in schedule if point(r["stage"]) <= now), default=0
    )
    early = bool(active == 5 and stage == "3-1" and lv == 4 and copies >= 6)
    # Level 7 and 8 windows are opportunities, not deadlines. Do not spend
    # the full level-up cost until the next board has a real use for it.
    allow_paid = (
        urgent
        or early
        or (lv >= (active or 8) and now >= point(WINDOW[active]))
        or (weak and lv >= 6 and now >= (3, 2))
    )
    if complete or abandon:
        allow_paid = urgent or (weak and lv >= 6) or (lv >= 8 and now >= (4, 2))
    floor = (
        0
        if urgent
        else 30
        if weak or early
        else 50
        if slow or now < (4, 2)
        else 40
        if active != 9 or lv >= 9
        else 50
    )
    if streak >= 3 and not slow:
        floor = min(floor, 40)
    if streak < 0 and now < (3, 2) and not weak:
        by_now = 0
    # A nearly complete reroll carry merits a different reserve than a
    # one-star four-cost core. Keep protected gold and the target ticket.
    close_chase = bool(
        slow and not contested and lv == profile and copies in (7, 8) and now >= (4, 1)
    )
    thin_core = bool(
        active in (0, 8)
        and lv == 8
        and now >= (4, 1)
        and any(UNITS[n]["cost"] >= 4 and counts[n] in (1, 2) for n in focus)
    )
    duel_pair = bool(
        s.get("alive_count") == 2
        and now >= (5, 1)
        and lv >= 8
        and any(UNITS[n]["cost"] >= 4 and counts[n] == 2 for n in focus)
    )
    if duel_pair:
        allow_paid = True
        floor = min(floor, 5)
    if close_chase or thin_core:
        allow_paid = True
        floor = min(floor, 30 if close_chase else 20)
    if active in (0, 8) and lv == 8 and now >= (4, 1) and not complete:
        allow_paid = True
    surplus_xp = bool(
        not slow
        and not weak
        and not chase
        and (3, 1) <= now
        and 5 <= lv < 8
        and type(gold) is int
        and gold >= 58
        and type(s.get("xp")) is int
        and any((v.get("level") or 0) > lv for v in remaining[:2])
    )
    from .match_rules import rules

    effect = rules(s)
    if (
        effect["invest"]
        and not weak
        and not urgent
        and not duel_pair
        and not close_chase
    ):
        floor = max(floor, effect["save"])
    hard = int(s.get("reserve") or 0)
    floor = max(floor, hard)
    reason = (
        "生存优先，预算让给当回合战力"
        if urgent
        else "主力已三星，停搜转人口"
        if complete
        else "同行重合，暂停追三"
        if abandon and contested
        else "追三条件不足，重新比较路线"
        if abandon
        else "排名或血量承压，先稳场"
        if weak
        else "连胜有强补位可少吃一档利息"
        if streak >= 3
        else "连败保息，补强减损"
        if streak < 0
        else current["goal"]
    )
    needs = []
    for k in ("carry", "tank"):
        row = info.get(k)
        if row and row.get("needs") != 0:
            needs.append(dict(name=row["name"], role=k, need=row.get("needs")))
    # Facts that can actually alter the budget are shared with the market worker.
    control = dict(
        stage=stage,
        profile=active,
        ceiling=by_now,
        paid=bool(allow_paid),
        early=early,
        floor=floor,
        focus=main if slow else None,
        weak=bool(weak),
        stop_chase=complete or abandon,
        invest_floor=effect["save"] if not weak and not duel_pair else 0,
        surplus_xp=surplus_xp,
        targeted_search=close_chase or thin_core or duel_pair,
        chase_names=chase if slow else [],
        bank_after_level=12 if active == 9 and lv == 8 and not weak else 0,
    )
    for r in schedule:
        t = point(r["stage"])
        r["roll_level"] = active if slow else (9 if active == 9 else 8)
        r["roll_window"] = t >= point(WINDOW[active])
        r["consider_buy"] = list(focus)
        r["stop"] = "核心三星或转向" if slow else "主力和前排够用，先留买牌金"
        r["soft_reserve"] = (
            50 if t < (4, 2) or slow or (active == 9 and t < (5, 2)) else 40
        )
    return dict(
        stage=stage,
        route=rid,
        augment_rules=effect,
        source=source,
        reference=meta.get("status"),
        profile=active,
        label=LABEL[active],
        proposed=LABEL[profile],
        alternatives=_candidates(meta),
        focus=focus,
        blocked=sorted(pending),
        copies={n: counts[n] for n in focus},
        overlap=traffic,
        reason=reason,
        current=current,
        next=remaining[0] if remaining else None,
        milestones=schedule,
        control=control,
        assignments=dict(
            market=dict(
                keep=focus,
                release="仅清理无持装、非对子且脱离方向的闲牌",
                reserve=floor,
            ),
            gear=dict(
                priority=needs,
                goals=s.get("item_goals")
                or next(
                    (
                        r.get("goals", {})
                        for r in meta.get("pivot", [])
                        if r["id"] == rid
                    ),
                    {},
                ),
            ),
            formation="先补空位，比较星级、职责和羁绊后换人",
            loot="战斗和备战持续追踪掉落，按实际障碍重新选点",
        ),
        facts=dict(
            health=hp,
            rank=rank,
            streak=streak,
            gold=gold,
            level=lv,
            augments=s.get("active_augments") or s.get("augments") or [],
            emblems=s.get("emblems") or [],
            items=s.get("items"),
            unlocked=s.get("unlocked") or [],
            holders={
                k: [p["name"], p["stars"], p.get("gear")]
                for k, p in (s.get("roster") or {}).items()
            },
        ),
    )


class StageDirector:
    def __init__(self):
        self.latest = None
        self.revision = 0

    def observe(self, s, info):
        s.pop("macro_control", None)
        s.pop("market_limits", None)
        if (
            s.get("mode") != "normal"
            or s.get("set") not in ("S19", "19", 19)
            or not re.fullmatch(r"[1-9]\d*-[1-9]\d*", s.get("stage") or "")
            or s.get("own_board") is not True
            or s.get("stale")
            or s.get("pending_merge")
            or s.get("phase") == "result"
            or s.get("health") == 0
        ):
            return None
        if self.latest and point(s["stage"]) < point(self.latest["stage"]):
            return None
        if any(
            not isinstance(p, dict)
            or p.get("name") not in UNITS
            or p.get("stars") not in (1, 2, 3)
            for p in (s.get("roster") or {}).values()
        ):
            return None
        decision = _decision(s, info)
        if self.latest != decision:
            self.revision += 1
            self.latest = deepcopy(decision)
        if (
            s.get("roster_verified") is True
            and s.get("health") is not None
            and s.get("gold") is not None
            and s.get("level")
        ):
            s["macro_control"] = decision["control"].copy()
        elif (
            s.get("normal_coordination")
            and s.get("health")
            and s.get("gold") is not None
            and s.get("level")
        ):
            # A partial field can constrain spending, never authorize levelling.
            s["market_limits"] = {
                k: decision["control"][k]
                for k in ("floor", "invest_floor", "stop_chase", "chase_names")
            }
        return dict(decision, revision=self.revision)
