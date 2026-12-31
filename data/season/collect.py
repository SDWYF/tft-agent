"""Rebuild the static S19.2 snapshot from public JSON. Never overwrites a snapshot."""
from pathlib import Path
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
import argparse
import hashlib
import json
import sys
import time

ROOT = Path(__file__).resolve().parent
URL = {}
for key in ['chess', 'race', 'job', 'equip', 'hex']:
    URL['qq_'+key] = 'https://game.gtimg.cn/images/lol/act/img/tft/js/'+key+'.js'
for locale in ['zh_CN', 'en_US']:
    lang = locale[:2]
    for kind in ['champion','trait','item','augments','encounters']:
        URL[f'dd_{lang}_{kind}'] = f'https://ddragon.leagueoflegends.com/cdn/16.24.1/data/{locale}/tft-{kind}.json'
    URL[f'cd_{lang}'] = f'https://raw.communitydragon.org/latest/cdragon/tft/{locale.lower()}.json'

def pretty(d):
    return (json.dumps(d,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode('utf-8')

def digest(content):
    return hashlib.sha256(content).hexdigest()

def validate_source(key, obj):
    if key.startswith('qq_'):
        if obj['version'] != '16.24' or obj['season'] != '2026.S19' or str(obj['modeId'])!='1':
            raise ValueError(f'{key}: wrong set or mode')
    if key.startswith('dd_'):
        if obj['version'] != '16.24.1' or not obj['data']:
            raise ValueError(f'{key}: wrong version')
    if key.startswith('cd_'):
        parts = [o for o in obj.get('setData', []) if o.get('number')==19]
        if len(parts)!=1 or len(parts[0]['champions'])!=94:
            raise ValueError(f'{key}: standard set 19 not identifiable')
        group=parts[0]
        ids=set(group['items']+group['augments'])
        # Keep primary set records only. No downloads of images, sounds or executable files.
        return dict(setData=[group], items=[row for row in obj['items'] if row['apiName'] in ids])
    return obj

def get(key):
    import requests
    error=None
    for attempt in range(3):
        try:
            resp=requests.get(URL[key],timeout=(8,40))
            resp.raise_for_status()
            content=resp.content
            started=datetime.now(timezone.utc).isoformat(timespec='seconds')
            d=validate_source(key, json.loads(content.decode('utf-8-sig')))
            local=pretty(d)
            meta={'key':key,'url':URL[key],'downloaded_at_utc':started,
                  'last_modified':resp.headers.get('Last-Modified'),
                  'response_sha256':digest(content),'snapshot_sha256':digest(local),
                  'file':f'raw/{key}.json','scope':'S19 subset' if key.startswith('cd_') else 'complete JSON'}
            return local,meta
        except (requests.RequestException, ValueError) as ex:
            error=ex
            time.sleep(1+attempt)
    raise RuntimeError(f'{key}: {error}')

def save(dst):
    if dst.exists():
        raise FileExistsError(f'Choose a new child directory. {dst} already exists.')
    with ThreadPoolExecutor(max_workers=4) as pool:
        results=list(pool.map(get, URL))
    (dst/'raw').mkdir(parents=True)
    for local,meta in results:
        (dst/meta['file']).write_bytes(local)
    info={'season':'S19','patch_cycle':'19.2','data_dragon':'16.24.1','tencent_version':'16.24',
          'sources':[meta for _,meta in results]}
    (dst/'sources.json').write_bytes(pretty(info))
    print('Saved',len(results),'validated JSON sources in',dst)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target',help='fresh child directory for raw/ and sources.json')
    args=parser.parse_args()
    target=(ROOT/args.target).resolve()
    if target.parent!=ROOT: sys.exit('Choose a direct child of the script directory.')
    save(target)
