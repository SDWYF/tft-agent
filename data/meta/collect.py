"""S19 offline meta facts. Run with no options to validate. Network requires --refresh."""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import hashlib
import json
import re
from pathlib import Path
from urllib.parse import urljoin

ROOT = Path(__file__).resolve().parent
URL = {
    "tftez": "https://tftez.gg/zh/comps/",
    "tactics": "https://tactics.tools/team-compositions",
    "tftacademy": "https://tftacademy.com/tierlist/comps",
    "notesdata": "https://tftnotes.com/ai/guides.json",
}
STYLES = {"lvl 5":"5级追三","lvl 6":"6级追三","lvl 7":"7级追三","Fast 8":"速8","Fast 9":"速9","Standard":"常规运营",
          "Level 5 Reroll":"5级追三","Level 6 Reroll":"6级追三","Level 7 Reroll":"7级追三",
          "Fast Level 8":"速8","Fast Level 9":"速9","1-Cost Reroll":"1费追三","2-Cost Reroll":"2费追三",
          "3-Cost Reroll":"3费追三","4-Cost Fast 8":"4费速8"}
PROPS = {"TFT19_Demonvision_InfernalIdol", "TFT19_Maracas", "TFT19_Ukelele"}
FORMS = {"DA_AkaliKDA19":"阿卡丽（K/DA）","DA_Akali_TrueDamage19":"阿卡丽（真实伤害）",
         "akali-kda":"阿卡丽（K/DA）","akali-true-damage":"阿卡丽（真实伤害）"}


def require(ok, note):
    if not ok:
        raise ValueError(note)


