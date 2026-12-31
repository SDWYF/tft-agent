from orders.piece_reader import *
from time import perf_counter
e=PieceReader()
print(len(e.bank),e.names)
for c,ts in [('B',[2133,2135,2137,2138,2141,2144,2178,2182,2184,2308,2311,2312,2314]),('A',[1874,1875.4,1877,1878.9,1882,1885,1913]),('C',[868.5,871.4,878,881]),('E',[1114.7,1115.5,1115.9,1116.7,1121,1123,1598,1599,1600,1601,1602,1603,1604,1605])]:
 for t,_,f in get(c,ts):
  a=perf_counter()
  r=e.read(f)
  print(c,t,' '.join(f"{k}={d['candidate'][0]}{round(d['score']*100)}"+('' if d['name'] else '?') for k,d in sorted(r.items())),round(1000*(perf_counter()-a),1))
