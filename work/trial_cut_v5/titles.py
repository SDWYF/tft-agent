from screen import encoder,send,finish
from plan import *
import stage,body
from opener import plate
def attach(m):
 global im
 body.attach(m);im=m
def opening():
 v,w=encoder(destination('head.mp4'))
 picture=plate()[:,:,::-1].copy()
 for i in range(54):
  t=i/30
  z=1+.027*ease(t/.40)+.02*sat(t/1.8)+.008*math.sin((t-.42)*53)*sat(1-abs(t-.42)/.20)
  if t>1.58:z+=.105*sat((t-1.58)/.22)**2
  dx=12*math.exp(-abs(t-.414)*17)*math.cos((t-.41)*48)
  attach(picture.copy())
  for j in range(4):
   k=j*21
   ps=np.float32([(2040,773+k),(1830,747+k),(1629-k*.22,555+k),(1510,546+k*.80)])
   route=np.array([np.interp(np.linspace(0,3,141),np.arange(4),p)for p in ps.T]).T
   for a in (-.09,.57):
    u=(t-a-.029*j)/.41
    if 0<u<1:stream(route,u,'FFB330',.64)
  for a in (.409,1.18,1.32):
   q=(t-a)/.44
   if 0<q<1:
    m=im.copy()
    circle(1177,247,round(14+ease(q)*151),gold,3);glow(1177,247,224,'F1962A',.94)
    cv2.addWeighted(im,1-q,m,q,0,im)
  # A travelling highlight crosses the polished edge.
  if .44<t<1.12:
   crop=im[220:780,1150:1720]
   yy,xx=np.ogrid[:560,:570];p=(t-.44)*1350-136
   m=(np.maximum(0,1-np.abs(xx+.41*yy-p)/78)**2)*np.clip((crop[:,:,0].astype('float32')-120)/70,0,1)
   crop[:]=np.minimum(255,crop+m[:,:,None]*65)
  spot=curved((1177,247),(991,220),(887,34),(467,25))
  if t>.4:stream(spot,(t-.40)/.6,gold,.51)
  line((655,938),(655+round(ease((t-.16)/.61)*300),938),cyan,3)
  m=cv2.warpAffine(im,cv2.getRotationMatrix2D((1060,520),0,z)+np.float64([[0,0,0],[0,0,dx]]),(1920,1080),borderMode=cv2.BORDER_REFLECT)
  if i==25:cv2.imwrite('cover_final.jpg',m,[1,96])
  send(v,w,m)
 finish(v,w)
def grab():
 v=cv2.VideoCapture(str(src))
 v.set(1,round(637*30));cache=[]
 for i in range(15*30):
  ok,im0=v.read();assert ok
  cache.append(im0[360:770,574:1432].copy())
 v.release();return cache
