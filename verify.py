"""本机复核，仅加载本项目的采集校验器，不执行 snapshots 里的第三方代码。"""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from datetime import datetime
from unicodedata import normalize
from urllib.parse import unquote
import tft
from data.samples.check_season import select_samples
from make_reference import render

ROOT=tft.ROOT
OUT=ROOT/'outputs'
runs=[]
def check(value,label):
    if not value: raise ValueError(label)
def size(k,n):
    check(len(k)==n,(len(k),n))
def passed(label):
    runs.append(label)
    print('通过',label)
def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    for script,params in [('research/projects/snapshots.py',[]),('data/season/build.py',['--check']),
                          ('data/meta/collect.py',[]),('data/meta/roles.py',[]),('data/meta/verify_join.py',[])]:
        result=subprocess.run([sys.executable,'-B','-X','utf8',script,*params],cwd=ROOT,capture_output=True,encoding='utf-8')
        check(result.returncode==0,(script,result.stderr,result.stdout))
        passed(script+' '+' '.join(params))
    t=tft.tab()
    size(t['schedule'],53)
    check([r for r,e in t['schedule'].items() if e=='Augment']==['2-1','3-2','4-2'],'强化时点')
    size(tft.changes(),115)
    check({e['subject'] for e in tft.changes() if e['warning']}=={'心之钢','冲进舞池','非主流之冕','凯尔','奈德丽'},'补丁警告')
    check(sum(r['patch']=='19.2b' for r in tft.changes())==2,'热补')
    sources=tft.read('rules/snapshot/sources.json')
    for obj in tft.guide()['topics']+[tft.guide()['economy']]:
        check(set(obj['sources'])<=sources.keys(),'规则来源')
    passed('53个回合、强化时点、115条补丁变更、5条实效警告及规则出处')
    champions=tft.season('champions')
    for cost,row in t['pool'].items():
        matches=[x for x in champions if x['cost']==int(cost)]
        size(matches,row['units'])
        check(sum(x['unlock'] is not None for x in matches)==row['unlock'],cost+'费解锁数')
        check((row['units']-row['unlock'])*row['copies']==row['base'] and row['copies']*row['units']==row['all'],'库存')
    check(all(sum(v)==100 and len(v)==5 for v in t['shop_pct'].values()),'商店')
    check(len(t['augment_patterns_pct'])==18 and abs(sum(t['augment_patterns_pct'].values())-100)<0.01,'强化')
    enc={v['name'] for v in tft.season('encounters')}
    check(enc=={v['name'] for v in t['encounters']}==set(tft.guide()['encounter_effects']),'奇遇映射')
    check(abs(sum(e['chance_given_encounter_pct'] for e in t['encounters'])-100)<0.1,'奇遇概率')
    passed('商店费率、6档库存及解锁数、18种强化组合、25项奇遇跨表一致')
    q=tft.query
    for name in tft.TYPES:
        for row in tft.season(name):
            r=q(['find',row['id'],'--kind',name])
            check(r['total']==1 and r['results'][0]['id']==row['id'],(name,row['id']))
    check(q(['find','阿卡丽'])['total']==2,'阿卡丽')
    check(q(['find','盲盒','--kind','augments'])['total']==3 and q(['find','盲盒 II','--kind','augments'])['total']==2,'盲盒重名')
    check(q(['find','亚索'])['results'][0]['unlock']['status']=='conflict','亚索状态')
    check(q(['find','洛','--kind','champions'])['results'][0]['unlock']['status']=='conflict','洛状态')
    check(q(['find','阿利斯塔'])['results'][0]['stats']['armor']==65,'65甲')
    for name,digits in [('安妮','300/350/475'),('贾克斯','190/285/450')]:
        check(digits in q(['find',name,'--kind','champions'])['results'][0]['skill'],name)
    check('每3场' in q(['find','超级巨星','--kind','encounters'])['results'][0]['effect'],'奇遇热更')
    passed('702条赛季记录按ID逐一查回，重名、冲突和重要补丁校正')
    for item in tft.season('items'):
        if len(item['components'])==2:
            check(q(['recipe',*item['components'][::-1]])['id']==item['id'],'无序配方')
    check(q(['stage','3-2'])['event']=='Augment' and q(['stage','3-4'])['base_damage_if_normal_pvp'] is None,'回合')
    check(q(['patch','安妮'])['results'][-1]['patch']=='19.2b','补丁查询')
    check(q(['rule','卡池'])['total']>0,'卡池规则')
    b=q(['budget','7','28','43','--floor','40'])
    check((b['after_gold'],b['interest_lost'],b['rolls'])==(11,3,1),'经济')
    x=tft.budget(7,2,10,50)
    check(x['buy_now_cost']==60 and x['after_gold'] is None and x['rolls'] is None,'预算不足')
    passed('散件合成逆序查询、回合查询、金币与经验边界')
    check(tft.rank('avg',1)['results'][0]['name']=='主宰 艾希','均名')
    check(tft.rank('first',1)['results'][0]['name']=='护卫 贾克斯','登顶')
    check(tft.rank('top4',1)['results'][0]['name']=='主宰 艾希','前四')
    for cmd,name in [('comp','非主流 奇亚娜'),('role','奇亚娜'),('board','爵士金克丝'),('reuse','主宰 薇恩')]:
        check(q([cmd,name])['total']>0,cmd)
    pool=tft.read('meta/comps.json')['comps']
    for comp in (c for c in pool if c['source']=='tftez'):
        result=tft.pivot(comp['units'],[],68)['results']
        check(any(v['id']==comp['id'] and v['overlap']==1 and not v['missing'] for v in result),comp['name'])
    origins=['纳尔','奥拉夫','派克','崔斯特','薇恩','约里克','扎克']
    result=tft.pivot(origins,['无尽之刃'],2)['results']
    check({v['name'] for v in result}=={'花式射手 薇恩','主宰 薇恩'},'薇恩')
    check({v['missing_face_cost'] for v in result}=={5,6},'面值')
    check(len(tft.read('meta/reuse.json')['groups'])==68 and sum(len(r['nearest']) for r in tft.read('meta/reuse.json')['groups'])==204,'邻近关系')
    passed('同源排名、角色及站位查询、68套阵容按原名单查回、204条近邻、七人过渡例')
    for cmd in [['pivot','阿卡丽'],['pivot','阿卡丽（K/DA）','阿卡丽（真实伤害）'],['pivot','魔沼蛙'],['pivot','薇恩','薇恩'],['rank','--source','academy','--order','first'],['stage','2-9'],['budget','7','61','30']]:
        try: q(cmd)
        except ValueError: continue
        raise ValueError('应拒绝 '+str(cmd))
    passed('7个反例，覆盖旧牌、歧义、互斥、重复、无样本评级及越界输入')
    labels=tft.read('samples/labels.json')
    index=tft.read('samples/index.json')
    size(labels,8)
    check({x['path'] for x in labels}=={x['path'] for x in index},'样本清单')
    for x in index:
        check(sha(tft.DATA/'samples'/x['path'])==x['sha256'] and (ROOT/x['source_license_path']).is_file(),x['path'])
    selected=select_samples(19)
    size(selected,4)
    size({x['group'] for x in selected},3)
    check(not select_samples(19,'zh_CN','shop',confirmed_cn=True),'不能混入旧季')
    check(all(s['view']=='augment' and 'my_board' not in s['path'] for s in selected),'季别和视图')
    test=tft.read('samples/comparison_s19.json')
    check(set(test['images'].values())=={r['path'] for r in selected if r['language']=='vi_VN' and 'covered' not in r['path']},'只用当季样例')
    check(len({s['group'] for s in selected if s['path'] in test['images'].values()})==2,'近重复图不得重复计数')
    ids={a['id'] for a in tft.season('augments')}
    for sample in selected: check(set(sample.get('augment_ids',[]))<=ids,'国服强化ID')
    check(all(set(vals)<=ids for vals in test['matched_ids'].values()),'当季强化ID')
    tally={model:sum(normalize('NFC',a)==normalize('NFC',b) for k in ['A','B'] for a,b in zip(r[k]['options'],test['reference'][k]['options'])) for model,r in test['observed'].items()}
    check(sorted(tally.values())==[5,6,6],'小样复算')
    passed('8份样图哈希、S18与未知排除、重复帧分组、S19强化标题逐项复算')
    check((OUT/'弈子羁绊与合成.md').read_text(encoding='utf-8')==render(),'人工速查与当前数据不一致')
    docs=[p for p in ROOT.rglob('*') if p.is_file() and 'work' not in p.relative_to(ROOT).parts and p.suffix in ('.py','.json','.md','.txt')]
    for p in docs:
        text=p.read_text(encoding='utf-8')
        check(not text.startswith('\ufeff') and '\ufffd' not in text,p)
        if p.suffix=='.json':json.loads(text)
        if p.suffix=='.md':
            for target in re.findall(r'\]\(([^)]+)\)',text):
                if '://' not in target:
                    check((p.parent/unquote(target.split('#')[0])).exists(),str(p)+' '+target)
    passed('交付文本逐份 UTF-8 无 BOM，JSON 可解析，Markdown 本地链接可达')
    report={'time':datetime.now().astimezone().isoformat(timespec='seconds'),'passed':runs,'current_augment_matches_out_of_six':tally,'scope':'离线文件与查询校验。不验证客户端实效、识别泛化或胜率提升。'}
    OUT.mkdir(exist_ok=True)
    (OUT/'验收记录.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print('全部通过',len(runs))
if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
