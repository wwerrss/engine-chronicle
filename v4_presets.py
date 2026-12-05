# -*- coding: utf-8 -*-
"""
v4_presets.py - Preset Gaya Visual Dokumenter (Vox, Johnny Harris, Netflix, NatGeo)
"""
from __future__ import annotations
from typing import Any, Dict

STYLE_PRESETS: Dict[str, Dict[str, Any]] = {
    "vox": {
        "description": "Clean Editorial: kontras tajam, garis bersih, grain tipis, cepat dirender.",
        "accent": "#F4B942",
        "accent_alt": "#3A86FF",
        "region_fill": "#E9B44C",
        "region_outline": "#FFF8E7",
        "meta": {
            "vignette": 0.14,
            "postfx": {
                "paper_texture": True,
                "grain": 0.010,
                "vignette": 0.14,
                "vignette_flicker": 0.004,
            },
        },
        "posterize_fps": 0,
    },
    "johnny_harris": {
        "description": "Tactile Archive: tekstur kertas hangat, flicker proyektor halus, stop-motion 10 FPS.",
        "accent": "#FFE047",
        "accent_alt": "#E63946",
        "region_fill": "#D99B26",
        "region_outline": "#F5EFE3",
        "meta": {
            "vignette": 0.22,
            "postfx": {
                "paper_texture": True,
                "grain": 0.018,
                "vignette": 0.22,
                "vignette_flicker": 0.014,
            },
        },
        "posterize_fps": 10.0,
    },
    "netflix": {
        "description": "Geopolitical Cinema: pencahayaan dramatis, halation ringan, dan warna dalam.",
        "accent": "#E63946",
        "accent_alt": "#55D6C2",
        "region_fill": "#C83E4D",
        "region_outline": "#FFD6DA",
        "meta": {
            "vignette": 0.24,
            "postfx": {
                "paper_texture": False,
                "grain": 0.015,
                "vignette": 0.24,
                "vignette_flicker": 0.006,
            },
            "halation": {"threshold": 0.85, "intensity": 0.16, "radius": 10.0},
            "chromatic_aberration": 0.45,
        },
        "posterize_fps": 0,
    },
    "natgeo": {
        "description": "Cartographic Precision: akurasi geografis tinggi, label bersih, nuansa alami.",
        "accent": "#FFCC00",
        "accent_alt": "#55D6C2",
        "region_fill": "#E6B800",
        "region_outline": "#FFFFFF",
        "meta": {
            "vignette": 0.16,
            "postfx": {
                "paper_texture": True,
                "grain": 0.008,
                "vignette": 0.16,
                "vignette_flicker": 0.0,
            },
        },
        "posterize_fps": 0,
    },
    "historical_explorer": {
        "description": "Historical Expedition & Parchment Desk: palet emas-perkamen hangat, Playfair Display, kompas & peta 3D.",
        "accent": "#D4A34A",
        "accent_alt": "#8C2F2B",
        "region_fill": "#C99A49",
        "region_outline": "#F7EBD2",
        "font_heading": "assets/fonts/PlayfairDisplay-Bold.ttf",
        "font_body": "assets/fonts/PlayfairDisplay-Italic.ttf",
        "meta": {
            "vignette": 0.28,
            "font_heading": "assets/fonts/PlayfairDisplay-Bold.ttf",
            "font_body": "assets/fonts/PlayfairDisplay-Italic.ttf",
            "bgm": "assets/bgm/historical_piano.wav",
            "postfx": {
                "paper_texture": True,
                "grain": 0.015,
                "vignette": 0.28,
                "vignette_flicker": 0.008,
            },
        },
        "posterize_fps": 0,
    },
    "noir_investigation": {
        "description": "Dark Noir Detective Desk: kontras tinggi, lampu meja tungsten hangat, Polaroid & benang merah.",
        "accent": "#E63946",
        "accent_alt": "#F4B942",
        "region_fill": "#9B2226",
        "region_outline": "#FFE5D9",
        "meta": {
            "vignette": 0.36,
            "bgm": "assets/bgm/investigative_tension.wav",
            "postfx": {
                "paper_texture": False,
                "grain": 0.020,
                "vignette": 0.36,
                "vignette_flicker": 0.010,
            },
            "halation": {"threshold": 0.80, "intensity": 0.22, "radius": 12.0},
        },
        "posterize_fps": 0,
    },
    "corkboard_case": {
        "description": "Upright 3D Corkboard Wall: papan bukti gabus 3D dengan bokeh perpustakaan & benang multi-warna.",
        "accent": "#F4B942",
        "accent_alt": "#3A86FF",
        "region_fill": "#D99B26",
        "region_outline": "#FFF8E7",
        "meta": {
            "vignette": 0.26,
            "bgm": "assets/bgm/investigative_tension.wav",
            "postfx": {
                "paper_texture": True,
                "grain": 0.014,
                "vignette": 0.26,
                "vignette_flicker": 0.005,
            },
        },
        "posterize_fps": 0,
    },
}


def apply_style_preset(scene_doc: Dict[str, Any], style: str = "johnny_harris") -> Dict[str, Any]:
    """Terapkan konfigurasi gaya visual ke dokumen scene.json."""
    cfg = STYLE_PRESETS.get(style.lower().strip(), STYLE_PRESETS["vox"])
    meta = scene_doc.setdefault("meta", {})
    for k, v in cfg["meta"].items():
        meta[k] = v
    for sc in scene_doc.get("scenes", []):
        if isinstance(sc.get("basemap"), dict):
            sc["basemap"]["vignette"] = cfg["meta"]["vignette"]
        for clip in sc.get("newsClip", []):
            clip.setdefault("posterize_fps", cfg["posterize_fps"])
            clip.setdefault("hl_color", cfg["accent"])
    return scene_doc
