"""Prior VOD detections -> partial observations. This module deliberately produces no executable client input."""
from pathlib import Path
import json
from collections import Counter
import tft

ROOT=Path(__file__).resolve().parents[1]
VIS=ROOT/'vision'
def read(p):return json.loads(p.read_text(encoding='utf-8'))
def partial(row,shop_read,annotated_kind):
    """Attach uncertainties instead of constructing an imaginary board from unit count."""
    errors=[]
    if annotated_kind!='准备':errors.append('非准备阶段')
    if row['round'] not in tft.tab()['schedule']:errors.append('回合未知')
    if type(row['gold']) is not int or type(row['level']) is not int:errors.append('资源未知')
    if type(row['xp']) is not str or '/' not in row['xp']:errors.append('经验未知')
    shop=row.get('shop')
    if not isinstance(shop,list) or len(shop)!=5:errors.append('无完整商店')
    elif not shop_read or shop!=shop_read['shop'] or '?' in shop:
        errors.append('两次读牌不一致')
    if type(row.get('bench')) is not int:errors.append('备战席数量未知')
    board=row.get('board')
    units=row.get('units') or []
    if not board or '?' in board or '?' in units or not units or str(len(units))!=board.split('/')[0]:
        errors.append('场上身份不全')
    # A named list alone is insufficient for addressing a particular piece.
    errors.append('上场格与备战席位置未经确认')
    return {'frame':row['id'],'round':row['round'],'gold':row['gold'],'phase_tag_from_review':annotated_kind,
            'unknowns':errors,'confirmed':False}

def report():
    meta=read(ROOT/'data'/'vision_s19'/'frames.json')
    ref={x['id']:x['kind'] for x in read(VIS/'reference.json')}
    raw={x['id']:x for g in 'abe' for x in read(VIS/('pred_'+g+'.json'))}
    crops={x['id']:x for x in read(VIS/'refine.json')}
    rows=[partial(raw[x['id']],crops.get(x['id']),ref[x['id']]) for x in meta]
    prep=[r for r in rows if r['phase_tag_from_review']=='准备']
    return {'n':len(rows),'review_preparation':len(prep),
            'all_causes':dict(Counter(v for r in rows for v in r['unknowns'])),
            'preparation_causes':dict(Counter(v for r in prep for v in r['unknowns'])),
            'confirmed':sum(r['confirmed'] for r in rows),
            'scope':'复用已有42张图的模型输出和复核阶段标签，检查是否具备按格位操作的输入。未提供格位标签，所以不尝试行动。','rows':rows}
