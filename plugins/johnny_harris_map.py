# -*- coding: utf-8 -*-
"""
plugins/johnny_harris_map.py - Peta Kertas Taktil ala Johnny Harris + Pegunungan 3D & Sketsa Tinta
==================================================================================================
Elemen terdaftar:
  - paperMap    : Peta kertas vintage dengan relief pegunungan 3D (hillshade), kontur laut,
                  serat kertas, lipatan peta, & kompas mawar (selaras 1:1 dengan kamera `cam`).
  - sketchArrow : Panah sketsa spidol/tinta gambar tangan dengan animasi progresif.
  - inkCircle   : Lingkaran spidol/tinta ganda gambar tangan untuk menyorot titik penting.
"""
from __future__ import annotations

import math
import os
from functools import lru_cache
from typing import Any, Dict, List, Tuple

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
    lerp,
    register_element,
)

_ASSET_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "earth")


@lru_cache(maxsize=4)
def _load_earth_arrays() -> Tuple[Optional[np.ndarray], Optional[np.ndarray]]:
    """Muat earth_topology.png (elevasi) dan earth_water.png (masker laut) sebagai array float32."""
    topo_path = os.path.join(_ASSET_DIR, "earth_topology.png")
    water_path = os.path.join(_ASSET_DIR, "earth_water.png")
    topo = None
    water = None
    if os.path.isfile(topo_path):
        topo = np.asarray(Image.open(topo_path).convert("L"), dtype=np.float32) / 255.0
    if os.path.isfile(water_path):
        water = np.asarray(Image.open(water_path).convert("L"), dtype=np.float32) / 255.0
    return topo, water


