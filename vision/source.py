"""Read public Bilibili metadata and preview tiles. Explicit public offline permission required for video cache."""
from pathlib import Path
import os, sys, requests, datetime as dt, json, subprocess, re, hashlib
ROOT=Path(__file__).resolve().parents[1]
TEMP=ROOT/'work'/'bili'
BASE=ROOT/'data'/'vision_s19'
TEMP.mkdir(parents=True,exist_ok=True)
BASE.mkdir(parents=True,exist_ok=True)
HEAD={'Origin':'https://www.bilibili.com','Referer':'https://www.bilibili.com/','User-Agent':'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36'}
s=requests.Session()
s.trust_env=False
s.headers.update(HEAD)

def save(f,x):
    f.parent.mkdir(exist_ok=True,parents=True)
    f.write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def api(path,**p):
    r=s.get('https://api.bilibili.com/x/'+path,params=p,timeout=14)
    if r.status_code!=200:raise RuntimeError('HTTP '+str(r.status_code))
    j=r.json()
    if j['code']:raise RuntimeError(j['code'])
    return j['data']
def meta(bv,p):
    q=api('web-interface/view',bvid=bv)
    page=q['pages'][p-1]
    assert page['page']==p and q['bvid']==bv
    m=dict(bvid=bv,url=f'https://www.bilibili.com/video/{bv}/?p={p}',title=q['title'],uploader=q['owner']['name'],published=dt.datetime.fromtimestamp(q['pubdate']).astimezone().isoformat(),page=p,cid=page['cid'],part=page['part'],duration=page['duration'],archive={k:q['rights'].get(k) for k in ['download','no_reprint','movie','pay','ugc_pay','arc_pay']},checked=dt.datetime.now().astimezone().isoformat(timespec='seconds'))
    save(TEMP/f'{bv}_{p}.json',m)
    return m
def preview(m,step=120):
    from PIL import Image,ImageDraw
    from io import BytesIO
    j=api('player/videoshot',bvid=m['bvid'],cid=m['cid'],index=1)
    nx,ny,w,h=[j[k] for k in ['img_x_len','img_y_len','img_x_size','img_y_size']]
    tt=j['index'][1:]
    pts=list(range(34,m['duration'],step))
    canvas=Image.new('RGB',(5*280,((len(pts)+4)//5)*176))
    draw=ImageDraw.Draw(canvas)
    prev=None
    for k,t in enumerate(pts):
        idx=min(range(len(tt)),key=lambda i:abs(tt[i]-t))
        bucket,cell=divmod(idx,nx*ny)
        if bucket!=prev:
            u=j['image'][bucket]
            u='https:'+u if u.startswith('//') else u
            r=s.get(u,timeout=25)
            if not r.ok: raise RuntimeError('preview '+str(r.status_code))
            im=Image.open(BytesIO(r.content))
            prev=bucket
        x=cell%nx*w
        y=cell//nx*h
        region=im.crop((x,y,x+w,y+h))
        region.thumbnail((280,158))
        a,b=k%5*280,k//5*176
        canvas.paste(region,(a,b))
        draw.text((a+4,b+158),str(tt[idx])+' s',fill='#FFFFFF')
    path=TEMP/f"{m['bvid']}_{m['page']}.jpg"
    canvas.save(path,quality=90)
    print(path)
def fetch_silent(m,v):
    import time
    play=api('player/playurl',bvid=m['bvid'],cid=m['cid'],qn=80,fnval=16,fourk=1)
    stream=max((r for r in play['dash']['video'] if r['codecs'].startswith('avc') and r['mimeType']=='video/mp4'),key=lambda r:r['height'])
    if abs(float(play['dash']['duration'])-m['duration'])>4: raise ValueError('duration mismatch')
    urls=[stream['baseUrl']]+(stream.get('backupUrl') or [])
    tmp=TEMP/(v.stem+'_'+str(m['cid'])+'_'+str(stream['id'])+'.partial')
    started=time.monotonic()
    last=0
    total=None
    for attempt in range(5):
        cursor=tmp.stat().st_size if tmp.exists() else 0
        try:
            with s.get(urls[attempt%len(urls)],headers={'Range':f'bytes={cursor}-'},stream=True,timeout=(6,20)) as response:
                match=re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)',response.headers.get('Content-Range',''))
                if response.status_code!=206 or not match or int(match[1])!=cursor:
                    print('HTTP',response.status_code,flush=True)
                    continue
                if total and total!=int(match[3]):raise ValueError('size changed')
                total=int(match[3])
                with tmp.open('ab') as out:
                    for buf in response.iter_content(256*1024):
                        out.write(buf)
                        acquired=out.tell()
                        if acquired-last>40*1024*1024:
                            last=acquired
                            print(v.stem,f'{100*acquired/total:.1f}%',flush=True)
                        elapsed=time.monotonic()-started
                        if (acquired-cursor)/8_388_608>elapsed:time.sleep(min(.2,(acquired-cursor)/8_388_608-elapsed))
            if tmp.stat().st_size==total:
                tmp.rename(v)
                return
        except requests.RequestException as exc:
            print(type(exc).__name__,flush=True)
    raise RuntimeError('public video stream unavailable')

def cache(m,method='ytdlp'):
    if m['archive']['download']!=1 or any(m['archive'].get(v) for v in ['movie','pay','ugc_pay','arc_pay']):raise RuntimeError('unavailable for offline cache')
    v=BASE/'sources'/f"{m['bvid']}_p{m['page']}.mp4"
    v.parent.mkdir(exist_ok=True,parents=True)
    args=[r'yt-dlp','--ignore-config','--encoding','utf-8','--no-update','--no-playlist','--cache-dir',r'local/cache','--proxy','','--add-header','Origin:https://www.bilibili.com','--add-header','Referer:https://www.bilibili.com/','--socket-timeout','20','--retries','2']
    def call(extra):
        p=subprocess.run(args+extra+[m['url']],capture_output=True,env={**os.environ,'TEMP':str(TEMP),'TMP':str(TEMP)})
        output=(p.stdout+p.stderr).decode('utf-8',errors='backslashreplace')
        if p.returncode: raise RuntimeError(re.sub('https?://[^ ]+','[URL]',output)[-390:])
        return output
    formats=call(['--skip-download','-F'])
    print([u[:65] for u in formats.splitlines() if 'video only' in u],flush=True)
    if not v.is_file() and method=='dash':
        fetch_silent(m,v)
    elif not v.is_file():
        call(['-f','bv[ext=mp4][vcodec^=avc][acodec=none]','--quiet','--no-overwrites','--limit-rate','7M','--paths','temp:'+str(TEMP),'-o',str(v)])
    out=subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration,size:stream=codec_type,codec_name,width,height,avg_frame_rate','-of','json',str(v)])
    ff=json.loads(out.decode('utf-8'))
    if len(ff['streams'])!=1 or ff['streams'][0]['codec_type']!='video' or abs(float(ff['format']['duration'])-m['duration'])>3: raise ValueError('unexpected stream metadata')
    m['media']=ff
    with v.open('rb') as inp:m['sha256']=hashlib.file_digest(inp,'sha256').hexdigest()
    save(v.with_suffix('.json'),m)
    print(v.name,ff,m['sha256'][:12])
if __name__=='__main__':
    op,bv,part=sys.argv[1:]
    if not re.fullmatch('BV[A-Za-z0-9]{10}',bv):raise ValueError('bad BV')
    m=meta(bv,int(part))
    print(m,flush=True)
    if op=='preview':preview(m)
    if op=='cache':cache(m)
    if op=='dash':cache(m,'dash')
