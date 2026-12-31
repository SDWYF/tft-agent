from timeline import *
from mix import extra
import math
M='61F2D0';G='FFDC83';W='FFFFFF';D='081728';L='B7CFD9';O='FFA46B';B='85BEFF'
end=n/30;finish=end+extra
lines=["""[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 2
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709
[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: S,Microsoft YaHei,40,&H00FFFFFF,&H00FFFFFF,&H000D0B07,&H70000000,-1,0,0,0,100,100,0,0,1,0,0,5,0,0,0,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"""]
def tm(t):
 c=max(0,round(t*100-1.2))
 return f'{c//360000}:{c//6000%60:02}:{c//100%60:02}.{c%100:02}'
def color(c):return c[4:]+c[2:4]+c[:2]
def add(a,b,z,t):
 if tm(b)!=tm(a):lines.append(f'Dialogue: {z},{tm(a)},{tm(b)},S,,0,0,0,,{t}')
def text(a,b,x,y,s,size,c=W,z=6,style='',align=5,fade=0):
 add(a,b,z,rf'{{\an{align}\pos({x},{y})\fs{size}\1c&H{color(c)}&\fad({fade},{fade}){style}}}'+s)
def path(a,b,x,y,d,c,z=3,alpha=0,fade=0,extra=''):
 add(a,b,z,rf'{{\an7\pos({x},{y})\p1\bord0\shad0\1c&H{color(c)}&\1a&H{alpha:02X}&\fad({fade},{fade}){extra}}}'+d)
def rect(a,b,x,y,w,h,c=D,z=3,alpha=0,fade=0,r=0):
 path(a,b,x,y,f'm {r} 0 l {w-r} 0 {w} {r} {w} {h-r} {w-r} {h} {r} {h} 0 {h-r} 0 {r} {r} 0',c,z,alpha,fade)
def markname(i,j,x,y):
 a=i/30;b=j/30
 rect(a,b,x-8,y-3,138,28,'091523',1,0,0,4)
 text(a,b,x+61,y+11,'◆  AI  PLAYER',19,M,2,r'\fsp1')
def mask():
 name=np.array(read('name.json'));bar=np.array(read('bar.json'))
 assert len(name)==len(frame)
 p=[]
 for i,(score,x,y) in enumerate(name):
  t=frame[i]/30;v,bx,by=bar[i]
  if not 26.4<t<1960:p.append(None);continue
  if score>=.33:pos=(int(x),int(y))
  elif v>.72 and 24<by<700 and (abs(by-694)>3 or v>.8) and not (1524.6<t<1536.25):pos=(int(bx),int(by))
  else:pos=None
  p.append(pos)
 for i in range(1,len(p)-1):
  if p[i-1] and p[i+1] and p[i-1]==p[i+1]:p[i]=p[i-1]
  elif p[i] and not p[i+1] and not p[i-1] and name[i,0]<.4:p[i]=None
 j=0
 while j<len(p):
  if not p[j]:j+=1;continue
  x,y=p[j];i=j;j+=1
  while j<len(p) and p[j] and abs(p[j][0]-x)<=3 and abs(p[j][1]-y)<=2:j+=1
  markname(i,j,x,y)
 js('遮挡坐标.json',p)
 rect(to(106),to(112.85),1173,79,62,33,D,2,r=4)
 rect(0,to(17.2),871,550,178,47,D,1,r=8)
 text(0,to(17.2),960,573,'AI   PLAYER',29,M,2)
 rect(to(1971.85),to(1972.5),319,76,339,55,D,1,r=6)
 rect(to(1971.85),finish,319,78,191,45,D,1,r=6)
 text(to(1971.85),finish,414,100,'AI   PLAYER',30,M,2)
