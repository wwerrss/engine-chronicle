# -*- coding: utf-8 -*-
"""
plugins/natgeo_cartography.py - Pilar #1: Peta Informatif Ala National Geographic
==================================================================================
Elemen terdaftar:
- natgeoTerrain : Relief hillshade + batimetri samudra berbasis elevasi & jarak pantai
- mapLabels     : Label laut/samudra, negara (LOD zoom), & kota utama anti-tabrakan
- choropleth    : Pewarnaan negara/wilayah berdasarkan nilai numerik & skala warna
- flowArrow     : Panah aliran melengkung proporsional (perdagangan, migrasi, militer)
- dotMap        : Peta titik / gelembung proporsional
- scaleBar      : Bilah skala geodesik dinamis (km & mil) sesuai lintang & zoom
- mapLegend     : Kotak legenda kartografis otomatis
- insetLocator  : Peta mini locator dengan kotak sorot viewport aktif
- riversLayer   : Lapisan sungai utama dunia (GeoJSON)
- adminBorders  : Lapisan batas provinsi / negara bagian (GeoJSON)
"""
from __future__ import annotations
import logging
import re

import json
import math
import os
import urllib.request
from typing import Any, Dict, List, Optional, Sequence, Tuple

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


# ==============================================================================
# DATA GLOBAL: LAUT, SAMUDRA, SELAT, & KOTA UTAMA DUNIA (UNTUK LOD LABELING)
# ==============================================================================

WATER_EN_MAP = {
    "SAMUDRA PASIFIK": "PACIFIC OCEAN",
    "SAMUDRA HINDIA": "INDIAN OCEAN",
    "SAMUDRA ATLANTIK": "ATLANTIC OCEAN",
    "SAMUDRA ARKTIK": "ARCTIC OCEAN",
    "LAUT MEDITERANIA": "MEDITERRANEAN SEA",
    "LAUT MERAH": "RED SEA",
    "TELUK PERSIA": "PERSIAN GULF",
    "LAUT ARAB": "ARABIAN SEA",
    "TELUK BENGGALA": "BAY OF BENGAL",
    "LAUT CINA SELATAN": "SOUTH CHINA SEA",
    "LAUT NATUNA UTARA": "NORTH NATUNA SEA",
    "LAUT JAWA": "JAVA SEA",
    "LAUT BANDA": "BANDA SEA",
    "LAUT SULAWESI": "CELEBES SEA",
    "LAUT TIMOR": "TIMOR SEA",
    "LAUT ARAFURA": "ARAFURA SEA",
    "LAUT JEPANG": "SEA OF JAPAN",
    "LAUT KARIBIA": "CARIBBEAN SEA",
    "TELUK MEKSIKO": "GULF OF MEXICO",
    "LAUT UTARA": "NORTH SEA",
    "LAUT HITAM": "BLACK SEA",
    "SELAT MALAKA": "STRAIT OF MALACCA",
    "SELAT SUNDA": "SUNDA STRAIT",
    "SELAT HORMUZ": "STRAIT OF HORMUZ",
    "SELAT TAIWAN": "TAIWAN STRAIT",
}

GLOBAL_WATER_LABELS: List[Tuple[str, float, float, float]] = [
    # (Nama, lon, lat, min_span_visible)
    ("SAMUDRA PASIFIK", -155.0, 5.0, 360.0),
    ("SAMUDRA HINDIA", 78.0, -18.0, 360.0),
    ("SAMUDRA ATLANTIK", -32.0, 15.0, 360.0),
    ("SAMUDRA ARKTIK", 0.0, 82.0, 360.0),
    ("LAUT MEDITERANIA", 18.0, 35.0, 95.0),
    ("LAUT MERAH", 38.5, 20.5, 75.0),
    ("TELUK PERSIA", 51.5, 26.8, 55.0),
    ("LAUT ARAB", 64.0, 16.0, 110.0),
    ("TELUK BENGGALA", 88.0, 14.5, 95.0),
    ("LAUT CINA SELATAN", 114.0, 12.0, 90.0),
    ("LAUT NATUNA UTARA", 108.2, 4.2, 42.0),
    ("LAUT JAWA", 110.5, -5.3, 45.0),
    ("LAUT BANDA", 127.5, -5.8, 45.0),
    ("LAUT SULAWESI", 121.8, 3.2, 45.0),
    ("LAUT TIMOR", 127.0, -11.5, 50.0),
    ("LAUT ARAFURA", 136.5, -9.2, 55.0),
    ("LAUT JEPANG", 135.0, 40.0, 75.0),
    ("LAUT KARIBIA", -75.0, 15.0, 90.0),
    ("TELUK MEKSIKO", -90.0, 25.0, 90.0),
    ("LAUT UTARA", 3.5, 56.5, 65.0),
    ("LAUT HITAM", 34.0, 43.2, 65.0),
    ("SELAT MALAKA", 100.8, 2.8, 28.0),
    ("SELAT SUNDA", 105.6, -6.0, 18.0),
    ("SELAT HORMUZ", 56.3, 26.5, 24.0),
    ("SELAT TAIWAN", 119.5, 24.2, 26.0),
]

GLOBAL_MAJOR_CITIES: List[Tuple[str, float, float, int]] = [
    # (Nama, lon, lat, tier: 1=megacity/global, 2=regional)
    ("TOKYO", 139.69, 35.68, 1),
    ("BEIJING", 116.40, 39.90, 1),
    ("SHANGHAI", 121.47, 31.23, 1),
    ("SEOUL", 126.97, 37.56, 1),
    ("TAIPEI", 121.56, 25.03, 2),
    ("JAKARTA", 106.84, -6.21, 1),
    ("SINGAPURA", 103.82, 1.35, 1),
    ("KUALA LUMPUR", 101.69, 3.14, 2),
    ("BANGKOK", 100.50, 13.75, 1),
    ("MANILA", 120.98, 14.60, 1),
    ("SURABAYA", 112.75, -7.25, 2),
    ("MEDAN", 98.67, 3.59, 2),
    ("MAKASSAR", 119.43, -5.14, 2),
    ("SYDNEY", 151.21, -33.87, 1),
    ("NEW DELHI", 77.21, 28.61, 1),
    ("MUMBAI", 72.87, 19.07, 1),
    ("DUBAI", 55.27, 25.20, 1),
    ("RIYADH", 46.67, 24.71, 2),
    ("TEHRAN", 51.39, 35.69, 1),
    ("ISTANBUL", 28.97, 41.01, 1),
    ("MOSKOW", 37.62, 55.75, 1),
    ("KYIV", 30.52, 50.45, 2),
    ("BERLIN", 13.40, 52.52, 1),
    ("PARIS", 2.35, 48.85, 1),
    ("LONDON", -0.12, 51.50, 1),
    ("KAIRO", 31.23, 30.04, 1),
    ("NEW YORK", -74.00, 40.71, 1),
    ("WASHINGTON D.C.", -77.03, 38.90, 2),
    ("SAO PAULO", -46.63, -23.55, 1),
]

