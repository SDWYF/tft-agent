"""Static, searchable companion to the round report. No API or upload."""

from contextlib import closing
import sqlite3
import json
from pathlib import Path
import kb
from .decision_archive import HTML, pack

OUT = Path(__file__).resolve().parents[1] / "outputs" / "精简架构"


def run():
    target = Path(kb.DB).with_name("tft_local.sqlite")
    with closing(
        sqlite3.connect(target.resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        db.row_factory = sqlite3.Row
        a = {
            row["id"]: dict(row, refs=[], routes=[])
            for row in db.execute(
                """select id,name,en,json_extract(payload,'$.tier') tier,json_extract(payload,'$.description') effect
                       from entity where kind='augments' order by name"""
            )
        }
        for row in db.execute(
            "select * from augment_evidence where uid is not null order by source"
        ):
            if row["uid"] in a:
                a[row["uid"]]["refs"].append(dict(row))
        for uid, name in db.execute(
            "select l.term,r.name from relation l join route r on r.id=l.route_id where l.kind='augment' order by r.name"
        ):
            if uid in a:
                a[uid]["routes"].append(name)
        names = dict(
            db.execute(
                "select uid,name from ez_entity where kind in ('setData.items','setData.units')"
            )
        )
        comps = []
        for r in db.execute("select * from comp_snapshot order by position"):
            detail = json.loads(r["payload"])
            comps.append(
                dict(
                    name=r["name"],
                    rank=r["position"],
                    top4=r["top4"],
                    samples=r["samples"],
                    avg=r["avg"],
                    builds={
                        names.get(n, n): [names.get(i, i) for i in items]
                        for n, items in detail["builds"].items()
                    },
                    units=[names.get(n, n) for n in detail["units"]],
                    updated=r["updated"],
                )
            )
        grades = sum(any(row["grade"] for row in x["refs"]) for x in a.values())
        disagreement = sum(
            len({row["grade"] for row in x["refs"] if row["grade"]}) > 1
            for x in a.values()
        )
        stats = dict(
            augments=len(a),
            graded=grades,
            different=disagreement,
            comps=len(comps),
            sources=[dict(r) for r in db.execute("select * from source_doc")],
            counts={
                n: db.execute("select count(*) from " + n).fetchone()[0]
                for n in (
                    "dragon",
                    "pool",
                    "comp_snapshot",
                    "ez_entity",
                    "entity",
                    "route",
                    "board",
                    "relation",
                    "augment_evidence",
                )
            },
        )
    OUT.mkdir(exist_ok=True, parents=True)
    (OUT / "本地数据清单.json").write_text(
        json.dumps(stats, ensure_ascii=False, indent=1), encoding="utf8"
    )
    prefix = HTML.split("<main>")[0].replace("普通匹配 · 决策回放", "S19 数据查询")
    page = (
        prefix
        + """<style>a{color:#76e2c1}input{background:#fff;color:#102231;padding:10px;border:none;border-radius:5px;font:inherit;margin:8px 0}</style>
<main><header><h1>S19 本地资料库</h1><select id="mode" aria-label="数据类别"><option>强化符文</option><option>阵容与装备</option></select>
<input id="find" type="search" aria-label="搜索" placeholder="搜索名称、装备、弈子、阵容或强化效果"><div id="stat"></div>
<small>来源　<a href="https://metabot.gg/en/TFT/19/augments">MetaBot.GG</a> ·
<a href="https://tftanalytics.com/en/augments/tier-list">TFT Analytics</a> ·
<a href="https://tftez.gg/zh/comps/">TFTez</a> ·
<a href="https://www.communitydragon.org/docs/games/tft">CommunityDragon</a></small></header>
<p id="hint"></p><section id="results"></section></main><script>
const [aug,comp]=/*PACK*/,el=k=>document.getElementById(k);
function add(root,tag,txt){const item=document.createElement(tag);item.textContent=txt;root.append(item);return item}
function render(){
 const b=el("mode").selectedIndex,q=el("find").value.toLowerCase().trim(),rows=b?comp:aug;
 const res=rows.filter(r=>!q||JSON.stringify(b?[r.name,r.units,r.builds]:[r.id,r.name,r.en,r.effect,r.routes,...r.refs.map(t=>t.related_comp)]).toLowerCase().includes(q));
 el("stat").textContent="匹配 "+res.length+" / "+rows.length+" 条";
 el("hint").textContent=b?comp[0].updated+" · 顺序取自 TFTez。":"评级保留各站原口径。关联阵容的平均名次不能当作强化胜率。无资料不代表弱。";
 let root=el("results");root.replaceChildren();
 for(let r of res){
 let card=add(root,"article","");
 if(b){
 add(card,"h2","#"+r.rank+"　"+r.name);
 add(card,"b","前四 "+(100*r.top4).toFixed(1)+"%　均名 "+r.avg.toFixed(2)+"　样本 "+r.samples.toLocaleString());
 add(card,"p",r.units.join("、"));
 for(let [n,items] of Object.entries(r.builds))add(card,"div",n+"　"+items.join("、"));
 }else{
 add(card,"h2",r.name+"　"+(r.tier||"待核"));
 const grades=r.refs.filter(t=>t.grade);
 add(card,"b",grades.map(t=>(t.source==="meta"?"MetaBot.GG ":"TFT Analytics ")+t.grade+(t.related_avg?"（关联均名 "+t.related_avg+"，"+t.comps+" 套）":"")).join("　")||"暂无外部评级");
 add(card,"p",r.effect||"暂无效果说明");
 add(card,"div","库内攻略关联　"+(r.routes.join("、")||"暂无"));
 for(let t of r.refs)if(t.related_comp)add(card,"div","MetaBot.GG　"+t.related_comp+" · "+t.round);
 add(card,"small",r.id+"　"+(r.en||""));
 }
 }}
el("find").oninput=render;el("mode").onchange=render;render()</script></html>"""
    )
    (OUT / "本地数据库查询.html").write_text(
        page.replace(
            "/*PACK*/", pack([list(a.values()), comps]).replace("<", "\\u003c")
        ),
        encoding="utf8",
    )
    print(len(a), grades, disagreement, len(comps))


if __name__ == "__main__":
    run()
