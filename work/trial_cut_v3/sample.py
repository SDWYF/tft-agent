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
fr=np.r_[17720+np.arange(45)*8,18080+np.arange(156)*4,18704+np.arange(99)]
secs=fr/30
comm=[x for x in read(P/'通信事件.json') if secs[0]<=x[0]<=secs[-1]]
origin=read('../run2/trial_b.json')['wall']+8
def tx(s):return float(np.interp(s,secs,np.arange(300)/30))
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
outfile=D/'协作流线·10秒无旁白样片.mp4'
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
# Coordinate samples come from the master recording. Do not infer missing suggestions.
flow=[(tx(u),who,dest,u) for u,who,dest,kind in comm]
job=[('阵容','阵容研判',blue,176),('视觉','视觉识别',cyan,330),('复盘','操作复盘',violet,484)]
def diagram(t,st):
 for y in range(104,556,24):
  for x in range(1358,1908,24):circle(x,y,1,'272936')
 for j,(role,title,c,y) in enumerate(job):
  ps=curved((1558,y),(1667,y),(1652,330),(1739,330));stroke(ps,'414253',2)
  recent=-50
  for start,who,dest,_ in flow:
   if role not in [who,dest]:continue
   dt=t-start;rev=who=='主控'
   if dt>=0:recent=max(recent,start)
   route=ps[::-1].copy() if rev else ps
   if 0<=dt<=1.23:
    stroke(ps,blend('42455B',c,sat(1-dt/1.23)*.64),2)
    for z in [0,.20,.4]:stream(route,(dt-z)/.62,c)
  active=sat(1-(t-recent)/1.6) if recent>=0 else 0
  circle(1391,y,38,blend('171E2C',c,.13+active*.2))
  circle(1391,y,38,blend('272F41',c,.58),1)
  if active:arc(1391,y,42,t*245,t*245+225,c,3);glow(1391,y,52,c,.28*active)
  symbol(1391,y,j,c)
  put(1444,y-18,title,26,c)
  if j==0:v='阵容快照' if st<602.64 else ('读取棋盘' if st<623.28 else '商店更新')
  if j==1:v='检测金币' if st<605.9 else '核对障碍'
  if j==2:v='检查关卡' if st<609.1 else '11 关记录'
  put(1444,y+20,v,23,white,'r')
  circle(1559,y,4,c);circle(1391,y,3,c) if False else None
 x=1800;y=330
 circle(x,y,61,'17192A');circle(x,y,59,'8E7644',2);circle(x,y,52,'26232A')
 for j in range(3):arc(x,y,66,t*61+120*j,t*61+120*j+72,gold,3)
 glow(x,y,74,gold,.13)
 symbol(x,y,3,gold)
 put(x,y+100,'主控',36,gold,'b',.5)
 put(x,y+144,('汇总回传' if st>=594 else '任务分派') if st<623.2 else ('执行买入' if st<626 else '完成核验'),24,white,'r',.5)
 if 605.90<st<607.43:
  arc(1391,330,44,t*340,t*340+245,cyan,3)
 if 604.83<st<609.08:arc(1391,484,44,t*300,t*300+208,violet,3)
 if 601.92<st<623.28:arc(1391,176,44,t*232,t*232+110,blue,3)
 if st>623.2:
  path=curved((1800,262),(1800,119),(1642,119),(1642,240))
  # A dispatch pulse leaves the graph toward the actual order below.
  for u in range(3):arc(1800,330,70+((t*36+u*8)%23),0,360,blend(gold,'25242B',((t*36+u*8)%23)/23))
 # Latest verified communication, independent from the tool output below.
 acts=[e for e in flow if e[0]<=t]
 if acts:
  a,who,dest,stamp=acts[-1];c=next(c for z,w,c,k in job if z in (who,dest))
  put(1357,579,clock(stamp),23,muted,'m');put(1451,579,who+'  →  '+dest,26,c)
  put(1875,579,'发出消息' if who=='主控' else '回传消息',23,muted,'r',1)
 else:put(1357,579,'等待回传',24,muted,'r')
