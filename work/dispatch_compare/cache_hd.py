"""Preserve the original timeline with compact, GOP-aligned fragmented MP4s."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from bisect import bisect_right
from hashlib import sha256
import json,sys,struct
import cv2

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from vision.frames import SOURCES,DIR
W=ROOT/"work"/"duo_review"
CACHE=DIR/"hd_samples"

def native(c):
    return DIR/"hd"/(SOURCES[c]+"_1080p.mp4")

def video(path):
    return cv2.VideoCapture(str(path),cv2.CAP_FFMPEG,[cv2.CAP_PROP_N_THREADS,3])

def metadata(path):
    cap=video(path)
    try:
        assert cap.isOpened(),path
        return dict(fps=cap.get(5),count=int(cap.get(7)),width=int(cap.get(3)),height=int(cap.get(4)))
    finally:
        cap.release()

def block(f,typ):
    h=f.read(8)
    size,t=struct.unpack(">I4s",h)
    assert t==typ and size>8,(typ,t,size)
    return h+f.read(size-8)

def pack(c):
    d=CACHE/c
    d.mkdir(exist_ok=True,parents=True)
    out=d/"gops.mp4"
    index=d/"index.json"
    intervals=json.loads((W/"hd_intervals.json").read_text(encoding="utf-8"))[c]
    orig=native(c)
    if index.exists():
        o=json.loads(index.read_text(encoding="utf-8"))
        assert o["requested"]==intervals and o["bytes"]==out.stat().st_size
        return o
    info=metadata(orig)
    samples=[]
    h=sha256()
    with orig.open("rb") as f:
        header=block(f,b"ftyp")+block(f,b"moov")
        sidx=bytearray(block(f,b"sidx"))
        assert sidx[8]==1
        unit=struct.unpack_from(">I",sidx,16)[0]
        assert unit==16000 and int.from_bytes(sidx[28:36],"big")==0
        total=struct.unpack_from(">H",sidx,38)[0]
        assert len(sidx)==40+12*total
        clock=[0]
        ptr=[f.tell()]
        for n in range(total):
            num,duration,sap=struct.unpack_from(">III",sidx,40+n*12)
            assert num<2**31 and duration>0 and sap>>31
            ptr.append(ptr[-1]+num)
            clock.append(clock[-1]+duration)
        assert ptr[-1]==orig.stat().st_size
        take={0,total-1}
        for lo,hi in intervals:
            # OpenCV seeks to target minus 16 frames and decodes forward.
            a=max(0,bisect_right(clock,(lo-.75)*unit)-1)
            b=min(total,bisect_right(clock,(hi+.50)*unit))
            take.update(range(a,b))
        for n in range(total):
            if n not in take:struct.pack_into(">I",sidx,40+n*12,8)
        keep=[]
        with out.open("xb") as dst:
            dst.write(header+sidx);h.update(header+sidx)
            for n in range(total):
                if n not in take:
                    data=struct.pack(">I4s",8,b"free")
                else:
                    f.seek(ptr[n]);data=f.read(ptr[n+1]-ptr[n])
                    assert data[4:8]==b"moof" and data[struct.unpack_from(">I",data)[0]+4:struct.unpack_from(">I",data)[0]+8]==b"mdat"
                    off=data.index(b"trun")+4
                    flags,count,initial,first=struct.unpack_from(">IIII",data,off)
                    assert flags==0xb05 and first==0x2000000
                    samples.append(dict(gop=n,pts_tick=clock[n],dur_tick=clock[n+1]-clock[n],
                        source_offset=ptr[n],sample_offset=dst.tell(),size=len(data),frames=count,sha256=sha256(data).hexdigest()))
                    if keep and keep[-1][1]==clock[n]/unit:
                        keep[-1][1]=clock[n+1]/unit
                    else:
                        keep.append([clock[n]/unit,clock[n+1]/unit])
                dst.write(data);h.update(data)
    assert info==metadata(out),(c,info,metadata(out))
    record=dict(schema="tft-s19-hd-gop-v1",code=c,file=out.name,bytes=out.stat().st_size,
        sha256=h.hexdigest(),source=orig.name,source_bytes=orig.stat().st_size,
        ticks_per_second=unit,gops=total,stored_gops=len(samples),requested=intervals,saved_gop_ranges=keep,
        **info,samples=samples)
    with index.open("x",encoding="utf-8",newline="\n") as sink:
        json.dump(record,sink,ensure_ascii=False,indent=2);sink.write("\n")
    return record

def main():
    with ThreadPoolExecutor(max_workers=2) as pool:
        for o in pool.map(pack,SOURCES):
            print(o['code'],o['bytes'],o['stored_gops'],len(o['saved_gop_ranges']),o['fps'])

if __name__=="__main__":
    main()

