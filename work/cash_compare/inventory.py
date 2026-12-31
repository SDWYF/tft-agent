from pathlib import Path
from collections import defaultdict,Counter
import os,stat
EXTENSIONS={'.mp4','.mkv','.flv','.mov','.avi','.wmv','.rmvb','.rm','.m4v','.webm','.ts','.m2ts','.mpeg','.mpg','.m4s','.vob','.asf','.ogv','.3gp','.part'}
paths=[];large=[];links=[]
for x,dirs,files in os.walk("."):
 for name in dirs.copy():
  p=Path(x)/name
  if p.is_junction() or p.is_symlink():
   links.append(p)
   dirs.remove(name)
 for name in files:
  p=Path(x)/name
  if p.is_symlink():links.append(p);continue
  st=p.stat()
  if p.suffix.lower() in EXTENSIONS:paths.append((st.st_size,p,st.st_nlink,st.st_ino))
  elif st.st_size>300000000:large.append((st.st_size,p))
paths.sort(reverse=True)

import hashlib,subprocess,json
from datetime import datetime
def read(p):return json.loads(p.read_text(encoding="utf-8"))
clips={r["group"]:r for r in read(Path("data/vision_s19/games/ranges.json"))}
rows=[]
for size,p,n,ino in paths:
    if p.suffix.lower() not in (".mp4",".mkv"): continue
    info=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_entries","stream=codec_type,width,height:format=duration","-of","json",str(p)]))
    meta=p.with_suffix('.json')
    item=read(meta) if meta.is_file() else clips.get(p.stem,{})
    with p.open("rb") as f:
        digest=hashlib.file_digest(f,"sha256").hexdigest()
    wav=p.with_suffix(".wav")
    row=dict(path=p.as_posix(),size=size,links=n,inode=str(ino),sha256=digest,duration=float(info['format']['duration']),streams=info['streams'],source_id=item.get("bvid"),page=item.get("page"),source=item.get("source"),closed=item.get("closed"),sha256_matches=(digest==item["sha256"])if item.get("sha256") else None,wav_bytes=wav.stat().st_size if wav.is_file() else 0)
    if p.parts[0]=='data':
        row.update(category="高清配对资料" if p.parent.name=="hd" else "回放片段" if p.parent.name=="games" else "低清标定资料",
            reason="保留，vision/hd_frames.py 的 paired 与 orders/hd_pieces.py 需要 A/B/C/E 同时保有两种分辨率" if p.parent.name!="games" else "保留，orders/reaction_truth.py、normal_probe.py、observation_clock.py 依赖原片段时间戳")
    elif p.parts[0]=="outputs":row.update(category="交付",reason="保留，独立成片")
    elif p.stem in ("game","trial_b"):row.update(category="原录",reason="保留，核查来源、原声同步和回放测试需要")
    elif row["closed"] and n==1 and row["duration"]<10:row.update(category="试录",reason="短时录音画面探测，未发现程序读取，可交主控复核清理")
    else:row.update(category="待核",reason="保留")
    rows.append(row)
def stats(group):
    return {key:sum(r['size'] for r in rows if r[group]==key)for key in sorted({r[group] for r in rows})}
out=Path("outputs/双局对照复盘")
out.mkdir(exist_ok=True,parents=True)
data=dict(checked=datetime.now().isoformat(timespec="seconds"),video_count=len(rows),bytes_by_class=stats("category"),
          distinct_hashes=len({r["sha256"]for r in rows}),distinct_files=len({r["inode"]for r in rows}),skipped_links=list(map(str,links)),
          candidates=[r["path"]for r in rows if r["category"]=="试录"],rows=rows)
(out/"录像盘点.json").write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
print({k:v for k,v in data.items()if k!="rows"})
print([r["path"]for r in rows if r.get("sha256_matches") is False])

