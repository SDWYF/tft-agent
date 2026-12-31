from timeline import *
import cv2, time
cv2.setNumThreads(1)
while not Path("编码进度.log").exists() or "progress=end" not in Path("编码进度.log").read_text(encoding='utf-8')[-200:]:time.sleep(2)
time.sleep(1)
info=json.loads(sp.check_output(['ffprobe','-v','error','-show_entries','stream=codec_name,width,height,avg_frame_rate,duration,nb_frames,channels,sample_rate:format=duration,size','-of','json',str(out)]))
print(info,flush=True)
assert int(info['streams'][0]['nb_frames'])==n+600
assert abs(float(info['streams'][0]['duration'])-float(info['streams'][1]['duration']))<.08
p=sp.Popen(['ffmpeg','-v','error','-xerror','-threads','6','-filter_threads','3','-i',str(out),'-map','0:a','-f','null','NUL','-map','0:v','-vf','scale=640:360:flags=area,format=gray','-f','rawvideo','-'],stdout=sp.PIPE)
pts=read('遮挡坐标.json')
missing=[];black=[];score=[];i=0;checked=0
while True:
 b=p.stdout.read(640*360)
 if not b:break
 im=np.frombuffer(b,np.uint8).reshape(360,640)
 if im[::6,::6].max()<40:black.append(i)
 if i<n and pts[i]:
  x,y=pts[i];checked+=1
  val=im[(y+3)//3:(y+21)//3,(x+2)//3:(x+120)//3].mean()
  if val>85:missing.append([i,round(float(val),2)])
 if i<n and 1962<frame[i]/30<1968:score.append(im[86:141,480:630].mean())
 i+=1
 if i%6000==0:print(i,len(missing),flush=True)
assert p.wait()==0 and i==n+600
report={'媒体':info,'完整解码帧数':i,'动态遮挡检查帧数':checked,'遮挡亮度异常数':len(missing),'复核前50处':missing[:50],'全黑候选':black[:45],'全黑候选数':len(black),'关卡数':len(rounds),'分段数':len(edl),'静音或画面抽检':'另见制作说明'}
js('成片检查.json',report);print(report,flush=True)
