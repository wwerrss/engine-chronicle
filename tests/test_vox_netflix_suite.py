# -*- coding: utf-8 -*-
import os
import tempfile
import unittest

import numpy as np

from render import ELEMENT_REGISTRY, Renderer, load_plugins
from audio.foley_library import synthesize_foley
from core.scene_validator import validate_scene
import sys as _sys, pathlib as _pl; _ld = str(_pl.Path(__file__).resolve().parent.parent / "_arsip" / "legacy_cleanup"); _sys.path.insert(0, _ld) if _ld not in _sys.path else None
from smart_director import direct_documentary, parse_srt
from v4_sound_designer import build_master_audio, extract_foley_events


class TestVoxNetflixSuite(unittest.TestCase):
    def test_01_new_elements_registered_and_render(self):
        load_plugins()
        expected = {
            "donutChart",
            "kineticQuote",
            "redactionReveal",
            "splitScreen",
            "reconOverlay",
            "netflixTitle",
            "audioWaveform",
        }
        self.assertTrue(expected.issubset(set(ELEMENT_REGISTRY.keys())))

        scene_doc = {
            "meta": {"title": "Test Vox Netflix", "width": 640, "height": 360, "fps": 30},
            "scenes": [
                {
                    "start": 0.0,
                    "end": 4.0,
                    "bg": "black",
                    "donutChart": [{"t": 0.0, "until": 4.0, "title": "SHARE", "slices": [{"label": "A", "value": 70, "color": "#F4B942"}, {"label": "B", "value": 30, "color": "#3A86FF"}]}],
                    "kineticQuote": [{"t": 0.0, "until": 4.0, "text": "Fakta *penting* ~krisis~ global."}],
                    "redactionReveal": [{"t": 0.0, "until": 4.0, "reveal_at": 0.5, "lines": ["Operation [CLASSIFIED]"]}],
                    "splitScreen": [{"t": 0.0, "until": 4.0}],
                    "reconOverlay": [{"t": 0.0, "until": 4.0, "label": "SAT-01"}],
                    "audioWaveform": [{"t": 0.0, "until": 4.0, "speaker": "SOURCE"}],
                    "netflixTitle": [{"t": 0.0, "until": 4.0, "title": "CHAPTER ONE"}],
                }
            ],
        }
        cfg = {"width": 640, "height": 360, "fps": 30, "ssaa": 1, "geojson": "ne_50m_admin_0_countries.geojson"}
        img = Renderer(scene_doc, cfg).render(1.2)
        arr = np.asarray(img, dtype=np.uint8)
        self.assertEqual(arr.shape, (360, 640, 3))
        self.assertGreater(float(arr.mean()), 5.0)

    def test_02_cinematic_foley_and_auto_riser(self):
        for preset in ("tension_riser", "cinematic_braam", "shutter_click", "marker_scribble"):
            buf = synthesize_foley(preset, duration_sec=0.8)
            self.assertEqual(buf.ndim, 2)
            self.assertEqual(buf.shape[1], 2)
            self.assertGreater(float(np.max(np.abs(buf))), 0.05)

        doc = {
            "scenes": [
                {
                    "start": 0.0,
                    "end": 4.0,
                    "netflixTitle": [{"t": 1.5, "until": 3.5, "title": "EPISODE 1"}],
                    "redactionReveal": [{"t": 0.2, "until": 3.5, "reveal_at": 1.6, "lines": ["[TOP SECRET]"]}],
                }
            ]
        }
        evs = extract_foley_events(doc)
        presets = [e["preset"] for e in evs]
        self.assertIn("tension_riser", presets)
        self.assertIn("cinematic_braam", presets)
        self.assertIn("marker_scribble", presets)

    def test_03_smart_director_script_and_srt_and_audio(self):
        srt = (
            "1\n00:00:00,000 --> 00:00:04,000\nSelat Malaka adalah jalur vital dunia.\n\n"
            "2\n00:00:04,000 --> 00:00:08,000\nSebanyak 80 persen energi melewati Tiongkok.\n\n"
            "3\n00:00:08,000 --> 00:00:12,000\nDokumen rahasia tahun 1973 mengungkap fakta.\n"
        )
        beats = parse_srt(srt)
        self.assertEqual(len(beats), 3)

        for style in ("vox", "johnny_harris", "netflix"):
            doc = direct_documentary(srt, title="Jalur Energi", style=style, aspect="16:9")
            rep = validate_scene(doc, registered_elements=set(ELEMENT_REGISTRY.keys()))
            self.assertTrue(rep.is_valid, f"Validation failed for {style}: {rep.errors}")
            self.assertEqual(len(doc["scenes"]), 3)

        doc_vox = direct_documentary(
            "Indonesia berada di jalur strategis. Krisis militer memicu pengawasan satelit.",
            title="Nusantara",
            style="netflix",
            aspect="9:16",
        )
        self.assertEqual((doc_vox["meta"]["width"], doc_vox["meta"]["height"]), (1080, 1920))
        with tempfile.TemporaryDirectory() as tmp:
            wav_out = os.path.join(tmp, "master.wav")
            build_master_audio(doc_vox, vo_path=None, music_path=None, out_wav=wav_out)
            self.assertTrue(os.path.isfile(wav_out))
            self.assertGreater(os.path.getsize(wav_out), 10000)


if __name__ == "__main__":
    unittest.main(verbosity=2)
