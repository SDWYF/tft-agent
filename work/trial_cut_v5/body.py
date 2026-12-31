from plan import *
import stage
def attach(canvas):
 global im
 im=stage.im=canvas
def cover(i,plate):
 t=i/30
 attach(plate.copy())
 for j in range(4):
  x=21*j
  ps=np.float32([(2040,773+x),(1830,747+x),(1629-x*.22,555+x),(1530,544+x*.76)])
  route=np.array([np.interp(np.linspace(0,3,141),np.arange(4),p)for p in ps.T]).T
  for start in [0,1.08,2.15]:
   d=(t-start-j*.055)/.66
   if 0<d<1:stream(route,d,'FFC456',.32)
 if t>.35:
  for start in [.38,.58,2.68]:
   k=(t-start)/.64
   if 0<=k<=1:
    lay=im.copy();r=round(14+ease(k)*125)
    circle(1177,247,r,gold,2);glow(1177,247,102,'FF9C25',.9)
    cv2.addWeighted(im,1-k,lay,k,0,im)
 # Four independent signal lanes meet at the edge of the cursor.
 for j in range(4):
  u=ease((t-.45-.06*j)/.48)
  line((649,951+j*3),(round(649+280*u),951+j*3),'376B67',1)
  if u>0:glow(649+280*u,951+j*3,12,cyan,.5)
 return im
jobs=[('阵容','阵容',blue,122),('视觉','视觉',cyan,230),('复盘','复盘',violet,338)]

def graph(t,s):
 for y in range(76,396,19):
  for x in range(1521,1915,19):circle(x,y,1,'242632')
 put(1528,41,'本局协作',29)
 put(1895,42,clock(s),25,muted,'m',1)
 circle(1772,42,5,cyan)
 line((1528,72),(1896,72),'383943')
 for i,(role,title,c,y) in enumerate(jobs):
  delay=[.05,1.15,2.25][i]
  fade=ease((t-delay)/.32)
  ps=curved((1671,y),(1741,y),(1735,230),(1792,230))
  stroke(ps,blend('282A36','555970',fade),2)
  if not fade:continue
  dt=t-delay
  x=1553+int(24*(1-fade))
  circle(x,y,29,blend('151720',c,.12*fade))
  circle(x,y,29,blend('343846',c,.55*fade),1)
  symbol(x,y,i,blend('252836',c,fade))
  relevant=[r for r in events if role in r[1:3] and r[0]<=t]
  status=['阵容研判','视觉识别','操作复盘'][i]
  if relevant and t-relevant[-1][0]<5.5:status=relevant[-1][-1]
  if 580.26<=s<627.06:
   if s<602.64:status=['阵容快照','检测金币','整理回合'][i]
   else:status=['读取新店' if s<623.287 else '首格核实','核对障碍' if s<621.069 else '已回传','复核关数' if s<616.048 else '已回传'][i]
  put(x+42,y-14,title,25,c,'b',0,fade)
  put(x+42,y+19,status,19,white,'r',0,fade)
  circle(1671,y,3,c)
  if dt<.75 or (i==0 and 601.92<s<623.287) or (i==1 and 605.9<s<607.43) or (i==2 and 600.1<s<609.08):
   arc(x,y,33,t*210+i*70,t*210+112+i*70,c,3)
  for start,u,v,a,_ in events:
   if role not in [u,v]:continue
   q=t-start
   if 0<=q<=1.34:
    path=ps if v=='主控' else ps[::-1]
    stroke(ps,blend('474B58',c,.8*sat(1-q/1.4)),2)
    for d in (0,.22,.44):stream(path,(q-d)/.64,c,.42)
    arc(x,y,35,q*310,q*310+205,c,3)
    glow(x,y,52,c,.23)
 x,y=1840,230
 circle(x,y,48,'302B1D');circle(x,y,47,'82663E',2)
 for j in range(3):arc(x,y,52,60*t+120*j,60*t+120*j+70,gold,3)
 symbol(x,y,3,gold)
 put(x,307,'主控',28,gold,'b',.5)
 put(x,342,'已结算' if s>=1962 else ('战斗中' if battling else ('执行中' if 0<=t-last(decs,t)[0]<2.2 else '核对中')),20,muted,'r',.5)
 ready=[row for row in events if row[0]<=t]
 if ready and t-ready[-1][0]<6:
  start,u,v,stamp,topic=ready[-1]
  c=next(c for r,_,c,y in jobs if r in [u,v])
  put(1528,407,u+'  →  '+v,26,c)
  put(1899,407,'消息发出' if u=='主控' else '结果回传',21,muted,'r',1)
 else:put(1528,407,'主控  /  '+('等待战果' if battling else '同步本局画面'),23,muted)
 line((1528,442),(1896,442),'373941')
