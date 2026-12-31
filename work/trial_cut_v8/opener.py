"""Original, procedural title design. Execute from its own folder with python -X utf8 opener.py."""
import numpy as np, cv2,math
from PIL import Image,ImageFont,ImageDraw
from pathlib import Path
cv2.setNumThreads(3)
W,H=1920,1080
Y,X=np.mgrid[0:H,0:W].astype('float32')
rng=np.random.default_rng(44)
def col(hex):return tuple(bytes.fromhex(hex))
def field(x,y,rx,ry):return np.exp(-(((X-x)/rx)**2+((Y-y)/ry)**2))[:,:,None]
def clip(m):return np.clip(m,0,255).astype(np.uint8)
def blend(m,a,b):return m*(1-b)+a*b
def line(m,p,c,w=1):cv2.polylines(m,[np.int32(p)],False,col(c),w,cv2.LINE_AA)
def poly(m,p,c):cv2.fillPoly(m,[np.int32(p)],col(c),cv2.LINE_AA)
def soft(m,r):return cv2.GaussianBlur(m,(0,0),r)
def lit(m,p,r,c):m+=field(*p,r,r*.58)*np.array(col(c),np.float32)
def plane(p):
 x,y=p
 return (1363+x-y*.48,488+y*.65+x*.12)
def hexpad(a,b,r):
 return np.array([plane((a+r*math.cos((k+.5)*math.pi/3),b+r*math.sin((k+.5)*math.pi/3))) for k in range(6)])
def scene():
 m=np.full((H,W,3),(10,11,14),'float32')+field(1400,380,670,520)*[42,46,54]
 m=clip(m)
 for row in range(-7,9):
  for j in range(-11,11):
   p=hexpad((j+.5*(row%2))*180,row*156,96)
   for z,c in [(15,'0A0A0B'),(3,'303134'),(1,'464749'),(0,'1A1B1D')]:poly(m,p+[0,z],c)
   line(m,list(p[:4]),'434348')
   if (j*3+row)%6==0:line(m,[p[2],p[2]*.78+p[1]*.22],'7B7B79',2)
 m=m.astype('float32')
 m+=field(1520,60,500,350)*[58,61,64]+field(1475,580,410,270)*[72,39,8]
 # The four tracks approach from off-stage. One bright path exits at the pointer.
 tr=np.zeros_like(m,dtype=np.uint8)
 for k in range(4):
  x=21*k
  ps=[(2040,773+x),(1830,747+x),(1629-x*.22,555+x),(1440,534+x)]
  line(tr,ps,'BE651A',2)
  line(tr,[ps[2],ps[3]],'FFD066',3)
  pos=np.array(ps[1])*.18*k+np.array(ps[2])*(1-.18*k)
  cv2.circle(tr,tuple(np.int32(pos)),4,col('FFF5CD'),-1,cv2.LINE_AA)
  lit(m,pos,18,'B94A00')
 line(tr,[(1180,247),(988,220),(826,65),(490,28)],'DD7E14',2)
 m+=tr+soft(tr,10).astype(float)*1.75
 m*=np.clip((X-600)/670,0,1)[:,:,None]*.91+.09
 m+=field(1140,394,320,470)*[12,10,7]
 shade=np.clip(1-((X-990)/1310)**2*.5-((Y-550)/701)**2*.59,.16,1)
 m*=shade[:,:,None]
 # Machined cursor with polished cut edges, separate bright circuitry and cast shadow.
 p=np.array([(1177,247),(1647,458),(1475,522),(1649,703),(1523,784),(1352,591),(1219,728)],float)
 sh=np.zeros((H,W),'uint8')
 cv2.fillPoly(sh,[np.int32(p+[2,92])],255)
 m*=1-(soft(sh,27)/255*.86)[:,:,None]
 lit(m,(1350,707),274,'783901');lit(m,(1450,802),295,'783F05')
 for k in range(66,0,-1):
  q=p+[0,k]
  for i in range(len(q)):
   color=[(68,67,66),(38,38,38),(75,73,72),(53,52,49),(38,38,38),(68,67,66),(20,18,15)][i]
   v=1.4+.32*math.sin(k*.18)-.6*(k>34)
   c=(255,163,21) if 47<=k<56 else tuple(float(i*v) for i in color)
   cv2.line(m,tuple(np.int32(q[i])),tuple(np.int32(q[(i+1)%len(q)])),c,2,cv2.LINE_AA)
 lit(m,(1520,834),108,'F37D09');lit(m,(1225,781),66,'ED7202')
 mask=np.zeros((H,W),'uint8');cv2.fillPoly(mask,[np.int32(p)],255,cv2.LINE_AA)
 d=cv2.distanceTransform(mask,cv2.DIST_L2,5)
 u,v=np.gradient(soft(np.minimum(d,12),1.4))
 spec=np.maximum(0,u*.68+v*.59+.4)**4*.5
 val=228-((X-1230)*.103+(Y-404)*.035)+np.sin((X*.68+Y)/55)*4.5
 val+=rng.normal(0,1.9,(H,W))
 val+=np.where(d<11,-80+u*50+v*55+spec*104,0)
 val+=np.where((d>=10)&(d<12),33,0)
 face=val[:,:,None]*[1.025,1.008,.966]
 m=blend(m,face,(mask/255)[:,:,None]);lit(m,(1188,257),80,'F27D17')
 m+=rng.normal(0,2,(H,W,1))
 return clip(m)
