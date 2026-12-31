# -*- coding: utf-8 -*-
"""
core/style_bible.py — Sistem Desain & Tema Bawaan Dokumenter Investigasi
=========================================================================
Menetapkan palet warna (1 utama + 1 aksen + semantik), tipografi (Playfair Display
+ Inter + JetBrains Mono untuk angka), skala font mobile-safe, margin aman,
latar editorial berdimensi (tidak pernah hitam datar #000000), dan parameter
color grading seragam (`investigative_arctic`).
"""
from __future__ import annotations

import os
from functools import lru_cache
from typing import Any, Dict, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont

STYLE_THEMES: Dict[str, Dict[str, Any]] = {
    "investigative_arctic": {
        "name": "Investigative Arctic Cinema (Vox x Johnny Harris)",
        "bg_primary": "#0E1621",
        "bg_edge": "#070C13",
        "bg_surface": "#162232",
        "bg_paper": "#F3EDE0",
        "bg_paper_shadow": "#D8CEBC",
        "accent": "#E5A93C",         # Investigative Amber
        "accent_alert": "#D64545",   # Classified / Nuclear Crimson
        "accent_cool": "#56B4C9",    # Arctic / Climate Data Cyan
        "text_dark_primary": "#F1F5F9",
        "text_dark_muted": "#A9B8CB",
        "text_paper_primary": "#161B22",
        "text_paper_muted": "#4A5568",
        "safe_margin_x": 0.06,       # 115 px @ 1920
        "safe_margin_y": 0.06,       # 65 px @ 1080
        "min_font_headline": 56,
        "min_font_title": 38,
        "min_font_body": 28,
        "min_font_meta": 22,
        "enter_dur": 0.45,
        "exit_dur": 0.30,
        "enter_easing": "easeOutCubic",
        "cam_easing": "easeInOutCubic",
        "highlight_dur": 0.65,
        "grade": {
            "name": "investigative_arctic",
            "contrast": 1.07,
            "saturation": 0.93,
            "shadow_rgb": (-3.0, 0.5, 6.0),
            "highlight_rgb": (4.5, 2.0, -3.5),
            "vignette": 0.28,
            "grain": 0.022,
            "bloom": 0.08,
        },
    },
    "investigative_dossier": {
        "name": "Investigative Warm Dossier",
        "bg_primary": "#12151C",
        "bg_edge": "#090B10",
        "bg_surface": "#1C212C",
        "bg_paper": "#F5EFE3",
        "bg_paper_shadow": "#D7CCB8",
        "accent": "#E5A93C",
        "accent_alert": "#C83E3E",
        "accent_cool": "#5DA9E9",
        "text_dark_primary": "#F4F1EA",
        "text_dark_muted": "#AEB6C2",
        "text_paper_primary": "#181A1F",
        "text_paper_muted": "#4E5563",
        "safe_margin_x": 0.06,
        "safe_margin_y": 0.06,
        "min_font_headline": 56,
        "min_font_title": 38,
        "min_font_body": 28,
        "min_font_meta": 22,
        "enter_dur": 0.45,
        "exit_dur": 0.30,
        "enter_easing": "easeOutCubic",
        "cam_easing": "easeInOutCubic",
        "highlight_dur": 0.65,
        "grade": {
            "name": "investigative_dossier",
            "contrast": 1.06,
            "saturation": 0.92,
            "shadow_rgb": (-2.0, 0.0, 4.0),
            "highlight_rgb": (6.0, 3.0, -4.0),
            "vignette": 0.30,
            "grain": 0.026,
            "bloom": 0.06,
        },
    },
}

DEFAULT_THEME = "investigative_arctic"


def get_style_theme(name: str | None = None) -> Dict[str, Any]:
    key = str(name or DEFAULT_THEME).strip().lower()
    return STYLE_THEMES.get(key, STYLE_THEMES[DEFAULT_THEME])


def hex_to_rgb(h: str, fallback: Tuple[int, int, int] = (229, 169, 60)) -> Tuple[int, int, int]:
    s = str(h or "").strip().lstrip("#")
    if len(s) == 6:
        try:
            return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
        except Exception:
            pass
    return fallback


