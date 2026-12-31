"""Isolated recording tests. No client, network, or real match writes."""

import contextlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from . import finish_normal, recordings, recording_cleanup as cleanup
from .stream_vision import iter_frames


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "需要 FFmpeg")
class RecordingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=recordings.BASE, prefix="录像测试-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / "work/trials/normal12"
        self.folder.mkdir(parents=True)
        self.movie = self.root / "outputs/测试场/成片.mp4"
        self.raw = self.folder / "game.mkv"
        self.index = self.folder / recordings.INDEX
        self.enterContext(patch.object(recordings, "BASE", self.root / "work"))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def write(self, name, data):
        (self.folder / name).write_text(json.dumps(data), encoding="utf-8")

    def fixture(self, trim=0, auto=False):
        # Synthetic two-second GOPs and a continuous calibration tone.
        cmd = [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=blue:size=1920x1080:rate=30:duration=36",
            "-vf",
            "drawbox=x=0:y=0:w=64:h=64:color=red:t=fill:enable='lt(t,2)'",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-threads",
            "2",
            "-g",
            "60",
            "-bf",
            "2",
            self.raw,
        ]
        subprocess.run(cmd, check=True)
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:sample_rate=48000:duration=36",
                "-ac",
                "2",
                self.folder / "game.wav",
            ],
            check=True,
        )
        self.write(
            "game.json",
            dict(
                tag="game",
                closed=True,
                game=10,
                encode_exit=0,
                sound_exit=0,
                start=0,
                fps=30,
                frames=1080,
                duplicates=0,
            ),
        )
        self.write(
            "game.wav.json",
            dict(
                status="closed",
                pid=10,
                max_abs_sample=100,
                scope="INCLUDE_TARGET_PROCESS_TREE",
                error=None,
                start_perf_counter=0,
                duration_seconds=36,
                target_name="fixture",
                discontinuities=0,
            ),
        )
        (self.folder / "events.jsonl").write_text("", encoding="utf-8")
        with contextlib.nullcontext() if auto else patch.object(cleanup, "finalize"):
            finish_normal.main(self.folder, self.movie, trim=trim)

    def test_automatic_trimmed_replay(self):
        self.fixture(2, auto=True)
        self.assertFalse(self.raw.exists())
        self.assertTrue((self.folder / "game.wav").exists())
        self.assertTrue(self.movie.is_file())
        self.assertTrue(self.index.is_file())
        self.assertEqual(cleanup.read(self.index)["cut"], 60)
        rows = list(iter_frames(self.raw, start_s=1.9, duration_s=0.2))
        self.assertEqual([i for i, _, _ in rows], list(range(57, 63)))
        # 4.9 + .2 rounds slightly above 5.1 but the interval is half-open.
        rows2 = list(iter_frames(self.raw, start_s=4.9, duration_s=0.2))
        self.assertEqual([i for i, _, _ in rows2], list(range(147, 153)))
        self.assertFalse(np.array_equal(rows[0][2], rows[-1][2]))
        # Repeating the end-of-game command must not require the removed MKV.
        finish_normal.main(self.folder, self.movie, trim=2)

    def test_untrimmed_and_file_changed_after_check(self):
        self.fixture()
        verified = cleanup.prepare(self.folder, self.movie)
        self.assertFalse((self.folder / recordings.HEAD).exists())
        with patch.object(cleanup, "_free", side_effect=PermissionError("busy")):
            with self.assertRaises(PermissionError):
                verified.remove()
        self.assertTrue(self.raw.exists())
        with self.movie.open("ab") as f:
            f.write(b"changed")
        with self.assertRaises(ValueError):
            verified.remove()
        self.assertTrue(self.raw.exists())

    def test_different_video_or_incomplete_session(self):
        self.fixture()
        changed = self.folder / "different.mkv"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=green:size=1920x1080:rate=30:duration=36",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-threads",
                "2",
                "-g",
                "60",
                "-bf",
                "2",
                changed,
            ],
            check=True,
        )
        changed.replace(self.raw)
        self.assertFalse(cleanup.finalize(self.folder, self.movie))
        self.assertFalse(self.index.exists())
        self.assertTrue(self.raw.is_file())
        self.write("game.json", dict(tag="game", closed=False))
        with self.assertRaisesRegex(ValueError, "录制未正常结束"):
            cleanup.prepare(self.folder, self.movie)

    def test_nominal_fps_on_mp4_rounding(self):
        from unittest.mock import Mock
        import cv2

        decoder = Mock()
        decoder.get.return_value = 30.000006858084962
        reader = recordings._Timeline([decoder], dict(cut=0, frames=43744, fps=30))
        self.assertEqual(reader.get(cv2.CAP_PROP_FPS), 30)
        reader.set(cv2.CAP_PROP_POS_FRAMES, 17)
        decoder.set.assert_called_once_with(cv2.CAP_PROP_POS_FRAMES, 17)

    def test_reject_out_of_scope(self):
        with self.assertRaises(ValueError):
            cleanup.prepare(self.root / "work/trials/port02", self.movie)
        with self.assertRaises(ValueError):
            cleanup.prepare(self.root / "work/normal12", self.movie)
