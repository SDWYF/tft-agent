from plan import *
import body,stage,cv2,sys,functools,os,time,traceback
def corners(x,y,b,h,c,p=0):
 for u,v,d,e in [(x-p,y-p,1,1),(x+b+p,y-p,-1,1),(x-p,y+h+p,1,-1),(x+b+p,y+h+p,-1,-1)]:
  for z in [(u+26*d,v),(u,v+22*e)]:
   line((u,v),z,bg,7);line((u,v),z,c,4)
def cutdown(txt,max_chars=25):
 if len(txt)<=max_chars:return [txt]
 b=[i+1 for i,c in enumerate(txt)if c in '，。；、！' and i>=len(txt)-max_chars-1 and i<max_chars]
 i=min(b,key=lambda h:abs(h-len(txt)/2)) if b else min(max_chars,(len(txt)+1)//2)
 return [txt[:i],txt[i:]]
def lower(t,x,head,txt,at,c):
 put(x,900,head,27,c)
 rows=cutdown(txt,25 if x>200 else 30)
 for i,row in enumerate(rows):
  typeout(t,at+i*.36,x-1,991 if len(rows)==1 else 963+i*59,row,42 if len(rows)>1 else 45,white,.43 if len(rows)>1 else .62)
def lock(t,raw,key):
 at,end,label,box,hit=key
 x,y,w,h=box
 c=gold if t>=hit and hit>0 else cyan
 k=ease((t-at)/.27);pad=int((1-k)*34)
 X,Y,B,H=map(round,(x*47/60,y*47/60,w*47/60,h*47/60))
 corners(X,Y,B,H,c,pad)
 if 0<=t-hit<.41:
  u=(t-hit)/.41
  circle(X+B//2,Y+H//2,int((.25+.6*ease(u))*min(B,H)),blend(gold,'AF9358',u),3)
 if t-at<.35:line((X,Y+H*(t-at)/.35),(X+B,Y+H*(t-at)/.35),c,2)
 return c
def zoom(raw,r):
 x,y,w,h=r
 if w/h<.96:
  yy=max(0,y-5);x=max(0,min(1920-round(h*1.33),x+w//2-round(h*.66)));y=yy;w=round(h*1.33)
 if w/h>1.6:
  h=round(w/1.4);y=min(1080-h,max(0,y-15))
 a=min(230/w,171/h)
 dw,dh=round(a*w),round(a*h)
 left=160-dw//2;top=964-dh//2
 im[top:top+dh,left:left+dw]=cv2.resize(raw[y:y+h,x:x+w],(dw,dh),interpolation=cv2.INTER_CUBIC)
 cv2.rectangle(im,(left-2,top-2),(left+dw+1,top+dh+1),C(cyan),2,A)
def band(t,s,i,raw,rnd):
 c=gold if body.battling else cyan
 speed=rate[i]; tag='战斗' if body.battling else '快进' if speed!=1 else '原速'
 if 19.9<s<1954.6:
  fill(1111,37,177,59,bg);put(1125,67,tag,28,c if speed>1 else white);put(1274,67,'×'+str(speed),42,c if speed>1 else white,'e',1)
 if s<25:
  lower(t,44,'发条鸟的试炼    /    第 1 关','开局先看商店，找到两张相同的牌。' if s>19.9 else '第一张牌刚买下，程序就报错了。',T(19.9) if s>19.9 else 0,gold);return
 if s>=1954.6:
  if s<1962.9:lower(t,44,'第 30 关    /    战斗结束','十名弈子全部二星，等待最终结算。',T(1954.6),gold)
  else:lower(t,44,'单人试炼    /    五星通关','565,400 分     ·     游戏计时 32 分 29 秒',T(1962.9),gold)
  return
 at,st,txt,commands=last(decs,t)
 part='第 '+rnd+' 关     /    主控决策'
 if st<27:txt='确认第一张弈子的身份，核对备战席。'
 if 30.2<s<40.33:
  txt='第一张已经买到。日志写入报错，暂停并复核。' if s<37.16 else '修正日志参数，核对空位后继续买第 5 格。'
  at=T(30.2) if s<37.16 else T(37.16)
 if 639.14<s<644.81:
  at=T(639.14);txt='选中状态需复核。暂停输入，重新确认邦戈鼓的位置。'
 if 644.82<=s<649.67:
  at=T(644.82);txt='蓝色增益圈已移向右侧，两名海之歌主力站在鼓的两边。'
 key=last(cues,t)
 x=44
 if key[0]<=t<key[1]:
  c=lock(t,raw,key)
  part='操作定位    /    '+key[2]
  zoom(raw,key[3]);x=316
  nxt=ix(decs,t)+1
  if nxt<len(decs) and decs[nxt][0]-t<=4.6 and decs[nxt][0]<=key[1]+.25 and key[0]<=decs[nxt][0] and st<sec(rounds[ri]['备战起点'])+.1:
   txt='目标已定位，等待主控下达指令。';at=key[0]
  elif st<sec(rounds[ri]['备战起点'])-.18:
   txt='根据新商店和场上阵容，重新核对目标。';at=key[0]
 elif body.battling:
  part='第 '+rnd+' 关    /    战前决策'
 elif st<sec(rounds[ri]['备战起点'])-.18:
  part='第 '+rnd+' 关    /    备战'
  txt='核对掉落和新商店，等待下一步指令。'
  at=T(sec(rounds[ri]['备战起点']))
 lower(t,x,part,txt,at,c)
def board(t,s,i,raw):
 global im,ri
 im=canvas.copy();body.attach(im)
 ri=max(0,bisect.bisect_right(startfr,frames[i])-1)
 r=rounds[ri];rnd=r['关卡']
 body.battling=bd[ri][1]<=frames[i]<bd[ri][2]
 if 17408<=frames[i]<18812:
  body.special(t,s,raw)
 else:
  im[:846,:1504]=cv2.resize(raw,(1504,846),interpolation=cv2.INTER_LINEAR)
  band(t,s,i,raw,rnd)
 line((1504,0),(1504,1079),'363745',2)
 body.graph(t,s);body.log(t,s)
 for begin in arch:
  if begin<=t<begin+16.8:
   body.archive(t-begin);break
 else:progress(t,s,i,ri,r)
 if 623.59<=s<627.067:body.wire_sample(s)
 return im
canvas=np.zeros((1080,1920,3),'uint8');canvas[:]=C(bg);canvas[:,1505:]=C('15161E')
startfr=[x[0] for x in bd]
arch=[T(43),T(580.267),T(1447.86)]
res=[x for x in act if x['kind']=='result' and x['op']!='go']
rtime=[x['t'] for x in res]
def progress(t,s,i,ri,r):
 fill(1505,852,415,228,'1B1C25');line((1526,852),(1899,852),'3A3E49')
 put(1528,890,'试炼进度',24,muted);put(1894,890,f'{ri+1:02d} / 30',24,gold,'m',1)
 for j in range(30):
  x=1529+j*12;fill(x,924,8,8,gold if j==ri else cyan if j<ri else '414250')
 count=bisect.bisect_right(rtime,s)
 put(1527,985,'操作回执',24,muted);put(1892,984,str(count)+' 条',30,white,'b',1)
 put(1528,1041,'协作收发',24,muted);put(1892,1040,str(max(0,ix(events,t)+1))+' 次',27,white,'b',1)
def redact(i,raw):
 f=frames[i];j=oldindex[i]
 if f<516:cv2.rectangle(raw,(864,547),(1055,605),C('081523'),-1);cv2.putText(raw,'AI  PLAYER',(885,586),0,.82,C(cyan),2,A)
 if 3179<=f<=3387:cv2.rectangle(raw,(1167,74),(1242,119),C('081523'),-1)
 if f>=59150:
  cv2.rectangle(raw,(310,69),(670 if f<59180 else 516,132),C('081523'),-1);cv2.putText(raw,'AI  PLAYER',(329,110),0,.82,C(cyan),2,A)
 pos=masks[j]
 if of[j]!=f:
  prev=masks[max(0,j-1)]
  if prev and pos and abs(prev[0]-pos[0])+abs(prev[1]-pos[1])<150:
   z=(of[j]-f)/max(1,of[j]-of[j-1]);pos=[round(u*z+v*(1-z))for u,v in zip(prev,pos)]
  elif prev and not pos:pos=prev
 if not pos:return None
 x,y=pos;mx,my=(8,4) if of[j]==f or pos==masks[j-1] else (17,12)
 cv2.rectangle(raw,(x-mx,y-my),(x+131+mx,y+22+my),C('0B1321'),-1)
 cv2.putText(raw,'AI  PLAYER',(x+10,y+17),0,.58,C(cyan),1,A)
 return [int(x),int(y)]
def encoder(file):
 v=av.open(str(file),'w');w=v.add_stream('h264_nvenc',rate=30)
 w.width=1920;w.height=1080;w.pix_fmt='yuv420p';w.bit_rate=12000000;w.gop_size=60
 w.options={'preset':'p4','cq':'17','rc':'vbr','bf':'2'}
 return v,w
def send(v,w,im):
 f=av.VideoFrame.from_ndarray(im,format='bgr24')
 for p in w.encode(f):v.mux(p)
def finish(v,w):
 for p in w.encode():v.mux(p)
 v.close()
def chunk(job):
 j,start,stop=job
 file=outdir/f'p{j:02}.mp4'
 with av.open(str(src)) as v:
  video=v.streams.video[0];video.thread_count=3
  v.seek(int(frames[start]/30/video.time_base),stream=video)
  i=start;fout,w=encoder(file);loc=[]
  for frm in v.decode(video):
   f=round(frm.pts*video.time_base*30)
   if f<frames[i]:continue
   assert f==frames[i],(f,i)
   raw=frm.to_ndarray(format='bgr24')
   loc.append(redact(i,raw))
   send(fout,w,board(i/30,f/30,i,raw))
   i+=1
   if i==stop:break
  finish(fout,w);assert i==stop
 dump(f'loc{j:02}.json',loc)
 return j,stop-start
jobs=[(i,round(n*i/18),round(n*(i+1)/18))for i in range(18)]
if __name__=='__main__':
 if '--check' in sys.argv:
  v=cv2.VideoCapture(str(src));ls=[]
  for s in [16,29.7,321,606,1037,1121,1533,1780,1974]:
   i=round(T(s)*30);v.set(1,frames[i]);raw=v.read()[1];redact(i,raw)
   ls.append(cv2.resize(board(i/30,frames[i]/30,i,raw),(550,310),interpolation=3))
  cv2.imwrite('test.jpg',np.vstack([np.hstack(ls[k:k+3]) for k in range(0,len(ls),3)]))
 else:
  import concurrent.futures as cf
  start=time.time();done=0
  with cf.ProcessPoolExecutor(4) as pool:
   for j,q in pool.map(chunk,[job for job in jobs if '--resume' not in sys.argv or not Path(f'loc{job[0]:02}.json').exists()]):
    done+=q;print(j,done,round(time.time()-start,2),flush=True)
    dump('分段进度.json',dict(done=done,seconds=time.time()-start))
