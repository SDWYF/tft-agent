from demo import encode,audio_slice,midpath
from stage import *
import stage
from PIL import Image
import sys,soundfile as sf
dark='090F17';amber='FFB634';snow='F4F4EE';pale='AAC0CC'
items=['阵容规划智能体','整局运营智能体','经济与商店智能体','装备智能体','阵型与站位智能体','小小英雄智能体','强化与特殊选择模块','局势与侦察模块']
base=np.empty((1080,1920,3),np.uint8)
Y,X=np.mgrid[:1080,:1920].astype(np.float32)
q=np.exp(-((X-960)/560)**2-((Y-435)/391)**2)
base[:]=np.clip(np.array(C(dark))+q[:,:,None]*np.array([18,16,13])+np.random.default_rng(359).normal(0,1.55,(1080,1920,1)),0,255)
stage.im=base
for j in range(0,890,36):
 for i in range(0,1920,36):circle(i,j,1,'203039')
def icon(num,x,y,c):
 def l(ax,ay,bx,by,w=3):line((x+ax,y+ay),(x+bx,y+by),c,w)
 if num==0:
  for h,k in [(-13,-9),(13,-9),(0,10)]:
   circle(x+h,y+k,6,c,2);l(h-8,k+10,h+8,k+10)
 elif num==1:
  stroke([(x-20,y+11),(x-6,y-3),(x+2,y+5),(x+18,y-14)],c,3);l(6,-14,18,-14);l(18,-14,18,-2)
 elif num==2:
  for k in [0,8,16]:
   cv2.ellipse(im,(x,y-9+k),(16,6),0,0,360,C(c),2,A)
  l(-16,-10,-16,7,2);l(16,-10,16,7,2)
 elif num==3:
  poly([(x-16,y-11),(x,y-18),(x+16,y-11),(x+13,y+4),(x,y+18),(x-14,y+4)],c,3)
  l(0,-14,0,12,2)
 elif num==4:
  for i in range(-1,2):
   for j in (-7,7):
    if i==1 and j==7:circle(x+i*14,y+j,5,c)
    else:circle(x+i*14,y+j,4,c,2)
 elif num==5:
  circle(x-14,y+12,5,c,2);circle(x+14,y-12,5,c,2)
  stroke([(x-9,y+12),(x+6,y+12),(x+6,y),(x-8,y),(x-8,y-12),(x+8,y-12)],c,2)
 elif num==6:
  poly([(x+3,y-20),(x-16,y+3),(x-2,y+3),(x-6,y+20),(x+16,y-4),(x+2,y-4)],c,3)
 elif num==7:
  circle(x-3,y-3,13,c,3);l(7,7,18,18,4);circle(x-3,y-3,4,c)
