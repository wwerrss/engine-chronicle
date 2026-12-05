import math
import unittest
import numpy as np
from PIL import Image

from core.keyframe_engine import (
    evaluate_animation,
    eval_spring,
    evaluate_path,
    compute_stagger_offsets,
    TransformNode,
    resolve_hierarchy,
    interpolate_camera,
    apply_motion_blur,
    resolve_element_transform,
)


class TestKeyframeEnginePhase2_1(unittest.TestCase):
    def test_01_universal_keyframes_and_color(self):
        anim = {
            "position": [
                {"t": 0.0, "value": [0.5, 0.7], "easing": "linear"},
                {"t": 2.0, "value": [0.5, 0.3], "easing": "linear"},
            ],
            "scale": [
                {"t": 0.0, "value": 0.5, "easing": "linear"},
                {"t": 2.0, "value": 1.5, "easing": "linear"},
            ],
            "color": [
                {"t": 0.0, "value": "#000000", "easing": "linear"},
                {"t": 2.0, "value": "#ffffff", "easing": "linear"},
            ],
            "mask": [
                {"t": 0.0, "value": 0.0, "easing": "linear"},
                {"t": 1.0, "value": 1.0, "easing": "linear"},
            ],
        }
        mid = evaluate_animation(anim, t=1.0, base_t=0.0)
        self.assertAlmostEqual(mid["position"][1], 0.5, places=4)
        self.assertAlmostEqual(mid["scale"], 1.0, places=4)
        self.assertEqual(mid["color"].lower(), "#808080")
        self.assertAlmostEqual(mid["mask"], 1.0, places=4)

    def test_02_analytical_spring_physics(self):
        self.assertEqual(eval_spring(0.0), 0.0)
        mid = eval_spring(0.25, stiffness=220.0, damping=12.0)
        self.assertGreater(mid, 0.5)
        settled = eval_spring(3.0, stiffness=220.0, damping=12.0)
        self.assertAlmostEqual(settled, 1.0, places=3)

    def test_03_path_and_stagger(self):
        pts = [(0.0, 0.0), (0.5, 0.5), (1.0, 0.0)]
        start_p, _ = evaluate_path(pts, 0.0)
        mid_p, ang = evaluate_path(pts, 0.5, auto_orient=True)
        end_p, _ = evaluate_path(pts, 1.0)
        self.assertEqual(start_p, (0.0, 0.0))
        self.assertAlmostEqual(mid_p[0], 0.5, places=3)
        self.assertAlmostEqual(mid_p[1], 0.5, places=3)
        self.assertAlmostEqual(ang, 0.0, places=1)
        self.assertEqual(end_p, (1.0, 0.0))

        stagger_center = compute_stagger_offsets(5, step=0.1, pattern="center")
        self.assertEqual(stagger_center, [0.2, 0.1, 0.0, 0.1, 0.2])

    def test_04_parent_child_hierarchy(self):
        nodes = {
            "ship": TransformNode("ship", parent_id=None, position=(100.0, 200.0), rotation=90.0, scale=(2.0, 2.0), opacity=0.8),
            "flag": TransformNode("flag", parent_id="ship", position=(10.0, 0.0), rotation=15.0, scale=(0.5, 0.5), opacity=0.5),
        }
        world = resolve_hierarchy(nodes)
        # Child (10, 0) * scale 2 = (20, 0), diputar 90 deg -> (0, 20) + (100, 200) = (100, 220)
        self.assertAlmostEqual(world["flag"].position[0], 100.0, places=3)
        self.assertAlmostEqual(world["flag"].position[1], 220.0, places=3)
        self.assertAlmostEqual(world["flag"].rotation, 105.0, places=3)
        self.assertAlmostEqual(world["flag"].scale[0], 1.0, places=3)
        self.assertAlmostEqual(world["flag"].opacity, 0.4, places=3)

    def test_05_camera_and_motion_blur(self):
        cam = interpolate_camera(
            {
                "keyframes": [
                    {"t": 0.0, "lon": 100.0, "lat": -2.0, "zoom": 120.0, "tilt": 0.0, "easing": "linear"},
                    {"t": 2.0, "lon": 110.0, "lat": 2.0, "zoom": 60.0, "tilt": 35.0, "easing": "linear"},
                ]
            },
            t=1.0,
            scene_start=0.0,
        )
        self.assertAlmostEqual(cam["lon"], 105.0, places=3)
        self.assertAlmostEqual(cam["tilt"], 17.5, places=3)

        # Uji velocity motion blur pada kotak putih
        img = Image.new("RGBA", (120, 120), (0, 0, 0, 255))
        arr = np.array(img)
        arr[40:80, 40:80] = (255, 255, 255, 255)
        sharp_img = Image.fromarray(arr)
        blurred = apply_motion_blur(sharp_img, vx=24.0, vy=0.0, shutter_angle=180.0, samples=7)
        self.assertEqual(blurred.size, (120, 120))
        arr_blur = np.array(blurred)
        self.assertLess(arr_blur[60, 40, 0], 255)
        self.assertGreater(arr_blur[60, 37, 0], 0)

        # Uji kompatibilitas item V3 JSON
        item = {
            "type": "text",
            "t": 1.0,
            "animation": {
                "position": [{"t": 0.0, "value": [0.2, 0.5], "easing": "linear"}, {"t": 1.0, "value": [0.8, 0.5], "easing": "linear"}]
            },
        }
        state = resolve_element_transform(item, t=1.5, canvas_w=1000, canvas_h=1000, fps=30.0)
        self.assertAlmostEqual(state["position"][0], 0.5, places=3)
        self.assertGreater(state["vx"], 10.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
