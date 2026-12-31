"""Validate the local, pinned S19 records and build query-sized datasets offline."""
import argparse
import collections
import html
import itertools
import json
import re
from pathlib import Path
from collect import pretty, digest, ROOT, validate_source, URL
from rules import HOTFIX, UNLOCKS, REFERENCES, HP_FALLBACK, PATCH_NOTES, TRUE_DAMAGE

SNAPSHOT='batch_20261229'
ICONS={'scaleAD':'物理加成','scaleAP':'法术加成','scaleAS':'攻速','scaleCrit':'暴击率',
       'scaleArmor':'护甲','scaleMR':'魔抗','scaleDR':'伤害减免','scaleDA':'伤害增幅',
       'scaleHealth':'生命值','scaleCritMult':'暴击伤害','scaleSV':'全能吸血',
       'scaleManaRegen':'法力回复','star':'星'}
ITEM_TYPES={'1':'散件','2':'可合成','3':'光明','4':'特殊机制','5':'非合成纹章','6':'神器','9':'其他道具或支援'}
AUG_LEVEL={'1':'白银','2':'黄金','3':'棱彩'}
TEXT_FIXES={'DA_Jax19':[('42/63/10042/63/100','42/63/100')],
            'DA_Alune19':[('35/52/7235/52/72','35/52/72')],
            'DA_KSante19':[('2525护甲','25护甲'),('50/75/12050/75/120','50/75/120')],
            'DA_Yone19':[('30%30%护甲','30%护甲')]}
ALIASES={'DA_Prodigy19_Emblem':'TFT_Emblem_CHANGEME',
         'DA_Consumable_TinyChampionDuplicator':'TFT_Consumable_ChampionDuplicator_I',
         'DA_KnowledgeDownloadI':'DA_KnowledgeDownload','DA_KeepingTempo':'DA_Steamroll',
         'DA_BundleOShroomsGold':'DA_BundleOShrooms'}
for suffix in ('','II','III'):
    ALIASES['DA_StrangeDuet'+suffix]='DA_DangerousDuet'+suffix
for suffix in ('','II','IIPlus','Plus','PlusPlus'):
    ALIASES['DA_BlindBox'+suffix]='DA_VIPAccess'+suffix

def require(test,reason):
    if not test: raise ValueError(reason)

def clean(s):
    s=html.unescape(re.sub(r'<br\s*/?>',' ',s,flags=re.I))
    s=re.sub(r'<[^>]+>','',s)
    s=re.sub(r'%i:(\w+)%',lambda m:ICONS.get(m[1],m[1]),s)
    s=re.sub(r'\s+',' ',s).strip()
    return s.replace('生命值生命值','生命值').replace('物理加成法术加成','物理和法术加成').replace('护甲魔抗','护甲和魔抗')

def fill(s,vals):
    def substitute(m):
        value=vals.get(m[1])
        if m[1]=='Stack' or not isinstance(value,(int,float)): return '〔动态值〕'
        return f'{value*float(m[2] or 1):.10g}'
    ret=re.sub(r'@(\w+)(?:\*([\d.]+))?@',substitute,s)
    ret=re.sub(r'\{[^{}]*\}','',ret)
    return clean(ret)

def bykey(rows,key):
    result={o[key]:o for o in rows}
    require(len(rows)==len(result),'duplicate key '+key)
    return result

def order(rows):
    return sorted(rows,key=lambda i:(i.get('cost',0),i['id']))

def load_snapshot(folder):
    manifest=json.loads((folder/'sources.json').read_text(encoding='utf-8'))
    require(manifest['season']=='S19' and manifest['patch_cycle']=='19.2','wrong manifest')
    data={}
    for e in manifest['sources']:
        key=e['key']
        require(e['file']==f'raw/{key}.json' and URL.get(key)==e['url'],'invalid source '+key)
        b=(folder/e['file']).read_bytes()
        require(digest(b)==e['snapshot_sha256'],'hash mismatch '+key)
        d=validate_source(key,json.loads(b.decode('utf-8')))
        data[key]=d.get('data',d)
    require(set(data)==set(URL),'incomplete input')
    return data