def render(t):
 global im
 im=stage.im=base.copy()
 for k in range(4):poly([(93+17*k,65),(103+17*k,65),(114+17*k,38),(104+17*k,38)],amber)
 put(182,52,'云顶之弈     /     当前系统架构',27,pale)
 put(85,129,'一个主控，八个专业模块',62,snow)
 put(1820,59,'模块按职责划分，部分共用计算线程',24,muted,'r',1)
 put(1823,131,'1  +  8  +  2',55,amber,'e',1)
 line((91,193),(1828,193),'384651',2)
 y0=446
 for j,s in enumerate(items):
  i=j%4;left=j<4;sg=1 if left else -1
  cx=960;yy=264+i*117;endX=604 if left else 1316;edge=cx-132*sg;h=y0+(i-1.5)*39
  path=curved((endX,yy),(endX+109*sg,yy),(edge-102*sg,h),(edge,h))
  stroke(path,'334954',3)
  u=t-.12-.14*i-(0 if left else .1)
  if u>=0:
   stroke(path[:max(2,round(ease(u/.6)*140))],blend('47787B',cyan,.13),2)
   for at in (0,2.36,4.68,6.99):
    z=(u-at)/.83
    if 0<=z<=1.4:stream(path if at!=2.36 else path[::-1],z,cyan,.35)
  circle(endX,yy,5,cyan)
  x=(94 if left else 1342)
  fade=.24+.76*ease(u/.37)
  off=round(sg*18*(1-ease(u/.43)))
  c=blend('1F2A34',cyan,fade)
  icon(j,x+28-off,yy,c)
  put(x+82-off,yy,s,37,blend('172431',snow,fade))
  put(x+478,yy,f'{j+1:02}',24,c,'m',1)
  line((x,yy+56),(x+478,yy+56),'25333D',1)
 # Two separate common services support the control loop.
 for i,(name,x) in enumerate([('视觉与记忆模块',585),('调度与执行模块',1335)]):
  dest=960+(-62 if not i else 62)
  wire=midpath([(x,748),(x,708),(dest,708),(dest,563)])
  stroke(wire,'705F3D',2)
  for z in (.28,2.8,5.4):
   u=(t-z-.4*i)/1.3
   if 0<u<1.4:stream(wire if i==0 else wire[::-1],u,amber,.24)
  circle(x,748,5,amber)
  put(x,791,name,35,snow,'b',.5)
 for r in [118,136,150]:
  circle(960,y0,r,'36414A',1)
 for a in range(0,360,10):
  r=math.radians(a+10*t)
  p=12 if a%30==0 else 6
  line((960+151*math.cos(r),y0+151*math.sin(r)),(960+(151-p)*math.cos(r),y0+(151-p)*math.sin(r)),'93744C',2)
 for a in range(0,360,120):arc(960,y0,128,a+t*23,a+t*23+75,amber,3)
 glow(960,y0,178,amber,.18+.05*math.sin(t*4))
 circle(960,y0,105,'211E1D')
 circle(960,y0,105,'876733',2)
 put(960,y0-40,'大模型',27,amber,'b',.5)
 put(960,y0+21,'主控智能体',33,snow,'b',.5)

 fill(834,766,252,54,'27251E')
 put(960,793,'公共基础模块 × 2',26,gold,'b',.5)
 # Teaser is a separate end beat, without covering the architecture.
 fill(0,858,1920,222,'10161D')
 line((0,858),(1920,858),'45515E',2)
 k=ease((t-3.88)/.53)
 if k>0:
  poly([(0,858),(int(573*k),858),(int(481*k),1080),(0,1080)],amber)
  if k>.77:put(248,967,'下期预告',59,dark,'b',.5,sat((k-.77)/.23))
  if k>.5:put(635+round(105*(1-k)),962,'真人匹配实测',83,snow,'b',0,sat((k-.5)/.5))
  for j in range(3):
   a=1530+77*j
   stroke([(a,916),(a+42,965),(a,1014)],blend('5C4B31',amber,.5+.5*math.sin(t*6-1.05*j)),13)
 else:
  put(960,955,'主控统一下令，一套键鼠执行',47,snow,'b',.5)
  line((762,1023),(762+round(396*t/3.88),1023),amber,3)
 return im
def main():
 poster=D/'云顶之弈·智能体与模块架构图.png'
 poster.write_bytes(cv2.imencode('.png',render(5.4))[1].tobytes())
 cv2.imwrite('map.jpg',cv2.resize(render(5.4),(1248,702),interpolation=cv2.INTER_AREA))
 if '--check' in sys.argv:return
 a=audio_slice(src,1961.5,8)[:384000].copy()*.86
 a[:4800]*=np.linspace(0,1,4800)[:,None];a[-16000:]*=np.linspace(1,0,16000)[:,None]
 sfx=audio_slice(full,.04,1.55)[:74400]
 a[round(3.58*48000):round(3.58*48000)+len(sfx)]+=sfx*.66
 sf.write('end.wav',np.tanh(a),48000)
 o=encode(D/'片尾·系统架构与下期预告·8秒.mp4','end.wav')
 for i in range(240):o.stdin.write(render(i/30).tobytes())
 o.stdin.close();assert o.wait()==0
if __name__=='__main__':main()
