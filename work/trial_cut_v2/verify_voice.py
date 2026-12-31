import os,torch,json,sys
from pathlib import Path
os.environ["HF_HUB_OFFLINE"]="1"
from qwen_asr import Qwen3ASRModel
model=Qwen3ASRModel.from_pretrained('local/models/Qwen3-ASR-1.7B',dtype=torch.bfloat16,device_map='cuda:0',max_inference_batch_size=4,max_new_tokens=210)
ls=sorted(Path(sys.argv[1] if len(sys.argv)>1 else 'voice').glob('*.wav'))
res=model.transcribe(audio=[str(x) for x in ls],language=['Chinese']*len(ls))
logs={p.stem:x.text for p,x in zip(ls,res)}
print(logs);Path('语音复核.json').write_text(json.dumps(logs,ensure_ascii=False,indent=2),encoding='utf-8')