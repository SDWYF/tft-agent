from timeline import *
from PIL import Image,ImageFont,ImageDraw
import cv2,math,functools,random
cv2.setNumThreads(3)
W=1920;H=1080;aa=cv2.LINE_AA
sea='5AFFDA';ice='89D8FF';white='F3F8FF';gold='FFD574';sub='9DBBCC';coral='FF856B';ink='061122'
def bgr(s):return tuple(bytes.fromhex(s)[::-1])
def sat(x):return min(1,max(0,x))
def ease(x):return 1-(1-sat(x))**3
def line(im,a,b,c,w=1):cv2.line(im,tuple(map(int,a)),tuple(map(int,b)),bgr(c),w,aa)
def fill(im,p,c):cv2.fillPoly(im,[np.int32(p)],bgr(c),aa)
def box(im,x,y,w,h,c,cut=10):
 fill(im,[(x+cut,y),(x+w,y),(x+w,y+h-cut),(x+w-cut,y+h),(x,y+h),(x,y+cut)],c)
def loop(im,p,c,w=1):cv2.polylines(im,[np.int32(p)],True,bgr(c),w,aa)
def circle(im,x,y,r,c,w=-1):cv2.circle(im,(int(x),int(y)),r,bgr(c),w,aa)
def ring(im,x,y,rx,ry,a,b,c,w=1):cv2.ellipse(im,(int(x),int(y)),(rx,ry),0,a,b,bgr(c),w,aa)
@functools.lru_cache(512)
def lettering(s,size,font,stroke):
 f=ImageFont.truetype(__import__('os').getenv('WINDIR','.')+'/Fonts/'+{'b':'msyhbd.ttc','r':'msyh.ttc','m':'consolab.ttf','e':'bahnschrift.ttf'}[font],size)
 a,b,c,d=f.getbbox(s,stroke_width=stroke)
 im=Image.new('L',(c-a+4,d-b+4));ImageDraw.Draw(im).text((2-a,2-b),s,255,font=f,stroke_width=stroke)
 return np.asarray(im,dtype=np.float32)[:,:,None]/255
def label(im,x,y,s,size,c=white,font='b',align=0,alpha=1,stroke=0):
 q=lettering(s,size,font,stroke);h,w=q.shape[:2];x=int(x-align*w);y=int(y-h/2)
 assert 0<=x and x+w<=W and 0<=y and y+h<=H,(x,y,w,s)
 roi=im[y:y+h,x:x+w];roi[:]=roi+(np.array(bgr(c),np.float32)-roi)*(q*alpha)
def bg():
 y,x=np.mgrid[0:H,0:W].astype('float32');d=((x-1370)/660)**2+((y-490)/560)**2
 im=np.full((H,W,3),(23,11,4),np.float32)
 im+=np.exp(-d*1.35)[:,:,None]*np.array([51,48,5]);im+=np.exp(-((x-120)**2+(y-270)**2)/320000)[:,:,None]*np.array([22,9,7])
 im+=np.random.default_rng(23).normal(0,1.65,(H,W,1))
 im=np.clip(im,0,255).astype(np.uint8)
 for j in range(0,1080,52):
  for i in range(0,1920,52):im[j:j+2,i:i+2]+=25
 for x,y,dx,dy in [(56,52,1,1),(1864,52,-1,1),(56,1028,1,-1),(1864,1028,-1,-1)]:
  line(im,(x,y),(x+dx*35,y),'588397',2);line(im,(x,y),(x,y+dy*26),'588397',2)
 return im
base=bg()
def star(t,im):
 for x,y,r,s in dots:
  v=int(y-t*s)%1080;circle(im,x,v,r,'236575' if (v+x)%400>65 else '72D8C6')
rng=random.Random(350);dots=[(rng.randint(820,1870),rng.randint(0,1080),rng.choice([1,1,1,2]),rng.random()*35+6) for i in range(130)]
def poly(cx,cy,r,z=1,a=0,n=6):
 return [(cx+r*math.cos(a+i*2*math.pi/n),cy+z*r*math.sin(a+i*2*math.pi/n))for i in range(n)]
def signal(im,points,u,c):
 for a,b in zip(points,points[1:]):line(im,a,b,'3A8D92',2)
 k=u%1*(len(points)-1);i=int(k)
 x,y=np.array(points[i])+(k-i)*(np.array(points[i+1])-points[i])
 circle(im,x,y,8,c,1);circle(im,x,y,4,white)
