"""Download pinned public research fixtures for offline inspection. No client interaction."""
import hashlib
import json
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import requests
from PIL import Image

base=Path(__file__).resolve().parent
refs=base.parents[1]/'research'/'projects'
repos={r["id"]:r for r in json.loads((refs/'index.json').read_text(encoding='utf-8'))['projects']}
repos['HexLens']={'source':'noahacgn/hexlens','commit':'f27a20d70027b20767b23c9651d20b1b3be3c53e','license':'MIT'}
jobs=[('TFT-Companion','src-tauri/tests/fixtures/augment_scan/'+f+'.jpg') for f in
      ['augments-2-1','augments-4-2-faint-header','augments-header-covered','board-after-pick']]
jobs+=[('TFT-Copilot','examples/'+f+'.png') for f in ('my_board','enemy_board','augments')]
jobs.append(('HexLens','docs/images/augment-overlay-preview.webp'))
def download(job):
    key,src=job
    origin=repos[key]
    uri=f"https://raw.githubusercontent.com/{origin['source']}/{origin['commit']}/{src}"
    path=base/key/src.split('/')[-1]
    path.parent.mkdir(exist_ok=True)
    if path.is_file():
        body=path.read_bytes()
    else:
        response=requests.get(uri,timeout=20)
        response.raise_for_status()
        body=response.content
    with Image.open(BytesIO(body)) as im:
        wh=im.size
        im.verify()
    lic=base/'HexLens'/'LICENSE.txt' if key=='HexLens' else next((refs/'snapshots'/key).glob('LICENSE*'))
    if not lic.is_file(): raise FileNotFoundError(lic)
    info={'path':path.relative_to(base).as_posix(),'origin':uri,'source_project':key,'repository_license':origin['license'],
          'source_license_path':lic.relative_to(base.parents[1]).as_posix(),
          'size':wh,'sha256':hashlib.sha256(body).hexdigest()}
    if expected and info['sha256']!=expected[info['path']]:
        raise ValueError('文件与已存指纹不同 '+str(path))
    if not path.exists():path.write_bytes(body)
    return info
if __name__=='__main__':
    manifest=base/'index.json'
    expected={x['path']:x['sha256'] for x in json.loads(manifest.read_text(encoding='utf-8'))} if manifest.exists() else {}
    with ThreadPoolExecutor(3) as pool:
        collected=list(pool.map(download,jobs))
    if not expected:
        manifest.write_text(json.dumps(collected,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print([(x['path'],x['size']) for x in collected])
