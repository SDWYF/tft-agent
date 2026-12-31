from overlay import *
def ending():
 def tx(t,x,y,s,sz=38,c=W,until=20,align=5):
  text(end+t,end+until,x,y,s,sz,c,11,'',align,215)
 def tile(t,x,y,w,h,c,alpha=0,z=8):
  rect(end+t,finish,x,y,w,h,c,z,alpha,170,14)
 def route(t,x,y,X,Y,dur=.68,c=M):
  a=end+t
  rect(a,finish,min(x,X)-2,min(y,Y)-2,abs(X-x)+4,abs(Y-y)+4,c,8,112,180)
  add(a,a+dur,10,rf'{{\an5\move({x},{y},{X},{Y})\c&H{color(c)}&\fs29\fad(80,80)}}●')
 rect(end,finish,0,0,1920,1080,'061323',7,10,0)
 for x in range(80,1900,80):
  for y in (80,880):rect(end,finish,x,y,3,3,L,8,160)
 tx(.1,125,141,'云顶之弈     /     发条鸟的试炼',32,M,20,4)
 tx(.15,120,226,'四个智能体，怎么配合？',69,W,20,4)
 tx(.4,1780,218,'30 关    ·    32 分 29 秒    ·    565,400 分',38,G,20,6)
 rect(end+.3,finish,122,291,1664,2,'365369',8,0,150)
 for i,(t,s,d) in enumerate([(2.8,'阵容策略','选人、羁绊和站位'),(4.56,'画面识别','棋盘、法球和金币'),(6.54,'操作分析','查回执，找耗时')]):
  y=405+i*165
  tile(t,126,y-62,448,124,'102F43')
  tx(t,183,y,'0'+str(i+1),37,M)
  tx(t,246,y-21,s,40,W,20,4);tx(t,246,y+26,d,30,L,20,4)
  route(t+.3,574,y,680,y)
  if i!=1:route(t+.7,680,y,680,570)
 route(2.3,680,570,818,570)
 tile(.4,818,454,324,230,'1A514F')
 rect(end+.45,finish,853,482,66,5,M,10,0,150)
 tx(.48,980,546,'主控智能体',52);tx(.58,980,623,'综合判断，分批下令',31,M)
 route(10.85,1142,570,1332,570)
 tile(11.1,1332,480,448,180,'173048')
 tx(11.2,1556,541,'本地脚本',46);tx(11.35,1556,609,'操作鼠标和键盘',32,B)
 route(13.64,1556,480,1556,367,.4,G);route(14.04,1556,367,980,367,1.0,G);route(15.04,980,367,980,454,.4,G)
 tx(14.1,1268,332,'回读画面，核对结果',32,G)
 tx(15.16,959,829,'单人试炼实录    /    一个执行端统一操作',31,L)
 rect(finish-.45,finish,0,0,1920,1080,'010814',20,0,0)
 lines[-1]=lines[-1].replace(r'\fad(0,0)',r'\fad(420,0)')
def build():
 mask();decor();ending()
 save('图层.ass','\n'.join(lines)+'\n')
if __name__=='__main__':
 build()
 trial='--test' in sys.argv
 fname='试片.mp4' if trial else str(out)
 graph=select(30*56 if trial else 59360)+(',tpad=stop_mode=clone:stop_duration=20' if not trial else '')+',ass=图层.ass'
 args=['ffmpeg','-v','error','-y','-threads','6','-filter_threads','4','-i',str(src),'-i','mix.wav','-map','0:v:0','-map','1:a:0','-vf',graph,'-c:v','h264_nvenc','-preset','p4','-rc','vbr','-cq','18','-b:v','12M','-maxrate','24M','-bufsize','30M','-g','60','-bf','3','-pix_fmt','yuv420p','-r','30','-c:a','aac','-b:a','224k','-ar','48000','-shortest','-movflags','+faststart','-progress','编码进度.log',fname]
 print(fname,flush=True);sp.run(args,check=True)
