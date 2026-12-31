import json
from pathlib import Path
from orders.audit_closed_strategy import samples, OUT
from orders.background_control import context
from orders.duplex import DuplexSession
p=Path('work/xp_audit')
base=json.loads((OUT/'三局历史含运营.json').read_text(encoding='utf8'))
frozen=[]
for label in ('normal07','normal08','normal09'):
 with DuplexSession() as desk:
  last=None
  for i,s in samples(label):
   prev=base[len(frozen)]
   assert (label,i)==(prev['game'],prev['line'])
   s.update(own_board=True,normal_coordination=True,route_id=last)
   b=context(s,desk.intent(s),[])
   assert b['可执行']==prev['options']
   frozen.append(dict(label=label,line=i,brief=b))
   last=prev['route'] or last
(p/'frozen.json').write_text(json.dumps(frozen,ensure_ascii=False,indent=1),encoding="utf8")
print("frozen",len(frozen))
