"""New round held aside for paired shop comparison. Excluded timestamps show other players' boards."""
from frames import *
folder=DIR/'holdout'
folder.mkdir(exist_ok=True)
ids=['q7452','q4385','q9845','q5766','q7764','q1792','q3981','q3140','q3621','q8003']
seconds=[x for x in range(1890,3211,120) if x not in (2250,3090)]
assert len(ids)==len(seconds)
rows=[]
for id,(t,pos,frame) in zip(ids,get('A',seconds)):
    assert frame.shape[:2]==(480,852)
    target=folder/(id+'.png')
    img(target,frame)
    img(folder/'shops'/target.name,cv2.resize(frame[408:480,209:661],None,fx=3,fy=3,interpolation=cv2.INTER_CUBIC))
    rows.append(dict(id=id,source=SOURCES['A'],sec=t,actual_sec=round(pos,4),sha256=hashlib.sha256(target.read_bytes()).hexdigest()))
save(folder/'times.json',rows)
