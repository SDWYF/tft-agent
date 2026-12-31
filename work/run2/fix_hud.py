"""Offline corrections for the five HUD intervals. Default: artwork + plan only.

No input media is accessed unless --publish is requested after the recorder closes.
"""

from __future__ import annotations

import argparse
import ast
from functools import lru_cache
import json
from pathlib import Path
import re
import subprocess
import uuid

from PIL import Image, ImageDraw, ImageFont

D = Path(__file__).resolve().parent
ROOT = D.parents[1]
OUT = ROOT / "outputs" / "第二局实录"
ART = D / "hud_fix"
SOURCE = OUT / "发条鸟的试炼·第二局完整实录.mp4"
DEST = OUT / "发条鸟的试炼·发布版.mp4"
CUT, PAD = 8.0, 0.2
X, Y, W, H = 14, 15, 455, 185

# Restrict edits to the specific inaccurate detail strings, never a global item replacement.
EDITS = {
    ("2-1", "从两侧空地横穿，拿狂徒铠甲给二星安妮。升级后就能补上辛德拉。"): (
        "从两侧横穿捡金币，安妮拿日炎斗篷，升级补辛德拉。",
        1,
    ),
    ("2-1", "靠后半格绕开塔里克，安妮同时拿狂徒铠甲和石像鬼石板甲。"): (
        "绕开塔里克，安妮装备日炎斗篷和石像鬼石板甲。",
        4,
    ),
    ("2-6", "两件锁子甲合棘刺背心给安妮。大棒和拳套合珠光护手给辛德拉。"): (
        "给安妮补第二件石像鬼石板甲，至此前排三件装备齐了。辛德拉用大棒和拳套合珠光护手。",
        5,
    ),
    ("2-9", "穿过中心金币，核对拆下来的三件装备。扎克拿双抗，安妮保留一件狂徒。"): (
        "沿中线走过金币堆，核对安妮身上刚拆下来的三件装备。双石像鬼交给扎克，日炎留给安妮。",
        1,
    ),
}


def renderer():
    # Reuse only the renderer and font functions. Never import the live overlay
    # or any window/game modules, or write to the live commentary cache.
    raw = (ROOT / "orders/story_panel.py").read_text(encoding="utf-8")
    tree = ast.parse(raw)
    defs = [
        n
        for n in tree.body
        if isinstance(n, ast.FunctionDef) and n.name in ("render", "font")
    ]
    if len(defs) != 2 or "W,H=606,246" not in raw or "SCALE=2" not in raw:
        raise RuntimeError("原解说板尺寸或渲染接口有变化，请重新核对")
    env = dict(
        lru_cache=lru_cache,
        Image=Image,
        ImageDraw=ImageDraw,
        ImageFont=ImageFont,
        re=re,
        W=606,
        H=246,
        SCALE=2,
    )
    exec(compile(ast.Module(body=defs, type_ignores=[]), "story_panel.py", "exec"), env)
    return env["render"], env["font"]


def read_log():
    meta = json.loads((D / "trial_b.json").read_text(encoding="utf-8"))
    if meta.get("fps") != 30 or meta.get("tag") != "trial_b":
        raise RuntimeError("时间基准与第二局录制不符")
    raw = (D / "captions.jsonl").read_bytes()
    if not meta.get("closed") and not raw.endswith(b"\n"):
        raw = raw.rpartition(b"\n")[0]
    rows = [
        json.loads(line.decode("utf-8")) for line in raw.splitlines() if line.strip()
    ]
    return meta, rows


