import os
import wave
import struct
import tempfile
import unittest
import numpy as np

from core.layout_engine import (
    LayoutBox,
    resolve_label_collisions,
    get_safe_zone_rect,
    auto_scale_text_size,
    apply_composition_preset,
    adapt_scene_for_aspect,
)
from graphics.typography_engine import (
    parse_rich_tokens,
    wrap_rich_text,
    load_paired_font,
    compute_word_timings,
    render_rich_text_block,
)
from graphics.caption_engine import (
    parse_srt,
    split_long_subtitles,
    detect_caption_issues,
    build_synced_captions,
    detect_narration_beats,
)


class TestPhase2AnimationAndComposition(unittest.TestCase):
    def test_01_label_collision_and_poi_avoidance(self):
        # Simulasi label Malaysia, Indonesia, Singapura bertumpuk di Selat Malaka
        poi_singapore = [(540.0, 540.0, 45.0)]
        boxes = [
            LayoutBox("idn", x=540.0, y=540.0, w=160.0, h=42.0, priority=8),
            LayoutBox("mys", x=545.0, y=542.0, w=150.0, h=42.0, priority=6),
            LayoutBox("sgp", x=542.0, y=538.0, w=140.0, h=40.0, priority=4),
        ]
        resolved = resolve_label_collisions(
            boxes, canvas_w=1080, canvas_h=1920, poi_circles=poi_singapore, min_gap=8.0
        )
        sx0, sy0, sx1, sy1 = get_safe_zone_rect(1080, 1920)

        # Pastikan tidak ada pasangan box yang masih bertumpuk & semua di dalam safe zone
        for i in range(len(resolved)):
            b = resolved[i]
            self.assertGreaterEqual(b.left, sx0 - 1.0)
            self.assertLessEqual(b.right, sx1 + 1.0)
            self.assertGreaterEqual(b.top, sy0 - 1.0)
            self.assertLessEqual(b.bottom, sy1 + 1.0)
            for j in range(i + 1, len(resolved)):
                a = resolved[j]
                ov_x = (a.w + b.w) * 0.5 - abs(a.x - b.x)
                ov_y = (a.h + b.h) * 0.5 - abs(a.y - b.y)
                self.assertFalse(ov_x > 0 and ov_y > 0, f"Box {a.box_id} dan {b.box_id} masih bertumpuk")

    def test_02_presets_and_responsive_adaptation(self):
        short_sz = auto_scale_text_size("Selat Malaka", 64)
        long_sz = auto_scale_text_size("Jalur perdagangan maritim tersibuk di dunia sejak abad ke-15", 64)
        self.assertEqual(short_sz, 64)
        self.assertLess(long_sz, 64)

        scene_16_9 = {
            "meta": {"width": 1920, "height": 1080, "preset": "geopolitical_intelligence"},
            "scenes": [
                {
                    "start": 0.0,
                    "end": 8.0,
                    "docCard": [{"t": 1.0, "pos": [0.25, 0.5], "w": 700, "title": "Arsip"}],
                    "barChart": [{"t": 2.0, "pos": [0.76, 0.5], "w": 760}],
                }
            ],
        }
        styled = apply_composition_preset(scene_16_9)
        self.assertEqual(styled["meta"]["font_pairing"], "johnny_harris_map")

        adapted = adapt_scene_for_aspect(styled, 1080, 1920)
        self.assertEqual(adapted["meta"]["width"], 1080)
        self.assertEqual(adapted["meta"]["height"], 1920)
        # Kartu kiri (x=0.25) dan grafik kanan (x=0.76) berpindah ke tengah secara vertikal
        self.assertEqual(adapted["scenes"][0]["docCard"][0]["pos"][0], 0.5)
        self.assertEqual(adapted["scenes"][0]["barChart"][0]["pos"][0], 0.5)
        self.assertLess(adapted["scenes"][0]["barChart"][0]["pos"][1], 0.70)

    def test_03_typography_rich_wrapping_and_render(self):
        tokens = parse_rich_tokens("Kontrol *Selat Malaka* adalah ==kunci== ~geopolitik~.")
        styles = [s for _, s in tokens if s != "plain"]
        self.assertEqual(styles, ["hl", "inv", "wave"])

        font = load_paired_font("heading", 36, "vox_editorial")
        lines = wrap_rich_text("Ini adalah pengujian pemecahan baris *otomatis* berbasis lebar piksel aktual.", 340, font)
        self.assertGreaterEqual(len(lines), 2)

        timings = compute_word_timings("Satu, dua tiga.", start_t=1.0, end_t=4.0)
        self.assertEqual(len(timings), 3)
        self.assertAlmostEqual(timings[0]["t_start"], 1.0, places=3)
        self.assertAlmostEqual(timings[-1]["t_end"], 4.0, places=3)

        img = render_rich_text_block("Fakta *Penting* ==2026==", max_width_px=500, active_word_idx=1)
        self.assertEqual(img.mode, "RGBA")
        self.assertGreater(img.width, 64)

    def test_04_srt_import_and_narration_beat_detector(self):
        srt_sample = """1
00:00:00,500 --> 00:00:04,500
Selat Malaka menghubungkan Samudra Hindia dan Laut Cina Selatan dengan lalu lintas kapal sangat padat.

2
00:00:04,800 --> 00:00:07,200
Lebih dari seperempat perdagangan dunia lewat di sini.
"""
        parsed = parse_srt(srt_sample)
        self.assertEqual(len(parsed), 2)

        synced_shorts = build_synced_captions(parsed, is_portrait=True, style="vox_box")
        self.assertGreaterEqual(len(synced_shorts), 3)  # Kalimat pertama otomatis terpecah
        self.assertEqual(synced_shorts[0]["pos"], [0.5, 0.73])

        issues = detect_caption_issues([{"t": 0.0, "until": 0.4, "text": "Teks ini terlalu panjang untuk dibaca dalam waktu sangat singkat"}])
        self.assertGreaterEqual(len(issues), 2)

        # Uji Narration Beat Detector dengan file WAV sintetis (hening -> bicara -> jeda -> puncak)
        with tempfile.TemporaryDirectory() as tmp:
            wav_path = os.path.join(tmp, "test_vo.wav")
            sr = 16000
            t = np.linspace(0, 4.0, sr * 4, endpoint=False)
            sig = np.zeros_like(t)
            # 0.0 - 0.5s: hening; 0.5 - 1.5s: bicara normal
            sig[int(0.5 * sr):int(1.5 * sr)] = 0.25 * np.sin(2 * np.pi * 220 * t[int(0.5 * sr):int(1.5 * sr)])
            # 1.5 - 2.1s: jeda 0.6 detik; 2.1 - 3.5s: bicara kembali + lonjakan penekanan di 3.6s
            sig[int(2.1 * sr):int(3.5 * sr)] = 0.25 * np.sin(2 * np.pi * 220 * t[int(2.1 * sr):int(3.5 * sr)])
            sig[int(3.6 * sr):int(3.9 * sr)] = 0.85 * np.sin(2 * np.pi * 330 * t[int(3.6 * sr):int(3.9 * sr)])

            pcm = (sig * 32767).astype(np.int16)
            with wave.open(wav_path, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(sr)
                wf.writeframes(pcm.tobytes())

            beats = detect_narration_beats(wav_path)
            beat_types = {b["type"] for b in beats}
            self.assertIn("pause_end", beat_types)
            self.assertIn("emphasis_peak", beat_types)


if __name__ == "__main__":
    unittest.main(verbosity=2)
