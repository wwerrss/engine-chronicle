# -*- coding: utf-8 -*-
"""
plugins/weather_atmosphere_fx.py - Efek Cuaca & Atmosfer 3D World-Space
=======================================================================
Elemen terdaftar:
- volumetricClouds    : Awan kumulus 3D dengan normal-map sun shading, paralaks ketinggian, & bayangan di peta.
- rainStorm           : Sel badai 3D terlokalisasi (lonlat + radius) dengan awan petir, kilat internal, & hujan miring.
- atmosphereParticles : Partikel atmosfer 3D dengan kedalaman paralaks (dust, embers, snow).
"""
from __future__ import annotations

import math
from functools import lru_cache
from typing import Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from render import (
    Sprite,
    blit,
    clamp01,
    col,
    env,
    get_t,
    get_until,
    register_element,
)


@lru_cache(maxsize=8)
def _build_seamless_cloud_heightmap(size: int = 512, seed: int = 77) -> np.ndarray:
    """Bangun heightmap awan multi-oktaf seamless (periodic) untuk sampling koordinat dunia."""
    rng = np.random.default_rng(seed)
    acc = np.zeros((size, size), dtype=np.float32)
    amp = 0.52
    for oct_idx in range(5):
        grid_n = 4 * (2 ** oct_idx)
        g = rng.uniform(0.0, 1.0, (grid_n, grid_n)).astype(np.float32)
        # Pad periodik agar tepi kiri-kanan & atas-bawah menyatu mulus
        g_pad = np.pad(g, 2, mode="wrap")
        pil_g = Image.fromarray((g_pad * 255.0).astype(np.uint8), "L")
        up_size = size + int(4 * (size / grid_n))
        up = np.asarray(pil_g.resize((up_size, up_size), Image.Resampling.BICUBIC), dtype=np.float32) / 255.0
        crop_off = int(2 * (size / grid_n))
        acc += up[crop_off:crop_off + size, crop_off:crop_off + size] * amp
        amp *= 0.48
    acc = (acc - acc.min()) / max(1e-5, acc.max() - acc.min())
    return acc


def _sample_world_tile(tile: np.ndarray, wx: np.ndarray, wy: np.ndarray, freq: float) -> np.ndarray:
    """Bilinear sampling cepat dari heightmap periodik menggunakan koordinat dunia (wx, wy)."""
    n = tile.shape[0]
    u = (wx * freq) % n
    v = (wy * freq) % n
    u0 = np.floor(u).astype(np.int32) & (n - 1)
    v0 = np.floor(v).astype(np.int32) & (n - 1)
    u1 = (u0 + 1) & (n - 1)
    v1 = (v0 + 1) & (n - 1)
    fu = (u - np.floor(u)).astype(np.float32)
    fv = (v - np.floor(v)).astype(np.float32)

    c00 = tile[v0, u0]
    c10 = tile[v0, u1]
    c01 = tile[v1, u0]
    c11 = tile[v1, u1]
    return (c00 * (1.0 - fu) + c10 * fu) * (1.0 - fv) + (c01 * (1.0 - fu) + c11 * fu) * fv


