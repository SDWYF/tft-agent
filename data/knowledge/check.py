"""End-to-end offline evidence checks and bounded replay on the original normal log."""

import hashlib
import json
import sqlite3
import sys
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from contextlib import closing
from time import perf_counter
from statistics import median

D = Path(__file__).resolve().parent
ROOT = D.parents[1]
sys.path.insert(0, str(ROOT))
from kb import query, DB  # noqa: E402


def read(p):
    return json.loads(p.read_text(encoding="utf-8"))


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def save(name, data):
    (D / name).write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def verify():
    if not __debug__:
        raise RuntimeError("请使用普通模式运行检查")
    m = read(D / "manifest.json")
    assert sha(DB) == m["sqlite_sha256"] and all(
        sha(ROOT / k) == v for k, v in m["inputs"].items()
    )
    with closing(sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True)) as db:
        assert db.execute("pragma integrity_check").fetchone() == ("ok",)
        assert not db.execute("pragma foreign_key_check").fetchall()
        facts = read(D / "guides.json")
        us = {
            n: json.loads(x)
            for n, x in db.execute(
                "select name,payload from entity where kind='champions'"
            )
        }
        aids = {i for (i,) in db.execute("select id from entity where kind='augments'")}
        assert db.execute("select count(*) from entity").fetchone() == (702,)
        assert db.execute("select count(*) from board").fetchone() == (628,)
        assert {
            i for (i,) in db.execute("select term from relation where kind='augment'")
        } <= aids
        assert {
            i for (i,) in db.execute("select id from route where source='academy'")
        } == {g["id"] for g in facts["academy"]}
        assert all(
            not query("route", row[0])["total"]
            for row in facts["issues"]
            if "isPublic" in row[1]
        )
        assert not db.execute(
            "select id from route where payload like '%CHANGEME%'"
        ).fetchall()
        steps = 0
        for c in facts["pivot"]:
            assert (
                len(c["builds"]) == 3 and c["stats"] and c["stats"]["sample_count"] > 0
            )
            for lv, b in c["boards"].items():
                pos = b["positions"]
                assert sum(us[n]["slots"] for n in pos) == int(lv)
                assert all(
                    re.fullmatch("r[1-4]c[1-7]", v) for v in pos.values()
                ) and len(set(pos.values())) == len(pos)
                result = query("board", c["id"] + "@" + lv)["results"][0]
                assert result["positions"] == pos and result["forms"] == b["forms"]
                if str(int(lv) + 1) in c["boards"]:
                    nxt = result["next"]
                    assert set(pos).difference(nxt["leave"]).union(nxt["add"]) == set(
                        c["boards"][str(int(lv) + 1)]["positions"]
                    )
                    steps += 1
                else:
                    assert "next" not in result
        notes = read(D.parent / "meta/boards.json")["boards"]
        for b in notes:
            stored = json.loads(
                db.execute(
                    "select payload from board where id=?", (b["id"],)
                ).fetchone()[0]
            )
            assert b == stored
        assert len(notes) == 274 and steps == 303
        for k in ("unit", "gear", "item", "augment"):
            key = db.execute(
                "select term from relation where kind=? limit 1", (k,)
            ).fetchone()[0]
            assert query(k, key)["total"]
        assert db.execute(
            "select count(*) from reference where kind='project'"
        ).fetchone() == (23,)
    assert (
        query("rank", metric="first")["results"][0]["name"].replace(" ", "")
        == "护卫贾克斯"
    )
    assert (
        query("rank", metric="top4")["results"][0]["name"].replace(" ", "")
        == "主宰艾希"
    )
    assert len(query("handoff", "academy:set-19-jazz-pentakill")["results"]) == 2
    assert query("info")["results"][0] == m["counts"]
    assert query("entity", "离子火花")["total"] == 2
    assert len(query("augment", "盲盒")["choices"]) == 3
    assert query("entity", "盲盒", kind="augments")["total"] == 3
    assert query("rules", "3-2", level=6)["results"][0]["shop_pct_1_to_5"] == [
        30,
        40,
        25,
        5,
        0,
    ]
    assert query("project", "史密奇")["results"][0]["id"] == "tft-smeech-unlocker"
    assert query("route", "pivot:classical-jhin")["results"][0]["augments"][0]["name"]
    assert (
        query("switch", "花式射手薇恩")["results"][0]["nearest"][0]["same_gear_slots"]
        == 5
    )
    assert query("board", "奇亚娜", source="notes", level=6)["results"][0]["roles"]
    assert (
        query("gear", "薇恩", route_id="pivot:trickshot-vayne", phase="三件套统计")[
            "total"
        ]
        == 3
    )
    assert (
        query("board", "pivot:k-da-akali-reroll", level=6)["results"][0]["forms"][
            "萨勒芬妮"
        ]
        == "Seraphine (Rising Star)"
    )
    assert not query("board", "pivot:trickshot-vayne", level=3)["total"]
    assert not query("route", "no_such_route")["total"]
    assert not query("fit", level=2, units=["薇恩"])["total"]
    for task, kw in [
        ("info", dict(mode="trial")),
        ("info", dict(patch="19.3")),
        ("fit", dict(level=4, units=["?"])),
        ("fit", dict(level=True, units=["烬"])),
        ("gear", dict(limit=40)),
        ("board", dict(q="pivot:classical-jhin@8", level=5)),
    ]:
        try:
            query(task, **kw)
        except ValueError:
            continue
        raise AssertionError(kw)
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert all(
            pool.map(lambda _: query("augment", "狂斧渐强音")["total"] == 2, range(24))
        )
    log = ROOT / "work/trials/normal01/events.jsonl"
    lines = log.read_text(encoding="utf-8").splitlines()
    counts = Counter()
    seen = set()
    replay = []
    elapsed = []
    for i, line in enumerate(lines, 1):
        x = json.loads(line)
        level = x["obs"].get("level")
        if type(level) is not int:
            counts["no_level"] += 1
            continue
        if not 4 <= level <= 10:
            counts["outside_levels"] += 1
            continue
        units = [p["name"] for p in x["roster"].values()]
        if not units or not set(units) <= us.keys():
            counts["unknown_roster"] += 1
            continue
        seen.add((level, tuple(sorted(set(units)))))
        start = perf_counter()
        result = query("fit", level=level, units=units)["results"]
        elapsed.append((perf_counter() - start) * 1000)
        best = result[0] if result else {}
        shared = len(best.get("shared", []))
        counts["queried"] += 1
        counts["three_shared"] += int(shared >= 3)
        counts["four_shared"] += int(shared >= 4)
        replay.append(
            dict(
                line=i, level=level, stage=x["obs"].get("stage"), units=units, best=best
            )
        )
        if i == 160:
            assert (
                best["id"] == "pivot:classical-jhin"
                and shared == 4
                and best["missing"] == ["莎弥拉"]
            )
            sample = dict(
                line=i,
                units=units,
                result=result,
                board=query("board", best["id"], level=level, units=units),
            )
    assert len(lines) == sum(
        counts[k] for k in ("queried", "unknown_roster", "outside_levels", "no_level")
    )
    summary = dict(
        status="pass",
        sqlite_sha256=sha(DB),
        pivot_boards=354,
        adjacent_pairs=steps,
        notes_boards=len(notes),
        readers=4,
        concurrent_calls=24,
        log=str(log.relative_to(ROOT)),
        log_sha256=sha(log),
        lines=len(lines),
        unique_level_roster=len(seen),
        distinct_shared_histogram=dict(
            Counter(
                {
                    (x["level"], tuple(sorted(set(x["units"])))): len(
                        x["best"].get("shared", [])
                    )
                    for x in replay
                }.values()
            )
        ),
        **counts,
        median_fit_ms=round(median(elapsed), 3),
        max_fit_ms=round(max(elapsed), 3),
        note="历史单局，按行读取当前等级和持牌，未补后帧，无胜负评估。单进程调用含每次开关库，不含 Python 启动。",
    )
    save("check.json", summary)
    save("replay.json", replay)
    save(
        "examples.json",
        dict(
            replay=sample,
            gear=query("handoff", "academy:set-19-jazz-pentakill"),
            augment=query("augment", "狂斧渐强音"),
            unit=query("entity", "狂斧渐强音"),
            switch=query("switch", "花式射手薇恩"),
            upgrade=query("board", "pivot:trickshot-vayne", level=6),
            items=query(
                "gear", "薇恩", route_id="pivot:trickshot-vayne", phase="三件套统计"
            ),
        ),
    )
    print(summary)


if __name__ == "__main__":
    verify()
