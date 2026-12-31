from finish_focus import *
import cv2
thumb=target.parent/'聚焦版·开头30秒预览.mp4'
sp.run(['ffmpeg','-v','error','-y','-i',str(target),'-t','30','-vf','scale=1280:720:flags=lanczos','-c:v','h264_nvenc','-preset','p4','-cq','20','-b:v','5M','-r','30','-c:a','copy','-movflags','+faststart',str(thumb)],check=True)
print(sp.check_output(['ffprobe','-v','error','-show_entries','format=duration,size','-of','csv=p=0',str(thumb)]))
v=cv2.VideoCapture(str(target));ims=[]
for a,b in windows:
 v.set(1,round(a+(b-a)*.58))
 z=v.read()[1];ims.append(cv2.resize(z,(420,236),interpolation=cv2.INTER_AREA))
v.release()
imgs=ims+[np.zeros_like(ims[0]) for _ in range(2)]
for i in [0,12]:
 cv2.imwrite('checkFinal%d.jpg'%i,np.vstack([np.hstack(imgs[k:k+3]) for k in range(i,i+12,3)]))
