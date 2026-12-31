from pathlib import Path
import sys,csv,json,subprocess as sp,numpy as np
sys.path.insert(0,'../run2')
import recap
src=next(Path('../../outputs/第二局实录').glob('*发布版.mp4'))
out=src.parent/'云顶之弈·四个智能体五星通关30关.mp4'
meta,actions,caps,notes=recap.read_logs()
rounds=list(csv.DictReader(open(src.parent/'第二局时间轴.csv',encoding='utf-8-sig')))
def sec(x):a,b=x.split(':');return int(a)*60+float(b)
def stamp(t):return '%02d:%06.3f'%(t//60,t%60)
def save(f,txt):Path(f).write_text(txt,encoding='utf-8')
def js(f,data):save(f,json.dumps(data,ensure_ascii=False,indent=1))
def read(f):return json.loads(Path(f).read_text(encoding='utf-8'))
scenes=read('分镜.json')
speeds=np.full(59360,4,int)
def mark(a,b,v):speeds[max(0,round(a*30)):round(b*30)]=v
for x in recap.segment_batches(actions,meta['timeline_origin']):
 if x['end'] and x['ops']:mark(x['sent']-.18,x['end']+.35,1)
for r in rounds:mark(sec(r['开战'])+.22,sec(r['战后观测']),2)
mark(0,31,1)
for a,b in [(39,42),(196,204),(424,432),(507,511),(783,790),(1034,1040),(1120,1126),(1340,1350),(1531,1538),(1777,1786),(1863,1870),(1950,1979)]:mark(a,b,1)
def segments():
 borders=np.where(np.diff(speeds)!=0)[0]+1
 return list(zip([405]+list(borders),list(borders)+[59360]))
for a,b in segments():
 if b-a<36 and speeds[a]==4: speeds[a:b]=1
edl=[];frame=[];n=0
for a,b in segments():
 v=int(speeds[a]);fr=list(range(int(a),int(b),v))
 edl.append((int(a),int(b),v,n,n+len(fr)));frame+=fr;n+=len(fr)
frame=np.array(frame)
def to(t):return np.searchsorted(frame,round(t*30))/30
def expr(L):
 if len(L)==1:
  a,b,v,i,j=L[0];return f'not(mod(n-{a},{v}))' if v!=1 else '1'
 k=len(L)//2;return f'if(lt(n,{L[k][0]}),{expr(L[:k])},{expr(L[k:])})'
def select(ending=59360):return f"trim=end_frame={ending},select='gte(n,405)*{expr(edl)}',setpts=N/(30*TB)"
if __name__=='__main__':
 js('变速表.json',edl)
 print(n,n/30,len(edl),[(i,sum(j-k for a,b,v,k,j in edl if v==i)/30) for i in (1,2,4)])
 print([(s['t'],stamp(to(s['t']))) for s in scenes])
 print('timeline',[(r['关卡'],stamp(to(sec(r['备战起点'])))) for r in rounds[::10]])
 save('进度.md','横版轻解说，四个智能体从加载到五星通关，片头叠在加载页。片源为第二局发布版。保留原声、失误和30关，倍速标识按原片帧号生成。分镜.json 记录原片秒数与落点，2000起为片尾。变速表.json 各列为原起、原止、倍速、成片起、成片止，帧号右端不含。下一步核对配音、昵称跟踪和渲染。')
