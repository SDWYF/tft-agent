"""Read-only agent queries. Python 3.10+, standard library. No client, network or actions."""

import argparse
import json
import sqlite3
import unicodedata
from contextlib import closing
from pathlib import Path

DB = Path(__file__).resolve().parent / "data/knowledge/s19.sqlite"


def norm(s):
    return "".join(unicodedata.normalize("NFKC", s or "").casefold().split())


def take(d, *keys):
    return {k: d[k] for k in keys if k in d}


def rows(db, sql, *params):
    return [json.loads(r[0]) for r in db.execute(sql, params)]


def ref(db, kind, key):
    r = db.execute(
        "select payload from reference where kind=? and id=?", (kind, key)
    ).fetchone()
    return json.loads(r[0]) if r else None


def entity(db, kind, name):
    r = db.execute(
        "select payload from entity where kind=? and name=?", (kind, name)
    ).fetchone()
    return json.loads(r[0]) if r else {}


def summarize(c):
    o = take(
        c,
        "id",
        "name",
        "source",
        "url",
        "style",
        "tier",
        "carries",
        "final_level",
        "warning",
    )
    if c.get("special"):
        o["focus_ids"] = c["special"]
    return o


def one_board(db, key, lv):
    r = db.execute(
        "select payload from board where route_id=? and level=?", (key, lv)
    ).fetchone()
    return json.loads(r[0]) if r else None


def conditions(db, units, known=()):
    return {
        u: take(lock, "min_level", "condition", "status")
        for u in units
        if u not in known and (lock := entity(db, "champions", u).get("unlock"))
    }


def step(db, c, lv, known):
    b = one_board(db, c["id"], lv)
    if not b:
        return None
    result = dict(
        **summarize(c), level=lv, **b, check_unlock=conditions(db, b["units"], known)
    )
    result["guide_stage"] = result.pop("stage")
    result["board_id"] = c["id"] + "@" + str(lv)
    nxt = one_board(db, c["id"], lv + 1)
    if nxt:
        add = [u for u in nxt["units"] if u not in b["units"]]
        result["next"] = dict(
            level=lv + 1,
            guide_stage=nxt["stage"],
            add=add,
            leave=[u for u in b["units"] if u not in nxt["units"]],
            forms=nxt["forms"],
            check_unlock=conditions(db, add, known),
        )
    return result


def augment_sources(uid, db_path=DB):
    """Optional sidecar, with exact IDs. Grades are not per-augment win rates."""
    file = Path(db_path)
    if file.resolve() == DB.resolve():
        file = DB.with_name("tft_local.sqlite")
    if not file.is_file():
        return []
    with closing(
        sqlite3.connect(file.resolve().as_uri() + "?mode=ro", uri=True)
    ) as extra:
        if not extra.execute(
            "select 1 from sqlite_master where type='table' and name='augment_evidence'"
        ).fetchone():
            return []
        extra.row_factory = sqlite3.Row
        return [
            dict(row)
            for row in extra.execute(
                """select source,grade,avg_place as related_avg,comps,related_comp,round,url
               from augment_evidence where uid=? order by source,grade desc""",
                (uid,),
            )
        ]


