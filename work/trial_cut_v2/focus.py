from motion import *
from bisect import bisect_right
# 画面时基用成片帧号，时间点为视觉提示，并非原始鼠标轨迹。
X=lambda j:(479+(j-1)*204,925,195,147)
level=(268,878,196,115)
balance=(883,871,136,45)
def hero(j):return (539+120*(j-1)-87,290,174,202)
def spot(t,s,r,evt=None,m=None):return [t,s,r,evt,m]
aug=(1212,286,347,493)
sc=[
([spot(13.65,'商店第 4 格  ·  瑟提',X(4),16.32),spot(16.85,'核对余额  ·  只扣了 1 金',balance),spot(19.43,'恢复购买  ·  第 5 格',X(5),21.14)],21.86,(882,435),1.88),
([spot(21.87,'瑟提上场',(345,747,183,123)),spot(22.18,'前排接战',hero(4),22.29)],23.59,None,1),
([spot(81.9,'第三项  ·  便携锻炉',aug,85.08)],85.47,None,1),
([spot(111.64,'目标等级  ·  5 级',level,113.91)],115.34,(562,463),2.1),
([spot(176.52,'第 1 格  ·  安妮',X(1),178.66),spot(179.04,'第 2 格  ·  安妮',X(2),179.38)],180.49,(966,408),1.92),
([spot(197.15,'移动中买入  ·  辛德拉',X(2),199.91)],200.92,(407,442),1.85),
([spot(233.35,'追踪上沿法球',(964,99,150,143)),spot(236.25,'绕过前排',(1272,49,167,160),236)],237.21,None,1),
([spot(274.4,'经验核对  ·  冲七级',level,277.06)],278.33,(565,464),2.1),
([spot(361.94,'第三项  ·  法师之环',aug,365.01)],365.35,None,1),
([spot(492.28,'新解锁  ·  第 5 格扎克',X(5),495.75)],497.05,(1122,434),2.02),
([spot(500.43,'备战席  ·  扎克',(328,751,151,129)),spot(502.14,'主坦上场',hero(2),502.17)],503.44,None,1),
([spot(503.62,'刷新后锁定第 1 格',X(1),504.25),spot(504.74,'连买第 2 格',X(2),504.93)],505.96,(1034,476),1.72),
([spot(538.72,'主坦  ·  扎克',hero(2),540.54),spot(540.88,'第二件石像鬼',hero(2),541.53),spot(542.12,'日炎留给安妮',hero(4),542.75)],543.3,(1314,437),1.6),
([spot(543.3,'更换前排站位',hero(2)),spot(543.85,'扎克移到中间',hero(4),543.67)],545.25,None,1),
([spot(655.82,'搜到塔里克  ·  第 2 格',X(2),658.32)],659.23,(714,430),1.91),
([spot(659.25,'补上前排',hero(6),659.57)],660.84,None,1),
([spot(742.66,'第三项  ·  珠光莲花',aug,746.3)],746.75,None,1),
([spot(865.07,'卖出替补  ·  卡尔萨斯',(424,720,130,138),868.61),spot(868.91,'买经验  ·  升到 10 级',level,869.45)],870.27,(607,443),1.94),
([spot(870.27,'第 10 个位置',(305,746,188,130)),spot(870.89,'约里克上场',hero(7),870.93)],872.16,None,1),
([spot(908.94,'下一张  ·  卡尔萨斯',(268,992,191,85),911.05),spot(911.72,'第 5 格  ·  卡尔萨斯',X(5),912.26)],912.83,None,1),
([spot(919.4,'搜牌中',(267,994,196,79)),spot(920.95,'最后一张  ·  第 3 格',X(3),921.27)],922.89,(961,421),1.89),
([spot(946.76,'核对约里克的装备',hero(7),948.02),spot(949.32,'换到扎克身边',hero(5),949.43)],950.94,None,1)]
# Movement and detail rectangles, expressed relative to the 1080p recording.
def calc(scene,t):
 keys,stop,where,factor=scene
 k=max(0,bisect_right([p[0]for p in keys],t)-1)
 start,s,r,hit,m=keys[k];f=1
 if k:
  f=ease((t-start)/(.38 if where is None else .27))
  r=[round(u+(v-u)*f)for u,v in zip(keys[k-1][2],r)]
 return start,s,r,hit,f,k