# ==============================================================================
# 1. VOLUMETRIC CLOUDS 3D (World-Locked, Normal Shading, & Ground Shadow)
# ==============================================================================
@register_element(
    "volumetricClouds",
    z_index=39,
    doc="Awan kumulus 3D dengan pencahayaan matahari, paralaks ketinggian, & bayangan jatuh di atas peta.",
    schema={
        "opacity": "opasitas awan 0..1 (default 0.65)",
        "speed": "kecepatan gerak angin (default 24)",
        "shadow": "tampilkan bayangan awan jatuh ke peta (default true)",
        "tint": "warna puncak awan (default #FFFFFF)",
        "coverage": "kepadatan tutupan awan 0.2..0.8 (default 0.48)",
        "altitude": "ketinggian awan untuk efek paralaks & jarak bayangan (default 1.0)",
        "scale": "skala ukuran gugusan awan dalam derajat peta (default 48.0)",
    },
)
def draw_volumetric_clouds(R, ctx, it):
    t = ctx.t
    cam = ctx.cam
    t0 = get_t(it, ctx.scene.get("start", 0.0))
    until = get_until(it, ctx.send)
    if t < t0 or t >= until:
        return

    a = env(t, t0, until, 0.45, 0.45) * float(it.get("opacity", 0.65))
    if a <= 0.01:
        return

    rw, rh = max(320, R.W // 3), max(180, R.H // 3)
    hmap = _build_seamless_cloud_heightmap(512, seed=int(it.get("seed", 77)))

    speed = float(it.get("speed", 24.0))
    altitude = float(it.get("altitude", 1.0))
    scale_deg = max(10.0, float(it.get("scale", 48.0)))
    coverage = clamp01(float(it.get("coverage", 0.48)))
    thresh = 0.68 - coverage * 0.42

    # Grid koordinat layar -> koordinat dunia Mercator
    xs = np.linspace(0.0, float(R.W), rw, endpoint=False, dtype=np.float64)[None, :]
    ys = np.linspace(0.0, float(R.H), rh, endpoint=False, dtype=np.float64)[:, None]

    dt = t - t0
    wind_wx = dt * (speed * 0.06)
    wind_wy = dt * (speed * 0.015)

    wx_base = cam.cx + (xs - R.W * 0.5) / cam.s - wind_wx
    wy_base = cam.cy - (ys - R.H * 0.5) / cam.s - wind_wy
    freq = 512.0 / scale_deg

    # 1. Bayangan jatuh di permukaan peta (z = 0, tergeser searah sinar matahari)
    if it.get("shadow", True):
        sun_off_x = 1.8 * altitude
        sun_off_y = -1.5 * altitude
        h_sh = _sample_world_tile(hmap, wx_base - sun_off_x, wy_base - sun_off_y, freq)
        sh_alpha = np.clip((h_sh - thresh) / max(0.08, 0.95 - thresh), 0.0, 1.0) ** 1.4
        sh_rgba = np.zeros((rh, rw, 4), dtype=np.uint8)
        sh_rgba[..., 0] = 15
        sh_rgba[..., 1] = 20
        sh_rgba[..., 2] = 30
        sh_rgba[..., 3] = np.clip(sh_alpha * 115.0 * a, 0, 255).astype(np.uint8)
        sh_img = Image.fromarray(sh_rgba, "RGBA").resize((R.W, R.H), Image.Resampling.BILINEAR)
        blit(ctx.canvas, Sprite(sh_img, 0), 0.0, 0.0, 1.0, 1.0)

    # 2. Lapisan awan 3D elevated (paralaks perspektif terhadap pusat kamera)
    par_scale = 1.0 - 0.055 * altitude
    wx_cloud = cam.cx + ((xs - R.W * 0.5) * par_scale) / cam.s - wind_wx
    wy_cloud = cam.cy - ((ys - R.H * 0.5) * par_scale) / cam.s - wind_wy

    h_val = _sample_world_tile(hmap, wx_cloud, wy_cloud, freq)
    cloud_alpha = np.clip((h_val - thresh) / max(0.08, 0.92 - thresh), 0.0, 1.0) ** 1.2

    # Hitung normal permukaan awan 3D untuk pencahayaan matahari (sun dari kiri-atas)
    gx = np.gradient(h_val, axis=1) * 22.0
    gy = np.gradient(h_val, axis=0) * 22.0
    nz = np.ones_like(gx)
    inv_len = 1.0 / np.sqrt(gx * gx + gy * gy + nz * nz)
    nx, ny, nz = -gx * inv_len, -gy * inv_len, nz * inv_len

    # Vektor cahaya matahari 3D (-0.60, -0.60, 0.53)
    ndotl = np.clip(nx * (-0.60) + ny * (-0.60) + nz * 0.53, 0.0, 1.0)
    # Ambient occlusion di bagian lembah/bawah awan
    ao = np.clip(0.35 + 0.65 * cloud_alpha, 0.0, 1.0)
    shade = np.clip(0.28 + 0.72 * ndotl * ao, 0.0, 1.0)

    top_rgb = col(it.get("tint", "#FFFFFF"))[:3]
    base_rgb = (max(35, int(top_rgb[0] * 0.42)), max(42, int(top_rgb[1] * 0.46)), max(55, int(top_rgb[2] * 0.54)))

    c_rgba = np.zeros((rh, rw, 4), dtype=np.uint8)
    for ch in range(3):
        c_rgba[..., ch] = np.clip(base_rgb[ch] + (top_rgb[ch] - base_rgb[ch]) * shade, 0, 255).astype(np.uint8)
    c_rgba[..., 3] = np.clip(cloud_alpha * 245.0 * a, 0, 255).astype(np.uint8)

    cloud_img = Image.fromarray(c_rgba, "RGBA").resize((R.W, R.H), Image.Resampling.BILINEAR)
    blit(ctx.canvas, Sprite(cloud_img, 0), 0.0, 0.0, 1.0, 1.0)


# ==============================================================================
# 2. RAIN & STORM 3D (Sel Badai Geografis, Cumulonimbus, Petir Internal & Hujan)
# ==============================================================================
@register_element(
    "rainStorm",
    z_index=41,
    sfx="rain",
    doc="Sel badai 3D di koordinat peta (lonlat + radius) dengan awan cumulonimbus, kilat internal, petir, & hujan miring.",
    schema={
        "lonlat": "[lon, lat] pusat sel badai di peta (opsional, default tengah viewport)",
        "radius": "radius sel badai dalam derajat peta (default 18.0)",
        "intensity": "kepadatan hujan 0.2..2.0 (default 1.2)",
        "wind": "sudut kemiringan angin dalam derajat (default 16)",
        "lightning": "tampilkan kilat awan & petir menyambar (default true)",
        "darkness": "kegelapan awan badai 0..0.8 (default 0.45)",
    },
)
def draw_rain_storm(R, ctx, it):
    t = ctx.t
    cam = ctx.cam
    t0 = get_t(it, ctx.scene.get("start", 0.0))
    until = get_until(it, ctx.send)
    if t < t0 or t >= until:
        return

    a = env(t, t0, until, 0.35, 0.35) * float(it.get("opacity", 1.0))
    if a <= 0.01:
        return

    intensity = max(0.1, min(2.5, float(it.get("intensity", 1.2))))
    wind_deg = float(it.get("wind", 16.0))
    darkness = max(0.0, min(0.85, float(it.get("darkness", 0.45))))
    rad = math.radians(wind_deg)
    dx_unit, dy_unit = math.sin(rad), math.cos(rad)

    # Tentukan pusat sel badai dalam piksel layar
    if "lonlat" in it and it["lonlat"]:
        lon, lat = float(it["lonlat"][0]), float(it["lonlat"][1])
        # Badai bergerak perlahan seiring waktu
        lon += (t - t0) * 0.45
        sx, sy = cam.xy(lon, lat)
        radius_deg = float(it.get("radius", 18.0))
        rx = max(90.0, radius_deg * cam.s)
        ry = rx * 0.68  # Perspektif elips 3D di atas peta
    else:
        sx, sy = R.W * 0.5, R.H * 0.45
        rx, ry = R.W * 0.48, R.H * 0.42

    img = Image.new("RGBA", (R.W, R.H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img, "RGBA")

    # 1. Bayangan gelap sel badai di permukaan peta (z = 0)
    sh_box = [sx - rx * 1.05, sy - ry * 0.55 + ry * 0.28, sx + rx * 1.05, sy + ry * 0.75 + ry * 0.28]
    d.ellipse(sh_box, fill=(10, 15, 25, int(135 * darkness * a)))

    # 2. Tirai hujan 3D jatuh dari dasar awan (sy - 0.15*ry) menuju permukaan peta (sy + 0.35*ry)
    n_drops = int(160 * intensity)
    rng = np.random.default_rng(2026)
    u_ang = rng.uniform(0.0, 2.0 * math.pi, n_drops)
    u_rad = np.sqrt(rng.uniform(0.0, 1.0, n_drops))
    depths = rng.uniform(0.5, 1.25, n_drops)

    cloud_base_y = sy - ry * 0.18
    fall_height = max(45.0, ry * 0.65)

    for i in range(n_drops):
        dep = depths[i]
        ox = sx + math.cos(u_ang[i]) * u_rad[i] * rx * 0.85
        oy_top = cloud_base_y + math.sin(u_ang[i]) * u_rad[i] * ry * 0.35
        prog = ((t * 2.4 * dep + i * 0.13) % 1.0)
        py = oy_top + prog * fall_height
        px = ox + dx_unit * (prog * fall_height)
        streak = 18.0 * dep
        alpha_d = int(clamp01(0.35 + 0.45 * dep) * 215 * a)
        d.line(
            [(px, py), (px + dx_unit * streak, py + dy_unit * streak)],
            fill=(195, 220, 245, alpha_d),
            width=2 if dep > 1.0 else 1,
        )
        # Riak percikan air saat tetes hujan menyentuh permukaan laut/peta
        if prog > 0.88:
            rip_r = (prog - 0.88) * 55.0
            d.ellipse(
                [px - rip_r, py - rip_r * 0.45, px + rip_r, py + rip_r * 0.45],
                outline=(210, 232, 255, int(110 * a)),
                width=1,
            )

    # 3. Gugusan Awan Cumulonimbus 3D (Bertumpuk dengan highlight atas & dasar gelap)
    puffs = [
        (-0.48, -0.12, 0.44, 0.34),
        (0.45, -0.10, 0.46, 0.35),
        (-0.22, -0.26, 0.50, 0.38),
        (0.24, -0.24, 0.48, 0.36),
        (0.0, -0.34, 0.55, 0.42),
        (0.0, -0.12, 0.62, 0.34),
    ]
    # Lapisan dasar awan gelap (rain-heavy base)
    for px_off, py_off, prx, pry in puffs:
        cx_p = sx + px_off * rx
        cy_p = sy + py_off * ry
        d.ellipse(
            [cx_p - prx * rx, cy_p - pry * ry, cx_p + prx * rx, cy_p + pry * ry],
            fill=(30, 41, 59, int(215 * a)),
        )
    # Lapisan puncak awan 3D terkena cahaya matahari (kiri-atas)
    for px_off, py_off, prx, pry in puffs:
        cx_p = sx + px_off * rx - rx * 0.04
        cy_p = sy + py_off * ry - ry * 0.07
        d.ellipse(
            [cx_p - prx * rx * 0.86, cy_p - pry * ry * 0.82, cx_p + prx * rx * 0.86, cy_p + pry * ry * 0.82],
            fill=(148, 163, 184, int(175 * a)),
        )

    # 4. Kilat Internal di dalam Awan & Sambaran Petir ke Permukaan Peta
    if it.get("lightning", True):
        cycle = 2.6
        local_t = (t - t0) % cycle
        if local_t < 0.26:
            flash_p = math.exp(-local_t * 15.0) * (1.0 if local_t < 0.08 else 0.6)
            bolt_idx = int((t - t0) // cycle)
            # Kilat menyala dari dalam inti awan Cumulonimbus
            glow_x = sx + math.sin(bolt_idx * 3.7) * rx * 0.25
            glow_y = sy - ry * 0.22
            d.ellipse(
                [glow_x - rx * 0.55, glow_y - ry * 0.35, glow_x + rx * 0.55, glow_y + ry * 0.35],
                fill=(224, 242, 254, int(190 * flash_p * a)),
            )
            # Sambaran petir dari dasar awan ke permukaan peta/laut
            bx = glow_x
            by = glow_y + ry * 0.05
            target_y = sy + ry * 0.32
            pts = [(bx, by)]
            steps = 8
            for seg in range(1, steps + 1):
                bx += math.sin(bolt_idx * 5.3 + seg * 2.7) * (rx * 0.06)
                by = glow_y + (target_y - glow_y) * (seg / steps)
                pts.append((bx, by))
                if seg in (3, 5):
                    br = [(bx, by), (bx + (22 if seg == 3 else -24), by + 18)]
                    d.line(br, fill=(240, 249, 255, int(230 * flash_p * a)), width=2)
            d.line(pts, fill=(255, 255, 255, int(255 * flash_p * a)), width=3)
            # Kilatan titik sambaran di permukaan laut
            d.ellipse([bx - 14, target_y - 6, bx + 14, target_y + 6], fill=(255, 255, 255, int(210 * flash_p * a)))

    img = img.filter(ImageFilter.GaussianBlur(radius=0.6))
    blit(ctx.canvas, Sprite(img, 0), 0.0, 0.0, 1.0, 1.0)


# ==============================================================================
# 3. ATMOSPHERE PARTICLES 3D (Depth-of-Field & Camera Parallax)
# ==============================================================================
@register_element(
    "atmosphereParticles",
    z_index=88,
    doc="Partikel atmosfer sinematik 3D dengan kedalaman paralaks (dust, embers, snow).",
    schema={
        "mode": "dust | embers | snow (default dust)",
        "count": "jumlah partikel (default 65)",
        "speed": "kecepatan gerak (default 1.0)",
        "color": "warna kustom opsional",
    },
)
def draw_atmosphere_particles(R, ctx, it):
    t = ctx.t
    cam = ctx.cam
    t0 = get_t(it, ctx.scene.get("start", 0.0))
    until = get_until(it, ctx.send)
    if t < t0 or t >= until:
        return

    a = env(t, t0, until, 0.35, 0.35) * float(it.get("opacity", 1.0))
    if a <= 0.01:
        return

    mode = str(it.get("mode", "dust")).lower().strip()
    count = max(10, min(220, int(it.get("count", 65))))
    spd = float(it.get("speed", 1.0))
    rng = np.random.default_rng(int(it.get("seed", 909)))

    xs = rng.uniform(0.0, R.W, count)
    ys = rng.uniform(0.0, R.H, count)
    depths = rng.uniform(0.25, 1.0, count)
    phases = rng.uniform(0.0, 6.28, count)

    if mode == "embers":
        default_col = (255, 130, 45)
        vy_base = -55.0 * spd
    elif mode == "snow":
        default_col = (240, 248, 255)
        vy_base = 65.0 * spd
    else:
        default_col = (255, 236, 195)
        vy_base = -14.0 * spd

    base_rgb = col(it.get("color"))[:3] if it.get("color") else default_col

    img = Image.new("RGBA", (R.W, R.H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img, "RGBA")
    for i in range(count):
        dep = depths[i]
        ph = phases[i]
        r = 1.2 + 4.2 * (dep ** 1.3)
        # Paralaks mengikuti pergeseran kamera
        cam_par_x = -cam.cx * cam.s * 0.25 * dep
        cam_par_y = cam.cy * cam.s * 0.25 * dep
        px = (xs[i] + cam_par_x + math.sin(t * 0.9 + ph) * 28.0 * dep + (18.0 * spd * t if mode == "embers" else 0.0)) % R.W
        py = (ys[i] + cam_par_y + vy_base * (0.4 + 0.6 * dep) * t) % R.H
        pulse = 0.55 + 0.45 * math.sin(t * 2.4 + ph)
        pa = int(clamp01(pulse * (0.35 + 0.65 * dep)) * 210 * a)
        d.ellipse([px - r, py - r, px + r, py + r], fill=base_rgb + (pa,))

    if mode in ("dust", "snow"):
        img = img.filter(ImageFilter.GaussianBlur(radius=0.8))

    blit(ctx.canvas, Sprite(img, 0), 0.0, 0.0, 1.0, 1.0)
