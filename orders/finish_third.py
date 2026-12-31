"""Postprocess local normal04 footage and verify the saved video. No game access."""

import json
import subprocess
from .finish_normal import ROOT, main as mux
from .session_paths import session_path

D = session_path("normal04")
OUT = ROOT / "outputs/普通匹配第三局"
TITLE = "云顶之弈·普通匹配第三名·完整实录"
MOVIE = OUT / (TITLE + ".mp4")
# 156s is a checked IDR about five seconds before accepting the match.
CUT = 156
NAMES = {
    "0": "匹配成功与加载",
    "1-1": "梅尔开局 · 全黄金强化",
    "2-1": "千刀万剐 · 迅击鼓手",
    "2-2": "芸阿娜升星",
    "2-4": "第一轮选秀",
    "2-7": "石甲虫与散件",
    "3-2": "刷新强化 · 盔甲架",
    "3-4": "第二轮选秀",
    "3-5": "升七补巴德",
    "3-6": "凯尔解锁与五迅击",
    "3-7": "狼群战利品",
    "4-1": "装备锻造器与十连胜",
    "4-2": "升八与十一连胜",
    "4-3": "连胜中断",
    "4-5": "蕾欧娜补前排",
    "4-6": "巴德两星与希瓦娜",
    "4-7": "进入前四",
    "5-1": "升九补芮尔",
    "5-3": "泽丽上场",
    "5-4": "三人选秀",
    "5-5": "满席与锁店",
    "5-6": "芮尔、凯尔升星",
    "5-7": "泽丽升星与巨龙",
    "6-1": "六血最后一战",
    "6-2": "第三名结算",
}


def verify():
    progress = OUT / "全片解码.json"
    if progress.exists():
        old = json.loads(progress.read_text(encoding="utf-8"))
        if (
            old.get("exit_code") == 0
            and progress.stat().st_mtime >= MOVIE.stat().st_mtime
        ):
            return
    p = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-xerror",
            "-progress",
            "pipe:1",
            "-threads",
            "6",
            "-i",
            str(MOVIE),
            "-map",
            "0:v:0",
            "-map",
            "0:a:0",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    status = dict(x.split("=", 1) for x in p.stdout.splitlines() if "=" in x)
    progress.write_text(
        json.dumps(
            dict(exit_code=p.returncode, status=status, errors=p.stderr),
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    p.check_returncode()
    assert (
        status["progress"] == "end" and int(status["frame"]) == 61860 and not p.stderr
    )
    print("解码结束", status["frame"])


if __name__ == "__main__":
    mux(D, MOVIE, trim=CUT, names=NAMES, title=TITLE)
    verify()