def corners(im,rect,c,pad,w=4):
 x,y,b,h=rect;x-=pad;y-=pad;b+=2*pad;h+=2*pad
 for u,v,i,j in [(x,y,1,1),(x+b,y,-1,1),(x,y+h,1,-1),(x+b,y+h,-1,-1)]:
  for dest in [(u+min(38,b*.26)*i,v),(u,v+min(38,h*.30)*j)]:
   line(im,(u,v),dest,ink,w+3);line(im,(u,v),dest,c,w)
def spotlight(im,rect,q,protect=False):
 x,y,b,h=rect;im2=im.copy()
 cv2.convertScaleAbs(im,im,alpha=1-q)
 g=np.clip((np.arange(1080,dtype='float32')-172)/113,0,1)
 if protect:g=np.minimum(g,.24+.76*np.clip((np.abs(np.arange(1080,dtype='float32')-708)-39)/89,0,1))
 for l1,l2 in [(0,285)]+([(578,838)] if protect else []):
  sl=im[l1:l2];sl[:]=cv2.multiply(im2[l1:l2],np.tile((1-q*g[l1:l2])[:,None,None],(1,1920,3)),dtype=cv2.CV_8U)
 # Soft falloff around the live target. Never obscure subtitles.
 rad=94
 l=max(0,x-rad);r=min(1920,x+b+rad);t=max(0,y-rad);e=min(1080,y+h+rad)
 dx=np.maximum(np.abs(np.arange(l,r,dtype='float32')-(x+b/2))-b/2,0)
 dy=np.maximum(np.abs(np.arange(t,e,dtype='float32')-(y+h/2))-h/2,0)
 gain=1-q*g[t:e,None]*np.clip((np.sqrt(dx[None,:]**2+dy[:,None]**2)-7)/(rad-7),0,1)
 im[t:e,l:r]=cv2.multiply(im2[t:e,l:r],cv2.merge((gain,gain,gain)),dtype=cv2.CV_8U)

