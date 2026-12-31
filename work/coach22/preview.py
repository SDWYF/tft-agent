from orders.panel_layout import *
from pathlib import Path
out=Image.new("RGB",(1270,642),"#111e2c")
for i,title in enumerate(("A    执行优先","B    阵容优先","C    进度优先","D    消息优先")):
 p=Card()
 p.box(16,13,88,46,"#16433f",8)
 p.text(32,29,"4-2",21,CYAN,True)
 p.text(103,29,"准备期     8 级     42 金     68 血     第 3 名",18,INK,True)
 p.line(18,56,587,56)
 p.text(481,29,"预排  3 步",17,CYAN,True)
 if i==0:
  p.circle(27,83,6,CYAN)
  p.text(45,83,"装备助手    正在给凯尔合成鬼索",22,CYAN,True)
  p.text(22,115,"等待反曲弓穿戴回执，再给无用大棒",17,MUTED)
  for y,k,v,c in [(150,"阵容","迅击鼓手凯尔   ·   留凯尔、约里克、洛克",GOLD),(182,"装备","凯尔  鬼索、珠光护手     约里克  石像鬼",LILAC)]:
   p.text(22,y,k,17,c,True);p.text(83,y,v,17)
 if i==1:
  p.text(22,85,"迅击鼓手凯尔",23,GOLD,True);p.text(245,85,"8 级稳血，留凯尔和约里克",18)
  p.text(22,119,"主 C    凯尔     鬼索、珠光护手",17,LILAC,True)
  p.text(22,149,"主坦    约里克   石像鬼、狂徒铠甲",17,BLUE,True)
  p.text(22,181,"装备助手   /   正在合成鬼索，等待反曲弓回执",17,CYAN,True)
 if i==2:
  for j,k in enumerate(["观察","规划","执行","核对"]):
   x=32+j*143
   if j<3:p.line(x,82,x+133,82,SUB)
   p.box(x-8,65,x+82,99,"#195548" if j==2 else "#102638",8)
   p.text(x+16,82,k,17,CYAN if j==2 else MUTED,True)
  p.text(22,121,"装备助手    凯尔合成鬼索，等待反曲弓回执",19,CYAN,True)
  p.text(22,154,"迅击鼓手凯尔    ·    留凯尔、约里克、洛克",18,GOLD)
  p.text(22,182,"主 C 缺珠光护手    /    主坦缺石像鬼",17,LILAC)
 if i==3:
  p.text(22,83,"装备助手    正在给凯尔合成鬼索",21,CYAN,True)
  p.text(22,115,"迅击鼓手凯尔   ·   留凯尔、约里克、洛克",17,GOLD)
  p.box(18,135,586,199,"#172f45",8)
  p.text(32,152,"你      肉装优先给约里克",16,BLUE,True)
  p.text(32,181,"主控   先合输出装，再补前排",17)
 p.line(18,206,586,206)
 p.text(22,223,"Ctrl + Alt + M    提醒主控",15,BLUE,True)
 p.text(299,223,"已送达   ·   肉装优先给约里克",15,MUTED)
 x,y=18+i%2*626,10+i//2*315
 out.paste(p.image(),(x,y+45))
 ImageDraw.Draw(out).text((x+6,y+4),title,font=ImageFont.truetype(__import__('os').getenv('WINDIR','.')+"/Fonts/msyhbd.ttc",21),fill=INK)
out.save(Path("outputs/单看板/布局对照.png"))
