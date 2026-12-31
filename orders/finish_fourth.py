"""Package only the finished normal05c match and its synchronized game audio."""

from pathlib import Path
import json
import subprocess
from .finish_normal import main as mux
from .session_paths import session_path

HERE = Path(__file__).resolve().parents[1]
D = session_path("normal05c")
OUT = HERE / "outputs" / "普通匹配第四局"
TITLE = "云顶之弈 · 普通匹配第七名 · 三轮阵容预测实测"
MOVIE = OUT / "云顶之弈·普通匹配第七名·完整实录.mp4"
NAMES = {
    "0": "普通匹配 · 接受对局",
    "1-1": "开局机制",
    "1-2": "初始弈子与战利品",
    "1-3": "补雷克顿",
    "1-4": "三海之歌",
    "2-1": "后期收益 · 留对子",
    "2-2": "两星佐伊与朔极之矛",
    "2-3": "辛德拉对子",
    "2-4": "第一轮选秀",
    "2-5": "五人口 · 辛德拉登场",
    "2-6": "拉克丝两星",
    "2-7": "石甲虫与边角法球",
    "3-1": "回扫法球",
    "3-2": "刷新强化 · 弈子配送与两星辛德拉",
    "3-3": "六人口 · 回收闲牌到五十金",
    "3-4": "第二轮选秀",
    "3-5": "批量升七",
    "3-6": "找对子稳前排",
    "3-7": "野怪掉落 · 解锁艾希",
    "4-1": "五海之歌 · 购买经验",
    "4-2": "八人口 · Drop II 与扎克",
    "4-3": "替换前排 · 剩三血",
    "4-4": "第三轮选秀",
    "4-5": "雷克顿两星 · 最后一战与第七名结算",
}


def main():
    mux(directory=D, dest=MOVIE, names=NAMES, title=TITLE)
    p = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-v",
            "error",
            "-nostdin",
            "-xerror",
            "-progress",
            "pipe:1",
            "-threads",
            "5",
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
    stats = dict(line.split("=", 1) for line in p.stdout.splitlines() if "=" in line)
    info = dict(
        exit_code=p.returncode,
        frames=int(stats.get("frame", 0)),
        time=stats.get("out_time"),
        complete=stats.get("progress") == "end",
        errors=p.stderr[-1200:],
    )
    (OUT / "全片解码.json").write_text(
        json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(info)
    assert info["complete"] and info["exit_code"] == 0
    assert (
        info["frames"]
        == json.loads((D / "game.json").read_text(encoding="utf-8"))["frames"]
    )


if __name__ == "__main__":
    main()
