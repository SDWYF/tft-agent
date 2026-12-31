from timeline import *
import cv2,collections
cv2.setNumThreads(1)
pts=read('遮挡坐标.json')
speed=np.zeros(n,dtype=int)
for a,b in read('倍速标记.json'):speed[a:b]=1
p=sp.Popen(['ffmpeg','-v','error','-xerror','-threads','6','-filter_threads','3','-i',str(out),'-map','0:v','-vf','scale=640:360:flags=area,format=gray','-f','rawvideo','-'],stdout=sp.PIPE)
i=0;words=[];uncovered=[];counts=collections.Counter();batches=[]
while True:
 b=p.stdout.read(640*360)
 if not b:break
 im=np.frombuffer(b,np.uint8).reshape(360,640)
 if i<n and pts[i]:
  x,y=pts[i]
  area=im[(y+3)//3:(y+21)//3,(x+2)//3:(x+120)//3]
  if area.mean()>85:
   if not words or i-words[-1]>1:
    batches.append([i,1,x,y])
   else:batches[-1][1]+=1
   words.append(i)
   if speed[i] and x+120>=1084 and x<=1344 and y+21>=69 and y<=143:counts['上层倍速标记']+=1
   elif 1416<x+120 and y<202:counts['协作面板']+=1
   else:uncovered.append(i)
 i+=1
assert p.wait()==0 and i==n+600
js('亮度复查.json',{'亮区总帧':len(words),'上层图形':dict(counts),'其余帧':uncovered,'连续区间':batches})
print(i,len(words),len(batches),counts,uncovered[:35])