def encode(d):
    return (json.dumps(d, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode("utf-8")


def read_inputs(cache=None):
    from bs4 import BeautifulSoup
    log = {}
    def get(key, url):
        if cache:
            path = cache / (key + ".html")
            body = path.read_text(encoding="utf-8")
            t = dt.datetime.fromtimestamp(path.stat().st_mtime, dt.timezone.utc)
        else:
            import requests
            r = requests.get(url, timeout=(8, 25))
            r.raise_for_status()
            body = r.content.decode("utf-8").replace("\r\n","\n")
            t = dt.datetime.now(dt.timezone.utc)
        require(body and not body.startswith("\ufeff"), "来源非 UTF-8 无 BOM 或空内容 " + key)
        log[key] = {"url":url, "read_utc":t.isoformat(timespec="seconds"),
                    "text_sha256":hashlib.sha256(body.encode("utf-8")).hexdigest()}
        return body
    def page(key):
        s = BeautifulSoup(get(key, URL[key]), "html.parser")
        return s, json.loads(s.select_one('script[type="application/json"]').string)
    es, e = page("tftez")
    require(e["setData"]["set"] == "TFTSet19" and e["locale"] == "zh", "拒绝导入非 S19 中文阵容")
    patch = re.search(r"(19\.\d+[a-z]?)版本", e["updated"]).group(1)
    def asset(key, spec):
        path = e[spec]
        require(re.fullmatch(r"/assets/[\w.-]+\.json", path), "数据地址需要人工核实")
        return json.loads(get(key, urljoin(URL["tftez"], path)))
    shared = asset("eznames","shared")
    common = asset("ezcommon","common")
    ts, t = page("tactics")
    t = t["props"]["pageProps"]
    acs, a = page("tftacademy")
    a = json.loads(a["body"])["guides"]
    n = json.loads(get("notesdata", URL["notesdata"]))
    ttext = ts.get_text(" ", strip=True)
    require("Ranked Diamond+ " + patch + " Team Compositions" in ttext, "Tactics 补丁或段位变动")
    require("Set 19" in acs.get_text(" ",strip=True) and "Patch " + patch in acs.get_text(" ",strip=True),
            "Academy 版本变动")
    require(n["seasonId"]=="s19-live" and n["patch"]==patch and n["ranked"]["queue"]=="RANKED",
            "TFTNotes 版本变动")
    return patch, log, es, e, shared, common, ttext, t["initialData"], a, n


def build(cache=None):
    patch, log, es, e, shared, common, ttext, t, guides, n = read_inputs(cache)
    U, I = shared["setData.units"], shared["setData.items"]
    def unit(k):
        if k in FORMS:
            return FORMS[k]
        return U["DA_Kaisa19" if k=="DA_KaiSa19" and k not in U else k]["name"]
    def piece(p):
        return FORMS.get(p["unitId"],p["name"])
    def items(ids):
        return [I[k]["name"] for k in ids]
    def blank(source, key, name, url, style):
        return dict(id=source+":"+key, source=source, name=name, url=url, style=STYLES.get(style,style),
                    tier=None, units=[], carries=[], items={}, sample_count=None, avg_place=None,
                    top4_pct=None, win_pct=None, play_rate_pct=None)
    comps = []
    sources = [
        dict(id="tftez", url=URL["tftez"], kind="aggregate", date=e["updated"],
             mode="排位", ranks="站点默认铂金及以上", window="站点默认近3天", regions=None,
             methodology="https://tftez.gg/about/", scope="整套阵容统计。列表顺序按站点评分，统计不限定展示装备和站位。"),
        dict(id="tactics", url=URL["tactics"], kind="aggregate", mode="排位", ranks="钻石及以上",
             window=patch+" 页面筛选，日期范围另见 date_labels",
             regions=[r[0]for r in t["groups"][0]["full"]["regionDistribution"]],
             date_labels=sorted(x[0]for x in t["groups"][0]["full"]["dateStats"]),
             snapshot_sample_count=t["count"],
             scope="首屏阵容组的整体战绩。成员取该组出现最多的一个变体，额外羁绊单列。"),
        dict(id="academy", url=URL["tftacademy"], kind="expert_guide", date=max(g["updated"] for g in guides),
             scope="攻略作者评级，包含早期与成型阵容。不得当作样本排名。")
    ]
    keys = [x["$c"] for x in e["props"]["comps"]]
    page_tiers = common[e["props"]["tiers"]["$x"]]
    score_cards = {}
    for node in es.select("[data-comp]"):
        txt = node.parent.get_text(" ", strip=True)
        match = re.search(r"评分\s*▼?\s*(\d+) 平均 (\d+\.?\d*) 前四率 (\d+)% 吃鸡 (\d+)% 登场 (\d+)%", txt)
        if match:
            score_cards[node["data-comp"]] = (node.find_parent("section").get_text(" ",strip=True)[0],
                                                *map(float, match.groups()))
    require(list(score_cards)==keys,"梯队页与数据清单不一致")
    for idx, k in enumerate(keys,1):
        c = shared["comps"][k]
        st = c["stats"]
        tier, score, avg, top, win, play = score_cards[k]
        require(tier==page_tiers[k] and abs(avg-st["avg"])<=.05001, "展示梯队或均名冲突 " + k)
        for v, raw in [(top,st["top4"]), (win,st["win"]), (play,st["pick"])]:
            require(abs(v-raw*100)<=.5001, "展示百分比与原始统计不一致 " + k)
        href = shared["hrefs"]["comp:"+k]
        x = blank("tftez", k, c["name"], urljoin(URL["tftez"],href), c["levelling"])
        x.update(tier=tier, source_order=idx, source_score=int(score), unit_ids=c["units"],
                 units=[unit(k)for k in c["units"]], named_units=c["name"].split()[1:],
                 items={unit(u):items(its)for u,its in c["builds"].items()},
                 target_stars={unit(u):stars for u,stars in c.get("stars",{}).items()},
                 positions_raw={unit(u):slot for u,slot in c.get("positions",{}).items()},
                 emblems_raw=c.get("emblems",[]),
                 sample_count=st["games"],avg_place=st["avg"],top4_pct=round(100*st["top4"],6),
                 win_pct=round(100*st["win"],6),play_rate_pct=round(100*st["pick"],7),
                 place_counts=st["places"])
        # The title may name a tank as well as a carry. Do not infer a primary attacker.
        x["carries"] = []
        comps.append(x)
    rows = re.findall(r"([^<>]*?) Core (?:Flex )?Play Rate (\d+\.\d+) Place (\d+\.\d+) Top 4 % (\d+\.?\d*) Win % (\d+\.?\d*) (Level \d+ Reroll|Fast Level \d+)", ttext)
    require(len(rows)==len(t["groups"]), "Tactics 表头或阵容组变动")
    for idx,(row,group) in enumerate(zip(rows,t["groups"]),1):
        f=group["full"]
        require(f["code"].endswith("TFTSet19"), "Tactics 阵容非 S19")
        ref=max(f["comps"],key=lambda z:z["count"])
        choices=[pair[0]for pair in f["carryUnits"][:2]]
        title=row[0].split("Expand all subcomps ")[-1].split("Details Details ")[-1].strip()
        require(len(title)<75 and '&' in title,"Tactics 阵容标题结构变动")
        place,top,win=f["place"],100*f["top4"]/f["count"],100*f["win"]/f["count"]
        require(abs(float(row[2])-place)<=.0051 and abs(float(row[3])-top)<=.051 and
                abs(float(row[4])-win)<=.051,"Tactics 可见统计与计数不符")
        x=blank("tactics","-".join(choices),title,URL["tactics"],row[-1])
        x.update(source_order=idx,unit_ids=ref["units"],units=[unit(u)for u in ref["units"]],
                 carries=[unit(u)for u in choices],sample_count=f["count"],avg_place=round(place,6),
                 top4_pct=round(top,6),win_pct=round(win,6),play_rate_display=float(row[1]),
                 top4_count=f["top4"],win_count=f["win"],variant_sample_count=ref["count"],
                 variant_extra_traits=ref["extraTraits"],variant_emblems=ref["spatItems"],
                 place_count_gap=sum(f["placementDistribution"])-f["count"],
                 top4_count_gap=sum(f["placementDistribution"][:4])-f["top4"])
        comps.append(x)
    for g in guides:
        require(str(g["set"])=="19","Academy 攻略赛季不符")
        x=blank("academy",g["compSlug"],g["metaTitle"] or g["title"],
                URL["tftacademy"]+"/"+g["compSlug"],g["style"])
        pieces=[p for p in g["finalComp"] if p["apiName"] not in PROPS]
        unit_ids=[p["apiName"]for p in pieces]
        main=g["mainChampion"]["apiName"]
        x.update(tier=g["tier"],unit_ids=unit_ids,units=[unit(u)for u in unit_ids],
                 carries=[unit(main)]if main in unit_ids else [],
                 main_id=main,items={unit(p["apiName"]):items(p["items"]) for p in pieces if p["items"]},
                 target_stars={unit(p["apiName"]):p["stars"] for p in pieces},
                 early_units=[unit(p["apiName"])for p in g["earlyComp"]if p["apiName"]not in PROPS],
                 props=[p["apiName"]for p in g["finalComp"]if p["apiName"]in PROPS],
                 difficulty=g["difficulty"],updated=g["updated"])
        comps.append(x)
    for x in comps:
        if "DA_KaiSa19" in x["unit_ids"]:
            x["source_unit_ids"]=x["unit_ids"]
            x["unit_ids"]=["DA_Kaisa19" if u=="DA_KaiSa19" else u for u in x["unit_ids"]]
    boards=[]
    for g in n["guides"]:
        for b in g["boards"]:
            ps=b["pieces"]
            st=b["placement"]or{}
            require(not st or st["patch"]=="Ranked "+patch,"TFTNotes 战绩版本不符")
            boards.append(dict(id=b["id"],group_id=g["id"],name=g["title"],variant=b["name"],url=b["url"],
                primary=b["primary"],population=b["population"],units=[piece(p)for p in ps],
                positions=[dict(unit=piece(p),unit_id=p["unitId"],row=p["row"],column=p["column"],
                                stars=p["stars"],items=[i["name"]for i in p["items"]])for p in ps],
                instruments=b["instruments"],flex_slots=b["flexSlots"],kind=st.get("kind"),
                scope=st.get("scope"),sample_count=st.get("games"),avg_place=st.get("mean"),
                observed_on=st.get("observedOn"),window=st.get("window")))
    require(len(boards)==n["boardCount"] and len(n["guides"])==n["guideCount"],"TFTNotes 标注数量异常")
    return (dict(set=19,patch=patch,sources=sources,comps=comps),
            dict(set=19,patch=patch,source=URL["notesdata"],source_build=n["build"],source_stats=n["ranked"],
                 snapshot_at=n["snapshotAt"],guide_count=n["guideCount"],boards=boards),log)


def verify(d,b):
    require(d["set"]==b["set"]==19 and d["patch"]==b["patch"] and
            re.fullmatch(r"19\.\d+[a-z]?",d["patch"]), "版本不一致")
    comps=d["comps"]
    require(len({x["id"] for x in comps})==len(comps),"阵容ID重复")
    counts=collections.Counter(x["source"] for x in comps)
    require(set(counts)=={"tftez","tactics","academy"},"缺少阵容来源")
    anomalies=[]
    for x in comps:
        k=x["id"]
        require(x["units"] and len(x["units"])==len(x["unit_ids"]),"弈子列表长度 "+k)
        require(set(x["items"])|set(x["carries"])|set(x.get("named_units",[])) <= set(x["units"]),
                "待核对阵容与装备 "+k)
        if len(x["units"])!=len(set(x["units"])):
            anomalies.append({"id":k,"note":"同名弈子重复，保留原始出现次数"})
        if x["source"]=="academy":
            require(all(x[q] is None for q in ("top4_pct","win_pct","sample_count","play_rate_pct","avg_place")),
                    "攻略不能带战绩 "+k)
            if not x["carries"]:
                anomalies.append({"id":k,"note":"来源主角未指向阵容中的弈子"})
            continue
        n=x["sample_count"]
        require(n>0 and 1<=x["avg_place"]<=8 and 0<=x["win_pct"]<=x["top4_pct"]<=100,
                "战绩范围异常 "+k)
        if x["source"]=="tftez":
            bins=x["place_counts"]
            require(len(bins)==8 and all(type(q) is int and q>=0 for q in bins) and sum(bins)==n,
                    "名次分布与样本数不符 "+k)
            require(abs(sum(i*v for i,v in enumerate(bins,1))/n-x["avg_place"])<.000006,"均名复算 "+k)
            require(0<=x["play_rate_pct"]<=100 and x["tier"] in ("S","A","B","C"),"登场率或分级 "+k)
            wins,top=bins[0],sum(bins[:4])
        else:
            wins,top=x["win_count"],x["top4_count"]
            require(0<x["variant_sample_count"]<=n,"变体数量 "+k)
            if x["place_count_gap"] or x["top4_count_gap"]:
                anomalies.append({"id":k,"note":"源分箱与聚合计数存在微差，采用聚合值",
                                  "sample_gap":x["place_count_gap"],"top4_gap":x["top4_count_gap"]})
        require(abs(wins*100/n-x["win_pct"])<.00006 and abs(top*100/n-x["top4_pct"])<.00006,
                "百分比复算 "+k)
    boards=b["boards"]
    require(len({x["id"]for x in boards})==len(boards) and len({x["group_id"]for x in boards})==b["guide_count"],
            "棋盘或分组ID异常")
    for x in boards:
        k=x["id"]
        coords=[(p["row"],p["column"])for p in x["positions"]]
        require(all(1<=r<=4 and 1<=c<=7 for r,c in coords) and len(coords)==len(set(coords)),
                "站位越界或重叠 "+k)
        require(x["units"]==[p["unit"]for p in x["positions"]],"站位和弈子不一致 "+k)
        n=x["sample_count"]
        require(n is None or (type(n) is int and n>=0),"场次数不合法 "+k)
        require(x["avg_place"] is None or (n and 1<=x["avg_place"]<=8),"空样本有均名 "+k)
    main=[x for x in comps if x["source"]=="tftez"]
    return dict(set=19,patch=d["patch"],source_rows=dict(counts),tftez_tiers=dict(collections.Counter(x["tier"]for x in main)),
                tftez_min_sample=min(x["sample_count"]for x in main),
                tftez_max_sample=max(x["sample_count"]for x in main),tftez_recomputed=len(main),
                guide_groups=b["guide_count"],boards=len(boards),with_avg=sum(x["avg_place"]is not None for x in boards),
                no_data=sum(x["sample_count"]is None for x in boards),zero_samples=sum(x["sample_count"]==0 for x in boards),
                count_only=sum(bool(x["sample_count"])and x["avg_place"]is None for x in boards),
                scope_counts=dict(collections.Counter(x["kind"]or"missing"for x in boards)),warnings=anomalies)


def tables(d):
    result=[f'# S19 {d["patch"]} 成型阵容资料', '',
            '各来源分别列出。样本指阵容统计记录，无法换算成独立对局数。不同段位、窗口和变体不能合并排名。均名越小越好。', '',
            '## TFTez 主榜', '',f'[榜单]({URL["tftez"]}) · [口径](https://tftez.gg/about/) · '+d["sources"][0]["date"],'',
            '默认铂金及以上、近三天。序号沿用网页顺序，分级取自榜单。评分相同的阵容保留原顺序。', '',
            '| 序号 | 评级 | 阵容 | 玩法 | 评分 | 样本 | 均名 | 前四率 | 登顶率 | 登场率 |',
            '|---:|:---:|---|---|---:|---:|---:|---:|---:|---:|']
    for x in d["comps"]:
        if x["source"]=="tftez":
            result.append(('| {source_order} | {tier} | [{name}]({url}) | {style} | {source_score} | {sample_count:,} | '
                           '{avg_place:.3f} | {top4_pct:.2f}% | {win_pct:.2f}% | {play_rate_pct:.2f}% |').format(**x))
    result.extend(['','## Tactics.tools 钻石及以上排位对照','',
                   '[榜单]('+URL["tactics"]+') · 只取公开首屏。统计覆盖阵容组内各变体。原始登场指标未经换算，见 JSON。','',
                   '| 阵容组 | 玩法 | 样本 | 均名 | 前四率 | 登顶率 |','|---|---|---:|---:|---:|---:|'])
    for x in d["comps"]:
        if x["source"]=="tactics":
            result.append('| {name} | {style} | {sample_count:,} | {avg_place:.3f} | {top4_pct:.2f}% | {win_pct:.2f}% |'.format(**x))
    result.extend(['','## TFT Academy 攻略索引','',
                   '以下为攻略作者的判断。X 表示特定条件下可用。所列主角取自作者标记，不一定承担主输出。','',
                   '| 评级 | 攻略 | 玩法 | 标记弈子 | 过渡弈子 |','|:---:|---|---|---|---|'])
    for x in d["comps"]:
        if x["source"]=="academy":
            result.append('| {tier} | [{name}]({url}) | {style} | '.format(**x)+
                          ("、".join(x["carries"]) or "—")+" | "+("、".join(x["early_units"]) or "—")+" |")
    return ("\n".join(result)+"\n").encode("utf-8")


def reuse(d):
    """Offline overlap of published end-state lineups. No game state or action selection."""
    def gear(c):
        return collections.Counter((unit,item) for unit,items in c["items"].items() for item in items)
    pool=[x for x in d["comps"] if x["source"]=="tftez"]
    groups=[]
    for a in pool:
        options=[]
        ua=set(a["units"])
        for b in pool:
            if a["id"]==b["id"]:
                continue
            ub=set(b["units"])
            carried=gear(a)&gear(b)
            options.append(dict(id=b["id"],name=b["name"],common=sorted(ua&ub),only_source=sorted(ua-ub),
                only_target=sorted(ub-ua),jaccard=round(len(ua&ub)/len(ua|ub),6),
                same_gear_slots=sum(carried.values()),same_gear=[list(q)for q in sorted(carried.elements())]))
        options.sort(key=lambda q:(-q["jaccard"],-q["same_gear_slots"],q["id"]))
        groups.append(dict(id=a["id"],name=a["name"],nearest=options[:3]))
    return dict(set=d["set"],patch=d["patch"],source="tftez",groups=groups)


def save(folder, cache=None):
    d,b,log=build(cache)
    report=verify(d,b)
    payload={"comps.json":encode(d),"boards.json":encode(b),"checks.json":encode(report),"rankings.md":tables(d)}
    payload["reuse.json"]=encode(reuse(d))
    hashes={k:hashlib.sha256(v).hexdigest()for k,v in payload.items()}
    payload["sources.json"]=encode(dict(set=19,patch=d["patch"],documents=log,output_sha256=hashes))
    require(not any((folder/n).exists()for n in payload),"请使用新目录，保留已有快照")
    folder.mkdir(parents=True,exist_ok=True)
    for name,body in payload.items():
        (folder/name).write_bytes(body)


def read(folder):
    def load(name):
        return json.loads((folder/name).read_text(encoding="utf-8"))
    manifest=load("sources.json")
    for k in ("comps.json","boards.json","checks.json","rankings.md","reuse.json"):
        require(hashlib.sha256((folder/k).read_bytes()).hexdigest()==manifest["output_sha256"][k],"文件发生变化 "+k)
    d,b=load("comps.json"),load("boards.json")
    require(manifest["patch"]==d["patch"],"清单版本不一致")
    report=verify(d,b)
    require(reuse(d)==load("reuse.json"),"静态阵容复用关系不一致")
    require(report==load("checks.json")and tables(d)==(folder/"rankings.md").read_bytes(),"校验报告或汇总不一致")
    print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh",action="store_true",help="Request the four public sources and write a NEW snapshot.")
    parser.add_argument("--snapshot",type=Path,help="Check an earlier snapshot instead of the default files.")
    args=parser.parse_args()
    if args.refresh and args.snapshot:
        parser.error("choose --refresh OR --snapshot")
    where=args.snapshot or ROOT
    if args.refresh:
        where=ROOT/"snapshots"/dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        save(where)
    print(where)
    read(where)