def tail():
 cache=grab()
 def shot(t):return cache[max(0,min(len(cache)-1,round((t-637)*30)))]
 v,w=encoder(destination('tail.mp4'))
 O='FFAF65';C1='79F0DD';W='F5F3EA';B='95ADB6';L='354851'
 def text(x,y,st,size,c=W,a=0):put(x,y,st,size,c,'b',a)
 def mono(x,y,st,size=28,c=B,a=0):put(x,y,st,size,c,'m',a)
 def loc(x,y,c,age):
  for z in range(0,360,90):arc(x,y,48+round((1-ease(age/.33))*25),z-22+age*25,z+22+age*25,c,4)
  circle(x,y,5,c)
 for i in range(540):
  t=i/30
  attach(np.full((1080,1920,3),C('0B1014'),'uint8'))
  for x,y,dx,dy in [(43,43,22,22),(1877,43,-22,22),(43,1037,22,-22),(1877,1037,-22,-22)]:
   line((x,y),(x+dx,y),L,2);line((x,y),(x,y+dy),L,2)
  mono(87,93,'02 / 02' if t>=9.9 else '01 / 02',29,C1)
  text(224,92,'第 2-2 关    /    操作复核',30,B)
  mono(1832,93,'TFT    /    MATCH REPLAY',29,B,1)
  if t<4.6:title='一次移鼓，两次输入'
  elif t<9.9:title='暂停输入，复核落点'
  elif t<12.7:title='再次指定落点'
  elif t<15.7:title=''
  else:title='确认落位，继续执行'
  if title:text(85,205,title,77,O if 4.6<=t<9.9 else W)
  else:
   text(85,205,'选中',96);mono(319,205,'≠',98,O);text(420,205,'落位',96)
  text(1832,164,'主控原文    /    10:38.787',26,B,1)
  text(1832,228,'把邦戈鼓移到佐伊和辛德拉中间。',41,W,1)
  line((88,290),(1832,290),L,2)
  if t<7 or t>=15.7:
   s=637.10+min(t,1.64) if t<4.6 else (min(639.5,638.79+(t-4.6)*.5) if t<7 else 649.35+min(t-15.7,1.72))
   z=1.15+.06*ease(t/2);b0=shot(s)
   h=int(410*z);ww=int(858*z)
   im[326:326+h,90:90+ww]=cv2.resize(b0,(ww,h),interpolation=cv2.INTER_CUBIC)
   if t<7:
    loc(90+151*z,326+155*z,O,t)
    if 1.88<t<4.6:
     target=curved((90+151*z,326+155*z),(459,735),(664,742),(90+651*z,326+270*z))
     stroke(target,'B98B5D',2);stream(target,((t-1.88)/1.75),gold,.4)
    if t>=1.88:loc(90+651*z,326+270*z,C1,t-1.88)
   text(1217,415,'动作指令' if t<4.6 else ('状态回读' if t<7 else '恢复指令'),32,B)
   mono(1217,502,'r2c2 > r4c6' if t<7 else 'xp   xp   go',53,O if t<7 else C1)
   detail='第二排的鼓，移到后排' if t<4.6 else ('选中状态需复核' if t<7 else '买经验两次，再开战')
   text(1217,618,detail,40)
   text(1217,701,'目标格还没确认' if 4.6<=t<7 else ('第 2 排第 2 格 → 第 4 排第 6 格' if t<4.6 else '两名输出共享增益'),30,B)
  else:
   s=639.5 if t<9.9 else min(644.90,643.30+t-9.9)
   for j,(x,tm,col,cap) in enumerate([(88,639.5,O,'选中状态需复核'),(974,s,C1,'确认右侧增益圈' if t>=11.43 else ('再次指定目标格' if t>=9.9 else '等待复核'))]):
    im[394:804,x:x+858]=shot(tm)
    circle(x+9,346,7,col);text(x+32,345,cap,35,col);mono(x+857,347,mark(tm),28,W,1)
    line((x,392),(x+857,392),col,4)
    if not j:
     px,py=x+151,549;loc(px,py,O,t-7)
     stroke([(px+42,py+34),(px+113,py+126),(px+191,py+126)],O,3)
     fill(px+191,py+101,118,49,'10171C');mono(px+250,py+125,'R2C2',30,O,.5)
    elif t>9.9:
     px,py=x+651,664;loc(px,py,C1,t-9.9)
     stroke([(px-47,py-17),(px-145,py-80),(px-218,py-80)],C1,3)
     fill(px-336,py-105,118,49,'10171C');mono(px-277,py-81,'R4C6',30,C1,.5)
  if t<15.7:
   Xs=[100,592,1120,1820]
   nodes=[(1.78,'10:38.788','下达移位指令',W),(5.29,'10:39.136','暂停输入',O),(9.98,'10:43.374','再次指定落点',C1),(11.43,'10:44.823','复核增益圈',C1)]
  else:
   Xs=[100,640,1190,1820];nodes=[(15.7,'10:44.823','确认落位',W),(16.53,'10:50.177','买经验',C1),(17.01,'10:50.664','再买一次',C1),(17.14,'10:50.790','开战',C1)]
  line((100,889),(1820,889),L,3)
  dest=np.interp(t,[q[0] for q in nodes],Xs)
  line((100,889),(dest,889),C1,3)
  for j,(x,(u,tm,txt,c))in enumerate(zip(Xs,nodes)):
   a=[0,.5,.5,1][j];c=c if t>=u else '5F7982'
   circle(x,889,8,c);mono(x,855,tm,26,c,a)
   text(x,944,txt,35,W if t>=u else B,a)
  glow(dest,889,21,C1,.8)
  if i>=532:cv2.convertScaleAbs(im,im,alpha=max(0,(539-i)/8))
  if i in (90,200,255,337,435,511):cv2.imwrite(f'out{i}.jpg',cv2.resize(im,(750,422),interpolation=3))
  send(v,w,im)
 finish(v,w)
if __name__=='__main__':opening();tail()
