"""Pin visible markers in public fixture screenshots to set-specific reference rows.
Human-observed markers, not OCR. Use only for reviewing fixed fixtures.
"""
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parent
SOURCES={
    'old':("16.22.1","zh_CN","champion",["魔沼蛙","苍蓝哨戒","卡蜜尔"]),
    'traits':("16.24.1","vi_VN","trait",["DA_Virtuosos19","DA_Mosher19"]),
    'augments':("16.24.1","vi_VN","augments",["DA_KDA19_RunningWild","DA_TonsOfStatsI","DA_PandorasItemsIIPlusPlus","DA_Kingslayer","DA_ItemGrabBag"])
}
def refetch():
    import requests
    results={}
    for k,(v,lang,kind,required) in SOURCES.items():
        url=f'https://ddragon.leagueoflegends.com/cdn/{v}/data/{lang}/tft-{kind}.json'
        response=requests.get(url,timeout=18)
        response.raise_for_status()
        records=response.json()['data']
        markers={id_:x['name'] for id_,x in records.items() if
                 (k=='old' and 'TFTSet18/' in id_ and x['name'] in required) or id_ in required}
        if len(markers)!=len(required): raise ValueError(k)
        results[k]={'url':url,'response_sha256':hashlib.sha256(response.content).hexdigest(),'markers':markers}
    return results

def load(name):
    return json.loads((ROOT/name).read_text(encoding='utf-8'))

def select_samples(set_number, language=None, view=None, *,confirmed_cn=False):
    known={x['path']:x for x in load('index.json')}
    chosen=[]
    for x in load('labels.json'):
        if x.get('set')!=set_number or x.get('evidence_level')!='画面特征核对':continue
        if language and x['language']!=language:continue
        if view and x['view']!=view:continue
        if confirmed_cn and (x['region']!='CN' or not x['patch'] or x.get('release')!='live'):continue
        if hashlib.sha256((ROOT/x['path']).read_bytes()).hexdigest()!=known[x['path']]['sha256']:
            raise ValueError('样例已变更 '+x['path'])
        chosen.append(x)
    return chosen
if __name__=='__main__':
    if sys.argv[1:]==['--fetch-markers']:
        path=ROOT/'markers.json'
        new=refetch()
        if path.exists():
            if new!=load('markers.json'): raise SystemExit('参考表有变化，先人工复核。')
        else:
            path.write_text(json.dumps(new,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    elif sys.argv[1:]:
        raise SystemExit('无参数用于离线复核。--fetch-markers 联网复查参考表。')
    else:
        print('S19 画面证据', [x['path'] for x in select_samples(19)])
        print('国服 S19 正式补丁商店样本',len(select_samples(19,'zh_CN','shop',confirmed_cn=True)))
