"""端游 S19 标准模式资料查询。只用本地文件和 Python 标准库。"""
import argparse
import json
from pathlib import Path
import sys
import unicodedata
from collections import Counter
from functools import lru_cache

ROOT=Path(__file__).resolve().parent
DATA=ROOT/'data'
TYPES=('champions','traits','items','augments','encounters')
SOURCE_NOTE={
    'tftez':'19.2b | TFTez | 12月27日页面，站点默认铂金以上近3日 | 阵容样本，非单轮胜率',
    'tactics':'19.2b | Tactics.tools | 钻石以上对照子集，口径见 data/meta/README.md',
    'academy':'19.2b | TFT Academy | 攻略评级，无战绩样本，不能按胜率排名'
}
@lru_cache(None)
def read(name):
    return json.loads((DATA/name).read_text(encoding='utf-8'))

def season(k): return read(f'season/normalized/{k}.json')
def tab(): return read('rules/snapshot/tables.json')
def guide(): return read('rules/knowledge.json')
def norm(s): return ''.join(unicodedata.normalize('NFKC',str(s)).casefold().split())
def match(q,*ss): return any(norm(q) in norm(s) for s in ss if s)
def changes(): return read('rules/snapshot/patch_changes.json')
def matches(key, kind, limit):
    q=norm(key)
    out=[]
    for k in TYPES if kind=='all' else [kind]:
        for entity in season(k):
            names=[entity['name'],entity['id'],entity.get('name_en'),*entity.get('aliases',[])]
            opts=[norm(x) for x in names if x]
            if q in opts: priority=0
            elif any(q in s for s in opts): priority=1
            elif k=='champions' and any(q==norm(s) for s in entity['traits']): priority=2
            else: continue
            e=dict(entity)
            if k=='encounters':
                e.update(next(x for x in tab()['encounters'] if x['name']==e['name']))
                e['effect']=guide()['encounter_effects'][e['name']]
            if k=='traits':
                e['members']=[u['name'] for u in season('champions') if e['id'] in u['trait_ids']]
            flags=[x for x in changes() if x['warning'] and norm(x['subject'])==norm(e['name'])]
            if flags: e['patch_warnings']=flags
            out.append((priority,dict(kind=k,**e)))
    out.sort(key=lambda r:r[0])
    if out and out[0][0]==0: out=[p for p in out if p[0]==0]
    return dict(total=len(out),results=[i for _,i in out[:limit]])

def rank(field,limit,q='',source='tftez',min_n=0):
    rows=[c for c in read('meta/comps.json')['comps'] if c['source']==source and
          match(q,c['id'],c['name'],c['style'],*c['units']) and (c.get('sample_count') or 0)>=min_n]
    choices={'avg':'avg_place','top4':'top4_pct','first':'win_pct','count':'sample_count'}
    if field!='site':
        if source=='academy': raise ValueError('TFT Academy 为攻略，不提供样本排名。')
        f=choices[field]
        rows=sorted((c for c in rows if c[f] is not None),key=lambda c:c[f],reverse=field!='avg')
    keep=['id','name','tier','style','sample_count','avg_place','top4_pct','win_pct','source_order','url']
    return dict(scope=SOURCE_NOTE[source],order=field,total=len(rows),
                results=[{k:r.get(k) for k in keep} for r in rows[:limit]])

def by_name(k,name):
    values=[e for e in season(k) if norm(name) in {norm(a) for a in
            [e['name'],e['id'],e.get('name_en'),*e.get('aliases',[])] if a}]
    if not values: raise ValueError(f'未收录 {name}，请用 find 核实版本、名称和ID。')
    if len(values)>1: raise ValueError(f'{name} 存在歧义，请指定 '+ ' 或 '.join(v['name'] for v in values))
    return values[0]

def combine(left,right):
    ids=sorted(by_name('items',k)['id'] for k in (left,right))
    out=[v for v in season('items') if sorted(v['component_ids'] or [])==ids]
    if len(out)!=1: raise ValueError('请使用两个可合成的基础散件。')
    return out[0]

def pivot(units,equipment,limit):
    have={by_name('champions',n)['id'] for n in units}
    if len(have)!=len(units): raise ValueError('只输入不同单位，当前不推算追星。')
    forms={'DA_AkaliKDA19','DA_Akali_TrueDamage19'}
    if forms<=have: raise ValueError('两个阿卡丽形态互斥。')
    bag=Counter(by_name('items',n)['name'] for n in equipment)
    champs={r['id']:r for r in season('champions')}
    results=[]
    for c in read('meta/comps.json')['comps']:
        if c['source']!='tftez':continue
        need=set(c['unit_ids'])
        common=have&need
        if not common or forms<=(need|have): continue
        rest=[champs[k] for k in c['unit_ids'] if k not in have]
        gear=Counter(i for setup in c['items'].values() for i in setup)
        shared=bag&gear
        results.append(dict(id=c['id'],name=c['name'],style=c['style'],
            keep=[champs[k]['name'] for k in c['unit_ids'] if k in common],
            missing=[x['name'] for x in rest],check_unlock={x['name']:{k:x['unlock'][k] for k in ('min_level','condition','status')} for x in rest if x['unlock']},
            overlap=round(len(common)/len(need|have),5),gear_overlap=list(shared.elements()),
            missing_face_cost=sum(x['cost'] for x in rest),
            required_slots=sum(champs[k]['slots'] for k in need),
            sample_count=c['sample_count'],avg_place=c['avg_place'],top4_pct=c['top4_pct'],win_pct=c['win_pct']))
    results.sort(key=lambda r:(-r['overlap'],-len(r['gear_overlap']),r['missing_face_cost'],r['id']))
    return dict(scope=SOURCE_NOTE['tftez'],method='按共有弈子数/并集数降序，同分优先可复用成装多、缺牌面值低的方案。重名形态按ID区分。缺牌面值只计各一张，未计刷新、卖牌、转装备、追星。尚未核验解锁和装备持有者。仅供候选比较，不代表战力或一定能转。',results=results[:limit])

