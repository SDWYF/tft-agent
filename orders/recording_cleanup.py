"""Lossless normal-game video deduplication. No game, device or network access."""

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import subprocess
from uuid import uuid4

import cv2
import numpy as np

from .recordings import HEAD, INDEX, _local, _open, _parts, _root, stamp


def require(ok, reason):
    # Deletion must stay guarded even under python -O.
    if not ok:
        raise ValueError(reason)


def read(p):
    return json.loads(p.read_text(encoding="utf-8"))


def packets(path, fps):
    """Compare compressed H.264 packets in decode order, including display positions."""
    text = subprocess.check_output(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-i",
            path,
            "-map",
            "0:v:0",
            "-c:v",
            "copy",
            "-f",
            "framehash",
            "-hash",
            "sha256",
            "-",
        ],
        encoding="utf-8",
    )
    extra = None
    result = []
    for line in text.splitlines():
        if line.startswith("#extradata"):
            extra = line.rsplit(",", 1)[1].strip()
        elif line.startswith("#tb "):
            num, den = map(int, line.split(": ")[1].split("/"))
        elif not line.startswith("#"):
            _, _, pts, _, size, digest = line.split(",")
            time = int(pts) * num * fps / den
            require(abs(time - round(time)) < 0.05, "视频帧时间不规则")
            result.append((round(time), int(size), bytes.fromhex(digest.strip())))
    require(
        extra
        and result
        and sorted(t for t, _, _ in result) == list(range(len(result))),
        f"缺帧或时间轴异常 {path}",
    )
    return extra, result


def _video_check(raw, parts, frames, cut, fps):
    extra, packets_in = packets(raw, fps)
    require(len(packets_in) == frames, "原始录像帧数不符")
    digest = hashlib.sha256()
    offset = 0
    for p in parts:
        codec, rows = packets(p, fps)
        require(codec == extra, "视频编码参数不同")
        require(len(rows) == (cut if p.name == HEAD else frames - cut), "片段帧数异常")
        for i, (pts, size, h) in enumerate(rows):
            require(
                (pts + offset, size, h) == packets_in[offset + i],
                f"视频包不一致 {p} {i}",
            )
            digest.update(h)
        offset += len(rows)
    require(offset == frames, "片头与成片未覆盖完整录像")
    return digest.hexdigest()


def _sample(raw, index):
    original = cv2.VideoCapture(str(raw), cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 2])
    timeline = _open(raw.parent, index)
    n, cut = index["frames"], index["cut"]
    points = {0, n // 2, n - 1, n // 4, n * 3 // 4}
    if cut:
        points.update({cut // 2, cut - 1, cut, cut + 1})
    try:
        require(timeline.get(cv2.CAP_PROP_FPS) == index["fps"], "回放标称帧率异常")
        for i in sorted(points, reverse=True):
            require(original.set(1, i) and timeline.set(1, i), "定位失败")
            ok, a = original.read()
            got, b = timeline.read()
            require(ok and got and np.array_equal(a, b), f"原片与回放像素不一致 {i}")
        if cut:
            for cap in (original, timeline):
                require(cap.set(0, (cut - 3) * 1000 / index["fps"]), "片头定位失败")
            for i in range(cut - 3, cut + 3):
                require(original.grab() and timeline.grab(), f"片头衔接失败 {i}")
                ok, a = original.retrieve()
                got, b = timeline.retrieve()
                require(
                    ok and got and np.array_equal(a, b) and timeline.get(1) == i + 1,
                    f"跨片段画面不符 {i}",
                )
    finally:
        original.release()
        timeline.release()
    return sorted(points)


def _single(path, root):
    p = _local(path, root)
    require(p.is_file() and p.stat().st_nlink == 1, f"非独立文件 {p}")
    return p


def _free(raw):
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes as w

        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateFileW.argtypes = [
            w.LPCWSTR,
            w.DWORD,
            w.DWORD,
            w.LPVOID,
            w.DWORD,
            w.DWORD,
            w.HANDLE,
        ]
        k.CreateFileW.restype = w.HANDLE
        k.CloseHandle.argtypes = [w.HANDLE]
        h = k.CreateFileW(str(raw), 0x80000000 | 0x10000, 0, None, 3, 0x00200000, None)
        if h == w.HANDLE(-1).value:
            raise OSError(ctypes.get_last_error(), f"录像占用或不可删除 {raw}")
        k.CloseHandle(h)


@dataclass(frozen=True)
class Verified:
    raw: Path
    identities: dict
    index: dict

    def check(self):
        root = _root(self.raw.parent)
        for p, saved in self.identities.items():
            require(stamp(_single(p, root)) == saved, f"校验后文件变动 {p}")
        require(read(self.raw.with_name(INDEX)) == self.index, "回放索引变动")
        _parts(self.raw.parent, self.index)
        _free(self.raw)

    def remove(self):
        self.check()
        self.raw.unlink()


def _media(path):
    return json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "stream=codec_type,codec_name,width,height,duration,nb_frames,sample_rate,channels",
                "-of",
                "json",
                path,
            ],
            encoding="utf-8",
        )
    )["streams"]


