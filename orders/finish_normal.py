"""Mux a completed normal recording with its own process track. No game access."""

import json
from pathlib import Path
from array import array
from math import log10, sqrt
import subprocess
from .session_paths import session_path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs/普通匹配第二局"
D = session_path("normal03")
DEST = OUT / "云顶之弈·普通匹配第四名·完整实录.mp4"


def read(s, directory=D):
    return json.loads((directory / s).read_text(encoding="utf-8"))


def chapters(
    v,
    duration,
    directory=D,
    trim=0,
    names=None,
    title="云顶之弈 · 普通匹配第四名 · 完整实录",
):
    times = {"0": 0}
    names = names or {
        "0": "普通匹配与加载",
        "1-1": "提莫开局",
        "2-1": "生日聚会与开局三连胜",
        "2-4": "第一次选秀",
        "2-7": "石甲虫",
        "3-2": "泪流成河与六人口",
        "3-4": "第二次选秀",
        "3-7": "狼群与装备",
        "4-1": "升七补永恩",
        "4-2": "星界赐福",
        "4-4": "第三次选秀",
        "4-5": "八人口补强",
        "4-6": "芮尔上场",
        "4-7": "野怪与掉落",
        "5-1": "争夺前四",
        "5-2": "最后一战",
        "5-3": "第四名结算",
    }
    with (directory / "events.jsonl").open(encoding="utf-8") as src:
        for line in src:
            row = json.loads(line)
            k = row["obs"].get("stage")
            if k in names:
                times.setdefault(
                    k, int(row["token"]) - round(1000 * (v["start"] + trim))
                )
    pairs = sorted(
        (stamp, names[k]) for k, stamp in times.items() if 0 <= stamp < duration * 1000
    )
    rows = [";FFMETADATA1", "title=" + title]
    for (t, n), stop in zip(
        pairs, [s[0] for s in pairs[1:]] + [round(duration * 1000)], strict=True
    ):
        rows += [
            "[CHAPTER]",
            "TIMEBASE=1/1000",
            f"START={t}",
            f"END={stop}",
            "title=" + n,
        ]
    path = directory / "chapters.txt"
    path.write_text("\n".join(rows) + "\n", encoding="utf-8", newline="\n")
    return path, len(pairs)


def main(
    directory=D,
    dest=DEST,
    *,
    trim=0,
    names=None,
    title="云顶之弈 · 普通匹配第四名 · 完整实录",
):
    v = read("game.json", directory)
    a = read("game.wav.json", directory)
    assert (
        v.get("closed")
        and not v.get("failed")
        and v["encode_exit"] == v["sound_exit"] == 0
    )
    assert a["status"] == "closed" and a["pid"] == v["game"] and a["max_abs_sample"] > 0
    assert not a["error"] and a["scope"] == "INCLUDE_TARGET_PROCESS_TREE"
    lag = v["start"] - a["start_perf_counter"]
    duration = v["frames"] / v["fps"]
    assert 0 <= lag < 1 and abs(duration + lag - a["duration_seconds"]) < 0.15
    assert 0 <= trim < duration - 10 and int(trim * v["fps"]) == trim * v["fps"]
    duration -= trim
    dest.parent.mkdir(parents=True, exist_ok=True)
    meta, n = chapters(v, duration, directory, trim, names, title)
    temp = directory / f"synced-exact-{trim}s.mp4"
    if not dest.exists() and not temp.exists():
        subprocess.run(
            [
                "ffmpeg",
                "-hide_banner",
                "-v",
                "error",
                "-n",
                "-nostdin",
                # Seek inside the chosen two-second GOP. Its first IDR is
                # timestamped at trim but decoded slightly earlier (B frames).
                *(["-ss", str(trim + 0.5), "-itsoffset", "0.5"] if trim else []),
                "-i",
                directory / "game.mkv",
                "-ss",
                str(lag + trim),
                "-i",
                directory / "game.wav",
                "-f",
                "ffmetadata",
                "-i",
                meta,
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-map_chapters",
                "2",
                "-map_metadata",
                "2",
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-b:a",
                "224k",
                "-ar",
                "48000",
                "-movflags",
                "+faststart",
                temp,
            ],
            check=True,
        )
    current = dest if dest.is_file() else temp
    info = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-of",
                "json",
                "-show_entries",
                "stream=codec_type,codec_name,width,height,nb_frames,sample_rate,channels,duration,r_frame_rate:format=size,duration:chapter=start_time,end_time:chapter_tags=title",
                current,
            ]
        )
    )
    video, audio = info["streams"][:2]
    assert (
        video["codec_type"] == "video"
        and int(video["nb_frames"]) == v["frames"] - round(trim * v["fps"])
        and video["height"] == 1080
    )
    assert (
        audio["codec_type"] == "audio"
        and audio["channels"] == 2
        and int(audio["sample_rate"]) == 48000
    )
    assert abs(float(video["duration"]) - float(audio["duration"])) < 0.06
    assert len(info["chapters"]) == n
    probes = []
    for t in (
        3,
        duration * 0.15,
        duration * 0.33,
        duration * 0.50,
        duration * 0.72,
        duration * 0.92,
        duration - 5,
    ):
        pcm = array(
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
                    current,
                    "-t",
                    "3",
                    "-vn",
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
        assert len(pcm) > 240000
        probes.append(
            dict(
                t=round(t, 2),
                dbfs=round(
                    20
                    * log10(max(1, sqrt(sum(x * x for x in pcm) / len(pcm))) / 32768),
                    1,
                ),
            )
        )
    assert all(p["dbfs"] > -76 for p in probes)
    info.update(
        audio_scope=a["scope"],
        source=a["target_name"],
        discontinuities=a["discontinuities"],
        video_duplicates=v["duplicates"],
        difference_ms=round(
            (float(video["duration"]) - float(audio["duration"])) * 1000, 2
        ),
        pre_audio_trim_ms=round(lag * 1000, 2),
        queue_trim_s=trim,
        audio_probes=probes,
    )
    if current == temp:
        temp.rename(dest)
    (dest.parent / "音画核验.json").write_text(
        json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(dest, info["format"], n, info["difference_ms"], probes)
    if (directory / "game.mkv").is_file():
        from .recording_cleanup import finalize

        finalize(directory, dest, trim)


if __name__ == "__main__":
    main()
