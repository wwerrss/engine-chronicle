# -*- coding: utf-8 -*-
import unittest
import numpy as np

from render import ELEMENT_REGISTRY, Renderer, load_plugins
from audio.foley_library import synthesize_foley
from core.scene_validator import validate_scene
import sys as _sys, pathlib as _pl; _ld = str(_pl.Path(__file__).resolve().parent.parent / "_arsip" / "legacy_cleanup"); _sys.path.insert(0, _ld) if _ld not in _sys.path else None
from smart_director import direct_documentary


class TestV6Masterpiece(unittest.TestCase):
    def test_01_all_v6_elements_registered_and_render(self):
        load_plugins()
        expected = {
            "paperMap",
            "sketchArrow",
            "inkCircle",
            "volumetricClouds",
            "rainStorm",
            "atmosphereParticles",
            "cameraShake",
            "lumetriGrade",
            "lightLeak",
            "chromaticSplit",
            "archiveGlitch",
        }
        self.assertTrue(expected.issubset(set(ELEMENT_REGISTRY.keys())))

        scene_doc = {
            "meta": {"title": "Test V6 Masterpiece", "width": 640, "height": 360, "fps": 30},
            "scenes": [
                {
                    "start": 0.0,
                    "end": 4.0,
                    "bg": "map",
                    "cam": {"from": [105.0, -4.0, 28.0], "to": [108.0, -2.0, 22.0]},
                    "paperMap": [{"t": 0.0, "until": 4.0, "style": "parchment", "relief": 1.4, "folds": True, "compass": True}],
                    "volumetricClouds": [{"t": 0.0, "until": 4.0, "opacity": 0.35}],
                    "sketchArrow": [{"t": 0.0, "until": 4.0, "from": [0.2, 0.7], "to": [0.5, 0.5]}],
                    "inkCircle": [{"t": 0.0, "until": 4.0, "pos": [0.5, 0.5], "rx": 60, "ry": 40}],
                    "atmosphereParticles": [{"t": 0.0, "until": 4.0, "mode": "dust", "count": 40}],
                    "rainStorm": [{"t": 0.0, "until": 4.0, "intensity": 1.0, "lightning": True}],
                    "archiveGlitch": [{"t": 0.0, "until": 4.0, "intensity": 0.4, "timecode": True}],
                    "lumetriGrade": [{"t": 0.0, "until": 4.0, "preset": "teal_orange", "strength": 0.6}],
                    "chromaticSplit": [{"t": 0.0, "until": 4.0, "amount": 2}],
                    "cameraShake": [{"t": 0.0, "until": 4.0, "mode": "handheld", "intensity": 4.0}],
                    "lightLeak": [{"t": 0.0, "until": 4.0, "style": "amber_burn", "intensity": 0.5}],
                }
            ],
        }
        cfg = {"width": 640, "height": 360, "fps": 30, "ssaa": 1, "geojson": "ne_50m_admin_0_countries.geojson"}
        img = Renderer(scene_doc, cfg).render(0.8)
        arr = np.asarray(img, dtype=np.uint8)
        self.assertEqual(arr.shape, (360, 640, 3))
        self.assertGreater(float(arr.std()), 15.0)

    def test_02_new_foley_presets(self):
        for preset in ("thunder_clap", "glitch_static"):
            buf = synthesize_foley(preset, duration_sec=0.9)
            self.assertEqual(buf.ndim, 2)
            self.assertEqual(buf.shape[1], 2)
            self.assertGreater(float(np.max(np.abs(buf))), 0.05)

    def test_03_smart_director_v6_johnny_harris_and_netflix(self):
        load_plugins()
        script = (
            "Pegunungan Bukit Barisan membentang di sepanjang Sumatra. "
            "Badai krisis militer memicu pengawasan satelit di laut."
        )
        for style in ("johnny_harris", "netflix"):
            doc = direct_documentary(script, title="V6 Test", style=style)
            rep = validate_scene(doc, registered_elements=set(ELEMENT_REGISTRY.keys()))
            self.assertTrue(rep.is_valid, f"{style} validation failed: {rep.errors}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