def intervals(meta, rows):
    origin = meta["wall"] + CUT
    matched = {k: 0 for k in EDITS}
    groups = []
    for i, row in enumerate(rows):
        key = (row.get("stage"), row.get("detail"))
        if key not in EDITS or row["changed"] < origin:
            continue
        if i + 1 == len(rows):
            raise ValueError("目标字幕还未结束")
        start = row["changed"] - origin
        end = rows[i + 1]["changed"] - origin
        if not 0 <= start <= end:
            raise ValueError("字幕时间戳次序异常")
        matched[key] += 1
        if groups and groups[-1]["key"] == key and groups[-1]["lines"][-1] == i:
            group = groups[-1]
            group["lines"].append(i + 1)
            group["end"] = end + PAD
        else:
            group = dict(key=key, lines=[i + 1], start=start - PAD, end=end + PAD)
            groups.append(group)
    if matched != {k: v[1] for k, v in EDITS.items()} or len(groups) != 5:
        raise ValueError(f"字幕匹配异常，停止制板。{matched}")
    plan = []
    for i, group in enumerate(groups, 1):
        # Repeated instructions may arrive within one video frame. Match the
        # longer-lived card's tag, resource row and headline.
        ix = max(
            group["lines"], key=lambda j: rows[j]["changed"] - rows[j - 1]["changed"]
        )
        data = dict(rows[ix - 1], detail=EDITS[group["key"]][0])
        if data["stage"] == "2-9":
            data["title"] = "双石像鬼给扎克，日炎留给安妮"
        if (
            data["stage"] == "2-1"
            and data["kind"] == "plan"
            and "升级" in data["detail"]
        ):
            data["title"] = "日炎斗篷给二星安妮"
        elif data["stage"] == "2-1" and data["kind"] == "plan":
            data["title"] = "安妮拿日炎和石像鬼"
        a, b = round(group["start"], 6), round(group["end"], 6)
        if a < 0 or b <= a or (plan and a <= plan[-1]["end"]):
            raise ValueError("补丁时段重叠或非法")
        data.pop("changed", None)
        plan.append(
            dict(
                start=a, end=b, lines=group["lines"], card=data, file=f"hud_{i:02d}.png"
            )
        )
    return plan


def artwork(plan):
    render, font = renderer()
    ART.mkdir(exist_ok=True)
    for patch in plan:
        c = patch["card"]
        if any(bad in str(c) for bad in ("狂徒", "棘刺")):
            raise ValueError("更正文字中仍有误报")
        if (
            font(29, True).getlength(c["title"]) > 554 * 2
            or font(19).getlength(c["headline"]) > 495 * 2
        ):
            raise ValueError("解说板标题或底栏过长")
        detail = c["detail"]
        for n in range(1, len(detail) + 1):
            if font(22).getlength(detail[:n]) > 556 * 2:
                n -= 1
                if detail[n] in "，。？、" and n > 2:
                    n -= 1
                if (
                    max(font(22).getlength(detail[:n]), font(22).getlength(detail[n:]))
                    > 554 * 2
                ):
                    raise ValueError("解说板正文会被截断")
                break
        src = render(c)
        tile = Image.new("RGBA", src.size, (8, 19, 35, 255))
        tile.alpha_composite(src)
        tile = tile.resize((W, H), Image.Resampling.LANCZOS)
        # Overlay in 4:2:0 starts at even coordinates. A transparent first row
        # and right column put exactly 455x185 opaque pixels at (14,15).
        canvas = Image.new("RGBA", (W + 1, H + 1), (8, 19, 35, 0))
        canvas.paste(tile, (0, 1))
        alpha = canvas.getchannel("A")
        if alpha.getbbox() != (0, 1, W, H + 1) or alpha.histogram()[255] != W * H:
            raise ValueError("解说板不透明区域有误")
        canvas.save(ART / patch["file"])
    (ART / "更正计划.json").write_text(
        json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def ffmpeg_args(plan, output):
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-n",
        "-hide_banner",
        "-loglevel",
        "error",
        "-stats",
        "-stats_period",
        "10",
        "-filter_complex_threads",
        "3",
        "-i",
        str(SOURCE),
    ]
    filters = []
    prev = "[0:v:0]"
    for i, p in enumerate(plan, 1):
        cmd.extend(["-i", str(ART / p["file"])])
        filters.append(f"[{i}:v]format=yuva420p[card{i}]")
        filters.append(
            f"{prev}[card{i}]overlay=x={X}:y={Y - 1}:format=yuv420:eof_action=repeat:repeatlast=1:"
            f"enable='gte(t,{p['start']:.6f})*lt(t,{p['end']:.6f})'[v{i}]"
        )
        prev = f"[v{i}]"
    cmd.extend(
        [
            "-filter_complex",
            ";".join(filters),
            "-map",
            prev,
            "-map",
            "0:a:0",
            "-c:v",
            "h264_nvenc",
            "-profile:v",
            "high",
            "-preset",
            "p4",
            "-tune",
            "hq",
            "-rc",
            "vbr",
            "-cq",
            "16",
            "-b:v",
            "9M",
            "-maxrate",
            "18M",
            "-bufsize",
            "36M",
            "-g",
            "60",
            "-fps_mode:v",
            "passthrough",
            "-pix_fmt",
            "yuv420p",
            "-colorspace",
            "bt709",
            "-color_primaries",
            "bt709",
            "-color_trc",
            "bt709",
            "-c:a",
            "copy",
            "-movflags",
            "+faststart",
            "-metadata",
            "title=发条鸟的试炼 · 第二局发布版",
            str(output),
        ]
    )
    return cmd


