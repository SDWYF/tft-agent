from orders.gear_reader import GearReader
from orders.hud_reader import HudReader
from orders.piece_reader import PieceReader
from orders.board_vision import Eyes
from vision.frames import *
from orders.video_stream import gray
if __name__=="__main__":
    h=HudReader();g=GearReader();p=PieceReader();a=Eyes()
    for c,ts in [('B',[2133,2134,2136.8,2137.5,2138,2140,2142,2144,2175,2179,2181.8,2183,2186,2308,2309.65,2311,2312,2314]),('E',[1114.7,1115.5,1116,1116.7,1122.4,1598,1599,1601,1604,1606]),('A',[1874,1877.9,1879,1881.5,1884]),('C',[868.5,869,871,878])]:
        for t,_,f in get(c,ts):
            hud=h.read(f);gear=g.read(f);pieces=p.read(f);gold=a.economy(f,gray(f))
            bad=[k+''.join(key for key,v in [('n',v['name']),('s',gear['pieces'][k]['stars']),('g',gear['pieces'][k]['gear'])] if v==None) for k,v in pieces.items() if None in (v['name'],gear['pieces'][k]['stars'],gear['pieces'][k]['gear'])]
            print(c,t,*[hud[k] for k in ('round','phase','level','xp','count','locked')],gold['gold'],gold['shop'].count('?'),gear['items'],len(pieces),bad,gear['unplaced'])
