from body import *
from opener import plate
import soundfile as sf
def readframe(raw,f):
 j=np.searchsorted(of,f);pos=masks[j] or masks[j-1]
 if pos:
  x,y=pos;cv2.rectangle(raw,(x-10,max(0,y-4)),(x+133,y+25),C('0B1321'),-1);cv2.putText(raw,'AI  PLAYER',(x+11,y+17),0,.58,C(cyan),1,A)
 return raw
def audio():
 offset=fr[0]/30-3.2
 wav=sp.check_output(['ffmpeg','-v','error','-ss',str(offset),'-i',str(src),'-t','51','-vn','-f','f32le','-ac','2','-ar','48000','-'])
 x=np.frombuffer(wav,'<f4').reshape(-1,2)
 parts=[]
 for a,b,k,w,level in [(0,96,1,96,.60),(96,768,8,84,.34),(768,1392,2,312,.76),(1392,1500,1,108,1)]:
  seg=x[a*1600:b*1600+15000]
  if k>1:
   z=sp.check_output(['ffmpeg','-v','error','-f','f32le','-ac','2','-ar','48000','-i','-','-af',','.join(['atempo=2']*int(math.log2(k))),'-f','f32le','-'],input=seg.tobytes())
   seg=np.frombuffer(z,'<f4').reshape(-1,2)
  clip=seg[:w*1600].copy()*level
  clip[:1600]*=np.linspace(0,1,1600)[:,None];clip[-1600:]*=np.linspace(1,0,1600)[:,None];parts.append(clip)
 z=np.vstack(parts);assert len(z)==960000
 z[-17000:]*=np.linspace(1,0,17000)[:,None]**1.7
 sf.write('game.wav',np.tanh(z*min(3.0,.08/np.sqrt(np.mean(z**2)))),48000)
def render():
 pic=plate()[:,:,::-1].copy()
 cv2.imwrite('cover.jpg',cv2.resize(pic,(960,540),interpolation=3))
 if '--check' in sys.argv:
  v=cv2.VideoCapture(str(src));ims=[]
  for i in [20,55,114,158,280,393,445,495]:
   v.set(1,int(fr[i]));raw=readframe(v.read()[1],fr[i]);ims.append(cv2.resize(draw(i,raw),(768,432),interpolation=3))
  v.release();cv2.imwrite('test.jpg',np.vstack([np.hstack(ims[k:k+2])for k in range(0,len(ims),2)]));return
 audio()
 q=sp.Popen(['ffmpeg','-v','error','-y','-f','rawvideo','-pix_fmt','bgr24','-s','1920x1080','-r','30','-i','-','-i','game.wav','-vf','scale=out_color_matrix=bt709,format=yuv420p','-c:v','h264_nvenc','-preset','p5','-cq','16','-b:v','14M','-c:a','aac','-b:a','192k','-movflags','+faststart',str(outfile)],stdin=sp.PIPE)
 for i in range(96):q.stdin.write(cover(i,pic).tobytes())
 p=sp.Popen(['ffmpeg','-v','error','-threads','5','-ss',str(fr[0]/30),'-i',str(src),'-an','-vf',"select='if(lt(n,672),not(mod(n,8)),if(lt(n,1296),not(mod(n-672,2)),1))',setpts=N/(30*TB)",'-frames:v','504','-pix_fmt','bgr24','-f','rawvideo','-'],stdout=sp.PIPE)
 for i,f in enumerate(fr):
  data=p.stdout.read(1920*1080*3)
  raw=np.frombuffer(data,np.uint8).reshape(1080,1920,3).copy()
  q.stdin.write(draw(i,readframe(raw,f)).tobytes())
 q.stdin.close();assert q.wait()==p.wait()==0
 dump('事件对照.json',dict(原片起止=[secs[0],(fr[-1]+1)/30],收发=[(round(tx(u)+3.2,3),u,x,y)for u,x,y,_ in comm],并行建议=summary,主控原文节选=reason,指令=order,成交=ev('bought'),样片帧数=600))
if __name__=='__main__':
 import sys
 render()