# Start times are drawn from the visible command, observation and reply timeline.
units=[
 (580.27,'主控','第 2-1 关开战','前排保持四人，后排分开站。',gold,580.84),
 (582.03,'复盘','按关卡整理操作','核对开战和战后观测',violet,587.12),
 (591.24,'阵容','读取场上弈子','斯维因  1 星  /  窃贼手套',blue,592.52),
 (593.92,'视觉','收到主控消息','检测法球与金币',cyan,598.24),
 (602.64,'读屏','识别新商店','第 1 格  ·  斯维因',blue,603.74),
 (605.58,'策略','对照场上阵容',summary,green,606.53),
 (607.43,'视觉','复查历史帧','detect_loot  ·  排除障碍',cyan,608.86),
 (609.08,'复盘','复核录像进度','11 关开战，11 次战后观测',violet,610.45),
 (611.36,'读屏','复核拾取结果','金币从 3 增至 11',blue,612.13),
 (616.048,'复盘','把结果交回主控','关卡记录已更新',violet,617.23),
 (621.069,'视觉','把结果交回主控','视觉任务已回传',cyan,622.28),
 (623.59,'主控','移动并买第 1 格',order,gold,624.04),
 (625.36,'执行','移动完成','拾取后余额  12 金',cyan,625.51),
 (626.021,'回执','已买入斯维因','扣除 3 金  ·  余 9 金',green,626.23)]
