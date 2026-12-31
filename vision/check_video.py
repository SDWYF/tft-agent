"""Full local decode using the input timebase, plus two silent single-game remuxes."""
from frames import *
import subprocess
def run(args):
    return subprocess.run(args,encoding='utf-8',errors='strict',capture_output=True,check=True)
def check():
    rows=[]
    for part,stem in SOURCES.items():
        path=DIR/'sources'/(stem+'.mp4')
        meta=read(path.with_suffix('.json'))
        with path.open('rb') as f:assert hashlib.file_digest(f,'sha256').hexdigest()==meta['sha256']
        assert meta['archive']['download']==1 and [s['codec_type'] for s in meta['media']['streams']]==['video']
        r=run(['ffmpeg','-hide_banner','-v','error','-nostdin','-xerror','-threads','3','-i',str(path),'-map','0:v:0','-an','-fps_mode','passthrough','-enc_time_base:v','demux','-progress','pipe:1','-f','null','-'])
        x=dict(s.split('=',1) for s in r.stdout.splitlines() if '=' in s)
        rows.append(dict(source=stem,sha_verified=True,ok=r.returncode==0 and x.get('progress')=='end' and not r.stderr.strip(),count=int(x.get('frame','0')),span=x.get('out_time',''),error=r.stderr.strip()[:180]))
        print(rows[-1],flush=True)
    if not all(r['ok'] for r in rows):raise ValueError('decode errors: check before replacing the report')
    save(DIR/'decode.json',rows)
def clips():
    out=DIR/'games'
    out.mkdir(exist_ok=True)
    results=[]
    for part,label,start,stop in [('A','R1',182,1743),('E','T1',1002,3116)]:
        path=DIR/'sources'/(SOURCES[part]+'.mp4')
        dest=out/(label+'.mp4')
        if not dest.exists():
            cmd=['ffmpeg','-v','error','-nostdin','-n','-ss',str(start),'-to',str(stop),'-i',str(path),'-map','0:v:0','-c:v','copy','-an','-movflags','+faststart',str(dest)]
            run(cmd)
        desc=run(['ffprobe','-v','error','-show_entries','format=duration,size:stream=codec_type,codec_name,width,height','-of','json',str(dest)])
        ff=json.loads(desc.stdout)
        assert [v['codec_type'] for v in ff['streams']]==['video'] and abs(float(ff['format']['duration'])-(stop-start))<4
        with dest.open('rb') as fp:h=hashlib.file_digest(fp,'sha256').hexdigest()
        results.append(dict(group=label,source=path.name,start=start,end=stop,media=ff,sha256=h))
    save(out/'ranges.json',results)
if __name__=='__main__':
    if sys.argv[1]=='decode':check()
    elif sys.argv[1]=='clips':clips()
