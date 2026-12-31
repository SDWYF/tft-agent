from timeline import *
import cv2,time
cv2.setNumThreads(1)
p=sp.Popen(['ffmpeg','-loglevel','error','-threads','5','-filter_threads','2','-i',str(src),'-an','-vf',select()+',format=yuv420p,extractplanes=u','-pix_fmt','gray','-f','rawvideo','-'],stdout=sp.PIPE)
v=cv2.VideoCapture(str(src));v.set(1,1290);ref=v.read()[1];v.release()
g=cv2.cvtColor(ref,cv2.COLOR_BGR2YUV_I420)[1080:1350].reshape(540,960)
tmp=g[253:268,194:254]
res=[];x,y=194,253;start=time.time()
def match(X,Y,A,B):
 m=cv2.matchTemplate(im[Y:B,X:A],tmp,cv2.TM_CCOEFF_NORMED)
 _,score,_,(ax,ay)=cv2.minMaxLoc(m)
 return score,X+ax,Y+ay
for i,k in enumerate(frame):
 z=p.stdout.read(960*540)
 if not z:break
 im=np.frombuffer(z,np.uint8).reshape(540,960)
 score,u,w=match(max(0,x-50),max(0,y-43),x+110,y+58)
 if score<.81:
  score,u,w=match(60,0,864,427)
 if score>.70:x,y=u,w
 res.append((round(score,3),u*2-14,w*2-22))
 if i%4000==0:print(i,score,u,w,time.time()-start,flush=True);js('bar.json',res)
js('bar.json',res)
print(p.wait(),len(res),np.percentile(np.array(res)[:,0],[1,5,10,25,50,75,95]))
