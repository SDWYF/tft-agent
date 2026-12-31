"""Extract facts from the pinned S19 sources into a fresh directory, never overwrite a snapshot."""
import argparse
import concurrent.futures as cf
import hashlib
import json
import re
import time
from pathlib import Path
from datetime import datetime
import requests
from bs4 import BeautifulSoup

URLS = {
 "stage":"https://ddragon.leagueoflegends.com/cdn/16.24.1/data/zh_CN/tft-stage-round-data.json",
 "academy":"https://tftacademy.com/tools/tables",
 "encounter":"https://tftacademy.com/tools/tables/encounter-odds",
 "little":"https://www.littlebuddybot.com/zh/system-tables/",
 "riot1":"https://teamfighttactics.leagueoflegends.com/en-us/news/game-updates/teamfight-tactics-patch-19-1/",
 "riot2":"https://teamfighttactics.leagueoflegends.com/en-us/news/game-updates/teamfight-tactics-patch-19-2/",
 "cn2":"https://www.d1sq.com/announcements/ann-tft-62ed0343e298",
 "cn3":"https://www.d1sq.com/announcements/ann-lol-pc-ba3ff6870352",
}
REFS = {
 "cn1":"https://www.d1sq.com/announcements/ann-tft-7417558dec4b",
 "income":"https://mobalytics.gg/tft/guides/how-to-manage-your-economy-in-teamfight-tactics-three-strategies",
 "level":"https://mobalytics.gg/tft/guides/leveling-guide",
 "streak":"https://tftsense.gg/study-hall/tft-streaking-guide/",
 "damage":"https://senseos.gg/guides/tft/player-damage/",
 "intro":"https://tftguides.net/guide/",
 "beginner":"https://mobalytics.gg/tft/guides/tft-beginners-guide",
 "reroll":"https://mobalytics.gg/tft/guides/how-to-play-reroll-comps",
 "ddragon":"https://developer.riotgames.com/docs/tft",
}
def require(check, message):
    if not check:
        raise ValueError(message)
def fetch(key):
    for delay in (0,2,5):
        time.sleep(delay)
        try:
            response=requests.get(URLS[key], timeout=(8,20))
            response.raise_for_status()
            raw=response.content
            data=raw.decode('utf-8-sig')
            meta=dict(url=URLS[key],retrieved=datetime.now().astimezone().isoformat(timespec='seconds'),
                      bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest(),mode='核对或提取事实')
            result=json.loads(data) if key=='stage' else BeautifulSoup(data,'html.parser')
            return key,(meta,result)
        except (requests.RequestException,UnicodeError,ValueError):
            if delay==5: raise

def rows(table):
    return [list(r.stripped_strings) for r in table.select('tr')][1:]

def parse_tables(pages):
    store={}
    def soup(k): return pages[k][1]
    def words(k): return soup(k).get_text('\n',strip=True)
    require("Set 19 Tables" in words("academy") and "19.2b" in words("little"),"系统表已换版本")
    shop,xp,aug,pool=soup('academy').select('table')[:4]
    store['shop_pct']={r[0]:[int(p.strip('%')) for p in r[1:]] for r in rows(shop)}
    store['xp_to_next']={r[0]:(int(r[1]) if r[1].isdigit() else None) for r in rows(xp)}
    store['pool']={r[0]:dict(copies=int(r[1]),units=int(r[2]),unlock=int(r[3].split(' ')[0][1:]),
                             base=int(r[4]),all=int(r[5])) for r in rows(pool)}
    require(sum(k['units'] for k in store['pool'].values())==94,'弈子数不符')
    require(all(sum(rate)==100 and len(rate)==5 for rate in store['shop_pct'].values()),'商店概率错误')
    require(store['xp_to_next']['7']==60 and '56 → 60' in words('riot1'),'7升8费用有变')
    for level in range(3,11):
        expected=[str(level)+'级']+[(str(q)+'%') if q else '—' for q in store['shop_pct'][str(level)]]
        if level<10: expected.append('+'+str(store['xp_to_next'][str(level)]))
        require('\n'.join(expected) in words('little'),f'双源商店或经验冲突 {level}')
    aug_map={'Silver':'银','Gold':'金','Prismatic':'彩'}
    prefix=['']*3
    patterns={}
    for r in rows(aug):
        cur=[aug_map[w] for w in r if w in aug_map]
        require(1<=len(cur)<=3,'强化数据格式变化')
        prefix[3-len(cur):]=cur
        patterns[''.join(prefix)]=float(r[-1].strip('%'))
    require(abs(sum(patterns.values())-100)<0.15 and len(patterns)==18,'强化符文概率错误')
    store['augment_patterns_pct']=patterns
    names=['符文渐强音','更便宜的等级','金金金之旅','侦察小队','成装锻造器','基础装备锻造器','金币订阅','黄金终章','黄金前奏','格温的赠礼','装备锻炉','刷新次数订阅','迅捷蟹派对','2费开局','3费开局','强化开局','增幅节拍','纹章剧团','棱彩终章','棱彩开局','彩彩彩之旅','顶流明星','幸运宝藏','棱彩音乐盛典','超级巨星']
    en=["Augment Crescendo","Cheaper Levels","Golden Gala","Scouting Party","Completed Item Anvil","Component Anvils","Gold Subscription","Golden Finale","Golden Prelude","Gwen's Gifts","Item Forge","Reroll Subscription","Scuttle Party","2 Cost Start","3 Cost Start","Upgraded Start","Beat Drop","Emblem Ensemble","Prismatic Finale","Prismatic Opener","Prismatic Party","Star Attraction","Lucky Treasure","Prismatic Tour","Superstar"]
    phrases=words('encounter').splitlines()
    cn=words('little').splitlines()
    encounters=[]
    for name,eng in zip(names,en):
        pos=phrases.index(eng,phrases.index('Chance')+1)
        pct=float(phrases[pos+2].strip('%'))
        picks=[i for i,w in enumerate(cn) if w==name and i>0 and cn[i-1].endswith('%')]
        require(len(picks)==1, '奇遇名称无法配对 '+name)
        npc=cn[picks[0]+1]
        encounters.append(dict(name=name,name_en=eng,npc=npc,chance_given_encounter_pct=pct))
    require(len(encounters)==25 and abs(sum(v['chance_given_encounter_pct'] for v in encounters)-100)<0.15,'奇遇表错误')
    require({v['name']:v['npc'] for v in encounters if '订阅' in v['name'] or v['name']=='增幅节拍'}=={'增幅节拍':'布隆','金币订阅':'俄洛伊','刷新次数订阅':'提莫'}, '混入了导航条')
    store['encounters']=encounters
    stage=pages['stage'][1]
    require(stage['version']=='16.24.1','Data Dragon 版本变化')
    schedule={f'{s}-{r}':item['name'].removeprefix('DA_Round_') for s,group in stage['data']['Standard19']['stages'].items() for r,item in group['rounds'].items()}
    require([t for t,r in schedule.items() if r=='Augment']==['2-1','3-2','4-2'],'强化回合变化')
    store['schedule']=schedule
    dmg=[int(re.search(r'第'+str(i)+r'阶段\n(\d+)伤害',words('little')).group(1)) for i in range(1,9)]
    require(dmg==[0,2,6,7,10,12,17,150],'伤害表变化')
    store['base_player_damage']={str(i):v for i,v in enumerate(dmg,start=1)}
    store['source_keys']={'shop_pct':['academy','little'],'xp_to_next':['academy','little','riot1'],'augment_patterns_pct':['academy'],'pool':['academy','little','riot1'],'encounters':['encounter','little'],'schedule':['stage'],'base_player_damage':['little','damage']}
    return store

