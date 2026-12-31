"""Select full-resolution frames offline. Review sheets are independent of model inputs."""
from pathlib import Path
import json,sys,cv2,numpy as np,hashlib
ROOT=Path(__file__).resolve().parents[1]
DIR=ROOT/'data'/'vision_s19'
TMP=ROOT/'work'/'bili'
SOURCES={'A':'BV14U1fzCEnx_p1','B':'BV14U1fzCEnx_p2','C':'BV14U1fzCEnx_p3','E':'BV1e91ZzHEHi_p2'}
cv2.setNumThreads(1)
def save(path,obj):path.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def read(p):return json.loads(p.read_text(encoding='utf-8'))
def img(path,f):
    path.parent.mkdir(exist_ok=True,parents=True)
    cv2.imencode(path.suffix,f,[cv2.IMWRITE_JPEG_QUALITY,94] if path.suffix=='.jpg' else [cv2.IMWRITE_PNG_COMPRESSION,3])[1].tofile(str(path))
def load(p):return cv2.imdecode(np.fromfile(str(p),np.uint8),cv2.IMREAD_COLOR)
def get(code,times):
    v=DIR/'sources'/(SOURCES[code]+'.mp4')
    cap=cv2.VideoCapture(str(v))
    if not cap.isOpened():raise RuntimeError(str(v))
    for t in times:
        cap.set(cv2.CAP_PROP_POS_MSEC,1000*t)
        ok,frame=cap.read()
        if not ok:raise RuntimeError((code,t))
        pos=cap.get(cv2.CAP_PROP_POS_MSEC)/1000
        if abs(pos-t)>0.15:raise ValueError((code,t,pos))
        yield t,pos,frame
    cap.release()
def sheet(code,times,kind='stage',columns=5,width=225):
    count=len(times)
    height=44 if kind=='stage' else int(width*9/16)+18
    grid=np.full(((count+columns-1)//columns*height,columns*width,3),20,np.uint8)
    for i,(sec,actual,f) in enumerate(get(code,times)):
        x,y=i%columns*width,i//columns*height
        h,w=f.shape[:2]
        if kind=='stage':
            a=cv2.resize(f[:int(h*.06),int(w*.38):int(w*.48)],(89,28))
            b=cv2.resize(f[int(h*.807):int(h*.86),int(w*.147):int(w*.23)],(70,25))
            grid[y:y+28,x:x+89]=a
            grid[y:y+25,x+96:x+166]=b
            cv2.rectangle(grid,(x+175,y),(x+width-6,y+25),f[h//2,w//2].tolist(),-1)
        else:
            grid[y:y+height-18,x:x+width]=cv2.resize(f,(width,height-18),interpolation=cv2.INTER_AREA)
        cv2.putText(grid,f'{code} {sec}',(x+5,y+height-4),cv2.FONT_HERSHEY_SIMPLEX,.44,(200,240,250),1,cv2.LINE_AA)
    img(TMP/f'{code}_{kind}{times[0]}.jpg',grid)
def freeze():
    specs=read(Path(__file__).with_name('selection.json'))
    dest=DIR/'frames'
    rows=[]
    for group,spec in specs.items():
        code=spec['part']
        for slot,(t,actual,frame) in enumerate(get(code,spec['times'])):
            label=spec['ids'][slot]
            fd=dest/(label+'.png')
            if fd.exists() and not np.array_equal(load(fd),frame):raise ValueError('already exists, different pixels '+label)
            if not fd.exists():img(fd,frame)
            src=read(DIR/'sources'/(SOURCES[code]+'.json'))
            rows.append(dict(id=label,group=group,part=code,source=SOURCES[code],time_s=t,actual_s=round(actual,4),url=src['url']+'&t='+str(int(t)),width=frame.shape[1],height=frame.shape[0],sha256=hashlib.sha256(fd.read_bytes()).hexdigest()))
    if len(set(r['id'] for r in rows))!=len(rows) or len(set(r['sha256'] for r in rows))!=len(rows):raise ValueError('duplicates')
    save(DIR/'frames.json',rows)
    print(len(rows),'unique frames')
if __name__=='__main__':
    if sys.argv[1]=='freeze':freeze()
    else:
        for c in sys.argv[1]:
            if len(sys.argv)==2:sheet(c,list(range(15,3599,45)),columns=6,width=186)
            else:sheet(c,[int(t) for t in sys.argv[2:]],'full',columns=4,width=259)
