# -*- coding: utf-8 -*-
"""
plugins/docu_cinema_fx.py (v2) - Sinematografi & Atmosfer Dokumenter Bening untuk Chronicle V4
Perbaikan v2:
  - cinemaLens di z_index=15 (hanya memberi kedalaman pada peta dasar, teks & kendaraan tetap 100% tajam)
  - Default grain=0.0 (master digital bening bebas noise kompresi)
  - cityPin otomatis fade-out mulus saat mendekati tepi layar (tidak pernah menumpuk di atas judul)
"""
from __future__ import annotations
import logging

import os
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from render import (
    Sprite,
    blit,
    clamp01,
    col,
    ease_out,
    env,
    get_font,
    get_t,
    get_until,
    register_element,
)
logger = logging.getLogger(__name__)

_FONT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "fonts")


@lru_cache(maxsize=64)
def _cin_font(kind: str, size: int):
    size = max(8, int(round(size)))
    fname = "JetBrainsMono-Bold.ttf" if kind == "mono" else "Inter-Bold.ttf"
    fpath = os.path.join(_FONT_DIR, fname)
    if os.path.isfile(fpath):
        try:
            return ImageFont.truetype(fpath, size)
        except Exception as _exc:
            logger.warning("[_cin_font] gagal memuat font: %s", _exc)
            pass
    return get_font("mono" if kind == "mono" else "sans_bold", size)


