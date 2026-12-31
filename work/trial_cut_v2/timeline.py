from pathlib import Path
import sys,csv,json,subprocess as sp,numpy as np
sys.path.insert(0,'../run2')
import recap
src=next(Path('../../outputs/第二局实录').glob('*发布版.mp4'))
out=src.parent/'云顶之弈·四智能体通关30关·协作回放版.mp4'
meta,actions,caps,notes=recap.read_logs()
rounds=list(csv.DictReader(open(src.parent/'第二局时间轴.csv',encoding='utf-8-sig')))
def sec(x):a,b=x.split(':');return int(a)*60+float(b)
def stamp(t):return '%02d:%06.3f'%(t//60,t%60)
def save(f,txt):Path(f).write_text(txt,encoding='utf-8')
def js(f,data):save(f,json.dumps(data,ensure_ascii=False,indent=1))
def read(f):return json.loads(Path(f).read_text(encoding='utf-8'))
scenes=read('分镜.json')
old=read('../trial_cut/变速表.json')
oldframes=np.concatenate([np.arange(a,b,v) for a,b,v,_,_ in old])
edl=[];n=0;index=[]
fights=[(round((sec(r['开战'])+.22)*30),round(min(1954.6,sec(r['战后观测']))*30)) for r in rounds]
for a,b,v,i,j in old:
 cuts=sorted(set([a,b]+[k for r in fights for k in r if a<k<b and v==1]))
 for left,right in zip(cuts,cuts[1:]):
  speed=4 if v>1 or any(x<=left<y for x,y in fights) else 1
  ix=list(range(i+(left-a)//v,i+(right-a+v-1)//v,speed//v))
  edl.append((left,right,speed,n,n+len(ix)));n+=len(ix);index+=ix
frame=oldframes[index]
assert (np.concatenate([np.arange(a,b,v) for a,b,v,i,j in edl])==frame).all()
assert len(frame)==n
def to(t):return np.searchsorted(frame,round(t*30))/30
def expr(L):
 if len(L)==1:
  a,b,v,i,j=L[0];return f'not(mod(n-{a},{v}))' if v!=1 else '1'
 k=len(L)//2;return f'if(lt(n,{L[k][0]}),{expr(L[:k])},{expr(L[k:])})'
def select(ending=59360):return f"trim=end_frame={ending},select='gte(n,405)*{expr(edl)}',setpts=N/(30*TB)"
if __name__=='__main__':
 js('变速表.json',edl)
 print(n,n/30,len(edl),[(i,sum(j-k for a,b,v,k,j in edl if v==i)/30) for i in (1,4)])
 print([(s['t'],stamp(to(s['t']))) for s in scenes])
 print('timeline',[(r['关卡'],stamp(to(sec(r['备战起点'])))) for r in rounds[::10]])
 save('进度.md','横版轻解说，四个智能体从加载到五星通关，片头为动态策略架构。片源为第二局发布版。保留原声、失误和30关，倍速标识按原片帧号生成。分镜.json 记录原片秒数与落点，2000起为片尾。变速表.json 各列为原起、原止、倍速、成片起、成片止，帧号右端不含。下一步核对配音、昵称跟踪和渲染。')
