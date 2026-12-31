"""Read native fragmented MP4s. Keep the AVC packet bytes unchanged."""
from pathlib import Path
import struct
from collections import Counter
import json,math,sys
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from vision.frames import SOURCES,DIR
import cv2,subprocess,numpy as np
def media(c):
 return DIR/"hd"/(SOURCES[c]+"_1080p.mp4")
def capture(c):
 return cv2.VideoCapture(str(media(c)),cv2.CAP_FFMPEG,[cv2.CAP_PROP_N_THREADS,3])
def packet_data(c):
 p=ROOT/"work/dispatch_compare"/(c+"_pts.npy")
 if not p.is_file():
  b=subprocess.check_output(["ffprobe","-loglevel","error","-select_streams","v:0","-show_entries","packet=pts,dts","-of","csv=p=0",str(media(c))])
  np.save(p,np.fromstring(b.replace(b",",b" "),dtype=np.int64,sep=" ").reshape(-1,2))
 return np.load(p)

def scan(c):
 f=media(c).open("rb")
 g=[]
 init=b""
 raw=0
 while h:=f.read(8):
  n,k=struct.unpack(">I4s",h)
  if k in (b"ftyp",b"moov"): init+=h+f.read(n-8);continue
  if k!=b'moof':f.seek(n-8,1);continue
  offset=f.tell()-8
  b=f.read(n-8);off=b.index(b'trun')+4;tf=b.index(b'tfdt')+4;dt=struct.unpack_from(">Q",b,tf+4)[0];base=dt
  flag,num,start,first=struct.unpack_from(">IIII",b,off)
  assert flag==0xb05 and first==0x2000000
  t=[]
  for j in range(num):
   dur,size,rest=struct.unpack_from(">III",b,off+16+j*12)
   t.append(dt+rest);dt+=dur
  m,typ=struct.unpack(">I4s",f.read(8));assert typ==b'mdat';f.seek(m-8,1)
  assert min(t)==t[0]
  g.append(dict(pts=sorted(t),raw=raw,pos=offset,size=n+m,tfdt=tf+12,dts=base))
  raw+=num
 f.close()
 cap=capture(c)
 fps=cap.get(5);total=int(cap.get(7))
 cap.release()
 data=packet_data(c);assert len(data)==raw
 for x in g:
  slab=data[x['raw']:x['raw']+len(x["pts"])]
  x["pts"]=sorted((slab[:,0]-data[0,0]).tolist())
  x["dts"]=int(slab[0,1]-data[0,0])
 return init,g,fps,total

