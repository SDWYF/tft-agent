from vision.frames import *
from orders.board_vision import layout,detect
from orders.visual_memory import *
def scene(i):
 return load(DIR/'practice'/f'trial{i:02d}.jpg')
def roi(f,x,y):
 return f[round((y+6)*2.4):round((y+47)*2.4),round((x-19)*2048/852):round((x+20)*2048/852)]
def desc(f,b,x,y):
 p=roi(f,x,y)
 q=roi(b,x,y)
 diff=cv2.cvtColor(p,cv2.COLOR_BGR2LAB).astype(np.float32)-cv2.cvtColor(q,cv2.COLOR_BGR2LAB).astype(np.float32)
 mask=np.sum(diff**2,axis=2)>32**2
 hsv=cv2.cvtColor(p,cv2.COLOR_BGR2HSV)
 H,S,V=cv2.split(hsv)
 mask=mask&(S>60)&(V>42)
 h=cv2.calcHist([hsv],[0,1],mask.astype(np.uint8),[24,4],[0,180,0,256])
 return np.sqrt(h/max(1.,h.sum())).ravel(),int(mask.sum())
s={i:scene(i) for i in range(3,15)}
a={i:desc(s[i],s[11],180,313) for i in range(3,9)}
for i in range(11,15):
 for k,(x,y) in [('妮蔻',(428,267)),('瑟提',(179,305))]:
  if i==11 and k=='瑟提':continue
  r,n=desc(s[i],s[7] if k=='妮蔻' else s[11],x,y)
  print(i,k,n,' '.join(str(round(float(r@q),3)) for q,t in a.values()))
print('seed',[(i,v[1]) for i,v in a.items()])
