"""Validate both local sources, then mux the complete solo game with its own process audio."""

from pathlib import Path
import json
import subprocess
import sys
import array
import math

D = Path(__file__).parent.resolve()
OUT = D.parents[1] / "outputs" / "第二局实录"
OUT.mkdir(exist_ok=True, parents=True)
tag = sys.argv[1] if len(sys.argv) > 1 else "trial_b"


def read(ext):
    return json.loads((D / (tag + ext)).read_text(encoding="utf-8"))


def info(path):
    return json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-of",
                "json",
                "-show_entries",
                "stream=codec_name,duration,nb_frames,width,height,r_frame_rate,sample_rate,channels,start_time:format=duration,size",
                str(path),
            ]
        )
    )


v = read(".json")
a = read(".wav.json")
assert (
    v.get("closed")
    and v.get("encode_exit") == v.get("sound_exit") == 0
    and not v.get("failed")
), v
assert a["pid"] == v["game"] and a["max_abs_sample"] > 0 and not a.get("error")
lag = v["start"] - a["start_perf_counter"]
duration = v["frames"] / v["fps"]
assert abs(duration + lag - a["duration_seconds"]) < 1.2
# Seconds 0-7 show the previous match. 8s is a keyframe in the solo lobby.
cut = 8.0
dest = OUT / "发条鸟的试炼·第二局完整实录.mp4"
tmp = D / "aligned.mp4"
if not dest.exists() and not tmp.exists():
    # Seek just beyond the keyframe and restore the offset. This prevents
    # MKV demuxer preroll from leaking a hidden GOP into the MP4 edit list.
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-nostdin",
        "-n",
        "-ss",
        str(cut + 0.2),
        "-itsoffset",
        "0.2",
        "-i",
        str(D / (tag + ".mkv")),
        "-ss",
        str(cut + lag),
        "-i",
        str(D / (tag + ".wav")),
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-ar",
        "48000",
        "-movflags",
        "+faststart",
        "-metadata",
        "title=发条鸟的试炼 · 云顶智能体第二局完整实录",
        str(tmp),
    ]
    subprocess.run(cmd, check=True)
checks = info(dest if dest.exists() else tmp)
video, audio = checks["streams"]
length = float(video["duration"])
assert (
    abs(length - (duration - cut)) < 0.04
    and abs(length - float(audio["duration"])) < 0.04
), checks
assert int(video["nb_frames"]) == v["frames"] - cut * v["fps"], checks
assert video["width"] == 1920 and video["height"] == 1080 and audio["channels"] == 2

if not dest.exists():
    tmp.rename(dest)
probes = []
for t in [1, length * 0.25, length * 0.5, length * 0.75, length - 6]:
    samples = array.array(
        "h",
        subprocess.check_output(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-ss",
                str(t),
                "-i",
                str(dest),
                "-vn",
                "-t",
                "4",
                "-ac",
                "2",
                "-ar",
                "48000",
                "-f",
                "s16le",
                "-",
            ]
        ),
    )
    assert len(samples) > 300000
    db = 20 * math.log10(
        max(1, math.sqrt(sum(x * x for x in samples) / len(samples))) / 32768
    )
    probes.append(dict(sec=round(t, 2), rms_dBFS=round(db, 2)))
checks.update(
    game_audio_pid=a["pid"],
    audio_delay_trim_ms=round(lag * 1000, 3),
    intro_trim=cut,
    repeated_frames=v["duplicates"],
    late=v["late"],
    audio_discontinuities=a["discontinuities"],
    audio_probes=probes,
    frames_recorded=v["frames"],
    video_minus_audio_ms=round(1000 * (length - float(audio["duration"])), 2),
)
print(json.dumps(checks, ensure_ascii=False))
(OUT / "音画核验.json").write_text(
    json.dumps(checks, ensure_ascii=False, indent=2), encoding="utf-8"
)
