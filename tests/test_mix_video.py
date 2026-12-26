import array
import json
import math
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app


class MixVideoValidationTests(unittest.TestCase):
    def test_invalid_percentage_and_audio_only(self):
        audio = Path("audio.wav")
        with patch.object(app, "probe_media", return_value={"duration": 3}):
            for value in [-1, 101, float("nan"), float("inf")]:
                with self.subTest(value=value), self.assertRaisesRegex(ValueError, "原唱音量"):
                    app.mix_video(audio, audio, audio, value)
            with self.assertRaisesRegex(ValueError, "视频画面"):
                app.mix_video(audio, audio, audio, 25)

    def test_use_recorded_tracks_and_match_legacy_pairs(self):
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp)
            folder = job / "stems"
            folder.mkdir()
            inst = folder / "input_(Instrumental)_model.wav"
            voc = folder / "input_(Vocals)_model.wav"
            inst.touch()
            voc.touch()
            (folder / "input_(Instrumental)_other.wav").touch()
            with self.assertRaisesRegex(ValueError, "请先完成"):
                app.separated_tracks(job)
            app.write_status(job, state="done")
            self.assertEqual(app.separated_tracks(job), (inst, voc))
            new = [folder / "a.wav", folder / "b.wav"]
            for track in new:
                track.touch()
            app.write_status(job, stem_files=[p.name for p in new])
            self.assertEqual(app.separated_tracks(job), tuple(new))
            new[0].unlink()
            with self.assertRaisesRegex(ValueError, "缺少分离音轨"):
                app.separated_tracks(job)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires ffmpeg and ffprobe")
class MixVideoMediaTests(unittest.TestCase):
    def test_transcode_and_trim_long_audio(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source.mkv"
            audio = Path(tmp) / "track.wav"
            subprocess.run([
                "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=red:s=96x64:r=20:d=1",
                "-c:v", "ffv1", str(source), "-f", "lavfi", "-i", "anullsrc=d=3", str(audio)
            ], check=True)
            output = app.mix_video(source, audio, audio, 50)
            self.assertEqual(app.probe_media(output)["video_codec"], "h264")
            duration = subprocess.check_output([
                "ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(output)
            ])
            self.assertAlmostEqual(float(duration), 1, delta=0.05)

    def test_full_picture_and_vocal_gain(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = folder / "原视频 测试.mp4"
            inst, voc = folder / "inst.wav", folder / "voc.wav"
            # 左声道只有伴奏，右声道只有人声，两者均短于原视频。
            subprocess.run([
                "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=96x64:r=10:d=3",
                "-f", "lavfi", "-i", "anoisesrc=d=3:r=44100",
                "-c:v", "libx264", "-c:a", "aac", str(source),
            ], check=True)
            for path, channels in [(inst, "c0=c0|c1=0*c0"), (voc, "c0=0*c0|c1=c0")]:
                subprocess.run([
                    "ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    f"anoisesrc=d=2:r=44100:a=0.1:seed=123,pan=stereo|{channels}", str(path)
                ], check=True)
            original = source.read_bytes()

            def video_stream(path):
                return subprocess.check_output([
                    "ffmpeg", "-v", "error", "-i", str(path), "-map", "0:v", "-c:v", "copy",
                    "-f", "h264", "-"
                ])

            gains = {}
            for percent in (0, 25, 100):
                output = app.mix_video(source, inst, voc, percent)
                self.assertEqual(video_stream(output), video_stream(source))
                meta = json.loads(subprocess.check_output([
                    "ffprobe", "-v", "error", "-show_entries", "stream=codec_name,duration",
                    "-of", "json", str(output)
                ]))["streams"]
                self.assertEqual([s["codec_name"] for s in meta], ["h264", "aac"])
                for stream in meta:
                    self.assertAlmostEqual(float(stream["duration"]), 3, delta=0.05)
                pcm = array.array("h", subprocess.check_output([
                    "ffmpeg", "-v", "error", "-i", str(output), "-t", "1.5",
                    "-f", "s16le", "-ac", "2", "-"
                ]))
                gains[percent] = [math.sqrt(sum(x*x for x in pcm[i::2]) / (len(pcm)/2)) for i in (0, 1)]
            self.assertGreater(gains[100][1], 100)
            self.assertGreater(gains[0][0], 100)
            self.assertLess(gains[0][1], 1)
            self.assertAlmostEqual(gains[25][1] / gains[100][1], 0.25, delta=0.02)
            self.assertAlmostEqual(gains[0][0] / gains[100][0], 1, delta=0.03)
            self.assertEqual(source.read_bytes(), original)
