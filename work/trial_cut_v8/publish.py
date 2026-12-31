from assemble import *
import hashlib
chapter=D/'主控实录版·发布简介与章节.txt'
preview=D/'主控实录版·开头90秒预览.mp4'
def write_description():
 items=[(13.5,'四个智能体，一盘云顶'),(30.158,'买牌已生效，日志却报错'),(37.155,'主控修正程序，继续购买'),(67.32,'第三张瑟提到店'),(97.847,'视觉助手接收任务'),(184,'第一次强化，选择便携锻炉'),(424,'走位途中买下辛德拉'),(498.6,'第二阶段，核对金币和掉落'),(602.64,'四个智能体接力，补斯维因对子'),(638.79,'移鼓后复核落点'),(775.1,'法师之环和六法师'),(1036,'扎克解锁，接任主坦'),(1111,'重新核对装备栏'),(1210.3,'进入最后十关'),(1347.1,'损失一次机会，调整前排'),(1525,'最后的强化选择'),(1775,'差一金升十，卖出备战席替补'),(1865,'全场十人升到二星'),(1931,'最终首领'),(1963,'五星通关'),(1978.67,'当前协作架构与下期预告')]
 text="""推荐标题
基于 Codex 多智能体协同的云顶之弈全自动对局系统

简介
第一张瑟提买下去了，日志程序却报了错。主控重新检查金币和商店空位，修正代码，只补买第二张。后面还遇到了漏捡法球、拆装后栏位变化、升十级差一金……

《云顶之弈》单人试炼「发条鸟的试炼」30 关实录，游戏计时 32 分 29 秒，五星 565,400 分。主控负责决策与执行，阵容、视觉和复盘助手分头处理任务。本局无人工指挥，未通过 SkyDive 下达对局指令。

左下是决策依据，中下是主控调用与返回结果，右侧展示分工、通信和最近五条任务。右侧时码指向原片。通信方向和时间来自当局记录，文字包括指令节选与编辑摘要，聚焦框和流线由后期制作。左上实时面板沿用赛后校正过装备说明的版本。战斗 6 倍速，备战等待主要 1.5 倍速，保留关键操作原速，无额外人声配音。

片尾展示的是项目现在的模块分工，部分模块共用计算线程。下一期，真人匹配实测。

章节
"""
 for i,(s,title) in enumerate(items):
  t=0 if i==0 else T(s)+1.8
  text+=f'{clock(t)} {title}\n'
 write(chapter,text+'\n#云顶之弈 #多智能体协作 #发条鸟的试炼 #AI玩游戏 #游戏实录\n')
 return items
def preview_export():
 sp.run(['ffmpeg','-v','error','-y','-i',str(movie),'-t','90','-vf','scale=1280:720:flags=lanczos','-c:v','h264_nvenc','-preset','p4','-b:v','5M','-cq','21','-c:a','aac','-b:a','160k','-metadata','title=基于 Codex 多智能体协同的云顶之弈全自动对局系统','-movflags','+faststart',str(preview)],check=True)
 assert int(probe(preview)['streams'][0]['nb_frames'])==2700
def verify_text():
 check={}
 for k,ls in [('决策',demo.ii),('工具',demo.tt)]:
  dt=[round(b[0]-a[0],3) for a,b in zip(ls,ls[1:]+[(n/30,)])]
  check[k]={'共':len(dt),'最短显示秒':min(dt),'中位显示秒':float(np.median(dt))}
 check['右侧显示记录数']=5
 check['通信次数']=len(events)
 check['删去统计']=not any(k in Path('demo.py').read_text(encoding='utf8') for k in ['本局执行统计','非空操作批次','任务与消息'])
 check['映射首末帧']=[int(frames[0]),int(frames[-1])]
 check['试片正片结束点']=T(182.2)+1.8
 assert len(events)==55 and check['删去统计']
 assert min(np.diff(frames))>=1 and max(np.diff(frames))<=6
 dump('节奏核验.json',check)
 with open('逐关成片时码.csv','w',encoding='utf8',newline='')as f:
  w=csv.writer(f);w.writerow(['关卡','成片备战','成片开战','成片战后','原片备战','原片开战'])
  for r in rounds:
   w.writerow([r['关卡']]+[mark(1.8+T(sec(r[k])))for k in ['备战起点','开战','战后观测']]+[r['备战起点'],r['开战']])
 print(check,flush=True)
def sha():
 lines=[]
 for f in [movie,chapter,preview,D/'主控实录版·横版封面.jpg']:
  h=hashlib.sha256()
  with f.open('rb')as z:
   for a in iter(lambda:z.read(2**22),b''):h.update(a)
  lines.append(h.hexdigest()+'  '+f.name)
 write('交付校验.sha256','\n'.join(lines)+'\n')
if __name__=='__main__':
 verify_text();write_description()
 if '--doc' not in sys.argv:
  preview_export();sha()
