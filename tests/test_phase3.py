import unittest
import numpy as np
from PIL import Image

from maps.projection_engine import GlobeCamera
from maps.globe_engine import GlobeLighting, GlobeRenderer
from maps.geodata_manager import (
    DEFAULT_LOCATIONS,
    load_geojson_rings,
    render_borders,
    render_cities,
    render_ocean_currents,
)
from maps.route_engine import GeoRoute, generate_great_circle_route, render_routes


class TestPhase3GeopoliticalMapEngine(unittest.TestCase):
    def test_01_border_and_ocean_currents_on_3d_globe(self):
        renderer = GlobeRenderer(theme="geopolitical_dark")
        cam = GlobeCamera(center_lon=108.0, center_lat=-2.0, zoom=1.6, tilt_deg=12.0, morph_t=0.0)
        base_img = renderer.render_frame(640, 360, cam=cam, lighting=GlobeLighting())

        rings_builtin = load_geojson_rings("indonesia_core")
        rings_file = load_geojson_rings("batas_contoh.geojson")
        self.assertGreaterEqual(len(rings_builtin), 5)
        self.assertGreaterEqual(len(rings_file), 1)

        with_borders = render_borders(base_img, rings_builtin + rings_file, cam=cam)
        with_currents = render_ocean_currents(with_borders, cam=cam, t=1.5)

        diff = np.abs(np.asarray(with_currents, dtype=np.float32) - np.asarray(base_img, dtype=np.float32)).mean()
        self.assertGreater(diff, 0.2, "Batas wilayah dan arus laut harus tergambar jelas di atas globe")

    def test_02_city_engine_lod_and_collision_free(self):
        renderer = GlobeRenderer(theme="satellite_natural")
        cam_regional = GlobeCamera.from_view_level("regional", lon=104.0, lat=0.5, morph_t=0.0)
        base_img = renderer.render_frame(720, 405, cam=cam_regional)

        with_cities = render_cities(base_img, cam=cam_regional, locations=DEFAULT_LOCATIONS, t=0.8)
        diff = np.abs(np.asarray(with_cities, dtype=np.float32) - np.asarray(base_img, dtype=np.float32)).mean()
        self.assertGreater(diff, 0.1)

    def test_03_great_circle_and_progressive_trade_routes(self):
        gc = generate_great_circle_route(106.8, -6.2, 4.5, 51.9, n_points=50)
        self.assertEqual(len(gc), 50)
        self.assertAlmostEqual(gc[0][0], 106.8, places=2)
        self.assertAlmostEqual(gc[-1][0], 4.5, places=2)

        renderer = GlobeRenderer(theme="geopolitical_dark")
        cam = GlobeCamera(center_lon=102.0, center_lat=1.5, zoom=2.1, tilt_deg=15.0)
        base_img = renderer.render_frame(640, 360, cam=cam)

        routes = [
            GeoRoute(
                name="Jalur Selat Malaka",
                waypoints=[(95.3, 5.8), (100.5, 2.6), (103.8, 1.3), (106.8, -6.2)],
                mode="ship",
                t_start=0.0,
                t_end=4.0,
            ),
            GeoRoute(
                name="Koridor Udara",
                waypoints=[(103.8, 1.3), (121.4, 31.2)],
                mode="plane",
                t_start=0.0,
                t_end=4.0,
            ),
        ]
        routed_img = render_routes(base_img, routes, cam=cam, t=2.5)
        diff = np.abs(np.asarray(routed_img, dtype=np.float32) - np.asarray(base_img, dtype=np.float32)).mean()
        self.assertGreater(diff, 0.1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