def probe(path):
    return json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "stream=codec_type,codec_name,width,height,nb_frames,start_time,duration,channels,sample_rate,avg_frame_rate:format=size",
                "-of",
                "json",
                str(path),
            ]
        ).decode("utf-8")
    )


def streams(info):
    streams = info["streams"]
    video = next(s for s in streams if s["codec_type"] == "video")
    audio = next(s for s in streams if s["codec_type"] == "audio")
    if (
        video["codec_name"],
        video["width"],
        video["height"],
        audio["codec_name"],
        audio["channels"],
    ) != ("h264", 1920, 1080, "aac", 2):
        raise ValueError("视频规格与预期的 1080p H.264、双声道 AAC 不符")
    return video, audio


def audio_hash(path):
    return (
        subprocess.check_output(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-i",
                str(path),
                "-map",
                "0:a:0",
                "-c:a",
                "copy",
                "-f",
                "hash",
                "-hash",
                "sha256",
                "-",
            ]
        )
        .decode("ascii")
        .strip()
    )


def publish(meta, plan):
    if (
        not meta.get("closed")
        or meta.get("failed")
        or meta.get("encode_exit") != 0
        or meta.get("sound_exit") != 0
    ):
        raise RuntimeError("录制尚未正常结束，未读取任何音视频")
    if DEST.exists():
        raise FileExistsError(f"已有发布版，保留原文件。{DEST}")
    src = probe(SOURCE)
    v0, a0 = streams(src)
    if abs(float(v0["duration"]) - (meta["frames"] / meta["fps"] - CUT)) > 0.2 or plan[
        -1
    ]["end"] >= float(v0["duration"]):
        raise ValueError("请先运行 finish_movie.py 并核对片头裁切及完整时长")
    tmp = ART / f"publish-{uuid.uuid4().hex}.mp4"
    try:
        subprocess.run(ffmpeg_args(plan, tmp), check=True)
        out = probe(tmp)
        v1, a1 = streams(out)
        if int(v0["nb_frames"]) != int(v1["nb_frames"]):
            raise ValueError("视频帧数发生变化")
        for before, after in [(v0, v1), (a0, a1)]:
            for key in ("start_time", "duration"):
                if abs(float(before[key]) - float(after[key])) > 0.035:
                    raise ValueError(f"{key} 偏差超过 35 毫秒")
        h = audio_hash(SOURCE)
        if not re.fullmatch(r"SHA256=[A-Fa-f0-9]{64}", h) or h != audio_hash(tmp):
            raise ValueError("音频数据包摘要不一致")
        check = dict(
            source=src, release=out, aac_packet_sha256=h, patch_count=len(plan)
        )
        (ART / "发布校验.json").write_text(
            json.dumps(check, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        tmp.rename(DEST)
        print(f"已保存 {DEST}，{v1['nb_frames']} 帧，音轨直拷核验通过")
    finally:
        if tmp.is_file() and not tmp.is_symlink():
            tmp.unlink()


def main():
    parser = argparse.ArgumentParser(description="默认只生成更正板和时段清单")
    parser.add_argument(
        "--publish", action="store_true", help="仅在完整实录合成结束后使用"
    )
    args = parser.parse_args()
    meta, rows = read_log()
    plan = intervals(meta, rows)
    artwork(plan)
    for p in plan:
        print(
            f"{p['start']:.3f}–{p['end']:.3f} 秒  {p['card']['stage']}  行 {p['lines']}  {p['card']['detail']}"
        )
    if args.publish:
        publish(meta, plan)
    else:
        print(f"已生成 {len(plan)} 张不透明更正板，未读取音视频或执行转码。")


if __name__ == "__main__":
    main()
