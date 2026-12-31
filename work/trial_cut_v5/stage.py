from pathlib import Path
import json,math,subprocess as sp,cv2,numpy as np, functools
from PIL import Image,ImageDraw,ImageFont
cv2.setNumThreads(3)
P=Path('../trial_cut_v2');D=Path('../../outputs/第二局实录')
src=next(D.glob('*发布版.mp4'))
def read(f):return json.loads(Path(f).read_text(encoding='utf-8'))
def dump(f,j):Path(f).write_text(json.dumps(j,ensure_ascii=False,indent=2),encoding='utf-8')
def clock(t):return f'{int(t)//60:02}:{int(t)%60:02}'
old=read('../trial_cut/变速表.json')
of=np.concatenate([np.arange(a,b,v) for a,b,v,i,j in old])
masks=read('../trial_cut/遮挡坐标.json')
fr=np.r_[17408+np.arange(84)*8,18080+np.arange(312)*2,18704+np.arange(108)]
secs=fr/30
comm=[x for x in read(P/'通信事件.json') if secs[0]<=x[0]<=secs[-1]]
origin=read('../run2/trial_b.json')['wall']+8
def tx(s):return float(np.interp(s,secs,np.arange(504)/30))
actions=[]
for line0 in open('../run2/actions.jsonl',encoding='utf8'):
 a=json.loads(line0)
 if 590<=a['wall']-origin<=627:actions.append(a)
def ev(kind,lo=590):return next(a for a in actions if a['kind']==kind and a['wall']-origin>=lo)
assert ev('lookup')['advice']['summary']=='买第1 斯维因，组成对子'
assert ev('bought')['name']=='斯维因' and ev('result',625.9)['state']['gold']==9
assert len(comm)==4
summary=ev('lookup')['advice']['summary']
reason=ev('batch')['order']['why'].split('。')[0]+'。'
order='   '.join(ev('batch')['order']['actions'])
outfile=D/'智能体协作·20秒无旁白样片.mp4'
def C(h):return tuple(bytes.fromhex(h)[::-1])
white='F5F6F9';muted='A5A6B6';dim='77798D';bg='101118';gold='FFD77B';cyan='59E5D2';violet='B49BFF';blue='77BAFF';green='B8ED87'
A=cv2.LINE_AA
def pt(x,y):return int(round(x)),int(round(y))
def line(a,b,c,w=1):cv2.line(im,pt(*a),pt(*b),C(c),w,A)
def circle(x,y,r,c,w=-1):cv2.circle(im,pt(x,y),int(r),C(c),w,A)
def arc(x,y,r,a,b,c,w=1):cv2.ellipse(im,pt(x,y),(round(r),round(r)),0,a,b,C(c),w,A)
def fill(x,y,w,h,c):cv2.rectangle(im,pt(x,y),pt(x+w,y+h),C(c),-1)
def poly(p,c,w=0):
 if w:cv2.polylines(im,[np.int32(p)],True,C(c),w,A)
 else:cv2.fillConvexPoly(im,np.int32(p),C(c),A)
def sat(x):return max(0,min(1,x))
def ease(x):return (1-(1-sat(x))**3)
def blend(c,d,q):return ''.join('%02x'%round(a*(1-q)+b*q) for a,b in zip(bytes.fromhex(c),bytes.fromhex(d)))
@functools.lru_cache(800)
def glyph(s,sz,f):
 ft=ImageFont.truetype(__import__('os').getenv('WINDIR','.')+'/Fonts/'+{'b':'msyhbd.ttc','r':'msyh.ttc','m':'consolab.ttf','e':'bahnschrift.ttf'}[f],sz)
 l,t,r,b=ft.getbbox(s)
 pic=Image.new('L',(r-l+4,b-t+4))
 ImageDraw.Draw(pic).text((2-l,2-t),s,255,font=ft)
 return np.asarray(pic,dtype='float32')[:,:,None]/255
def put(x,y,s,sz,c=white,f='b',a=0,q=1):
 if not s:return x
 p=glyph(s,sz,f);h,w=p.shape[:2];x,y=round(x-a*w),round(y-h/2)
 assert 0<=x and x+w<=1920 and 0<=y and y+h<=1080,(x,y,s,w)
 area=im[y:y+h,x:x+w];area[:]=area+(np.array(C(c),np.float32)-area)*p*q
 return x+w
def typeout(t,at,x,y,s,sz,c=white,dur=.8,font='b'):
 age=t-at
 if age<0:return
 k=min(len(s),1+int(age/max(.025,dur)*len(s)))
 r=put(x,y,s[:k],sz,c,font)
 if age<dur+.1:fill(r+4,y-sz//2,3,sz,cyan)
def glow(x,y,r,c,p=1):
 x,y=pt(x,y);r=int(r)
 v,u=np.ogrid[-r:r,-r:r]
 alpha=(np.maximum(0,1-np.sqrt(u*u+v*v)/r)**2*p).astype(np.float32)
 l=max(x-r,0);k=max(y-r,0);rr=min(x+r,1920);b=min(y+r,1080)
 if l>=rr or k>=b:return
 area=im[k:b,l:rr];alpha=alpha[k-y+r:b-y+r,l-x+r:rr-x+r,None]
 area[:]=np.minimum(area.astype(np.float32)+np.array(C(c))*alpha,255)
def curved(p0,p1,p2,p3):
 u=np.linspace(0,1,141)[:,None];return np.float32((1-u)**3*p0+3*u*(1-u)**2*p1+3*u*u*(1-u)*p2+u**3*p3)
def stroke(ps,c,w=1):cv2.polylines(im,[np.int32(ps)],False,C(c),w,A)
def stream(ps,progress,c,trail=.45):
 if -.01<=progress<=1+trail:
  for j in range(25):
   a=progress-trail+j*trail/25;b=a+trail/25
   if b<=0 or a>1:continue
   l,r=round(sat(a)*140),round(sat(b)*140)
   if l<r:stroke(ps[l:r+1],blend('36394F',c,(j+1)/25),2+(j//12))
  if progress<=1:
   x,y=ps[int(140*sat(progress))];glow(x,y,31,c,.86);circle(x,y,6,white)
   k=max(1,int(140*sat(progress)))
   ang=math.atan2(*(ps[k]-ps[k-1])[::-1])
   for w in [-.59,.59]:line((x,y),(x-13*math.cos(ang+w),y-13*math.sin(ang+w)),white,3)
def symbol(x,y,k,c):
 if k==0:
  for dx,dy in [(0,-17),(-17,13),(17,13)]:
   line((x,y),(x+dx,y+dy),c,3);circle(x+dx,y+dy,6,c)
  circle(x,y,5,c)
 elif k==1:
  for f in [-1,1]:
   for g in [-1,1]:
    line((x+f*20,y+g*10),(x+f*20,y+g*19),c,3);line((x+f*10,y+g*19),(x+f*20,y+g*19),c,3)
  circle(x,y,10,c,3);circle(x,y,3,c)
 elif k==2:
  for i,z in enumerate([10,24,18,35]):fill(x-19+i*11,y+16-z,6,z,c)
 else:
  for i in range(3):
   yy=y+11*i
   stroke([(x-26,yy-9),(x,yy+4),(x+26,yy-9)],c,3)
  poly([(x-26,y-10),(x,y-24),(x+26,y-10),(x,y+4)],c,3)
