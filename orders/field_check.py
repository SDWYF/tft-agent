"""Offline acceptance probe for user-provided training captures; never sends inputs."""
from __future__ import annotations
from pathlib import Path
import argparse
import json
from vision.frames import load
from .alignment import Aligner
from .board_vision import detect
from .gear_reader import GearReader
from .hud_reader import HudReader
from .hd_pieces import Refined480Reader
from .table import Arena
from .shop_reader import ShopReader
from .video_stream import gray
from .board_vision import Eyes

def inspect(path,readers=None):
    f=load(path)
    if f is None:raise ValueError("图片无法解码")
    frame,meta=Aligner().align(f)
    result=dict(file=path.name,size=[f.shape[1],f.shape[0]],alignment=meta,
                status="observe_only",actions=[],scope="训练场截图，模式规则与摄像机归属未核实")
    if frame is None:
        result["status"]="layout_unknown"
        return result
    if readers is None:readers={}
    for name,cls in (("hud",HudReader),("gear",GearReader),("faces",Refined480Reader),("eyes",Eyes),("arena",Arena)):
        if name not in readers:readers[name]=cls()
    arena=readers["arena"]
    result.update(hud=readers["hud"].read(frame),economy=readers["eyes"].economy(frame,gray(frame)),
                  appearance=readers["faces"].read(frame),inventory=readers["gear"].read(frame),
                  landmarks={p:arena.read(frame,p)["votes"] for p in arena.fixed})
    return result

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("captures",type=Path,nargs="+")
    cli.add_argument("--out",type=Path)
    args=cli.parse_args()
    readers={}
    rows=[inspect(p,readers) for p in args.captures]
    if args.out:
        args.out.parent.mkdir(parents=True,exist_ok=True)
        args.out.write_text(json.dumps(rows,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    for x in rows:
        h=x.get('hud',{})
        print(x["file"],x["size"],x["status"],x["alignment"]["reason"],h.get("round"),h.get("level"),h.get("count"),x.get("economy"),len(x.get("appearance",{})))
