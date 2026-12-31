"""Offline extraction of selected S19 facts only from a local collection in work/route_study."""

from pathlib import Path
from datetime import datetime, timezone
import json
import hashlib
import re
from bs4 import BeautifulSoup

D = Path(__file__).resolve().parent
CACHE = D.parents[1] / "work/route_study"


def load(p):
    return json.loads(p.read_text(encoding="utf-8"))


def table(kind):
    return load(D.parent / "season/normalized" / (kind + ".json"))


U, ITEMS, A, T = map(table, ("champions", "items", "augments", "traits"))
units = {x["id"]: x["name"] for x in U}
items = {x["id"]: x["name"] for x in ITEMS}
augments = {x["id"]: x["name"] for x in A}
names = {x["name_en"]: x["name"] for x in U}
gear = {x["name_en"]: x["name"] for x in ITEMS}
slots = {x["name"]: x["slots"] for x in U}
files = []
issues = []


def check(cond, note):
    if not cond:
        raise ValueError(note)


def page(key, url):
    p = CACHE / key
    raw = p.read_bytes()
    files.append(
        dict(
            url=url,
            read_utc=datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).isoformat(
                timespec="seconds"
            ),
            sha256=hashlib.sha256(raw).hexdigest(),
        )
    )
    return BeautifulSoup(raw.decode("utf-8"), "html.parser")


def pivot():
    base = "https://www.pivottft.com"
    listing = page("list", base + "/comps/")
    check("Set 19" in listing.title.text and "19.2b" in listing.title.text, "版本变动")
    links = dict.fromkeys(
        a["href"]
        for a in listing.select("a[href]")
        if re.fullmatch(r"/comps/[\w-]+/", a["href"])
    )
    for path in links:
        slug = path.split("/")[2]
        s = page(slug + ".html", base + path)
        meta = [q.get_text(strip=True) for q in s.select(".comp-meta span")]
        check("Patch 19.2b" in meta and s.article["data-slug"] == slug, slug)
        level = int(next(x.split()[-1] for x in meta if x.startswith("Level ")))
        title = s.select_one(".cg-name").text
        zh = title.removesuffix(" Reroll")
        for t in sorted(T, key=lambda x: -len(x["name_en"])):
            if zh.startswith(t["name_en"] + " "):
                last = zh[len(t["name_en"]) + 1 :]
                if last == "Akali":
                    last += " (" + t["name_en"] + ")"
                zh = t["name"] + " " + names[last]
                break
        check(zh != title.removesuffix(" Reroll"), title)
        stages = {
            x.select_one("[data-cg-level]")["data-cg-level"]: x.select_one(
                ".cg-step-stage"
            ).text.removeprefix("at ")
            for x in s.select(".cg-step")
            if x.select_one(".cg-step-stage")
        }
        boards = {}
        for node in s.select("[data-cg-board]"):
            lv = node["data-cg-board"]
            rows = node.select(".hex-row")
            check(
                len(rows) == 4 and all(len(r.select(".hex-cell")) == 7 for r in rows),
                slug,
            )
            pos = {}
            forms = {}
            for r, row in enumerate(rows, 1):
                for c, q in enumerate(row.select(".hex-cell"), 1):
                    if "is-unit" not in q["class"]:
                        continue
                    en = q.select_one(".hex-face img")["alt"]
                    u = names[en]
                    check(u not in pos, (slug, lv, u))
                    pos[u] = f"r{r}c{c}"
                    label = q["title"].split(",")[0]
                    if label != en:
                        forms[u] = label
            check(
                sum(slots[u] for u in pos) == (level if lv == "final" else int(lv)),
                (slug, lv, pos),
            )
            boards[lv] = dict(positions=pos, forms=forms, stage=stages.get(lv))
        final = boards.pop("final")
        check(
            final["positions"] == boards[str(level)]["positions"]
            and final["forms"] == boards[str(level)]["forms"],
            (slug, "final"),
        )
        check(list(map(int, boards)) == list(range(4, 4 + len(boards))), slug)

        def icons(q, css, mapper):
            return [mapper[x["alt"]] for x in q.select(css)]

        equipment = {}
        carries = []
        stars = {}
        for row in s.select(".units .unit-row"):
            u = names[row.select_one(".unit-face img")["alt"]]
            if row.select_one(".is-carry"):
                carries.append(u)
            equipment[u] = icons(row, ".unit-row-items img", gear)
            if row.select_one(".stars"):
                stars[u] = int(row.select_one(".stars")["aria-label"].split()[0])
        check(set(equipment) <= final["positions"].keys(), (slug, equipment))

        def augs(css):
            return [q["href"].split("#")[1] for q in s.select(css)]

        recommended = augs(".cg-aug-name")
        special = augs(".augs a")
        check(set(special + recommended) <= augments.keys(), slug)
        m = s.select_one(".cg-data")
        stats = None
        if m:
            match = re.search(
                r"([\d.]+) avg place (\d+)% top 4 ([\d,]+) Emerald\+ games",
                m.get_text(" ", strip=True),
            )
            if match:
                stats = dict(
                    avg_place=float(match[1]),
                    top4_pct=int(match[2]),
                    sample_count=int(match[3].replace(",", "")),
                    scope="PivotTFT 翡翠以上阵容统计，页面舍入，非分级棋盘战绩",
                )
            else:
                issues.append([slug, "统计字段未匹配"])
        builds = []
        for ul in s.select(".cg-databuilds"):
            heading = ul.find_previous("h3").get_text(" ", strip=True)
            who = heading.removeprefix("Best full builds on ").removesuffix(
                " in our games"
            )
            if who not in names:
                issues.append([slug, "未关联三件套", heading])
                continue
            for row in ul.select("li"):
                m = re.search(
                    r"([\d.]+) avg · (\d+)% top 4 · ([\d,]+) games",
                    row.get_text(" ", strip=True),
                )
                if not m:
                    issues.append([slug, "未匹配三件套"])
                    continue
                builds.append(
                    dict(
                        unit=names[who],
                        items=icons(row, ".cg-db-items img", gear),
                        avg_place=float(m[1]),
                        top4_pct=int(m[2]),
                        sample_count=int(m[3].replace(",", "")),
                    )
                )
        yield dict(
            id="pivot:" + slug,
            name=zh,
            name_en=title,
            source="pivot",
            url=base + path,
            style={"Fast 8": "速8", "Fast 9": "速9", "Reroll": "追三"}[meta[-4]],
            tier=s.select_one(".cg-tier").text,
            final_level=level,
            units=list(final["positions"]),
            openers=icons(s, ".early img", names),
            carries=carries,
            items=equipment,
            target_stars=stars,
            order=icons(s, ".io-ic img", gear),
            augments=recommended,
            special=special,
            boards=boards,
            stats=stats,
            builds=builds,
        )