COLOR_RAMPS: Dict[str, List[Tuple[int, int, int]]] = {
    "natgeo_gold": [(254, 243, 199), (253, 224, 71), (245, 158, 11), (217, 119, 6), (146, 64, 14)],
    "amber_red": [(254, 240, 138), (251, 146, 60), (239, 68, 68), (185, 28, 28), (127, 29, 29)],
    "ocean_teal": [(204, 251, 241), (94, 234, 212), (20, 184, 166), (15, 118, 110), (17, 94, 89)],
    "viridis": [(68, 1, 84), (59, 82, 139), (33, 145, 140), (94, 201, 98), (253, 231, 37)],
    "crimson": [(254, 226, 226), (252, 165, 165), (239, 68, 68), (185, 28, 28), (127, 29, 29)],
}

_EARTH_TEX_ARR: Optional[np.ndarray] = None
_TERRAIN_CACHE: Dict[Tuple[Any, ...], Image.Image] = {}
_COUNTRY_CENTROID_CACHE: Dict[int, List[Tuple[str, float, float, float]]] = {}
_EXTRA_VECTOR_CACHE: Dict[str, List[List[Tuple[float, float]]]] = {}


def _merc(lat: float) -> float:
    lat_c = max(-85.0, min(85.0, float(lat)))
    return math.degrees(math.log(math.tan(math.pi / 4.0 + math.radians(lat_c) / 2.0)))


def _unmerc(y: float) -> float:
    return math.degrees(math.atan(math.sinh(math.radians(float(y)))))



def _detect_scene_lang(ctx, it) -> str:
    explicit = str(it.get("lang") or (getattr(ctx, "scene", None) or {}).get("lang") or "").strip().lower()
    if explicit.startswith("en"):
        return "en"
    if explicit.startswith("id"):
        return "id"
    caps = (getattr(ctx, "scene", None) or {}).get("caption") or []
    sample = " ".join(str(c.get("text", "")) for c in caps if isinstance(c, dict)).lower()
    words = set(re.findall(r"[a-z]+", sample))
    en_hits = len(words & {"the", "and", "of", "in", "to", "is", "was", "for", "with", "that", "from"})
    id_hits = len(words & {"yang", "dan", "di", "dari", "untuk", "dengan", "ini", "itu", "pada", "adalah"})
    return "en" if en_hits > id_hits else "id"

def _hex_rgb(h: str, default: Tuple[int, int, int] = (245, 158, 11)) -> Tuple[int, int, int]:
    s = str(h or "").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) != 6:
        return default
    return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))


def _sample_ramp(ramp_name: str, t: float) -> Tuple[int, int, int]:
    stops = COLOR_RAMPS.get(ramp_name, COLOR_RAMPS["amber_red"])
    u = max(0.0, min(1.0, float(t))) * (len(stops) - 1)
    i0 = int(math.floor(u))
    i1 = min(len(stops) - 1, i0 + 1)
    f = u - i0
    c0, c1 = stops[i0], stops[i1]
    return (
        int(round(c0[0] + (c1[0] - c0[0]) * f)),
        int(round(c0[1] + (c1[1] - c0[1]) * f)),
        int(round(c0[2] + (c1[2] - c0[2]) * f)),
    )


def _get_earth_tex() -> Optional[np.ndarray]:
    global _EARTH_TEX_ARR
    if _EARTH_TEX_ARR is not None:
        return _EARTH_TEX_ARR
    for cand in ("assets/earth/earth_color.jpg", "earth_color.jpg"):
        if os.path.isfile(cand):
            im = Image.open(cand).convert("RGB")
            _EARTH_TEX_ARR = np.asarray(im, dtype=np.float32) / 255.0
            return _EARTH_TEX_ARR
    return None