def text(m,x,y,s,size,c='F7F5EF',weight=0,lean=0,font='msyhbd.ttc',tracking=0):
 ft=ImageFont.truetype(__import__('os').getenv('WINDIR','.')+'/Fonts/'+font,size*2)
 a=Image.new('L',(math.ceil((ft.getlength(s)+len(s)*tracking*2)+100),size*4));dr=ImageDraw.Draw(a)
 for i,l in enumerate(s):dr.text((int(30+ft.getlength(s[:i])+tracking*2*i),0),l,font=ft,fill=255,stroke_width=weight*2)
 a=a.crop(a.getbbox());a=np.array(a)
 if lean:a=cv2.warpAffine(a,np.float32([[1,-lean,lean*a.shape[0]],[0,1,0]]),(a.shape[1]+int(lean*a.shape[0])+2,a.shape[0]))
 a=cv2.resize(a,None,fx=.5,fy=.5,interpolation=cv2.INTER_AREA)
 h,w=a.shape;roi=m[y:y+h,x:x+w];roi[:]=blend(roi,np.array(col(c)),(a/255)[:,:,None])
def plate():
 m=scene()
 for i in range(4):
  x=136+18*i;poly(m,[(x,182),(x+11,182),(x+23,150),(x+12,150)],'FFAE21')
 text(m,239,150,'云顶之弈',32,tracking=4)
 line(m,[(412,166),(498,166)],'575654',2)
 text(m,522,151,'发条鸟的试炼   /   30 关',30,'BEBFBF',font='msyh.ttc',tracking=2)
 text(m,130,330,'基于 Codex 多智能体协同的',78,'F8F7F2',weight=1,lean=.075,tracking=2)
 text(m,119,462,'云顶之弈全自动对局系统',93,'FFB328',weight=2,lean=.085,tracking=1)
 line(m,[(134,640),(1050,640)],'595853',2)
 text(m,134,721,'全程无人工指挥',51,'FFD079',weight=1)
 line(m,[(553,729),(553,771)],'73777A',2)
 text(m,601,721,'未使用 SkyDive',51,'FAFAFC',weight=1)
 for j in range(4):poly(m,[(140+j*24,903),(153+j*24,903),(169+j*24,869),(156+j*24,869)],'5CE5D3')
 text(m,272,865,'四个智能体   /   一套键鼠',40,'62E8D1',tracking=3)
 return m
