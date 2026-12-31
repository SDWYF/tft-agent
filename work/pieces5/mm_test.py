from work.pieces5.probe import *
from orders.visual_memory import *
from orders.board_vision import Eyes,gray
e=Eyes()
for c,a,b,ts in [('B',2136.8,2138.5,[2138.7,2140.7,2142.7,2144.7,2146.1]),('E',1114.6,1117,[1115.93,1116.77,1122.7,1123.7,1124.7]),('A',1876.5,1878.4,[1879.3,1880.9,1882.5,1884.1,1885.7]),('B',2308.6,2310,[2311.3,2312.3,2313.3,2314.3])]:
 m=GameMemory()
 for t,f in seq(c,a,b,2):
  hint=e.probe(f);row=e.economy(f,gray(f))
  p=m.observe(f,t,round_id=hint["round"],phase="prepare" if hint["phase"].startswith("prepare") else "unknown",own_board=True,**row)
  if p:print(c,p)
 for t,_,f in get(c,ts):
  print(c,t,m.suggest(f))