# ==============================================================================
# 1. CITY / PORT / AIRPORT EDITORIAL PIN ("cityPin")
# ==============================================================================
@register_element(
    "cityPin",
    z_index=44,
    sfx="pop",
    doc="Pin lokasi kota/pelabuhan/bandara editorial dengan stem vertikal, cincin radar, dan auto-fade saat keluar layar.",
    schema={
        "pos": "[lon, lat] koordinat geografis",
        "name": "nama kota/lokasi",
        "sub": "sub-keterangan (mis. 'PELABUHAN UTAMA' / 'HUB UDARA')",
        "accent": "warna aksen pin (default #F4B942)",
        "stem": "tinggi tiang garis ke label (default 32)",
        "pulse": "tampilkan cincin radar berdenyut (default true)",
    },
    example={"t": 0.4, "pos": [103.85, 1.28], "name": "SINGAPURA", "sub": "SELAT MALAKA", "accent": "#55D6C2"},
)
def draw_city_pin(R, ctx, it):
    canvas, cam, t = ctx.canvas, ctx.cam, ctx.t
    t0, until = get_t(it), get_until(it, ctx.send)
    a = env(t, t0, until, 0.25, 0.30)
    if a <= 0.0 or "pos" not in it:
        return

    lon, lat = float(it["pos"][0]), float(it["pos"][1])
    sx, sy = cam.xy(lon, lat)
    k = R.k

    # Fade-out mulus sebelum pin menyentuh margin tepi layar agar tidak pernah menabrak judul
    edge_pad = 75.0 * k
    fade_span = 55.0 * k
    vis = (
        clamp01((sx - edge_pad) / fade_span)
        * clamp01((R.W - edge_pad - sx) / fade_span)
        * clamp01((sy - edge_pad * 1.35) / fade_span)
        * clamp01((R.H - edge_pad - sy) / fade_span)
    )
    alpha = a * vis
    if alpha <= 0.02:
        return

    accent = col(it.get("accent"), (244, 185, 66))
    name = str(it.get("name", "")).upper()
    sub = str(it.get("sub", "")).upper()
    stem_h = float(it.get("stem", 32.0)) * k
    grow = ease_out(clamp01((t - t0) / 0.45))

    f_name = _cin_font("sans", int(14.5 * k))
    f_sub = _cin_font("mono", int(11.0 * k))
    tw = max(int(f_name.getlength(name)) if name else 0, int(f_sub.getlength(sub)) if sub else 0)
    pad_x = int(10 * k)
    pad_y = int(5 * k)
    bw = max(int(48 * k), tw + pad_x * 2)
    bh = pad_y * 2 + (int(17 * k) if name else 0) + (int(14 * k) if sub else 0)

    cur_stem = stem_h * grow
    candidates = [
        (sx - bw * 0.5, sy - cur_stem - bh),
        (sx - bw * 0.5, sy + cur_stem),
        (sx + cur_stem * 0.85, sy - bh * 0.5),
        (sx - cur_stem * 0.85 - bw, sy - bh * 0.5),
        (sx + cur_stem * 0.7, sy - cur_stem - bh),
        (sx - cur_stem * 0.7 - bw, sy - cur_stem - bh),
    ]
    bx, by = candidates[0]
    found_clean = False
    for cx_cand, cy_cand in candidates:
        if cx_cand < 14 * k or cx_cand + bw > R.W - 14 * k or cy_cand < 14 * k or cy_cand + bh > R.H - 14 * k:
            continue
        cand_box = (cx_cand, cy_cand, cx_cand + bw, cy_cand + bh)
        if not hasattr(R, "box_overlaps") or not R.box_overlaps(cand_box, pad=6.0 * k):
            bx, by = cx_cand, cy_cand
            found_clean = True
            break
    if not found_clean:
        bx = max(14 * k, min(R.W - bw - 14 * k, sx - bw * 0.5))
        by = max(R.H * 0.23, sy - cur_stem - bh - 48 * k)
        if hasattr(R, "box_overlaps") and R.box_overlaps((bx, by, bx + bw, by + bh), pad=4.0 * k):
            alpha *= 0.20
    if hasattr(R, "reserve_layout_box"):
        R.reserve_layout_box((bx, by, bx + bw, by + bh))
    place_above = (by + bh * 0.5) < sy

    x0 = int(max(0, min(sx - 28 * k, bx - 6 * k)))
    y0 = int(max(0, min(sy - 28 * k, by - 6 * k)))
    x1 = int(min(R.W, max(sx + 28 * k, bx + bw + 6 * k)))
    y1 = int(min(R.H, max(sy + 28 * k, by + bh + 6 * k)))
    if x1 - x0 < 6 or y1 - y0 < 6:
        return

    layer = Image.new("RGBA", (x1 - x0, y1 - y0), (0, 0, 0, 0))
    dr = ImageDraw.Draw(layer, "RGBA")
    lx, ly = sx - x0, sy - y0

    if it.get("pulse", True):
        ph = (t * 0.7) % 1.0
        r_r = (5.0 + 18.0 * ease_out(ph)) * k
        a_r = int(165 * (1.0 - ph))
        if a_r > 4:
            dr.ellipse([lx - r_r, ly - r_r, lx + r_r, ly + r_r], outline=accent + (a_r,), width=max(1, int(1.6 * k)))

    anchor_x = max(bx, min(bx + bw, sx)) - x0
    anchor_y = max(by, min(by + bh, sy)) - y0
    dr.line([(lx, ly), (anchor_x, anchor_y)], fill=accent + (225,), width=max(1, int(1.8 * k)))

    r_dot = 4.2 * k
    dr.ellipse([lx - r_dot, ly - r_dot, lx + r_dot, ly + r_dot], fill=accent + (255,), outline=(10, 16, 26, 240))

    if name or sub:
        rx, ry = bx - x0, by - y0
        dr.rounded_rectangle(
            [rx, ry, rx + bw, ry + bh],
            radius=int(5 * k),
            fill=(10, 16, 26, 224),
            outline=accent + (150,),
            width=max(1, int(1.2 * k)),
        )
        ty = ry + pad_y - int(1 * k)
        if name:
            dr.text((rx + pad_x, ty), name, font=f_name, fill=(250, 252, 255, 255))
            ty += int(17 * k)
        if sub:
            dr.text((rx + pad_x, ty), sub, font=f_sub, fill=accent + (240,))

    blit(canvas, Sprite(layer, 0), x0, y0, alpha, 1.0)


# ==============================================================================
# 2. PROCEDURAL PARALLAX CLOUD LAYER ("cloudLayer")
# ==============================================================================
@lru_cache(maxsize=4)
def _generate_cloud_tile(seed: int = 42) -> Image.Image:
    rng = np.random.default_rng(seed)
    w, h = 640, 360
    acc = np.zeros((h, w), dtype=np.float32)

    for gw, gh, weight in [(8, 5, 0.45), (16, 9, 0.30), (32, 18, 0.16), (64, 36, 0.09)]:
        grid = rng.uniform(0.0, 1.0, (gh, gw)).astype(np.float32)
        pil_g = Image.fromarray((grid * 255).astype(np.uint8))
        up = np.asarray(pil_g.resize((w, h), Image.Resampling.BICUBIC), dtype=np.float32) / 255.0
        acc += up * weight

    cloud = np.clip((acc - 0.58) / 0.32, 0.0, 1.0) ** 1.6
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    rgba[..., 0] = 242
    rgba[..., 1] = 247
    rgba[..., 2] = 255
    rgba[..., 3] = (cloud * 255.0).astype(np.uint8)
    img = Image.fromarray(rgba, "RGBA")
    return img.filter(ImageFilter.GaussianBlur(radius=2.5))


