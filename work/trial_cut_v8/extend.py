from plan import *
from second import *
def prepare(tools,ideas,logs,routes):
 # Only verified dispatches enter the diagram. Human-readable lines summarize the order.
 labels={int(row.split(' ',1)[0]):row.split(' ',1)[1].split('|') for row in Path('主控字幕.tsv').read_text(encoding='utf8').splitlines() if row}
 assert sorted(labels)==list(range(9,100))
 for idx,(t,s,txt,cmd) in enumerate(decs):
  if idx<9:continue
  h,a,b=labels[idx]
  ideas.append((s,h,a,b,gold))
  chosen=[]
  for x in cmd:
   if len('  '.join(chosen+[x]))>28:break
   chosen.append(x)
  arg='  '.join(chosen) or cmd[0][:25]+'…'
  tools.append((s,'指令节选' if len(chosen)<len(cmd) else '执行指令','exec',arg,h,cyan))
  routes.append((s,'主控  →  执行器    下达指令'))
 for row in ops:
  s,who,desc,content,c,_=row
  if s<182:continue
  logs.append((s,who,content,c))
  if desc=='更新程序' and who=='主控':
   tools.append((s,'程序修订','apply_patch','second_trial.py',content,gold))
   routes.append((s,'主控  →  工具    修改程序'))
  if desc=='暂停核验':
   tools.append((s,'操作复核','error',content,'暂停关联动作，重新读取画面',E))
   routes.append((s,'执行器  →  主控    暂停复核'))
  if desc=='成交' or who=='成交':
   routes.append((s,'执行器  →  主控    购买回执'))
 for s,u,v,k in comm:
  if s<182:continue
  routes.append((s,u+'  →  '+v+'    '+('回传结果' if v=='主控' else '分配任务' if k=='followup_task' else '发送消息')))
  if u=='主控':
   tools.append((s,'分派任务' if k=='followup_task' else '跟进任务',k,{'视觉':'fast_hud','复盘':'human_play','阵容':'game_master'}[v],v+'助手',gold))
 for when,name,role,msg,color in [(605.58,'策略','并行计算','买第1 斯维因，组成对子',green),(609.08,'复盘','记录','11 关开战，11 次战后观测',violet),(611.36,'读屏','回读','拾取后有 11 金',cyan),(643.374,'主控','复核','重新指定鼓的落点',gold),(644.823,'复核','确认','蓝色增益圈已移向右侧',green),(1347.02,'战况','判断','损失一次机会，剩两次',E),(1972.8,'结算','结算','第一名   /   32 分 29 秒',gold)]:
  logs.append((when,name,msg,color))
 for r in rounds[4:]:
  s=sec(r['备战起点'])
  logs.append((s,'读屏',r['关卡']+'  /  进入备战',cyan))
  if r['关卡'] in ('1-5','2-5','3-5'):
   tools.append((s,'读取强化选项','observation','三选一','核对强化说明与本局阵容',blue))
  elif r['关卡']=='2-2':
   tools.append((605.58,'移动中计算','advice','buy:1','首格斯维因，买入可凑对子',green))
  else:
   obs=next((x['s'] for x in act if x['kind']=='observation' and x['t']>=s-.06 and x['t']<s+1.4 and x.get('s',{}).get('gold')!=None and x.get('s',{}).get('level')!=None),None)
   if obs:tools.append((s,'新回合读屏','observation',r['关卡'],f"{obs['level']} 级   ·   {obs['gold']} 金币",blue))
  routes.append((s,'读屏  →  主控    新回合'))
 for x in act:
  s=x['t']
  if s<182 or s>1954:continue
  if x['kind']=='bought':
   tools.append((s,'成交回执','buy:'+str(x['j']),x['name'],f"第 {x['j']} 格买入成功",green))
  if x['kind']=='result' and x.get('op','').startswith('level:'):
   tools.append((s,'升级回执','result',x['op'],'核对等级与剩余金币',green))
 tools.extend([(643.374,'再次指定落点','pick','1298, 718, .36','把鼓放到两名法师之间',cyan),(1955,'结束战斗','observation','3-10','核实最终结算画面',green),(1964.5,'结算确认','result','565,400','五星通关   ·   十人全部二星',gold)])
 ideas.extend([
 (184,'第一轮强化','在三个强化中，','先比较前排和输出需求。',blue),
 (341.64,'战利品','绕开棋子，拾取蓝球。','移动时同步查看新商店。',cyan),
 (498.6,'第二阶段','场上还缺一个位置。','先收金币，再判断能否升七。',blue),
 (602.64,'识别商店','商店第 1 格是斯维因，','场上已经有了一张。',cyan),
 (605.58,'边走边算','斯维因售价 3 金，','再买一张可以组成对子。',green),
 (639.39,'暂停复核','选中了鼓，','还得核实是否移到右边。',E),
 (644.823,'确认落位','蓝色增益圈已移到右侧，','两名输出都在范围内。',green),
 (775.1,'第二轮强化','寻找能让更多弈子','获得法师加成的选择。',blue),
 (1018,'新解锁弈子','先看新商店，','再决定前排要不要换人。',cyan),
 (1210.3,'进入最后十关','第二阶段首领已过，','接下来争取升到九级。',blue),
 (1347.1,'战后复盘','这一战损失一次机会，','现在还剩两次。',E),
 (1525,'最后一次强化','比较三个强化选项，','优先考虑全队的法术伤害。',cyan),
 (1954.7,'最终首领','最后一战结束，','等待试炼结算。',green),
 (1963,'五星通关','30 关全部通过。','最终得分 565,400。',gold),
 (1972.8,'单人试炼结算','第一名  ·  五星','游戏用时 32 分 29 秒。',green)])
 # Give short-lived instructions time to be read. Keep secondary evidence in the scrollback.
 def schedule(rows,minimum,mode):
  seq=[]
  for row in sorted(rows,key=lambda v:v[0]):
   s=float(row[0]);start=T(s)
   if mode==0 and s in [30.158,86.3,104.31,120.36]:continue
   if mode==1 and s in [24.714,67.32,104.31,126.5]:continue
   if mode==0 and 787<s<789:
    row=(s,'法师之环','纹章交给辛德拉，','加上卡尔萨斯开六法。',gold)
   if mode==0 and 789<s<790:continue
   if mode==1:
    while seq and start<seq[-1][0]+minimum:
     if row[1] in ('新回合读屏','成交回执','升级回执') or start-seq[-1][0]<.25 and seq[-1][1][1] in ('分派任务','跟进任务'):break
     if seq[-1][1][1] in ('新回合读屏','成交回执','升级回执'):
      seq.pop();continue
     break
   a=max(start,seq[-1][0]+minimum) if seq else start
   if a-start>1.35 and mode==1:continue
   seq.append((a,row))
  return seq
 tt=schedule(tools,2.5,1);ii=schedule(ideas,2.85,0)
 logs.sort(key=lambda r:r[0]);routes.sort(key=lambda r:r[0])
 return tt,ii
