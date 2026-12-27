import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app


class ClipValidationTests(unittest.TestCase):
    def test_invalid_times(self):
        with patch.object(app, "probe_media", return_value={"width": 96, "duration": 45}):
            for start, end in [(-1, 10), (30, 30), (40, 30), (0, 46), (45, 46),
                               (float("nan"), 40), (0, float("inf"))]:
                with self.subTest(start=start, end=end), self.assertRaises(ValueError):
                    app.clip_video(Path("input.mp4"), start, end)

    def test_audio_only_rejected(self):
        with patch.object(app, "probe_media", return_value={"duration": 50}):
            with self.assertRaisesRegex(ValueError, "视频画面"):
                app.clip_video(Path("audio.mp3"), 30, 40)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires ffmpeg and ffprobe")
class ClipMediaTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.media = Path(tmp.name) / "upload_测试 视频.mp4"

    def test_exact_range_with_original_audio(self):
        # 仅第 30 至 40 秒为绿色，强制稀疏关键帧，检测是否错误地向前截取。
        subprocess.run([
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i",
            "color=red:s=96x64:r=10:d=42,drawbox=color=lime:t=fill:enable='gte(t,30)*lt(t,40)'",
            "-f", "lavfi", "-i", "anoisesrc=duration=42:sample_rate=16000",
            "-c:v", "libx264", "-g", "500", "-sc_threshold", "0", "-c:a", "aac", str(self.media),
        ], check=True)
        output = app.clip_video(self.media, 30, 40)
        self.assertAlmostEqual(app.probe_media(output)["duration"], 10, places=2)
        codecs = subprocess.check_output([
            "ffprobe", "-v", "error", "-show_entries", "stream=codec_name", "-of", "json", str(output)
        ])
        self.assertEqual([s["codec_name"] for s in json.loads(codecs)["streams"]], ["h264", "aac"])
        pixels = subprocess.check_output([
            "ffmpeg", "-v", "error", "-i", str(output), "-vf", "scale=1:1",
            "-pix_fmt", "rgb24", "-f", "rawvideo", "-"
        ])
        self.assertEqual(len(pixels), 100 * 3)
        self.assertGreater(min(pixels[1::3]), 200)
        self.assertEqual(app.probe_media(self.media)["duration"], 42)

    def test_silent_video_fractional_end(self):
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        "color=blue:s=96x64:r=20:d=2", str(self.media)], check=True)
        output = app.clip_video(self.media, 0.25, 1.75)
        self.assertAlmostEqual(app.probe_media(output)["duration"], 1.5, places=2)

    def test_variable_frame_times_and_single_frame_clip(self):
        # 去掉两帧，保留时间间隙。第 3 帧为绿色，持续到第 4 帧开始。
        subprocess.run([
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i",
            "color=red:s=96x64:r=30:d=0.4,drawbox=color=lime:t=fill:enable='eq(n,2)',"
            "select='not(between(n,3,4))'",
            "-fps_mode", "vfr", "-c:v", "libx264", str(self.media),
        ], check=True)
        times = app.frame_times(self.media)
        self.assertEqual(times, [round(n / 30, 6) for n in range(12) if n not in (3, 4)])
        output = app.clip_video(self.media, times[2], times[3])
        rgb = subprocess.check_output([
            "ffmpeg", "-v", "error", "-i", str(output), "-vf", "scale=1:1",
            "-fps_mode", "passthrough", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"
        ])
        self.assertEqual(len(rgb), 3)
        self.assertGreater(rgb[1], 200)

    def test_frame_times_relative_to_container_start(self):
        subprocess.run([
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=96x64:r=25:d=0.16",
            "-output_ts_offset", "2", str(self.media),
        ], check=True)
        self.assertEqual(app.frame_times(self.media), [0, 0.04, 0.08, 0.12])
