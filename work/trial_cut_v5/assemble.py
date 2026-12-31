from screen import *
import wave
def probe(f):
 return json.loads(sp.check_output(['ffprobe','-v','error','-show_entries','stream=codec_name,width,height,avg_frame_rate,duration,nb_frames,channels,sample_rate,start_time,time_base:format=duration,size','-of','json',str(f)]))
def write(name,txt):Path(name).write_text(txt,encoding='utf-8')
def join():
 names=['head.mp4']+[f'p{i:02}.mp4' for i,l,h in jobs]+['tail.mp4']
 sizes=[54]+[h-l for i,l,h in jobs]+[540]
 for name,amount in zip(names,sizes):
  st=probe(destination(name))['streams'][0]
  assert int(st['nb_frames'])==amount and st['avg_frame_rate']=='30/1',(st,amount)
 files='ffconcat version 1.0\n'+''.join(f"file '{name}'\nduration {qty/30:.9f}\n" for name,qty in zip(names,sizes))
 write(destination('clips.txt'),files)
 sp.run(['ffmpeg','-v','error','-xerror','-y','-f','concat','-safe','0','-i',destination('clips.txt'),'-i',destination('full.wav'),'-map','0:v','-map','1:a','-c:v','copy','-c:a','aac','-b:a','224k','-movflags','+faststart',str(movie)],check=True)
def validate():
 info=probe(movie)
 print(info,flush=True)
 assert int(info['streams'][0]['nb_frames'])==n+594
 assert abs(float(info['streams'][0]['duration'])-float(info['streams'][1]['duration']))<.03
 pts=sum([read(f'loc{i:02}.json') for i,l,h in jobs],[])
 assert len(pts)==n
 stats=[];blacks=[];fails=[];checked=0
 cap=av.open(str(movie));v=cap.streams.video[0];v.thread_count=7
 count=0;sharp=[]
 for f in cap.decode(v):
  i=count;count+=1
  assert abs(float(f.pts*v.time_base)-i/30)<.001,(i,f.pts)
  luma=np.frombuffer(f.planes[0],dtype=np.uint8,count=f.planes[0].line_size*1080).reshape(1080,-1)[:,:1920]
  if luma[::14,::14].max()<46:blacks.append(i)
  j=i-54
  if 0<=j<n:
   if pts[j]:
    x,y=pts[j];checked+=1
    region=luma[max(0,round((y+1)*47/60)):round((y+22)*47/60),round((x+1)*47/60):round((x+120)*47/60)]
    value=region.mean()
    if value>85:
     if (x+130)*47/60>=1110 and x*47/60<=1290 and (y+22)*47/60>=36 and y*47/60<=97:stats.append(i)
     else:fails.append((i,round(float(value),1)))
   if i%15==0:
    sample=luma[5:841:12,3:1500:12]
    sharp.append(round(float(sample.std()),1))
  if i%6000==0:print('decode',i,len(fails),flush=True)
 cap.close()
 assert count==n+594
 sp.run(['ffmpeg','-v','error','-xerror','-i',str(movie),'-vn','-f','null','-'],check=True)
 assert all(all(r==8 for r in rate[bisect.bisect_left(frames,b):bisect.bisect_left(frames,c)])for a,b,c in bd)
 report=dict(媒体=info,总帧数=count,画面采样最小标准差=min(sharp),暗场帧=blacks[:50],遮挡检查数=checked,倍速重叠亮区=len(stats),其他亮区=fails[:60],需另复查=len(fails),关卡数=len(rounds),通信记录=len(events),回执=len(res),聚焦目标=len(cues),开场秒=1.8,片尾秒=18,音频解码='通过',视频时间戳检查='通过')
 dump('终稿核验.json',report);print(report,flush=True)
if __name__=='__main__':
 if '--wait' in sys.argv:
  for _ in range(160):
   if all(Path(f'loc{i:02}.json').exists() for i,l,h in jobs):break
   time.sleep(2)
 if '--check' not in sys.argv:join()
 validate()
