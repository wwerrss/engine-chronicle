# -*- coding: utf-8 -*-
"""
tests/test_chronicles_e2e.py — Automated Health, Schema, & Render Smoke Tests
"""
import logging
import importlib
import json
import os
import sys
import unittest
logger = logging.getLogger(__name__)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


class TestChroniclesSystem(unittest.TestCase):
    def test_01_environment_and_assets(self):
        from colab_setup import health_check
        hc = health_check(install_missing=False)
        self.assertTrue(hc["ffmpeg_available"], "ffmpeg harus tersedia")
        self.assertTrue(hc["all_modules_ok"], f"Modul gagal: {hc['modules']}")
        for asset_dir, exists in hc["assets"].items():
            self.assertTrue(exists, f"Folder aset hilang: {asset_dir}")

    def test_02_all_active_modules_importable(self):
        import render  # noqa: F401
        failures = []
        for dirpath, dirnames, filenames in os.walk(ROOT):
            dirnames[:] = [d for d in dirnames if d not in ("_arsip", "__pycache__", ".git", "tests")]
            for fname in sorted(filenames):
                if not fname.endswith(".py") or fname == "__init__.py":
                    continue
                rel = os.path.relpath(os.path.join(dirpath, fname), ROOT)
                mod = rel[:-3].replace(os.sep, ".")
                if mod == "render":
                    continue
                try:
                    importlib.import_module(mod)
                except Exception as exc:
                    logger.warning("[TestChroniclesSystem.test_02_all_active_modules_importable] gagal memuat plugin/modul dinamis: %s", exc)
                    failures.append(f"{rel}: {exc}")
        self.assertEqual(failures, [], f"Ada modul gagal diimpor: {failures}")

    def test_03_schema_normalization_and_validation(self):
        from core.scene_validator import validate_scene
        for sample in ("test_v9.json", "scene_contoh.json"):
            p = os.path.join(ROOT, sample)
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
            rep = validate_scene(data, base_dir=ROOT)
            self.assertTrue(rep.is_valid, f"{sample} tidak valid: {rep.summary()}")
            self.assertIn("scenes", data)
            self.assertGreater(len(data["scenes"]), 0)

    def test_04_director_and_layout_adapters(self):
        from smart_auto_director import build_smart_scene_from_srt
        from core.layout_engine import adapt_scene_to_aspect
        doc = build_smart_scene_from_srt(
            "Selat Malaka menghubungkan Samudra Hindia dan Pasifik.",
            title="Test Docu",
            aspect="16:9",
            fps=24,
        )
        self.assertIn("scenes", doc)
        portrait = adapt_scene_to_aspect(doc, "9:16")
        self.assertEqual(portrait["meta"]["width"], 1080)
        self.assertEqual(portrait["meta"]["height"], 1920)


if __name__ == "__main__":
    unittest.main(verbosity=2)
