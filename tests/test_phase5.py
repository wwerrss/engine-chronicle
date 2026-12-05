import math
import os
import tempfile
import unittest
import numpy as np

from audio.broadcast_mixer import (
    BroadcastMixConfig,
    SAMPLE_RATE,
    compute_sidechain_ducking_gain,
    measure_integrated_lufs,
    mix_broadcast_stems,
    normalize_to_lufs,
    save_wav_16bit,
)
from audio.foley_library import build_sfx_timeline_stem, synthesize_foley
from audio_engine import render_broadcast_audio_track


class TestPhase5BroadcastAudioEngine(unittest.TestCase):
    def test_01_sidechain_auto_ducking_attenuates_music_during_voice(self):
        sr = SAMPLE_RATE
        dur = 4.0
        n = int(dur * sr)
        t = np.arange(n, dtype=np.float32) / sr

        # Narasi aktif hanya pada detik 1.0 sampai 2.5
        voice = np.zeros((n, 2), dtype=np.float32)
        v_mask = (t >= 1.0) & (t <= 2.5)
        voice[v_mask, 0] = 0.35 * np.sin(2.0 * math.pi * 220.0 * t[v_mask])
        voice[v_mask, 1] = voice[v_mask, 0]

        gain = compute_sidechain_ducking_gain(voice, sample_rate=sr, duck_db=-12.0)
        gain_before = float(np.mean(gain[int(0.2 * sr) : int(0.8 * sr)]))
        gain_during = float(np.mean(gain[int(1.2 * sr) : int(2.3 * sr)]))
        gain_after = float(np.mean(gain[int(3.2 * sr) : int(3.8 * sr)]))

        self.assertGreater(gain_before, 0.95)
        self.assertLess(gain_during, 0.35)
        self.assertGreater(gain_after, 0.90)

    def test_02_lufs_measurement_and_broadcast_normalization(self):
        sr = SAMPLE_RATE
        t = np.arange(3 * sr, dtype=np.float32) / sr
        tone = 0.05 * np.sin(2.0 * math.pi * 440.0 * t)
        stereo = np.stack([tone, tone], axis=-1)

        normed = normalize_to_lufs(stereo, target_lufs=-14.0, ceiling_db=-1.0, sample_rate=sr)
        measured = measure_integrated_lufs(normed, sample_rate=sr)
        self.assertAlmostEqual(measured, -14.0, delta=0.35)
        self.assertLessEqual(float(np.max(np.abs(normed))), 0.892)

    def test_03_documentary_foley_library_and_timeline(self):
        for preset in ("map_zoom_whoosh", "border_draw_tick", "chokepoint_alert", "stamp_thud", "ambient_intel_room"):
            buf = synthesize_foley(preset, duration_sec=0.6, sample_rate=SAMPLE_RATE)
            self.assertEqual(buf.shape[1], 2)
            self.assertGreater(float(np.max(np.abs(buf))), 0.05)

        stem = build_sfx_timeline_stem(
            duration_sec=3.0,
            events=[
                {"t": 0.2, "preset": "map_zoom_whoosh", "duration": 0.8},
                {"t": 1.5, "preset": "chokepoint_alert", "duration": 0.7},
            ],
        )
        self.assertEqual(stem.shape, (3 * SAMPLE_RATE, 2))

    def test_04_multitrack_mix_and_wav_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_wav = os.path.join(tmp, "broadcast_master.wav")
            scene = {
                "meta": {
                    "broadcast_audio": {
                        "target_lufs": -14.0,
                        "ambience_preset": "ambient_intel_room",
                        "sfx_events": [{"t": 0.5, "preset": "stamp_thud", "duration": 0.5}],
                    }
                },
                "map3d": [{"t": 0.0, "until": 3.0}],
            }
            res = render_broadcast_audio_track(scene, duration_sec=3.0, out_wav_path=out_wav)
            self.assertTrue(os.path.isfile(out_wav))
            self.assertGreater(os.path.getsize(out_wav), 100000)
            self.assertAlmostEqual(res["integrated_lufs"], -14.0, delta=0.4)


if __name__ == "__main__":
    unittest.main(verbosity=2)
