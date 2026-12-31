"""Verify selected compressed fragments and BGR samples against untouched original videos."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from time import perf_counter
import json
import sys
import cv2
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from vision.hd_samples import index_path,sample_path,SampleCapture
from vision.frames import SOURCES,DIR
D=ROOT/"work"/"duo_review"
SOURCE=json.loads((D/"hd_intervals_sources.json").read_text(encoding="utf-8"))
def test(c):
    start=perf_counter()
    o=json.loads(index_path(c).read_text(encoding="utf-8"))
    source=DIR/"hd"/o["source"]
    sample=sample_path(c)
    with source.open("rb") as f,sample.open("rb") as h:
        for rec in o["samples"]:
            f.seek(rec["source_offset"]);h.seek(rec["sample_offset"])
            orig=f.read(rec["size"])
            assert orig==h.read(rec["size"]) and sha256(orig).hexdigest()==rec["sha256"]
    intervals=o["requested"]
    rows=[(a,b)for part,a,b,label in SOURCE["raw"]if part==c]
    points=sorted({v for a,b in rows for v in (a,b)}|{round((a+b)/2,6) for a,b in intervals})
    a=cv2.VideoCapture(str(source),cv2.CAP_FFMPEG,[cv2.CAP_PROP_N_THREADS,4])
    b=SampleCapture(c)
    assert a.isOpened() and b.isOpened()
    errors=[]
    results=[]
    for i,t in enumerate(points):
        try:
            assert a.set(0,t*1000) and b.set(0,t*1000)
            ok,x=a.read()
            good,y=b.read()
            assert ok and good
            dif=cv2.norm(x,y,cv2.NORM_INF)
            if dif or a.get(0)!=b.get(0) or a.get(1)!=b.get(1):
                errors.append([t,a.get(0),b.get(0),a.get(1),b.get(1),dif])
            else:
                results.append(t)
        except Exception as exc:
            errors.append([t,str(exc)])
        if (i+1)%50==0:
            print(c,i+1,len(points),len(errors),errors[:1],round(perf_counter()-start,2),flush=True)
    holes=0
    for i,span in enumerate(intervals[1:],1):
        try:b.set(0,(span[0]+intervals[i-1][1])*500)
        except LookupError:holes+=1
        else:raise AssertionError("missing gap not blocked")
    a.release();b.release()
    return dict(code=c,intervals=len(intervals),requested=len(points),exact=len(results),errors=errors,verified_times=results,rejected_gaps=holes,
        matched_intervals=sum(any(lo<=t<=hi for t in results)for lo,hi in intervals),matched_gops=len(o["samples"]),bytes=o["bytes"],time=round(perf_counter()-start,2))

if __name__=="__main__":
    cv2.setNumThreads(1)
    with ThreadPoolExecutor(max_workers=4) as pool:
        reports=list(pool.map(test,SOURCES))
    for r in reports:print({k:v for k,v in r.items() if k!="verified_times"})
    p=D/"hd_pixels.json"
    if p.exists():p=D/"hd_pixels_recheck.json"
    with p.open("x",encoding="utf-8",newline="\n") as f:json.dump(reports,f,ensure_ascii=False,indent=2)
    assert all(r["matched_intervals"]==r["intervals"] and not r["errors"] for r in reports)