def _snapshot(paths, root):
    return {p: stamp(_single(p, root)) for p in paths}


def prepare(folder, movie, trim=0):
    """Publish an index only after all checks. Do not delete the recording here."""
    folder, movie = Path(folder).absolute(), Path(movie).absolute()
    root = _root(folder)
    raw = folder / "game.mkv"
    head = folder / HEAD
    sidecar = folder / INDEX
    _single(movie, root / "outputs")
    require(movie.suffix.lower() == ".mp4" and movie.name != HEAD, "正式 MP4 路径异常")
    report = movie.parent / "音画核验.json"
    inputs = [
        raw,
        movie,
        report,
        folder / "game.json",
        folder / "game.wav",
        folder / "game.wav.json",
    ]
    before = _snapshot(inputs, root)
    v, a, info = read(inputs[3]), read(inputs[5]), read(report)
    require(
        v["tag"] == "game"
        and v["closed"] is True
        and not v.get("failed")
        and v["encode_exit"] == v["sound_exit"] == 0,
        "录制未正常结束",
    )
    require(
        a["status"] == "closed"
        and not a["error"]
        and a["pid"] == v["game"]
        and a["max_abs_sample"] > 0
        and inputs[4].stat().st_size > 44,
        "录音不完整",
    )
    fps, frames = v["fps"], v["frames"]
    cut = int(trim * fps)
    require(
        fps == 30
        and cut == trim * fps
        and 0 <= cut < frames - 10
        and info.get("queue_trim_s", 0) == trim,
        "裁剪参数异常",
    )
    require(
        len(info["audio_probes"]) >= 7
        and min(p["dbfs"] for p in info["audio_probes"]) > -76
        and int(info["format"]["size"]) == movie.stat().st_size,
        "成片与核验记录不一致",
    )
    streams = _media(raw)
    require(
        len(streams) == 1 and streams[0]["codec_name"] == "h264",
        "原片含额外轨道或编码不符",
    )
    video, audio, *_ = _media(movie)
    require(
        video["codec_name"] == "h264"
        and int(video["nb_frames"]) == frames - cut
        and audio["codec_name"] == "aac"
        and audio["channels"] == 2
        and int(audio["sample_rate"]) == 48000
        and abs(float(video["duration"]) - float(audio["duration"])) < 0.06,
        "成片音画异常",
    )
    if cut and not head.exists():
        tmp = folder / f".prefix-{uuid4().hex}.mp4"
        try:
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-nostdin",
                    "-xerror",
                    "-n",
                    "-i",
                    raw,
                    "-map",
                    "0:v:0",
                    "-c:v",
                    "copy",
                    "-frames:v",
                    str(cut),
                    tmp,
                ],
                check=True,
            )
            tmp.rename(head)
        finally:
            tmp.unlink(missing_ok=True)
    parts = ([head] if cut else []) + [movie]
    if cut:
        before.update(_snapshot([head], root))
    index = dict(
        version=1,
        run=folder.name,
        movie=movie.relative_to(root).as_posix(),
        cut=cut,
        frames=frames,
        fps=fps,
        parts=[before[p] for p in parts],
        raw_bytes=before[raw][2],
        prefix_bytes=before[head][2] if cut else 0,
    )
    index["packet_sha256"] = _video_check(raw, parts, frames, cut, fps)
    index["checked_frames"] = _sample(raw, index)
    require(_snapshot(before, root) == before, "校验时文件被改动")
    if sidecar.exists():
        _single(sidecar, root)
        require(read(sidecar) == index, "已存在不同索引，保留原片")
    else:
        tmp = folder / f".replay-{uuid4().hex}.json"
        try:
            tmp.write_text(
                json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            tmp.rename(sidecar)
        finally:
            tmp.unlink(missing_ok=True)
    before.update(_snapshot([sidecar], root))
    return Verified(raw, before, index)


def finalize(folder, movie, trim=0):
    """Called only after finish_normal has produced and verified the final MP4."""
    try:
        plan = prepare(folder, movie, trim)
        # Confirm that the published file decodes to the end, including audio.
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-xerror",
                "-threads",
                "3",
                "-i",
                movie,
                "-map",
                "0:v:0",
                "-map",
                "0:a:0",
                "-f",
                "null",
                "-",
            ],
            check=True,
        )
        plan.remove()
    except Exception as exc:
        print(f"跳过录像清理，保留原片 {folder}，原因 {exc}")
        return False
    print(f"成片及原时间轴验证通过，已清理 {plan.raw}")
    return True