def patch_table(pages):
    lines=pages['cn2'][1].get_text('\n',strip=True).splitlines()
    lines=lines[lines.index('开场奇遇'):lines.index('双人作战')]
    changes=[]
    subject=''
    section='开场奇遇'
    for line in lines:
        if line in ['羁绊','强化符文','装备','神器','3星4费','3星5费'] or line.startswith('弈子：'):
            section=line
            subject=''
        elif re.fullmatch('【[^】]+】',line):
            subject=line[1:-1]
        elif line=='超级巨星' or (section in ['装备','神器','3星4费','3星5费'] and len(line)<=9 and '→' not in line) or line.endswith(('之环','之冕')):
            subject=line.rstrip('：')
        elif '→' in line:
            head,_,a=line.partition('→')
            attr,_,b=head.lstrip('■ ').partition('：')
            if not b:
                b,attr=attr,{'崔斯特':'五条奖励','巫妖之祸':'伤害'}.get(subject,'其他')
            note='公告提示异常，暂不作已生效处理' if '（注' in a else None
            require(subject and len(subject)<=22 and len(head)<100,'公告格式变化')
            changes.append(dict(patch='19.2',section=section,subject=subject,field=attr.strip(),old=b.strip(),new=a.split('（注')[0].strip(),warning=note,source='cn2'))
    require(len(changes)>95,'国服变更条目不完整')
    cn3=pages['cn3'][1].get_text(' ',strip=True)
    riot2=pages['riot2'][1].get_text(' ',strip=True)
    require('2 → 3' in riot2 and 'Counts every combat' in riot2,'超级巨星需重新核对')
    for subject,field,a,b in [('安妮','护盾','325/375/525','300/350/475'),('贾克斯','强化攻击伤害','200/300/480','190/285/450')]:
        require(subject in cn3 and all(v in cn3 and v in riot2 for v in (a,b)),'国服和外服热补不一致')
        changes.append(dict(patch='19.2b',section='弈子：2费',subject=subject,field=field,old=a+'法术加成',new=b+'法术加成',warning=None,source='cn3+riot2'))
    return changes

def collect(out):
    require(not out.exists(),'目标目录必须为新目录，防止覆盖已核验资料')
    with cf.ThreadPoolExecutor(4) as pool:
        pages=dict(pool.map(fetch,URLS))
    tables=parse_tables(pages)
    changes=patch_table(pages)
    sources={k:v[0] for k,v in pages.items()}
    sources.update({k:dict(url=v,mode='人工资料索引，2026-12-29 核读或参考，更新时需人工重核') for k,v in REFS.items()})
    out.mkdir(parents=True)
    for key,body in [('tables',tables),('patch_changes',changes),('sources',sources),('standard19',pages['stage'][1])]:
        (out/(key+'.json')).write_text(json.dumps(body,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(f"{len(changes)} changes, {len(tables['schedule'])} rounds, {len(tables['encounters'])} encounters")
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--out',required=True,type=Path)
    collect(p.parse_args().out)
