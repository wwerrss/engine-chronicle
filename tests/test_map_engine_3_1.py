import time
import unittest
import numpy as np

from maps.projection_engine import (
    GlobeCamera,
    project_forward,
    project_inverse,
    project_morph,
)
from maps.globe_engine import GlobeLighting, GlobeRenderer


class TestMapEnginePhase3_1(unittest.TestCase):
    def test_01_all_projections_roundtrip(self):
        test_lons = np.array([-120.0, -45.0, 0.0, 106.8, 140.0])
        test_lats = np.array([-35.0, -6.2, 0.0, 25.0, 52.0])

        for proj in ("mercator", "robinson", "equal_earth"):
            x, y, vis = project_forward(test_lons, test_lats, projection=proj, center_lon=15.0)
            self.assertTrue(np.all(vis))
            lon_inv, lat_inv, valid = project_inverse(x, y, projection=proj, center_lon=15.0)
            self.assertTrue(np.all(valid))
            np.testing.assert_allclose(lon_inv, test_lons, atol=1e-3)
            np.testing.assert_allclose(lat_inv, test_lats, atol=1e-3)

        # Uji orthographic 3D dengan tilt & orbit aktif
        x3, y3, vis3 = project_forward(
            np.array([105.0, 115.0]),
            np.array([-2.0, 5.0]),
            projection="orthographic",
            center_lon=108.0,
            center_lat=0.0,
            orbit_deg=18.0,
            tilt_deg=22.0,
        )
        self.assertTrue(np.all(vis3))
        lon3, lat3, valid3 = project_inverse(
            x3, y3,
            projection="orthographic",
            center_lon=108.0,
            center_lat=0.0,
            orbit_deg=18.0,
            tilt_deg=22.0,
        )
        self.assertTrue(np.all(valid3))
        np.testing.assert_allclose(lon3, [105.0, 115.0], atol=1e-4)
        np.testing.assert_allclose(lat3, [-2.0, 5.0], atol=1e-4)

    def test_02_equal_earth_vs_mercator_polar_scale(self):
        # Pada 70 derajat LU (Greenland), Mercator memperbesar skala ~2.9x dibanding ekuator,
        # sedangkan Equal Earth menyusutkan bentang X untuk mengompensasi tinggi Y (luas tetap akurat).
        x_eq_m, _, _ = project_forward([0.0, 10.0], [0.0, 0.0], "mercator")
        x_hi_m, _, _ = project_forward([0.0, 10.0], [70.0, 70.0], "mercator")
        self.assertAlmostEqual(x_hi_m[1] - x_hi_m[0], x_eq_m[1] - x_eq_m[0], places=4)

        x_eq_ee, _, _ = project_forward([0.0, 10.0], [0.0, 0.0], "equal_earth")
        x_hi_ee, _, _ = project_forward([0.0, 10.0], [70.0, 70.0], "equal_earth")
        self.assertLess(x_hi_ee[1] - x_hi_ee[0], (x_eq_ee[1] - x_eq_ee[0]) * 0.72)

    def test_03_camera_hierarchy_and_morph_continuity(self):
        cam_global = GlobeCamera.from_view_level("global", lon=105.0, lat=-2.0, orbit_deg=-10.0, morph_t=0.0)
        cam_city = GlobeCamera.from_view_level("city", lon=103.85, lat=1.29, orbit_deg=5.0, morph_t=1.0)
        cam_mid = cam_global.interpolate_to(cam_city, 0.5)

        self.assertGreater(cam_mid.zoom, cam_global.zoom)
        self.assertLess(cam_mid.zoom, cam_city.zoom)
        self.assertAlmostEqual(cam_mid.morph_t, 0.5, places=4)

        xm0, ym0, _ = project_morph(105.0, -2.0, morph_t=0.0, center_lon=105.0, center_lat=-2.0)
        xm1, ym1, _ = project_morph(105.0, -2.0, morph_t=1.0, center_lon=105.0, center_lat=-2.0)
        self.assertAlmostEqual(float(xm0), 0.0, places=4)
        self.assertAlmostEqual(float(xm1), 0.0, places=4)

    def test_04_globe_renderer_3d_relief_and_morph(self):
        renderer = GlobeRenderer(theme="geopolitical_dark")
        lighting = GlobeLighting(sun_lon=75.0, sun_lat=20.0, relief_strength=2.5, show_graticule=True)

        t0 = time.perf_counter()
        img_3d = renderer.render_frame(640, 360, GlobeCamera(center_lon=112.0, center_lat=-2.0, zoom=1.15, tilt_deg=14.0, morph_t=0.0), lighting)
        dt_3d = time.perf_counter() - t0

        img_morph = renderer.render_frame(640, 360, GlobeCamera(center_lon=112.0, center_lat=-2.0, zoom=1.0, morph_t=0.55), lighting)
        img_2d = renderer.render_frame(640, 360, GlobeCamera(center_lon=112.0, center_lat=-2.0, zoom=1.0, morph_t=1.0, flat_projection="equal_earth"), lighting)

        self.assertEqual(img_3d.size, (640, 360))
        self.assertEqual(img_morph.size, (640, 360))
        self.assertEqual(img_2d.size, (640, 360))
        self.assertGreater(float(np.asarray(img_3d).std()), 15.0)
        print(f"\n[Benchmark 3D Globe 640x360] Waktu render: {dt_3d*1000:.1f} ms ({1.0/max(1e-4, dt_3d):.1f} FPS)")


if __name__ == "__main__":
    unittest.main(verbosity=2)