def make_traits(d,cset):
    extra=bykey(d['qq_race']+d['qq_job'],'characterid')
    traits=[]
    for rec in cset['traits']:
        k=rec['apiName']
        qq=extra.get(k,{})
        effects=rec['effects']
        left=rec['desc'].split('<row>')[0]
        desc=fill(left,effects[0]['variables'])
        rows=re.findall(r'<row>(.*?)</row>',rec['desc'],re.S)
        thresholds=sorted({int(n) for n in qq.get('level',{})})
        unit='独特弈子星级总和' if k=='DA_KDA19' else '不同弈子数'
        notes=[]
        if k=='DA_MysticInstrument19':
            unit='非上场物件'
        if k=='DA_OceanSong19':
            levels=[{'count':int(n),'effect':clean(txt)} for n,txt in qq['level'].items()]
            notes.append('社区表档位为占位值，3/5/7来自腾讯。乐器增益需看实际种类。')
        else:
            require(not rows or len(rows)==len(effects),k+' threshold length')
            levels=[{'count':e['minUnits'],'effect':fill(row,e['variables'])} for row,e in zip(rows,effects)]
            require([n for n in sorted(set(e['minUnits'] for e in effects)) if n>0]==thresholds,k+' thresholds')
        if k=='DA_TrueDamage19':
            levels=TRUE_DAMAGE
            notes.append('社区龙的文案占位符混用不同档位。按19.2公告及两份机制表重新整理胜败分支。')
        if k in PATCH_NOTES: notes.append(PATCH_NOTES[k])
        if len(levels)>len(thresholds):
            notes.append('同档不同分支或棱彩条件，不能单凭人数自动叠加。')
        if not desc:
            desc=' '.join(row['effect'] for row in levels)
        if '〔动态值〕' in desc+str(levels): notes.append('存在无固定数值的界面变量。')
        if k=='DA_Akali_TrueDamage19_UniqueTrait':
            notes.append('腾讯简介前后两段互相矛盾，采用社区龙的A面产金、B面回血。')
        if k=='DA_Collab19':
            notes.append('娑娜选中的客串乐队会改变实际羁绊。')
        traits.append(dict(id=k,name=d['dd_zh_trait'][k]['name'],name_en=d['dd_en_trait'][k]['name'],
            category='职业' if 'jobId' in qq else '特质' if 'raceId' in qq else '机制',
            unit=unit,breakpoints=thresholds,description=desc,levels=levels,notes=notes))
    return order(traits)

