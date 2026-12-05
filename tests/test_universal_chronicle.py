# -*- coding: utf-8 -*-
import inspect
import json
import os
import subprocess
import sys
import tempfile
import unittest
from PIL import Image

from core.smart_director_v2 import SmartDirectorV2, DirectorConfig
from core.scene_validator import validate_scene
from export.scene_cache_renderer import _scene_hash
from auto_media_fetcher import resolve_scene_media


class TestUniversalChronicleEngine(unittest.TestCase):
    """Pengujian kapabilitas dokumenter universal lintas-genre pada engine_chronicle."""

    def setUp(self):
        self.director = SmartDirectorV2(DirectorConfig(fps=24, output_width=1280, output_height=720))

    def _run_validator(self, doc):
        sig = inspect.signature(validate_scene)
        kwargs = {}
        if "check_files" in sig.parameters:
            kwargs["check_files"] = False
        return validate_scene(doc, **kwargs)

    def test_01_multi_genre_non_map_routing(self):
        cases = {
            "science": (
                "Sel kanker bermutasi melalui pembelahan DNA yang tidak terkendali di dalam inti sel.",
                "dark_grid",
                "systemDiagram",
            ),
            "biography": (
                "Pada tahun 1936, Bacharuddin Jusuf Habibie lahir sebagai tokoh visioner penerbangan.",
                "archival_bokeh",
                "eraScrubber",
            ),
            "economics": (
                "Inflasi global melonjak dari 2.1 persen menjadi 8.5 persen akibat gangguan rantai pasok.",
                "dark_grid",
                "metricDelta",
            ),
            "history": (
                "Sejarah mencatat revolusi industri mengubah peradaban manusia pada abad ke-19.",
                "studio_paper",
                "archivalHeadline",
            ),
            "crime": (
                "Investigasi mengungkap dokumen rahasia yang bocor terkait skandal korupsi besar.",
                "editorial_gradient",
                "redactionReveal",
            ),
        }
        for genre_expected, (script, expected_bg, expected_elem) in cases.items():
            with self.subTest(genre=genre_expected):
                doc = self.director.direct(script, genre="auto", style_preset="auto")
                self.assertEqual(doc["meta"]["genre"], genre_expected)
                sc0 = doc["scenes"][0]
                self.assertEqual(sc0["bg"], expected_bg)
                self.assertNotIn("cinemaMap", sc0)
                self.assertIn(expected_elem, sc0)
                rep = self._run_validator(doc)
                self.assertTrue(rep.is_valid, f"Validasi gagal untuk {genre_expected}: {rep.errors}")

    def test_02_geopolitics_retains_cinema_map(self):
        script = "Selat Hormuz menjadi jalur strategis kapal tanker minyak antara Teluk Persia dan Samudra Hindia."
        doc = self.director.direct(script, genre="auto", style_preset="auto")
        self.assertEqual(doc["meta"]["genre"], "geopolitics")
        self.assertIn("cinemaMap", doc["scenes"][0])

    def test_03_all_studio_backgrounds_and_specialist_elements_render(self):
        render_script = os.path.abspath("render.py")
        geojson_file = os.path.abspath("ne_50m_admin_0_countries.geojson")
        scene_doc = {
            "meta": {"title": "UNIVERSAL STUDIO TEST", "width": 640, "height": 360, "fps": 24},
            "scenes": [
                {
                    "start": 0.0, "end": 2.0, "bg": "dark_grid",
                    "systemDiagram": [{"t": 0.0, "until": 2.0, "title": "SISTEM"}],
                    "anatomyCallout": [{"t": 0.1, "until": 2.0, "target": [0.4, 0.5], "pos": [0.7, 0.3], "title": "Inti", "body": "Detail"}],
                },
                {
                    "start": 2.0, "end": 4.0, "bg": "studio_paper",
                    "profileDossier": [{"t": 2.0, "until": 4.0, "name": "Nikola Tesla", "years": "1856 - 1943", "role": "Penemu", "quote": "Masa depan milik mereka."}],
                    "eraScrubber": [{"t": 2.0, "until": 4.0, "start_year": 1850, "end_year": 1950, "focus_year": 1899}],
                },
                {
                    "start": 4.0, "end": 6.0, "bg": "archival_bokeh",
                    "archivalHeadline": [{"t": 4.0, "until": 6.0, "headline": "Penemuan Besar Abad Ini"}],
                    "processSteps": [{"t": 4.0, "until": 6.0, "pos": [0.5, 0.78]}],
                },
                {
                    "start": 6.0, "end": 8.0, "bg": "light_clean",
                    "milestoneChart": [{"t": 6.0, "until": 8.0, "title": "Grafik Pertumbuhan"}],
                    "proportionalTreemap": [{"t": 6.0, "until": 8.0, "pos": [0.5, 0.5]}],
                },
                {
                    "start": 8.0, "end": 10.0, "bg": "editorial_gradient",
                    "metricDelta": [{"t": 8.0, "until": 10.0, "title": "Perbandingan"}],
                },
            ],
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            sc_path = os.path.join(tmpdir, "studio_test.json")
            with open(sc_path, "w", encoding="utf-8") as f:
                json.dump(scene_doc, f)
            res = subprocess.run(
                [
                    sys.executable, render_script,
                    "--scene", sc_path,
                    "--geojson", geojson_file,
                    "--preview", "1.0", "3.0", "5.0", "7.0", "9.0",
                    "--ssaa", "1",
                ],
                cwd=tmpdir,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, f"Render studio gagal: {res.stderr}")
            for t_str in ("0001.00", "0003.00", "0005.00", "0007.00", "0009.00"):
                png_path = os.path.join(tmpdir, f"preview_{t_str}.png")
                self.assertTrue(os.path.isfile(png_path), f"Frame {png_path} tidak terbentuk")
                with Image.open(png_path) as im:
                    self.assertEqual(im.size, (640, 360))

    def test_04_scene_hash_deterministic(self):
        sc = {"start": 0.0, "end": 4.0, "bg": "dark_grid"}
        h1 = _scene_hash(sc, None, 1280, 720, 24, 1, True, "ne_50m_admin_0_countries.geojson", ".")
        h2 = _scene_hash(sc, None, 1280, 720, 24, 1, True, "ne_50m_admin_0_countries.geojson", ".")
        self.assertEqual(h1, h2)
        self.assertEqual(len(h1), 16)

    def test_05_offline_media_fallback_for_profile_dossier(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            sc_file = os.path.join(tmpdir, "scene.json")
            media_dir = os.path.join(tmpdir, "media")
            with open(sc_file, "w", encoding="utf-8") as f:
                json.dump({
                    "meta": {"title": "TEST"},
                    "scenes": [{
                        "start": 0.0, "end": 4.0, "bg": "studio_paper",
                        "profileDossier": [{"t": 0.0, "until": 4.0, "name": "Tokoh Fiktif Unik XYZ987654"}],
                    }],
                }, f)
            count = resolve_scene_media(sc_file, media_dir=media_dir, allow_offline_fallback=True)
            self.assertEqual(count, 1)
            with open(sc_file, "r", encoding="utf-8") as f:
                updated = json.load(f)
            photo = updated["scenes"][0]["profileDossier"][0].get("photo", "")
            self.assertTrue(os.path.isfile(photo))


if __name__ == "__main__":
    unittest.main()
