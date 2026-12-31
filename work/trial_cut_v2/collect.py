from timeline import *
import datetime
roles={'/root':'主控','/root/game_master':'阵容','/root/fast_hud':'视觉','/root/human_play':'复盘'}
root=Path(r'local/events')
origin=meta['timeline_origin']
log=[];patch=[]
for day,tag in [('sample', tag) for tag in ('a','b','c','d')]:
 files=list((root/day).glob('events-'+tag+'*.jsonl'))
 with files[0].open(encoding='utf-8') as f:
  m=json.loads(f.readline())['payload'];who=roles[m.get('agent_path') or '/root']
  for s in f:
   if 'function_call"' not in s[:170] and 'custom_tool_call"' not in s[:170]:continue
   o=json.loads(s);p=o['payload'];t=round(datetime.datetime.fromisoformat(o['timestamp'].replace('Z','+00:00')).timestamp()-origin,3)
   if not 0<t<1978.666:continue
   if p.get('name') in ['followup_task','send_message']:
    dest=json.loads(p['arguments'])['target']
    dest=roles[dest if dest.startswith('/') else '/root/'+dest]
    log.append([t,who,dest,p['name']])
   if p.get('name')=='exec' and 'apply_patch' in p.get('input',''):
    for l in p['input'].splitlines():
     if '*** Update File: ' in l or '*** Add File: ' in l:patch.append([t,who,l.split('File: ')[1].split(chr(96))[0][:55]])
log.sort();patch.sort();print(len(log),patch)
js('通信事件.json',log);js('修改事件.json',patch)
for i,(t,who,dest,mode) in enumerate(log,1):
 a=min([x for x in actions if x['kind']=='batch' and x['t']<=t],key=lambda y:t-y['t'],default=None)
 print(i,round(t,1),who,dest,(a['order'].get('aim','') if a else '进场')[:25])