# ==============================================================================
# 1. NATGEO RELIEF / HILLSHADE & BATHYMETRY (natgeoTerrain)
# ==============================================================================
@register_element(
    "natgeoTerrain",
    z_index=4,
    sfx=None,
    doc="Lapisan relief/hillshade topografi dan batimetri laut ala National Geographic.",
    schema={
        "style": "natgeo_classic | natgeo_dark | bathymetry_only",
        "relief": "kekuatan hillshade 0.0..2.0 (default 1.0)",
        "bathymetry": "kekuatan kedalaman laut 0.0..1.5 (default 0.85)",
        "opacity": "opasitas lapisan 0.0..1.0 (default 0.72)",
    },
)
def draw_natgeo_terrain(R, ctx, it):
    t = ctx.t
    t0 = float(it.get("t", (getattr(ctx, "scene", None) or {}).get("start", 0.0)))
    until = float(it.get("until", ctx.send))
    if t < t0 or t >= until:
        return

    fade = min(1.0, (t - t0) / 0.35) * min(1.0, (until - t) / 0.35)
    opacity = float(it.get("opacity", 0.72)) * fade
    if opacity <= 0.01:
        return

    style = str(it.get("style", "natgeo_classic")).lower()
    relief_k = float(it.get("relief", 1.0))
    bathy_k = float(it.get("bathymetry", 0.85))
    cam = ctx.cam

    ckey = (cam.key(), R.W, R.H, style, round(relief_k, 2), round(bathy_k, 2))
    cached = _TERRAIN_CACHE.get(ckey)
    if cached is None:
        tex = _get_earth_tex()
        gw, gh = max(160, R.W // 2), max(90, R.H // 2)

        xs = (np.arange(gw, dtype=np.float64) + 0.5) * (R.W / gw)
        ys = (np.arange(gh, dtype=np.float64) + 0.5) * (R.H / gh)
        wx = cam.cx + (xs - R.W * 0.5) / cam.s
        wy = cam.cy + (R.H * 0.5 - ys) / cam.s

        lons = ((wx + 180.0) % 360.0) - 180.0
        lats = np.degrees(np.arctan(np.sinh(np.radians(wy))))
        lats = np.clip(lats, -89.9, 89.9)

        if tex is not None:
            th, tw, _ = tex.shape
            u = np.clip(((lons + 180.0) / 360.0) * (tw - 1), 0, tw - 1).astype(np.int32)
            v = np.clip(((90.0 - lats) / 180.0) * (th - 1), 0, th - 1).astype(np.int32)
            sampled = tex[v[:, None], u[None, :]]  # (gh, gw, 3)
        else:
            sampled = np.full((gh, gw, 3), 0.25, dtype=np.float32)

        # Masker daratan dari poligon World agar laut vs daratan tajam pada zoom dekat
        land_mask_im = Image.new("L", (gw, gh), 0)
        dr_m = ImageDraw.Draw(land_mask_im)
        scale_x, scale_y = gw / float(R.W), gh / float(R.H)
        world = getattr(R, "world", None)
        if world is not None:
            for pi in range(world.n_base):
                bb = world.bb[pi]
                off = 360.0 * round((cam.cx - 0.5 * (bb[0] + bb[2])) / 360.0)
                if bb[2] + off < cam.cx - cam.hw or bb[0] + off > cam.cx + cam.hw:
                    continue
                if bb[3] < cam.cy - cam.hh or bb[1] > cam.cy + cam.hh:
                    continue
                pts = cam.arr(world.ext[pi], off)
                pts[:, 0] *= scale_x
                pts[:, 1] *= scale_y
                if len(pts) >= 3:
                    dr_m.polygon([tuple(p) for p in pts], fill=255)
        is_land = (np.asarray(land_mask_im, dtype=np.float32) / 255.0) > 0.5

        # Hitung jarak pantai untuk efek batimetri (landas kontinen dangkal -> palung laut dalam)
        coastal_blur = np.asarray(land_mask_im.filter(ImageFilter.GaussianBlur(radius=max(3.0, 14.0 * (gw / 640.0)))), dtype=np.float32) / 255.0

        # Directional Hillshade (cahaya dari Barat Laut 315 derajat khas National Geographic)
        lum = 0.299 * sampled[..., 0] + 0.587 * sampled[..., 1] + 0.114 * sampled[..., 2]
        dy, dx = np.gradient(lum)
        shade = np.clip(0.55 + (-dx - dy) * 6.5 * relief_k, 0.15, 1.35)

        out_rgb = np.zeros((gh, gw, 3), dtype=np.float32)
        if style == "natgeo_dark":
            # Daratan slate bertekstur relief + batimetri biru tua-cyan di dekat pantai
            land_col = np.stack([
                (0.11 + 0.18 * sampled[..., 0]) * shade,
                (0.14 + 0.20 * sampled[..., 1]) * shade,
                (0.18 + 0.22 * sampled[..., 2]) * shade,
            ], axis=-1)
            shelf = np.clip(coastal_blur * 1.45 * bathy_k, 0.0, 1.0)
            ocean_col = np.stack([
                0.035 + 0.065 * shelf + 0.04 * sampled[..., 0],
                0.075 + 0.145 * shelf + 0.06 * sampled[..., 1],
                0.135 + 0.215 * shelf + 0.09 * sampled[..., 2],
            ], axis=-1)
        else:
            # Gaya NatGeo Classic: relief hangat zaitun/ochre + batimetri biru pirus-safir
            land_col = np.stack([
                (0.58 + 0.34 * sampled[..., 0]) * shade,
                (0.56 + 0.32 * sampled[..., 1]) * shade,
                (0.46 + 0.26 * sampled[..., 2]) * shade,
            ], axis=-1)
            shelf = np.clip(coastal_blur * 1.55 * bathy_k, 0.0, 1.0)
            ocean_col = np.stack([
                0.16 + 0.28 * shelf + 0.10 * sampled[..., 0],
                0.38 + 0.32 * shelf + 0.12 * sampled[..., 1],
                0.56 + 0.26 * shelf + 0.14 * sampled[..., 2],
            ], axis=-1)

        out_rgb = np.where(is_land[..., None], land_col, ocean_col)
        out_u8 = np.clip(out_rgb * 255.0, 0, 255).astype(np.uint8)
        cached = Image.fromarray(out_u8).resize((R.W, R.H), Image.BILINEAR)
        if len(_TERRAIN_CACHE) > 24:
            _TERRAIN_CACHE.clear()
        _TERRAIN_CACHE[ckey] = cached

    if opacity >= 0.99:
        ctx.canvas.paste(cached, (0, 0))
    else:
        blended = Image.blend(ctx.canvas.convert("RGB"), cached, opacity)
        ctx.canvas.paste(blended, (0, 0))


# ==============================================================================
# 2. PELABELAN OTOMATIS LAUT, NEGARA, & KOTA (LOD + COLLISION AVOIDANCE)
# ==============================================================================
def _get_world_country_centroids(world) -> List[Tuple[str, float, float, float]]:
    wid = id(world)
    if wid in _COUNTRY_CENTROID_CACHE:
        return _COUNTRY_CENTROID_CACHE[wid]

    # Ambil nama kanonik dari world.index
    fi_name: Dict[int, str] = {}
    for norm_nm, fis in world.index.items():
        disp = norm_nm.upper()
        for fi in fis:
            if fi not in fi_name or (3 <= len(disp) < len(fi_name[fi])):
                fi_name[fi] = disp

    res = []
    for fi, pis in world.feat_polys.items():
        if fi >= world.n_base or fi not in fi_name:
            continue
        best_area = 0.0
        best_cx, best_cy = 0.0, 0.0
        for pi in pis:
            bb = world.bb[pi]
            area = float((bb[2] - bb[0]) * (bb[3] - bb[1]))
            if area > best_area:
                best_area = area
                ext = world.ext[pi]
                best_cx = float(np.mean(ext[:, 0]))
                best_cy = float(np.mean(ext[:, 1]))
        if best_area > 0.2:
            res.append((fi_name[fi], best_cx, best_cy, best_area))
    res.sort(key=lambda x: x[3], reverse=True)
    _COUNTRY_CENTROID_CACHE[wid] = res
    return res


@register_element(
    "mapLabels",
    z_index=18,
    sfx=None,
    doc="Pelabelan otomatis laut/samudra, negara (LOD zoom), dan kota utama anti-tabrakan.",
    schema={
        "oceans": "true/false tampilkan nama samudra, laut, & selat (default true)",
        "countries": "true/false tampilkan nama negara otomatis sesuai zoom (default true)",
        "cities": "true/false tampilkan kota-kota besar (default true)",
        "theme": "dark | light (default dark)",
    },
)
def draw_map_labels(R, ctx, it):
    t = ctx.t
    t0 = float(it.get("t", (getattr(ctx, "scene", None) or {}).get("start", 0.0)))
    until = float(it.get("until", ctx.send))
    if t < t0 or t >= until:
        return

    alpha = min(1.0, (t - t0) / 0.4) * min(1.0, (until - t) / 0.35)
    if alpha <= 0.02:
        return

    cam = ctx.cam
    k = R.k
    theme = str(it.get("theme", "dark")).lower()
    is_light = theme in ("light", "natgeo", "paper")

    layer = Image.new("RGBA", (R.W, R.H), (0, 0, 0, 0))
    dr = ImageDraw.Draw(layer, "RGBA")

    ocean_col = (28, 78, 128, int(195 * alpha)) if is_light else (110, 178, 235, int(175 * alpha))
    country_col = (40, 44, 52, int(225 * alpha)) if is_light else (225, 232, 240, int(210 * alpha))
    country_halo = (255, 255, 255, int(160 * alpha)) if is_light else (10, 15, 25, int(190 * alpha))
    city_col = (25, 28, 35, int(235 * alpha)) if is_light else (248, 250, 252, int(225 * alpha))

    font_ocean = _safe_font(R, "serif_italic", max(12, int(15 * k)))
    font_country = _safe_font(R, "sans_bold", max(11, int(14 * k)))
    font_city = _safe_font(R, "sans", max(10, int(12 * k)))

    def try_place(text: str, sx: float, sy: float, font, fill_c, halo_c=None, spaced: bool = False):
        if sx < 30 * k or sx > R.W - 30 * k or sy < 24 * k or sy > R.H - 24 * k:
            return False
        disp = " ".join(list(text)) if spaced else text
        tw = dr.textlength(disp, font=font)
        th = font.size + 4
        bx0, by0 = sx - tw * 0.5, sy - th * 0.5
        bx1, by1 = bx0 + tw, by0 + th
        if bx0 < 12 * k or bx1 > R.W - 12 * k or by0 < 12 * k or by1 > R.H - 12 * k:
            return False
        if hasattr(R, "box_overlaps") and R.box_overlaps((bx0, by0, bx1, by1), pad=8.0 * k):
            return False
        if hasattr(R, "reserve_layout_box"):
            R.reserve_layout_box((bx0, by0, bx1, by1))
        if halo_c is not None:
            for ox, oy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                dr.text((bx0 + ox, by0 + oy), disp, font=font, fill=halo_c)
        dr.text((bx0, by0), disp, font=font, fill=fill_c)
        return True

    # A. Label Laut & Samudra
    is_en_lbl = (_detect_scene_lang(ctx, it) == "en")
    if it.get("oceans", True):
        for name, lon, lat, max_sp in GLOBAL_WATER_LABELS:
            name = WATER_EN_MAP.get(name, name) if is_en_lbl else name
            if cam.span <= max_sp:
                sx, sy = cam.xy(lon, lat)
                try_place(name, sx, sy, font_ocean, ocean_col, spaced=True)

    # B. Label Negara (LOD otomatis berdasarkan luas area vs cam.span)
    if it.get("countries", True) and getattr(R, "world", None) is not None:
        min_area = (cam.span ** 2) * 0.0022
        for cname, wx, wy, area in _get_world_country_centroids(R.world):
            if area < min_area:
                break
            sx, sy = cam.wxy(cam.wrap(wx), wy)
            try_place(cname, sx, sy, font_country, country_col, halo_c=country_halo)

    # C. Label Kota Utama (muncul saat zoom regional/lokal)
    if it.get("cities", True) and cam.span <= 85.0:
        max_tier = 2 if cam.span <= 38.0 else 1
        for city_nm, lon, lat, tier in GLOBAL_MAJOR_CITIES:
            if tier > max_tier:
                continue
            sx, sy = cam.xy(lon, lat)
            if 25 * k <= sx <= R.W - 25 * k and 25 * k <= sy <= R.H - 25 * k:
                # Titik kecil kota + label geser kanan atas
                r_dot = max(2, int(2.6 * k))
                dr.ellipse([sx - r_dot, sy - r_dot, sx + r_dot, sy + r_dot], fill=city_col)
                tw = dr.textlength(city_nm, font=font_city)
                try_place(city_nm, sx + tw * 0.5 + 7 * k, sy - 6 * k, font_city, city_col, halo_c=country_halo)

    _composite_layer(ctx.canvas, layer)


# ==============================================================================
# 3. CHOROPLETH MAP (PEWARNAAN TEMATIK BERDASARKAN DATA NUMERIK)
# ==============================================================================
@register_element(
    "choropleth",
    z_index=8,
    sfx="pop",
    doc="Mewarnai negara atau wilayah berdasarkan nilai data numerik menggunakan skala warna.",
    schema={
        "values": "dict {'Indonesia': 85, 'Malaysia': 62, ...}",
        "ramp": "natgeo_gold | amber_red | ocean_teal | viridis | crimson",
        "min": "nilai minimum skala (opsional)",
        "max": "nilai maksimum skala (opsional)",
        "alpha": "transparansi warna isi 0.0..1.0 (default 0.78)",
        "outline": "warna garis batas hex (default '#FFFFFF')",
    },
)
def draw_choropleth(R, ctx, it):
    values = it.get("values") or {}
    if not isinstance(values, dict) or not values or getattr(R, "world", None) is None:
        return

    t = ctx.t
    t0 = float(it.get("t", (getattr(ctx, "scene", None) or {}).get("start", 0.0)))
    until = float(it.get("until", ctx.send))
    if t < t0 or t >= until:
        return

    alpha = min(1.0, (t - t0) / 0.45) * min(1.0, (until - t) / 0.35)
    if alpha <= 0.01:
        return

    nums = [float(v) for v in values.values() if isinstance(v, (int, float))]
    if not nums:
        return
    vmin = float(it.get("min", min(nums)))
    vmax = float(it.get("max", max(nums)))
    if vmax <= vmin:
        vmax = vmin + 1.0

    ramp_name = str(it.get("ramp", "amber_red"))
    fill_a = int(255 * float(it.get("alpha", 0.78)) * alpha)
    out_rgb = _hex_rgb(it.get("outline", "#E2E8F0"), (226, 232, 240))
    out_a = int(190 * alpha)

    layer = Image.new("RGBA", (R.W, R.H), (0, 0, 0, 0))
    dr = ImageDraw.Draw(layer, "RGBA")
    world = R.world
    cam = ctx.cam

    for name, raw_val in values.items():
        if not isinstance(raw_val, (int, float)):
            continue
        norm_v = (float(raw_val) - vmin) / (vmax - vmin)
        rgb = _sample_ramp(ramp_name, norm_v)
        fis = world.lookup(str(name), it.get("layer"))
        for fi in fis:
            for pi in world.feat_polys[fi]:
                bb = world.bb[pi]
                off = 360.0 * round((cam.cx - 0.5 * (bb[0] + bb[2])) / 360.0)
                pts = cam.arr(world.ext[pi], off)
                if len(pts) >= 3:
                    poly_xy = [tuple(p) for p in pts]
                    dr.polygon(poly_xy, fill=rgb + (fill_a,), outline=out_rgb + (out_a,))

    _composite_layer(ctx.canvas, layer)


# ==============================================================================
# 4. PANAH ALIRAN PROPORSIONAL (flowArrow) & PETA TITIK (dotMap)
# ==============================================================================
@register_element(
    "flowArrow",
    z_index=21,
    sfx="whoosh",
    doc="Panah aliran melengkung proporsional ala NatGeo/Vox untuk jalur perdagangan, migrasi, atau logistik.",
    schema={
        "from": "[lon, lat]",
        "to": "[lon, lat]",
        "curve": "kelengkungan busur -0.5..0.5 (default 0.22)",
        "width": "ketebalan panah dalam px (default 14)",
        "color": "warna hex (default '#F59E0B')",
        "label": "teks nilai/keterangan di tengah panah (opsional)",
    },
)
def draw_flow_arrow(R, ctx, it):
    if "from" not in it or "to" not in it:
        return
    t = ctx.t
    t0 = float(it.get("t", (getattr(ctx, "scene", None) or {}).get("start", 0.0)))
    until = float(it.get("until", ctx.send))
    if t < t0 or t >= until:
        return

    dur = max(0.2, float(it.get("dur", 1.4)))
    prog = min(1.0, max(0.0, (t - t0) / dur))
    # Ease-out cubic
    prog = 1.0 - (1.0 - prog) ** 3
    fade_out = min(1.0, (until - t) / 0.35)
    if prog <= 0.01 or fade_out <= 0.01:
        return

    cam = ctx.cam
    k = R.k
    f, to = it["from"], it["to"]
    lon1, lon2 = float(f[0]), float(to[0])
    while lon2 - lon1 > 180.0:
        lon2 -= 360.0
    while lon2 - lon1 < -180.0:
        lon2 += 360.0
    shift = 360.0 * round((cam.cx - 0.5 * (lon1 + lon2)) / 360.0)

    p0 = np.array(cam.wxy(lon1 + shift, _merc(float(f[1]))), dtype=np.float64)
    p2 = np.array(cam.wxy(lon2 + shift, _merc(float(to[1]))), dtype=np.float64)
    d = p2 - p0
    dist = float(np.hypot(*d))
    if dist < 8.0:
        return

    nrm = np.array([-d[1], d[0]]) / dist
    p1 = 0.5 * (p0 + p2) + nrm * float(it.get("curve", 0.22)) * dist

    n_pts = max(24, int(dist / 6.0))
    ts = np.linspace(0.0, prog, n_pts)[:, None]
    curve_pts = ((1.0 - ts) ** 2) * p0 + 2.0 * (1.0 - ts) * ts * p1 + (ts ** 2) * p2

    rgb = _hex_rgb(it.get("color", "#F59E0B"), (245, 158, 11))
    max_w = float(it.get("width", 14.0)) * k
    layer = Image.new("RGBA", (R.W, R.H), (0, 0, 0, 0))
    dr = ImageDraw.Draw(layer, "RGBA")

    # Gambar badan panah meruncing dari pangkal ke ujung
    for i in range(len(curve_pts) - 1):
        frac = i / max(1, len(curve_pts) - 1)
        seg_w = max(2, int(round(max_w * (0.38 + 0.62 * frac))))
        a_seg = int((145 + 95 * frac) * fade_out)
        dr.line([tuple(curve_pts[i]), tuple(curve_pts[i + 1])], fill=rgb + (a_seg,), width=seg_w)

    # Kepala panah segitiga pada ujung kurva
    if len(curve_pts) >= 2:
        tip = curve_pts[-1]
        prev = curve_pts[-2]
        v = tip - prev
        vl = float(np.hypot(*v)) or 1.0
        uv = v / vl
        perp = np.array([-uv[1], uv[0]])
        head_len = max_w * 1.45
        head_w = max_w * 1.15
        tri = [
            tuple(tip + uv * (head_len * 0.35)),
            tuple(tip - uv * (head_len * 0.65) + perp * head_w),
            tuple(tip - uv * (head_len * 0.65) - perp * head_w),
        ]
        dr.polygon(tri, fill=rgb + (int(245 * fade_out),))

    # Label opsional di tengah busur
    lbl = it.get("label")
    if lbl and prog > 0.55:
        mid = curve_pts[len(curve_pts) // 2]
        font_l = _safe_font(R, "mono_bold", max(11, int(13 * k)))
        tw = dr.textlength(str(lbl), font=font_l)
        bx, by = mid[0] - tw * 0.5 - 8 * k, mid[1] - 14 * k
        dr.rounded_rectangle([bx, by, bx + tw + 16 * k, by + 24 * k], radius=int(6 * k), fill=(12, 18, 28, int(215 * fade_out)), outline=rgb + (int(210 * fade_out),), width=1)
        dr.text((bx + 8 * k, by + 4 * k), str(lbl), font=font_l, fill=(255, 255, 255, int(245 * fade_out)))

    _composite_layer(ctx.canvas, layer)


@register_element(
    "dotMap",
    z_index=19,
    sfx="pop",
    doc="Peta titik / gelembung proporsional untuk persebaran populasi, pangkalan, atau sumber daya.",
    schema={
        "points": "[{lon, lat, value, label, color}, ...]",
        "maxRadius": "radius maksimum dalam px (default 28)",
        "color": "warna default hex (default '#38BDF8')",
    },
)
def draw_dot_map(R, ctx, it):
    pts = it.get("points") or []
    if not pts:
        return
    t = ctx.t
    t0 = float(it.get("t", (getattr(ctx, "scene", None) or {}).get("start", 0.0)))
    until = float(it.get("until", ctx.send))
    if t < t0 or t >= until:
        return

    grow = min(1.0, (t - t0) / 0.5)
    fade_out = min(1.0, (until - t) / 0.35)
    alpha = grow * fade_out
    if alpha <= 0.01:
        return

    vals = [float(p.get("value", 1.0)) for p in pts if isinstance(p, dict)]
    vmax = max(vals) if vals else 1.0
    if vmax <= 0:
        vmax = 1.0
    max_r = float(it.get("maxRadius", 28.0)) * R.k
    def_col = _hex_rgb(it.get("color", "#38BDF8"), (56, 189, 248))

    layer = Image.new("RGBA", (R.W, R.H), (0, 0, 0, 0))
    dr = ImageDraw.Draw(layer, "RGBA")
    font_d = _safe_font(R, "sans_bold", max(10, int(12 * R.k)))

    for p in pts:
        if not isinstance(p, dict):
            continue
        sx, sy = ctx.cam.xy(float(p.get("lon", 0.0)), float(p.get("lat", 0.0)))
        val = max(0.05, float(p.get("value", 1.0)))
        rad = max(4.0 * R.k, max_r * math.sqrt(val / vmax) * grow)
        rgb = _hex_rgb(p.get("color"), def_col)

        dr.ellipse([sx - rad * 1.35, sy - rad * 1.35, sx + rad * 1.35, sy + rad * 1.35], fill=rgb + (int(45 * alpha),))
        dr.ellipse([sx - rad, sy - rad, sx + rad, sy + rad], fill=rgb + (int(165 * alpha),), outline=(255, 255, 255, int(220 * alpha)), width=max(1, int(1.5 * R.k)))
        if p.get("label"):
            lbl = str(p["label"])
            dr.text((sx + rad + 5 * R.k, sy - 7 * R.k), lbl, font=font_d, fill=(245, 248, 252, int(235 * alpha)))

    _composite_layer(ctx.canvas, layer)


# ==============================================================================
# 5. SKALA DINAMIS (scaleBar), LEGENDA (mapLegend), & INSET LOCATOR (insetLocator)
# ==============================================================================
@register_element(
    "scaleBar",
    z_index=26,
    sfx=None,
    doc="Bilah skala geodesik dinamis (km & mil) sesuai lintang dan zoom kamera aktif.",
    schema={"pos": "[x_frac, y_frac] (default [0.04, 0.91])", "theme": "dark | light"},
)
def draw_scale_bar(R, ctx, it):
    t = ctx.t
    t0 = float(it.get("t", (getattr(ctx, "scene", None) or {}).get("start", 0.0)))
    until = float(it.get("until", ctx.send))
    if t < t0 or t >= until:
        return
    alpha = min(1.0, (t - t0) / 0.3) * min(1.0, (until - t) / 0.3)
    if alpha <= 0.01:
        return

    k = R.k
    lat_c = _unmerc(ctx.cam.cy)
    km_px = max(1e-4, ctx.cam.km_per_px(lat_c))
    target_px = 165.0 * k
    raw_km = km_px * target_px

    nice_steps = [1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 2500, 5000]
    nice_km = min(nice_steps, key=lambda s: abs(s - raw_km))
    bar_px = nice_km / km_px
    nice_mi = round(nice_km * 0.621371)

    pos = it.get("pos") or [0.04, 0.91]
    bx = float(pos[0]) * R.W
    by = float(pos[1]) * R.H

    # Geser sedikit jika bertabrakan dengan subtitle
    if hasattr(R, "box_overlaps") and R.box_overlaps((bx, by - 22 * k, bx + bar_px + 70 * k, by + 22 * k), pad=4 * k):
        by = R.H * 0.80

    layer = Image.new("RGBA", (R.W, R.H), (0, 0, 0, 0))
    dr = ImageDraw.Draw(layer, "RGBA")
    font_s = _safe_font(R, "mono_bold", max(10, int(11 * k)))

    is_light = str(it.get("theme", "dark")).lower() in ("light", "natgeo")
    fg = (25, 30, 38, int(235 * alpha)) if is_light else (241, 245, 249, int(235 * alpha))
    bg = (255, 255, 255, int(185 * alpha)) if is_light else (10, 15, 24, int(185 * alpha))

    pad = 8 * k
    dr.rounded_rectangle([bx - pad, by - 18 * k, bx + bar_px + 64 * k, by + 18 * k], radius=int(5 * k), fill=bg)
    # Segmen skala hitam-putih bergantian khas peta NatGeo
    half_px = bar_px * 0.5
    bh = max(4, int(5 * k))
    dr.rectangle([bx, by - bh // 2, bx + half_px, by + bh // 2], fill=fg)
    dr.rectangle([bx + half_px, by - bh // 2, bx + bar_px, by + bh // 2], outline=fg, width=1)
    dr.text((bx + bar_px + 8 * k, by - 11 * k), f"{nice_km:,} km".replace(",", "."), font=font_s, fill=fg)
    mi_unit = "mi" if _detect_scene_lang(ctx, it) == "en" else "mil"
    dr.text((bx + bar_px + 8 * k, by + 1 * k), f"{nice_mi:,} {mi_unit}".replace(",", "."), font=font_s, fill=(148, 163, 184, int(220 * alpha)))

    _composite_layer(ctx.canvas, layer)


@register_element(
    "mapLegend",
    z_index=26,
    sfx=None,
    doc="Kotak legenda kartografis otomatis dengan indikator warna/garis.",
    schema={
        "title": "judul legenda (default 'LEGENDA')",
        "items": "[{color, label, shape:'box|line|dashed|circle'}, ...]",
        "pos": "[x_frac, y_frac] (default [0.04, 0.72])",
    },
)
def draw_map_legend(R, ctx, it):
    items = it.get("items") or []
    if not items:
        return
    t = ctx.t
    t0 = float(it.get("t", (getattr(ctx, "scene", None) or {}).get("start", 0.0)))
    until = float(it.get("until", ctx.send))
    if t < t0 or t >= until:
        return
    alpha = min(1.0, (t - t0) / 0.35) * min(1.0, (until - t) / 0.35)
    if alpha <= 0.01:
        return

    k = R.k
    def_leg = "LEGEND" if _detect_scene_lang(ctx, it) == "en" else "LEGENDA"
    title = str(it.get("title", def_leg)).upper()
    layer = Image.new("RGBA", (R.W, R.H), (0, 0, 0, 0))
    dr = ImageDraw.Draw(layer, "RGBA")
    f_hd = _safe_font(R, "mono_bold", max(10, int(12 * k)))
    f_it = _safe_font(R, "sans", max(11, int(13 * k)))

    max_tw = dr.textlength(title, font=f_hd)
    for row in items:
        if isinstance(row, dict):
            max_tw = max(max_tw, dr.textlength(str(row.get("label", "")), font=f_it) + 28 * k)

    pad = 12 * k
    row_h = 21 * k
    bw = max_tw + pad * 2
    bh = pad * 2 + 20 * k + len(items) * row_h

    pos = it.get("pos") or [0.04, 0.72]
    bx = float(pos[0]) * R.W
    by = float(pos[1]) * R.H
    if hasattr(R, "box_overlaps") and R.box_overlaps((bx, by, bx + bw, by + bh), pad=4 * k):
        by = max(R.H * 0.24, by - bh - 24 * k)
    if hasattr(R, "reserve_layout_box"):
        R.reserve_layout_box((bx, by, bx + bw, by + bh))

    dr.rounded_rectangle([bx, by, bx + bw, by + bh], radius=int(8 * k), fill=(12, 18, 28, int(210 * alpha)), outline=(148, 163, 184, int(120 * alpha)), width=1)
    dr.text((bx + pad, by + pad), title, font=f_hd, fill=(251, 191, 36, int(240 * alpha)))

    cy = by + pad + 21 * k
    for row in items:
        if not isinstance(row, dict):
            continue
        rgb = _hex_rgb(row.get("color", "#38BDF8"))
        shp = str(row.get("shape", "box")).lower()
        sx0, sy0 = bx + pad, cy + 3 * k
        if shp == "circle":
            dr.ellipse([sx0 + 2 * k, sy0, sx0 + 14 * k, sy0 + 12 * k], fill=rgb + (int(235 * alpha),))
        elif shp in ("line", "dashed"):
            dr.line([(sx0, sy0 + 6 * k), (sx0 + 16 * k, sy0 + 6 * k)], fill=rgb + (int(240 * alpha),), width=max(2, int(3 * k)))
        else:
            dr.rounded_rectangle([sx0, sy0, sx0 + 16 * k, sy0 + 12 * k], radius=2, fill=rgb + (int(220 * alpha),))
        dr.text((bx + pad + 24 * k, cy), str(row.get("label", "")), font=f_it, fill=(235, 241, 248, int(235 * alpha)))
        cy += row_h

    _composite_layer(ctx.canvas, layer)


@register_element(
    "insetLocator",
    z_index=25,
    sfx=None,
    doc="Peta mini locator di sudut layar yang menampilkan konteks regional & kotak sorot kamera aktif.",
    schema={
        "span": "bentang derajat peta mini (default 140)",
        "pos": "[x_frac, y_frac] (default [0.80, 0.72])",
        "size": "[w_frac, h_frac] (default [0.16, 0.20])",
    },
)
def draw_inset_locator(R, ctx, it):
    world = getattr(R, "world", None)
    if world is None:
        return
    t = ctx.t
    t0 = float(it.get("t", (getattr(ctx, "scene", None) or {}).get("start", 0.0)))
    until = float(it.get("until", ctx.send))
    if t < t0 or t >= until:
        return
    alpha = min(1.0, (t - t0) / 0.35) * min(1.0, (until - t) / 0.35)
    if alpha <= 0.01:
        return

    k = R.k
    sz = it.get("size") or [0.16, 0.20]
    iw, ih = max(120, int(float(sz[0]) * R.W)), max(80, int(float(sz[1]) * R.H))
    pos = it.get("pos") or [0.80, 0.72]
    bx, by = float(pos[0]) * R.W, float(pos[1]) * R.H
    if hasattr(R, "box_overlaps") and R.box_overlaps((bx, by, bx + iw, by + ih), pad=4 * k):
        by = max(24 * k, R.H * 0.24)
    if hasattr(R, "reserve_layout_box"):
        R.reserve_layout_box((bx, by, bx + iw, by + ih))

    mini = Image.new("RGBA", (iw, ih), (10, 18, 30, int(225 * alpha)))
    dr = ImageDraw.Draw(mini, "RGBA")

    cam = ctx.cam
    mini_span = float(it.get("span", max(110.0, cam.span * 3.8)))
    mini_s = iw / mini_span
    mini_hw = mini_span * 0.5
    mini_hh = mini_hw * (ih / float(iw))

    for pi in range(world.n_base):
        bb = world.bb[pi]
        off = 360.0 * round((cam.cx - 0.5 * (bb[0] + bb[2])) / 360.0)
        if bb[2] + off < cam.cx - mini_hw or bb[0] + off > cam.cx + mini_hw:
            continue
        if bb[3] < cam.cy - mini_hh or bb[1] > cam.cy + mini_hh:
            continue
        ext = world.ext[pi]
        px = (ext[:, 0] + off - cam.cx) * mini_s + iw * 0.5
        py = ih * 0.5 - (ext[:, 1] - cam.cy) * mini_s
        if len(px) >= 3:
            dr.polygon(list(zip(px, py)), fill=(52, 68, 88, int(225 * alpha)), outline=(95, 118, 145, int(190 * alpha)))

    # Kotak merah/emas penanda viewport aktif
    rx0 = iw * 0.5 - cam.hw * mini_s
    rx1 = iw * 0.5 + cam.hw * mini_s
    ry0 = ih * 0.5 - cam.hh * mini_s
    ry1 = ih * 0.5 + cam.hh * mini_s
    dr.rectangle([max(2, rx0), max(2, ry0), min(iw - 3, rx1), min(ih - 3, ry1)], outline=(244, 63, 94, int(245 * alpha)), width=max(2, int(2 * k)))
    dr.rectangle([0, 0, iw - 1, ih - 1], outline=(148, 163, 184, int(170 * alpha)), width=max(1, int(1.5 * k)))

    _composite_layer(ctx.canvas, mini, (int(bx), int(by)))


# ==============================================================================
# 6. LAPISAN SUNGAI (riversLayer) & BATAS PROVINSI (adminBorders)
# ==============================================================================
def _load_extra_lines(src: str, default_url: Optional[str] = None) -> List[List[Tuple[float, float]]]:
    if src in _EXTRA_VECTOR_CACHE:
        return _EXTRA_VECTOR_CACHE[src]

    path = src
    if not os.path.isfile(path) and default_url:
        os.makedirs("assets/earth", exist_ok=True)
        path = os.path.join("assets/earth", os.path.basename(src))
        if not os.path.isfile(path):
            try:
                urllib.request.urlretrieve(default_url, path)
            except Exception as _exc:
                logger.warning("[_load_extra_lines] gagal mengunduh/mengambil data jaringan: %s", _exc)
                _EXTRA_VECTOR_CACHE[src] = []
                return []

    if not os.path.isfile(path):
        _EXTRA_VECTOR_CACHE[src] = []
        return []

    with open(path, "r", encoding="utf-8") as f:
        gj = json.load(f)

    lines: List[List[Tuple[float, float]]] = []
    for feat in gj.get("features", []):
        geom = feat.get("geometry") or {}
        gtype = geom.get("type")
        coords = geom.get("coordinates") or []
        if gtype == "LineString":
            lines.append([(float(p[0]), _merc(float(p[1]))) for p in coords if len(p) >= 2])
        elif gtype == "MultiLineString":
            for seg in coords:
                lines.append([(float(p[0]), _merc(float(p[1]))) for p in seg if len(p) >= 2])
        elif gtype == "Polygon":
            for ring in coords:
                lines.append([(float(p[0]), _merc(float(p[1]))) for p in ring if len(p) >= 2])
        elif gtype == "MultiPolygon":
            for poly in coords:
                for ring in poly:
                    lines.append([(float(p[0]), _merc(float(p[1]))) for p in ring if len(p) >= 2])
    _EXTRA_VECTOR_CACHE[src] = lines
    return lines


@register_element(
    "riversLayer",
    z_index=9,
    sfx=None,
    doc="Menampilkan jaringan sungai utama dunia (Natural Earth 50m rivers atau GeoJSON kustom).",
    schema={"src": "path GeoJSON sungai (opsional, otomatis unduh ne_50m_rivers)", "color": "hex warna sungai"},
)
def draw_rivers_layer(R, ctx, it):
    t = ctx.t
    t0 = float(it.get("t", (getattr(ctx, "scene", None) or {}).get("start", 0.0)))
    until = float(it.get("until", ctx.send))
    if t < t0 or t >= until:
        return
    alpha = min(1.0, (t - t0) / 0.35) * min(1.0, (until - t) / 0.35)
    if alpha <= 0.01:
        return

    src = str(it.get("src", "ne_50m_rivers_lake_centerlines.geojson"))
    url = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_50m_rivers_lake_centerlines.geojson"
    lines = _load_extra_lines(src, default_url=url)
    if not lines:
        return

    rgb = _hex_rgb(it.get("color", "#38BDF8"), (56, 189, 248))
    lw = max(1, int(round(float(it.get("width", 1.8)) * R.k)))
    layer = Image.new("RGBA", (R.W, R.H), (0, 0, 0, 0))
    dr = ImageDraw.Draw(layer, "RGBA")
    cam = ctx.cam

    for ln in lines:
        if len(ln) < 2:
            continue
        off = 360.0 * round((cam.cx - ln[0][0]) / 360.0)
        pts = [cam.wxy(wx + off, wy) for wx, wy in ln]
        dr.line(pts, fill=rgb + (int(195 * alpha),), width=lw)

    _composite_layer(ctx.canvas, layer)


@register_element(
    "adminBorders",
    z_index=10,
    sfx=None,
    doc="Menampilkan batas provinsi / negara bagian (Natural Earth admin-1 atau GeoJSON kustom).",
    schema={"src": "path GeoJSON admin-1 (opsional, otomatis unduh ne_50m_admin_1)", "color": "hex warna batas"},
)
def draw_admin_borders(R, ctx, it):
    t = ctx.t
    t0 = float(it.get("t", (getattr(ctx, "scene", None) or {}).get("start", 0.0)))
    until = float(it.get("until", ctx.send))
    if t < t0 or t >= until:
        return
    alpha = min(1.0, (t - t0) / 0.35) * min(1.0, (until - t) / 0.35)
    if alpha <= 0.01:
        return

    src = str(it.get("src", "ne_50m_admin_1_states_provinces_lines.geojson"))
    url = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_50m_admin_1_states_provinces_lines.geojson"
    lines = _load_extra_lines(src, default_url=url)
    if not lines:
        return

    rgb = _hex_rgb(it.get("color", "#94A3B8"), (148, 163, 184))
    lw = max(1, int(round(float(it.get("width", 1.2)) * R.k)))
    layer = Image.new("RGBA", (R.W, R.H), (0, 0, 0, 0))
    dr = ImageDraw.Draw(layer, "RGBA")
    cam = ctx.cam

    for ln in lines:
        if len(ln) < 2:
            continue
        off = 360.0 * round((cam.cx - ln[0][0]) / 360.0)
        pts = [cam.wxy(wx + off, wy) for wx, wy in ln]
        dr.line(pts, fill=rgb + (int(135 * alpha),), width=lw)

    _composite_layer(ctx.canvas, layer)
