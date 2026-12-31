"""Rebuild two local audit contact sheets from fixed human annotations only.

Run with python -X utf8 -B work/round_review/reaction_truth_evidence.py.
FFmpeg decodes the shop strip. No sign, gold value or champion is classified here.
"""

from pathlib import Path
import subprocess as sp
import sys
import re
from PIL import Image, ImageDraw, ImageFont
import cv2
import numpy as np

cv2.setNumThreads(1)
out = Path(__file__).resolve().parent
root = out.parents[1]
sys.path.insert(0, str(root))
from orders.reaction_truth import clips  # noqa: E402


def strip(game, t, d):
    path = root / "data/vision_s19/games" / (game + ".mp4")
    f = sp.run(
        [
            "ffmpeg",
            "-v",
            "info",
            "-nostdin",
            "-threads",
            "2",
            "-copyts",
            "-ss",
            str(max(0, t - 0.5)),
            "-i",
            str(path),
            "-vf",
            f"trim=start={t}:end={t + d},crop=460:100:212:380,showinfo",
            "-fps_mode",
            "passthrough",
            "-c:v",
            "rawvideo",
            "-threads",
            "1",
            "-pix_fmt",
            "bgr24",
            "-f",
            "rawvideo",
            "pipe:1",
        ],
        capture_output=True,
        check=True,
        creationflags=sp.CREATE_NO_WINDOW,
    )
    info = f.stderr.decode("utf-8", errors="replace")
    if "config in time_base: 1/16000" not in info:
        raise ValueError("视频时间基准发生变化")
    pts = [int(n) / 16000 for n in re.findall(r"\bpts:\s*(-?\d+)", info)]
    frames = np.frombuffer(f.stdout, dtype=np.uint8).reshape(-1, 100, 460, 3)
    assert (
        len(pts) == len(frames) and pts and t <= pts[0] < t + 0.1 and max(pts) < t + d
    ), (len(pts), frames.shape, pts[:3], info[-420:])
    return pts, frames


def main():
    f = ImageFont.truetype(__import__('os').getenv('WINDIR','.')+"/Fonts/msyh.ttc", 14)

    def sheet(width, height):
        im = Image.new("RGB", (width, height), "#091625")
        return im, ImageDraw.Draw(im)

    def put(im, pix, x, y, w, h):
        patch = Image.fromarray(cv2.cvtColor(pix, cv2.COLOR_BGR2RGB))
        im.paste(patch.resize((w, h), Image.Resampling.BICUBIC), (x, y))

    positive, dp = sheet(1068, 16 * 60 + 40)
    negative, dn = sheet(910, 3 * 4 * 56 + 40)
    dp.text(
        (12, 8),
        "成交画面核对     左侧为手工标注，时间为片内秒。每组依次显示扣款前、上一帧、首次同时可见空槽和新余额、下一帧。",
        fill="#ddecff",
        font=f,
    )
    dn.text(
        (12, 8),
        "负例抽查     同一时点并列显示金币和商店五格。仅凭扣款或空槽不判为购买。",
        fill="#ddecff",
        font=f,
    )
    pos = neg = 0
    negatives = {
        ("R1", 173): [173.03, 173.898, 174.331, 177.802],
        ("T1", 595): [595.2, 596.85, 596.883, 598.1],
        ("T1", 645): [645.02, 647.417, 649.017, 650.983],
    }
    for case in sorted(clips(), key=lambda r: (r["game"], r["start"])):
        game, t = case["game"], case["start"]
        ts, frames = strip(game, t, case["duration"])

        def near(point):
            return min(range(len(ts)), key=lambda j: abs(ts[j] - point))

        if not case["expected"]:
            for time in negatives[game, t]:
                j = near(time)
                y = 38 + 56 * neg
                dn.text((8, y + 10), f"{game} {ts[j]:.3f}", fill="#8fdace", font=f)
                put(negative, frames[j][10:29, 198:236], 117, y + 1, 86, 43)
                put(negative, frames[j][65:98], 210, y, 690, 49)
                neg += 1
            continue
        for e in case["expected"]:
            i = ts.index(e["time_s"])
            y = 38 + pos * 60
            dp.text(
                (8, y + 1), f"{game}  #{e['slot']}  {e['name']}", fill="#fff0bc", font=f
            )
            dp.text(
                (8, y + 25),
                f"{e['time_s']:.3f} 秒   {e['gold']} 金",
                fill="#a8c3ec",
                font=f,
            )
            for col, j in enumerate((near(ts[i] - 0.53), i - 1, i, i + 1)):
                x = 152 + 228 * col
                if col == 2:
                    dp.rectangle(
                        (x - 3, y - 2, x + 223, y + 54), outline="#68d6bc", width=2
                    )
                dp.text((x, y + 1), f"{ts[j]:.3f}", fill="#adbed1", font=f)
                put(positive, frames[j][10:29, 198:236], x, y + 21, 67, 31)
                left = (e["slot"] - 1) * 90
                put(
                    positive, frames[j][63:95, left : left + 90], x + 72, y + 1, 147, 51
                )
            pos += 1
    if (pos, neg) != (16, 12):
        raise ValueError("请复核标注数")
    positive.save(out / "reaction_truth_positive.png")
    negative.save(out / "reaction_truth_negative.png")


if __name__ == "__main__":
    main()
