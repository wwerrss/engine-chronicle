# -*- coding: utf-8 -*-
"""
plugins/camera_language_v4.py - Pilar #2: Bahasa Kamera Dokumenter (Vox / Johnny Harris)
========================================================================================
- matchCut        : Transisi kilat/zoom-blur terpusat pada koordinat [lon, lat].
"""
from __future__ import annotations
import logging

import math
import os
from typing import Any, Dict, Optional, Tuple
import numpy as np
logger = logging.getLogger(__name__)


def _composite_layer(canvas, layer, dest=(0, 0)):
    from PIL import Image as _PILImage
    if canvas.mode == "RGBA":
        canvas.alpha_composite(layer, dest)
    else:
        if dest != (0, 0) or layer.size != canvas.size:
            full = _PILImage.new("RGBA", canvas.size, (0, 0, 0, 0))
            full.paste(layer, (int(dest[0]), int(dest[1])))
            layer = full
        comp = _PILImage.alpha_composite(canvas.convert("RGBA"), layer)
        canvas.paste(comp.convert(canvas.mode), (0, 0))

def _safe_font(R, style: str, size: int):
    from PIL import ImageFont
    try:
        from render import get_font
        return get_font(style, max(8, int(size)))
    except Exception as _exc:
        logger.warning("[_safe_font] gagal memuat modul opsional (render): %s", _exc)
        try:
            from render import get_font
            return get_font("sans", max(8, int(size)))
        except Exception as _exc:
            logger.warning("[_safe_font] gagal memuat modul opsional (render): %s", _exc)
            return ImageFont.load_default()

from PIL import Image, ImageDraw, ImageFilter

try:
    from render import register_element
except ImportError as _exc:
    logger.warning("[module_init] gagal memuat modul opsional (render): %s", _exc)
    import __main__
    register_element = getattr(__main__, "register_element")


_CAM_EARTH_TEX = None
_CAM_NIGHT_TEX = None
def _get_earth_tex():
    global _CAM_EARTH_TEX
    if _CAM_EARTH_TEX is not None:
        return _CAM_EARTH_TEX
    for cand in ("assets/earth/earth_color.jpg", "earth_color.jpg"):
        if os.path.isfile(cand):
            _CAM_EARTH_TEX = np.asarray(Image.open(cand).convert("RGB"), dtype=np.float32) / 255.0
            return _CAM_EARTH_TEX
    return None


def _get_night_tex():
    global _CAM_NIGHT_TEX
    if _CAM_NIGHT_TEX is not None:
        return _CAM_NIGHT_TEX
    for cand in ("assets/earth/earth_night.jpg", "earth_night.jpg"):
        if os.path.isfile(cand):
            _CAM_NIGHT_TEX = np.asarray(Image.open(cand).convert("RGB"), dtype=np.float32) / 255.0
            return _CAM_NIGHT_TEX
    return None

def _merc(lat: float) -> float:
    lat_c = max(-85.0, min(85.0, float(lat)))
    return math.degrees(math.log(math.tan(math.pi / 4.0 + math.radians(lat_c) / 2.0)))



def _ease_in_out_cubic(u: float) -> float:
    x = max(0.0, min(1.0, float(u)))
    return 4.0 * x * x * x if x < 0.5 else 1.0 - ((-2.0 * x + 2.0) ** 3) / 2.0



@register_element(
    "matchCut",
    z_index=35,
    sfx="whoosh",
    doc="Efek transisi match-cut / zoom-flash terpusat pada koordinat fokus [lon, lat].",
    schema={"pos": "[lon, lat]", "dur": "durasi transisi dalam detik (default 0.45)", "color": "hex flash"},
)
def draw_match_cut(R, ctx, it):
    t = ctx.t
    t0 = float(it.get("t", (getattr(ctx, "scene", None) or {}).get("start", 0.0)))
    dur = max(0.15, float(it.get("dur", 0.45)))
    if t < t0 or t >= t0 + dur:
        return

    u = (t - t0) / dur
    env_a = math.sin(u * math.pi)
    pos = it.get("pos")
    sx, sy = ctx.cam.xy(float(pos[0]), float(pos[1])) if pos else (R.W * 0.5, R.H * 0.5)

    layer = Image.new("RGBA", (R.W, R.H), (0, 0, 0, 0))
    dr = ImageDraw.Draw(layer, "RGBA")
    max_r = math.hypot(R.W, R.H) * (0.15 + 0.85 * u)
    dr.ellipse([sx - max_r, sy - max_r, sx + max_r, sy + max_r], outline=(255, 255, 255, int(190 * env_a)), width=max(2, int(6 * R.k)))
    dr.rectangle([0, 0, R.W, R.H], fill=(255, 255, 255, int(55 * env_a)))
    _composite_layer(ctx.canvas, layer)
