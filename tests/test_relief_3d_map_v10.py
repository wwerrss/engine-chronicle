# -*- coding: utf-8 -*-
"""Comprehensive verification suite for ENGINE v3.0 (Deduplication + CinemaMap V10 3D Relief)."""
import os
import py_compile
import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_all_python_files_compile_cleanly():
    py_files = []
    for dp, dns, fns in os.walk(ROOT):
        dns[:] = [d for d in dns if d not in ("__pycache__", ".pytest_cache", ".git")]
        for fn in fns:
            if fn.endswith(".py"):
                fp = os.path.join(dp, fn)
                py_compile.compile(fp, doraise=True)
                py_files.append(fp)
    assert len(py_files) >= 80, f"Unexpectedly low file count: {len(py_files)}"


def test_legacy_duplicate_files_removed():
    removed = [
        "smart_auto_director.py",
        "maps/globe_engine.py",
        "plugins/natgeo_cartography.py",
        "plugins/cinema_postfx.py",
        "docu_studio.py",
        "export/scene_cache_renderer.py",
    ]
    for rel in removed:
        assert not os.path.exists(os.path.join(ROOT, rel)), f"Legacy duplicate still present: {rel}"


def test_relief_3d_engine_offline_all_features():
    from maps.relief_3d_engine import Relief3DMapEngine

    eng = Relief3DMapEngine(max_cached_atlases=2)
    img = eng.render_frame(
        W=640, H=360,
        cx_lon=33.8, cy_lat=20.2, span_deg=16.0,
        pitch_deg=48.0, yaw_deg=-4.0,
        sun_az=285.0, sun_alt=18.0,
        relief_exag=12.0, city_lights=1.35,
        clouds=True, cloud_opacity=0.80,
        storm_clouds=[{"lon": 39.5, "lat": 10.0, "size_deg": 7.5, "slices": 3, "rain": True, "lightning": True, "lightning_times": [2.0]}],
        glow_rivers=[{"names": ["Nile", "Blue Nile", "White Nile"], "t": 0.0, "dur": 2.0, "width": 4.5}],
        glow_routes=[{"follow_river": "Nile", "lat_min": 15.6, "lat_max": 30.1, "t": 0.0, "dur": 2.0, "width": 10.0, "origin_glow": True}],
        cities=[{"name": "Khartoum", "lon": 32.56, "lat": 15.50, "priority": 1}],
        dof_strength=0.75, haze_strength=0.40, vignette_strength=0.22,
        t=2.0, allow_online=False, atlas_size=512,
    )
    assert isinstance(img, Image.Image)
    assert img.size == (640, 360)
    assert img.mode == "RGB"
    arr = np.asarray(img, dtype=np.float32)
    assert arr.mean() > 25.0, "Rendered 3D relief frame unexpectedly dark"
    assert arr.std() > 20.0, "Rendered 3D relief frame unexpectedly flat"


def test_cinema_map_v10_plugin_and_bg_map_3d_renderer():
    from renderer import Renderer, load_plugins, ELEMENT_REGISTRY
    from core.scene_validator import validate_scene

    load_plugins()
    assert "cinemaMap" in ELEMENT_REGISTRY

    # Test 1: bg: "map_3d" with map3d_cfg
    sc1 = {
        "meta": {"W": 640, "H": 360, "fps": 30, "fade_in": 0.0, "fade_out": 0.0},
        "scenes": [{
            "start": 0.0, "end": 4.0, "bg": "map_3d",
            "map3d_cfg": {
                "cam_from": [33.0, 26.5, 15.0, 20.0, 0.0],
                "cam_to": [33.0, 26.5, 15.0, 45.0, -4.0],
                "allow_online": False, "atlas_size": 512,
                "glow_rivers": [{"names": ["Nile"], "t": 0.0, "dur": 2.0}],
            },
        }],
    }
    vr1 = validate_scene(sc1)
    assert len(vr1.errors) == 0, f"bg=map_3d validation errors: {vr1.errors}"

    # Test 2: cinemaMap plugin element with legacy lat_from/lon_from/zoom_from keys
    sc2 = {
        "meta": {"W": 640, "H": 360, "fps": 30, "fade_in": 0.0, "fade_out": 0.0},
        "scenes": [{
            "start": 0.0, "end": 4.0, "bg": "black",
            "cinemaMap": [{
                "t": 0.0, "until": 4.0,
                "lon_from": 11.5, "lat_from": 45.8, "zoom_from": 5.0, "tilt_from": 38.0,
                "lon_to": 11.5, "lat_to": 45.8, "zoom_to": 5.5, "tilt_to": 48.0,
                "style": "johnny_harris_cinema", "allow_online": False, "atlas_size": 512,
                "fade_in": 0.0, "fade_out": 0.0,
            }],
        }],
    }
    vr2 = validate_scene(sc2)
    assert len(vr2.errors) == 0, f"cinemaMap validation errors: {vr2.errors}"

    cfg = {"width": 640, "height": 360, "fps": 30, "ssaa": 1, "geojson": os.path.join(ROOT, "assets/earth/ne_50m_admin_0_countries.geojson")}
    r1 = Renderer(sc1, cfg)
    f1 = r1.render(2.0)
    assert f1.size == (640, 360) and np.asarray(f1, dtype=np.float32).mean() > 20.0

    r2 = Renderer(sc2, cfg)
    f2 = r2.render(2.0)
    assert f2.size == (640, 360) and np.asarray(f2, dtype=np.float32).mean() > 20.0


def test_smart_director_v2_compat_helper():
    from core.smart_director_v2 import build_smart_scene_from_srt
    assert callable(build_smart_scene_from_srt)