units=sorted(units+ops+[(13.5,'主控','进入单人试炼','加载游戏画面',gold,14.0),(19.9,'读屏','初始商店','核对起始弈子和金币',blue,20.2),(1963,'结算','五星通关','565,400 分',gold,1963.4)],key=lambda r:r[0])
tx=T
def log(t,s):
 put(1528,480,'任务记录',26,white);put(1898,480,'原片时码',20,muted,'r',1)
 # Scroll the whole run tree; each incoming command expands into a result.
 recent=units[:ix(units,s)+1]
 a=tx(recent[-1][0]) if recent else -1
 e=ease((t-a)/.20)
 for j,(time,role,desc,result,c,rt) in enumerate(recent[-3:][::-1]):
  y=760-j*113+round((1-e)*113)
  if j==0 and t-a<.11:continue
  x=1544
  line((x,y+8),(x,y+51),'444756',2);line((x,y+51),(x+16,y+51),'444756',2)
  if s>=rt:
   circle(x,y,10,blend('171920',c,.22))
   stroke([(x-5,y),(x-1,y+4),(x+6,y-5)],c,2)
  else:arc(x,y,9,t*375,t*375+255,c,3)
  put(x+21,y,role,23,c)
  put(x+79,y,desc,22,white if j==0 else 'D4D5DD','r')
  put(1899,y,clock(time),19,muted,'m',1)
  if s<rt:put(x+26,y+49,'正在处理'+'.'*(int(t*4)%3+1),21,muted,'r')
  else:
   typeout(t,tx(rt),x+26,y+49,result,min(24,306//max(len(result),1)+1) if ':' not in result else 22,white if j==0 else muted,.48 if s<625 else .27,'r' if ':' not in result else 'm')
def archive(t):
 side=[('商店识别','逐格核对五张牌','校正卡名与空位'),('成交复核','检查商店空位','对照购买前后的金币'),('录像审查','逐帧查验购买回执','两段录像确认 6 笔'),('装备核验','追踪 87 次装备拖动','核对装备最终落点'),('经济规划','复盘出局时剩余金币','对照 27 金和 42 金两局'),('时延分析','拆分操作反馈间隔','中位数 5.43 秒、5.20 秒')]
 k=min(int(t/2.8),5);delta=t-k*2.8
 role,first,second=side[k]
 fill(1505,852,415,228,'1B1C25');line((1526,852),(1899,852),'3A3E49',1)
 put(1528,884,'局外专项回放',23,muted);put(1898,884,f'0{k+1} / 06',21,muted,'m',1)
 for j in range(6):
  line((1529+j*62,911),(1584+j*62,911),'3A3D49',3)
  if j<=k:line((1529+j*62,911),(1529+j*62+55*(sat(delta/2.8) if j==k else 1),911),'9BA6CD',3)
 put(1528+round(14*(1-ease(delta/.27))),953,role+'智能体',27,'CFD6F4','b',0,ease(delta/.25))
 typeout(delta,.22,1529,1000,first,23,white,.59,'r')
 typeout(delta,1.08,1529,1042,second,22,muted,.66,'r')
def special(t,s,raw):
 im[0:846,0:1504]=cv2.resize(raw,(1504,846),interpolation=cv2.INTER_AREA)
 speed=rate[min(n-1,round(t*30))]
 c=gold if speed==8 else cyan if speed==2 else white
 fill(1111,37,177,59,bg)
 put(1125,67,'战斗' if speed==8 else ('备战' if speed==2 else '原速'),28,c)
 put(1274,67,'×'+str(speed),42,c,'e',1)
 line((1504,0),(1504,1080),'363745',2)
 if s<602.64:
  put(43,914,'主控决策   /   第 2-1 关',30,gold)
  put(39,995,'前排保持四人，后排分开站。',50)
  for j in range(7):circle(1157+j*39,978,9,blue if j<4 else gold)
  return
 k=ease((t-tx(602.64))/.47)
 c=green if s>=626.02 else gold if s>623.59 else cyan
 x,y=374,722
 pad=round(38*(1-k))
 for a,b,u,v in [(x-pad,y-pad,1,1),(x+154+pad,y-pad,-1,1),(x-pad,y+118+pad,1,-1),(x+154+pad,y+118+pad,-1,-1)]:
  for z in [(a+u*31,b),(a,b+25*v)]:
   line((a,b),z,bg,8);line((a,b),z,c,4)
 stroke([(451,843),(451,862),(165,862),(165,881)],c,2)
 im[880:1042,53:268]=cv2.resize(raw[925:1072,478:673],(215,162),interpolation=cv2.INTER_CUBIC)
 cv2.rectangle(im,(50,877),(270,1044),C(c),2,A)
 if s<605.58:head='新商店  /  2-2';body='第 1 格出现斯维因';at=tx(602.64)
 elif s<611.36:head='阵容比对  /  本地策略';body='场上已有一张斯维因，买入可凑对子。';at=tx(605.58)
 elif s<623.59:head='走位中同步计算  /  购买建议';body='留出 3 金，买下第 1 格的斯维因。';at=tx(611.36)
 elif s<626.02:head='主控指令  /  原文';body=reason;at=tx(623.59)
 else:head='成交确认  /  第 1 格已空';body='斯维因已购入，余额 9 金。';at=tx(626.02)
 put(317,913,head,29,c)
 typeout(t,at,313,992,body,44,white,.88 if s<626 else .4)
 if s>623.59:
  if 625.44<s<626.18:circle(451,780,16+int(55*ease((s-625.44)/.7)),gold,3)

def wire_sample(s):
 if s>=623.59:
  path=np.array([(1886,238),(1909,265),(1909,835),(1886,852),(1504,852),(1416,852),(1347,862),(451,862),(451,839)])
  run=np.r_[0,np.cumsum(np.linalg.norm(np.diff(path,axis=0),axis=1))]
  wire=np.array([np.interp(np.linspace(0,run[-1],141),run,p) for p in path.T]).T
  if s<=626.021:
   stroke(wire,'785D2F',2)
   for delay in (0,.10,.2):stream(wire,(s-623.59-delay)/1.70,gold,.16)
  else:
   stroke(wire,'416043',2)
   stream(wire[::-1],(s-626.021)/.79,green,.18)
 return im