def badge(a,b,x,y,s,c=M):
 w=round(30*len(s)+46)
 rect(a,b,x,y,w,53,D,4,12,90,8);rect(a,b,x,y+9,5,35,c,5,0,90)
 text(a,b,x+w//2,y+26,s,33,c,6,'',5,90)
def tag(a,b,s,c=M):badge(to(a),to(b),514,61,s,c)
def framebox(a,b,x,y,w,h,c=M):
 a,b=to(a),to(b)
 for X,Y,dx,dy in [(x,y,1,1),(x+w,y,-1,1),(x,y+h,1,-1),(x+w,y+h,-1,-1)]:
  for wid,hei in [(31,5),(5,31)]:
   X0=X-(wid if dx<0 else 0);Y0=Y-(hei if dy<0 else 0)
   rect(a,b,X0-1,Y0-1,wid+2,hei+2,D,3,70,80);rect(a,b,X0,Y0,wid,hei,c,4,0,80)
def decor():
 for a,b,v,i,j in edl:
  if v==1:continue
  c=M if v==2 else G
  rect(i/30,j/30,1632,64,166,51,D,4,18,0,8)
  text(i/30,j/30,1715,89,('战斗  ×2' if v==2 else '快进  ×4'),33,c)
 for a,b,s in read('sub.json'):
  if a<3:continue
  y=967 if a>=end else (946 if any(to(u)<=a<to(v) for u,v in [(188,203),(775,789),(1524,1536),(1961,1969)]) else 716)
  w=len(s)*44+64
  rect(a,b,960-w//2,y-37,w,74,D,15,29,40,12)
  text(a,b,960,y,s,49,W,16,r'\bord1.1',5,40)
 rect(0,3.36,1114,388,710,297,D,4,15,200,20)
 rect(0,3.36,1158,426,52,6,M,5,0,200)
 text(0,3.36,1231,429,'云顶之弈    /    发条鸟的试炼',31,M,6,'',4,200)
 text(0,3.36,1155,518,'四个智能体，自己打云顶',60,W,6,'',4,200)
 text(0,3.36,1158,617,'本局未通过 SkyDive 接收人工指令',37,L,6,'',4,200)
 text(3.75,6.52,960,883,'多智能体协作  ·  本局无人工指挥',42,W,6,r'\bord3',5,170)
 for a,b,s,c in [
 (28.25,30.33,'识别对子  /  两张瑟提',M),(30.4,40.25,'程序报错  /  暂停并修复',O),(40.35,45,'恢复执行  /  补买第二张',M),
 (195,202.9,'强化选择  /  便携锻炉',G),(253,261,'升五人口  /  凑齐四法师',M),(385,391,'两张安妮  /  直接升星',M),
 (425,431.7,'移动中买牌  /  辛德拉',G),(505,511,'绕开弈子  /  拾取法球',M),(568,577,'一边捡金币，一边买经验',M),
 (782,788.3,'强化选择  /  法师之环',G),(805,813,'法师纹章  /  交给辛德拉',M),(830,839,'卡尔萨斯上场  /  六法师',M),
 (971,979,'重看商店  /  优先补前排',M),(1033,1039,'新解锁  /  扎克到店',G),(1052,1060,'升到二星  /  更换主坦',M),
 (1111,1121,'拆装后  /  重新核对物品',O),(1122,1131,'双石像鬼  /  交给扎克',M),
 (1345,1351,'失去一次机会  /  还剩两次',O),(1358,1367,'补上塔里克  /  五海之歌',M),
 (1530,1536.3,'强化选择  /  珠光莲花',G),(1557,1566,'九人口  /  攒钱冲十',M),
 (1775,1781.5,'差一金  /  卖出备战席弈子',O),(1781.5,1786,'升十级  /  约里克上场',M),
 (1865,1870,'最后一张卡尔萨斯',G),(1871,1880,'全员二星  /  停止刷新',M),(1930,1942,'第 30 关  /  最终首领',G)]:tag(a,b,s,c)
 for a,b,slot,num in [(26.9,30.24,4,2),(36,40.97,5,1),(425,429.7,2,1),(1033,1038.8,5,1),(1867.2,1869.7,3,1)]:
  framebox(a,b,476+(slot-1)*204,920,204*num,155,G)
 for a,b,k in [(196,202.85,3),(783,788,3),(1531,1536,3)]:framebox(a,b,344+(k-1)*427,255,378,560,G)
 framebox(1776,1781,422,747,130,105,O);framebox(1781,1783.3,260,874,217,125,M)
 framebox(1343.8,1349,1768,191,150,110,O)
 framebox(384,388.7,475,920,409,155,G)
 for t,x,y in [(29.94,1188,978),(40.58,1390,978),(202.25,1387,429),(387.8,577,965),(388.43,780,965),(429.15,780,977),(787.9,1386,429),(1038.23,1390,974),(1535.75,1386,429),(1781.25,360,958),(1868.89,986,977)]:
  a=to(t)-.13;b=a+.56
  add(a,b,7,rf'{{\an5\pos({x},{y})\fs48\c&H83DCFF&\bord2\t(0,545,\fs107)\fad(45,225)}}○'.replace('',''))
 def arrow(t1,t2,X,Y,x,y):
  a,b=to(t1),to(t2)
  angle=math.atan2(y-Y,x-X)
  def at(q,w):
   return f'{round(X+(x-X)*q-math.sin(angle)*w)} {round(Y+(y-Y)*q+math.cos(angle)*w)}'
  coords=[at(0,-3),at(.91,-3),at(.91,-14),at(1,0),at(.91,14),at(.91,3),at(0,3)]
  path(a,b,0,0,'m '+coords[0]+' l '+' '.join(coords[1:]),M,4,0,100,r'\bord2')
 arrow(505.6,508.18,1023,186,1327,123)
 arrow(428.4,430.35,1300,250,776,624)
 arrow(1781.6,1783.4,405,781,1277,390)
