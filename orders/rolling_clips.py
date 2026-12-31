"""Package both recordings of this solo trial, original speed and game audio."""


def package(run, extra=None):
    from orders.session_paths import session_path
    from pathlib import Path
    import json
    import subprocess

    d = session_path(run)
    out = Path("outputs/训练营滚动调度")
    out.mkdir(parents=True, exist_ok=True)
    v, a = [
        json.loads((d / x).read_text(encoding="utf-8"))
        for x in ("test.json", "test.wav.json")
    ]
    assert (
        v["closed"]
        and v["sound_exit"] == v["encode_exit"] == 0
        and a["pid"] == v["game"]
        and a["status"] == "closed"
    )
    offset = v["start"] - a["start_perf_counter"]
    reports = []
    for stem, begin, length, chapters in extra or [
        (
            "24步连续执行与中途改站位",
            529,
            26,
            [
                (0, "一键启动 · 买入与出售"),
                (6, "第一次接受更新 · 调整站位"),
                (11.7, "过期目标不再采纳"),
                (18.2, "再次改站位 · 继续拆装"),
            ],
        ),
        (
            "18步买卖换人和穿戴",
            176,
            15,
            [
                (0, "首组六步 · 买卖和上场"),
                (5.5, "第二组 · 现算买卖"),
                (8.7, "第三组 · 现算拆装和换位"),
            ],
        ),
        (
            "只给目标自动完成8步",
            244,
            9,
            [(0, "目标驱动 · 交易与调整"), (4.9, "转移大棒")],
        ),
        (
            "18步动态改计划",
            442,
            23,
            [
                (0, "拆装与预排"),
                (7.7, "改站位后继续执行"),
                (13.6, "拒绝迟到更新，完成18步"),
            ],
        ),
        (
            "18步装备连续拆装",
            309,
            23,
            [(0, "前排后排分配"), (7, "第二组"), (14, "第三组")],
        ),
        (
            "18步预编排和18步滚动对照",
            57,
            28,
            [(0, "一次预编排18步"), (15.5, "从首组六步开始滚动")],
        ),
    ]:
        dst = out / (stem + ".mp4")
        ch = d / "clip_chapters.txt"
        rows = [";FFMETADATA1", "title=" + stem]
        for (t, name), (next_ts, _) in zip(chapters, chapters[1:] + [(length, "")]):
            rows.extend(
                [
                    "[CHAPTER]",
                    "TIMEBASE=1/1000",
                    "START=" + str(round(t * 1000)),
                    "END=" + str(round(next_ts * 1000)),
                    "title=" + name,
                ]
            )
        ch.write_text("\n".join(rows) + "\n", encoding="utf-8")
        if not dst.exists():
            subprocess.run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-loglevel",
                    "error",
                    "-n",
                    "-ss",
                    str(begin),
                    "-i",
                    d / "test.mkv",
                    "-ss",
                    str(begin + offset),
                    "-i",
                    d / "test.wav",
                    "-f",
                    "ffmetadata",
                    "-i",
                    ch,
                    "-map",
                    "0:v:0",
                    "-map",
                    "1:a:0",
                    "-map_metadata",
                    "2",
                    "-map_chapters",
                    "2",
                    "-c:v",
                    "libx264",
                    "-threads",
                    "6",
                    "-preset",
                    "veryfast",
                    "-crf",
                    "16",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    "-t",
                    str(length),
                    "-movflags",
                    "+faststart",
                    dst,
                ],
                check=True,
            )
        info = json.loads(
            subprocess.check_output(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "stream=codec_type,codec_name,width,height,sample_rate,channels,nb_frames,duration",
                    "-show_chapters",
                    "-of",
                    "json",
                    dst,
                ]
            )
        )
        assert (
            info["streams"][0]["nb_frames"] == str(length * 30)
            and info["streams"][1]["channels"] == 2
        )
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-loglevel",
                "error",
                "-threads",
                "4",
                "-xerror",
                "-i",
                dst,
                "-map",
                "0:v",
                "-map",
                "0:a",
                "-f",
                "null",
                "-",
            ],
            check=True,
        )
        reports.append(
            dict(
                file=dst.name,
                source_begin=begin,
                offset=offset,
                duration=length,
                decode_ok=True,
                **info,
            )
        )
        print(dst.name, dst.stat().st_size)
    (
        out
        / (
            "装备视频核验.json"
            if run == "port05"
            else "行进核验.json"
            if extra
            else "视频核验.json"
        )
    ).write_text(json.dumps(reports, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    package(
        "port05",
        [
            (
                "装备智能体自动合成和转交",
                185,
                11,
                [
                    (0, "布隆合成石像鬼石板甲"),
                    (3, "佐伊合成朔极之矛并转交二星伊泽瑞尔"),
                    (6, "妮蔻合成鬼索"),
                ],
            )
        ],
    )
    package("port03")
    package(
        "port04",
        [
            (
                "走动中连买升星直接上场",
                666,
                9,
                [(0, "向空地移动"), (3, "连买两张并确认二星"), (3.7, "直接补上第五人")],
            ),
            (
                "战前下单到拾取升级买牌",
                555,
                36,
                [
                    (0, "预先排好经济队列"),
                    (27.55, "接手拾取"),
                    (28.85, "买经验升五"),
                    (31.27, "保留商店目标并购买"),
                ],
            ),
            (
                "连续刷新和拾取边角法球",
                249,
                7,
                [(0, "走向边缘前连续刷新"), (3.5, "横穿蓝球")],
            ),
            ("收金币途中升四", 270, 9, [(0, "穿过金币"), (1.8, "余额够四金立即升级")]),
        ],
    )
