"""Extra local fixtures, always using only the compact HD samples."""
import os
from pathlib import Path
import sys
import json
from concurrent.futures import ThreadPoolExecutor
os.environ["TFT_HD_SAMPLES_ONLY"]="1"
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from vision.hd_frames import media
from standings.verify import run,targets
from standings import continuous
from orders.hd_pieces import _hd_anchors
from orders.hd_shop import bank
from orders.stream_vision import iter_frames

def check(code):
    assert media(code).name=="gops.mp4"
    rows=run(code,jobs)[1]
    win=next(w for w in continuous.WINDOWS if w[0]==code)
    sampled=continuous.run(*win)["stats"]["sampled"]
    anchors=len(_hd_anchors(code))
    assert len(rows)>0 and anchors>0 and sampled==150
    return dict(code=code,observations=len(rows),continuous=sampled,anchors=anchors)

if __name__=="__main__":
    jobs=targets()
    with ThreadPoolExecutor(2) as pool:
        stats=list(pool.map(check,"ABCE"))
    slots,coins=bank()
    frames={}
    for c,t,d in [('A',541,.6),('A',1043,.6),('A',1321,.6),('E',2079,3)]:
        count=sum(1 for _ in iter_frames(media(c),start_s=t,duration_s=d))
        assert count>=int(58*d)
        frames[f"{c}-{t}"]=count
    data=dict(stats=stats,slots=len(slots),coins=len(coins),frames=frames)
    (ROOT/'outputs/双局对照复盘/高清样本实读.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    print(data)
