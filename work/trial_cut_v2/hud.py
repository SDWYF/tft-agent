from overlay import *
def clock(t):return '%02d:%02d'%(int(t)//60,int(t)%60)
def ops(b):
 tasks=[]
 for x in b:
  s=x.split(':');k=s[0]
  if k=='buy':msg='买第'+s[1]+'格'
  elif k=='level':msg='升到'+s[1]+'级'
  elif k=='choose':msg='选第'+s[1]+'项'
  elif k.startswith('sell'):msg='卖'+s[-1]
  elif k=='hunt':msg='搜'+s[-1].split(',')[0]
  elif '>' in k:msg='上场' if k[0]=='b' else ('下场' if '>b' in k else '换位')
  else:msg={'walk':'走位拾取','loot':'捡掉落','i':'查弈子','equip':'调装备','anvil':'开锻造器','xp':'买经验','tip':'查道具','go':'开战'}.get(k,'核对棋盘')
  if msg not in tasks and len('、'.join(tasks+[msg]))<=12:tasks.append(msg)
 return '、'.join(tasks)
def panel():
 events=read('通信事件.json')
 msgs=read('修改事件.json')
 patches=['修复日志参数重名','复查有无新掉落','识别被挡的法球','扩大上沿识别区','排除解锁卡片干扰','补查走位终点','复用已核实卡名','无掉落时再次读取','处理贴边血条','调整识别边界','修改上沿色块检测','排除金色干扰','战斗中并行预判','合并重复拾取点','开战前预排走位','补查边缘弈子','核对经验与等级']
 assert len(patches)==len(msgs)
 first=3.66;last=to(1954.6)
 # 收发轨与操作轨均使用原片时间
 rect(first,last,1416,14,486,188,'071522',4,7,100,15)
 rect(first,last,1416,14,6,188,M,5,0,100)
 text(first,last,1442,42,'协作回放',31,M,6,'',4,100)
 text(first,last,1879,42,'摘要  /  原片时码',24,L,6,'',6,100)
 rect(first,last,1443,107,430,1,'395266',6)
 topics={'主控':'派发任务 派发任务 派发任务 跟进消息 派发任务 跟进消息','阵容':'开局评估 读取棋盘 阵容核对 强化评估 来牌复核 查阅资料 战况复核 新局面 新商店 棋盘复核 局部读图 阵容复核 来牌复核 强化评估 站位复核 局部读图 局面复核 商店读图 查阅资料 装备复核 站位读图 局部读图 阵容复核 强化复核 选项评估 查阅资料 策略核验 局部读图 战况复核 棋盘读图 终局读图','视觉':'拾取检测 法球定位 遮挡处理 上沿定位 掉落复核 排除误识 路线复核 定位修正 掉落采样 金色干扰 目标去重 拾取复核','复盘':'动作耗时 操作统计 逐关统计 日志核对 面板核对 提示复核'}
 topics={k:iter(v.split())for k,v in topics.items()}
 rows=[]
 for i,(t,who,dest,kind) in enumerate(events):
  a=max(first,to(t));b=to(events[i+1][0]) if i+1<len(events) else last
  c={'主控':G,'视觉':M,'阵容':B,'复盘':'DCADFF'}[who]
  op=next(topics[who])
  rows.append([stamp(t),stamp(a),who,dest,op])
  text(a,b,1590,42,'#%02d'% (i+1),25,L,6,r'\fnConsolas',4)
  text(a,b,1440,80,who+'  →  '+dest,34,c,6,'',4)
  text(a,b,1651,81,op,27,W,6,'',4)
  text(a,b,1880,81,clock(t),31,icecolor(),6,r'\fnConsolas',6)
  flash=min(a+.5,b)
  rect(a,flash,1422,14,476,4,c,7,0,100)
  if b-a<2.2:
   # 相邻收发过快时在下方另留一行
   q=b;f=min(a+3.5,last)
   rect(q,f,1416,202,486,49,'122532',4,5,80,6)
   text(q,f,1440,225,clock(t)+'   '+who+' → '+dest+'   '+op,27,c,6,'',4,70)
 js('通信时码.json',rows)
 flow=[(17.2,'主控','载入试炼棋盘',5)]
 for (t,role,file),desc in zip(msgs,patches):
  flow.append((t,role+'改码',desc,5))
 for x in actions:
  t=x['t'];kind=x['kind']
  if kind=='batch' and x['order']['actions']:flow.append((t,'下令',ops(x['order']['actions']),3))
  if kind=='error':
   w=x['why'].replace('b1未定位','未找到备战席第1格').replace('r4c7未定位','未定位末排第7格');w='写日志时报错' if 'write_event' in w else w
   flow.append((t,'暂停',w[:12],5))
  if kind=='bought':flow.append((t,'成交','第%d格  %s'%(x['j'],x['name']),2))
  if kind=='observation' and x['label'] in ('战前','批次完成','新回合'):
   s=x['s']
   if s.get('level') and s.get('gold')!=None:
    flow.append((t,'战前' if x['label']=='战前' else '读屏',f"{s['level']}级   ·   {s['gold']} 金币",1))
 flow+= [(30.39,'读屏','第4格空了，剩2金',6),(41.06,'成交','第5格  瑟提',6)]
 flow.sort()
 # 只放能读得完的同期操作，不延迟虚构交互
 picked=[]
 for t,s,m,k in flow:
  a=max(first,to(t))
  if a>=last-1:break
  if picked and a-picked[-1][0]<1.86:
   if picked[-1][4]>=k or picked[-1][4]>=5:continue
   picked.pop()
  picked.append((a,t,s,m,k))
 js('同期操作.json',picked)
 for i,(a,t,s,m,k) in enumerate(picked):
  b=picked[i+1][0] if i+1<len(picked) else last
  c=O if s=='暂停' else G if s in ('成交','下令') else M
  text(a,b,1441,131,'操作摘要   /   '+s,25,c,6,'',4)
  text(a,b,1879,131,clock(t),25,L,6,r'\fnConsolas',6)
  text(a,b,1441,169,m,32,W,6,'',4)
 # 合并相邻4倍段，战斗与等待分别标明
 mark=[]
 for a,b,v,i,j in edl:
  if v!=4:continue
  if mark and mark[-1][1]==i:mark[-1][1]=j
  else:mark.append([i,j])
 for i,j in mark:
  a=i/30;b=j/30
  fight=any(max(frame[i],u)<min(frame[j-1],v) for u,v in fights)
  c='FFE575' if fight else '6DF4DE'
  rect(a,b,1084,69,260,74,'051424',8,0,0,12)
  rect(a,b,1195,69,149,74,c,9,0,0,10)
  text(a,b,1140,106,'战斗' if fight else '快进',42,W,10)
  text(a,b,1263,103,'×4',70,'091827',10,r'\fnArial\b1')
  for k in range(2):
   path(a,b,1303+k*15,92,'m 0 0 l 8 0 18 14 8 28 0 28 10 14','062A35',10)
  add(a,b,11,rf'{{\an7\move(1092,138,1330,138)\p1\c&HFFFFFF&}}m 0 0 l 8 0 8 4 0 4')
 js('倍速标记.json',mark)
 ask()
def icecolor():return 'B8D7DF'
def ask():
 prompts=[
 (8,11.5,'商店里藏着一对，你找到了吗？',21.1,23.9,'最右两格，都是瑟提。'),
 (72.7,76.9,'换你来选，补前排还是拿神器？',85.3,88.7,'选了锻炉，下一步挑神器。'),
 (166.3,170,'攒钱，还是花四金升星？',179.8,182.9,'连买两张安妮，直接升星。'),
 (354.7,358.7,'法师纹章，你会给谁？',376,379.6,'给辛德拉，再上卡尔萨斯。'),
 (484.8,490.4,'扎克来了，你会换下谁？',499,502.7,'换下塔里克，保留两条羁绊。'),
 (643.3,648.3,'这波能守住吗？留意右侧的次数。',658.1,661.1,'还剩两次机会，先补前排。'),
 (735.9,740.0,'最后一次强化，你会怎么选？',747.4,750.7,'选珠光莲花，让法师共享暴击。'),
 (858.8,863,'差一金升十，你舍得卖谁？',870.4,874.2,'卖的是替补，场上的法师还在。'),
 (912.8,917.7,'还记得刚才卖掉的是谁吗？',926,929.35,'卡尔萨斯回来了，全员二星。')]
 for z,(a,b,q,u,v,r) in enumerate(prompts):
  for x,y,s,f in [(a,b,q,True),(u,v,r,False)]:
   c=G if f else M
   w=round(44*len(s)+240);left=960-w//2
   rect(x,y,left,663,w,84,D,12,13,135,16)
   rect(x,y,left+9,671,158,68,c,13,0,135,10)
   text(x,y,left+87,705,'你猜' if f else '揭晓',37,D,14,'',5,135)
   text(x,y,left+189,704,s,46,W,14,'',4,130)
   if f:add(x,y,15,rf'{{\an7\move({left+20},742,{left+w-68},742)\p1\c&H{color(c)}&}}m 0 0 l 45 0 45 5 0 5')
 js('互动问题.json',prompts)