@lru_cache(maxsize=8)
def _paper_noise_tile(w: int, h: int, seed: int = 1973) -> np.ndarray:
    rng = np.random.default_rng(seed)
    coarse = rng.normal(0.0, 5.5, (max(16, h // 4), max(16, w // 4))).astype(np.float32)
    fine = rng.normal(0.0, 4.0, (h, w)).astype(np.float32)
    c_img = Image.fromarray(np.clip(coarse + 128.0, 0, 255).astype(np.uint8)).resize((w, h), Image.Resampling.BILINEAR)
    c_arr = np.asarray(c_img, dtype=np.float32) - 128.0
    return (c_arr * 0.65 + fine * 0.55)[..., None]


def _render_paper_basemap(cam, W: int, H: int, style: str, relief_strength: float, folds: bool, compass: bool) -> Image.Image:
    topo, water = _load_earth_arrays()
    # Render pada resolusi 1/2 lalu upscale LANCZOS/BILINEAR agar cepat & mulus
    rw, rh = max(160, W // 2), max(90, H // 2)
    xs = np.linspace(0.0, float(W), rw, endpoint=False, dtype=np.float64)
    ys = np.linspace(0.0, float(H), rh, endpoint=False, dtype=np.float64)

    lon_1d = cam.cx + (xs - W * 0.5) / cam.s
    lon_1d = ((lon_1d + 180.0) % 360.0) - 180.0
    wy_1d = cam.cy + (H * 0.5 - ys) / cam.s
    # Inverse Mercator -> lat dalam derajat [-85, 85]
    wy_rad = np.radians(np.clip(wy_1d, -210.0, 210.0))
    lat_1d = np.degrees(2.0 * np.arctan(np.exp(wy_rad)) - math.pi / 2.0)
    lat_1d = np.clip(lat_1d, -85.0, 85.0)

    def _sample_bilinear(arr, u_arr, v_arr):
        ah, aw = arr.shape
        u_c = np.clip(u_arr, 0.0, aw - 1.001)
        v_c = np.clip(v_arr, 0.0, ah - 1.001)
        u0 = u_c.astype(np.int32)
        v0 = v_c.astype(np.int32)
        u1 = np.minimum(u0 + 1, aw - 1)
        v1 = np.minimum(v0 + 1, ah - 1)
        du = (u_c - u0)[None, :].astype(np.float32)
        dv = (v_c - v0)[:, None].astype(np.float32)
        c00 = arr[np.ix_(v0, u0)]
        c10 = arr[np.ix_(v0, u1)]
        c01 = arr[np.ix_(v1, u0)]
        c11 = arr[np.ix_(v1, u1)]
        return (c00 * (1.0 - du) + c10 * du) * (1.0 - dv) + (c01 * (1.0 - du) + c11 * du) * dv

    if topo is not None:
        th, tw = topo.shape
        u = ((lon_1d + 180.0) / 360.0) * (tw - 1)
        v = ((90.0 - lat_1d) / 180.0) * (th - 1)
        elev = _sample_bilinear(topo, u, v)
        if water is not None:
            wh, ww = water.shape
            wu = ((lon_1d + 180.0) / 360.0) * (ww - 1)
            wv = ((90.0 - lat_1d) / 180.0) * (wh - 1)
            is_ocean = _sample_bilinear(water, wu, wv) > 0.45
        else:
            is_ocean = elev < 0.04
    else:
        elev = np.zeros((rh, rw), dtype=np.float32)
        is_ocean = np.ones((rh, rw), dtype=bool)

    # Hitung 3D Hillshade multi-directional dari gradien elevasi (cahaya barat laut 315° + rim light 45°)
    gy, gx = np.gradient(elev)
    slope = np.hypot(gx, gy) * (9.5 * relief_strength)
    aspect = np.arctan2(-gy, gx)
    az = math.radians(315.0)
    alt = math.radians(40.0)
    shade = np.sin(alt) * np.cos(np.arctan(slope)) + np.cos(alt) * np.sin(np.arctan(slope)) * np.cos(az - aspect)
    # Tambahkan rim light sekunder agar punggungan gunung dan bukit tampak 3D tegas
    shade_rim = np.sin(math.radians(55.0)) * np.cos(np.arctan(slope * 0.7)) + np.cos(math.radians(55.0)) * np.sin(np.arctan(slope * 0.7)) * np.cos(math.radians(45.0) - aspect)
    shade = np.clip(shade * 0.82 + shade_rim * 0.25, 0.22, 1.42)

    # Palet warna peta kertas dokumenter (Map 2: parchment warm archival)
    style = "parchment"
    ocean_rgb = np.array([174.0, 196.0, 204.0], dtype=np.float32)
    land_low = np.array([237.0, 226.0, 201.0], dtype=np.float32)
    land_high = np.array([196.0, 168.0, 128.0], dtype=np.float32)
    peak_rgb = np.array([248.0, 242.0, 230.0], dtype=np.float32)
    coast_col = (84, 74, 60, 175)

    # Interpolasi ketinggian daratan (lowland -> mountain -> alpine peak)
    t_mid = np.clip(elev / 0.52, 0.0, 1.0)[..., None]
    t_peak = np.clip((elev - 0.52) / 0.45, 0.0, 1.0)[..., None]
    land_rgb = land_low * (1.0 - t_mid) + land_high * t_mid
    land_rgb = land_rgb * (1.0 - t_peak) + peak_rgb * t_peak

    # Terapkan hillshade pada daratan & relief halus di batimetri laut
    land_shaded = land_rgb * (0.72 + 0.42 * shade[..., None])
    ocean_shaded = ocean_rgb * (0.90 + 0.14 * shade[..., None])

    rgb = np.where(is_ocean[..., None], ocean_shaded, land_shaded)

    # Garis kontur topografi (bukit & lereng gunung) + sungai lembah prosedural
    if relief_strength > 0.2:
        # Kontur elevasi tiap 0.14 unit ketinggian di daratan
        contour_phase = np.abs(np.sin(elev * (math.pi / 0.14)))
        contour_line = ((contour_phase < 0.08) & (~is_ocean) & (elev > 0.10)).astype(np.float32)[..., None]
        rgb = rgb * (1.0 - contour_line * 0.18) + np.array([92.0, 74.0, 52.0], dtype=np.float32) * (contour_line * 0.18)

        # Jaringan sungai berliku dari punggungan gunung ke dataran rendah (lembah drainase)
        # Deteksi lembah lokal berdasarkan kelengkungan elevasi (Laplacian positif pada elevasi sedang)
        lap = (
            np.roll(elev, 1, axis=0) + np.roll(elev, -1, axis=0)
            + np.roll(elev, 1, axis=1) + np.roll(elev, -1, axis=1)
            - 4.0 * elev
        )
        river_mask = ((~is_ocean) & (elev > 0.04) & (elev < 0.52) & (lap > 0.0085)).astype(np.float32)[..., None]
        river_col = np.array([104.0, 146.0, 164.0], dtype=np.float32) if style == "parchment" else np.array([62.0, 118.0, 158.0], dtype=np.float32)
        rgb = rgb * (1.0 - river_mask * 0.62) + river_col * (river_mask * 0.62)

    # Garis pantai bertekstur tinta
    coast_edge = np.abs(np.gradient(is_ocean.astype(np.float32))[0]) + np.abs(np.gradient(is_ocean.astype(np.float32))[1])
    coast_mask = np.clip(coast_edge * 1.6, 0.0, 1.0)[..., None]
    c_rgb = np.array(coast_col[:3], dtype=np.float32)
    rgb = rgb * (1.0 - coast_mask * 0.55) + c_rgb * (coast_mask * 0.55)

    # Tekstur serat kertas + vignette tepi halus
    noise = _paper_noise_tile(rw, rh)
    rgb = np.clip(rgb + noise, 0, 255).astype(np.uint8)
    base_img = Image.fromarray(rgb).resize((W, H), Image.Resampling.BILINEAR).convert("RGBA")

    if folds or compass:
        d = ImageDraw.Draw(base_img, "RGBA")
        if folds:
            # Garis lipatan peta kertas halus berbasis RGBA (tetap mempertahankan channel 'A')
            crease = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            dc = ImageDraw.Draw(crease, "RGBA")
            for fx in (0.25, 0.50, 0.75):
                x = int(W * fx)
                dc.line([(x, 0), (x, H)], fill=(40, 32, 22, 16), width=2)
                dc.line([(x + 2, 0), (x + 2, H)], fill=(255, 250, 240, 14), width=1)
            for fy in (0.50,):
                y = int(H * fy)
                dc.line([(0, y), (W, y)], fill=(40, 32, 22, 16), width=2)
                dc.line([(0, y + 2), (W, y + 2)], fill=(255, 250, 240, 14), width=1)
            base_img = Image.alpha_composite(base_img.convert("RGBA"), crease)
            d = ImageDraw.Draw(base_img, "RGBA")
        if compass:
            # Kompas mawar klasik di pojok kanan bawah
            cx, cy = W - 78, H - 78
            r_out = 36
            ink = (70, 60, 48, 155) if style == "parchment" else (210, 220, 230, 150)
            d.ellipse([cx - r_out, cy - r_out, cx + r_out, cy + r_out], outline=ink, width=2)
            d.polygon([(cx, cy - r_out + 4), (cx - 7, cy), (cx + 7, cy)], fill=(195, 55, 45, 185))
            d.polygon([(cx, cy + r_out - 4), (cx - 7, cy), (cx + 7, cy)], fill=ink)
            d.line([(cx - r_out + 4, cy), (cx + r_out - 4, cy)], fill=ink, width=2)
            f_n = get_font("mono", 12)
            d.text((cx - 4, cy - r_out - 16), "N", font=f_n, fill=ink)

    return base_img


@register_element(
    "paperMap",
    z_index=5,
    doc="Map 2 (Default Dokumenter): Peta kertas taktil parchment dengan relief 3D, batas negara, graticule, rute, kota, & kompas.",
    schema={
        "style": "parchment (default & satu-satunya gaya aktif)",
        "relief": "kekuatan hillshade pegunungan 0.0..2.5 (default 1.35)",
        "folds": "tampilkan garis lipatan peta kertas (default true)",
        "compass": "tampilkan kompas mawar di sudut (default true)",
        "borders": "tampilkan batas negara (default true)",
        "graticule": "tampilkan garis lintang/bujur halus (default true)",
        "cities": "daftar kota [{'name','lon','lat'}] atau True untuk kota strategis",
        "routes": "daftar rute [{'from':[lon,lat],'to':[lon,lat]}]",
        "opacity": "opasitas lapisan peta kertas (default 0.97)",
    },
)
def draw_paper_map(R, ctx, it):
    from maps.map_tools_connector import (
        draw_connected_cities,
        draw_connected_routes,
        draw_country_borders,
        draw_graticule_overlay,
        draw_soft_vignette,
    )
    t = ctx.t
    t0 = get_t(it, ctx.scene.get("start", 0.0))
    until = get_until(it, ctx.send)
    if t < t0 or t >= until:
        return

    a = env(t, t0, until, float(it.get("fade_in", 0.25)), float(it.get("fade_out", 0.25))) * float(it.get("opacity", 0.97))
    if a <= 0.01:
        return

    style = "parchment"
    relief = float(it.get("relief", 1.35))
    folds = bool(it.get("folds", True))
    compass = bool(it.get("compass", True))

    img = _render_paper_basemap(ctx.cam, R.W, R.H, style, relief, folds, compass)
    if it.get("graticule", True):
        img = draw_graticule_overlay(img, ctx.cam, step_deg=15.0, line_rgba=(88, 76, 62, 34))
    if it.get("borders", True):
        img = draw_country_borders(img, R, ctx.cam, border_rgba=(78, 66, 54, 125), width_px=max(1, int(round(1.2 * R.k))))
    if it.get("routes"):
        dur = max(0.2, until - t0)
        prog = min(1.0, (t - t0) / min(dur, float(it.get("route_dur", 1.5))))
        img = draw_connected_routes(img, ctx.cam, it.get("routes"), progress=prog, route_rgba=(185, 48, 38, 225), width_px=max(2, int(round(2.5 * R.k))))
    if it.get("cities"):
        img = draw_connected_cities(img, ctx.cam, it.get("cities"), accent_rgba=(185, 48, 38, 235), text_rgba=(42, 34, 28, 240), font=get_font("mono", max(11, int(12 * R.k))))
    img = draw_soft_vignette(img, strength=float(it.get("vignette", 0.16)))

    spr = Sprite(img, 0)
    blit(ctx.canvas, spr, 0.0, 0.0, a, 1.0)


# ==============================================================================
# 2. SKETCH ARROW & INK CIRCLE (Anotasi Spidol / Tinta ala Johnny Harris)
# ==============================================================================
def _resolve_pt(pt, cam, W: int, H: int) -> Tuple[float, float]:
    fx, fy = float(pt[0]), float(pt[1])
    if 0.0 <= fx <= 1.0 and 0.0 <= fy <= 1.0:
        return fx * W, fy * H
    return cam.xy(fx, fy)


@register_element(
    "sketchArrow",
    z_index=52,
    sfx="marker",
    doc="Panah sketsa tinta/spidol gambar tangan ala Johnny Harris (koordinat [fx,fy] atau [lon,lat]).",
    schema={
        "from": "[fx, fy] atau [lon, lat] titik pangkal",
        "to": "[fx, fy] atau [lon, lat] titik ujung panah",
        "color": "warna tinta/spidol (default #E63946)",
        "width": "ketebalan garis (default 6)",
        "curve": "kelengkungan panah (default 0.22)",
        "dur": "durasi animasi menggambar (default 0.65)",
    },
)
def draw_sketch_arrow(R, ctx, it):
    t = ctx.t
    t0 = get_t(it, ctx.scene.get("start", 0.0))
    until = get_until(it, ctx.send)
    if t < t0 or t >= until or "from" not in it or "to" not in it:
        return

    a = env(t, t0, until, 0.12, 0.22) * float(it.get("opacity", 1.0))
    if a <= 0.01:
        return

    p0 = _resolve_pt(it["from"], ctx.cam, R.W, R.H)
    p2 = _resolve_pt(it["to"], ctx.cam, R.W, R.H)
    dur = max(0.15, float(it.get("dur", 0.65)))
    prog = ease_out(clamp01((t - t0) / dur))

    dx, dy = p2[0] - p0[0], p2[1] - p0[1]
    dist = max(1.0, math.hypot(dx, dy))
    curve = float(it.get("curve", 0.22))
    nx, ny = -dy / dist, dx / dist
    p1 = ((p0[0] + p2[0]) * 0.5 + nx * dist * curve, (p0[1] + p2[1]) * 0.5 + ny * dist * curve)

    steps = 40
    pts: List[Tuple[float, float]] = []
    max_i = max(2, int(round(steps * prog)))
    for i in range(max_i + 1):
        u = i / float(steps)
        bx = (1 - u) ** 2 * p0[0] + 2 * (1 - u) * u * p1[0] + u ** 2 * p2[0]
        by = (1 - u) ** 2 * p0[1] + 2 * (1 - u) * u * p1[1] + u ** 2 * p2[1]
        # Sedikit getaran organik tangan
        wobble = math.sin(u * 19.0) * 1.8
        pts.append((bx + nx * wobble, by + ny * wobble))

    img = Image.new("RGBA", (R.W, R.H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img, "RGBA")
    ink = col(it.get("color", "#E63946"))[:3] + (int(240 * a),)
    w = max(2, int(it.get("width", 6)))
    if len(pts) >= 2:
        d.line(pts, fill=ink, width=w, joint="curve")

    # Mata panah di ujung saat progress > 0.75
    if prog > 0.75 and len(pts) >= 2:
        tip = pts[-1]
        prev = pts[-2]
        ang = math.atan2(tip[1] - prev[1], tip[0] - prev[0])
        head_len = max(14.0, w * 3.2) * clamp01((prog - 0.75) / 0.25)
        a1 = ang + math.radians(148)
        a2 = ang - math.radians(148)
        d.line([(tip[0] + math.cos(a1) * head_len, tip[1] + math.sin(a1) * head_len), tip], fill=ink, width=w)
        d.line([(tip[0] + math.cos(a2) * head_len, tip[1] + math.sin(a2) * head_len), tip], fill=ink, width=w)

    blit(ctx.canvas, Sprite(img, 0), 0.0, 0.0, 1.0, 1.0)


@register_element(
    "inkCircle",
    z_index=53,
    sfx="marker",
    doc="Lingkaran spidol/tinta ganda gambar tangan untuk menyorot area atau kata penting.",
    schema={
        "pos": "[fx, fy] atau [lon, lat] titik pusat",
        "rx": "radius horizontal piksel (default 75)",
        "ry": "radius vertikal piksel (default 48)",
        "color": "warna tinta (default #FFE047)",
        "width": "ketebalan coretan (default 5)",
        "dur": "durasi menggambar (default 0.55)",
    },
)
def draw_ink_circle(R, ctx, it):
    t = ctx.t
    t0 = get_t(it, ctx.scene.get("start", 0.0))
    until = get_until(it, ctx.send)
    if t < t0 or t >= until:
        return

    a = env(t, t0, until, 0.10, 0.22) * float(it.get("opacity", 1.0))
    if a <= 0.01:
        return

    cx, cy = _resolve_pt(it.get("pos", [0.5, 0.5]), ctx.cam, R.W, R.H)
    rx = float(it.get("rx", 75))
    ry = float(it.get("ry", 48))
    dur = max(0.15, float(it.get("dur", 0.55)))
    prog = ease_out(clamp01((t - t0) / dur))

    total_ang = math.radians(405.0 * prog)  # Overdraw sedikit 405 derajat seperti coretan spidol asli
    steps = 64
    pts: List[Tuple[float, float]] = []
    for i in range(int(steps * prog) + 1):
        u = i / float(steps)
        ang = -0.35 + total_ang * (u / max(1e-4, prog))
        r_mod = 1.0 + 0.05 * math.sin(ang * 3.0) + 0.03 * math.cos(ang * 5.0)
        pts.append((cx + math.cos(ang) * rx * r_mod, cy + math.sin(ang) * ry * r_mod))

    img = Image.new("RGBA", (R.W, R.H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img, "RGBA")
    ink = col(it.get("color", "#FFE047"))[:3] + (int(235 * a),)
    w = max(2, int(it.get("width", 5)))
    if len(pts) >= 2:
        d.line(pts, fill=ink, width=w, joint="curve")

    blit(ctx.canvas, Sprite(img, 0), 0.0, 0.0, 1.0, 1.0)
