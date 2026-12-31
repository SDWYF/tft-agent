"""Offline export of observed game data, policy outputs and execution acknowledgements."""

from pathlib import Path
from .session_paths import D
import json
import zipfile
import sys
from collections import Counter


def read(n):
    return json.loads((D / n).read_text(encoding="utf-8"))


def rows(n):
    with (D / n).open(encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


def pack(x):
    return json.dumps(x, ensure_ascii=False, separators=(",", ":"))


def stamp(t):
    return f"{int(t // 60):02d}:{int(t % 60):02d}.{int(t % 1 * 10)}"


def summarize():
    m = read("game.json")
    start = m["start"]
    acts = []
    links = {}
    for e in rows("device.jsonl"):
        k = e.get("ticket")
        if e["event"] == "accepted":
            row = dict(
                t=round(e["at"] - start, 3),
                id=k,
                stage=e.get("stage"),
                source=e.get("source"),
                job=e.get("job"),
                ms=e.get("obs_to_submit_ms"),
                out="-",
                press=[],
            )
            links[k] = row
            acts.append(row)
        elif k in links:
            row = links[k]
            if e["event"] == "press":
                row["press"].append(round(e.get("ts", e["at"]) - start, 3))
            elif e["event"] in ("sent", "confirmed", "failed", "unresolved"):
                row.update(out=e["event"], why=e.get("why"), elapsed=e.get("elapsed"))
    events = []
    last = {}
    counter = Counter()
    for e in rows("events.jsonl"):
        t = round(int(e["token"]) / 1000 - start, 3)
        o = e["obs"]
        q = e.get("decision_trace") or {}
        p = q.get("parts") or {}
        if not o.get("stage"):
            continue
        counter.update(p.keys())
        ma = p.get("market", {}).get("book", {})
        gear = p.get("gear", {})
        b = p.get("formation", {})
        pos = b.get("formation", {})
        cmd = o.get("commander") or {}
        payload = {
            "面板": dict(
                留牌=(e.get("panel") or {}).get("watch"),
                当时商店=o.get("shop"),
                经济提示=(e.get("panel") or {}).get("economy"),
                状态=(e.get("panel") or {}).get("assistant"),
            ),
            "执行队列": dict(
                候选=e.get("queue"),
                选中=q.get("selected"),
                等待回执=o.get("input_pending"),
                限制=o.get("hold"),
            ),
            "主控策略": q.get("control"),
            "回执": q.get("receipt"),
            "局面版本": [q.get("state_revision"), q.get("changed")],
            "经济": ma.get("economy"),
            "商店": ma.get("shop"),
            "商店裁决": q.get("market_decision"),
            "装备": {
                k: gear.get(k)
                for k in (
                    "allocations",
                    "gear_summary",
                    "choice",
                    "transfer",
                    "crafts",
                    "top_items",
                )
                if gear.get(k)
            },
            "阵型": dict(
                score=pos.get("score"),
                summary=pos.get("summary"),
                position=b.get("position"),
                sale=b.get("sale"),
                jobs=pos.get("jobs"),
            ),
            "军师": cmd.get("events") or cmd.get("review"),
            "阵容": o.get("lineup"),
            "预算": q.get("macro"),
            "选秀": q.get("draft"),
            "拾取": q.get("loot"),
            "调度": q.get("selected"),
            "耗时": e.get("timing"),
        }
        phase = e.get("phase")
        signature = (
            o.get("stage"),
            phase,
            tuple(o.get("shop") or []),
            o.get("g"),
            o.get("health"),
            o.get("lv"),
            tuple(o.get("gear") or []),
        )
        if (
            not cmd.get("events")
            and not q.get("selected")
            and not q.get("loot")
            and not q.get("draft")
            and t - last.get("t", -5) < (1 if signature != last.get("key") else 3)
        ):
            continue
        if not cmd.get("events") and t - last.get("t", -5) < 0.35:
            continue
        last = dict(t=t, key=signature)
        events.append(
            dict(
                t=t,
                at=stamp(t),
                stage=o["stage"],
                phase=phase,
                hp=o.get("health"),
                gold=o.get("g"),
                level=o.get("lv"),
                roster=e.get("roster"),
                items=o.get("gear"),
                hold=o.get("hold"),
                trace=payload,
            )
        )
    return acts, events, counter


def export(dest, full=True):
    dest.mkdir(exist_ok=True, parents=True)
    acts, events, count = summarize()
    print("操作", len(acts), "快照", len(events), "分支", count)
    (dest / "操作流水.json").write_text(pack(acts), encoding="utf-8")
    template = HTML
    if (D / "one_game.json").is_file() and read("one_game.json").get("queue_id") == 1100:
        template = template.replace("普通匹配 · 决策回放", "排位 · 决策回放")
    page = template.replace("/*ROWS*/", pack(events).replace("<", "\\u003c")).replace(
        "/*JOBS*/", pack(acts).replace("<", "\\u003c")
    )
    clips = list(dest.glob("*.mp4"))
    if len(clips) == 1:
        from urllib.parse import quote

        page = page.replace("movie.mp4", quote(clips[0].name))
    (dest / "决策回放.html").write_text(page, encoding="utf-8")
    if not full:
        return
    if read("game.json").get("closed") and any(
        (D / n).exists() for n in ("interventions.jsonl", "coach_messages.jsonl")
    ):
        from .intervention_review import export as export_interventions

        export_interventions(D, dest)
    with zipfile.ZipFile(
        dest / "模块计算记录.zip", "w", zipfile.ZIP_DEFLATED, compresslevel=3
    ) as z:
        for n in (
            "events.jsonl",
            "game.json",
            "device.jsonl",
            "strategy_plan.jsonl",
            "director.jsonl",
            "shop_policy.json",
            "lineup_guide.json",
            "scout_report.json",
            "scout_log.jsonl",
            "commander_state.json",
            "captions.jsonl",
            "strategy_plan.json",
            "pilot.json",
            "one_game.json",
            "round_review.json",
            "preflight.json",
            "game.wav.json",
            "interventions.jsonl",
            "intervention_status.jsonl",
            "interventions_error.txt",
            "主控记录.md",
            "coach_messages.jsonl",
            "coach_receipts.jsonl",
            "coach_replies.jsonl",
        ):
            if (D / n).is_file():
                z.write(D / n, n)
        z.writestr(
            "读我.txt",
            "事件时间 = token 毫秒除 1000 后减 game.json 的 start。decision_trace.parts 保留各程序当时可用的决策结果，可能来自缓存。device 按 ticket 对照 accepted、press 和回执。缺记录不等于成功。".encode(
                "utf-8"
            ),
        )


HTML = """<!doctype html><html lang="zh"><meta charset="utf-8"><title>普通匹配 · 决策回放</title><style>
*{box-sizing:border-box}body{margin:0;background:#0c1723;color:#deebf1;font:15px/1.65 "Microsoft YaHei",sans-serif}
main{max-width:1280px;margin:auto;padding:20px}header{position:sticky;top:0;background:#0c1723;padding:12px 0;z-index:2;border-bottom:1px solid #345}
section{display:grid;grid-template-columns:minmax(0,1fr);gap:12px}
.wrap{display:grid;grid-template-columns:minmax(0,55fr) minmax(0,45fr);gap:18px;margin-top:14px}
video{width:100%;background:#101820;display:block;margin-bottom:14px;border-radius:10px}aside{align-self:start;position:sticky;top:175px}
@media(max-width:900px){.wrap{display:block}aside{position:static}header{position:static}}
h1{font-size:22px;display:inline;margin-right:22px}small{color:#9cb4cb}article{background:#162638;border-radius:9px;padding:14px 18px;overflow-wrap:anywhere}
h2{font-size:16px;margin:0 0 10px;color:#76e2c1}b{color:#f2c178}input{width:100%;accent-color:#70dabc}
pre{font:14px/1.55 Consolas,"Microsoft YaHei";white-space:pre-wrap;max-height:380px;overflow:auto}select,button{border:1px solid #345;background:#1b3045;color:white;border-radius:6px;padding:7px 14px}button{cursor:pointer}
#stat{font-size:17px;color:#fbcc83;margin:8px 0}.all{grid-column:1/-1}p{margin:6px 0;border-bottom:1px solid #294056;padding:5px 0}@media(max-width:780px){section{grid-template-columns:1fr}}</style>
<main><header><h1>普通匹配 · 决策回放</h1><select id="st"></select> <button id="prev">上一帧</button> <button id="next">下一帧</button> <button id="act">下一次操作</button>
<div id="stat"></div><input type="range" min="0" id="tick"><small>按成片时间查看抽样快照。候选和评分可能来自缓存，实际操作以按下和回执为准。方向键切换快照。</small></header><div class="wrap"><aside><video controls playsinline preload="metadata" id="film" src="movie.mp4"></video><small>把本页与原名 MP4 放在同一目录即可同步播放。也可手动选择本地录像。</small><input id="videoPick" type="file" accept="video/mp4"><div id="now"></div></aside><section id="body"></section></div></main><script>
const rows=/*ROWS*/,jobs=/*JOBS*/,el=id=>document.getElementById(id),slider=el('tick'),st=el('st');
slider.max=rows.length-1;slider.value=0;
for(let name of new Set(rows.map(r=>r.stage)))st.add(new Option(name,name))
function node(tag,txt,parent){let e=document.createElement(tag);e.textContent=txt;parent.append(e);return e}
function block(title,wide){let c=node('article','',el('body'));if(wide)c.className='all';node('h2',title,c);return c}
const words={buy:'买入',sell:'出售',roll:'刷新',equip:'装备',level:'升级',move:'移动',loot:'拾取',inspect:'核对',choose:'选择',walk:'走位',anvil:'开锻造器',close:'关闭',confirmed:'已确认',failed:'失败',sent:'已发送',unresolved:'待核',skip:'跳过',temporary:'过渡'};
const desc=j=>[words[j.kind]||j.kind,j.name,j.item,j.src,j.dst?'→ '+j.dst:j.pos,j.reason].filter(Boolean).join(' ');
const film=el('film');
el('videoPick').onchange=e=>{if(e.target.files[0]){film.src=URL.createObjectURL(e.target.files[0]);film.currentTime=rows[+slider.value].t}};
film.ontimeupdate=()=>{let i=rows.findLastIndex(v=>v.t<=film.currentTime);if(i>=0&&i!==+slider.value)draw(i,false)};
function draw(i,seek=true){slider.value=Math.min(rows.length-1,Math.max(i,0));const r=rows[+slider.value];st.value=r.stage;el('body').replaceChildren();if(seek&&film.readyState)film.currentTime=r.t;
el('now').textContent=r.hold||((r.trace.调度&&desc(r.trace.调度))||"当前快照无选定动作");
el('stat').textContent=r.at+'　'+r.stage+'　'+({prepare:'备战',combat:'战斗',choice:'选择'}[r.phase]||'切换或待核')+'　'+(r.hp??'?')+' 血　'+(r.gold??'?')+' 金　'+(r.level??'?')+' 级';
let c=block('商店与购买理由');node('b','留牌　'+(r.trace.面板.留牌||'待核'),c);node('div',r.trace.面板.经济提示||'',c);for(let j of Array.isArray(r.trace.商店)?r.trace.商店:[])node('p',[j.slot,j.name,words[j.action]||j.action,j.reason].filter(Boolean).join(' · '),c);
if(!r.trace.商店?.length)node('small',r.hold||'此帧无可用商店决策',c);
c=block('前后 3 秒的实际调度');for(let j of jobs.filter(j=>Math.abs(j.t-r.t)<3))node('p',j.t.toFixed(2)+'s　'+desc(j.job)+' · '+(words[j.out]||j.out)+' · '+j.source+' · '+(j.press.length?'已按下':'无按下记录'),c);
if(!c.querySelector('p'))node('small','此窗口无调度记录',c);
c=block('弈子与装备',true);node('div',Object.entries(r.roster||{}).map(([k,p])=>k+' '+p.name+p.stars+'★ '+(p.gear||[]).join('、')).join('　'),c);node('small','装备栏　'+(r.items||[]).join('、'),c);
for(let [key,x] of Object.entries(r.trace))if(x&&key!=='商店'&&Object.keys(x).length)node('pre',JSON.stringify(x,null,2),block(key+' · 计算记录'))}
slider.oninput=()=>draw(+slider.value);st.onchange=()=>draw(rows.findIndex(r=>r.stage===st.value));el('prev').onclick=()=>draw(+slider.value-1);el('next').onclick=()=>draw(+slider.value+1);
el('act').onclick=()=>{let j=jobs.find(z=>z.t>rows[+slider.value].t+.05);if(j){let i=rows.findIndex(r=>r.t>=j.t);if(i>=0)draw(i)}};
document.onkeydown=e=>{if(e.target===slider||e.target===st||e.target===film)return;if(e.key==='ArrowLeft')draw(+slider.value-1);if(e.key==='ArrowRight')draw(+slider.value+1)};draw(0)
</script></html>"""
if __name__ == "__main__":
    export(Path(sys.argv[1]), "--sample" not in sys.argv)
