"""Exploratory follow-up: fixed shop rectangle, source resolution 852x480 only."""
from frames import *
if __name__=='__main__':
    folder=DIR/'shops'
    folder.mkdir(exist_ok=True)
    samples=sorted(r['id'] for r in read(Path(__file__).with_name("reference.json")) if r['shop'] is not None)
    assert len(samples)==26
    for sid in samples:
        f=load(DIR/'frames'/(sid+'.png'))
        if f.shape[:2]!=(480,852):raise ValueError('Only 852x480 input')
        img(folder/(sid+'.png'),cv2.resize(f[408:480,209:661],None,fx=3,fy=3,interpolation=cv2.INTER_CUBIC))
    lexicon={}
    for item in read(ROOT/'data/season/normalized/champions.json'):
        lexicon.setdefault(item['cost'],[]).append(item['name'])
    save(folder/'names.json',lexicon)
    print(len(samples))