def record(t,st):
 line((1359,622),(1875,622),'343542')
 put(1355,660,'运行记录',29,white)
 put(1878,660,'原片时码',21,muted,'r',1)
 rows=[(578.57,'主控','前排保持四人，后排分开站。',gold),(591.24,'阵容读屏','斯维因   ·   1 星   ·   窃贼手套',blue),
 (602.64,'新商店','首格   斯维因    /    3 金',cyan),(605.58,'并行建议',summary,green),(607.43,'视觉检测','历史帧复查   detect_loot',cyan),
 (609.08,'复盘输出','11 关开战，11 次战后观测',violet),(611.36,'拾取复核','金币    3  →  11',cyan),
 (623.59,'执行指令','walk:671,499   buy:1',gold),(625.36,'金币到账','11  →  12',cyan),(626.021,'成交回执','斯维因    12  →  9 金',green)]
 rows=[r for r in rows if r[0]<=st]
 for i,(a,n,s,c) in enumerate(reversed(rows[-2:])):
  at=tx(a) if a>=590 else -1
  y=831-100*i
  if i>0:y+=round(100*(1-ease((t-tx(rows[-1][0]))/.24)))
  if i==0 and t-at<.12:continue
  line((1366,y-24),(1366,min(891,y+59)),'383A4D',1)
  circle(1366,y,5,c);put(1390,y,n,24,c)
  put(1875,y,clock(a),23,muted,'m',1)
  typeout(t,at+.14,1390,y+42,s,28,white if not i else muted,.42 if a<625 else .28,'m' if ':' in s else 'r')
 line((1354,914),(1874,914),'3C3E48')
 put(1354,946,'项目专项智能体',26,white)
 put(1878,946,'本局之外',22,muted,'r',1)
 for j,s in enumerate(['商店识别','经济规划','装备核验','成交复核','延迟分析','录像审查']):
  x=1354+(j%3)*181;y=992+j//3*46
  circle(x+10,y,6,'8A91A9',2)
  put(x+29,y,s,25,'CDD0DD','r')
def mainview(t,st,fr0):
 combat=st<602.64
 fast=8 if combat else (4 if st<623.46 else 1)
 put(34,44,'全程无人工指挥',43,gold)
 line((369,26),(369,63),'454553',2)
 put(395,45,'未使用 SkyDive',37,white)
 line((695,26),(695,63),'454553',2)
 put(726,45,'多智能体协同',38,cyan)
 
 c=gold if combat else (cyan if fast>1 else white)
 put(1149,45,'原速' if fast==1 else '快进',26,c,'b',1)
 put(1267,44,'×'+str(fast),50,c,'e',1)
 tile=cv2.resize(fr0,(1312,738),interpolation=cv2.INTER_AREA)
 im[90:828,:1312]=tile
 line((1311,0),(1311,1079),'383942',2)
 cy=0
 if st>602.64:
  u=ease((t-tx(602.64))/.5)
  X=326;Y=722;w=137;h=104;pad=round((1-u)*48)
  for a,b,dx,dy in [(X-pad,Y-pad,1,1),(X+w+pad,Y-pad,-1,1),(X-pad,Y+h+pad,1,-1),(X+w+pad,Y+h+pad,-1,-1)]:
   for to in [(a+dx*26,b),(a,b+dy*24)]:line((a,b),to,bg,7);line((a,b),to,gold if st>=623.59 else cyan,4)
  if 625.43<st<626.2:
   f=(st-625.43)/.77;circle(396,774,15+round(54*ease(f)),gold,3)
  line((397,829),(397,863),cyan,2);line((397,863),(171,863),cyan,2)
  line((171,863),(171,880),cyan,2)
  c=cyan if st<623.59 else gold
  im[880:1042,50:265]=cv2.resize(fr0[925:1072,478:673],(215,162),interpolation=cv2.INTER_CUBIC)
  cv2.rectangle(im,(47,877),(267,1044),C(c),2,A)
  if st<605.58:
   head='商店更新';body='第 1 格   /   斯维因';at=tx(602.64)
  elif st<623.59:
   head='本地策略  /  走位中同步计算';body='第 1 格  ·  斯维因，买入组成对子';at=tx(605.58)
  elif st<626.02:
   head='主控决策';body=reason;at=tx(623.59)
  else:head='执行完成';body='斯维因已购入';at=tx(626.02)
  put(312,914,head,29,c)
  typeout(t,at,309,990,body,43,white,.95 if st<626 else .32)
 else:
  put(43,903,'主控决策    /    2-1',28,gold)
  put(40,984,'前排保持四人，后排分开站。',46,white)
  for j in range(7):circle(1031+j*32,964,7,blue if j<4 else gold)