@register_element(
    "cloudLayer",
    z_index=38,
    sfx=None,
    doc="Lapisan awan tinggi parallax halus di bawah ikon kendaraan & teks agar tetap bening.",
    schema={
        "opacity": "transparansi awan 0.0 - 0.35 (default 0.12)",
        "speed": "kecepatan angin awan (default 12.0)",
        "parallax": "faktor gerak parallax terhadap kamera (default 1.35)",
        "seed": "variasi bentuk awan (default 42)",
    },
    example={"t": 0.0, "opacity": 0.12, "speed": 12.0, "parallax": 1.35},
)
def draw_cloud_layer(R, ctx, it):
    canvas, cam, t = ctx.canvas, ctx.cam, ctx.t
    t0, until = get_t(it), get_until(it, ctx.send)
    a = env(t, t0, until, 0.35, 0.35)
    if a <= 0.0:
        return

    opacity = clamp01(float(it.get("opacity", 0.12)))
    if opacity <= 0.005:
        return

    speed = float(it.get("speed", 12.0)) * R.k
    par = float(it.get("parallax", 1.35))
    seed = int(it.get("seed", 42))

    tile = _generate_cloud_tile(seed).resize((R.W, R.H), Image.Resampling.BILINEAR)
    ox = int((-cam.cx * cam.s * par + t * speed) % R.W)
    oy = int((cam.cy * cam.s * par + t * speed * 0.25) % R.H)

    arr = np.asarray(tile)
    shifted = np.roll(np.roll(arr, ox, axis=1), oy, axis=0)
    cloud_img = Image.fromarray(shifted, "RGBA")
    blit(canvas, Sprite(cloud_img, 0), 0, 0, a * opacity, 1.0)


# ==============================================================================
# 3. CINEMA LENS: MAP-ONLY TILT-SHIFT DEPTH (z_index=15 -> TEKS & IKON 100% TAJAM)
# ==============================================================================
@lru_cache(maxsize=8)
def _tilt_shift_mask(W: int, H: int, focus_y: float = 0.50, band_half: float = 0.28) -> Image.Image:
    ys = np.linspace(0.0, 1.0, H, dtype=np.float32)[:, None]
    dist = np.abs(ys - focus_y)
    m = np.clip((dist - band_half) / max(0.08, 0.50 - band_half), 0.0, 1.0)
    m = m * m * (3.0 - 2.0 * m)
    mask_2d = np.broadcast_to((m * 255.0).astype(np.uint8), (H, W))
    return Image.fromarray(mask_2d, "L")


@register_element(
    "cinemaLens",
    z_index=15,
    sfx=None,
    doc="Efek optik kedalaman peta dasar (Tilt-Shift halus di z=15 sehingga judul, teks & kendaraan tetap 100% tajam tanpa noise).",
    schema={
        "tiltShift": "kekuatan blur lembut tepi peta 0.0 - 1.0 (default 0.30)",
        "focusY": "posisi vertikal fokus tajam 0.0 - 1.0 (default 0.50)",
        "grain": "intensitas grain (default 0.0 untuk hasil bening bebas noise)",
    },
    example={"t": 0.0, "tiltShift": 0.30, "focusY": 0.50, "grain": 0.0},
)
def draw_cinema_lens(R, ctx, it):
    canvas, t = ctx.canvas, ctx.t
    t0, until = get_t(it), get_until(it, ctx.send)
    a = env(t, t0, until, 0.25, 0.25)
    if a <= 0.0:
        return

    ts_strength = clamp01(float(it.get("tiltShift", 0.30))) * a
    focus_y = float(it.get("focusY", 0.50))
    grain = clamp01(float(it.get("grain", 0.0))) * a

    if ts_strength > 0.02:
        blur_r = max(1.0, 5.0 * R.k * ts_strength)
        blurred = canvas.filter(ImageFilter.GaussianBlur(radius=blur_r))
        mask = _tilt_shift_mask(R.W, R.H, round(focus_y, 2), 0.28)
        comp = Image.composite(blurred, canvas, mask)
        canvas.paste(comp)

    if grain > 0.002:
        rng = np.random.default_rng(int(t * 24.0) + 1337)
        noise = rng.normal(0.0, 255.0 * grain, (R.H, R.W, 1)).astype(np.float32)
        arr = np.asarray(canvas, dtype=np.float32)
        arr[..., :3] = np.clip(arr[..., :3] + noise, 0.0, 255.0)
        canvas.paste(Image.fromarray(arr.astype(np.uint8), canvas.mode))
