from finish_focus import *
import time,cv2,hashlib
while "progress=end" not in Path('聚焦编码.log').read_text(encoding='utf-8')[-100:]:time.sleep(1)
time.sleep(1)
meta=json.loads(sp.check_output(['ffprobe','-v','error','-show_entries','stream=codec_name,width,height,avg_frame_rate,duration,nb_frames,channels,sample_rate,start_time:format=duration,size','-of','json',str(target)]))
print(meta,flush=True)
assert int(meta['streams'][0]['nb_frames'])==n+600
assert abs(float(meta['streams'][0]['duration'])-float(meta['streams'][1]['duration']))<.05
def decoder(path):
 return sp.Popen(['ffmpeg','-v','error','-xerror','-threads','6','-filter_threads','2','-i',str(path),'-map','0:a?','-map','0:v','-f','null','NUL','-map','0:v','-vf','scale=320:180:flags=area,format=gray','-f','rawvideo','-'],stdout=sp.PIPE)
def audio_hash(f):
 return sp.check_output(['ffmpeg','-v','error','-i',str(f),'-map','0:a','-c:a','copy','-f','hash','-hash','sha256','-']).decode().strip()
def get(p):
 b=p.stdout.read(320*180)
 if b:return np.frombuffer(b,'uint8').reshape(180,320)
 return None
p=decoder(target);q=decoder("focus.mp4")
frames=set(i for a,b in windows for i in range(a,b));d=[];black=[];i=0
while True:
 y=get(p)
 if y is None:break
 if i in frames:
  x=get(q)
  assert x is not None
  d.append((i,round(float(cv2.absdiff(x,y).mean()),3)))
 if y.max()<40:black.append(i)
 i+=1
 if i%6000==0:print(i,'frames',len(d),max(r[1] for r in d),flush=True)
assert get(q) is None and p.wait()==q.wait()==0
assert len(d)==len(frames) and i==n+600
audio=(audio_hash(target)==audio_hash(out))
print('audio',audio,flush=True)
report={'终稿':target.name,'媒体':meta,'解码通过帧数':i,'原声及配音混合音轨与协作版一致':audio,'聚焦段数':len(windows),'聚焦逐帧核对数':len(d),'聚焦段320x180亮度平均绝对误差最大值':max(a[1]for a in d),'需复检帧':[j for j,z in d if z>3][:50],'暗场帧':black[:25],'时间轴':read('时间轴检查.json')}
js('聚焦终稿核验.json',report);print('done',report['需复检帧'],black[:20])
