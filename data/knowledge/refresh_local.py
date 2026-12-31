"""Build a separate local archive from six public documents. No account or client."""

import argparse
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory
import time
import unicodedata

from bs4 import BeautifulSoup
import kb

HERE = Path(__file__).resolve().parent
TARGET = HERE / "tft_local.sqlite"
URLS = {
    "cd": "https://raw.communitydragon.org/latest/cdragon/tft/zh_cn.json",
    "meta": "https://metabot.gg/en/TFT/19/augments",
    "analytics": "https://tftanalytics.com/en/augments/tier-list",
    "ez": "https://tftez.gg/zh/comps/",
    "en": "https://raw.communitydragon.org/latest/cdragon/tft/en_us.json",
}
TIERS = {"Gold": "黄金", "Silver": "白银", "Prismatic": "棱彩"}


def pack(v):
    return json.dumps(v, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def require(ok, why):
    if not ok:
        raise ValueError(why)


def parse(blob):
    return BeautifulSoup(blob, "html.parser")


def acquire(cache):
    raw = {}
    sources = []
    urls = dict(URLS)
    import requests

    for key in [*URLS, "shared"]:
        if key == "shared":
            page = json.loads(
                parse(raw["ez"]).select_one('script[type="application/json"]').string
            )
            path = page["shared"]
            require(re.fullmatch(r"/assets/[\w.-]+\.json", path), "榜单数据链接变化")
            urls[key] = "https://tftez.gg" + path
        if cache:
            file = cache / key
            body = file.read_bytes()
            when = datetime.fromtimestamp(file.stat().st_mtime, timezone.utc)
        else:
            if key in ("en", "shared"):
                time.sleep(1.05)
            r = requests.get(urls[key], timeout=(8, 35))
            r.raise_for_status()
            body = r.content
            when = datetime.now(timezone.utc)
        require(2000 < len(body) < 64000000, "来源返回异常大小")
        raw[key] = body.decode("utf-8-sig")
        sources.append(
            (
                key,
                urls[key],
                when.isoformat(timespec="seconds"),
                len(body),
                hashlib.sha256(body).hexdigest(),
            )
        )
    return raw, page, sources


def normalize(name):
    return "".join(
        c
        for c in unicodedata.normalize("NFKC", name).casefold()
        if c.isalnum() or c == "+"
    )


def insert_base(db, raw):
    for lang in ("cd", "en"):
        doc = json.loads(raw[lang])
        require(
            "19" in doc["sets"]
            and any(x["mutator"] == "TFTSet19" for x in doc["setData"]),
            "缺少 S19 标准数据",
        )
        locale = "zh_CN" if lang == "cd" else "en_US"
        for kind, season, rows in [("item", 0, doc["items"])] + [
            (k, int(n), r[k])
            for n, r in doc["sets"].items()
            for k in ("champions", "traits")
        ]:
            db.executemany(
                "insert into dragon values(?,?,?,?,?)",
                [(locale, season, kind, r.get("apiName"), pack(r)) for r in rows],
            )
        if lang == "cd":
            db.executemany(
                "insert into pool values(?,?,?,?)",
                [
                    (row["number"], row["mutator"], kind, uid)
                    for row in doc["setData"]
                    for kind in ("items", "augments")
                    for uid in row.get(kind) or []
                ],
            )


def insert_ez(db, raw, page):
    require(
        page["setData"]["set"] == "TFTSet19"
        and page["updated"].startswith("19.2b版本"),
        "TFTez 补丁变化，先复核版本，保留原库",
    )
    shared = json.loads(raw["shared"])
    for rank, row in enumerate(page["props"]["comps"], 1):
        rid = row["$c"]
        comp = shared["comps"][rid]
        stats = comp["stats"]
        require(
            len(stats["places"]) == 8
            and sum(stats["places"]) == stats["games"] > 0
            and abs(sum(stats["places"][:4]) / stats["games"] - stats["top4"]) < 0.001,
            "阵容样本统计不一致",
        )
        db.execute(
            "insert into comp_snapshot values(?,?,?,?,?,?,?,?)",
            (
                "tftez:" + rid,
                comp["name"],
                rank,
                stats["games"],
                stats["top4"],
                stats["avg"],
                page["updated"],
                pack(comp),
            ),
        )
    for kind in ["setData.units", "setData.traits", "setData.items", "augments"]:
        db.executemany(
            "insert into ez_entity values(?,?,?,?)",
            [(kind, k, v.get("name"), pack(v)) for k, v in shared[kind].items()],
        )


def insert_grades(db, raw):
    names = defaultdict(list)
    for uid, en, tier in db.execute(
        "select id,en,json_extract(payload,'$.tier') from entity where kind='augments'"
    ):
        if en:
            names[normalize(en), tier].append(uid)

    def add(source, name, tier, grade, avg=None, n=None, comp=None, stage=None):
        ids = names.get((normalize(name), TIERS.get(tier)), ())
        uid = ids[0] if len(ids) == 1 else None
        db.execute(
            "insert into augment_evidence values(?,?,?,?,?,?,?,?,?,?)",
            (source, uid, name, tier, grade, avg, n, comp, stage, URLS[source]),
        )

    page = parse(raw["meta"])
    require("Set 19" in page.title.text, "MetaBot 赛季变化")
    for row in page.select("tr"):
        cells = row.select("td")
        if len(cells) != 5:
            continue
        item = cells[0].select_one("span")
        label = cells[2].select_one("[data-tier]")
        if item and label:
            grade = label["data-tier"]
            require(grade in ("S", "A", "B", "C", "D"), "未知评级")
            add("meta", item.get_text(strip=True), cells[1].get_text(strip=True), grade)
    for row in page.select("tr"):
        cells = row.select("td")
        if len(cells) != 3 or not cells[1].find("a"):
            continue
        name = cells[0].get_text(" ", strip=True)
        candidates = [
            (v[0], tier)
            for (key, tier), v in names.items()
            if key == normalize(name) and len(v) == 1
        ]
        if len(candidates) == 1:
            uid, tier = candidates[0]
            db.execute(
                "insert into augment_evidence values(?,?,?,?,?,?,?,?,?,?)",
                (
                    "meta",
                    uid,
                    name,
                    tier,
                    None,
                    None,
                    None,
                    cells[1].get_text(strip=True),
                    cells[2].get_text(strip=True),
                    URLS["meta"],
                ),
            )
    page = parse(raw["analytics"])
    require(
        "19.2" in page.title.text and "Set 19" in page.title.text,
        "TFT Analytics 版本变化",
    )
    for sec in page.select("section[id^=rarity-]"):
        tier = sec.h2.get_text(strip=True).split()[0]
        for h in sec.select("h3"):
            grade = h.get_text(strip=True).split()[0]
            if grade not in ("S", "A", "B", "C", "D"):
                continue
            for li in h.find_next_sibling("ul").select("li"):
                metric = re.search(
                    r"Avg place\s+([\d.]+)\s*·\s*(\d+) comps?",
                    li.get_text(" ", strip=True),
                )
                count = re.search(r"(\d+) comps?\)", li.get_text(" ", strip=True))
                add(
                    "analytics",
                    li.strong.get_text(strip=True),
                    tier,
                    grade,
                    float(metric[1]) if metric else None,
                    int(count[1]) if count else None,
                )
    # If multiple rows in one tier match one ID, keep them for inspection only.
    db.execute(
        """update augment_evidence set uid=null where (source,uid) in
               (select source,uid from augment_evidence where grade is not null
               group by source,uid having count(*)>1) and grade is not null"""
    )


def build(cache=None, target=TARGET):
    raw, page, sources = acquire(cache)
    base = Path(kb.DB)
    require(target.resolve() != base.resolve(), "不能覆盖基础库")
    sources.append(
        (
            "base",
            base.name,
            datetime.fromtimestamp(base.stat().st_mtime, timezone.utc).isoformat(),
            base.stat().st_size,
            hashlib.sha256(base.read_bytes()).hexdigest(),
        )
    )
    sources.append(
        (
            "parser",
            "refresh_local.py",
            "",
            0,
            hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        )
    )
    with TemporaryDirectory(dir=target.parent, prefix=".knowledge-") as td:
        new = Path(td) / "candidate.sqlite"
        with closing(
            sqlite3.connect(Path(kb.DB).resolve().as_uri() + "?mode=ro", uri=True)
        ) as source, closing(sqlite3.connect(new)) as db:
            source.backup(db)
            db.executescript(
                """
              create table source_doc(id text primary key,url text,read_utc text,bytes int,sha256 text);
              create table dragon(locale text,season int,kind text,uid text,payload text);
              create index dragon_id on dragon(locale,kind,uid);
              create table pool(season int,variant text,kind text,uid text);
              create index pool_id on pool(variant,kind,uid);
              create table comp_snapshot(id text primary key,name text,position int unique,samples int,top4 real,avg real,updated text,payload text);
              create table ez_entity(kind text,uid text,name text,payload text,primary key(kind,uid));
              create table augment_evidence(source text,uid text,name_en text,tier text,grade text,avg_place real,comps int,related_comp text,round text,url text);
              create index by_augment on augment_evidence(uid,source);
            """
            )
            db.executemany("insert into source_doc values(?,?,?,?,?)", sources)
            insert_base(db, raw)
            insert_ez(db, raw, page)
            insert_grades(db, raw)
            counts = {
                t: db.execute("select count(*) from " + t).fetchone()[0]
                for t in (
                    "entity",
                    "board",
                    "route",
                    "relation",
                    "dragon",
                    "pool",
                    "comp_snapshot",
                    "ez_entity",
                    "augment_evidence",
                )
            }
            counts["matched_grades"] = db.execute(
                "select count(distinct uid) from augment_evidence where grade is not null"
            ).fetchone()[0]
            require(counts["matched_grades"] >= 300, "当前赛季匹配评级过少")
            for source, min_rows in [("meta", 100), ("analytics", 280)]:
                n = db.execute(
                    "select count(*) from augment_evidence where source=? and uid is not null and grade is not null",
                    (source,),
                ).fetchone()[0]
                require(n >= min_rows, f"{source} 有效评级仅 {n} 条，保留原库")
            require(
                counts["comp_snapshot"] >= 20 and counts["dragon"] > 8000,
                "资料不完整，保留原库",
            )
            # Rotating HTML IDs and ad markup do not constitute a new dataset.
            h = hashlib.sha256()
            for table in ("comp_snapshot", "ez_entity", "augment_evidence"):
                for row in db.execute("select * from " + table + " order by rowid"):
                    h.update(pack(row).encode("utf8"))
            for key, _, _, _, digest in sources:
                if key in ("base", "cd", "en"):
                    h.update(digest.encode("ascii"))
            fingerprint = h.hexdigest()
            db.execute(
                "insert into source_doc values(?,?,?,?,?)",
                ("content", "parsed-v1", "", 0, fingerprint),
            )
            db.commit()
            require(
                db.execute("pragma integrity_check").fetchone() == ("ok",), "完整性失败"
            )
        if target.exists():
            with closing(
                sqlite3.connect(target.resolve().as_uri() + "?mode=ro", uri=True)
            ) as old:
                prev = old.execute(
                    "select id,sha256 from source_doc order by id"
                ).fetchall()
                if dict(prev).get("content") == fingerprint and old.execute(
                    "pragma quick_check"
                ).fetchone() == ("ok",):
                    return counts, "unchanged"
                if cache:
                    dates = dict(old.execute("select id,read_utc from source_doc"))
                    for key, _, observed, _, checksum in sources:
                        if (
                            key in URLS
                            and dict(prev).get(key) != checksum
                            and dates.get(key)
                        ):
                            require(
                                datetime.fromisoformat(observed)
                                >= datetime.fromisoformat(dates[key]),
                                "缓存旧于本地快照，拒绝降级",
                            )
                stamp = old.execute(
                    "select max(updated) from comp_snapshot"
                ).fetchone()[0]
                require(page["updated"] >= stamp, "禁止用更旧榜单覆盖本地库")
            previous = target.with_suffix(".previous.sqlite")
            import shutil

            shutil.copyfile(target, Path(td) / "previous.sqlite")
            os.replace(Path(td) / "previous.sqlite", previous)
        os.replace(new, target)
        return counts, "published"


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--cache", type=Path, help="已有六个公开原始文件的目录，离线重建")
    print(build(cli.parse_args().cache))
    from orders.review_catalog import run

    run()
