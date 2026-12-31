"""S19 population templates. Reference targets are never observations."""

from copy import deepcopy
from functools import lru_cache
from .engine import ITEMS, UNITS
from .lineup_notes import NOTES
from .route_guide import book
from .strategy_refs import VERSION

REQUIRES = {"tftez:431003": "他是电 他是光", "tftez:431030": "齿痕"}
# Fifth slot, seventh slot (when bridge ends at six), extensions in order,
# candidate damage carriers and frontline substitutes. A '-' uses the bridge.
PROFILES = {
    "010": ("艾克", "格雷福斯", "阿萝拉 蕾欧娜 赛娜", "莉莉娅", "凯南"),
    "004": ("卢锡安", "-", "卡特琳娜", "卢锡安 卡特琳娜", "内瑟斯 加里奥"),
    "022": ("德莱文", "-", "崔斯特 悠米 蕾欧娜", "纳尔", "奥拉夫 俄洛伊"),
    "005": ("萨勒芬妮", "蕾欧娜", "阿狸 悠米", "莉莉娅", "凯南"),
    "000": ("艾希", "约里克", "悠米 格雷福斯", "吉格斯", "塔里克"),
    "001": ("佛耶戈", "-", "纳尔", "佛耶戈 纳尔", "奥拉夫 安妮"),
    "007": ("巴德", "-", "卡尔萨斯", "巴德 吉格斯", "奥拉夫 贾克斯 斯维因"),
    "014": ("加里奥", "-", "赛娜", "赛娜 芸阿娜 卢锡安", "伊莉丝 安妮 布隆"),
    "008": ("佛耶戈", "-", "厄运小姐 盖伦 蔚", "卡特琳娜 凯隐", "内瑟斯 莉莉娅"),
    "025": ("提伯斯", "-", "斯维因", "芸阿娜 拉克丝", "安妮 提伯斯"),
    "011": ("加里奥", "-", "艾克", "妮蔻", "古拉加斯 俄洛伊 奎桑提"),
    "026": ("德莱文", "-", "卡莎", "卡尔萨斯 纳尔", "安妮 奥拉夫 布隆"),
    "017": ("玛尔扎哈", "-", "盖伦 奎桑提 蕾欧娜", "拉克丝 妮蔻", "瑟提 艾克"),
    "013": ("纳尔", "-", "卡莎", "卡莎 佐伊", "塔里克 雷克顿"),
    "003": ("萨勒芬妮", "蕾欧娜", "阿狸 悠米", "莉莉娅", "莉莉娅"),
    "006": ("俄洛伊", "-", "安妮", "辛德拉 佐伊", "塔里克 雷克顿"),
    "002": ("德莱文", "-", "崔斯特 悠米 蕾欧娜", "纳尔", "古拉加斯 奥拉夫"),
    "032": ("拉克丝", "-", "卢锡安", "伊泽瑞尔 卢锡安", "瑟提 俄洛伊 奎桑提"),
    "030": ("-", "金克丝", "蕾欧娜 厄运小姐", "芸阿娜 拉克丝", "瑟提 安妮 提伯斯"),
    "009": ("玛尔扎哈", "-", "艾克 妮蔻", "妮蔻", "古拉加斯 内瑟斯 奎桑提"),
}


def allowed(rid, s):
    req = REQUIRES.get(rid)
    return not req or req in (s.get("augments") or ())


def _boards(r, note, p):
    opener, bridge = note["opener"], note["bridge"]
    start = sorted(opener, key=lambda n: UNITS[n]["cost"])
    yield from (start[:i] for i in range(1, 4))
    yield opener
    yield [*opener, p[0]] if p[0] != "-" else bridge[:5]
    yield bridge[:6]
    seven = bridge if len(bridge) == 7 else [*bridge, p[1]]
    if "亚索" in r["units"]:
        seven = ["亚索" if u == "烈娜塔·戈拉斯克" else u for u in seven]
    yield seven
    final = r["units"]
    for level in (8, 9, 10):
        # No more than one legendary at 8. A 9/10 template is optional cap, not an XP directive.
        chosen = []
        for u in dict.fromkeys([*note["core"], *final, *p[2].split(), *seven, *opener]):
            stats = UNITS[u]
            if ((stats.get("unlock") or {}).get("min_level") or 1) > level:
                continue
            if (
                level == 8
                and stats["cost"] >= 5
                and any(UNITS[v]["cost"] >= 5 for v in chosen)
            ):
                continue
            chosen.append(u)
            if len(chosen) == level:
                break
        yield chosen