def academy():
    s = page("academy", "https://tftacademy.com/tierlist/comps")
    check("Set 19" in s.title.text and "Patch 19.2b" in s.title.text, "academy")
    g = json.loads(
        json.loads(s.select_one('script[type="application/json"]').string)["body"]
    )["guides"]
    old = {
        x["id"]: x
        for x in load(D.parent / "meta/comps.json")["comps"]
        if x["source"] == "academy"
    }
    for x in g:
        key = "academy:" + x["compSlug"]
        check(x["set"] == 19, key)
        if x["isPublic"] is not True:
            issues.append([key, "isPublic 未标为真，未收录"])
            continue

        def piece(p):
            u = p["apiName"]
            if u not in units:
                check(
                    u
                    in {
                        "TFT19_Ukelele",
                        "TFT19_Demonvision_InfernalIdol",
                        "TFT19_Maracas",
                    },
                    u,
                )
                return None
            eq = []
            for i in p["items"]:
                if i == "TFT_Emblem_CHANGEME":
                    issues.append([key, "忽略占位纹章", u])
                    continue
                eq.append(items[i])
            return dict(unit=units[u], items=eq, stars=p["stars"])

        def group(k):
            return [p for y in x[k] if (p := piece(y))]

        def swap(k):
            for y in x[k]:
                if not (p := piece(y)):
                    continue
                prev = []
                for i in y["predecessors"]:
                    if re.fullmatch("TFT_Flex_Lv(7|8|9|10)", i):
                        prev.append(i)
                    else:
                        prev.append(units[i])
                yield dict(unit=p["unit"], predecessors=prev)

        early, final = group("earlyComp"), group("finalComp")
        c = old[key]
        check(
            c["units"] == [p["unit"] for p in final]
            and c["early_units"] == [p["unit"] for p in early],
            key,
        )
        if c["updated"] != x["updated"]:
            issues.append([key, "来源时间变化，以新采的攻略字段为准，旧库保留"])
        main = x.get("mainAugment")
        special = [main["apiName"]] if main and not main["disabled"] else []
        recommended = [i["apiName"] for i in x["augments"] if not i["disabled"]]
        check(set(special + recommended) <= augments.keys(), key)
        yield dict(
            id=key,
            updated=x["updated"],
            early=early,
            final=final,
            alternatives=group("altBuilds"),
            carousel=[items[y["apiName"]] for y in x["carousel"]],
            augments=recommended,
            special=special,
            cap=list(swap("maxCap")),
            level_up=list(swap("levelUpUnits")),
        )


if __name__ == "__main__":
    data = dict(
        set=19,
        patch="19.2b",
        pivot=list(pivot()),
        academy=list(academy()),
        issues=issues,
        files=files,
    )
    check(len(data["pivot"]) == 51 and len(data["academy"]) == 50, "来源数量变动")
    print(len(files), issues[:12])
    (D / "guides.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
