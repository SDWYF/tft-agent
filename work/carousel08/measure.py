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
from orders.carousel_intercept import icons
import time
for n in (7,8):
 v=video(n)
 for k,z in idx.items():
  if int(k[0])!=n:continue
  v.set(0,z['first']*1000)
  for i in range(round((z["last"]-z["first"])*6)):
   ok,a=v.read()
   if not ok:break
   img=cv2.resize(a[:,540:1380],(896,1152),interpolation=cv2.INTER_CUBIC)[68:1036]
   cv2.imencode('.jpg',img,[1,87])[1].tofile(str(W/f'{k}-{i:03}.jpg'))
   for _ in range(4):v.grab()
 v.release()
cases={}
for k,z in idx.items():
 a=[];frames=sorted(W.glob(k+'-*.jpg'))
 for i,_ in enumerate(frames):
  f=sample(k,i)
  t=time.perf_counter()
  q=icons(f)
  lat=(time.perf_counter()-t)*1000
  m=cv2.cvtColor(f[168:868,600:1448],cv2.COLOR_BGR2HSV)
  lo,hi=((97,80,80),(119,255,255)) if k[0]=='8' else ((134,90,72),(154,255,255))
  pos=[(int(x+600),int(y+168)) for x,y,w,h,n in cv2.connectedComponentsWithStats(cv2.inRange(m,lo,hi))[2][1:] if 10<h<=19 and abs(w-z['hp']*1.1)<max(3,z['hp']*.05) and n>w*h*.72]
  r=f[892:964,962:1086]
  a.append(dict(t=round(i/6,3),items=q,lat=lat,pos=pos,white=round(float((r.min(2)>130).mean()),3)))
 cases[k]=a
(W/'observed.json').write_text(json.dumps(cases,ensure_ascii=False),encoding="utf8")

