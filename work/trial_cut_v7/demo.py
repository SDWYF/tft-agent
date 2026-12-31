from stage import *
from second import *
import stage,bisect,soundfile as sf
E='FF9674';grid='303745';soft='AAB7C7';ink='0D111A'
def now(s):return '%02d:%04.1f'%(s//60,s%60)
def pick(rows,s):return rows[max(0,bisect.bisect_right(rows,s,key=lambda row:row[0])-1)]
def node(x,y,r,c,k,phase,active):
 circle(x,y,r,blend('151620',c,.15 if active else .04))
 circle(x,y,r,blend('222834',c,.78 if active else .22),2)
 if active:
  glow(x,y,r+19,c,.14)
  arc(x,y,r+6,phase,phase+140,c,3)
  arc(x,y,r+6,phase+180,phase+258,c,2)
 symbol(x,y,k,c)
def midpath(points):
 ar=np.array(points)
 steps=np.r_[0,np.cumsum(np.linalg.norm(np.diff(ar,axis=0),axis=1))]
 return np.array([np.interp(np.linspace(0,steps[-1],141),steps,p)for p in ar.T]).T
def flow(t,s):
 put(1528,42,'本局协作',30);put(1890,42,now(s),24,soft,'m',1)
 line((1528,78),(1896,78),grid)
 for i,(name,col,y) in enumerate([('阵容',blue,142),('视觉',cyan,253),('复盘',violet,364)]):
  active=(i==0 and s>=14.175) or (i==1 and s>=97.847)
  c=col if active else '9098AD'
  path=curved((1667,y),(1748,y),(1722,250),(1776,250))
  stroke(path,'343846',2)
  state='未派发'
  if active:
   state=pick([(14.175,'已接单'),(30.964,'读取棋盘'),(35.804,'评估阵容'),(36.255,'待复核'),(41.83,'再评估'),(42.314,'已出结果'),(49.75,'已回传'),(78.698,'读棋盘'),(107.749,'已回传'),(114.944,'查阵容'),(119.465,'读棋盘'),(146.58,'已回传'),(150.903,'读棋盘')],s)[1]
   if i==1:state=pick([(97.847,'已接单'),(103.795,'查程序'),(113.144,'查掉落'),(134.247,'已回传'),(143.333,'取样'),(178.646,'已回传')],s)[1]
   stroke(path,blend('242D3D',blue,.65),5)
   pulses=([(14.175,False),(49.75,True),(107.749,True),(146.58,True)] if i==0 else [(97.847,False),(134.247,True),(178.646,True)])
   for u,back in pulses:
    z=t-tx(u)
    if z>=0:
     route=path if back else path[::-1]
     for d in (0,.19,.38):stream(route,(z-d)/(.5 if back else .8),c,.64)
   if 15.9<s<49.75 or (i==1 and s>103.79) or (i==0 and s>78.69):
    for j in range(0,140,16):circle(*path[j],2,blue)
    if 30.96<=s<42.32 or i==1 and 104<s<134 or i==0 and 114.944<s<146.58:arc(x=1558,y=y,r=38,a=t*295,b=t*295+202,c=blue,w=3)
  else:state='待命' if i else state
  node(1558,y,29,c,i,t*205,active)
  put(1600,y-17,name,26,c)
  put(1600,y+18,state,19,white if active else muted,'r')
 node(1830,250,52,gold,3,t*103,True)
 put(1830,162,'大模型',27,gold,'b',.5)
 put(1830,344,'主控',32,white,'b',.5)
 for u in [x[0] for x in tools]:
  if 0<=t-tx(u)<.7:arc(1830,250,63+int((t-tx(u))*18),0,360,'B49965',1)
 at,title=pick([(13.5,'载入试炼'),(14.175,'主控  →  阵容    分配任务'),(19.017,'主控  →  工具    检查录制状态'),(24.714,'主控  →  执行器    检查备战席'),(25.442,'执行器  →  主控    回读商店'),(28.754,'主控  →  执行器    购买对子'),(30.461,'执行器  →  主控    返回异常'),(31.286,'阵容助手    读取最新阵型'),(37.155,'主控  →  工具    修改程序'),(40.338,'主控  →  执行器    恢复购买'),(41.704,'执行器  →  主控    已上场'),(49.75,'阵容  →  主控    回传结果')]+routes,s)
 put(1527,434,title,23,blue if '阵容' in title else gold if '主控  →' in title else cyan)
 line((1528,470),(1896,470),grid)
logs=[
(13.5,'主控','加载游戏窗口',gold),(14.175,'阵容','接收主控分派的任务',blue),(19.017,'主控','检查录屏和原声音轨',gold),
(20.155,'读屏','商店尚未读清',cyan),(25.16,'暂停','备战席第 1 格未定位',E),
(25.442,'读屏','第 4、5 格都是瑟提',cyan),(28.754,'主控','留对子，准备升星',gold),
(30.158,'异常','写入日志时参数重名',E),(30.461,'回读','第 4 格为空，剩 2 金',cyan),
(31.286,'阵容','备战席有佐伊、瑟提',blue),(35.804,'阵容','调用阵容评估程序',blue),
(36.255,'阵容','评估程序返回异常',E),(37.155,'主控','修正日志参数',gold),
(40.338,'主控','从第 5 格恢复执行',gold),(41.054,'成交','瑟提入手，耗时 656 ms',green),
(41.704,'回执','瑟提已到第 1 排第 4 格',cyan),(42.314,'阵容','完成阵容评分',blue),(49.75,'阵容','向主控发回结果',blue)]
readcomm=read(P/"通信事件.json")
logs=sorted(logs+contacts+logs2)
def history(t,s):
 put(1528,516,'任务记录',26,white);put(1895,516,'原片时码',20,muted,'r',1)
 seen=[e for e in logs if e[0]<=s]
 for j,(u,name,msg,c) in enumerate(seen[-3:][::-1]):
  age=t-tx(u);y=786-101*j
  if j:y+=round(101*(1-ease((t-tx(seen[-1][0]))/.18)))
  if j==0 and age<.1:continue
  line((1542,y+7),(1542,y+42),grid,2);line((1542,y+42),(1558,y+42),grid,2)
  if age<.44:arc(1542,y,9,t*560,t*560+267,c,3)
  else:stroke([(1536,y),(1541,y+5),(1549,y-5)],c,2)
  put(1566,y,name,22,c)
  put(1892,y,now(u),21,muted,'m',1)
  typeout(t,tx(u)+.1,1566,y+42,msg,23,white if j==0 else soft,.38,'r')
 fill(1505,861,414,218,'191D28')
 put(1526,902,'本局执行统计',23,muted)
 put(1527,962,'任务与消息',24);put(1894,962,str(sum(1 for a,_,_,_ in readcomm if s>=a))+' 次',26,blue,'b',1)
 put(1527,1029,'非空操作批次',24);put(1894,1029,str(sum(s>=q for q in (25.1,29.145,40.338,76.497,84.681,112.46,118.40,124.91,151.66)))+' 批',26,gold,'b',1)
ideas=[(19.901,'开局策略','先看商店有没有对子，','保留金币给下一轮。',gold),
 (25.442,'识别结果','商店最右边两格，','都是瑟提。',cyan),
 (29.145,'买牌计划','先留对子，凑第三张','就能合成二星。',gold),
 (30.158,'操作暂停','写日志时出了错。','',E),
 (30.461,'核对成交','余额从 3 金降到 2 金，','第 4 格也已经空了。',cyan),
 (37.155,'修正程序','买牌已生效，','修改日志的重名参数。',gold),
 (40.338,'恢复执行','只买第 5 格，','让瑟提上前排。',gold),
 (41.816,'上场确认','瑟提负责前排接战，','佐伊留在备战席。',green)]
tools=[
 (14.175,'分派任务','followup_task','game_master','阵容助手已接单',blue),
 (19.017,'检查录制','exec','Get-Content   trial_b.json','检查画面与音轨状态',cyan),
 (24.714,'检查备战席','exec','i:b1','定位第 1 格弈子',cyan),
 (25.442,'读屏结果','exec','第 4 格  瑟提    第 5 格  瑟提','余额   3 金',cyan),
 (28.754,'分批下令','exec','i:b1   buy:4   buy:5','查弈子，按顺序购买',gold),
 (30.158,'异常回执','write_event','TypeError   /   name','同一参数收到两个值',E),
 (37.155,'修改程序','apply_patch','name   →   event_type','second_trial.py   /   write_event',gold),
 (40.338,'恢复下令','exec','buy:5   b2>r1c4   go','买牌，移到前排，开战',cyan),
 (41.816,'执行回执','buy:5','gold   2  →  1','第 5 格买入成功，前排已就位',green)]
tools.extend(calls)
ideas.extend(lines)
def bottom(t,s,raw):
 fill(0,846,1503,233,ink);line((0,846),(1503,846),grid,2)
 if s<19.901:
  if s>=14.175:
   put(41,915,'本局目标',24,muted)
   typeout(t,tx(14.175),40,985,'发条鸟的试炼   /   挑战 30 关',32,white,.65)
 else:
  at,h,z,b,c=pick(ideas,s)
  x=40
  r=rect(s)
  if r:
   X,Y,w,H=r
   q=min(173/w,144/H);dw,dh=round(w*q),round(H*q)
   top=966-dh//2;left=122-dw//2
   im[top:top+dh,left:left+dw]=cv2.resize(raw[Y:Y+H,X:X+w],(dw,dh))
   cv2.rectangle(im,(left-2,top-2),(left+dw+1,top+dh+1),C(c),2,A)
   x=240
   mx,my,mw,mh=map(round,(X*47/60,Y*47/60,w*47/60,H*47/60))
   for xx,yy,uu,vv in [(mx,my,1,1),(mx+mw,my,-1,1),(mx,my+mh,1,-1),(mx+mw,my+mh,-1,-1)]:
    for zz in [(xx+21*uu,yy),(xx,yy+17*vv)]:
     line((xx,yy),zz,ink,7);line((xx,yy),zz,c,4)
  put(x,899,h,25,c)
  typeout(t,tx(at),x,962,z,32,white,.38)
  typeout(t,tx(at)+.26,x,1014,b,32,white,.4)
 line((719,880),(719,1044),grid,2)
 if s<14.175:return
 u,desc,fn,arg,answer,c=pick(tools,s)
 put(758,897,'大模型主控',28,gold)
 put(924,897,'/   '+desc,24,soft)
 put(1467,897,now(u),22,muted,'m',1)
 put(757,958,'›',38,c)
 xx=put(789,958,fn,32,c,'m')
 typeout(t,tx(u),xx+20,958,arg,28,white,.31,'m' if arg.isascii() or '→' in arg else 'r')
 line((768,985),(768,1017),grid,2);line((768,1017),(792,1017),grid,2)
 typeout(t,tx(u)+.26,806,1017,answer,26,soft,.4,'r')
 k=(t-tx(u))/.7
 if k<1.3:
  path=midpath([(1840,281),(1907,320),(1907,851),(740,851),(740,929),(760,950)])
  stroke(path,blend('2F3242',c,.41),2)
  stream(path,k,c,.2)
def render(i,raw):
 global im
 s=secs[i];t=i/30
 im=stage.im=np.full((1080,1920,3),C('141620'),'uint8')
 if fr[i]<516:cv2.rectangle(raw,(864,547),(1055,605),C('081523'),-1);cv2.putText(raw,'AI  PLAYER',(885,586),0,.82,C(cyan),2,A)
 j=np.searchsorted(of,fr[i]);pos=masks[j];prev=masks[j-1]
 if of[j]!=fr[i] and pos and prev and prev!=pos:
  pos=[round(np.interp(fr[i],of[j-1:j+1],[l,r])) for l,r in zip(prev,pos)]
 if 105.9<s<112.9:cv2.rectangle(raw,(1168,75),(1243,119),C('081523'),-1)
 if pos:
  x,y=pos;cv2.rectangle(raw,(x-12,y-8),(x+140,y+30),C('0B1321'),-1);cv2.putText(raw,'AI  PLAYER',(x+10,y+17),0,.58,C(cyan),1,A)
 im[:846,:1504]=cv2.resize(raw,(1504,846),interpolation=3)
 if s>19.9:
  fill(1111,37,177,59,bg)
  put(1125,67,'战斗' if speed(i)==8 else ('快进' if speed(i)>1 else '原速'),28,gold if speed(i)==8 else white)
  put(1274,67,'×'+str(speed(i)),41,gold if speed(i)==8 else white,'e',1)
 line((1504,0),(1504,1079),grid,2)
 flow(t,s);history(t,s);bottom(t,s,raw)
 return im
def encode(filename,sound):
 return sp.Popen(['ffmpeg','-v','error','-y','-f','rawvideo','-pix_fmt','bgr24','-s','1920x1080','-r','30','-i','-','-i',str(sound),'-vf','scale=out_color_matrix=bt709,format=yuv420p','-c:v','h264_nvenc','-preset','p5','-cq','16','-b:v','14M','-c:a','aac','-b:a','192k','-movflags','+faststart',str(filename)],stdin=sp.PIPE)
def audio_slice(file,ss,length):
 return np.frombuffer(sp.check_output(['ffmpeg','-v','error','-ss',str(ss),'-i',str(file),'-t',str(length),'-vn','-ar','48000','-ac','2','-f','f32le','-']),np.float32).reshape(-1,2)
def soundtrack():
 z=[audio_slice(full,0,1.8)[:86400]]
 x=audio_slice(src,13.5,170)
 for a,b,r in edl:
  samples=len(range(a,b,r))*1600
  raw=x[(a-405)*1600:(b-405)*1600+19600]
  if r>1:
   filt={2:'atempo=2',3:'atempo=1.5,atempo=2',8:'atempo=2,atempo=2,atempo=2'}[r]
   raw=np.frombuffer(sp.check_output(['ffmpeg','-v','error','-f','f32le','-ar','48000','-ac','2','-i','-','-af',filt,'-f','f32le','-'],input=raw.tobytes()),np.float32).reshape(-1,2)
  arr=raw[:samples].copy()*{1:2.3,2:1.8,3:1.4,8:.92}[r]
  arr[:550]*=np.linspace(0,1,550)[:,None];arr[-550:]*=np.linspace(1,0,550)[:,None];z.append(np.tanh(arr))
 arr=np.vstack(z);assert len(arr)==2880000;arr[-10560:]*=np.linspace(1,0,10560)[:,None];sf.write('demo.wav',arr,48000)
def make():
 soundtrack()
 cap=cv2.VideoCapture(str(full));out=encode(outfile,'demo.wav')
 for i in range(54):out.stdin.write(cap.read()[1].tobytes())
 cap.release()
 cap=cv2.VideoCapture(str(src));cap.set(1,int(fr[0]));idx=0
 for f in range(fr[0],fr[-1]+1):
  cap.grab()
  if fr[idx]!=f:continue
  raw=cap.retrieve()[1]
  out.stdin.write(render(idx,raw).tobytes());idx+=1
 cap.release();out.stdin.close();assert out.wait()==0
 dump('主控记录.json',dict(工具=tools,决策依据=ideas,任务=logs,源帧区间=edl))
if __name__=='__main__':make()
