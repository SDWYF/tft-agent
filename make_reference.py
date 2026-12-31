"""从本地规范表生成供人工核查的中文速查表。"""
from pathlib import Path
import tft

def render():
    people=tft.season('champions')
    output=['# S19 弈子、羁绊与合成速查','',
        '2026 年 12 月 29 日 · 端游标准模式 · [来源和已知差异](../data/season/README.md) · [商店与经验表](../data/rules/README.md) · [成型阵容榜](../data/meta/rankings.md)','',
        '94 个商店 ID 中有 32 个需要解锁。条件按社区资料记录，等级指资料注明的最低等级，未给出时不推定。洛和亚索的条件有分歧。7费属于传奇档，纳什男爵占两格。','']
    def row(*cells):
        output.append('| '+' | '.join(str(x).replace('|','/').replace('\n',' ') for x in cells)+' |')
    for cost in (1,2,3,4,5,7):
        group=[x for x in people if x['cost']==cost]
        output.extend([f"## {cost}费 · {len(group)}名 · 单个弈子库存{tft.tab()['pool'][str(cost)]['copies']}张",''])
        row('弈子','定位','羁绊','技能','解锁条件')
        row(*['---']*5)
        for x in group:
            u=x['unlock']
            condition='—'
            if u:
                level=u['min_level']
                condition=('**待核** ' if u['status']=='conflict' else '')+(f'{level}级起，' if level else '')+u['condition']
            row(x['name'],x['role'] or '待核','、'.join(x['traits']),x['skill_name'] or '—',condition)
        output.append('')
    output+=['## 羁绊与特殊机制','','相同档位可能有多个分支，涉及任务的档位还需要满足条件。','']
    row('名称','计数方式','档位','关联弈子')
    row(*['---']*4)
    for trait in tft.season('traits'):
        group=[p['name'] for p in people if trait['id'] in p['trait_ids']]
        row(trait['name'],trait['unit'],' / '.join(str(n) for n in trait['breakpoints']) or '—','、'.join(group) or '—')
    output+=['','## 55 种散件合成','','每组只列一次，可用页面查找定位散件或成品名。','']
    row('散件一','散件二','成品')
    row(*['---']*3)
    for x in sorted([x for x in tft.season('items') if len(x['components'])==2],key=lambda x:sorted(x['components'])):
        row(*sorted(x['components']),x['name'])
    return '\n'.join(output)+'\n'
if __name__=='__main__':
    path=Path(__file__).resolve().parent/'outputs'/'弈子羁绊与合成.md'
    path.parent.mkdir(exist_ok=True)
    path.write_text(render(),encoding='utf-8')
