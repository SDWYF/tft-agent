from screen import *
import wave
def probe(f):
 return json.loads(sp.check_output(['ffprobe','-v','error','-show_entries','stream=codec_name,width,height,avg_frame_rate,duration,nb_frames,channels,sample_rate,start_time,time_base:format=duration,size','-of','json',str(f)]))
def write(name,txt):Path(name).write_text(txt,encoding='utf-8')
def join():
 names=['head.mp4']+[f'p{i:02}.mp4' for i,l,h in jobs]+['tail.mp4']
 sizes=[54]+[h-l for i,l,h in jobs]+[240]
 for name,amount in zip(names,sizes):
  st=probe(destination(name))['streams'][0]
  assert int(st['nb_frames'])==amount and st['avg_frame_rate']=='30/1',(st,amount)
 files='ffconcat version 1.0\n'+''.join(f"file '{name}'\nduration {qty/30:.9f}\n" for name,qty in zip(names,sizes))
 write(destination('clips.txt'),files)
 sp.run(['ffmpeg','-v','error','-xerror','-y','-f','concat','-safe','0','-i',destination('clips.txt'),'-i',destination('full.wav'),'-map','0:v','-map','1:a','-c:v','copy','-c:a','aac','-b:a','224k','-metadata','title=基于 Codex 多智能体协同的云顶之弈全自动对局系统','-movflags','+faststart',str(movie)],check=True)

def bookends():
 import shutil
 from newtitle import opening
 opening()
 for target,srcmov,cnt in [('tail.mp4',D/'片尾·系统架构与下期预告·8秒.mp4',240)]:
  v=av.open(str(srcmov))
  fout,w=encoder(destination(target))
  for i,frm in enumerate(v.decode(video=0)):
   if i==cnt:break
   send(fout,w,frm.to_ndarray(format='bgr24'))
  finish(fout,w);v.close()
if __name__=='__main__':
 if '--bookends' in sys.argv:bookends()
 else:join()
