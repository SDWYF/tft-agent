"""Preserve source recording, mux one game and validate both tracks."""

import subprocess
import json
from pathlib import Path
from .finish_normal import main as mux
from .session_paths import session_path

SRC = session_path("normal06")
OUT = Path(__file__).resolve().parents[1] / "outputs/普通匹配第五局"
MOVIE = OUT / "云顶之弈·七心之钢·第四名完整实录.mp4"
if __name__ == "__main__":
    names = {
        "0": "单人普通匹配与加载",
        "1-1": "开局机制",
        "1-3": "双凯隐开局",
        "2-1": "刷新强化拿到一枝独秀",
        "2-3": "输入中断与恢复",
        "2-5": "升五并合成鬼索",
        "2-6": "伊泽瑞尔二星",
        "3-1": "合成无尽",
        "3-2": "选择八级免费刷新，升六",
        "3-5": "卢锡安二星与薄暮法袍",
        "3-7": "一次升七",
        "4-1": "前排补狂徒",
        "4-2": "英勇福袋与八级连续搜牌",
        "4-3": "换永恩、卖闲牌",
        "4-5": "五心之钢登场",
        "4-6": "永恩和奎桑提二星",
        "4-7": "厄斐琉斯到店",
        "5-1": "五费主力接装",
        "5-2": "补蕾欧娜和永恩装备",
        "5-3": "锻造器与最后一张拉露恩",
        "5-5": "七心之钢登场",
        "5-6": "决胜轮与第四名结算",
    }
    mux(
        directory=SRC,
        dest=MOVIE,
        names=names,
        title="云顶之弈 · 七心之钢 · 普通匹配第四名",
    )
    q = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-xerror",
            "-progress",
            "pipe:1",
            "-threads",
            "4",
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
        encoding="utf-8",
        errors="replace",
    )
    s = dict(line.split("=", 1) for line in q.stdout.splitlines() if "=" in line)
    stats = dict(
        exit=q.returncode,
        frames=int(s.get("frame", 0)),
        time=s.get("out_time"),
        complete=s.get("progress") == "end",
        errors=q.stderr[-500:],
    )
    (OUT / "全片解码.json").write_text(
        json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(stats)
    assert (
        stats["complete"]
        and not stats["exit"]
        and stats["frames"]
        == json.loads((SRC / "game.json").read_text(encoding="utf-8"))["frames"]
    )