def _ranged(u):
    return UNITS[u]["stats"]["range"] >= 3


def _default(u):
    role = UNITS[u]["role"]
    if "坦克" in role:
        return ["石像鬼石板甲", "狂徒铠甲", "振奋盔甲"]
    if not _ranged(u):
        return ["饮血剑", "泰坦的坚决", "正义之手"]
    if "魔法" in role:
        return ["朔极之矛", "珠光护手", "大天使之杖"]
    return ["无尽之刃", "鬼索的狂暴之刃", "最后的轻语"]


def _gear(r, u):
    raw = r["items"].get(u, [])
    normal = [
        g for g in raw if ITEMS[g]["category"] == "可合成" and not g.endswith("纹章")
    ]
    return (normal + [g for g in _default(u) if g not in normal])[:3], [
        g for g in raw if g not in normal
    ]


def _alternate(u, names, previous, used, level):
    candidates = dict.fromkeys([*previous, *UNITS])
    options = [
        w
        for w in candidates
        if w not in names
        and w not in used
        and not UNITS[w].get("unlock")
        and UNITS[w]["cost"] <= min(4, max(1, level - 2))
    ]

    def score(w):
        return (
            4 * (_ranged(w) == _ranged(u))
            + 3 * (("坦克" in UNITS[w]["role"]) == ("坦克" in UNITS[u]["role"]))
            + 3 * (w in previous)
            + len(set(UNITS[w]["traits"]) & set(UNITS[u]["traits"]))
        )

    return max(options, key=score)


def _slots(r, lv, names, core, previous):
    ref = r.get("formation_refs", {}).get(str(lv), {})
    slots = {}
    sources = {}
    for u in dict.fromkeys([core[2], core[0], core[1], "阿木木", *names]):
        if u not in names:
            continue
        raw = r.get("positions_raw", {}).get(u)
        hint = f"r{raw//7+1}c{raw%7+1}" if type(raw) is int and 0 <= raw < 28 else None
        ranged = _ranged(u)
        rows = [4, 3] if ranged else [1, 2]
        cols = (
            [1, 7, 2, 6, 3, 5, 4]
            if ranged or u == "阿木木" or (u == core[0] and u != core[2])
            else [4, 3, 5, 2, 6, 1, 7]
        )
        prefer = [
            (ref.get("positions", {}).get(u), "同人口参考"),
            (hint, "终阵参考"),
            (previous.get(u), "沿用"),
        ]
        grid = [f"r{i}c{j}" for i in rows for j in cols]

        def safe(pos):
            if pos not in grid or pos in slots.values():
                return False
            if u == core[2] and pos[1] != "1":
                return False
            if u == core[0] and ranged and pos[1] != "4":
                return False
            if "阿木木" in names and not ranged:
                if u == "阿木木" and pos != "r1c1":
                    return False
                if u != "阿木木" and pos[-1] in "12":
                    return False
            return True

        pick = next(
            (
                (q, src)
                for q, src in prefer + [(q, "角色推演") for q in grid]
                if safe(q)
            ),
            None,
        )
        if not pick:
            raise ValueError((r["id"], lv, u, slots))
        slots[u], sources[u] = pick
    return slots, sources, ref.get("url", "")