def enhance(source,t,scene):
 keys,stop,where,factor=scene
 start,s,r,hit,f,k=calc(scene,t)
 x,y,w,h=r;cx=x+w//2;cy=y+h//2
 a=ease((t-keys[0][0]+.034)/.23)*ease((stop-t)/.24)
 elapsed=t-start
 c=gold if (hit and t>=hit) else sea
 im=source.copy()
 spotlight(im,r,.42 if not where else .31,any(l<=t<=u for l,u in safe))
 pad=round(4+33*(1-ease(elapsed/.32))) if k==0 else 4
 corners(im,r,c,pad,5)
 if 0<elapsed<.47:
  z=round(y+elapsed/.47*h)
  line(im,(x,z),(x+w,z),sea,2)
 for key in keys:
  if key[3] is not None:
   dt=t-key[3]
   if 0<=dt<.52:
    u,v,b,d=key[2];X0=u+b//2;Y0=v+d//2
    layer=im.copy()
    R=round((.2+.65*ease(dt/.52))*min(d,b))
    circle(layer,X0,Y0,R,gold,4);circle(layer,X0,Y0,max(3,R-11),white,2)
    im=cv2.addWeighted(layer,1-dt/.52,im,dt/.52,0)
 if where:
  z=factor*(.89+.11*ease((t-keys[0][0])/.35))
  # Retargeting does not enlarge a swath of unrelated pixels.
  u,v,b,d=keys[k][2]
  destw=round(b*z);desth=round(d*z)
  if b<140 and d<50:destw=399;desth=132
  destw=max(308,destw);desth=round(destw*d/b)
  mx,my=where
  ax=mx-destw//2;ay=my-desth//2+20
  assert ay>=208 and ay+desth<660 and ax>0 and ax+destw<1920,(ay,desth,s)
  side=1 if cx>=mx else -1
  head=(mx+side*(destw//2-28),ay+desth+6)
  dest=(cx,max(0,y-8)) if y>655 else (cx+int(w*.5),cy)
  mid=(head[0]+side*36,head[1]+37)
  if y<655:head=(ax-6,my);mid=(ax-95,my)
  for q,j in [(ink,6),(c,2)]:
   line(im,head,mid,q,j);line(im,mid,dest,q,j)
  circle(im,*dest,7,c);circle(im,*dest,3,ink)
  box(im,ax-10,ay-62,destw+20,desth+73,'08202C',13)
  box(im,ax-6,ay-59,destw+12,52,'0A1A28',9)
  zoom=cv2.resize(source[v:v+d,u:u+b],(destw,desth),interpolation=cv2.INTER_LANCZOS4)
  im[ay:ay+desth,ax:ax+destw]=zoom
  corners(im,(ax,ay,destw,desth),c,4,3)
  label(im,ax+8,ay-34,s,min(31,(destw-40)//len(s)),white)
  circle(im,ax+destw-15,ay-34,6,c)
 else:
  if k>0:
   pr=keys[k-1][2];u=pr[0]+pr[2]//2;v=pr[1]+pr[3]//2
   if math.hypot(u-cx,v-cy)>120:
    for z in np.arange(.03,.84,.047):circle(im,u+(cx-u)*z,v+(cy-v)*z,4,sea)
  if w>310:
   left=x-405;ty=397
  elif y>690:
   left=max(159,x-48);ty=565
  elif y<208:
   left=min(x+99,1467);ty=240
  else:
   left=x+w+35 if cx<991 else x-390;ty=max(235,min(y+47,513))
  ww=max(251,33*len(s)+40)
  left=min(1900-ww,max(75,left))
  box(im,left,ty,ww,62,ink,10)
  line(im,(left+5,ty+8),(left+5,ty+54),c,5)
  label(im,left+ww//2,ty+31,s,31,c,'b',.5)
 for l1,l2,left,right,yt,yb in preserve:
  if l1<=t<l2:
   im[yt:yb,left:right]=source[yt:yb,left:right]
 return cv2.addWeighted(im,a,source,1-a,0)
safe=[(a,b) for a,b,_ in read('sub.json')]+[(a,b) for a,b,_,_,_,_ in read('互动问题.json')]+[(a,b) for _,_,_,a,b,_ in read('互动问题.json')]
preserve=[(l,u,960-len(s)*22-32,960+len(s)*22+32,679,753) for l,u,s in read('sub.json') if not any(to(q)<=l<to(z) for q,z in [(188,203),(775,789),(1524,1536),(1961,1969)])]
for l,u,s,r,v,ans in read('互动问题.json'):
 for l1,l2,w in [(l,u,len(s)*22+120),(r,v,len(ans)*22+120)]:preserve.append((l1,l2,960-w,960+w,663,747))
windows=[(round(x[0][0][0]*30),round(x[1]*30)) for x in sc]
assert all(b<=u for (_,b),(u,_) in zip(windows,windows[1:]))
def generate(preview=False):
 v=cv2.VideoCapture(str(out));v.set(cv2.CAP_PROP_N_THREADS,3)
 imgs=[];mapping=[];k=0
 if not preview:
  p=sp.Popen(['ffmpeg','-v','error','-y','-f','rawvideo','-pix_fmt','bgr24','-s','1920x1080','-r','30','-i','-','-vf','scale=out_color_matrix=bt709,format=yuv420p','-c:v','h264_nvenc','-preset','p4','-rc','constqp','-qp','12','-bf','2','focus.mp4'],stdin=sp.PIPE)
 for j,((lo,hi),s) in enumerate(zip(windows,sc)):
  mapping.append([k,lo,hi])
  if not preview:v.set(1,lo)
  for i in range(lo,hi):
   if preview and i!=lo+int((hi-lo)*.44):continue
   if preview:v.set(1,i)
   ok,fr=v.read();assert ok
   z=enhance(fr,i/30,s)
   if preview:imgs.append(cv2.resize(z,(460,258),interpolation=cv2.INTER_AREA))
   else:p.stdin.write(z.tobytes())
   k+=1
  print(j,k,flush=True)
 if preview:
  imgs.extend([np.zeros_like(imgs[0])]*((-len(imgs))%3))
  for i in [0,12]:cv2.imwrite(f'fx{i}.jpg',np.vstack([np.hstack(imgs[l:l+3])for l in range(i,min(len(imgs),i+12),3)]))
 else:
  p.stdin.close();assert p.wait()==0;js('映射.json',mapping);js('操作聚焦.json',sc)
 v.release()
if __name__=='__main__':generate('--preview' in sys.argv)
