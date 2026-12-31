"""Build a standalone read-only snapshot from local records. No network dependencies."""

import sqlite3
import json
import hashlib
import sys
from pathlib import Path
from catalog import cards

D = Path(__file__).resolve().parent
ROOT = D.parents[1]
sys.path.insert(0, str(ROOT))
import tft  # noqa: E402


def js(x):
    return json.dumps(x, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def check(ok, note):
    if not ok:
        raise ValueError(note)


def build(db):
    meta = {
        name: tft.read("meta/" + name + ".json")
        for name in ("comps", "boards", "roles", "reuse")
    }
    ex = tft.read("knowledge/guides.json")
    for x in [*meta.values(), ex]:
        check((x["set"], x["patch"]) == (19, "19.2b"), "版本不一致")
    check(
        tft.read("season/validation.json")["season"] == "S19"
        and tft.guide()["set"] == 19,
        "赛季不一致",
    )
    db.executescript("""
 PRAGMA foreign_keys=ON;
 CREATE TABLE manifest(payload TEXT NOT NULL);
 CREATE TABLE entity(kind TEXT,id TEXT,name TEXT,en TEXT,payload TEXT,PRIMARY KEY(kind,id));
 CREATE INDEX names ON entity(kind,name);
 CREATE TABLE route(id TEXT PRIMARY KEY,source TEXT,name TEXT,url TEXT,payload TEXT);
 CREATE TABLE board(id TEXT PRIMARY KEY,route_id TEXT REFERENCES route,level INTEGER,payload TEXT);
 CREATE INDEX levels ON board(level,route_id);
 CREATE TABLE relation(kind TEXT,term TEXT,route_id TEXT REFERENCES route,payload TEXT);
 CREATE INDEX reverse ON relation(kind,term,route_id);
 CREATE TABLE reference(kind TEXT,id TEXT,payload TEXT,PRIMARY KEY(kind,id));
 """)
    for kind in tft.TYPES:
        for obj in tft.season(kind):
            row = next(
                x
                for x in tft.matches(obj["id"], kind, 20)["results"]
                if x["id"] == obj["id"]
            )
            db.execute(
                "insert into entity values(?,?,?,?,?)",
                (kind, obj["id"], obj["name"], obj.get("name_en"), js(row)),
            )
    U = {x["name"]: x for x in tft.season("champions")}
    ITEMS = {x["name"] for x in tft.season("items")}
    A = {x["id"]: x["name"] for x in tft.season("augments")}

    def ref(kind, key, r):
        db.execute("insert into reference values(?,?,?)", (kind, key, js(r)))

    for p in cards(tft.read("../research/projects/index.json")["projects"]):
        ref("project", p["id"], p)
    for topic in tft.guide()["topics"]:
        ref("rules", topic["title"], topic)
    for name, content in [
        ("economic", tft.guide()["economy"]),
        ("tables", tft.tab()),
        ("changes", tft.changes()),
        ("sources", tft.read("rules/snapshot/sources.json")),
    ]:
        ref("baseline", name, content)
    for x in meta["reuse"]["groups"]:
        ref("pivot", x["id"], x)
    for k in meta["roles"]["cards"]:
        ref("roles", k["board_id"], k)

    def board(bid, rid, level, row):
        check(set(row["units"]) <= U.keys(), bid)
        db.execute("insert into board values(?,?,?,?)", (bid, rid, level, js(row)))

    def route(c):
        rid = c["id"]

        def link(kind, term, obj):
            db.execute(
                "insert into relation values(?,?,?,?)", (kind, term, rid, js(obj))
            )

        def loadout(k, u, eq, **extra):
            check(u in U and set(eq) <= ITEMS, (rid, u, eq))
            if not eq:
                return
            link("gear", u, dict(phase=k, items=eq, **extra))
            for i in dict.fromkeys(eq):
                link(
                    "item",
                    i,
                    dict(phase=k, unit=u, count=eq.count(i), items=eq, **extra),
                )

        check(set(c["units"]) <= U.keys(), rid)
        db.execute(
            "insert into route values(?,?,?,?,?)",
            (rid, c["source"], c["name"], c["url"], js(c)),
        )
        for u in dict.fromkeys(c["units"]):
            link("unit", u, {})
        for u, eq in c.get("items", {}).items():
            loadout("成型推荐", u, eq)
        for p in c.get("early", []):
            loadout("过渡", p["unit"], p["items"])
        for p in c.get("alternatives", []):
            loadout("备选单品", p["unit"], p["items"])
        for p in c.get("builds", []):
            check(
                len(p["items"]) == 3
                and p["sample_count"] > 0
                and 0 <= p["top4_pct"] <= 100
                and 1 <= p["avg_place"] <= 8,
                rid,
            )
            loadout(
                "三件套统计",
                p["unit"],
                p["items"],
                stats={k: p[k] for k in ("sample_count", "avg_place", "top4_pct")},
            )
        for i in dict.fromkeys(c.get("augments", []) + c.get("special", [])):
            link("augment", i, dict(name=A[i], focus=i in c["special"]))

    ac = {x["id"]: x for x in ex["academy"]}
    for c in meta["comps"]["comps"]:
        if c["source"] == "tftez":
            # Keep undocumented position and emblem codes only in the original snapshot.
            c = {
                k: v for k, v in c.items() if k not in ("positions_raw", "emblems_raw")
            }
        if c["source"] == "academy":
            if c["id"] not in ac:
                continue
            c = {**c, **ac[c["id"]]}
            c["items"] = {p["unit"]: p["items"] for p in c["final"] if p["items"]}
            c["target_stars"] = {p["unit"]: p["stars"] for p in c["final"]}
            if len(set(c["units"])) != len(c["units"]):
                c["warning"] = "原攻略成型名单有重复弈子，按原记录复核"
            if c["main_id"] not in c["unit_ids"]:
                c["warning"] = "原攻略主角是道具，不视为可买弈子"
        route(c)
    for c in ex["pivot"]:
        c = c.copy()
        stages = c.pop("boards")
        route(c)
        for lv, x in stages.items():
            us = list(x["positions"])
            check(
                sum(U[u]["slots"] for u in us) == int(lv)
                and len(set(x["positions"].values())) == len(us),
                [c["id"], lv],
            )
            board(c["id"] + "@" + lv, c["id"], int(lv), dict(units=us, **x))
    seen = set()
    for b in meta["boards"]["boards"]:
        rid = "notes:" + b["group_id"]
        if rid not in seen:
            route(
                dict(
                    id=rid,
                    name=b["name"],
                    url=b["url"].split("?")[0],
                    source="notes",
                    units=[],
                )
            )
            seen.add(rid)
        board(b["id"], rid, b["population"], b)
    check(not db.execute("pragma foreign_key_check").fetchall(), "外键检查失败")
    check(db.execute("pragma integrity_check").fetchone()[0] == "ok", "完整性检查失败")
    counts = {}
    for table, field in (
        ("entity", "kind"),
        ("route", "source"),
        ("relation", "kind"),
        ("reference", "kind"),
    ):
        counts[table] = dict(
            db.execute(f"select {field},count(*) from {table} group by {field}")
        )
    counts["boards"] = dict(
        db.execute(
            "select source,count(*) from board b join route r on b.route_id=r.id group by source"
        )
    )
    counts["gear_phases"] = dict(
        db.execute(
            "select json_extract(payload,'$.phase'),count(*) from relation where kind='gear' group by 1"
        )
    )
    counts["distinct_augments"] = db.execute(
        "select count(distinct term) from relation where kind='augment'"
    ).fetchone()[0]
    counts["edges"] = sum(len(g["nearest"]) for g in meta["reuse"]["groups"])
    counts["levels"] = dict(
        db.execute(
            "select level,count(*) from board where route_id like 'pivot:%' group by level"
        )
    )
    files = (
        ["data/season/normalized/" + k + ".json" for k in tft.TYPES]
        + ["data/meta/" + k + ".json" for k in meta]
        + [
            "data/knowledge/guides.json",
            "data/rules/knowledge.json",
            "research/projects/index.json",
            "data/knowledge/catalog.py",
            "data/knowledge/build.py",
            "tft.py",
        ]
        + [
            "data/rules/snapshot/" + k + ".json"
            for k in ["sources", "tables", "patch_changes"]
        ]
    )
    manifest = dict(
        schema=1,
        set=19,
        patch="19.2b",
        mode="PC标准模式离线参考",
        season_patch="腾讯16.24 / Riot 16.24.1",
        rules_patch=tft.guide()["patch"],
        collected="2026-12-29 至 12-30（本机）",
        counts=counts,
        inputs={f: hashlib.sha256((ROOT / f).read_bytes()).hexdigest() for f in files},
    )
    db.execute("insert into manifest values(?)", (js(manifest),))
    return manifest


if __name__ == "__main__":
    db = sqlite3.connect(":memory:")
    manifest = build(db)
    db.commit()
    image = db.serialize()
    db.close()
    manifest["sqlite_sha256"] = hashlib.sha256(image).hexdigest()
    print(manifest["counts"])
    for name, data in [
        ("s19.sqlite", image),
        (
            "manifest.json",
            (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
        ),
    ]:
        tmp = D / (name + ".tmp")
        with tmp.open("xb") as f:
            f.write(data)
        tmp.replace(D / name)
