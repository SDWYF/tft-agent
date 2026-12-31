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

import time
from orders.carousel_intercept import DraftTracker
targets=["鬼索的狂暴之刃","朔极之矛","珠光护手","狂徒铠甲","巨龙之爪","纳什之牙"]
rows=[]
for k,z in idx.items():
 tr=DraftTracker();tr.prime(dict(mode="normal",health=z['hp'],items=z['items']),dict(top_items=targets))
 times=[]
 ring=[]
 for i in range(18,int((z["last"]-z["first"])*6)-3):
  if i%2:continue
  f=sample(k,i);t=time.perf_counter();s=tr.observe(f,dict(mode="normal",stage=z["stage"],health=z["hp"]),i*1000/6);times.append((time.perf_counter()-t)*1000)
  ring.append(s)
  if s.get('input_request'):break
 print(k,z['hp'],round(i/6,2),tr.barrier,tr.gate,s.get('reason'),s.get('move'),tr.last_bar,s.get('omega_rad_s'),len(tr.omegas),np.round(np.percentile(times,[50,95]),1))
 rows.append(dict(session=k,t=round(i/6,2),gate=tr.gate,reason=s.get("reason"),move=s.get("move"),omega=s.get("omega_rad_s"),p50=round(np.median(times),3),p95=round(np.percentile(times,95),3),primary=s.get("primary"),ranking=s.get("ranking")))
(O/'回放决策.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding="utf-8")

