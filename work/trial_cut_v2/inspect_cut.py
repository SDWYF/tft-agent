from timeline import *
import cv2,concurrent.futures
# Check both forms of the right-hand display and all decisions without using a second encode.
ts=read('通信时码.json')
events=[sec(x[1]) for x in ts]
samples=[a+min(.38,((events+[957.8])[i+1]-a)/2) for i,a in enumerate(events)]
def thumb(t):
 z=sp.check_output(['ffmpeg','-v','error','-threads','2','-ss',str(t),'-i',str(out),'-frames:v','1','-vf','crop=486:188:1416:14,scale=326:126:flags=lanczos','-an','-c:v','mjpeg','-q:v','2','-f','image2pipe','-'])
 return cv2.imdecode(np.frombuffer(z,np.uint8),1)
with concurrent.futures.ThreadPoolExecutor(3) as pool:ims=list(pool.map(thumb,samples))
assert len(ims)==55
for i in range(0,55,20):
 a=ims[i:i+20]
 a.extend([np.zeros_like(ims[0])]*((-len(a))%4))
 cv2.imwrite('review%d.jpg'%i,np.vstack([np.hstack(a[j:j+4]) for j in range(0,len(a),4)]))