def budget(level,xp,gold,floor):
    t=tab()
    eco=guide()['economy']
    need=t['xp_to_next'].get(str(level))
    if not need or xp<0 or xp>=need or gold<0 or floor<0: raise ValueError('需输入常规1至9级、当前等级内有效经验、非负金币和保留额度。')
    step=eco['buy_xp_gain']
    cost=(need-xp+step-1)//step*eco['buy_xp_cost']
    interest=lambda g:min(eco['interest_cap'],g//eco['interest_per'])
    after=gold-cost
    return dict(level=level,xp=xp,required_xp=need,shop_slot_pct_1_2_3_4_legendary=t['shop_pct'][str(level)],
                current_interest=interest(gold),buy_now_cost=cost,after_gold=after if after>=0 else None,
                shortfall=max(-after,0),interest_lost=interest(gold)-interest(after) if after>=0 else None,
                floor=floor,rolls=(gold-floor)//eco['reroll_cost'] if gold>=floor else None,
                caveat='升级与刷新为两条备选路径。忽略买牌、战果和自然经验。仅用常规规则，奇遇、免费刷新、强化须单算。')
def lookup(rows,q,fields,limit):
    rows=[r for r in rows if match(q,*(r.get(key) for key in fields))]
    return dict(total=len(rows),results=rows[:limit])

def query(args):
    p=argparse.ArgumentParser(description=__doc__)
    subs=p.add_subparsers(dest='cmd',required=True)
    def add(cmd,helptext):
        a=subs.add_parser(cmd,help=helptext)
        a.add_argument('--limit',type=int,default=5)
        return a
    for cmd,helptext in [('find','中英文名或ID查赛季表'),('patch','国服补丁变化'),('comp','查询阵容及装备'),('board','TFTNotes 站位及样本口径'),('role','查询主C与主坦'),('reuse','比较成型阵容相似度'),('rule','查运营规则'),('stage','查回合与普通败方基础伤害')]:
        a=add(cmd,helptext)
        a.add_argument('query')
        if cmd=='find':a.add_argument('--kind',choices=['all',*TYPES],default='all')
    a=add('rank','按同一来源排名')
    a.add_argument('--order',choices=['site','avg','top4','first','count'],default='site')
    a.add_argument('--source',choices=SOURCE_NOTE,default='tftez')
    a.add_argument('--min-n',type=int,default=0)
    a.add_argument('--contains',default='')
    a=add('recipe','按散件查合成装备')
    a.add_argument('names',nargs=2)
    a=add('pivot','按已有弈子和成装查转阵候选')
    a.add_argument('names',nargs='+')
    a.add_argument('--items',nargs='*',default=[])
    a=add('budget','查常规等级经验和金币差额')
    for k in ['level','xp','gold']: a.add_argument(k,type=int)
    a.add_argument('--floor',type=int,default=50)
    x=p.parse_args(args)
    cmd=x.cmd
    n=x.limit
    if not 1<=n<=500: raise ValueError('--limit 应在 1 至 500 之间。')
    if cmd=='find':return matches(x.query,x.kind,n)
    if cmd=='rank':return rank(x.order,n,x.contains,x.source,x.min_n)
    if cmd=='recipe':return combine(*x.names)
    if cmd=='budget':return budget(x.level,x.xp,x.gold,x.floor)
    if cmd=='pivot':return pivot(x.names,x.items,n)
    if cmd=='rule':return lookup(guide()['topics'],x.query,['title','summary'],n)
    if cmd=='stage':
        place=tab()['schedule'].get(x.query)
        if place is None:raise ValueError('回合应为 1-1 至 8-7 范围内的标准回合，例如 3-2。')
        return dict(round=x.query,event=place,base_damage_if_normal_pvp=tab()['base_player_damage'][x.query.split('-')[0]] if place in ('Combat','Augment') else None)
    if cmd=='patch':return lookup(changes(),x.query,['subject','field','section','patch'],n)
    file,key,fields={'comp':('comps','comps',['id','name','units']),'board':('boards','boards',['id','name','variant','units']),'role':('roles','cards',['name','carries','loadout_unit','roles']),'reuse':('reuse','groups',['name','id'])}[cmd]
    rows=read('meta/'+file+'.json')[key]
    exact=[r for r in rows if norm(x.query) in [norm(r.get('id','')),norm(r.get('name',''))]]
    return lookup(exact or rows,x.query,fields,n)
if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    try:
        print(json.dumps(query(sys.argv[1:]),ensure_ascii=False,indent=2))
    except ValueError as exc:
        print(json.dumps({'error':str(exc)},ensure_ascii=False))
        raise SystemExit(2)