def make_champions(d,cset,traits):
    tr=bykey(traits,'id')
    cd=bykey(cset['champions'],'apiName')
    qq=bykey(d['qq_chess'],'hero_EN_name')
    require(set(cd)==set(d['dd_zh_champion'])==set(d['dd_en_champion']) and set(cd)<=set(qq),'champion IDs')
    result=[]
    corrections=[]
    for k,dr in d['dd_zh_champion'].items():
        z=qq[k]
        require(int(z['price'])==dr['cost'],k+' cost')
        trait_ids=[v for v in (z['raceIds']+','+z['jobIds']).split(',') if v]
        trait_names=[tr[t]['name'] for t in trait_ids]
        require(set(trait_names)==set(cd[k]['traits']),k+' trait assignment')
        name=dr['name']
        name_en=d['dd_en_champion'][k]['name']
        aliases=[]
        if name=='阿卡丽':
            aliases=[name,name_en]
            name+='（'+trait_names[0]+'）'
            name_en+=' ('+tr[trait_ids[0]]['name_en']+')'
        text=clean(z['skillDetail'])
        notes=[]
        if k in HOTFIX:
            field,old,new=HOTFIX[k]
            vals=next(v for v in cd[k]['ability']['variables'] if v['name']==field)['value'][1:4]
            require('/'.join(map(str,vals))==new,k+' hotfix mismatch')
            require(new in text or old in text,k+' unexpected skill text')
            text=text.replace(old,new)
            notes.append('采用19.2版本内热更新数值，已与社区龙核对。')
            corrections.append(dict(id=k,field=field,old=old,new=new,sources=['riot_patch_19_2','cn_patch_archive','cd_zh']))
        for old,new in TEXT_FIXES.get(k,[]):
            if old in text:
                text=text.replace(old,new)
                corrections.append(dict(id=k,field='tooltip_duplicate',old=old,new=new,sources=['qq_chess','cd_zh']))
        if k in PATCH_NOTES: notes.append(PATCH_NOTES[k])
        stats=cd[k]['stats'].copy()
        hp_by_star=[float(i) for i in z['lifeData'].split('/')]
        for src,qqkey in [('hp','life'),('damage','attack'),('armor','armor'),('magicResist','spellBlock'),
                          ('mana','magic'),('initialMana','startMagic'),('range','attackRange'),('attackSpeed','attackSpeed')]:
            if stats[src] is None:
                require(src=='hp' and k in HP_FALLBACK and float(z[qqkey])==0,k+' unknown stat')
                stats[src]=1000
                hp_by_star=[1000,1800,3240]
                notes.append('腾讯生命值为0，社区龙为空。使用外部LoLCHESS S19生命值参考，国服待核。')
                corrections.append(dict(id=k,field='health_by_star',old=None,new=hp_by_star,sources=[HP_FALLBACK[k]]))
            elif abs(float(z[qqkey])-stats[src])>1e-5:
                require(k=='DA_Alistar19' and src in ('armor','magicResist') and int(z[qqkey])==65,k+' new stat discrepancy')
                corrections.append(dict(id=k,field=src,old=stats[src],new=65,sources=['cn_patch_main','qq_chess']))
                stats[src]=65
                if src=='armor': notes.append('双抗取国服公告和腾讯数据的65，社区龙仍列60。')
        if k=='DA_Seraphine19_Indie':
            notes.append('此处列出初始形态。进阶形态另查明日新星和超级巨星。')
        if k=='DA_BaronNashor19': notes.append('占两个上场位置。')
        result.append(dict(id=k,name=name,name_en=name_en,aliases=aliases,cost=dr['cost'],shop_tier=dr['tier'],
             slots=2 if k=='DA_BaronNashor19' else 1,trait_ids=trait_ids,traits=trait_names,role=z['chessRole'],
             stats=stats,health_by_star=hp_by_star,hp_source=HP_FALLBACK.get(k,'qq_chess'),
             attack_by_star=[float(i) for i in z['attackData'].split('/')],
             skill_name=z['skillName'],skill_type=z['skillType'],skill=text,
             unlock=UNLOCKS.get(k),notes=notes))
    excluded=[{'id':k,'name':qq[k]['displayName'],'reason':'腾讯有记录，两个弈子主表均不列作商店弈子'} for k in sorted(set(qq)-set(cd))]
    return order(result),corrections,excluded

def make_assets(d):
    items=bykey(d['qq_equip'],'englishName')
    aug=bykey(list(d['qq_hex'].values()),'augments')
    cd=bykey(d['cd_zh']['items'],'apiName')
    cde=bykey(d['cd_en']['items'],'apiName')
    stats={}
    tables={}
    for typ,qq,key in [('item',items,'items'),('augments',aug,'augments')]:
        cn=d['dd_zh_'+typ]
        en=d['dd_en_'+typ]
        used=set()
        rows=[]
        candidates=[]
        for k,rec in qq.items():
            alias=ALIASES.get(k,k)
            if k!=alias:
                require(cn[alias]['name']==rec['name'],k+' unsafe alias')
                candidates.append(dict(qq_id=k,dd_id=alias,name=rec['name']))
            elsewhere=cd.get(alias,{})
            name_en=en.get(alias,cde.get(alias,{})).get('name')
            common={'id':k,'name':rec['name'],'name_en':name_en,
                    'dd_id':alias if alias in cn else None,'cd_id':alias if alias in cd else None}
            used.add(alias)
            if typ=='item':
                parts=[p for p in rec['formula'].split(',') if p]
                if parts and elsewhere:
                    require(sorted(parts)==sorted(elsewhere['composition']),k+' recipe mismatch')
                common.update(category=ITEM_TYPES[rec['type']],effect=clean(rec['effect']),
                          component_ids=parts,components=[items[p]['name'] for p in parts],
                          effects=elsewhere.get('effects'),unique=elsewhere.get('unique'))
            else:
                common.update(tier=AUG_LEVEL[rec['type']],description=clean(rec['description']),
                        tags=[t.replace('Augment.Category.','') for t in elsewhere.get('tags',[]) if t.startswith('Augment.Category.')])
            common['notes']=[PATCH_NOTES[k]] if k in PATCH_NOTES else []
            rows.append(common)
        extras=[{'id':k,'name':cn[k]['name'],'name_en':en[k]['name']} for k in sorted(set(cn)-used)]
        stats[key]=dict(tencent_rows=len(qq),dd_rows=len(cn),dd_exact_ids=len(set(cn)&set(qq)),
            qq_ids_missing_from_dd=sorted(set(qq)-set(cn)),dd_unmatched_after_aliases=extras,
            candidate_aliases=candidates,english_names_missing=[r['id'] for r in rows if not r['name_en']])
        tables[key]=order(rows)
    return tables,stats

