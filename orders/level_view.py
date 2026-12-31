"""Render a self-contained read-only view of offline lineup plans."""

import json


def render(payload) -> str:
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return HTML.replace("/*PAYLOAD*/", data.replace("<", r"\u003c"))


HTML = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>普通匹配 · 分级阵容</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#0c1723;color:#deebf1;font:14px/1.55 "Microsoft YaHei",sans-serif}
main{max-width:1320px;margin:auto;padding:0 18px 18px}
header{position:sticky;top:0;background:#0c1723;padding:14px 0 10px;z-index:2;border-bottom:1px solid #345}
.bar,.line,h2{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
h1{font-size:21px;margin:0 8px 0 0}h2{font-size:16px;color:#76e2c1;margin:0 0 9px}
small,.muted{color:#a6bed2;font-size:12px;font-weight:400}b{color:#f2c178}
a{color:#8dccff;font-size:13px;font-weight:400;text-underline-offset:3px}
select,button{border:1px solid #39516a;background:#1b3045;color:white;border-radius:6px;padding:6px 10px;font:inherit;cursor:pointer}
select{max-width:100%}button:hover,select:hover{border-color:#76e2c1}
button:focus-visible,select:focus-visible,a:focus-visible{outline:2px solid #f2c178;outline-offset:2px}
#levels{display:grid;grid-template-columns:repeat(10,minmax(0,1fr));gap:5px;margin:10px 0 7px}
#levels button{padding:5px 0}button[aria-pressed=true]{background:#76e2c1;color:#0c1723;border-color:#76e2c1;font-weight:bold}
#jump{color:#f2c178}#required{color:#ffbd89;font-weight:bold}
.wrap{display:grid;grid-template-columns:minmax(0,55fr) minmax(0,45fr);gap:14px;margin-top:12px}
section{min-width:0;display:flex;flex-direction:column;gap:12px}
article{background:#162638;border-radius:9px;padding:13px 15px;overflow-wrap:anywhere}
#board{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:4px;padding-right:6.5%;margin-bottom:10px}
.cell{display:flex;flex-direction:column;align-items:center;justify-content:center;min-height:67px;background:#101e2c;
border-radius:6px;color:#7490aa;padding:3px 1px;overflow-wrap:anywhere;text-align:center;font-size:11px}
.even{transform:translateX(50%)}
.unit{background:#20374e;border:1px solid var(--cost);color:#fff;font-size:13px;line-height:1.4}
.unit strong{color:var(--cost);font-size:11px}.unit small{font-size:11px;color:#c9d9ea}
.unit.active{outline:2px solid #f2c178;background:#304965}
.changes{display:grid;grid-template-columns:auto 1fr;gap:4px 10px}
.add{color:#86e4c5}.remove{color:#ffc391;margin-left:10px}
.note{display:grid;grid-template-columns:auto 1fr;gap:10px;padding:6px 0;border-top:1px solid #294056}
.note:first-child{border:0;padding-top:0}.note:last-child{padding-bottom:0}
.note b{white-space:nowrap}.note span{min-width:0}
#gear{width:100%;border-collapse:collapse;font-size:13px}
td{text-align:left;vertical-align:top;padding:6px 5px;border-top:1px solid #30455b}
td:first-child{width:30%;padding-left:1px}td:last-child{width:70%}
td button{background:none;padding:0;text-align:left;border:0;font-weight:bold}
td small{display:block}tr.active{background:#29445a}tr.active button{color:#f2c178}
footer{padding:12px 0;color:#a6bed2;font-size:12px}
@media(max-width:980px){.wrap{grid-template-columns:minmax(0,1fr)}header{position:static}}
@media(max-width:600px){
main{padding:0 7px 12px}article{padding:10px}.bar{gap:6px}h1{font-size:19px}
select{width:100%}.line{gap:4px 8px}#levels{gap:3px}#levels button{font-size:12px}
#board{gap:2px}.unit{font-size:11px}.unit strong,.unit small{font-size:10px}.cell{min-height:65px}
.changes{font-size:12px;gap:4px 6px}.remove{margin-left:5px}.note{gap:6px}
}
</style></head>
<body><main>
<header>
<div class="bar"><h1>普通匹配 · 分级阵容</h1>
<select id="routes" aria-label="阵容"></select><button id="jump"></button>
<span id="meta" class="muted"></span></div>
<nav id="levels" aria-label="选择人口"></nav>
<div class="line" id="core" aria-live="polite"></div>
</header>
<div class="wrap">
<section>
<article><h2 id="title"></h2>
<div id="board" aria-label="四排七列站位，从前排到后排"></div>
<div id="changes" class="changes"></div></article>
<article><h2>过渡与转阵</h2><div id="plan"></div></article>
</section>
<section>
<article><h2>装备分配 <small>点击棋子，可在棋盘与表格中同时标记</small></h2>
<table id="gear" aria-label="装备及站位依据"><tbody id="rows"></tbody></table></article>
<article><h2>解锁与替补 <small>以实际解锁和商店来牌为准</small></h2><div id="locks"></div></article>
</section>
</div>
<footer>星级为培养目标。上下场与过渡为本地推演，逐棋子的站位和装备依据见表格。外部攻略链接需联网打开。可用 ← → 切换等级。</footer>
</main>
<script type="application/json" id="payload">/*PAYLOAD*/</script>
<script>
const el=id=>document.getElementById(id);
const data=JSON.parse(el('payload').textContent), routes=data.routes, picker=el('routes');
const costs=['','#d7e2ed','#7ce7ae','#7dcaff','#dcb1ff','#ffce72'];
function add(parent,tag,text='',cls=''){
  const n=document.createElement(tag); n.textContent=text; n.className=cls; parent.append(n); return n;
}
function link(parent,label,url){
  if(!/^https?:\/\//i.test(url||''))return;
  const a=add(parent,'a',label);a.href=url;a.target='_blank';a.rel='noopener noreferrer';
}
function note(parent,label,text){
  const line=add(parent,'div','','note');add(line,'b',label);return add(line,'span',text);
}
function change(label,up,down){
  add(el('changes'),'b',label);const line=add(el('changes'),'div');
  if(up.length)add(line,'span','上 '+up.join('、'),'add');
  if(down.length)add(line,'span','下 '+down.join('、'),'remove');
  if(!up.length&&!down.length)line.textContent='保持当前阵容';
}
function mark(pos){
  const clear=el('board').querySelector('.active')?.dataset.pos===pos;
  document.querySelectorAll('[data-pos]').forEach(n=>n.classList.toggle('active',!clear&&n.dataset.pos===pos));
}
function unit(u){
  const tr=add(el('rows'),'tr');tr.dataset.pos=u.pos;
  const who=add(tr,'td'),gear=add(tr,'td');
  add(who,'button',u.name).onclick=()=>mark(u.pos);
  add(who,'small',u.pos+' · '+u.role+(u.star_cap>u.stars?' · 可追'+u.star_cap+'星':''));
  add(who,'small','站位 · '+(u.slot_source||'推演'));
  add(gear,'b',u.policy||'备选');
  add(gear,'div',u.gear.length?u.gear.join('、'):'暂无指定装备');
  if(u.special?.length)add(gear,'small','有条件再选 · '+u.special.join('、'));
  add(gear,'small','装备 · '+(u.gear_source||(u.gear.length?'推演':'未指定')));
  if(u.condition||u.alternate){
    const detail=note(el('locks'),u.name,u.condition||'');
    if(u.alternate)add(detail,'div','替补 · '+u.alternate,'add');
  }
}
function draw(level){
  const r=routes[picker.selectedIndex],s=r.stages.find(v=>v.level===level)||r.stages[0];
  current=s.level;
  for(const id of ['core','title','board','rows','changes','locks','plan'])el(id).textContent='';
  for(const b of el('levels').children)b.setAttribute('aria-pressed',String(+b.value===current));
  el('jump').textContent='搜牌等级 '+r.level+' 级';
  r.core.forEach((name,i)=>add(el('core'),'span',['主C','副C','主坦'][i]+' · '+name));
  if(r.requires)add(el('core'),'b','前提 · '+r.requires).id='required';
  link(el('core'),'阵容攻略',r.url);
  add(el('title'),'span',current+' 级站位');
  add(el('title'),'small','上方为前排 · '+s.units.length+' 人');
  if(s.source)link(el('title'),'本级站位参考',s.source);
  else add(el('title'),'small','无同级参考 · 站位推演');
  const byPos=new Map(s.units.map(u=>[u.pos,u]));
  for(let i=0;i<28;i++){
    const row=Math.floor(i/7)+1,pos='r'+row+'c'+(i%7+1),u=byPos.get(pos);
    const cell=add(el('board'),u?'button':'div',u?'':pos,'cell'+(row%2?'':' even'));
    if(!u)continue;
    cell.classList.add('unit');cell.dataset.pos=pos;cell.style.setProperty('--cost',costs[u.cost]||'#ffce72');
    cell.title=[pos,u.name,u.role,u.policy,...u.gear].filter(Boolean).join(' · ');
    cell.onclick=()=>mark(pos);
    add(cell,'strong',u.cost+'费 '+('★'.repeat(u.stars)));
    add(cell,'span',u.name);add(cell,'small',(u.policy||'备选').split('→')[0]);
  }
  change(current===1?'开局':'本级',s.added,s.removed);
  if(current<10)change('升至 '+(current+1)+' 级',s.next_add,s.next_remove);
  for(const [key,label] of [['early','前期'],['mid','中期'],['late','后期'],['exit','转阵']])note(el('plan'),label,r[key]);
  s.units.forEach(unit);
  if(!el('locks').children.length)add(el('locks'),'span','本级上场棋子暂无额外解锁条件。','muted');
}
let current=1;
el('meta').textContent=[data.patch,data.date].filter(Boolean).join(' · ');
for(const r of routes){
  const tank=r.name.includes(r.core[2])?'':' · '+r.core[2];
  picker.add(new Option('#'+r.rank+'  '+r.tier+'  '+r.name+tank,r.id));
}
for(let i=1;i<=10;i++){const b=add(el('levels'),'button',i+'级');b.value=i;b.onclick=()=>draw(i)}
picker.onchange=()=>draw(current);
el('jump').onclick=()=>draw(routes[picker.selectedIndex].level);
document.addEventListener('keydown',e=>{
  if(e.target===picker||e.altKey||e.ctrlKey||e.metaKey)return;
  if(e.key==='ArrowLeft'&&current>1)draw(current-1);
  if(e.key==='ArrowRight'&&current<10)draw(current+1);
});
draw(routes[0].level);
</script></body></html>"""
