"""Explicit, atomic refresh. The runtime reader never connects to a website."""
import json, re, sqlite3
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from tempfile import NamedTemporaryFile
import kb
from .strategy_refs import VERSION

OVERLAY=kb.DB.with_name("lineup_rates.json")
BUILD=Path(r"local/Build.version")
PIVOT="https://www.pivottft.com/comps/"
EZ="https://tftez.gg/zh/comps/"

def installed(path=BUILD):
    try:
        b=json.loads(path.read_text(encoding="utf-8-sig"))
        match=re.fullmatch(r"Shipping\.rls-(\d+\.\d+)([a-z]?)\.\d+\.(\d+)",b["BuildVersion"])
        if not match or int(match[3])!=b["Changelist"]: return {"status":"unknown"}
        family=re.match(r"\d+\.\d+",VERSION)[0]
        status="mismatch" if match[1]!=family else "base_only"
        if match[2]: status="exact" if match[1]+match[2]==VERSION else "mismatch"
        return dict(base=match[1],build=b["BuildVersion"],status=status)
    except (OSError,KeyError,ValueError,TypeError):
        return {"status":"unknown"}

def fetch(url):
    import requests
    r=requests.get(url,timeout=(5,15))
    r.raise_for_status()
    return r.content.decode("utf-8")

def refresh():
    from bs4 import BeautifulSoup
    from contextlib import closing
    with closing(sqlite3.connect(kb.DB.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        source={d["id"]:d for d, in ((json.loads(r[0]),) for r in db.execute("select payload from route where source in ('pivot','tftez')"))}
    def page(url):
        return BeautifulSoup(fetch(url),"html.parser")
    pivot=page(PIVOT)
    if "Set 19" not in pivot.title.text or not re.search(r"\b"+re.escape(VERSION)+r"\b",pivot.title.text):
        raise ValueError("Pivot 版本变动，保留原快照")
    rows=json.loads(pivot.select_one("#pivot-data").text)["comps"]["comps"]
    ranks={a["href"].split("/")[2]:i for i,a in enumerate(pivot.select(".page-list a[href^='/comps/']"),1)}
    def pull(r):
        slug=r["slug"]
        rid="pivot:"+slug
        if rid not in source or not re.fullmatch(r"[\w-]+",slug): raise ValueError(slug)
        guide=page(PIVOT+slug+"/")
        if "Patch "+VERSION not in [n.get_text(strip=True) for n in guide.select(".comp-meta span")] or guide.article["data-slug"]!=slug: raise ValueError(slug)
        m=re.search(r"([\d.]+) avg place (\d+)% top 4 ([\d,]+) Emerald\+ games",guide.select_one(".cg-data").get_text(" ",strip=True))
        return rid,dict(rank=ranks[slug],tier=r["tier"],avg_place=float(m[1]),top4_pct=int(m[2]),sample_count=int(m[3].replace(",","")))
    with ThreadPoolExecutor(4) as pool:
        result=dict(pool.map(pull,rows))
    doc=page(EZ)
    e=json.loads(doc.select_one('script[type="application/json"]').string)
    if e["setData"]["set"]!="TFTSet19" or not e["updated"].startswith(VERSION+"版本"): raise ValueError("TFTez 版本变化")
    def asset(name):
        path=e[name]
        if not re.fullmatch(r"/assets/[\w.-]+\.json",path): raise ValueError(path)
        return json.loads(fetch("https://tftez.gg"+path))
    shared=asset("shared")["comps"]
    tiers=asset("common")[e["props"]["tiers"]["$x"]]
    for i,x in enumerate(e["props"]["comps"],1):
        k=x["$c"]
        rid="tftez:"+k
        if list(shared[k]["units"])!=source[rid]["unit_ids"]:raise ValueError("阵容变更 "+rid)
        st=shared[k]["stats"]
        result[rid]=dict(rank=i,tier=tiers[k],avg_place=st["avg"],top4_pct=round(st["top4"]*100,6),sample_count=st["games"],win_pct=round(st["win"]*100,6),play_rate_pct=round(st["pick"]*100,7))
    if set(result)!=set(source):raise ValueError("阵容集合变化")
    for prefix in ("pivot:","tftez:"):
        ranks=sorted(r["rank"] for k,r in result.items() if k.startswith(prefix))
        if ranks!=list(range(1,len(ranks)+1)):raise ValueError("榜单序号异常")
    changes=0
    for k,r in result.items():
        old=source[k].get("stats") or source[k]
        if not (r["tier"] in ("S","A","B","C","D") and 1<=r["avg_place"]<=8 and 0<=r["top4_pct"]<=100 and r["sample_count"]>0): raise ValueError(k)
        changes+=int(any(old[f]!=r[f] for f in ("top4_pct","avg_place","sample_count")) or source[k]["tier"]!=r["tier"])
    data=dict(patch=VERSION,updated_utc=datetime.now(timezone.utc).isoformat(),sources=[PIVOT,EZ],tftez_date=e["updated"],changes_vs_db=changes,rows=result)
    with NamedTemporaryFile("w",dir=OVERLAY.parent,encoding="utf-8",delete=False) as f:
        json.dump(data,f,ensure_ascii=False,indent=2)
    Path(f.name).replace(OVERLAY)
    print(len(result),changes,e["updated"],installed())
if __name__=="__main__":refresh()