def build(folder):
    d=load_snapshot(folder)
    cset=d['cd_zh']['setData'][0]
    traits=make_traits(d,cset)
    champs,fixes,excluded=make_champions(d,cset,traits)
    tables,comparison=make_assets(d)
    tables.update(champions=champs,traits=traits,
        encounters=order([{'id':k,'name':z['name'],'name_en':d['dd_en_encounters'][k]['name']}
                          for k,z in d['dd_zh_encounters'].items()]))
    counts={}
    for k,n in [('champions',94),('traits',50),('items',172),('augments',361),('encounters',25)]:
        group=tables[k]
        require(len(group)==n and len(bykey(group,'id'))==n and all(o['name'] for o in group),'snapshot size '+k)
        counts[k]=len(group)
    require(len(UNLOCKS)==32 and set(UNLOCKS)<=set(bykey(champs,'id')),'unlock list')
    require(len(excluded)==8,'unexpected non-shop entities')
    require(sum(c['cost']==7 and c['shop_tier']==5 for c in champs)==4,'7-cost treatment')
    require(all(c['skill'] and c['skill_name'] and c['traits'] for c in champs),'empty champion data')
    require(all(t['description'] and '@' not in str(t) for t in traits),'bad trait rendering')
    require(all(c['skill'].find(HOTFIX[c['id']][2])!=-1 for c in champs if c['id'] in HOTFIX),'bad patch')
    require(all(c['description'] for c in tables['augments']),'empty augment')
    components=[u['id'] for u in tables['items'] if u['category']=='散件']
    recipes=[tuple(sorted(u['component_ids'])) for u in tables['items'] if u['component_ids']]
    require(len(components)==10 and len(recipes)==55 and set(recipes)==set(itertools.combinations_with_replacement(sorted(components),2)),'recipe matrix')
    report=dict(season='S19',patch_cycle='19.2',snapshot=folder.name,counts=counts,
        champion_costs=dict(sorted(collections.Counter(c['cost'] for c in champs).items())),
        component_count=len(components),recipe_count=len(recipes),unlock_count=len(UNLOCKS),
        conflicts=[c['name'] for c in champs if (c['unlock'] or {}).get('status')=='conflict'],
        unknown_base_hp=[c['name'] for c in champs if c['stats']['hp'] is None],
        supplemental_hp=[c['name'] for c in champs if c['id'] in HP_FALLBACK],
        excluded_chess_rows=excluded,corrections=fixes,alias_review=comparison,
        hashes={k:digest(pretty(tables[k])) for k in tables})
    result={'normalized/'+k+'.json':v for k,v in tables.items()}
    result['validation.json']=report
    result['references.json']=dict(snapshot=folder.name+'/sources.json',reviewed_on='2026-12-29',web_references=REFERENCES)
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--check',action='store_true',help='verify exact reproduction, no writes')
    args=p.parse_args()
    outputs=build(ROOT/SNAPSHOT)
    if not args.check: (ROOT/'normalized').mkdir(exist_ok=True)
    for path,obj in outputs.items():
        target=ROOT/path
        data=pretty(obj)
        if args.check:
            require(target.read_bytes()==data,'rebuild differs '+path)
        else:
            target.write_bytes(data)
    print('OK',SNAPSHOT,outputs['validation.json']['counts'],'recipes=55 unlocks=32')
if __name__=='__main__': main()