def draw(i,fr0):
 global im
 t=i/30;st=secs[i]
 im=np.empty((1080,1920,3),'uint8');im[:]=C(bg);im[:,1312:]=C('141620')
 mainview(t,st,fr0)
 put(1354,45,'本局协作  /  4 个智能体',30,white)
 circle(1750,46,6,cyan);put(1770,46,'记录回放',24,muted)
 line((1356,89),(1876,89),'313340')
 diagram(t,st);record(t,st)
 if 623.59<=st:
  # One continuous line from the master controller to the selected shop slot
  seg1=np.vstack([curved((1750,371),(1660,398),(1690,538),(1573,538)),curved((1573,538),(1350,538),(1320,517),(1320,576))])
  seg2=curved((1320,576),(1320,860),(1336,842),(1120,842))
  seg3=curved((1120,842),(370,842),(398,864),(398,821))
  ps=np.concatenate([seg1,seg2,seg3])
  lengths=np.r_[0,np.cumsum(np.linalg.norm(np.diff(ps,axis=0),axis=1))]
  track=np.array([np.interp(np.linspace(0,lengths[-1],141),lengths,p) for p in ps.T]).T
  duration=(st-623.59)/1.86
  if duration<1.33:
   stroke(track[:max(2,int(sat(duration)*140))],blend('282530',gold,.33),2)
   stream(track,duration,gold,.17)
   stream(track,duration-.1,gold,.12)
  if st>626.02:
   stream(track[::-1],(st-626.02)/.55,green,.2)
   circle(1800,330,70,green,3)
 return im
def sound():
 import soundfile as sf
 import io
 wav=sp.check_output(['ffmpeg','-v','error','-ss',str(fr[0]/30),'-i',str(src),'-t','37','-vn','-f','f32le','-ac','2','-ar','48000','-'])
 x=np.frombuffer(wav,'<f4').reshape(-1,2)
 parts=[]
 for a,b,k,w in [(0,360,8,45),(360,984,4,156),(984,1083,1,99)]:
  segment=x[a*1600:b*1600+12000]
  if k>1:
   z=sp.check_output(['ffmpeg','-v','error','-f','f32le','-ac','2','-ar','48000','-i','-','-af',','.join(['atempo=2']*int(math.log2(k))),'-f','f32le','-'],input=segment.tobytes())
   segment=np.frombuffer(z,'<f4').reshape(-1,2)
  clip=segment[:w*1600].copy()*({8:.38,4:.65,1:1.0}[k])
  clip[:1600]*=np.linspace(0,1,1600)[:,None];clip[-1600:]*=np.linspace(1,0,1600)[:,None]
  parts.append(clip)
 final=np.vstack(parts)
 final[-17000:]*=np.linspace(1,0,17000)[:,None]**1.7
 sf.write('game.wav',np.tanh(final*min(3.0,.08/np.sqrt(np.mean(final**2)))),48000)
 sp.run(['ffmpeg','-loglevel','error','-y','-i','silent.mp4','-i','game.wav','-c:v','copy','-c:a','aac','-b:a','192k','-movflags','+faststart','-t','10',str(outfile)],check=True)
 dump('事件对照.json',dict(原片起止=[secs[0],(fr[-1]+1)/30],消息=[(round(tx(u),3),u,x,y)for u,x,y,_ in comm],并行建议=summary,主控原文节选=reason,指令=order,成交=ev('bought'),样片帧数=300))
def render():
 frames=[]
 p=sp.Popen(['ffmpeg','-v','error','-threads','6','-ss',str(fr[0]/30),'-i',str(src),'-an','-vf',"select='if(lt(n,360),not(mod(n,8)),if(lt(n,984),not(mod(n-360,4)),1))',setpts=N/(30*TB)",'-frames:v','300','-pix_fmt','bgr24','-f','rawvideo','-'],stdout=sp.PIPE)
 q=sp.Popen(['ffmpeg','-v','error','-y','-f','rawvideo','-pix_fmt','bgr24','-s','1920x1080','-r','30','-i','-','-vf','scale=out_color_matrix=bt709,format=yuv420p','-c:v','h264_nvenc','-preset','p5','-cq','15','-b:v','18M','silent.mp4'],stdin=sp.PIPE)
 for i,f in enumerate(fr):
  b=p.stdout.read(1920*1080*3);raw=np.frombuffer(b,np.uint8).reshape(1080,1920,3).copy()
  j=min(len(of)-1,np.searchsorted(of,f));pos=masks[j]
  if pos:
   x,y=pos;cv2.rectangle(raw,(x-10,max(0,y-4)),(x+133,y+25),C('0B1321'),-1);cv2.putText(raw,'AI  PLAYER',(x+11,y+17),0,.58,C(cyan),1,A)
  z=draw(i,raw);q.stdin.write(z.tobytes())
  if i in (23,68,113,168,216,287):frames.append(cv2.resize(z,(740,416),interpolation=3))
 q.stdin.close();assert q.wait()==p.wait()==0
 cv2.imwrite('overview.jpg',np.vstack([np.hstack(frames[j:j+2]) for j in [0,2,4]]))
if __name__=='__main__':render();sound()
