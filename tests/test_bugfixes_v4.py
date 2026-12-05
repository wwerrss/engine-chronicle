import logging
# -*- coding: utf-8 -*-
import os
import unittest
import numpy as np
logger = logging.getLogger(__name__)
try:
    from shapely.geometry import LineString
except ImportError as _exc:
    logger.warning("[module_init] gagal memuat modul opsional (shapely.geometry): %s", _exc)
    LineString = None

from render import Renderer, ELEMENT_REGISTRY
from core.scene_validator import validate_scene
from maps.earth_assets import resolve_geojson_path
from plugins.vehicle_vfx_v4 import route_maritime_waypoints, _get_land_union_deg

_GEOJSON_PATH = resolve_geojson_path("ne_50m_admin_0_countries.geojson")


class TestV4Bugfixes(unittest.TestCase):
    def test_01_country_highlight_changes_pixels(self):
        base_scene = {
            "meta": {"title": "Test Highlight", "width": 640, "height": 360, "fps": 30},
            "scenes": [{"start": 0.0, "end": 3.0, "cam": {"from": [118.0, -2.5, 45.0], "to": [118.0, -2.5, 45.0]}}],
        }
        hi_scene = {
            "meta": {"title": "Test Highlight", "width": 640, "height": 360, "fps": 30},
            "scenes": [{
                "start": 0.0,
                "end": 3.0,
                "cam": {"from": [118.0, -2.5, 45.0], "to": [118.0, -2.5, 45.0]},
                "region": [{"name": "Indonesia", "fill": "#FF2A2A", "alpha": 0.85, "outline": "#FFFFFF"}],
            }],
        }
        cfg = {"width": 640, "height": 360, "fps": 30, "ssaa": 1, "geojson": "ne_50m_admin_0_countries.geojson"}
        img_plain = np.asarray(Renderer(base_scene, cfg).render(1.5), dtype=np.float32)
        img_hi = np.asarray(Renderer(hi_scene, cfg).render(1.5), dtype=np.float32)

        diff = np.abs(img_hi - img_plain).mean(axis=-1)
        self.assertGreater(int(np.sum(diff > 20.0)), 1500, "Highlight negara Indonesia gagal mengubah warna piksel peta!")
        self.assertGreater(float(np.mean(img_hi[..., 0] - img_plain[..., 0])), 1.5, "Kanal merah tidak meningkat!")

    def test_02_camera_center_zoom_support(self):
        s1 = {"meta": {"width": 320, "height": 180}, "scenes": [{"start": 0, "end": 2, "cam": {"center": [106.8, -6.2], "zoom": 4.5}}]}
        s2 = {"meta": {"width": 320, "height": 180}, "scenes": [{"start": 0, "end": 2, "cam": {"center": [-74.0, 40.7], "zoom": 4.5}}]}
        cfg = {"width": 320, "height": 180, "fps": 30, "ssaa": 1, "geojson": "ne_50m_admin_0_countries.geojson"}
        r1 = Renderer(s1, cfg)
        r2 = Renderer(s2, cfg)
        self.assertAlmostEqual(r1.scenes[0]["_from"][0], 106.8, places=2)
        self.assertAlmostEqual(r2.scenes[0]["_from"][0], -74.0, places=2)
        self.assertFalse(np.array_equal(np.asarray(r1.render(0.5)), np.asarray(r2.render(0.5))))

    def test_03_validator_no_false_positives(self):
        doc = {
            "meta": {"width": 1280, "height": 720, "fps": 30},
            "scenes": [{
                "start": 0.0,
                "end": 5.0,
                "basemap": {"style": "dark"},
                "cityPin": [{"t": 0.2, "pos": [106.845, -6.208], "name": "JAKARTA"}],
            }],
        }
        rep = validate_scene(doc, registered_elements=set(ELEMENT_REGISTRY.keys()))
        self.assertTrue(rep.is_valid, f"Validator error: {rep.errors}")
        self.assertEqual(len(rep.warnings), 0, f"Validator masih memberi warning palsu: {rep.warnings}")

    @unittest.skipIf(LineString is None, "shapely tidak terpasang di lingkungan ini")
    def test_04_ship_route_avoids_land(self):
        wps = route_maritime_waypoints([[95.32, 5.55], [112.75, -7.15]], avoid_land=True, buffer_deg=0.015)
        self.assertGreater(len(wps), 2, "Router maritim seharusnya menambahkan titik belok laut!")
        _, land_prep = _get_land_union_deg(_GEOJSON_PATH, buffer_deg=0.0)
        for i in range(len(wps) - 1):
            seg = LineString([wps[i], wps[i + 1]])
            self.assertFalse(land_prep.intersects(seg), f"Segmen laut {wps[i]} -> {wps[i+1]} masih memotong daratan!")


if __name__ == "__main__":
    unittest.main(verbosity=2)
