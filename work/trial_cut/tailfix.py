from timeline import *
import sys
def ff(*args):sp.run(['ffmpeg','-y','-v','error',*args],check=True)
cut=34500
assert np.all(np.diff(frame[cut:])==1)
def newtail():
 ff('-ss',f'{frame[cut]/30:.7f}','-i',str(src),'-an','-vf','setpts=PTS-STARTPTS+1150/TB,tpad=stop_mode=clone:stop_duration=20,ass=图层.ass,setpts=PTS-STARTPTS','-c:v','h264_nvenc','-preset','p4','-rc','vbr','-cq','18','-b:v','12M','-maxrate','24M','-bufsize','30M','-g','60','-bf','3','-pix_fmt','yuv420p','-r','30','tail.mp4')
def combine():
 ff('-i',str(out),'-map','0:v','-frames:v',str(cut),'-c:v','copy','head.mp4')
 save('join.txt',"file 'head.mp4'\nfile 'tail.mp4'\n")
 ff('-f','concat','-safe','0','-i','join.txt','-i',str(out),'-map','0:v','-map','1:a','-c','copy','-movflags','+faststart','complete.mp4')
 info=json.loads(sp.check_output(['ffprobe','-loglevel','error','-show_entries','stream=nb_frames,duration,start_time,avg_frame_rate','-of','json','complete.mp4']))
 print(info)
 assert int(info["streams"][0]["nb_frames"])==35365
 assert abs(float(info["streams"][0]["duration"])-1178.833)<.002
if __name__=='__main__':
 if '--join' in sys.argv: combine()
 else:newtail()