def intro(t):
 im=base.copy();star(t,im);cx=1350;cy=512
 for j in range(-4,5):
  for i in range(-5,6):
   if abs(i)+abs(j)>6:continue
   x=cx+i*83+(j%2)*41;y=650+j*41
   p=poly(x,y,46,.56,math.pi/6)
   loop(im,p,'286069' if (i+j)%4 else '367C81',1)
 for r,cc in [(446,'20556C'),(396,'247980'),(290,'2C98A2')]:
  ring(im,cx,cy+16,r,int(.69*r),0,360,cc)
  for a in range(0,360,90):
   ang=round(a+t*(35 if r!=396 else -25));ring(im,cx,cy+16,r,int(.69*r),ang,ang+18,sea if r!=396 else gold,3)
 for a in range(0,360,4):
  u=math.radians(a);d=11 if a%20==0 else 4
  line(im,(cx+440*math.cos(u),cy+16+300*math.sin(u)),(cx+(440-d)*math.cos(u),cy+16+(300-d)*math.sin(u)), '509097',2)
 for j in range(3):
  loop(im,poly(cx,619+j*12,146,.49,math.pi/6),'38DCC2' if not j else '196C73',2)
 # Rotating glass crystal
 Y=cy-61+9*math.sin(t*3)
 P=poly(cx,Y,106,.39,t*.95)
 top=(cx,Y-135);bottom=(cx,Y+125)
 for k in range(6):
  a,b=P[k],P[(k+1)%6]
  if (a[1]+b[1])/2>=Y:
   fill(im,[a,b,top],['27BEB1','42DAC1','0B6579','3ECBB3','20A898','56E4DB'][k])
   fill(im,[a,b,bottom],['18667D','159E97','0C536B','2CB69B','19667B','117493'][k])
   loop(im,[a,b,top],'B8FFEE',2);loop(im,[a,b,bottom],sea,2)
 for i in range(4):
  ring(im,cx,602+i*3,76+i*7,17+i*2,0,360,'4ADCC7',1)
 for i,(x,y,h,s,a,b) in enumerate([(1057,278,'阵容推演','STRATEGY',1240,414),(1651,278,'视觉识别','VISION',1460,414),(1670,715,'操作复盘','TRACE',1470,603)]):
  signal(im,[(x,y),(x,round((y+b)/2)),(a,b)],t*.95+i*.31,sea)
  box(im,x-129,y-52,258,104,'27626F',19);box(im,x-127,y-50,254,100,'0C2033',18)
  label(im,x,y-21,'0'+str(i+1)+' / '+s,22,ice,'m',.5);label(im,x,y+18,h,34,white,'b',.5)
 signal(im,[(1273,613),(1135,715),(1057,715)],t*.97,gold)
 box(im,932,663,250,104,'785B2E',19);box(im,934,665,246,100,'211F26',18)
 label(im,1057,694,'OUTPUT',22,gold,'m',.5);label(im,1057,732,'键鼠执行',34,gold,'b',.5)
 box(im,1239,576,222,66,'054451');label(im,1350,609,'主控决策',39,sea,'b',.5)
 label(im,1350,130,'AGENT  NETWORK     /     04',24,ice,'m',.5)
 glow=cv2.GaussianBlur(cv2.resize(cv2.subtract(im,(70,70,70,0)),(480,270)),(0,0),6)
 im=cv2.addWeighted(im,1,cv2.resize(glow,(W,H)),.42,0)
 offset=round(32*(1-ease(t/.4)))
 label(im,118,204,'云顶之弈    /    发条鸟的试炼',35,sea)
 line(im,(120,254),(720,254),'265865',2);line(im,(120,254),(121+round(600*ease(t/.62)),254),sea,4)
 label(im,108+offset,371,'四个智能体',110,white,'b',0,1,1)
 label(im,108+offset,523,'一套键鼠',116,sea,'b',0,1,2)
 label(im,118,678,'自主挑战',56);label(im,373,668,'30',114,gold,'e');label(im,519,678,'关',56)
 label(im,120,819,'本局无人工指挥',39,white)
 label(im,120,883,'未通过 SkyDive 接收人工指令',31,sub,'r')
 label(im,120,983,'TFT    /    SOLO TRIAL',22,'6794A5','m')
 return im
if __name__=='__main__':
 cv2.imwrite('opening.jpg',cv2.resize(intro(1.5),(1152,648),interpolation=3))
