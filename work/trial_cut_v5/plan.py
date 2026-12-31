from stage import *
import sys,bisect,csv,os
sys.path.extend(['../run2','local/packages'])
import av,recap
cv2.setNumThreads(1)
meta,act,caps,_=recap.read_logs()
rounds=list(csv.DictReader(open(D/'第二局时间轴.csv',encoding='utf-8-sig')))
def sec(z):a,b=z.split(':');return float(a)*60+float(b)
def mark(s):return '%02d:%06.3f'%(s//60,s%60)
bd=[(round(sec(r['备战起点'])*30),round((sec(r['开战'])+.22)*30),round(min(1954.6,sec(r['战后观测']))*30)) for r in rounds]
base=read(P/'变速表.json')
speeds=np.ones(59360,'i')
basefr=[]
for a,b,v,i,j in base:
 if v==4:speeds[a:b]=2
 basefr.extend(range(a,b,v))
for a,b,c in bd:speeds[b:c]=8
speeds[17408:18080]=8;speeds[18080:18704]=2;speeds[18704:18812]=1
speeds[405:600]=2
speeds[1954*30+18:]=1
speeds[930:1170]=4
bounds=[405]+[int(i) for i in np.flatnonzero(np.diff(speeds))+1 if i>405]+[len(speeds)]
edl=[];frames=[];rate=[]
for l,h in zip(bounds,bounds[1:]):
 speed=int(speeds[l]);start=len(frames);frames.extend(range(l,h,speed));rate.extend([speed]*(len(frames)-start));edl.append((l,h,speed,start,len(frames)))
n=len(frames)
def T(s):return bisect.bisect_left(frames,round(s*30))/30
def frombase(t):return basefr[min(len(basefr)-1,round(t*30))]/30
def destination(l):return str(outdir/l)
outdir=Path('local/render/tft_cut_30_trial');outdir.mkdir(parents=True,exist_ok=True)
movie=D/'云顶之弈·四个智能体一盘云顶·无旁白完整版.mp4'
comm=read(P/'通信事件.json')
topics=read(P/'通信时码.json')
events=[(T(a),who,dest,a,topics[j][-1])for j,(a,who,dest,kind) in enumerate(comm)]
cues=[]
for keys,stop,_,_ in read(P/'操作聚焦.json'):
 for i,(a,label,box,hit,_) in enumerate(keys):
  end=keys[i+1][0] if i<len(keys)-1 else stop
  cues.append((T(frombase(a)),T(frombase(end)),label,box,T(frombase(hit)) if hit else -10))
fixes=read('../run2/hud_fix/更正计划.json')
decs=[]
for x in act:
 if x['kind']=='batch' and x['order'].get('actions'):
  s=x['t'];txt=x['order']['why']
  for h in fixes:
   if abs(s-h['start'])<1:txt=h['card']['detail']
  decs.append((T(s),s,txt,x['order']['actions']))
def ix(seq,v):return bisect.bisect_right(seq,v,key=lambda x:x[0])-1
def last(seq,v):return seq[max(0,ix(seq,v))]
ops=[]
for _,s,h,m,k in read(P/'同期操作.json'):
 if 580.22<=s<=627.1:continue
 h=h.replace('改码','修订')
 if h=='暂停':title='暂停核验'
 elif h=='成交':title='购买回执'
 elif h=='下令':title='下发本批指令'
 elif h=='战前':title='战前核对'
 elif h=='读屏':title='识别棋盘'
 elif h.endswith('修订'):title='更新程序'
 else:title='观察棋盘'
 ops.append([s,h[:2] if '修订' in h else h,title,m,gold if h=='下令' else 'FFAC72' if h=='暂停' else cyan if h in ('读屏','战前','成交') else blue,s+.18])
for e,r in zip(comm,topics):
 s,u,v,k=e
 if 580.22<=s<=627.1:continue
 h=v if u=='主控' else u
 ops.append([s,h,('接收主控任务' if k=='followup_task' else '接收主控消息') if u=='主控' else '回传任务结果',('主控 → '+v if u=='主控' else u+' → 主控')+'  ·  '+r[-1],{'视觉':cyan,'复盘':violet,'阵容':blue}[h],s+.35])
for x in act:
 s=x['t']
 if 580.22<=s<=627.1:continue
 if x['kind']=='bought' and not any(abs(y[0]-s)<.1 and y[1]=='成交' for y in ops):
  ops.append([s,'成交','商店第 %d 格'%x['j'],x['name']+'   /   已买入',green,s+.12])
 if x['kind']=='lookup' and 'summary' in x.get('advice',{}) and len(x['advice']['summary'])<=16:
  ops.append([s,'策略','核对新商店',x['advice']['summary'],green,s+.25])
ops.sort()
# no waiting on a stale roster after an actual round change
oldindex=np.minimum(np.searchsorted(of,frames),len(of)-1)
if __name__=='__main__':
 print(n,n/30,n/30+19.8,len(decs),len(ops),len(edl),len(cues))
 print('max', max(map(lambda x:len(x[2]),decs)),[q for q in decs if q[2]==''][:1])
 print([(a,b)for a,b,c in bd if a>0][:2])
 print([(s,mark(T(s)+1.8))for s in [25,30,40,202,319,428,580.2667,602.66,623.59,638,644,787,1038,1346,1535,1779,1868,1931,1964,1978.65]])
 print([(t,s,txt) for t,s,txt,z in decs if 540<s<575 or 900<s<918 or 1094<s<1104])
 dump('变速表.json',edl);dump('本局任务.json',ops);dump('决策原文.json',decs);dump('焦点.json',cues)