def resolve_style_font(role: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Ambil font sesuai Style Bible (Playfair Display, Inter, JetBrains Mono)."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    mapping = {
        "serif_bold": ["assets/fonts/PlayfairDisplay-Bold.ttf"],
        "serif_italic": ["assets/fonts/PlayfairDisplay-Italic.ttf"],
        "sans_bold": ["assets/fonts/Inter-Bold.ttf", "assets/motion_bro/fonts/Montserrat-Bold.ttf"],
        "sans": ["assets/fonts/Inter-Regular.ttf", "assets/motion_bro/fonts/Lato-Regular.ttf"],
        "mono_bold": ["assets/fonts/JetBrainsMono-Bold.ttf", "assets/fonts/Inter-Bold.ttf"],
        "mono": ["assets/fonts/JetBrainsMono-Bold.ttf", "assets/fonts/Inter-Regular.ttf"],
    }
    sz = max(12, int(round(size)))
    for rel in mapping.get(role, mapping["sans_bold"]):
        fp = os.path.join(root, rel)
        if os.path.isfile(fp):
            try:
                return ImageFont.truetype(fp, sz)
            except Exception:
                pass
    return ImageFont.load_default()


@lru_cache(maxsize=12)
def make_editorial_backdrop(W: int, H: int, variant: str = "editorial_slate", theme_name: str = DEFAULT_THEME) -> Image.Image:
    """
    Bangun latar editorial berdimensi (radial studio lighting + grid/kertas halus + vignette).
    Menghilangkan latar hitam kosong #000000 pada scene dokumen, grafik, kutipan, dan timeline.
    """
    th = get_style_theme(theme_name)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    nx = (xx / max(1.0, W - 1.0)) * 2.0 - 1.0
    ny = (yy / max(1.0, H - 1.0)) * 2.0 - 1.0
    dist2 = (nx * 0.85) ** 2 + (ny * 1.05) ** 2
    glow = np.exp(-dist2 * 1.25)[..., None]

    rng = np.random.RandomState(42)
    # Fine subtle film/paper texture
    nh, nw = max(4, H // 4), max(4, W // 4)
    n_small = rng.normal(0.0, 1.0, (nh, nw)).astype(np.float32)
    n_img = Image.fromarray(np.clip(n_small * 28.0 + 128.0, 0, 255).astype(np.uint8)).resize((W, H), Image.Resampling.BICUBIC)
    tex = ((np.asarray(n_img, dtype=np.float32) - 128.0) / 28.0)[..., None]

    v = str(variant or "editorial_slate").strip().lower()
    if v in ("archival_desk", "paper_desk", "dossier_desk"):
        c_edge = np.array([17, 21, 27], dtype=np.float32)
        c_mid = np.array([34, 41, 52], dtype=np.float32)
        arr = c_edge + (c_mid - c_edge) * glow + tex * 2.6
        # Subtle warm amber studio lamp from top-left
        lamp = np.exp(-(((nx + 0.35) ** 2 + (ny + 0.45) ** 2) * 1.4))[..., None]
        arr += lamp * np.array([14.0, 10.0, 4.0], dtype=np.float32)
    elif v in ("blueprint_dark", "intel_grid"):
        c_edge = np.array([8, 15, 25], dtype=np.float32)
        c_mid = np.array([18, 34, 52], dtype=np.float32)
        arr = c_edge + (c_mid - c_edge) * glow + tex * 1.8
        # Fine architectural/intelligence grid lines
        step = max(32, int(round(W / 24)))
        arr[::step, :, :] += np.array([5.0, 9.0, 13.0], dtype=np.float32)
        arr[:, ::step, :] += np.array([5.0, 9.0, 13.0], dtype=np.float32)
    else:
        # editorial_slate (default)
        c_edge = np.array(hex_to_rgb(th["bg_edge"], (7, 12, 19)), dtype=np.float32)
        c_mid = np.array(hex_to_rgb(th["bg_surface"], (22, 34, 50)), dtype=np.float32)
        arr = c_edge + (c_mid - c_edge) * glow + tex * 2.1
        # Subtle micro-grid at 5% visibility for investigative depth
        step = max(48, int(round(W / 20)))
        arr[::step, :, :] += 3.0
        arr[:, ::step, :] += 3.0

    # Gentle edge vignette
    vig = np.clip(1.0 - 0.30 * dist2, 0.55, 1.0)[..., None]
    arr *= vig
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")
