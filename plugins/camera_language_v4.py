# -*- coding: utf-8 -*-
"""
plugins/camera_language_v4.py - Pilar #2: Bahasa Kamera Dokumenter (Vox / Johnny Harris)
========================================================================================
- globeTransition : Transisi mulus Globe 3D Orthographic -> Peta Datar Mercator (morph 0..1)
                    yang presisi pikselnya menyatu dengan kamera flat scene berikutnya.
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
    "globeTransition",
    z_index=6,
    sfx="whoosh",
    doc="Transisi mulus dari Globe 3D ke Peta Datar Mercator (morph 0.0 -> 1.0) untuk match-cut Vox/Johnny Harris.",
    schema={
        "from_lon": "bujur awal pada globe (default 60.0)",
        "from_lat": "lintang awal pada globe (default 10.0)",
        "from_radius": "radius relatif globe terhadap tinggi layar (default 0.42)",
        "morph_from": "0.0 = bola dunia 3D penuh (default 0.0)",
        "morph_to": "1.0 = peta datar Mercator menyatu dengan kamera scene (default 1.0)",
        "night_lights": "true/false tampilkan lampu kota malam di sisi gelap globe (default true)",
    },
)
def draw_globe_transition(R, ctx, it):
    t = ctx.t
    t0 = float(it.get("t", (getattr(ctx, "scene", None) or {}).get("start", 0.0)))
    until = float(it.get("until", ctx.send))
    if t < t0 or t >= until:
        return

    dur = max(0.25, float(it.get("dur", until - t0)))
    u = _ease_in_out_cubic((t - t0) / dur)

    m0 = float(it.get("morph_from", 0.0))
    m1 = float(it.get("morph_to", 1.0))
    morph = m0 + (m1 - m0) * u

    # Di akhir transisi (morph >= 0.999), biarkan layer peta datar 2D di bawahnya tampil murni tanpa jeda
    if morph >= 0.999 and m1 >= 0.999:
        return

    cam = ctx.cam
    target_lon = cam.cx
    target_lat = math.degrees(math.atan(math.sinh(math.radians(cam.cy))))

    lon0 = float(it.get("from_lon", target_lon - 38.0))
    lat0 = float(it.get("from_lat", max(-45.0, min(45.0, target_lat + 14.0))))

    cur_lon = lon0 + (target_lon - lon0) * morph
    cur_lat = lat0 + (target_lat - lat0) * morph

    gw, gh = max(240, R.W // 2), max(135, R.H // 2)
    xs = (np.arange(gw, dtype=np.float64) + 0.5) * (R.W / gw)
    ys = (np.arange(gh, dtype=np.float64) + 0.5) * (R.H / gh)
    px_g, py_g = np.meshgrid(xs, ys)

    # 1. Koordinat Peta Datar Mercator target
    wx_flat = cam.cx + (px_g - R.W * 0.5) / cam.s
    wy_flat = cam.cy + (R.H * 0.5 - py_g) / cam.s
    lon_flat = wx_flat
    lat_flat = np.degrees(np.arctan(np.sinh(np.radians(wy_flat))))

    # 2. Koordinat Bola Dunia 3D Orthographic
    r_globe = float(it.get("from_radius", 0.43)) * R.H * (1.0 + 1.8 * morph)
    nx = (px_g - R.W * 0.5) / max(1.0, r_globe)
    ny = (R.H * 0.5 - py_g) / max(1.0, r_globe)
    r2 = nx * nx + ny * ny
    inside_sphere = r2 <= 1.0
    nz = np.sqrt(np.maximum(0.0, 1.0 - np.minimum(1.0, r2)))

    phi0 = math.radians(cur_lat)
    lam0 = math.radians(cur_lon)
    sin_p0, cos_p0 = math.sin(phi0), math.cos(phi0)

    # Rotasi titik permukaan bola ke lintang/bujur geografis
    sin_lat = np.clip(ny * cos_p0 + nz * sin_p0, -1.0, 1.0)
    lat_sph = np.degrees(np.arcsin(sin_lat))
    lon_sph = np.degrees(lam0 + np.arctan2(nx, nz * cos_p0 - ny * sin_p0))

    # Samakan cabang bujur agar interpolasi tidak melompat
    lon_sph = lon_flat + ((lon_sph - lon_flat + 180.0) % 360.0) - 180.0

    # 3. Blend mulus antara bola dunia 3D dan peta datar Mercator
    lon_blend = lon_sph * (1.0 - morph) + lon_flat * morph
    lat_blend = np.clip(lat_sph * (1.0 - morph) + lat_flat * morph, -89.9, 89.9)

    tex = _get_earth_tex()
    if tex is not None:
        th, tw, _ = tex.shape
        u_idx = np.clip((((lon_blend + 180.0) % 360.0) / 360.0) * (tw - 1), 0, tw - 1).astype(np.int32)
        v_idx = np.clip(((90.0 - lat_blend) / 180.0) * (th - 1), 0, th - 1).astype(np.int32)
        rgb = tex[v_idx, u_idx].copy()
    else:
        rgb = np.full((gh, gw, 3), 0.15, dtype=np.float32)

    # Pencahayaan 3D bola dunia yang perlahan merata saat menjadi peta datar
    light_dir = np.array([-0.45, 0.35, 0.82], dtype=np.float64)
    light_dir /= np.linalg.norm(light_dir)
    ndotl = np.clip(nx * light_dir[0] + ny * light_dir[1] + nz * light_dir[2], 0.0, 1.0)
    sphere_shade = 0.22 + 0.92 * ndotl
    shade = sphere_shade * (1.0 - morph) + 1.0 * morph
    rgb *= shade[..., None].astype(np.float32)

    # Lampu kota malam di sisi gelap bola dunia
    if it.get("night_lights", True) and morph < 0.98:
        ntex = _get_night_tex()
        if ntex is not None:
            nth, ntw, _ = ntex.shape
            nu_idx = np.clip((((lon_blend + 180.0) % 360.0) / 360.0) * (ntw - 1), 0, ntw - 1).astype(np.int32)
            nv_idx = np.clip(((90.0 - lat_blend) / 180.0) * (nth - 1), 0, nth - 1).astype(np.int32)
            n_rgb = ntex[nv_idx, nu_idx]
            night_w = np.clip((0.36 - ndotl) / 0.36, 0.0, 1.0) * (1.0 - morph) * inside_sphere.astype(np.float64)
            rgb = np.clip(rgb + n_rgb * (night_w[..., None].astype(np.float32) * 1.15), 0.0, 1.0)

    # Latar luar angkasa + pendar atmosfer biru tipis di tepi bola dunia
    bg_space = np.zeros((gh, gw, 3), dtype=np.float32)
    bg_space[..., 0] = 0.025
    bg_space[..., 1] = 0.038
    bg_space[..., 2] = 0.068

    atmo = np.exp(-np.maximum(0.0, (np.sqrt(r2) - 0.96) * 14.0)) * (1.0 - inside_sphere.astype(np.float32))
    bg_space[..., 0] += 0.12 * atmo
    bg_space[..., 1] += 0.38 * atmo
    bg_space[..., 2] += 0.78 * atmo

    # Masker bola dunia membesar menutupi seluruh layar saat morph mendekati 1
    alpha_mask = np.where(inside_sphere, 1.0, morph).astype(np.float32)
    final_rgb = rgb * alpha_mask[..., None] + bg_space * (1.0 - alpha_mask[..., None])

    # Transisi fade-out halus di 10% akhir agar menyatu sempurna dengan vector layer peta datar
    layer_alpha = 1.0 - max(0.0, (morph - 0.88) / 0.12)
    im = Image.fromarray(np.clip(final_rgb * 255.0, 0, 255).astype(np.uint8)).resize((R.W, R.H), Image.BILINEAR)
    if layer_alpha >= 0.99:
        ctx.canvas.paste(im, (0, 0))
    elif layer_alpha > 0.01:
        blended = Image.blend(ctx.canvas.convert("RGB"), im, layer_alpha)
        ctx.canvas.paste(blended, (0, 0))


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
