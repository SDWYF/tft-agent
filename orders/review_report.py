"""Read-only summary of closed matches. Reuse the existing local replay page style."""

import json
from collections import Counter
from pathlib import Path
from .decision_archive import HTML, pack
from .round_review import ReviewSession
from .carousel_intercept import CENTER, RATIO, ring_radius
from .engine import ITEMS

ROOT = Path(__file__).resolve().parents[1] / "outputs"
OUT = ROOT / "精简架构"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def inputs(r):
    f = r["review"]["status"]
    return dict(
        mode="normal",
        set="S19",
        health=f["health"],
        rank=f["rank"],
        stage=f["stage"],
        gold=f["gold"],
        level=f["level"],
        items=f["items"],
        own_board=True,
        roster={x["pos"]: x for k in ("board", "bench") for x in f[k]["pieces"]},
    )


def draft_samples(rows):
    # Archived icon tracks have no reliable unit labels. Duplicate items are not given invented IDs.
    cases = []
    for file in sorted((ROOT / "普通匹配第八局" / "选秀").glob("normal*_轨迹.json")):
        game = file.name.split("_")[0]
        for stage, d in read(file).items():
            prev = [
                r
                for r in rows
                if r["game"] == game and r["review"]["status"]["stage"] < stage
            ]
            if not prev:
                continue
            base = prev[-1]
            s = inputs(base)
            s.update(
                stage=stage,
                phase="carousel",
                roster=d["roster"],
                items=d["items"],
                health=d["hp"],
                rank=None,
            )
            past = []
            selections = []
            for t, anchor, glow, icons in d["rows"]:
                locs = [
                    x
                    for x in icons
                    if x.get("item") in ITEMS
                    and x.get("score", 0) >= 0.80
                    and x.get("margin", 0) >= 0.09
                    and 184 <= ring_radius(x) <= 301
                ]
                counts = Counter(x["item"] for x in locs)
                unique = [dict(x, id=x["item"]) for x in locs if counts[x["item"]] == 1]
                frame = dict(t_ms=round(t * 1000), center=CENTER, candidates=unique)
                if len(past) >= 5 and anchor and unique and t > 6 and glow < 0.19:
                    # Sample one observation, evaluate a hypothetical release only.
                    ring = dict(
                        frame,
                        axis_ratio=RATIO,
                        avatar=[anchor[0], anchor[1] + 133],
                        history=past[-6:],
                        released=True,
                    )
                    selections.append((len(unique), ring))
                past.append(frame)
            if not selections:
                cases.append(dict(game=game, stage=stage, offers=[], action="wait"))
                continue
            ring = max(selections, key=lambda x: x[0])[1]
            review = ReviewSession().observe(dict(s, carousel=ring), base["brief"])
            cases.append(dict(game=game, stage=stage, **review["special"]))
    return cases


def examples(rows):
    base = next(x for x in rows if x["review"]["strategy"]["route"] == "tftez:431014")
    sample = inputs(base)
    s = ReviewSession()
    s.set_strategy(version=1, route_id="tftez:431014", focus=["金克丝", "希瓦娜"])
    sample.update(
        phase="choice",
        stage="4-2",
        offers=["存心失利", "音乐制作人之冕", "金蛋"],
        can_refresh=[True, False, True],
    )
    one = s.observe(sample)["special"]
    first = s.reply(one["ticket"], "refresh", slot=3)
    sample["offers"][2] = "清晰头脑"
    sample["can_refresh"][2] = False
    two = s.observe(sample)["special"]
    selected = s.reply(two["ticket"], "choose", slot=2)
    done = s.observe(dict(sample, phase="prepare", offers=[]))["special"]
    return [one, first, two, selected, done]


