from timeline import *
import cv2,time
cv2.setNumThreads(1)
def hp(g):return cv2.addWeighted(g,1.0,cv2.blur(g,(5,5)),-1,128)
p=sp.Popen(['ffmpeg','-loglevel','error','-threads','5','-filter_threads','3','-i',str(src),'-an','-vf',select()+',scale=960:540:flags=area,format=gray','-pix_fmt','gray','-f','rawvideo','-'],stdout=sp.PIPE)
v=cv2.VideoCapture(str(src));v.set(1,1290);ref=v.read()[1];v.release()
g=hp(cv2.resize(cv2.cvtColor(ref,cv2.COLOR_BGR2GRAY),(960,540),interpolation=cv2.INTER_AREA))
tmp=g[243:252,189:245]
res=[];x,y=189,243;start=time.time()
def match(X,Y,A,B):
 m=cv2.matchTemplate(im[Y:B,X:A],tmp,cv2.TM_CCOEFF_NORMED)
 _,score,_,(ax,ay)=cv2.minMaxLoc(m)
 return score,X+ax,Y+ay
for i,k in enumerate(frame):
 z=p.stdout.read(960*540)
 if not z:break
 im=hp(np.frombuffer(z,np.uint8).reshape(540,960))
 score,u,w=match(max(0,x-47),max(0,y-41),x+103,y+50)
 if score<.40:score,u,w=match(75,0,875,436)
 if score>.33:x,y=u,w
 res.append((round(score,3),u*2-4,w*2-2))
 if i%4000==0:print(i,score,u,w,time.time()-start,flush=True);js('name.json',res)
js('name.json',res)
print(p.wait(),len(res),np.percentile(np.array(res)[:,0],[1,5,10,25,50,75,95]))