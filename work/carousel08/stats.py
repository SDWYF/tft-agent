from pathlib import Path
import json,cv2,numpy as np
from orders.recordings import open_recording
from orders.session_paths import session_path
W=Path("work/carousel08")
O=Path("outputs/普通匹配第七局/选秀")
cv2.setNumThreads(2)
def video(n):return open_recording(session_path("normal0"+str(n))/"game.mkv")
def frame(v,t):
 v.set(0,t*1000);ok,a=v.read(); assert ok,t
 return cv2.resize(a,(2048,1152),interpolation=cv2.INTER_CUBIC)
idx=json.loads((W/'idx.json').read_text(encoding="utf8"))

def sample(k,i):
 a=cv2.imdecode(np.fromfile(W/f'{k}-{i:03}.jpg',np.uint8),1);f=np.zeros((1152,2048,3),np.uint8);f[68:1036,576:1472]=a;return f

cases=json.loads((W/'observed.json').read_text(encoding='utf8'))
from orders import carousel
from orders.carousel_intercept import bar
import json
all_pairs=[]
summaries=[]
for k,obs in cases.items():
 def stable(j):
  return [r for r in obs[j]["items"] if r["score"]>=.80 and r["margin"]>=.09]
 points=[]
 for i in range(30,len(obs)-8):
  now=stable(i)
  hist=[dict(t_ms=obs[j]['t']*1000,candidates=stable(j)) for j in range(i-6,i-1)]
  w=carousel._velocity(dict(t_ms=obs[i]['t']*1000,candidates=now,history=hist),[1031,386],.65)
  if not w or not .18<w<.61:continue
  for r in now:
   b=[q for q in stable(i+6) if q["item"]==r["item"]]
   if len(b)!=1 or sum(q["item"]==r["item"] for q in now)!=1:continue
   dst=[b[0]["x"],b[0]["y"]];p=[r["x"],r["y"]]
   pred=carousel._predict(p,[1031,386],.65,w,1)
   points.append((w,np.linalg.norm(np.array(pred)-dst),np.linalg.norm(np.array(p)-dst)))
 all_pairs.extend(points)
 z=idx[k];gate=next(p["t"] for p in obs if p["t"]>6 and p["white"]<.23)
 angles,errors,old=np.array(points).T
 summaries.append(dict(session=k,first=z["first"],gate=gate,walk=z['mov'],pairs=len(points),omega=round(float(np.median(angles)),4),median=round(np.median(errors),2),p90=round(np.percentile(errors,90),2),static_median=round(np.median(old),2)))
vel=np.array(all_pairs)
results=dict(total=len(vel),p50=np.round(np.median(vel,axis=0),3).tolist(),p90=np.round(np.percentile(vel,90,axis=0),3).tolist(),rows=summaries)
print(results["total"],results["p50"],results["p90"])
print([(r["session"],r["gate"]) for r in summaries])
(O/"轨迹核验.json").write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding="utf8")

