from motion import *
def grab(t):
 v=cv2.VideoCapture(str(src));v.set(1,round(t*30));im=v.read()[1];v.release()
 return im
shots=[grab(s)[866:1076,874:1502].copy() for s in [29.6,30.85,41.09]]
subs=[(a-n/30,b-n/30,s)for a,b,s in read('sub.json') if a>=n/30]
def pic(im,k,x,y,w):
 h=round(w*210/628)
 box(im,x-5,y-5,w+10,h+10,'245067')
 im[y:y+h,x:x+w]=cv2.resize(shots[k],(w,h),interpolation=cv2.INTER_LANCZOS4)
def highlight(im,x,y,w,h,c):
 for u,v,a,b in [(x,y,1,1),(x+w,y,-1,1),(x,y+h,1,-1),(x+w,y+h,-1,-1)]:
  for p in [(u+29*a,v),(u,v+29*b)]:
   line(im,(u,v),p,ink,9);line(im,(u,v),p,c,5)
def outro(t):
 im=base.copy();star(t,im)
 label(im,112,111,'原理回放     /     1-1    第一笔交易',34,sea)
 label(im,1805,111,'CASE     01  /  30',26,sub,'m',1)
 line(im,(115,161),(1805,161),'34606E',2)
 line(im,(115,161),(round(115+1690*t/20),161),sea,4)
 if t<10.4:
  label(im,110,251,'程序报错，第一张牌买到了吗？' if t<6.1 else '两条证据，确认已经成交。',69)
  label(im,118,371,'01    点击前     /     00:29.6',32,ice)
  pic(im,0,120,426,748)
  if t<4.55:
   box(im,1004,421,792,263,'0A2030')
   label(im,1052,481,'00:30.2     /     日志写入失败',32,coral)
   label(im,1052,551,'write_event( )',43,white,'m')
   label(im,1052,629,'同一个参数 name 被传入了两次',35,sub)
   highlight(im,362,492,230,178,gold)
   label(im,120,777,'原计划     买第 4 格，再买第 5 格',38,gold)
  else:
   label(im,1014,371,'02    报错后     /     00:30.9',32,sea)
   pic(im,1,1015,426,748)
   highlight(im,137,430,136,53,gold);highlight(im,1031,430,137,53,sea)
   label(im,118,778,'余额   3  →  2',45,gold)
   if t>5.88:
    highlight(im,362,492,230,178,gold);highlight(im,1257,492,230,178,sea)
    label(im,1014,778,'第 4 格    瑟提  →  空位',43,sea)
   if t>7.6:label(im,960,869,'日志失败   ≠   购买失败',38,coral,'b',.5)
  signal(im,[(897,548),(953,548),(984,548)],t*.94,sea)
 else:
  label(im,110,250,'三路协作，只有一个执行入口。' if t<15.11 else '恢复时，只执行剩下的一步。',65)
  if t<15.11:
   for i,(s,d) in enumerate([('阵容策略','查羁绊，决定谁上场'),('视觉识别','找棋子、金币和法球'),('操作复盘','查动作记录和耗时')]):
    y=431+i*152
    box(im,118,y-59,554,118,'133044')
    label(im,153,y,'0'+str(i+1),37,ice,'e')
    label(im,237,y-17,s,36,white if t<10.78+i*.91 else sea)
    label(im,237,y+28,d,28,sub,'r')
    signal(im,[(673,y),(754,y),(872,584)],t*.96+i*.29,sea)
   box(im,872,482,306,205,'174246',24)
   label(im,1025,548,'主控',52,sea,'b',.5)
   label(im,1025,624,'核对结果再下令',29,white,'b',.5)
   signal(im,[(1178,584),(1280,584),(1404,584)],t*1.45,gold)
   box(im,1404,499,382,170,'2D2B29',22)
   label(im,1595,553,'本地执行器',42,gold,'b',.5)
   label(im,1595,617,'鼠标和键盘',31,white,'b',.5)
   label(im,118,864,'本局共记录 55 次任务与消息发送',31,sub)
  else:
   label(im,118,374,'代码修正    /    00:37.2',32,ice)
   box(im,118,423,726,253,'0F2739')
   label(im,156,482,'-   write_event(name, …)',39,coral,'m')
   label(im,156,561,'+   write_event(event_type, …)',37,sea,'m')
   label(im,156,624,'给日志事件单独命名，避开弈子名称',31,sub,'r')
   label(im,1001,374,'恢复指令    /    00:40.3',32,sea)
   pic(im,1 if t<18.04 else 2,1001,426,756)
   highlight(im,1492,490,240,182,sea)
   label(im,118,787,'第 4 格    已成交，跳过',41,sub)
   label(im,1002,787,'第 5 格    买入瑟提' if t<18.04 else '第 5 格    成交，余 1 金',41,sea)
   if t>=18.6:label(im,960,874,'30 关全通    /    五星    /    565,400 分',40,gold,'b',.5)
 for a,b,s in subs:
  if a<=t<b:label(im,960,962,s,48,white,'b',.5)
 if t>19.58:im=cv2.convertScaleAbs(im,alpha=sat((20-t)/.42))
 return im
def encode(label_,f,length):
 proc=sp.Popen(['ffmpeg','-loglevel','error','-y','-f','rawvideo','-s','1920x1080','-pix_fmt','bgr24','-r','30','-i','-','-vf','scale=out_color_matrix=bt709,format=yuv420p','-c:v','h264_nvenc','-preset','p4','-cq','14','-b:v','14M',label_+'.mp4'],stdin=sp.PIPE)
 for i in range(length):proc.stdin.write(f(i/30).tobytes())
 proc.stdin.close();assert proc.wait()==0
if __name__=='__main__':
 cv2.imwrite('outro.jpg',np.vstack([np.hstack([cv2.resize(outro(t),(660,372),interpolation=3)for t in tt])for tt in [[2,7],[13,18.45]]]))
 if '--render' in sys.argv:encode('intro',intro,108);encode('outro',outro,600)
