"""片尾关键帧美术排版。底片均为该局录像原始局部，缩放时保持纵横比。"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
import cv2, math
root=Path(__file__).resolve().parent
src=next((root.parents[2]/'outputs'/'第二局实录').glob('*发布版.mp4'))
v=cv2.VideoCapture(str(src))
im=Image.new('RGB',(1920,1080),'#0b1014')
g=ImageDraw.Draw(im)
C='#79f0dd'; O='#ffaf65'; W='#f5f3ea'; B='#95adb6'; L='#354851'
def tx(x,y,s,sz,col=W,font='msyhbd.ttc',a='lm'):
 f=ImageFont.truetype(__import__('os').getenv('WINDIR','.')+'/Fonts/'+font,sz)
 g.text((x,y),s,font=f,fill=col,anchor=a)
def mono(x,y,s,sz=28,c=B,a='lm'):tx(x,y,s,sz,c,'consolab.ttf',a)
def ln(pts,c=L,w=1):g.line(pts,c,width=w)
def dot(x,y,r,c):g.ellipse((x-r,y-r,x+r,y+r),fill=c)
def target(x,y,c):
 for a in range(-22,339,90):g.arc((x-48,y-48,x+48,y+48),a,a+44,c,4)
for x,y,dx,dy in [(43,43,22,22),(1877,43,-22,22),(43,1037,22,-22),(1877,1037,-22,-22)]:
 ln([(x,y+dy),(x,y),(x+dx,y)],L,2)
mono(87,93,'02 / 02',29,C);tx(224,92,'第 2-2 关    /    操作复核',30,B)
mono(1832,93,'TFT      /      MATCH  REPLAY',29,B,'rm')
tx(85,205,'选中',96);tx(317,205,'≠',101,O,'consolab.ttf');tx(420,205,'落位',96)
tx(1832,227,'把邦戈鼓移到佐伊和辛德拉中间。',43,W,a='rm')
tx(1832,167,'主控原文    /    10:38.787',26,B,a='rm')
ln([(88,290),(1832,290)],L,2)
for i,(sec,c,cap,clock,slot) in enumerate([(639.5,O,'选中状态需复核','10:39.136','R2C2'),(644.9,C,'蓝色增益圈已移向右侧','10:44.823','R4C6')]):
 x=88+886*i
 v.set(1,round(sec*30));ok,bgr=v.read();assert ok
 # Avoid the live nameplate over the little legend. Its lowest edge here is above y=345.
 plate=Image.fromarray(cv2.cvtColor(bgr[360:770,574:1432],cv2.COLOR_BGR2RGB))
 im.paste(plate,(x,394))
 ln([(x,392),(x+858,392)],c,4)
 dot(x+9,346,7,c);tx(x+32,345,cap,37,c);mono(x+857,347,clock,30,W,'rm')
 if i==0:
  px,py=x+151,394+155
  target(px,py,O);ln([(px+42,py+34),(px+113,py+126),(px+191,py+126)],'#10171c',6);ln([(px+42,py+34),(px+113,py+126),(px+191,py+126)],O,3)
  g.rectangle((px+191,py+101,px+309,py+150),'#10171c');mono(px+250,py+125,slot,31,O,'mm')
 else:
  px,py=x+651,394+270
  target(px,py,C);ln([(px-47,py-17),(px-145,py-80),(px-218,py-80)],'#10171c',6);ln([(px-47,py-17),(px-145,py-80),(px-218,py-80)],C,3)
  g.rectangle((px-336,py-105,px-218,py-56),'#10171c');mono(px-277,py-81,slot,31,C,'mm')
v.release()
ln([(98,889),(1822,889)],L,2)
for j,(x,t,s,c) in enumerate([(100,'10:38.788','下达移位指令',W),(592,'10:39.136','暂停输入',O),(1120,'10:43.374','再次指定落点',C),(1820,'10:44.823','复核增益圈',C)]):
 dot(x,889,8,c);mono(x,855,t,27,c,['lm','mm','mm','rm'][j]);tx(x,944,s,37,W,a=['lm','mm','mm','rm'][j])
im.save(root/'片尾关键帧.png')
im.resize((1056,594),Image.Resampling.LANCZOS).save(root/'preview.png')