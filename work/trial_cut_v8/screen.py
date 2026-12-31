from plan import *
import demo,stage,cv2,sys,functools,os,time,traceback
canvas=np.full((1080,1920,3),C('141620'),np.uint8)
def board(t,s,i,raw):
 im=canvas.copy();im[:846,:1504]=cv2.resize(raw,(1504,846),interpolation=cv2.INTER_LINEAR)
 return demo.canvas_overlay(im,t,s,i,raw)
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
 w.width=1920;w.height=1080;w.pix_fmt='yuv420p';w.bit_rate=10300000;w.gop_size=60
 w.options={'preset':'p4','cq':'18','rc':'vbr','bf':'2'}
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
jobs=[(i,round(n*i/24),round(n*(i+1)/24))for i in range(24)]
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
  with cf.ProcessPoolExecutor(5) as pool:
   for j,q in pool.map(chunk,[job for job in jobs if '--resume' not in sys.argv or not Path(f'loc{job[0]:02}.json').exists()]):
    done+=q;print(j,done,round(time.time()-start,2),flush=True)
    dump('分段进度.json',dict(done=done,seconds=time.time()-start))