def query(
    task,
    q="",
    *,
    level=None,
    units=(),
    source="",
    phase="",
    route_id="",
    metric="top4",
    limit=3,
    patch="19.2b",
    mode="normal",
    kind="",
    db_path=DB,
):
    """Return a bounded evidence packet. units are confirmed owned names, not shop offers."""
    if patch != "19.2b" or mode != "normal":
        raise ValueError("只支持端游标准模式快照 19.2b")
    if type(limit) is not int or not 1 <= limit <= 20:
        raise ValueError("limit 限 1 至 20")
    if level is not None and (type(level) is not int or not 1 <= level <= 10):
        raise ValueError("等级限 1 至 10")
    if (
        not isinstance(q, str)
        or not isinstance(units, (list, tuple))
        or not all(isinstance(x, str) for x in units)
    ):
        raise ValueError("q 为文本，units 为名字列表")
    if source and (
        source not in ("pivot", "academy", "tftez", "tactics", "notes")
        or task not in ("route", "board", "gear", "item", "augment", "unit", "fit")
    ):
        raise ValueError("来源不适用")
    if task != "rank" and metric != "top4":
        raise ValueError("metric 只适用 rank")
    if route_id and task not in ("gear", "item", "augment", "unit"):
        raise ValueError("route_id 仅适用于反查")
    if phase and phase not in ("成型推荐", "过渡", "备选单品", "三件套统计"):
        raise ValueError("phase 未知")
    if phase and task not in ("gear", "item"):
        raise ValueError("phase 仅适用装备")
    if kind and kind not in ("champions", "traits", "items", "augments", "encounters"):
        raise ValueError("kind 未知")
    if kind and task != "entity":
        raise ValueError("kind 仅适用实体")
    if units and task not in ("board", "fit"):
        raise ValueError("units 仅适用棋盘比对")
    if level is not None and task not in ("board", "fit", "rules"):
        raise ValueError("此任务不按等级查询")
    with closing(
        sqlite3.connect(Path(db_path).resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        db.execute("pragma query_only=on")
        m = rows(db, "select payload from manifest")[0]
        if (m["set"], m["patch"], m["schema"]) != (19, patch, 1):
            raise ValueError("库版本不一致")
        header = take(
            m, "set", "patch", "mode", "season_patch", "rules_patch", "collected"
        )

        def packet(data, note, **extra):
            return dict(
                **header,
                task=task,
                note=note,
                total=len(data),
                results=data[:limit],
                **extra,
            )

        if task == "info":
            return packet(
                [m["counts"]],
                "查询静态事实和历史资料。战绩按各来源分开，不代表当轮胜率。",
            )
        key = norm(q)
        if task in ("project", "rules"):
            values = rows(
                db, "select payload from reference where kind=? order by id", task
            )
            if task == "project":
                values.sort(key=lambda x: norm(x["id"]) != key)
                return packet(
                    [
                        x
                        for x in values
                        if key
                        in norm(
                            " ".join(x.get(k, "") for k in ("id", "role", "method"))
                        )
                    ],
                    "项目方法或产品说明。许可空值表示未确认，不导入代码。",
                )
            tables = ref(db, "baseline", "tables")
            extra = {}
            if level is not None:
                extra.update(
                    level=level,
                    shop_pct_1_to_5=tables["shop_pct"][str(level)],
                    xp_next=tables["xp_to_next"][str(level)],
                )
            if q in tables["schedule"]:
                extra.update(stage=q, event=tables["schedule"][q])
            if q == "卡池":
                extra.update(pool=tables["pool"])
            if q == "经济":
                extra.update(economy=ref(db, "baseline", "economic"))
            data = [x for x in values if key in norm(x["title"] + x["summary"])]
            if extra:
                data.insert(0, extra)
            return packet(
                data,
                "标准模式基线，概率是费用档概率。奇遇与强化可改变规则。",
                path="data/rules/README.md",
            )
        if task == "entity":
            if not key:
                raise ValueError("请输入实体名或 ID")
            data = []
            for k, i, n, en, payload in db.execute(
                "select kind,id,name,en,payload from entity where (?='' or kind=?)",
                (kind, kind),
            ):
                x = json.loads(payload)
                names = [norm(s) for s in [n, en, i, *x.get("aliases", [])]]
                if key in names or any(key in a for a in names):
                    data.append((key not in names, x))
            if any(not x[0] for x in data):
                data = [x for x in data if not x[0]]
            return packet(
                [x[1] for x in data],
                "按 ID 消歧，连同 notes 和版本警告使用。",
                path="data/season/README.md",
            )
        if task in ("augment", "gear", "item", "unit"):
            if not key:
                raise ValueError("请输入弈子、装备或强化名")
            k = {
                "augment": "augments",
                "gear": "champions",
                "item": "items",
                "unit": "champions",
            }[task]
            ids = [
                (i, n)
                for i, n, en in db.execute(
                    "select id,name,en from entity where kind=?", (k,)
                )
                if key in (norm(i), norm(n), norm(en))
            ]
            if len(ids) != 1:
                return packet(
                    [],
                    "同名需指定 ID" if ids else "名称未匹配，请用 entity 搜索",
                    choices=ids,
                )
            uid, name = ids[0]
            sql = """select r.payload,l.payload from relation l join route r on r.id=l.route_id
          where l.kind=? and l.term=? and (?='' or r.source=?) and (?='' or r.id=?) order by r.id"""
            data = []
            for row, link in db.execute(
                sql,
                (
                    task,
                    uid if task == "augment" else name,
                    source,
                    source,
                    route_id,
                    route_id,
                ),
            ):
                c = json.loads(row)
                x = json.loads(link)
                if phase and phase != x.get("phase"):
                    continue
                data.append(dict(**summarize(c), match=x))
            data.sort(
                key=lambda x: (
                    not x["match"].get("focus"),
                    -x["match"].get("stats", {}).get("sample_count", 0),
                )
            )
            return packet(
                data,
                "仅反查明确关联。装备和弈子查攻略及阵容榜，分级棋盘另用 board。三件套按页面样本量展示，具体分区未单独核实，不作因果比较。",
                entity_id=uid,
                name=name,
                **({"external":augment_sources(uid, db_path)} if task == "augment" else {}),
            )
        if task == "handoff":
            if not key:
                raise ValueError("请输入打工弈子名、成装名或学院路线 ID")
            matches = []
            for c in rows(
                db, "select payload from route where source='academy' order by id"
            ):
                for p in c["early"]:
                    for item in dict.fromkeys(p["items"]):
                        if key not in (norm(p["unit"]), norm(item), norm(c["id"])):
                            continue
                        holders = list(
                            dict.fromkeys(
                                y["unit"] for y in c["final"] if item in y["items"]
                            )
                        )
                        if not holders:
                            continue
                        matches.append(
                            dict(
                                **summarize(c),
                                early_holder=p["unit"],
                                item=item,
                                final_candidates=holders,
                                stays=p["unit"] in c["units"],
                                same_holder=p["unit"] in holders,
                            )
                        )
            return packet(
                matches,
                "同一公开攻略的前后期持装交集。候选互斥，非作者转交指令。需另核当前持装、拆卸和换人代价。",
            )
        if task == "rank":
            field = {
                "top4": "top4_pct",
                "first": "win_pct",
                "avg": "avg_place",
                "count": "sample_count",
            }.get(metric)
            if not field:
                raise ValueError("metric 只支持 top4、first、avg、count")
            data = []
            for c in rows(
                db, "select payload from route where source='tftez' order by id"
            ):
                if key and not any(
                    key in norm(t)
                    for t in (c["id"], c["name"], c["style"], *c["units"])
                ):
                    continue
                data.append(
                    {
                        **summarize(c),
                        **take(c, "sample_count", "avg_place", "top4_pct", "win_pct"),
                    }
                )
            data.sort(key=lambda x: x[field], reverse=metric != "avg")
            return packet(
                data,
                "仅 TFTez 12 月 27 日成型阵容，站点默认铂金以上近三天，地区未确认。样本不可累加。",
                metric=field,
            )
        if task == "switch":
            data = rows(
                db, "select payload from reference where kind='pivot' order by id"
            )
            return packet(
                [x for x in data if key in (norm(x["id"]), norm(x["name"]))],
                "TFTez 同人同装及名单相似度。未计当前持装、等级、解锁和出售代价。",
                path="data/meta/reuse.json",
            )
        if task not in ("board", "route", "fit"):
            raise ValueError("未知任务")
        if task == "board" and source not in ("", "pivot", "notes"):
            raise ValueError("board 仅支持 pivot 和 notes")
        if task == "fit" and (level is None or not units):
            raise ValueError("fit 需要等级和已核实名单")
        if task == "fit" and (q or source not in ("", "pivot")):
            raise ValueError("fit 只比较 PivotTFT 同级路线，不接受关键词")
        known = set(units)
        bad = [u for u in known if not entity(db, "champions", u)]
        if bad:
            raise ValueError("未确认的弈子 " + ",".join(sorted(bad)))
        if task == "fit":
            if level < 4:
                return packet([], "该来源从四级开始，保留观察。")
            data = []
            for route, board in db.execute(
                "select r.payload,b.payload from board b join route r on r.id=b.route_id where r.source='pivot' and b.level=? order by r.id",
                (level,),
            ):
                c = json.loads(route)
                b = json.loads(board)
                hit = [u for u in b["units"] if u in known]
                if not hit:
                    continue
                missing = [u for u in b["units"] if u not in known]
                data.append(
                    dict(
                        **summarize(c),
                        shared=hit,
                        missing=missing,
                        check_unlock=conditions(db, missing),
                        guide_stage=b["stage"],
                    )
                )
            data.sort(
                key=lambda x: (
                    -len(x["shared"]),
                    len(x["missing"]),
                    len(x["check_unlock"]),
                    bool(x.get("focus_ids")),
                )
            )
            return packet(
                data,
                "按同级不同弈子交集降序，缺牌、待核解锁更少者在前。含备战席，未计星级、装备、费用或强化是否生效。并列非优劣。",
            )
        if not key:
            raise ValueError("请指定路线、棋盘 ID 或关键词")
        data = []
        if task == "board" and key.startswith("pivot:") and "@" in key:
            key, _, lv = key.partition("@")
            if not lv.isdigit() or (level is not None and level != int(lv)):
                raise ValueError("棋盘等级不一致")
            level = int(lv)
        if task == "board" and source in ("", "notes"):
            for payload, rid in db.execute(
                "select payload,route_id from board where route_id like 'notes:%' and (? is null or level=?) order by id",
                (level, level),
            ):
                x = json.loads(payload)
                if key not in (norm(rid), norm(x["id"])) and key not in norm(
                    x["name"] + x["variant"]
                ):
                    continue
                x.update(
                    source="notes",
                    route_id=rid,
                    roles=ref(db, "roles", x["id"]),
                    check_unlock=conditions(db, x["units"], known),
                )
                data.append(x)
        for row in rows(
            db,
            "select payload from route where (?='' or source=?) order by id",
            source,
            source,
        ):
            if (
                not any(key in norm(row.get(k)) for k in ("id", "name", "name_en"))
                and q not in row["units"]
            ):
                continue
            if task == "board":
                if row["source"] != "pivot":
                    continue
                b = step(
                    db, row, level if level is not None else row["final_level"], known
                )
                if b:
                    data.append(b)
            else:
                x = summarize(row)
                if key == norm(row["id"]):
                    x = row.copy()
                    for field in ("augments", "special"):
                        if field in x:
                            x[field] = [
                                dict(
                                    id=i,
                                    name=db.execute(
                                        "select name from entity where kind='augments' and id=?",
                                        (i,),
                                    ).fetchone()[0],
                                )
                                for i in x[field]
                            ]
                else:
                    x.update(
                        take(
                            row,
                            "early_units",
                            "openers",
                            "stats",
                            "avg_place",
                            "sample_count",
                            "top4_pct",
                            "win_pct",
                        )
                    )
                data.append(x)
        data.sort(key=lambda x: (key != norm(x["name"]), key not in norm(x["name"])))
        exact = [x for x in data if key == norm(x["id"])]
        return packet(
            exact or data,
            "关键词列候选，精确 ID 取详情。Pivot 按攻略逐级差集，未指定等级取成型级。Notes 按结算口径，战绩不跨站合并。装备和站位仅供复盘。",
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "task",
        choices="info entity route board fit unit gear item augment handoff rank switch project rules".split(),
    )
    p.add_argument("q", nargs="?", default="")
    for flag in ("source", "kind", "phase"):
        p.add_argument("--" + flag, default="")
    p.add_argument("--metric", default="top4")
    p.add_argument("--route-id", default="")
    p.add_argument("--units", nargs="+", default=[])
    p.add_argument("--level", type=int)
    p.add_argument("--limit", type=int, default=3)
    p.add_argument("--patch", default="19.2b")
    p.add_argument("--mode", default="normal")
    try:
        print(json.dumps(query(**vars(p.parse_args())), ensure_ascii=False, indent=2))
    except (ValueError, sqlite3.Error) as e:
        p.error(str(e))
