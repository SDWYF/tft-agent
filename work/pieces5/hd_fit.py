from orders.hd_pieces import *
from vision.frames import ROOT
from collections import Counter
from time import perf_counter
import pickle
def cache(c):
    p=ROOT/'work/pieces5'/('hd'+c+'.pkl')
    if p.is_file():
        with p.open('rb') as f:return pickle.load(f)
    samples=[]
    items={t:label for code,ts,label in evaluation_cases() if code==c for t in ts}
    for t,pos,f in get_hd(c,sorted(items)):
        label=items[t]
        loc,off=hd_detect(f)
        samples.append((c,t,label,{k:(native_texture(f,x,y,PAD),x,y) for k,(x,y) in loc.items()}))
    with p.open('xb') as f:pickle.dump(samples,f,protocol=5)
    return samples
def blur(patch,sigma):
    return tuple(cv2.GaussianBlur(a,(0,0),sigma) for a in patch) if sigma else patch
def trial(samples,reader,sigma):
    start=perf_counter()
    lib=[blur(p,sigma) for p in reader.patches]
    co=Counter();ab=[]
    for c,t,label,item in samples:
        named={}
        for key,(patch,x,y) in item.items():
            a,e=blur(patch,sigma)
            scores=Counter()
            for (_,_,k,n,h),(ua,ue) in zip(reader.sources,lib):
                if key in BENCH and k in BENCH and abs(y-h)>4:continue
                r=cv2.matchTemplate(a,ua,cv2.TM_CCOEFF_NORMED)
                z=cv2.matchTemplate(e,ue,cv2.TM_CCOEFF_NORMED)
                scores[n]=max(scores[n],float(.5*(r+z).max()))
            (n,best),(_,second)=scores.most_common(2)
            if best>=.58 and best-second>=.10:
                named[key]=n
                co['ok' if n==label.get(key) else 'bad']+=1
            else:ab.append((t,key,n,round(best,2),round(best-second,2)))
        co['full']+=named==label
    print(sigma,co,round(perf_counter()-start,2),ab[:4],flush=True)
if __name__=='__main__':
    samples=cache('E')
    reader=HDPieceReader("E")
    for sigma in [0,1.2,2,3]:trial(samples,reader,sigma)