PAGE = """<main><header><h1>五局复盘 · 局面与决策</h1>
<select id="game" aria-label="对局"></select> <select id="stage" aria-label="回合"></select>
<button id="prev">上一帧</button> <button id="next">下一帧</button>
<div id="stat"></div><input type="range" min="0" id="tick" aria-label="历史快照">
<small>方向键切换历史快照。星级和棋子来自当时的记录，策略来自离线重算。问号表示缺失。</small></header>
<div class="wrap"><section id="left"></section><section id="right"></section></div>
<article style="margin-top:16px"><h2>强化选择演示 · 模拟三选一</h2><p>候选为演示输入，不是历史对局实选。站点评级与本局适配分分开显示。</p>
<div id="example"></div><button id="show">查看刷新第三项后的候选</button>
<p>数据来源　<a style="color:#76e2c1" href="https://metabot.gg/en/TFT/19/augments">MetaBot.GG</a>　<a style="color:#76e2c1" href="https://tftanalytics.com/en/augments/tier-list">TFT Analytics</a>　<a style="color:#76e2c1" href="https://tftez.gg/zh/comps/">TFTez</a>　<a style="color:#76e2c1" href="https://www.communitydragon.org/docs/games/tft">CommunityDragon</a></p>
</article></main><script>
const rows=/*DATA*/,demo=/*DEMO*/,el=k=>document.getElementById(k),slider=el("tick"),game=el("game"),stage=el("stage");
const val=x=>x??"?", add=(a,t,x)=>{let n=document.createElement(t);n.textContent=x;a.append(n);return n};
function card(side,title){let a=add(el(side),"article","");add(a,"h2",title);return a}
for(const k of new Set(rows.map(x=>x.game)))game.add(new Option(k,k));
let i=0;slider.max=rows.length-1;
function draw(n){
 i=Math.max(0,Math.min(rows.length-1,n));slider.value=i;
 let r=rows[i],v=r.review,s=v.status,b=v.strategy,g=v.gear,m=v.market;
 game.value=r.game;stage.replaceChildren();rows.forEach((x,j)=>{if(x.game===game.value)stage.add(new Option(x.review.status.stage,j))});stage.value=i;
 el("stat").textContent=[s.stage+" 备战",val(s.level)+" 级",val(s.xp)+"/"+val(s.xp_needed)+" 经验",val(s.health)+" 血",val(s.gold)+" 金","第 "+val(s.rank)+" 名","快照 "+(i+1)+"/"+rows.length].join("　");
 el("left").replaceChildren();el("right").replaceChildren();
 for(const [key,title] of [["board","棋盘"],["bench","备战席"]]){
 let a=card("left",title+" · "+s[key].count+" 名");
 for(let q of s[key].pieces)add(a,"p",[q.pos,q.name||"待识别",val(q.stars)+"★",val(q.cost)+"费",(q.gear||[]).join("、")].join("　"));
 }
 let a=card("left","商店 · 当前五格");add(a,"div",s.shop.map(q=>q.slot+" "+(q.status==="已知"?q.name+" "+q.cost+"费":q.status)).join("　"));
 a=card("right","运营与阵容");add(a,"b",b.name||"保留多条过渡路线");add(a,"p",b.reference+"　"+(b.source_rank?"TFTez 第 "+b.source_rank+" 名":""));
 add(a,"p",m.evaluation||"等待局面补全");add(a,"p","升一级成本 "+val(m.upgrade_cost)+" 金　"+(m.after_level<0?"还差 "+(-m.after_level)+" 金":"升级后余 "+val(m.after_level)+" 金"));
 add(a,"p",v.board.summary||"暂无阵型意见");
 a=card("right","装备需求 · 第 "+v.gear_version+" 版");
 add(a,"p","库存　"+(s.items===null?"未知":s.items.join("、")||"空"));add(a,"b",g.priority.slice(0,5).join(" → ")||"暂不排序");
 for(let x of g.targets.slice(0,8))add(a,"p",x.target+" · "+x.name+"　"+(x.ready?"可合成":x.missing.length?"缺 "+x.missing.join("、"):"等待成装"));
 if(g.unknown)add(a,"small","库存或持有人需要复核");
 a=card("right","记录来源");add(a,"small",r.game+" · 第 "+r.line+" 行 · "+r.t.toFixed(2)+" 秒 · 经验来源 "+r.source);
}
slider.oninput=()=>draw(+slider.value);game.onchange=()=>draw(rows.findIndex(x=>x.game===game.value));stage.onchange=()=>draw(+stage.value);
el("prev").onclick=()=>draw(i-1);el("next").onclick=()=>draw(i+1);
document.onkeydown=e=>{if(e.target.tagName==="SELECT"||e.target===slider)return;if(e.key==="ArrowLeft")draw(i-1);if(e.key==="ArrowRight")draw(i+1)};
let changed=false;
function show(){let a=el("example");a.replaceChildren();for(let x of demo[changed?2:0].offers){
 let line=add(a,"p","第 "+x.slot+" 格　"+x.label+"　适配顺序 "+val(x.local_rank)+"　"+val(x.fit));
 for(let k of x.external||[])if(k.grade)add(line,"span","　"+(k.source==="meta"?"MetaBot.GG":"TFT Analytics")+" "+k.grade);
 add(a,"small",x.reason||"");
 }el("show").textContent=changed?"还原演示":"查看刷新第三项后的候选"}
el("show").onclick=()=>{changed=!changed;show()};draw(0);show();
</script></html>"""


def run():
    OUT.mkdir(exist_ok=True, parents=True)
    rows = []
    for n in range(7, 12):
        for r in read(ROOT / "经验与模型对照" / f"normal{n:02d}复盘题.json"):
            rows.append(r)
    draft = draft_samples(rows)
    demo = examples(rows)
    details = dict(drafts=draft, example=demo)
    (OUT / "特殊阶段复测.json").write_text(
        json.dumps(details, ensure_ascii=False, indent=1), encoding="utf8"
    )
    view = [{k: v for k, v in row.items() if k != "brief"} for row in rows]
    body = PAGE.replace("/*DATA*/", pack(view).replace("<", "\\u003c")).replace(
        "/*DEMO*/", pack(demo).replace("<", "\\u003c")
    )
    prefix = HTML.split("<main>")[0].replace(
        "普通匹配 · 决策回放", "五局复盘 · 局面与决策"
    )
    (OUT / "五局状态与决策.html").write_text(prefix + body, encoding="utf8")
    print(
        "frames",
        len(rows),
        "drafts",
        len(draft),
        "visible",
        sum(bool(r["offers"]) for r in draft),
        "rotations",
        sum(r.get("rotation") is not None for r in draft),
        "moves",
        sum(r["action"] == "move" for r in draft),
    )


if __name__ == "__main__":
    run()
