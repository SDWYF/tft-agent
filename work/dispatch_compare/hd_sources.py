"""From repository root run python -X utf8 -B -m work.dispatch_compare.hd_sources.
This script reads code and labels only. It never touches the source videos.
"""
from pathlib import Path
from collections import Counter
import ast
import json
import sys
base=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(base))
from orders.piece_reader import evaluation_cases,EXTRA
from orders.board_vision import SAMPLES
from orders.hd_shop import populations
from standings.verify import targets
from vision.frames import SOURCES
outdir=base/"work/duo_review"
assert outdir.is_dir()
def read(p):
    return json.loads((base/p).read_text(encoding="utf-8"))
def source(p):
    return ast.parse((base/p).read_text(encoding="utf-8"))
def val(p,n):
    for z in ast.walk(source(p)):
        if isinstance(z,ast.Assign) and any(isinstance(t,ast.Name) and t.id==n for t in z.targets):
            return ast.literal_eval(z.value)
    raise KeyError((p,n))
def call(p,n):
    for z in ast.walk(source(p)):
        if isinstance(z,ast.Call) and isinstance(z.func,ast.Name) and z.func.id==n:
            yield z
def span(part,t,label,end=None):
    end=t if end is None else end
    assert part in SOURCES and 0<=t<=end<=durations[part],(part,t,end,label)
    spans.append((part,float(t),float(end),label))
def write(target,obj):
    material=json.dumps(obj,ensure_ascii=False,indent=2)+"\n"
    path=outdir/target
    if path.exists():
        if path.read_text(encoding="utf-8")!=material:
            raise FileExistsError(path)
    else:
        with path.open("x",encoding="utf-8",newline="\n") as f: f.write(material)
durations={c:read("data/vision_s19/hd/"+name+"_1080p.json")["duration"] for c,name in SOURCES.items()}
spans=[]
for part,records in val("standings/calibrate.py","CAL").items():
    for t,*_ in records:span(part,t,"standings/calibrate.CAL")
for row in (base/"standings/traits.txt").read_text(encoding="utf-8").splitlines():
    if not row or row.startswith("#"): continue
    ident=row.split()[0]
    span(ident[0],int(ident[1:]),"standings/scout.traits")
for (c,t),group in targets().items():
    for tag in group:span(c,t,"standings/verify."+tag,t+(.22 if tag!="review" else 0))
for part,t,dur in val("standings/continuous.py","WINDOWS"):span(part,t,"standings/continuous.WINDOWS",t+dur)
for tag,part,t,end in val("orders/check_table.py","CLIPS"):span(part,t,"orders/check_table.CLIPS",end)
for p,code in [("orders/verify_joint.py","sec, health, rank, away"),("orders/verify_service_flow.py","point")]:
    loops=[z for z in ast.walk(source(p)) if isinstance(z,ast.For) and ast.unparse(z.target).strip("()")==code]
    assert len(loops)==1,(p,len(loops))
    durations_found={ast.literal_eval(k.value) for z in ast.walk(loops[0]) if isinstance(z,ast.Call) for k in z.keywords if k.arg=="duration_s"}
    assert len(durations_found)==1
    duration=durations_found.pop()
    for row in ast.literal_eval(loops[0].iter):
        t=row[0]if isinstance(row,tuple) else row
        span("A",t,p,t+duration)
for z in ast.walk(source("orders/hud_reader.py")):
    if isinstance(z,ast.FunctionDef) and z.name=="_hd_diagnostic":
        for stmt in z.body:
            if isinstance(stmt,ast.Assign) and ast.unparse(stmt.targets[0])=="values":
                for t in ast.literal_eval(stmt.value):span("E",t,"orders/hud_reader._hd_diagnostic")
for p,fun in [("orders/test_gear_reader.py","hd_frames"),("orders/alignment.py","paired")]:
    for z in call(p,fun):
        c=ast.literal_eval(z.args[0])
        for t in ast.literal_eval(z.args[1]):span(c,t,p)
for c,t,_ in SAMPLES:span(c,t,"orders/board_vision.SAMPLES")
for c,t,_ in EXTRA:span(c,t,"orders/piece_reader.EXTRA")
for c,times,_ in evaluation_cases():
    for t in times:span(c,t,"orders/piece_reader.evaluation_cases")
for key in ["cards","balances"]:
    for _,c,t,*_ in read("orders/shop_anchors.json")[key]:
        span(c,t,"orders/hd_shop."+key)
for key,c,labels in populations():
    for t in labels:span(c,t,"orders/hd_shop.populations."+key)
for p,fun in [("orders/check_stream_vision.py","measure"),("orders/test_stream_vision.py","iter_frames")]:
    for z in call(p,fun):
        kw={k.arg:ast.literal_eval(k.value)for k in z.keywords if k.arg in ("start_s","duration_s") and isinstance(k.value,ast.Constant)}
        t=kw.get("start_s")
        if t and t>10: span("E",t,p,t+kw.get("duration_s",0))
# Conservative reserve for all matching HUD markers and reference annotations.
for key in ("xp","count","extra_round"):
    for c,t,*_ in read("orders/hud_anchors.json")[key]:
        if c not in SOURCES:
            ref=next(r for r in read("data/vision_s19/frames.json") if r["id"]==c)
            c,t=ref["part"],ref["time_s"]
        span(c,t,"reserve/hud_anchors."+key)
for row in read("data/vision_s19/frames.json"):span(row["part"],row["time_s"],"reserve/vision/frames.json")
for row in read("data/vision_s19/holdout/times.json"):span("A",row["sec"],"reserve/vision/holdout")
counts=Counter(s[3]for s in spans)
assert counts["orders/check_stream_vision.py"]>=1 and counts["orders/test_stream_vision.py"]>=1
assert counts["orders/hud_reader._hd_diagnostic"]>=20
assert counts["orders/alignment.py"]>=8 and counts["orders/test_gear_reader.py"]>=10
merged={k:[] for k in SOURCES}
for c,start,end,key in sorted(spans):
    lo,hi=max(0,round(start-.35,6)),min(durations[c],round(end+.35,6))
    m=merged[c]
    if m and lo<=m[-1][1]+1.0:
        m[-1][1]=max(m[-1][1],hi)
    else:m.append([lo,hi])
for c,t,stop,key in spans:
    assert any(a<=t<=stop<=b for a,b in merged[c])
write("hd_intervals.json",merged)
stats={c:dict(duration=round(sum(b-a for a,b in m),4),intervals=len(m),refs=sum(s[0]==c for s in spans))for c,m in merged.items()}
write("hd_intervals_sources.json",dict(pad_sec=.35,join_below_sec=1.0,sources=SOURCES,stats=stats,counts=counts,raw=sorted(spans)))
print(stats,counts)
