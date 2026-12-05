import json
import os
import tempfile
import unittest

from export.production_pipeline import adapt_scene_format, run_production_pipeline
from export.storyboard_generator import generate_documentary_scene, render_storyboard_sheet


class TestPhase6ProductionPipeline(unittest.TestCase):
    def test_01_script_to_documentary_scene_generation(self):
        script = (
            "Selat Malaka menjadi jalur vital pelayaran dunia. "
            "Kapal kargo bergerak dari Singapura melewati Batam menuju Jakarta. "
            "Peta datar Equal Earth memperlihatkan proporsi wilayah Nusantara secara akurat."
        )
        scene = generate_documentary_scene(script, title="JALUR LOGISTIK NUSANTARA")
        self.assertIn("meta", scene)
        self.assertIn("map3d", scene)
        self.assertIn("caption", scene)
        self.assertGreaterEqual(len(scene["map3d"]), 3)
        # Shot terakhir otomatis melakukan morph ke peta datar 2D (morph=1.0)
        self.assertEqual(scene["map3d"][-1]["cam_to"]["morph"], 1.0)

    def test_02_storyboard_contact_sheet_png(self):
        script = "Selat Malaka merupakan titik sempit perdagangan global. Armada kapal menuju Singapura dan Jakarta."
        scene = generate_documentary_scene(script, title="TEST STORYBOARD")
        with tempfile.TemporaryDirectory() as tmp:
            sb_png = os.path.join(tmp, "storyboard.png")
            img = render_storyboard_sheet(scene, out_png_path=sb_png, thumb_w=320, thumb_h=180, cols=2)
            self.assertTrue(os.path.isfile(sb_png))
            self.assertGreater(img.width, 600)
            self.assertGreater(img.height, 200)

    def test_03_multi_aspect_format_adaptation(self):
        scene = generate_documentary_scene("Jakarta dan Surabaya adalah pusat maritim utama Indonesia.")
        s_vertical = adapt_scene_format(scene, aspect="9:16")
        s_square = adapt_scene_format(scene, aspect="1:1")
        self.assertEqual((s_vertical["meta"]["width"], s_vertical["meta"]["height"]), (1080, 1920))
        self.assertEqual((s_square["meta"]["width"], s_square["meta"]["height"]), (1080, 1080))

    def test_04_end_to_end_production_manifest_and_audio_master(self):
        script = "Selat Malaka menghubungkan Samudra Hindia dengan Singapura dan Jakarta."
        scene = generate_documentary_scene(script, title="MASTER TEST V3")
        with tempfile.TemporaryDirectory() as tmp:
            manifest = run_production_pipeline(
                scene_data=scene,
                out_dir=tmp,
                formats=("16:9", "9:16"),
                render_video=False,
                base_dir=".",
            )
            self.assertTrue(os.path.isfile(manifest["storyboard_png"]))
            self.assertTrue(os.path.isfile(manifest["audio_master"]["wav_path"]))
            self.assertTrue(os.path.isfile(manifest["manifest_json"]))
            self.assertEqual(len(manifest["deliverables"]), 2)
            self.assertAlmostEqual(manifest["audio_master"]["integrated_lufs"], -14.0, delta=0.5)


if __name__ == "__main__":
    unittest.main(verbosity=2)
