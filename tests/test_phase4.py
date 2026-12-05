import os
import tempfile
import unittest
import numpy as np
from PIL import Image, ImageDraw

from compositing.color_engine import (
    alpha_composite_linear,
    apply_3d_lut,
    load_cube_lut,
    srgb_to_linear,
    linear_to_srgb,
)
from compositing.postfx_engine import (
    apply_depth_of_field,
    apply_film_halation,
    apply_optical_bloom,
    run_cinematic_postfx,
)


class TestPhase4CinematicVisualEngine(unittest.TestCase):
    def test_01_linear_light_roundtrip_and_compositing(self):
        arr = np.linspace(0.0, 1.0, 256, dtype=np.float32).reshape(16, 16, 1)
        rgb = np.repeat(arr, 3, axis=-1)
        rt = linear_to_srgb(srgb_to_linear(rgb))
        np.testing.assert_allclose(rt, rgb, atol=1e-5)

        bg = Image.new("RGBA", (64, 64), (10, 20, 40, 255))
        fg = Image.new("RGBA", (64, 64), (255, 214, 10, 128))
        comp = alpha_composite_linear(bg, fg)
        self.assertEqual(comp.size, (64, 64))
        self.assertEqual(comp.mode, "RGBA")

    def test_02_3d_cube_lut_loader_and_trilinear_interpolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            lut_file = os.path.join(tmp, "swap_rb.cube")
            n = 4
            lines = ['TITLE "Swap RB Test"', f"LUT_3D_SIZE {n}"]
            for b in range(n):
                for g in range(n):
                    for r in range(n):
                        rf, gf, bf = r / (n - 1), g / (n - 1), b / (n - 1)
                        lines.append(f"{bf:.6f} {gf:.6f} {rf:.6f}")
            with open(lut_file, "w", encoding="utf-8") as f:
                f.write("\n".join(lines))

            lut_tensor, d_min, d_max = load_cube_lut(lut_file)
            self.assertEqual(lut_tensor.shape, (4, 4, 4, 3))

            red_pixel = np.array([[[0.85, 0.20, 0.10]]], dtype=np.float32)
            out_pixel = apply_3d_lut(red_pixel, lut_tensor, d_min, d_max, strength=1.0)
            np.testing.assert_allclose(out_pixel[0, 0], [0.10, 0.20, 0.85], atol=1e-4)

    def test_03_bloom_halation_and_depth_of_field(self):
        base = Image.new("RGB", (240, 160), (15, 18, 24))
        draw = ImageDraw.Draw(base)
        draw.rectangle([100, 65, 140, 95], fill=(255, 250, 230))
        draw.line([(10, 20), (230, 20)], fill=(220, 220, 220), width=3)

        bloomed = apply_optical_bloom(base, threshold=0.75, intensity=0.6, radius=16.0)
        self.assertGreater(int(np.asarray(bloomed)[80, 96, 0]), int(np.asarray(base)[80, 96, 0]))

        halated = apply_film_halation(base, threshold=0.80, intensity=0.5, radius=14.0)
        arr_hal = np.asarray(halated)
        self.assertGreater(int(arr_hal[80, 96, 0]) - int(arr_hal[80, 96, 2]), 5)

        dof_img = apply_depth_of_field(base, focus_xy=(0.5, 0.5), focus_radius=0.22, blur_radius=8.0)
        self.assertEqual(dof_img.size, base.size)

    def test_04_full_cinematic_postfx_pipeline(self):
        img = Image.new("RGB", (320, 180), (24, 38, 58))
        draw = ImageDraw.Draw(img)
        draw.ellipse([130, 60, 190, 120], fill=(255, 220, 80))

        meta = {
            "dof": {"focus": [0.5, 0.5], "radius": 0.25, "blur": 6.0},
            "bloom": 0.45,
            "halation": 0.30,
            "grade": {"preset": "johnny_harris_archival"},
            "film_grain": 0.20,
            "chromatic_aberration": 1.5,
        }
        out_a = run_cinematic_postfx(img, meta=meta, t=1.2, fps=30)
        out_b = run_cinematic_postfx(img, meta=meta, t=1.2, fps=30)
        np.testing.assert_array_equal(np.asarray(out_a), np.asarray(out_b))


if __name__ == "__main__":
    unittest.main(verbosity=2)
