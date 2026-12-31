"""Offline evaluation, using frozen observations only. Never invokes an LLM."""
from pathlib import Path
import json, collections, hashlib, sys, unicodedata
HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
DIR=ROOT/'data'/'vision_s19'
OUT=ROOT/'outputs'
def read(file):return json.loads(file.read_text(encoding='utf-8'))
def local(name):return read(HERE/(name+'.json'))
def season(name):return read(ROOT/'data'/'season'/'normalized'/(name+'.json'))
def keyed(rows):
    d={r['id']:r for r in rows}
    assert len(d)==len(rows)
    return d
def normalize(x):
    if isinstance(x,str):return unicodedata.normalize('NFC',x).strip()
    return x
def correct(x,y):return normalize(x)==normalize(y)
def stat(a):
    hits=sum(a)
    return {'hits':hits,'n':len(a),'pct':round(hits*100/len(a),2) if a else None}
def fmt(o):return f"{o['hits']}/{o['n']}（{o['pct']:.1f}%）" if o['n'] else '—'
def evaluate():
    assert sys.flags.optimize==0
    seq=read(DIR/'frames.json')
    meta=keyed(seq)
    ref=keyed(local('reference'))
    pred=keyed([r for key in 'abe' for r in local('pred_'+key)])
    refined=keyed(local('refine'))
    traits=keyed(local('traits_ref'))
    trpred=keyed(local('traits_raw'))
    allowed={'BV14U1fzCEnx_p1','BV14U1fzCEnx_p2','BV14U1fzCEnx_p3','BV1e91ZzHEHi_p2'}
    assert len(ref)==42 and ref.keys()==pred.keys()==meta.keys()
    assert {x['source'] for x in seq}==allowed
    assert not any(read(DIR/'exclusion.json')['bvid'] in r['source'] for r in seq)
    assert all(x['width']==852 and x['height']==480 for x in seq)
    assert len(set(r['sha256']for r in seq))==42
    for id,row in meta.items():
        assert hashlib.sha256((DIR/'frames'/(id+'.png')).read_bytes()).hexdigest()==row['sha256']
    champions={c['name'] for c in season('champions')}
    augs={c['name'] for c in season('augments')}
    assert all(n in champions|{'-'} for r in ref.values() for n in r['shop'] or [])
    assert all(n in augs for r in ref.values() for n in r['offers'] or [])
    assert set(refined)=={k for k,v in ref.items() if v['shop'] is not None}
    assert traits.keys()==trpred.keys() and len(traits)==14
    assert all(t[0] in {i['name'] for i in season('traits')} for v in traits.values() for t in v['traits'])
    assert all(s=='skip' or s in {i['name'] for i in season('items')} for v in traits.values() for s in v['tray'])
    a={}
    groups={'all':list(meta),'two_full':[i for i in meta if meta[i]['group'] in ('R1','T1')]}
    for g in ['R1','R2','T1']:
        groups[g]=[i for i in meta if meta[i]['group'].startswith(g)]
    for g,ids in groups.items():
        def field(k):return stat([correct(ref[i][k],pred[i][k]) for i in ids if ref[i][k] not in (None,'skip')])
        r={k:field(k) for k in ['round','level','xp','gold','hp','board','bench']}
        shops=[i for i in ids if ref[i]['shop'] is not None]
        assert all(len(ref[i]['shop'])==len(refined[i]['shop'])==5 for i in shops)
        r['shop_visibility']=stat([(pred[i]['shop'] is None)==(ref[i]['shop'] is None) for i in ids])
        r['no_shop']=stat([pred[i]['shop'] is None for i in ids if ref[i]['shop'] is None])
        for name,data in [('raw',pred),('crop_list',refined)]:
            flags=[(s,correct((data[i]['shop'] or ['?']*5)[j],s)) for i in shops for j,s in enumerate(ref[i]['shop'])]
            r[name+'_shop_slot']=stat([v for _,v in flags])
            r[name+'_shop_card']=stat([v for s,v in flags if s!='-'])
            r[name+'_shop_empty']=stat([v for s,v in flags if s=='-'])
            r[name+'_shop_row']=stat([data[i]['shop']==ref[i]['shop'] for i in shops])
            r[name+'_shop_row_nonempty']=stat([data[i]['shop']==ref[i]['shop'] for i in shops if set(ref[i]['shop'])!={'-'}])
        r['augments']=stat([correct((pred[i]['offers'] or ['?']*3)[j],name) for i in ids for j,name in enumerate(ref[i]['offers'] or [])])
        prep=[i for i in ids if ref[i]['kind']=='准备' and ref[i]['board'] not in (None,'skip')]
        def named(i):return [n for n in pred[i]['units'] or [] if n not in ('?',None,'-','未知')]
        def n_onfield(i):return int(ref[i]['board'].split('/')[0])
        r['piece_name_coverage']=stat([idx<len(named(i)) for i in prep for idx in range(n_onfield(i))])
        r['full_name_coverage']=stat([len(named(i))==n_onfield(i) for i in prep])
        r['prep_population']=stat([ref[i]['board']==pred[i]['board'] for i in prep])
        subset=[i for i in ids if i in traits]
        for key in ['traits','tray']:
            pairs=[(item,(trpred[i][key]+[None]*3)[j]) for i in subset for j,item in enumerate(traits[i][key]) if item!='skip']
            r[key]=stat([correct(l,p) for l,p in pairs])
            if key=='tray':
                r['tray_alias']=stat([l=={'重铸器':'装备重铸器'}.get(p,p) for l,p in pairs])
                r['tray_non_remover']=stat([l==p for l,p in pairs if l!='装备拆卸器'])
        a[g]=r
    failures=[]
    for i,row in ref.items():
        if row['shop'] is not None:
            for k,want in enumerate(row['shop']):
                got=(pred[i]['shop'] or ['?']*5)[k]
                if not correct(want,got):
                    failures.append({'id':i,'slot':k+1,'truth':want,'raw':got,'crop_list':refined[i]['shop'][k]})
    a['shop_errors']=failures
    a['scope']='42张完整原图首测。商店二测仅使用26张已知有商店的原图所截区域和94个弈子名。参考由独立上下文放大复核，无人工或客户端日志金标准。'
    a['input_hashes']={n:hashlib.sha256((HERE/(n+'.json')).read_bytes()).hexdigest()for n in ['selection','reference','traits_ref','pred_a','pred_b','pred_e','traits_raw','refine']}
    doc=['# 国服端游 S19 逐帧核对','','2026-12-29 · GPT-6.3 Astra · 输入 852×480 · [方法与结论](视觉识别实测.md)','',
         '点击图号查看送入模型的原始 PNG。时间链接指向 B 站对应分 P 的秒数。表中基础数值取自放大复核，商店一栏按从左到右记录首测输出。× 后为独立核对值，问号为拒答，空代表空槽。','',
         '| 原图 | 视频时点 | 界面 | 回合 | 等级·经验 | 金币 | 血量 | 人数 | 备战席 | 商店或强化 |',
         '|---|---|---|---|---|---:|---:|---|---:|---|']
    show=lambda n:'—' if n is None else ('未计' if n=='skip' else str(n))
    for i,m in meta.items():
        z=ref[i]
        q=pred[i]
        s=m['time_s']
        parts=[]
        for field_name in ('shop','offers'):
            for j,v in enumerate(z[field_name] or []):
                pred_value=(q[field_name] or ['?']*5)[j]
                parts.append(('空' if v=='-' else v) if v==pred_value else f'**{pred_value} × {v}**')
        row=[f"[{i}](../data/vision_s19/frames/{i}.png)",f"[{m['group']} {s//60:02}:{s%60:02}]({m['url']})",z['kind'],show(z['round']),f"{z['level']} · {z['xp']}" if z['level'] else '—',show(z['gold']),show(z['hp']),show(z['board']),show(z['bench']),' / '.join(parts) or '—']
        doc.append('| '+' | '.join(row)+' |')
    doc.extend(['','## 商店误差','','| 原图 | 槽位 | 整图首测 | 放大核对 | 区域与名单复测 |','|---|---:|---|---|---|'])
    for e in failures:
        i=e['id']
        doc.append(f"| [{i}](../data/vision_s19/frames/{i}.png) | {e['slot']} | {e['raw']} | {e['truth']} | [{e['crop_list']}](../data/vision_s19/shops/{i}.png) |")
    doc.extend(['','## 不同对局的首测结果','','| 组 | 回合 | 金币 | 非空卡名 | 商店整排 | 场上报出名字的数量占比 |','|---|---|---|---|---|---|'])
    for g in ['R1','T1','two_full','R2','all']:
        name={'two_full':'两局完整对局','all':'合计'}.get(g,g)
        doc.append('| '+name+' | '+' | '.join(fmt(a[g][k])for k in ['round','gold','raw_shop_card','raw_shop_row','piece_name_coverage'])+' |')
    extra=keyed(local('extra_reference'))
    hold=keyed(read(DIR/'holdout'/'times.json'))
    assert len(extra)==10 and hold.keys()==extra.keys() and not (set(hold)&set(ref))
    assert all(i in champions|{'-'} for r in extra.values() for i in r['shop'])
    for i,row in hold.items():
        assert hashlib.sha256((DIR/'holdout'/(i+'.png')).read_bytes()).hexdigest()==row['sha256']
        assert row['source']=='BV14U1fzCEnx_p1' and 1890<=row['sec']<=3210
    assert not {r['sha256'] for r in hold.values()}&{r['sha256'] for r in meta.values()}
    a['holdout']={}
    a['combined_shops']={}
    for tag,file in [('raw','extra_direct'),('crop_list','extra_shop')]:
        new=keyed(local(file))
        assert new.keys()==extra.keys()
        flags=[(s,correct(new[i]['shop'][j],s)) for i in extra for j,s in enumerate(extra[i]['shop'])]
        a['holdout'][tag+'_shop_slot']=stat([v for _,v in flags])
        a['holdout'][tag+'_shop_row']=stat([extra[i]['shop']==new[i]['shop'] for i in extra])
        a['holdout'][tag+'_shop_empty']=stat([v for s,v in flags if s=='-'])
        a['holdout'][tag+'_shop_card']=stat([v for s,v in flags if s!='-'])
    for key,y in a['holdout'].items():
        z=a['all'][key]
        k=y['hits']+z['hits']
        tot=y['n']+z['n']
        a['combined_shops'][key]=dict(hits=k,n=tot,pct=round(100*k/tot,2))
    for n in ['extra_reference','extra_direct','extra_shop']:
        a['input_hashes'][n]=hashlib.sha256((HERE/(n+'.json')).read_bytes()).hexdigest()
    board_review=local('board_evidence')['frames']
    match_rows=[]
    for i,v in board_review.items():
        found=collections.Counter(n for n in pred[i]['units'] or [] if n not in (None,'?','-','未知'))
        expected=collections.Counter(v['board'])
        assert sum(expected.values())==int(ref[i]['board'].split('/')[0])
        match_rows.append({'id':i,'target':sum(expected.values()),'named':sum(found.values()),'correct':sum((found&expected).values()),'trait_solutions':len(v['trait_candidates'])})
    a['board_subset']={'examples':match_rows,**{k:sum(v[k] for v in match_rows)for k in ['target','named','correct']}}
    a['input_hashes']['board_evidence']=hashlib.sha256((HERE/'board_evidence.json').read_bytes()).hexdigest()
    (DIR/'metrics.json').write_text(json.dumps(a,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    doc.extend(['','## 新对局商店复验','','与 R1 同一位主播，另一局，截图与首测没有重叠。该组只计商店。','',
                '| 原图 | 时间 | 整图首测 | 商店区域加本季名单 |','|---|---|---|---|'])
    for i,h in hold.items():
        t=h['sec']
        x=keyed(local('extra_direct'))[i]['shop']
        y=keyed(local('extra_shop'))[i]['shop']
        def showrow(vals):
            return ' / '.join(('空' if s=='-' else s) if s==w else f'**{s} × {w}**' for s,w in zip(vals,extra[i]['shop']))
        doc.append(f"| [{i}](../data/vision_s19/holdout/{i}.png) | [P1 {t//60:02}:{t%60:02}](https://www.bilibili.com/video/BV14U1fzCEnx/?p=1&t={t}) | {showrow(x)} | [{showrow(y)}](../data/vision_s19/holdout/shops/{i}.png) |")
    print(a['combined_shops'])
    print(a['board_subset'])
    (OUT/'视觉逐帧核对.md').write_text('\n'.join(doc)+'\n',encoding='utf-8')
    print('首测和复测均按已冻结结果重算')
    for k,v in a['all'].items(): print(k,fmt(v))
    for g in ['R1','T1','two_full','R2']: print(g,fmt(a[g]['raw_shop_row']),fmt(a[g]['raw_shop_card']))
if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    if not __debug__:raise RuntimeError('请去掉 -O 参数')
    evaluate()