def _build(r, note):
    p = PROFILES[r["id"][-3:]]
    core = note["core"]
    stages = []
    previous = {}
    for lv, names in enumerate(_boards(r, note, p), 1):
        if len(set(names)) != lv or len(names) != lv:
            raise ValueError((r["id"], lv, names))
        slots, sources, url = _slots(r, lv, names, core, previous)
        holders = {u: u for u in core if u in names}
        for who, options in [(core[0], p[3]), (core[2], p[4])]:
            if who not in names:
                alt = next(
                    (u for u in options.split() if u in names and u not in holders),
                    None,
                )
                if alt:
                    holders[alt] = who
        units = []
        used = set()
        for u in names:
            info = UNITS[u]
            target = holders.get(u)
            policy = (
                ["主C", "副C", "主坦"][core.index(u)]
                if u in core
                else "代持→" + target if target else "备选"
            )
            gear, special = _gear(r, target or u)
            chase = (r.get("target_stars") or {}).get(u) == 3
            cost = info["cost"]
            stars = 1 if lv < 4 or cost >= 5 or lv < cost + 4 else 2
            if chase and u == core[0] and lv >= max(note["level"], cost + 4):
                stars = 3
            unlock = info.get("unlock") or {}
            if (unlock.get("min_level") or 1) > lv:
                raise ValueError((r["id"], u, lv))
            condition = unlock.get("condition", "")
            alternate = ""
            if condition:
                alternate = _alternate(u, names, previous, used, lv)
                used.add(alternate)
            units.append(
                dict(
                    name=u,
                    pos=slots[u],
                    cost=cost,
                    stars=stars,
                    role=info["role"],
                    policy=policy,
                    for_unit=target,
                    gear=gear if target else gear[:1],
                    special=special,
                    star_cap=3 if chase else stars,
                    condition=condition,
                    alternate=alternate,
                    slot_source=sources[u],
                    gear_source=(
                        "攻略常规装＋补位"
                        if special
                        else "攻略常规装" if (target or u) in r["items"] else "职业备选"
                    ),
                )
            )
        stage = dict(
            level=lv,
            positions=slots,
            units=units,
            source=url,
            added=[u for u in names if u not in previous],
            removed=[u for u in previous if u not in names],
            next_add=[],
            next_remove=[],
            requires=REQUIRES.get(r["id"], ""),
            core=list(core),
            roll_level=note["level"],
        )
        if stages:
            stages[-1].update(
                next_add=stage["added"][:], next_remove=stage["removed"][:]
            )
        stages.append(stage)
        previous = slots
    return stages


@lru_cache(maxsize=20)
def _cached(rid, stamp):
    return _build(book()[0][rid], NOTES[rid])


def get_level(rid, lv):
    if rid not in NOTES or type(lv) is not int or not 1 <= lv <= 10:
        return {}
    rows, saved = book()
    row = rows.get(rid)
    if not row or not set(NOTES[rid]["core"]) <= set(row["units"]):
        return {}
    return deepcopy(_cached(rid, (saved or {}).get("saved"))[lv - 1])


def export_book():
    rows, saved = book()
    routes = []
    for rid, n in NOTES.items():
        r = rows[rid]
        routes.append(
            dict(
                id=rid,
                name=r["name"],
                rank=r["source_order"],
                tier=r["tier"],
                url=r["url"],
                **n,
                requires=REQUIRES.get(rid, ""),
                stages=[get_level(rid, lv) for lv in range(1, 11)],
            )
        )
    return dict(patch=VERSION, date=(saved or {}).get("date", ""), routes=routes)


def current_goals(plan, base, roster):
    """Allocate each core's budget once. Do not reserve the same item for the final and bridge."""
    goals = deepcopy(base)
    present = {
        v.get("name")
        for k, v in roster.items()
        if k.startswith("r") and v.get("confirmed", True)
    }
    for row in plan.get("units", []):
        dest = row["for_unit"]
        if not dest:
            continue
        if dest == row["name"] or dest in present:
            goals[dest] = row["gear"][:]
        elif row["name"] in present:
            goals.pop(dest, None)
            goals[row["name"]] = row["gear"][:]
    return goals
