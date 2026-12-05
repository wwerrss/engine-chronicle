import os
import shutil
import tempfile
import unittest
import subprocess
import numpy as np

from video.video_decoder import (
    get_video_frame,
    set_proxy_mode,
    get_decoder_stats,
    shutdown_decoders,
)
from core.scene_validator import validate_scene
from audio_engine import synth_sfx, collect_sfx_events


class TestPhase1CoreStability(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp_dir = tempfile.TemporaryDirectory()
        cls.sample_vid = os.path.join(cls.tmp_dir.name, "sample_broll.mp4")
        ffmpeg_exe = shutil.which("ffmpeg")
        if not ffmpeg_exe:
            import imageio_ffmpeg
            ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
        subprocess.run(
            [
                ffmpeg_exe, "-y", "-f", "lavfi",
                "-i", "testsrc2=size=640x360:rate=30:duration=3",
                "-c:v", "libx264", "-pix_fmt", "yuv420p",
                cls.sample_vid, "-loglevel", "quiet",
            ],
            check=True,
        )

    @classmethod
    def tearDownClass(cls):
        shutdown_decoders()
        cls.tmp_dir.cleanup()

    def test_01_persistent_decoder_and_cache(self):
        shutdown_decoders()
        set_proxy_mode(False)

        # Decode berurutan 15 frame
        for i in range(15):
            img = get_video_frame(self.sample_vid, i / 30.0, target_size=(640, 360))
            self.assertEqual(img.size, (640, 360))

        # Ambil ulang frame ke-5 -> harus hit dari LRU cache
        _ = get_video_frame(self.sample_vid, 5 / 30.0, target_size=(640, 360))
        stats = get_decoder_stats()
        self.assertEqual(stats["active_streams"], 1)
        stream_info = next(iter(stats["streams"].values()))
        self.assertGreaterEqual(stream_info["hits"], 1)

    def test_02_proxy_rendering_mode(self):
        shutdown_decoders()
        set_proxy_mode(True, scale=0.5)
        img = get_video_frame(self.sample_vid, 0.5, target_size=(640, 360))
        self.assertEqual(img.size, (640, 360))
        stats = get_decoder_stats()
        self.assertTrue(stats["proxy_mode"])
        self.assertIn("320x180", next(iter(stats["streams"].keys())))
        set_proxy_mode(False)

    def test_03_scene_validator_rules(self):
        # 1. Scene valid
        valid_scene = {
            "meta": {"width": 1080, "height": 1920},
            "scenes": [
                {
                    "start": 0.0,
                    "end": 5.0,
                    "bg": "map",
                    "caption": [{"t": 0.5, "until": 4.5, "text": "Tes validasi"}],
                }
            ],
        }
        rep_ok = validate_scene(valid_scene)
        self.assertTrue(rep_ok.is_valid)

        # 2. Scene dengan video hilang -> harus GAGAL
        broken_scene = {
            "meta": {"width": 1080, "height": 1920},
            "scenes": [
                {
                    "start": 0.0,
                    "end": 5.0,
                    "video": [{"src": "tidak_ada_file.mp4", "t": 0.0, "until": 5.0}],
                }
            ],
        }
        rep_err = validate_scene(broken_scene)
        self.assertFalse(rep_err.is_valid)
        self.assertTrue(any("tidak ditemukan" in e for e in rep_err.errors))

    def test_04_deterministic_sfx_and_events(self):
        wav1 = os.path.join(self.tmp_dir.name, "sfx1.wav")
        wav2 = os.path.join(self.tmp_dir.name, "sfx2.wav")
        synth_sfx("paper", wav1)
        synth_sfx("paper", wav2)

        with open(wav1, "rb") as f1, open(wav2, "rb") as f2:
            self.assertEqual(f1.read(), f2.read(), "SFX harus 100% deterministik")

        sample_data = {
            "scenes": [
                {
                    "start": 10.0,
                    "end": 20.0,
                    "docCard": [{"t": 12.5, "title": "Bukti *penting*", "stamp": "Arsip"}],
                }
            ]
        }
        events = collect_sfx_events(sample_data)
        self.assertTrue(any(abs(ev.t - 13.4) < 0.05 for ev in events))


if __name__ == "__main__":
    unittest.main(verbosity=2)
