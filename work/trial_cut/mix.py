from timeline import *
import soundfile as sf,concurrent.futures,os,re

sr=48000
extra=20
def samples(t):return round(sr*t)
def compress(x,spd=1):
 if spd==1:return x
 chain='atempo=2,atempo=2' if spd==4 else f'atempo={spd}'
 cmd=['ffmpeg','-v','error','-f','f32le','-ar','48000','-ac',str(x.shape[1]),'-i','-','-af',chain,'-f','f32le','-']
 return np.frombuffer(sp.check_output(cmd,input=x.astype('<f4').tobytes()),np.float32).reshape(-1,x.shape[1])
def rms(x):return np.sqrt(np.mean(x*x)+1e-10)
def part(seg):
 a,b,v,i,j=seg;target=(j-i)*1600
 z=compress(music[a*1600:b*1600+int(.22*sr)],v)[:target]
 y=np.zeros((target,2),np.float32);y[:len(z)]=z
 f=min(570,len(z)//3)
 y[:f]*=np.linspace(0,1,f)[:,None];y[len(z)-f:len(z)]*=np.linspace(1,0,f)[:,None]
 if v>1:y*=.82 if v==2 else .65
 return i*1600,y
def split(s):
 clauses=re.split('(?<=[，。？！])',s)
 ret=[]
 for c in clauses:
  if not c:continue
  if ret and len(c)+len(ret[-1])<=16 and ret[-1][-1]=='，':ret[-1]+=c
  else:ret.append(c)
 return ret
def sub(s,voice,t):
 chunks=split(s);pos=[0];w=[len(c) for c in chunks];L=len(voice)
 env=np.mean(np.abs(voice[:L//960*960].reshape(-1,960)),axis=1)
 for k in range(1,len(chunks)):
  expect=sum(w[:k])/sum(w)*len(env)
  lo=max(int(expect-18),int(pos[-1]*50)+26);hi=min(int(expect+19),len(env)-22)
  cut=(lo+np.argmin(env[lo:hi]+0.000075*(np.arange(lo,hi)-expect)**2)) if hi>lo else int(expect)
  pos.append(cut/50)
 pos.append(L/sr+.09)
 return [(round(t+a,3),round(t+b,3),z.rstrip('。，')) for a,b,z in zip(pos,pos[1:],chunks)]
if __name__=='__main__':
 if not Path('bed.wav').exists():
  x=sp.check_output(['ffmpeg','-v','error','-i',str(src),'-vn','-ar','48000','-ac','2','-f','s16le','-'])
  music=np.frombuffer(x,'<i2').reshape(-1,2).astype('float32')/32768
  del x
  bed=np.zeros((n*1600,2),'float32')
  with concurrent.futures.ThreadPoolExecutor(4) as pool:
   for i,y in pool.map(part,edl):bed[i:i+len(y)]=y
  sf.write('bed.wav',bed,sr);del music,bed
 bed,_=sf.read('bed.wav',dtype='float32',always_2d=True)
 print('game rms',rms(bed),np.percentile(np.sqrt(np.mean(bed[:len(bed)//48000*48000].reshape(-1,96000)**2,axis=1)),[1,10,50,90,99]))
 mix=np.zeros((len(bed)+samples(extra),2),np.float32)
 mix[:len(bed)]=bed*min(2.2,.079/rms(bed));mix[len(bed)-samples(2):len(bed)]*=np.linspace(1,0,samples(2))[:,None]
 sublines=[];plan=[]
 for k,s in enumerate(scenes):
  y,sr0=sf.read('voice/'+s['id']+'.wav',dtype='float32',always_2d=True)
  assert sr0==sr
  y=compress(y,.952 if k not in [0,13,14,15] else (.934 if k>=13 else 1))
  t=to(s['t'])
  t={1:to(27.48),2:to(191),3:to(423.5),4:to(503),5:to(779),6:to(1031.5),7:to(1114),8:to(1344.5),9:to(1527),10:to(1772),11:to(1867),12:to(1962.9),13:n/30+.36,14:n/30+3.25,15:n/30+10.82}.get(k,t)
  start=samples(t);stop=start+len(y)
  gain=.143/rms(y)
  fade=round(.24*sr);fade2=round(.45*sr);a=max(0,start-fade)
  mix[a:start]*=np.linspace(1,.26,start-a)[:,None];mix[stop:stop+fade2]*=np.linspace(.26,1,fade2)[:,None]
  mix[start:stop]=mix[start:stop]*.26+y*gain
  sublines+=sub(s['text'],y,t)
  plan.append(dict(**s,start=t,end=stop/sr))
  print(k,stamp(t),stamp(stop/sr),round(gain,2))
 js('sub.json',sublines);js('落点.json',plan)
 sf.write('mix.wav',.95*np.tanh(mix),sr)
 def srt(t):return '00:'+stamp(t).replace('.',',')
 save('旁白.srt','\n\n'.join(f'{k+1}\n{srt(a)} --> {srt(b)}\n{txt}' for k,(a,b,txt) in enumerate(sublines))+'\n')