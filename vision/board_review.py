from pathlib import Path
import sys,json, itertools
from collections import Counter
ROOT=Path(__file__).resolve().parent.parent
D=ROOT/'data'/'vision_s19'/'evidence'
sys.path.insert(0,str(ROOT))
from vision.frames import img,load,get,read,DIR,cv2,np
spec={
'p6875':(2,'法师 合奏 海之歌'),
'p5120':(5,'主宰 主宰 K/DA K/DA 天才 安可 非主流 五杀乐队 摇滚恶魔 真实伤害'),
'p9868':(1,'心之钢 舞者'),
'p9137':(4,'主唱 主唱 舞者 舞者 心之钢 古典乐 大触打击乐 编舞师 五杀乐队 合奏'),
'p5264':(5,'编舞师 编舞师 主唱 主唱 古典乐 古典乐 舞者 舞者 心之钢 五杀乐队 合奏 离子火花')}
rows={x['id']:x for x in read(DIR/'frames.json')}
ch={x['name']:x for x in read(ROOT/'data/season/normalized/champions.json')}
def solve(n,ts):
    counts=Counter(ts.split())
    counts.pop('合奏',None)
    pool=[k for k,v in ch.items() if set(v['traits']) <= set(counts)]
    res=[]
    for team in itertools.combinations_with_replacement(pool,n):
        c=Counter(tr for k in set(team) for tr in ch[k]['traits'])
        if counts['K/DA'] and 0<c['K/DA']<=counts['K/DA']<=c['K/DA']*4:
            c['K/DA']=counts['K/DA']
        if c==counts:res.append(team)
    return res
evidence={
'p6875':('佐伊 佐伊','high','E 1115 秒左下仅一名蓝发弈子，商店第二格佐伊。1117 秒第二格售空，场上出现同造型两人，羁绊计数不变。合奏属于动态额外羁绊。',[1115,1117,1120]),
'p5120':('奥拉夫 奥拉夫 古拉加斯 奇亚娜 妮蔻','high','E 1537 秒商店两张奥拉夫，1557 秒两张同模型在备战席。1590 至 1592 秒购入妮蔻，右下新增长尾模型。1597 至 1600 秒升五后又上同款橙发双斧，羁绊未变。1631 秒伤害面板末两头像一致。右侧带环刃的近战对应奇亚娜，末行是真实伤害 1/3。',[1537,1557,1590,1592,1597,1600,1631]),
'p9868':('凯隐','high','B 2134 秒 1/2，羁绊单看也符合永恩。2139 秒新增另一名离子火花弈子，原镰刀弈子仍在。2159 秒同回合右侧弈子面板显示凯隐、心之钢、舞者、650/650。',[2134,2139,2159]),
'p9137':('俄洛伊 瑟提 卡特琳娜 佛耶戈','high','B 2309 至 2311 秒商店第三格佛耶戈购入并替换后排。2363 秒同轮伤害面板可交叉核对佛耶戈、卡特琳娜、瑟提和俄洛伊，另两组羁绊解均需锤石，和头像不符。',[2309,2310,2311,2363]),
'p5264':('伊莉丝 瑟提 卡特琳娜 佛耶戈 烈娜塔·戈拉斯克','high','B 2478 秒与 2550 至 2570 秒阵型调整但羁绊相同。2529 秒战斗中前排变为蜘蛛，伤害面板与伊莉丝、瑟提、卡特琳娜等头像一致。2558 秒悬停编舞师，两名高亮分别为持剑的佛耶戈和带浮游器的烈娜塔。',[2478,2529,2550,2558,2570])}
def export():
    out={'method':'由独立的模型上下文利用本地视频与赛季表复核，未经真人双标。board 为结合画面优选的己方上场名单，重复保留，顺序无关。trait_candidates 为仅凭可见基础羁绊的条件枚举，允许重复，不限费用，K/DA 按不同弈子星级总和，合奏按动态客串另列不约束。假设未遮挡其他基础羁绊，无额外纹章、召唤物或其他加成。高可信推断仍非客户端真值。','frames':{}}
    for k,(n,ts) in spec.items():
        names,confidence,why,t=evidence[k]
        board=names.split()
        choices=solve(n,ts)
        assert any(Counter(c)==Counter(board) for c in choices)
        out['frames'][k]={'part':rows[k]['part'],'time_s':rows[k]['time_s'],'count':n,'traits':dict(Counter(ts.split())),'board':board,'board_ids':[ch[x]['id'] for x in board],'confidence':confidence,'evidence':why,'evidence_times_s':t,'trait_candidates':choices}
    (ROOT/'vision'/'board_evidence.json').write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def crops():
    picks={'E':[(1115,210,255,510,480),(1117,210,255,510,480),(1597,340,100,640,325),(1600,340,100,640,325),(1631,552,55,852,280)],'B':[(2159,552,30,852,255),(2309,315,255,615,480),(2311,315,255,615,480),(2363,552,45,852,270),(2529,552,45,852,270),(2558,10,95,310,320),(2558,220,95,520,320)]}
    pieces=[]
    for p,ps in picks.items():
        for (t,a,f),(_,x,y,r,b) in zip(get(p,[s[0] for s in ps]),ps):
            tile=np.zeros((248,304,3),np.uint8)
            tile[21:246,2:302]=f[y:b,x:r]
            cv2.putText(tile,p+' '+str(t)+'s',(5,15),cv2.FONT_HERSHEY_SIMPLEX,.47,(225,230,240),1,cv2.LINE_AA)
            pieces.append(tile)
    img(D/'evidence.png',np.vstack([np.hstack(pieces[i:i+3]) for i in range(0,len(pieces),3)]))
if __name__=='__main__':
    export()
    if 'crops' in sys.argv:crops()
    for k,s in spec.items():
        print(k,solve(*s),flush=True)
