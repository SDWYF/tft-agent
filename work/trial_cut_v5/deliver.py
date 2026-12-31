from plan import *
from opener import plate
from PIL import Image
import hashlib
preview=D/'无旁白版·前30秒预览.mp4'
coverfile=D/'无旁白版·横版封面.jpg'
description=D/'无旁白版·发布文案和章节.txt'
sp.run(['ffmpeg','-v','error','-y','-i',str(movie),'-t','30','-vf','scale=1280:720:flags=lanczos','-c:v','h264_nvenc','-preset','p4','-b:v','5M','-cq','21','-c:a','copy','-movflags','+faststart',str(preview)],check=True)
Image.fromarray(plate()).save(coverfile,quality=97,subsampling=0)
description.write_text('''标题
四个智能体一盘云顶，买第一张牌就报错，最后五星通关了

简介
开局买完第一张瑟提，日志程序报错。主控核对余额和商店空位，修正代码，接着买了第二张。

这是一局《云顶之弈》单人模式「发条鸟的试炼」实录。阵容、视觉、复盘三个助手分别处理任务，主控汇总后通过同一套键鼠执行。本局没有追加人工指挥，也没有通过 SkyDive 下达人工操作指令。游戏内用时 32 分 29 秒，30 关全部通过，五星 565,400 分。

右上角的通信流线根据当时的发送记录制作，任务栏按原片时间显示。图中文字包含当时记录的原文节选和后期摘要。右下“局外专项回放”展示项目其他任务，不计入本局四个智能体。操作聚焦、轨迹和放大窗为后期示意。左上沿用装备说明修正后的解说板。战斗 8 倍速，部分等待加速，保留关键操作与失误。无新增旁白。

章节
00:00 四个智能体，一盘云顶
00:15 第一张已买入，程序报错
01:19 从便携锻炉开始选装备
03:19 一边捡金币一边买牌
03:53 第二阶段
04:53 四个智能体接力，首格买下斯维因
05:15 邦戈鼓选中了，放好了吗
06:16 法师纹章给辛德拉
08:40 新解锁的扎克登场
09:21 重新分配主坦装备
10:09 最后十关
11:23 失去一次机会，调整前排
13:12 珠光莲花
15:24 差一金币升十
16:23 最后一张卡尔萨斯
16:56 最终首领
17:09 五星通关
17:24 片尾复盘，选中与落位之间

#云顶之弈 #多智能体协作 #发条鸟的试炼 #AI玩游戏 #游戏实录
'''.replace('邦戈鼓选中了，放好了吗','邦戈鼓第一次移位未完成'),encoding='utf-8')
def checksum(f):
 h=hashlib.sha256()
 with f.open('rb')as z:
  while b:=z.read(4*1024*1024):h.update(b)
 return h.hexdigest()+'  '+f.name
Path('交付校验.sha256').write_text('\n'.join(map(checksum,[movie,preview,coverfile,description]))+'\n',encoding='utf-8')
print(movie,preview,coverfile,description)
