# -*- coding: utf-8 -*-
import os, sys
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def test_style_bible_and_editorial_backdrop():
    from core.style_bible import get_style_theme, make_editorial_backdrop
    th = get_style_theme("investigative_arctic")
    assert th["accent"] == "#E5A93C"
    bg = make_editorial_backdrop(640, 360, variant="editorial_slate")
    assert bg.size == (640, 360)
    # Must NOT be pure black #000000
    assert sum(bg.getpixel((320, 180))) > 30


def test_gpu_compositor_warp_and_grade():
    from core.gpu_compositor import gpu_ken_burns, gpu_apply_cinema_grade
    from core.style_bible import get_style_theme
    im = Image.new("RGB", (640, 480), (120, 140, 160))
    warped = gpu_ken_burns(im, 0.5, 0.5, 1.2, 320, 180)
    assert warped.size == (320, 180)
    graded = gpu_apply_cinema_grade(warped, get_style_theme("investigative_arctic")["grade"], frame_idx=5)
    assert graded.size == (320, 180)


def test_new_transitions_blend():
    from postfx_transitions import blend_transition
    a = Image.new("RGB", (320, 180), (40, 80, 120))
    b = Image.new("RGB", (320, 180), (200, 150, 60))
    for ttype in ("crossfade", "dip_to_black", "wipe", "zoom_through", "whip_pan", "slide_push", "ink_wipe"):
        out = blend_transition(a, b, 0.5, {"type": ttype, "dir": "left"})
        assert out.size == (320, 180)


def test_qa_inspector_anti_caption_and_continuity(tmp_path):
    from core.qa_inspector import inspect_scene_qa
    good = {
        "meta": {"width": 1920, "height": 1080, "fps": 30},
        "scenes": [
            {"start": 0.0, "end": 5.0, "bg": "editorial_slate", "barChart": [{"t": 0.0, "until": 5.0, "bars": [{"label": "A", "value": 10}]}]},
            {"start": 5.0, "end": 10.0, "bg": "map", "cam": {"from": [0, 0, 40], "to": [10, 10, 20]}},
        ],
    }
    rep_ok = inspect_scene_qa(good, base_dir=str(tmp_path), expected_audio_dur=10.0)
    assert rep_ok.passed, rep_ok.to_dict()

    bad_cap = {
        "meta": {"width": 1920, "height": 1080, "fps": 30},
        "scenes": [
            {"start": 0.0, "end": 5.0, "caption": [{"t": 0.0, "until": 5.0, "text": "Forbidden subtitle"}]},
        ],
    }
    rep_bad = inspect_scene_qa(bad_cap, base_dir=str(tmp_path))
    assert not rep_bad.passed
    assert any("DILARANG" in c for c in rep_bad.critical)


def test_plugins_register_new_elements():
    from renderer import load_plugins, default_plugin_dirs, ELEMENT_REGISTRY
    load_plugins(default_plugin_dirs(), quiet=True)
    for name in ("docScan", "actorGraph", "dataTable", "barChart", "image", "youtubeBroll"):
        assert name in ELEMENT_REGISTRY, f"Missing element: {name}"
