# -*- coding: utf-8 -*-
"""
maps/relief_3d_engine.py — CinemaMap V10: GPU PBR 3D Relief Documentary Map Engine
===================================================================================
Mesin peta dokumenter 3D sinematik bertenaga PyTorch CUDA (fallback CPU otomatis)
setara kualitas Blender/Fern/Neo/Vox:
  1. Real 30m/SRTM AWS Terrarium DEM tiles (auto-cache + fallback bundel dem_cache & earth_topology.png)
  2. Real Esri World Imagery satellite tiles + geo-cropped earth_color.jpg fallback (tidak lagi meregangkan seluruh bumi!)
  3. Exact coastline water mask dari ne_50m_admin_0_countries.geojson + bathymetry teal + Fresnel specular sun-glint
  4. Real geo-cropped NASA VIIRS Black Marble night lights (assets/earth/earth_night.jpg) + multi-scale golden bloom
  5. GPU Horn/Sobel PBR mountain normals + 48-step directional ray-marched cast shadows + 3-scale cavity AO
  6. Crisp serif atlas cartography (PlayfairDisplay-Bold/Italic): batas negara asli, label negara & laut terotasi, garis pelayaran
  7. Animated progressive electric-cyan glowing rivers dari ne_50m_rivers_lake_centerlines.geojson + luminous golden dashed routes
  8. True 3D perspective pinhole camera (pitch, yaw, zoom, fov) + 6-step GPU Parallax Occlusion Mapping (POM)
  9. Multi-layer 3D parallax volumetric cumulus clouds + offset cast shadows di medan + opsional storm rain & lightning
 10. Z-depth Tilt-Shift Depth of Field (DoF) + warm aerial horizon haze + ACES filmic grade
"""
from __future__ import annotations

import concurrent.futures
import io
import json
import logging
import math
import os
import urllib.request
from functools import lru_cache
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

logger = logging.getLogger(__name__)

try:
    import torch
    import torch.nn.functional as F
    _HAS_TORCH = True
    _DEVICE = torch.device("cuda" if torch.cuda.is_available() else "cpu")
except Exception:
    torch = None
    F = None
    _HAS_TORCH = False
    _DEVICE = None

ENGINE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EARTH_DIR = os.path.join(ENGINE_ROOT, "assets", "earth")
FONT_DIR = os.path.join(ENGINE_ROOT, "assets", "fonts")
DEM_CACHE_DIR = os.path.join(EARTH_DIR, "dem_cache")
SAT_CACHE_DIR = os.path.join(EARTH_DIR, "sat_cache")
OCEAN_CACHE_DIR = os.path.join(EARTH_DIR, "ocean_cache")

_UA = "CinemaMapV10/3.0 (Documentary Cartography Engine)"


# ==============================================================================
# 1. PROJECTION & WEB MERCATOR TILE HELPERS
# ==============================================================================
def lon_to_mx(lon: float) -> float:
    """Longitude [-180, 180] -> normalized Web Mercator X [0, 1]."""
    return (float(lon) + 180.0) / 360.0


def lat_to_my(lat: float) -> float:
    """Latitude [-85, 85] -> normalized Web Mercator Y [0, 1] (0=North, 1=South)."""
    cl = max(-85.0, min(85.0, float(lat)))
    rad = math.radians(cl)
    return (1.0 - math.log(math.tan(rad) + 1.0 / math.cos(rad)) / math.pi) * 0.5


def mx_to_lon(mx: np.ndarray) -> np.ndarray:
    return mx * 360.0 - 180.0


def my_to_lat(my: np.ndarray) -> np.ndarray:
    n = math.pi * (1.0 - 2.0 * my)
    return np.degrees(np.arctan(np.sinh(n)))


# ==============================================================================
# 2. FONT & GEOJSON LOADERS (CACHED)
# ==============================================================================
@lru_cache(maxsize=64)
def _atlas_font(style: str, size: int) -> ImageFont.FreeTypeFont:
    size = max(10, int(round(size)))
    candidates = {
        "serif_bold": ["PlayfairDisplay-Bold.ttf", "DejaVuSerif-Bold.ttf", "LiberationSerif-Bold.ttf"],
        "serif_italic": ["PlayfairDisplay-Italic.ttf", "DejaVuSerif-Italic.ttf", "LiberationSerif-Italic.ttf"],
        "sans_bold": ["Inter-Bold.ttf", "Montserrat-Bold.ttf", "DejaVuSans-Bold.ttf"],
        "mono_bold": ["JetBrainsMono-Bold.ttf", "DejaVuSansMono-Bold.ttf"],
    }.get(style, ["PlayfairDisplay-Bold.ttf"])
    search_dirs = [FONT_DIR, "/usr/share/fonts/truetype/dejavu", "/usr/share/fonts/truetype/liberation"]
    for fn in candidates:
        for d in search_dirs:
            p = os.path.join(d, fn)
            if os.path.isfile(p):
                try:
                    return ImageFont.truetype(p, size)
                except Exception:
                    pass
    return ImageFont.load_default()


@lru_cache(maxsize=2)
def _load_countries_geojson() -> List[Dict[str, Any]]:
    for fn in ("ne_50m_admin_0_countries.geojson", "ne_110m_countries.geojson"):
        p = os.path.join(EARTH_DIR, fn)
        if os.path.isfile(p):
            try:
                return json.load(open(p, "r", encoding="utf-8")).get("features", [])
            except Exception as e:
                logger.warning("Failed loading %s: %s", p, e)
    return []


@lru_cache(maxsize=2)
def _load_rivers_geojson() -> List[Dict[str, Any]]:
    p = os.path.join(EARTH_DIR, "ne_50m_rivers_lake_centerlines.geojson")
    if os.path.isfile(p):
        try:
            return json.load(open(p, "r", encoding="utf-8")).get("features", [])
        except Exception as e:
            logger.warning("Failed loading rivers geojson: %s", e)
    return []


@lru_cache(maxsize=4)
def _load_global_equirect(fname: str) -> Optional[np.ndarray]:
    p = os.path.join(EARTH_DIR, fname)
    if not os.path.isfile(p):
        return None
    try:
        im = Image.open(p)
        if fname.endswith("topology.png"):
            return np.asarray(im.convert("L"), dtype=np.float32) / 255.0
        return np.asarray(im.convert("RGB"), dtype=np.float32) / 255.0
    except Exception as e:
        logger.warning("Failed loading %s: %s", fname, e)
        return None


def _sample_equirect_to_mercator(
    eq_arr: np.ndarray, mx0: float, mx1: float, my0: float, my1: float, out_w: int, out_h: int
) -> np.ndarray:
    """Bilinearly sample an equirectangular world map (H_eq, W_eq[, C]) onto exact Mercator bounds."""
    xs = np.linspace(mx0, mx1, out_w, dtype=np.float32)
    ys = np.linspace(my0, my1, out_h, dtype=np.float32)
    lons = mx_to_lon(xs)
    lats = my_to_lat(ys)
    u = ((lons + 180.0) / 360.0) % 1.0
    v = np.clip((90.0 - lats) / 180.0, 0.0, 0.9999)

    eh, ew = eq_arr.shape[:2]
    fx = u * (ew - 1)
    fy = v * (eh - 1)
    x0 = np.floor(fx).astype(np.int32)
    y0 = np.floor(fy).astype(np.int32)
    x1 = (x0 + 1) % ew
    y1 = np.minimum(y0 + 1, eh - 1)
    wx = (fx - x0)[None, :]
    wy = (fy - y0)[:, None]

    if eq_arr.ndim == 3:
        wx = wx[:, :, None]
        wy = wy[:, :, None]
        c00 = eq_arr[y0[:, None], x0[None, :], :]
        c10 = eq_arr[y0[:, None], x1[None, :], :]
        c01 = eq_arr[y1[:, None], x0[None, :], :]
        c11 = eq_arr[y1[:, None], x1[None, :], :]
    else:
        c00 = eq_arr[y0[:, None], x0[None, :]]
        c10 = eq_arr[y0[:, None], x1[None, :]]
        c01 = eq_arr[y1[:, None], x0[None, :]]
        c11 = eq_arr[y1[:, None], x1[None, :]]

    top = c00 * (1.0 - wx) + c10 * wx
    bot = c01 * (1.0 - wx) + c11 * wx
    return (top * (1.0 - wy) + bot * wy).astype(np.float32)


# ==============================================================================
# 3. PARALLEL TILE FETCHERS (TERRARIUM DEM + ESRI IMAGERY + ESRI OCEAN)
# ==============================================================================
def _fetch_dem_tile(z: int, tx: int, ty: int, allow_online: bool = True) -> Optional[np.ndarray]:
    n = 1 << z
    tx = tx % n
    if ty < 0 or ty >= n:
        return None
    os.makedirs(DEM_CACHE_DIR, exist_ok=True)
    npy_p = os.path.join(DEM_CACHE_DIR, f"{z}_{tx}_{ty}.npy")
    if os.path.isfile(npy_p):
        try:
            arr = np.load(npy_p)
            if arr.shape == (256, 256):
                return arr.astype(np.float32)
        except Exception:
            pass
    if not allow_online:
        return None
    url = f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{tx}/{ty}.png"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": _UA})
        with urllib.request.urlopen(req, timeout=10) as r:
            im = Image.open(io.BytesIO(r.read())).convert("RGB")
        rgb = np.asarray(im, dtype=np.float32)
        dem = (rgb[:, :, 0] * 256.0 + rgb[:, :, 1] + rgb[:, :, 2] / 256.0) - 32768.0
        try:
            np.save(npy_p, dem.astype(np.float32))
        except Exception:
            pass
        return dem
    except Exception:
        return None


def _fetch_rgb_tile(kind: str, z: int, tx: int, ty: int, allow_online: bool = True) -> Optional[np.ndarray]:
    n = 1 << z
    tx = tx % n
    if ty < 0 or ty >= n:
        return None
    cdir = SAT_CACHE_DIR if kind == "sat" else OCEAN_CACHE_DIR
    os.makedirs(cdir, exist_ok=True)
    jpg_p = os.path.join(cdir, f"{z}_{tx}_{ty}.jpg")
    if os.path.isfile(jpg_p):
        try:
            im = Image.open(jpg_p).convert("RGB")
            if im.size == (256, 256):
                return np.asarray(im, dtype=np.float32) / 255.0
        except Exception:
            pass
    if not allow_online:
        return None
    if kind == "sat":
        url = f"https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{ty}/{tx}"
    else:
        url = f"https://server.arcgisonline.com/ArcGIS/rest/services/Ocean/World_Ocean_Base/MapServer/tile/{z}/{ty}/{tx}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": _UA})
        with urllib.request.urlopen(req, timeout=10) as r:
            raw = r.read()
        im = Image.open(io.BytesIO(raw)).convert("RGB")
        if im.size != (256, 256):
            im = im.resize((256, 256), Image.Resampling.BILINEAR)
        try:
            im.save(jpg_p, "JPEG", quality=92)
        except Exception:
            pass
        return np.asarray(im, dtype=np.float32) / 255.0
    except Exception:
        return None


def _stitch_mercator_tiles(
    kind: str, mx0: float, mx1: float, my0: float, my1: float, z: int, out_w: int, out_h: int, allow_online: bool = True
) -> Tuple[Optional[np.ndarray], float]:
    """Stitch tiles covering Mercator box [mx0,mx1]x[my0,my1] at zoom z. Returns (array, coverage_ratio)."""
    n = 1 << z
    tx0 = int(math.floor(mx0 * n))
    tx1 = int(math.floor(mx1 * n))
    ty0 = max(0, int(math.floor(my0 * n)))
    ty1 = min(n - 1, int(math.floor(my1 * n)))
    nx = max(1, tx1 - tx0 + 1)
    ny = max(1, ty1 - ty0 + 1)
    if nx * ny > 144:  # Cap tile fan-out cleanly
        return _stitch_mercator_tiles(kind, mx0, mx1, my0, my1, max(3, z - 1), out_w, out_h, allow_online)

    coords = [(tx, ty) for ty in range(ty0, ty1 + 1) for tx in range(tx0, tx1 + 1)]
    results: Dict[Tuple[int, int], Optional[np.ndarray]] = {}

    def _job(c):
        tx, ty = c
        if kind == "dem":
            return c, _fetch_dem_tile(z, tx, ty, allow_online=allow_online)
        return c, _fetch_rgb_tile(kind, z, tx, ty, allow_online=allow_online)

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
        for c, tile in ex.map(_job, coords):
            results[c] = tile

    ok_cnt = sum(1 for v in results.values() if v is not None)
    cov = ok_cnt / float(max(1, len(coords)))
    if ok_cnt == 0:
        return None, 0.0

    if kind == "dem":
        mosaic = np.zeros((ny * 256, nx * 256), dtype=np.float32)
    else:
        mosaic = np.zeros((ny * 256, nx * 256, 3), dtype=np.float32)

    for (tx, ty), tile in results.items():
        if tile is None:
            continue
        ox = (tx - tx0) * 256
        oy = (ty - ty0) * 256
        mosaic[oy:oy + 256, ox:ox + 256] = tile

    # Crop exact fractional Mercator sub-window & resize cleanly
    px0 = (mx0 * n - tx0) * 256.0
    px1 = (mx1 * n - tx0) * 256.0
    py0 = (my0 * n - ty0) * 256.0
    py1 = (my1 * n - ty0) * 256.0
    mh, mw = mosaic.shape[:2]

    xs = np.clip(np.linspace(px0, px1, out_w, dtype=np.float32), 0.0, mw - 1.001)
    ys = np.clip(np.linspace(py0, py1, out_h, dtype=np.float32), 0.0, mh - 1.001)
    ix0 = np.floor(xs).astype(np.int32)
    iy0 = np.floor(ys).astype(np.int32)
    ix1 = np.minimum(ix0 + 1, mw - 1)
    iy1 = np.minimum(iy0 + 1, mh - 1)
    wx = (xs - ix0)[None, :]
    wy = (ys - iy0)[:, None]
    if mosaic.ndim == 3:
        wx = wx[:, :, None]
        wy = wy[:, :, None]
        c00 = mosaic[iy0[:, None], ix0[None, :], :]
        c10 = mosaic[iy0[:, None], ix1[None, :], :]
        c01 = mosaic[iy1[:, None], ix0[None, :], :]
        c11 = mosaic[iy1[:, None], ix1[None, :], :]
    else:
        c00 = mosaic[iy0[:, None], ix0[None, :]]
        c10 = mosaic[iy0[:, None], ix1[None, :]]
        c01 = mosaic[iy1[:, None], ix0[None, :]]
        c11 = mosaic[iy1[:, None], ix1[None, :]]
    out = (c00 * (1.0 - wx) + c10 * wx) * (1.0 - wy) + (c01 * (1.0 - wx) + c11 * wx) * wy
    return out.astype(np.float32), cov


# ==============================================================================
# 4. GPU GAUSSIAN BLUR & PBR SHADING PRIMITIVES (PYTORCH CUDA + CPU FALLBACK)
# ==============================================================================
def _t_gaussian_blur(t: "torch.Tensor", sigma: float) -> "torch.Tensor":
    """Separable 2D Gaussian blur on GPU tensor of shape (1, C, H, W)."""
    s = float(sigma)
    if s <= 0.15:
        return t
    rad = max(1, min(64, int(math.ceil(2.6 * s))))
    xs = torch.arange(-rad, rad + 1, dtype=t.dtype, device=t.device)
    k1d = torch.exp(-0.5 * (xs / s) ** 2)
    k1d = k1d / k1d.sum()
    c = t.shape[1]
    kh = k1d.view(1, 1, 1, -1).expand(c, 1, 1, -1)
    kv = k1d.view(1, 1, -1, 1).expand(c, 1, -1, 1)
    t = F.pad(t, (rad, rad, 0, 0), mode="replicate")
    t = F.conv2d(t, kh, groups=c)
    t = F.pad(t, (0, 0, rad, rad), mode="replicate")
    t = F.conv2d(t, kv, groups=c)
    return t


def _gpu_raymarched_shadows(
    dem_t: "torch.Tensor", sun_az_deg: float, sun_alt_deg: float, mpp: float, exag: float, steps: int = 44
) -> "torch.Tensor":
    """44-step GPU directional cast mountain shadow ray-marcher on (H, W) elevation tensor."""
    H, W = dem_t.shape
    az = math.radians(sun_az_deg)
    # Direction TOWARD sun in image space (+x east, -y north)
    dx = math.sin(az)
    dy = -math.cos(az)
    tan_alt = math.tan(math.radians(max(6.0, min(65.0, sun_alt_deg))))
    dem_scaled = torch.clamp(dem_t, min=0.0) * (exag / max(20.0, mpp))

    yy = torch.linspace(-1.0, 1.0, H, device=dem_t.device, dtype=torch.float32)
    xx = torch.linspace(-1.0, 1.0, W, device=dem_t.device, dtype=torch.float32)
    gy, gx = torch.meshgrid(yy, xx, indexing="ij")
    dem_4d = dem_scaled.unsqueeze(0).unsqueeze(0)

    shadow = torch.zeros((H, W), device=dem_t.device, dtype=torch.float32)
    # Progressive step lengths: fine close shadows + long mountain shadows
    dist_px = 1.8
    for s in range(1, steps + 1):
        step_d = dist_px * (1.0 + 0.055 * s)
        sx = (dx * step_d) * (2.0 / max(1, W - 1))
        sy = (dy * step_d) * (2.0 / max(1, H - 1))
        grid = torch.stack([gx + sx, gy + sy], dim=-1).unsqueeze(0)
        h_ahead = F.grid_sample(dem_4d, grid, mode="bilinear", padding_mode="border", align_corners=True)[0, 0]
        ray_h = dem_scaled + tan_alt * step_d
        diff = h_ahead - ray_h
        # Soft penumbra ramp
        hit = torch.clamp(diff * 0.45, 0.0, 1.0)
        atten = math.exp(-s * 0.022)
        shadow = torch.maximum(shadow, hit * atten)
        dist_px += 2.35
    shadow = _t_gaussian_blur(shadow.unsqueeze(0).unsqueeze(0), 1.35)[0, 0]
    return torch.clamp(shadow, 0.0, 1.0)


# ==============================================================================
# 5. EDITORIAL CARTOGRAPHY & RIVERS / ROUTES VECTOR OVERLAYS
# ==============================================================================
OCEAN_ATLAS_LABELS = [
    ("MEDITERRANEAN SEA", 19.5, 34.8, -8.0, 1.05),
    ("RED SEA", 38.4, 20.6, -57.0, 0.95),
    ("GULF OF ADEN", 47.6, 12.6, 15.0, 0.72),
    ("ARABIAN SEA", 60.5, 16.5, -10.0, 1.00),
    ("PERSIAN GULF", 51.6, 26.8, -32.0, 0.68),
    ("INDIAN OCEAN", 65.0, -8.0, 0.0, 1.25),
    ("ATLANTIC OCEAN", -34.0, 26.0, 0.0, 1.30),
    ("PACIFIC OCEAN", -145.0, 12.0, 0.0, 1.35),
    ("BLACK SEA", 34.0, 43.2, 0.0, 0.78),
    ("CASPIAN SEA", 51.0, 41.8, -75.0, 0.75),
    ("NORTH SEA", 3.5, 56.5, 0.0, 0.80),
    ("ARCTIC OCEAN", -20.0, 81.0, 0.0, 1.15),
    ("SOUTH CHINA SEA", 114.0, 13.5, -35.0, 0.95),
    ("BAY OF BENGAL", 88.5, 14.5, 0.0, 0.95),
    ("GULF OF MEXICO", -90.5, 25.0, 0.0, 0.95),
]

DEFAULT_CITIES = [
    ("Cairo", 31.235, 30.044, 1),
    ("Alexandria", 29.918, 31.200, 0),
    ("Luxor", 32.640, 25.687, 0),
    ("Aswan", 32.899, 24.088, 0),
    ("Khartoum", 32.559, 15.500, 1),
    ("Port Sudan", 37.216, 19.615, 0),
    ("Jeddah", 39.198, 21.485, 0),
    ("Riyadh", 46.675, 24.713, 0),
    ("Addis Ababa", 38.757, 9.005, 1),
    ("Nairobi", 36.821, -1.292, 1),
    ("Djibouti", 43.145, 11.588, 0),
    ("Aden", 45.036, 12.785, 0),
    ("Tel Aviv", 34.781, 32.085, 0),
    ("Istanbul", 28.978, 41.008, 1),
    ("Nuuk", -51.721, 64.181, 1),
    ("Pituffik", -68.703, 76.531, 0),
    ("Jakarta", 106.845, -6.208, 1),
    ("Singapore", 103.819, 1.352, 1),
]


def _draw_tracked_text(
    base_rgba: Image.Image,
    cx: float,
    cy: float,
    text: str,
    font: ImageFont.FreeTypeFont,
    fill: Tuple[int, int, int, int],
    halo_fill: Tuple[int, int, int, int],
    tracking: float = 0.0,
    angle_deg: float = 0.0,
    halo_px: int = 2,
) -> None:
    """Draw tracked, optionally rotated serif cartographic text with subtle engraved halo."""
    if not text:
        return
    chars = list(text)
    advs = [font.getlength(ch) for ch in chars]
    total_w = int(math.ceil(sum(advs) + tracking * max(0, len(chars) - 1))) + halo_px * 4 + 16
    bb = font.getbbox("Ag")
    line_h = max(16, bb[3] - bb[1]) + halo_px * 4 + 16

    patch = Image.new("RGBA", (total_w, line_h), (0, 0, 0, 0))
    dr = ImageDraw.Draw(patch)
    x = halo_px * 2 + 8.0
    y = halo_px * 2 + 8.0 - bb[1]
    for ch, adv in zip(chars, advs):
        if halo_px > 0 and halo_fill[3] > 0:
            for ox, oy in ((-halo_px, 0), (halo_px, 0), (0, -halo_px), (0, halo_px), (1, 1)):
                dr.text((x + ox, y + oy), ch, font=font, fill=halo_fill)
        dr.text((x, y), ch, font=font, fill=fill)
        x += adv + tracking

    if abs(angle_deg) > 0.5:
        patch = patch.rotate(angle_deg, resample=Image.Resampling.BICUBIC, expand=True)

    pw, ph = patch.size
    px = int(round(cx - pw * 0.5))
    py = int(round(cy - ph * 0.5))
    base_rgba.alpha_composite(patch, (px, py))


def _rasterize_land_borders_and_labels(
    mx0: float, mx1: float, my0: float, my1: float, W: int, H: int, span_deg: float,
    show_labels: bool = True, show_borders: bool = True, show_ocean_grid: bool = True,
    custom_cities: Optional[List[Dict[str, Any]]] = None,
) -> Tuple[np.ndarray, Image.Image]:
    """
    Returns:
      land_mask (H, W) float32 in [0, 1] — exact polygon coastline mask from Natural Earth 50m
      carto_rgba (PIL RGBA, W x H) — crisp borders, ocean rhumb arcs, serif country/ocean/city labels
    """
    land_im = Image.new("L", (W, H), 0)
    land_dr = ImageDraw.Draw(land_im)
    carto = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    cdr = ImageDraw.Draw(carto)

    def _to_xy(lon: float, lat: float) -> Tuple[float, float]:
        x = (lon_to_mx(lon) - mx0) / max(1e-9, (mx1 - mx0)) * W
        y = (lat_to_my(lat) - my0) / max(1e-9, (my1 - my0)) * H
        return x, y

    lon_min, lon_max = float(mx_to_lon(mx0)), float(mx_to_lon(mx1))
    lat_max, lat_min = float(my_to_lat(my0)), float(my_to_lat(my1))

    features = _load_countries_geojson()
    country_centroids: List[Tuple[str, float, float, float]] = []

    # 1. Rasterize land polygons + crisp borders
    border_col = (26, 22, 18, 172)
    border_w = max(1, int(round(W / 1400.0)))
    for feat in features:
        geom = feat.get("geometry") or {}
        gtype = geom.get("type")
        coords = geom.get("coordinates") or []
        polys = [coords] if gtype == "Polygon" else (coords if gtype == "MultiPolygon" else [])
        best_area = 0.0
        best_c = None
        for poly in polys:
            if not poly:
                continue
            outer = poly[0]
            if len(outer) < 3:
                continue
            # Quick bbox reject
            xs_ll = [pt[0] for pt in outer]
            ys_ll = [pt[1] for pt in outer]
            if max(xs_ll) < lon_min - 2 or min(xs_ll) > lon_max + 2 or max(ys_ll) < lat_min - 2 or min(ys_ll) > lat_max + 2:
                continue
            pts = [_to_xy(pt[0], pt[1]) for pt in outer]
            land_dr.polygon(pts, fill=255)
            # Punch inner lakes/holes if present
            for hole in poly[1:]:
                if len(hole) >= 3:
                    land_dr.polygon([_to_xy(pt[0], pt[1]) for pt in hole], fill=0)
            if show_borders:
                cdr.line(pts + [pts[0]], fill=border_col, width=border_w)
            area = (max(xs_ll) - min(xs_ll)) * (max(ys_ll) - min(ys_ll))
            if area > best_area:
                best_area = area
                best_c = (float(np.mean(xs_ll)), float(np.mean(ys_ll)))
        if best_c is not None and best_area > 0.3:
            props = feat.get("properties") or {}
            cname = str(props.get("NAME_EN") or props.get("NAME") or props.get("ADMIN") or "").upper().strip()
            if cname == "DEMOCRATIC REPUBLIC OF THE CONGO":
                cname = "DR CONGO"
            if cname and cname not in ("ANTARCTICA",):
                # Prefer official Natural Earth label coordinates if provided
                lx = float(props.get("LABEL_X", best_c[0])) if props.get("LABEL_X") is not None else best_c[0]
                ly = float(props.get("LABEL_Y", best_c[1])) if props.get("LABEL_Y") is not None else best_c[1]
                country_centroids.append((cname, lx, ly, best_area))

    # Smooth 1px coastline anti-aliasing
    land_mask = np.asarray(land_im.filter(ImageFilter.GaussianBlur(0.8)), dtype=np.float32) / 255.0

    # 2. Subtle maritime graticule & dotted shipping rhumb arcs on ocean ONLY
    if show_ocean_grid:
        grid_im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        gdr = ImageDraw.Draw(grid_im)
        step = 5.0 if span_deg < 28 else 10.0
        glon0 = math.floor(lon_min / step) * step
        glat0 = math.floor(lat_min / step) * step
        gcol = (190, 225, 245, 42)
        lon_v = glon0
        while lon_v <= lon_max + step:
            x, _ = _to_xy(lon_v, (lat_min + lat_max) * 0.5)
            gdr.line([(x, 0), (x, H)], fill=gcol, width=1)
            lon_v += step
        lat_v = glat0
        while lat_v <= lat_max + step:
            _, y = _to_xy((lon_min + lon_max) * 0.5, lat_v)
            gdr.line([(0, y), (W, y)], fill=gcol, width=1)
            lat_v += step
        # Mask graticule strictly to ocean
        g_arr = np.asarray(grid_im, dtype=np.float32)
        g_arr[:, :, 3] *= np.clip(1.0 - land_mask * 1.4, 0.0, 1.0)
        carto = Image.alpha_composite(Image.fromarray(g_arr.astype(np.uint8), "RGBA"), carto)

    # 3. Subtle dark-teal base rivers (so natural geography is always legible)
    rv_feats = _load_rivers_geojson()
    rv_im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    rv_dr = ImageDraw.Draw(rv_im)
    for rf in rv_feats:
        props = rf.get("properties") or {}
        if int(props.get("scalerank") or 9) > (6 if span_deg < 25 else 4):
            continue
        geom = rf.get("geometry") or {}
        gtype = geom.get("type")
        lines = [geom.get("coordinates", [])] if gtype == "LineString" else (geom.get("coordinates", []) if gtype == "MultiLineString" else [])
        for ln in lines:
            if len(ln) < 2:
                continue
            pts = [_to_xy(p[0], p[1]) for p in ln]
            rv_dr.line(pts, fill=(32, 92, 128, 125), width=max(1, int(round(W / 1400.0))))
    carto = Image.alpha_composite(rv_im, carto)

    # 4. Luxury Serif Atlas Typography (Countries, Oceans, Cities)
    if show_labels:
        placed_boxes: List[Tuple[float, float, float, float]] = []

        def _can_place(x, y, bw, bh):
            b = (x - bw * 0.52, y - bh * 0.52, x + bw * 0.52, y + bh * 0.52)
            for o in placed_boxes:
                if not (b[2] < o[0] or b[0] > o[2] or b[3] < o[1] or b[1] > o[3]):
                    return False
            placed_boxes.append(b)
            return True

        # Sort larger countries first so major labels always win placement
        country_centroids.sort(key=lambda z: -z[3])
        base_sz = max(20, min(42, int(W * 0.0138)))
        for cname, lx, ly, area in country_centroids:
            if not (lon_min + 0.5 <= lx <= lon_max - 0.5 and lat_min + 0.5 <= ly <= lat_max - 0.5):
                continue
            px, py = _to_xy(lx, ly)
            if not (W * 0.07 < px < W * 0.93 and H * 0.07 < py < H * 0.93):
                continue
            sz = int(base_sz * (1.14 if area > 45 else (0.94 if area > 12 else 0.72)))
            font = _atlas_font("serif_bold", sz)
            lines_txt = cname.split(" ") if (len(cname) > 15 and " " in cname) else [cname]
            trk = max(2.5, sz * 0.16) if len(lines_txt) == 1 else max(1.2, sz * 0.08)
            est_w = max(font.getlength(lt) + trk * len(lt) for lt in lines_txt)
            est_h = sz * 1.25 * len(lines_txt)
            if not _can_place(px, py, est_w, est_h):
                continue
            y_start = py - (len(lines_txt) - 1) * sz * 0.58
            for li, lt in enumerate(lines_txt):
                _draw_tracked_text(
                    carto, px, y_start + li * sz * 1.15, lt, font,
                    fill=(24, 19, 14, 226), halo_fill=(226, 202, 166, 55),
                    tracking=trk, angle_deg=0.0, halo_px=1,
                )

        # Ocean labels (wide-tracked luminous ice-blue serif oriented along sea axis!)
        for oname, olon, olat, oang, osc in OCEAN_ATLAS_LABELS:
            if not (lon_min <= olon <= lon_max and lat_min <= olat <= lat_max):
                continue
            px, py = _to_xy(olon, olat)
            sz = int(base_sz * 0.78 * osc)
            font = _atlas_font("serif_italic", sz)
            _draw_tracked_text(
                carto, px, py, oname, font,
                fill=(218, 240, 255, 212), halo_fill=(8, 28, 48, 105),
                tracking=sz * 0.44, angle_deg=oang, halo_px=1,
            )

        # Delicate editorial city callouts (priority 1 = focal city, 2-3 = subtle coastal/regional!)
        city_list: List[Tuple[str, float, float, int]] = []
        if custom_cities:
            for cc in custom_cities:
                city_list.append((
                    str(cc.get("name", "")),
                    float(cc.get("lon", 0.0)),
                    float(cc.get("lat", 0.0)),
                    int(cc.get("priority", 2)),
                ))
        else:
            city_list = list(DEFAULT_CITIES)
        cdraw = ImageDraw.Draw(carto)
        c_font_sm = _atlas_font("serif_bold", max(11, int(base_sz * 0.40)))
        c_font_lg = _atlas_font("serif_bold", max(15, int(base_sz * 0.56)))
        for cname, clon, clat, prio in city_list:
            if not cname:
                continue
            if not (lon_min + 0.5 <= clon <= lon_max - 0.5 and lat_min + 0.5 <= clat <= lat_max - 0.5):
                continue
            if span_deg > 36 and prio > 1:
                continue
            px, py = _to_xy(clon, clat)
            is_hero = (prio == 1)
            f = c_font_lg if is_hero else c_font_sm
            tw = f.getlength(cname)
            ix = max(0, min(W - 1, int(px)))
            iy = max(0, min(H - 1, int(py)))
            on_water = (land_mask[iy, ix] < 0.45)
            lbl_x = px - tw * 0.5 - 26 if (is_hero and cname.lower() == "khartoum") else (px + tw * 0.5 + 8)
            if not _can_place(lbl_x, py, tw + 18, 18):
                continue
            r = 3 if is_hero else 2
            cdraw.ellipse([px - r - 1, py - r - 1, px + r + 1, py + r + 1], fill=(255, 240, 185, 210))
            cdraw.ellipse([px - r, py - r, px + r, py + r], fill=(20, 18, 15, 240))
            _draw_tracked_text(
                carto, lbl_x, py, cname, f,
                fill=(228, 242, 252, 220) if on_water else (24, 19, 14, 228),
                halo_fill=(8, 24, 40, 140) if on_water else (238, 218, 184, 95),
                tracking=0.9, halo_px=1,
            )

    return land_mask, carto


def _extract_named_river_chains(names: Sequence[str]) -> List[List[Tuple[float, float]]]:
    """Extract real GeoJSON polylines matching river name keywords, ordered south->north."""
    wants = [w.strip().lower() for w in names if w]
    feats = _load_rivers_geojson()
    chains: List[List[Tuple[float, float]]] = []
    for rf in feats:
        props = rf.get("properties") or {}
        blob = f"{props.get('name', '')} {props.get('name_en', '')} {props.get('name_alt', '')}".lower()
        if not any(w in blob for w in wants):
            continue
        geom = rf.get("geometry") or {}
        gtype = geom.get("type")
        lines = [geom.get("coordinates", [])] if gtype == "LineString" else (geom.get("coordinates", []) if gtype == "MultiLineString" else [])
        for ln in lines:
            if len(ln) >= 2:
                pts = [(float(p[0]), float(p[1])) for p in ln]
                # Order upstream (south) -> downstream (north) for Nile-style flow
                if pts[0][1] > pts[-1][1]:
                    pts = pts[::-1]
                chains.append(pts)
    # Sort chains south -> north so progressive growth flows naturally downstream!
    chains.sort(key=lambda ch: min(p[1] for p in ch))
    return chains


def _slice_polyline_progress(pts: List[Tuple[float, float]], progress: float) -> List[Tuple[float, float]]:
    if progress <= 0.0 or len(pts) < 2:
        return []
    if progress >= 1.0:
        return pts
    segs = [math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]) for i in range(len(pts) - 1)]
    tot = sum(segs)
    if tot <= 1e-9:
        return pts[:1]
    target = tot * progress
    out = [pts[0]]
    acc = 0.0
    for i, sl in enumerate(segs):
        if acc + sl >= target:
            frac = (target - acc) / max(1e-9, sl)
            nx = pts[i][0] + frac * (pts[i + 1][0] - pts[i][0])
            ny = pts[i][1] + frac * (pts[i + 1][1] - pts[i][1])
            out.append((nx, ny))
            break
        out.append(pts[i + 1])
        acc += sl
    return out


def _render_glow_vectors_gpu(
    W: int, H: int, mx0: float, mx1: float, my0: float, my1: float,
    glow_rivers: Optional[List[Dict[str, Any]]] = None,
    glow_routes: Optional[List[Dict[str, Any]]] = None,
    t: float = 0.0,
) -> Tuple[Optional["torch.Tensor"], Optional["torch.Tensor"]]:
    """
    Render animated electric-cyan glowing rivers + crisp golden dashed highway routes.
    Returns (overlay_rgba_t (H,W,4), additive_bloom_rgb_t (H,W,3)) so dark road ribbons,
    crisp white dashes, and black Khartoum dots stay razor-sharp under optical bloom!
    """
    if not glow_rivers and not glow_routes:
        return None, None

    ov_im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    core_im = Image.new("RGB", (W, H), (0, 0, 0))
    halo_im = Image.new("RGB", (W, H), (0, 0, 0))
    odr = ImageDraw.Draw(ov_im)
    cdr = ImageDraw.Draw(core_im)
    hdr = ImageDraw.Draw(halo_im)

    def _to_xy(lon: float, lat: float) -> Tuple[float, float]:
        x = (lon_to_mx(lon) - mx0) / max(1e-9, (mx1 - mx0)) * W
        y = (lat_to_my(lat) - my0) / max(1e-9, (my1 - my0)) * H
        return x, y

    drawn_any = False

    # 1. Animated Glowing Rivers (Reference #1, #3, #5, peta.mp4)
    for gr in (glow_rivers or []):
        names = gr.get("names") or ([gr["name"]] if gr.get("name") else ["Nile", "Blue Nile", "White Nile", "Albert Nile"])
        t0 = float(gr.get("t", 0.0))
        dur = max(0.05, float(gr.get("dur", 3.5)))
        prog = float(gr.get("progress", max(0.0, min(1.0, (t - t0) / dur))))
        if prog <= 0.005:
            continue
        chains = _extract_named_river_chains(names)
        if not chains:
            continue
        # Compute total polyline length across all chains for global south->north progression
        all_px_chains = [[_to_xy(lon, lat) for (lon, lat) in ch] for ch in chains]
        # Filter lat bounds if specified
        lat_min_f = gr.get("lat_min")
        lat_max_f = gr.get("lat_max")
        if lat_min_f is not None or lat_max_f is not None:
            filtered = []
            for ch in chains:
                sub = [(lo, la) for (lo, la) in ch if (lat_min_f is None or la >= lat_min_f) and (lat_max_f is None or la <= lat_max_f)]
                if len(sub) >= 2:
                    filtered.append([_to_xy(lo, la) for (lo, la) in sub])
            all_px_chains = filtered

        width_px = max(3, int(round(float(gr.get("width", 5.5)) * (W / 2048.0))))
        col_core = tuple(gr.get("core_color", (240, 253, 255)))
        col_halo = tuple(gr.get("glow_color", (16, 152, 255)))
        solid_mode = bool(gr.get("solid", False))

        n_ch = len(all_px_chains)
        for ci, pts in enumerate(all_px_chains):
            ch_start = (ci / max(1, n_ch)) * 0.45
            ch_prog = max(0.0, min(1.0, (prog - ch_start) / max(0.15, 1.0 - ch_start)))
            sub_pts = _slice_polyline_progress(pts, ch_prog)
            if len(sub_pts) >= 2:
                if solid_mode:
                    odr.line(sub_pts, fill=(col_halo[0], col_halo[1], col_halo[2], 235), width=width_px + 2)
                    odr.line(sub_pts, fill=(col_core[0], col_core[1], col_core[2], 240), width=max(2, width_px - 1))
                else:
                    # Pure luminous white-cyan core + rich electric cobalt-cyan optical bloom (Ref #1, #3, #5!)
                    hdr.line(sub_pts, fill=col_halo, width=int(width_px * 3.2))
                    cdr.line(sub_pts, fill=col_core, width=max(2, int(width_px * 0.95)))
                drawn_any = True

    # 2. Luminous Golden Dashed Routes (Reference #2: Khartoum -> Cairo winding golden highway!)
    for rt in (glow_routes or []):
        t0 = float(rt.get("t", 0.0))
        dur = max(0.05, float(rt.get("dur", 3.0)))
        prog = float(rt.get("progress", max(0.0, min(1.0, (t - t0) / dur))))
        if prog <= 0.005:
            continue
        pts_ll: List[Tuple[float, float]] = []
        if rt.get("points"):
            pts_ll = [(float(p[0]), float(p[1])) for p in rt["points"]]
        elif rt.get("follow_river"):
            chains = _extract_named_river_chains([rt["follow_river"]])
            lat_lo = float(rt.get("lat_min", -90.0))
            lat_hi = float(rt.get("lat_max", 90.0))
            # Keep natural meandering chain topology (no lat-sort zig-zag across Nile Great Bend!)
            sub_chains = []
            for ch in chains:
                sub = [(lo, la) for (lo, la) in ch if lat_lo <= la <= lat_hi]
                if len(sub) >= 2:
                    if sub[0][1] > sub[-1][1]:
                        sub = list(reversed(sub))
                    sub_chains.append(sub)
            if sub_chains:
                # Stitch chains greedily starting from southernmost endpoint
                sub_chains.sort(key=lambda c: c[0][1])
                ordered = list(sub_chains.pop(0))
                while sub_chains:
                    ex, ey = ordered[-1]
                    best_i, best_d, flip = 0, 1e9, False
                    for idx, c in enumerate(sub_chains):
                        d0 = math.hypot(c[0][0] - ex, c[0][1] - ey)
                        d1 = math.hypot(c[-1][0] - ex, c[-1][1] - ey)
                        if d0 < best_d:
                            best_i, best_d, flip = idx, d0, False
                        if d1 < best_d:
                            best_i, best_d, flip = idx, d1, True
                    nxt = sub_chains.pop(best_i)
                    if flip:
                        nxt = list(reversed(nxt))
                    if best_d < 1.2:
                        ordered.extend(nxt)
                    elif len(nxt) > len(ordered):
                        ordered = nxt
                pts_ll = ordered
        if len(pts_ll) < 2:
            continue
        px_pts = _slice_polyline_progress([_to_xy(lo, la) for (lo, la) in pts_ll], prog)
        if len(px_pts) < 2:
            continue

        rw = max(6, int(round(float(rt.get("width", 12.0)) * (W / 2048.0))))
        g_col = tuple(rt.get("glow_color", (255, 204, 82)))
        c_col = tuple(rt.get("core_color", (255, 252, 238)))
        hdr.line(px_pts, fill=g_col, width=int(rw * 2.1) + 4)
        odr.line(px_pts, fill=(255, 236, 155, 245), width=rw + 4)
        odr.line(px_pts, fill=(92, 88, 76, 250), width=max(4, rw - 1))
        dash_len = max(9.0, rw * 1.35)
        gap_len = max(7.0, rw * 1.05)
        dist_acc = 0.0
        for i in range(len(px_pts) - 1):
            x0, y0 = px_pts[i]
            x1, y1 = px_pts[i + 1]
            seg_d = math.hypot(x1 - x0, y1 - y0)
            if seg_d < 1e-3:
                continue
            s = 0.0
            while s < seg_d:
                cyc = (dist_acc + s) % (dash_len + gap_len)
                step_r = min(seg_d - s, (dash_len - cyc) if cyc < dash_len else (dash_len + gap_len - cyc))
                if cyc < dash_len and step_r > 0.5:
                    f0 = s / seg_d
                    f1 = (s + step_r) / seg_d
                    odr.line([(x0 + f0 * (x1 - x0), y0 + f0 * (y1 - y0)),
                              (x0 + f1 * (x1 - x0), y0 + f1 * (y1 - y0))],
                             fill=(c_col[0], c_col[1], c_col[2], 255), width=max(2, rw // 3))
                s += max(0.5, step_r)
            dist_acc += seg_d

        if rt.get("origin_glow", True):
            ox, oy = px_pts[0]
            nr = rw * 0.95
            hdr.ellipse([ox - nr * 3.4, oy - nr * 3.4, ox + nr * 3.4, oy + nr * 3.4], fill=(255, 218, 95))
            cdr.ellipse([ox - nr * 1.5, oy - nr * 1.5, ox + nr * 1.5, oy + nr * 1.5], fill=(255, 250, 220))
            odr.ellipse([ox - nr * 1.05, oy - nr * 1.05, ox + nr * 1.05, oy + nr * 1.05], fill=(255, 252, 235, 255))
            odr.ellipse([ox - nr * 0.42, oy - nr * 0.42, ox + nr * 0.42, oy + nr * 0.42], fill=(14, 12, 10, 255))
        drawn_any = True

    if not drawn_any:
        return None, None

    ov_t = torch.from_numpy(np.asarray(ov_im, dtype=np.float32) / 255.0).to(_DEVICE)
    core_t = torch.from_numpy(np.asarray(core_im, dtype=np.float32) / 255.0).to(_DEVICE).permute(2, 0, 1).unsqueeze(0)
    halo_t = torch.from_numpy(np.asarray(halo_im, dtype=np.float32) / 255.0).to(_DEVICE).permute(2, 0, 1).unsqueeze(0)
    b_tight = _t_gaussian_blur(halo_t, 3.0)
    b_mid = _t_gaussian_blur(halo_t, 10.5)
    b_wide = _t_gaussian_blur(halo_t, 24.0)
    bloom = core_t * 1.35 + b_tight * 1.05 + b_mid * 0.78 + b_wide * 0.46
    return ov_t, bloom[0].permute(1, 2, 0)


# ==============================================================================
# 6. VOLUMETRIC 3D CUMULUS CLOUD GENERATOR (WORLEY + FBM + DIRECTIONAL LIGHTING)
# ==============================================================================
@lru_cache(maxsize=48)
def _build_cloud_volume_gpu(size: int = 512, seed: int = 42, storm_mode: bool = False) -> Tuple["torch.Tensor", "torch.Tensor"]:
    """
    Generate reusable 2D billowing cumulus cloud density + top-lit RGBA sprite (C, H, W)
    with directional warm sunlight on upper-west puffs and cool slate shadow on lower-east undersides.
    """
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32) / float(size)

    # Multi-octave fBM
    fbm = np.zeros((size, size), dtype=np.float32)
    amp, freq = 0.55, 5.0
    for _ in range(5):
        g = max(4, int(freq))
        noise = rng.random((g, g)).astype(np.float32)
        up = np.asarray(Image.fromarray((noise * 255).astype(np.uint8)).resize((size, size), Image.Resampling.BICUBIC), dtype=np.float32) / 255.0
        fbm += amp * up
        amp *= 0.52
        freq *= 2.05
    fbm = (fbm - fbm.min()) / (fbm.max() - fbm.min() + 1e-6)

    # Organic Domain-Warped Turbulent Cumulus fBM (ZERO geometric circles! Ref #1 & Ref #4!)
    def _make_fbm(octaves_list, s_off):
        r2 = np.random.default_rng(seed + s_off)
        acc = np.zeros((size, size), dtype=np.float32)
        tot_a = 0.0
        for freq_o, amp_o in octaves_list:
            g = max(3, int(freq_o))
            ns = r2.random((g, g)).astype(np.float32)
            up = np.asarray(Image.fromarray((ns * 255).astype(np.uint8)).resize((size, size), Image.Resampling.BICUBIC), dtype=np.float32) / 255.0
            acc += amp_o * up
            tot_a += amp_o
        acc /= max(1e-6, tot_a)
        return (acc - acc.min()) / (acc.max() - acc.min() + 1e-6)

    # Secondary domain-warp displacement for organic turbulent billowing edges
    wx = (_make_fbm([(4, 0.65), (9, 0.35)], 17) - 0.5) * (0.14 if storm_mode else 0.22)
    wy = (_make_fbm([(4, 0.65), (9, 0.35)], 31) - 0.5) * (0.14 if storm_mode else 0.22)
    # Fine multi-octave cauliflower detail noise
    turb = _make_fbm([(5, 0.40), (11, 0.28), (22, 0.18), (44, 0.10), (84, 0.05)], 53)
    # Soft organic cluster backbone (Gaussian clouds warped by turbulence — NO circular rims!)
    cluster = np.zeros((size, size), dtype=np.float32)
    n_blobs = 18 if storm_mode else 12
    for _ in range(n_blobs):
        sp = 0.15 if storm_mode else 0.20
        px = float(np.clip(rng.normal(0.5, sp), 0.20, 0.80))
        py = float(np.clip(rng.normal(0.5, sp), 0.20, 0.80))
        rx = float(rng.uniform(0.09, 0.22))
        ry = float(rng.uniform(0.09, 0.22))
        d2 = (((xx + wx) - px) / rx) ** 2 + (((yy + wy) - py) / ry) ** 2
        cluster += np.exp(-d2 * 1.45) * float(rng.uniform(0.45, 1.0))
    cluster = cluster / (cluster.max() + 1e-6)

    rad_env = np.clip(1.0 - np.hypot((xx - 0.5) * 2.15, (yy - 0.5) * 2.15), 0.0, 1.0) ** 0.75
    # Combine warped cluster backbone + fine billowing turbulence
    raw_d = (cluster * (0.68 if storm_mode else 0.62) + turb * (0.58 if storm_mode else 0.54) - (0.46 if storm_mode else 0.54)) * rad_env
    if storm_mode:
        alpha = np.clip(raw_d * 3.8, 0.0, 1.0) ** 0.72
        height_c = np.clip(cluster * 0.75 + turb * 0.85, 0.0, 1.6) * (alpha ** 0.45)
    else:
        alpha = np.clip(raw_d * 2.9, 0.0, 1.0) ** 1.15
        height_c = np.clip(cluster * 0.65 + turb * 0.65, 0.0, 1.4) * (alpha ** 0.5)

    # Rich 3D volumetric directional lighting + warm-ivory tops & cool shadowed undersides
    gy_c, gx_c = np.gradient(height_c * (18.0 if storm_mode else 9.0))
    nz = np.ones_like(gx_c)
    inv_l = 1.0 / np.sqrt(gx_c ** 2 + gy_c ** 2 + nz ** 2 + 1e-6)
    nx, ny, nz = -gx_c * inv_l, -gy_c * inv_l, nz * inv_l
    lx, ly, lz = -0.70, -0.45, 0.55
    ndotl = np.clip(nx * lx + ny * ly + nz * lz, 0.0, 1.0)
    # Multi-scale self-shadowing (crevices darker, sunlit crown brighter!)
    sm_h = np.asarray(Image.fromarray((np.clip(height_c / 1.5, 0, 1) * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(9)), dtype=np.float32) / 255.0 * 1.5
    self_ao = np.clip(0.58 + (height_c - sm_h) * 1.95 + height_c * 0.22, 0.18, 1.25)
    if storm_mode:
        # Warm golden-ivory sunlit cauliflower tops (#FFF5E8) vs deep dramatic warm-slate undersides (#3C3842)
        lit = np.clip((0.18 + 0.90 * ndotl) * self_ao, 0.0, 1.08)
        r = np.clip(0.28 + (1.02 - 0.28) * lit, 0.0, 1.0)
        g = np.clip(0.26 + (0.97 - 0.26) * lit, 0.0, 1.0)
        b = np.clip(0.30 + (0.91 - 0.30) * lit, 0.0, 1.0)
    else:
        # Pure airy sunlit snow-white desert clouds (#FFFFFF) with gentle soft cool shadows
        lit = np.clip(0.62 + 0.52 * ndotl + 0.22 * (height_c - sm_h), 0.0, 1.08)
        r = np.clip(0.76 + (1.04 - 0.76) * lit, 0.0, 1.0)
        g = np.clip(0.79 + (1.03 - 0.79) * lit, 0.0, 1.0)
        b = np.clip(0.84 + (1.02 - 0.84) * lit, 0.0, 1.0)

    rgba = np.stack([r, g, b, alpha], axis=0).astype(np.float32)  # (4, S, S)
    dens_t = torch.from_numpy(alpha[None, None, :, :]).to(_DEVICE)
    rgba_t = torch.from_numpy(rgba[None, :, :, :]).to(_DEVICE)
    return rgba_t, dens_t


# ==============================================================================
# 7. CACHED REGION PBR ATLAS (COMPUTED ONCE -> 20+ FPS 3D CAMERA RENDERING!)
# ==============================================================================
class ReliefRegionAtlas:
    """Holds baked GPU PBR terrain, DEM heightfield, water mask, and cartography for one region."""

    def __init__(
        self,
        mx0: float, mx1: float, my0: float, my1: float,
        atlas_size: int = 2048,
        sun_az: float = 285.0,
        sun_alt: float = 20.0,
        relief_exag: float = 11.0,
        city_lights_strength: float = 1.15,
        style: str = "relief_3d_golden",
        show_labels: bool = True,
        show_borders: bool = True,
        custom_cities: Optional[List[Dict[str, Any]]] = None,
        allow_online: bool = True,
    ):
        self.mx0, self.mx1, self.my0, self.my1 = mx0, mx1, my0, my1
        self.W = self.H = int(atlas_size)
        self.sun_az = float(sun_az)
        self.sun_alt = float(sun_alt)
        self.relief_exag = float(relief_exag)
        self.style = style

        center_lat = float(my_to_lat((my0 + my1) * 0.5))
        span_deg = max(2.0, abs(float(mx_to_lon(mx1) - mx_to_lon(mx0))))
        z_dem = 6 if span_deg > 22 else (7 if span_deg > 9 else 8)
        z_sat = 6 if span_deg > 18 else 7

        # 1. Fetch / Fallback DEM (meters)
        dem_np, dem_cov = _stitch_mercator_tiles("dem", mx0, mx1, my0, my1, z_dem, self.W, self.H, allow_online=allow_online)
        if dem_np is None or dem_cov < 0.5:
            topo = _load_global_equirect("earth_topology.png")
            if topo is not None:
                topo_s = _sample_equirect_to_mercator(topo, mx0, mx1, my0, my1, self.W, self.H)
                dem_fb = topo_s * 5500.0
                dem_np = dem_fb if dem_np is None else np.where(np.abs(dem_np) < 1e-3, dem_fb, dem_np)
            elif dem_np is None:
                dem_np = np.zeros((self.H, self.W), dtype=np.float32)

        # 2. Fetch / Fallback Satellite Albedo (exact geo-crop!)
        sat_np, sat_cov = _stitch_mercator_tiles("sat", mx0, mx1, my0, my1, z_sat, self.W, self.H, allow_online=allow_online)
        eq_color = _load_global_equirect("earth_color.jpg")
        eq_crop = _sample_equirect_to_mercator(eq_color, mx0, mx1, my0, my1, self.W, self.H) if eq_color is not None else None
        if sat_np is not None and sat_cov >= 0.85:
            # Blend 82% crisp Esri satellite + 18% smooth Blue Marble biome balance (avoids tile seam contrast jumps!)
            albedo_np = sat_np * 0.90 + (eq_crop if eq_crop is not None else sat_np) * 0.10
        elif eq_crop is not None:
            albedo_np = eq_crop
        else:
            albedo_np = np.full((self.H, self.W, 3), [0.72, 0.58, 0.42], dtype=np.float32)

        # 3. Exact Polygon Coastline Mask + Cartography Overlay
        land_poly, carto_im = _rasterize_land_borders_and_labels(
            mx0, mx1, my0, my1, self.W, self.H, span_deg=span_deg,
            show_labels=show_labels, show_borders=show_borders, show_ocean_grid=True,
            custom_cities=custom_cities,
        )
        # Water is strictly outside Natural Earth land polygons (protects Qattara / Dead Sea / Afar land basins!)
        water_mask_np = np.clip(1.0 - land_poly, 0.0, 1.0)

        # 4. Rich Ocean Bathymetry (Prussian deep -> coastal cerulean teal, matching Ref #1-#5!)
        ocean_tile, oc_cov = _stitch_mercator_tiles("ocean", mx0, mx1, my0, my1, min(6, z_sat), self.W, self.H, allow_online=allow_online)
        depth_norm = np.clip(-dem_np / 3200.0, 0.0, 1.0)
        # Coastal shallow turquoise shelf
        coast_prox = np.asarray(Image.fromarray((land_poly * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(12)), dtype=np.float32) / 255.0
        shallow = np.clip((1.0 - depth_norm) * 0.55 + coast_prox * 0.65, 0.0, 1.0)
        oc_r = 0.045 + shallow * 0.095
        oc_g = 0.185 + shallow * 0.245
        oc_b = 0.315 + shallow * 0.275
        ocean_proc = np.stack([oc_r, oc_g, oc_b], axis=2).astype(np.float32)
        if ocean_tile is not None and oc_cov >= 0.8:
            # Blend procedural deep Prussian teal with subtle real Esri bathymetric shading
            oc_lum = 0.299 * ocean_tile[:, :, 0] + 0.587 * ocean_tile[:, :, 1] + 0.114 * ocean_tile[:, :, 2]
            bathy_mod = np.clip(0.75 + (oc_lum - oc_lum.mean()) * 0.85, 0.55, 1.25)[:, :, None]
            ocean_np = np.clip(ocean_proc * bathy_mod, 0.0, 1.0)
        else:
            ocean_np = ocean_proc

        # 5. Real Geo-Cropped NASA VIIRS Night Lights (assets/earth/earth_night.jpg)
        #    High-pass + strict threshold eliminates Blue/Black Marble ambient land tint completely
        #    so ONLY real glowing cities (Cairo/Delta, Jeddah, Yanbu, Tel Aviv, Milan) sparkle!
        eq_night = _load_global_equirect("earth_night.jpg")
        if eq_night is not None and city_lights_strength > 0.01:
            night_crop = _sample_equirect_to_mercator(eq_night, mx0, mx1, my0, my1, self.W, self.H)
            # Warm city light signal (R+G high, minus any cool blue ocean/land tint)
            n_warm = np.clip(0.60 * night_crop[:, :, 0] + 0.40 * night_crop[:, :, 1] - 0.46 * night_crop[:, :, 2], 0.0, 1.0)
            n_max = np.max(night_crop, axis=2)
            n_sig = np.maximum(n_warm * 1.45, np.clip((n_max - 0.32) / 0.68, 0.0, 1.0))
            night_lum = np.clip((n_sig - 0.16) / 0.84, 0.0, 1.0) ** 1.55 * land_poly
        else:
            night_lum = np.zeros((self.H, self.W), dtype=np.float32)

        # 6. Upload to GPU & Bake PBR Shaded Terrain Atlas!
        dev = _DEVICE
        dem_t = torch.from_numpy(dem_np).to(dev)
        albedo_t = torch.from_numpy(albedo_np).to(dev)
        ocean_t = torch.from_numpy(ocean_np).to(dev)
        wmask_t = torch.from_numpy(water_mask_np).to(dev)
        land_t = 1.0 - wmask_t

        # Exact meters per atlas pixel
        world_m = 40075016.686 * max(0.18, math.cos(math.radians(center_lat)))
        mpp = max(25.0, world_m * (mx1 - mx0) / float(self.W))

        # Sculptural elevation (clamp ocean to 0 so seabed doesn't spike coastlines)
        elev_land = torch.clamp(dem_t, min=0.0) * land_t
        # Mild denoising of DEM step quantization while preserving sharp ridges
        elev_smooth = _t_gaussian_blur(elev_land.unsqueeze(0).unsqueeze(0), 0.7)[0, 0]

        # Horn/Sobel 3D normals on GPU
        dz_dy = (torch.roll(elev_smooth, -1, dims=0) - torch.roll(elev_smooth, 1, dims=0)) / (2.0 * mpp)
        dz_dx = (torch.roll(elev_smooth, -1, dims=1) - torch.roll(elev_smooth, 1, dims=1)) / (2.0 * mpp)
        # Note: +y goes South, so normal_y = +dz_dy
        nx = -dz_dx * self.relief_exag
        ny = -dz_dy * self.relief_exag
        nz = torch.ones_like(nx)
        inv_len = torch.rsqrt(nx * nx + ny * ny + nz * nz + 1e-8)
        nx, ny, nz = nx * inv_len, ny * inv_len, nz * inv_len

        # Golden-hour directional sunlight vector
        az_r = math.radians(self.sun_az)
        alt_r = math.radians(self.sun_alt)
        lx = math.cos(alt_r) * math.sin(az_r)
        ly = -math.cos(alt_r) * math.cos(az_r)
        lz = math.sin(alt_r)

        ndotl = torch.clamp(nx * lx + ny * ly + nz * lz, 0.0, 1.0)
        # Slight wrap-diffuse for creamy realistic terrain falloff
        diffuse = torch.clamp((nx * lx + ny * ly + nz * lz + 0.14) / 1.14, 0.0, 1.0)

        # 44-step GPU ray-marched cast mountain shadows!
        cast_sh = _gpu_raymarched_shadows(elev_smooth, self.sun_az, self.sun_alt, mpp, self.relief_exag, steps=44)

        # 3-scale GPU cavity ambient occlusion
        e4 = elev_smooth.unsqueeze(0).unsqueeze(0)
        b_f = _t_gaussian_blur(e4, 2.5)[0, 0]
        b_m = _t_gaussian_blur(e4, 10.0)[0, 0]
        b_b = _t_gaussian_blur(e4, 30.0)[0, 0]
        d_f = elev_smooth - b_f
        d_m = elev_smooth - b_m
        d_b = elev_smooth - b_b
        s_f = torch.quantile(torch.abs(d_f).flatten()[::16], 0.96) + 1.0
        s_m = torch.quantile(torch.abs(d_m).flatten()[::16], 0.96) + 1.0
        s_b = torch.quantile(torch.abs(d_b).flatten()[::16], 0.96) + 1.0
        cavity = 0.36 * (d_f / s_f) + 0.40 * (d_m / s_m) + 0.24 * (d_b / s_b)
        ao = torch.clamp(1.0 + cavity * 0.44, 0.42, 1.38)

        # Enhance land biome contrast: warm rich Sahara ochre/terracotta while PRESERVING deep lush emerald greens!
        albedo_l = albedo_t.clone()
        if style != "arctic_investigative":
            r_c, g_c, b_c = albedo_l[:, :, 0], albedo_l[:, :, 1], albedo_l[:, :, 2]
            veg_mask = torch.clamp((g_c - r_c * 0.92) * 6.5 + (g_c - b_c) * 1.4, 0.0, 1.0)
            albedo_l[:, :, 0] = torch.clamp(r_c * (0.98 - 0.14 * veg_mask) + 0.015 * (1.0 - veg_mask), 0.0, 1.0)
            albedo_l[:, :, 1] = torch.clamp(g_c * (0.89 + 0.16 * veg_mask), 0.0, 1.0)
            albedo_l[:, :, 2] = torch.clamp(b_c * (0.76 - 0.12 * veg_mask), 0.0, 1.0)
            gray_a = albedo_l.mean(dim=2, keepdim=True)
            albedo_l = torch.clamp(gray_a + (albedo_l - gray_a) * 1.38, 0.0, 1.0)

        sun_vis = 1.0 - cast_sh * 0.86
        sun_col = torch.tensor([1.08, 0.87, 0.62], device=dev).view(1, 1, 3)
        sky_col = torch.tensor([0.17, 0.23, 0.35], device=dev).view(1, 1, 3)
        lit_land = albedo_l * (sky_col * (0.55 + 0.45 * ao.unsqueeze(2)) + sun_col * (diffuse * sun_vis).unsqueeze(2) * (0.48 + 0.72 * ao.unsqueeze(2)))

        hx, hy, hz = lx, ly, lz + 1.0
        hl = math.sqrt(hx * hx + hy * hy + hz * hz)
        ndoth = torch.clamp(nx * (hx / hl) + ny * (hy / hl) + nz * (hz / hl), 0.0, 1.0)
        ridge_spec = (ndoth ** 15.0) * sun_vis * torch.clamp(elev_smooth / 550.0, 0.0, 1.0)
        lit_land = lit_land + ridge_spec.unsqueeze(2) * torch.tensor([0.38, 0.30, 0.18], device=dev).view(1, 1, 3)

        coast_sh = _gpu_raymarched_shadows(elev_smooth + land_t * 42.0, self.sun_az, self.sun_alt, mpp, self.relief_exag * 0.58, steps=14)
        coast_edge = torch.clamp(land_t * (1.0 - land_t) * 4.0, 0.0, 1.0)
        ocean_shaded = ocean_t * (1.0 - coast_sh.unsqueeze(2) * 0.45 * wmask_t.unsqueeze(2))

        base_rgb = lit_land * land_t.unsqueeze(2) + ocean_shaded * wmask_t.unsqueeze(2)
        base_rgb = base_rgb * (1.0 - coast_edge.unsqueeze(2) * 0.45)

        # Add Sparkling Golden-Hour NASA VIIRS City Lights onto terrain BEFORE labels!
        if city_lights_strength > 0.01:
            nl_raw = torch.from_numpy(night_lum).to(dev)
            nl_t = nl_raw.unsqueeze(0).unsqueeze(0)
            nl_pin = torch.pow(torch.clamp(nl_raw, 0.0, 1.0), 0.68)
            nl_tight = _t_gaussian_blur(nl_t, 1.4)[0, 0]
            nl_wide = _t_gaussian_blur(nl_t, 7.5)[0, 0]
            glow_pin = torch.tensor([1.65, 1.42, 0.84], device=dev).view(1, 1, 3)
            glow_core = torch.tensor([1.45, 1.10, 0.44], device=dev).view(1, 1, 3)
            glow_aura = torch.tensor([1.15, 0.68, 0.14], device=dev).view(1, 1, 3)
            base_rgb = base_rgb + (
                nl_pin.unsqueeze(2) * glow_pin * 1.25
                + nl_tight.unsqueeze(2) * glow_core * 1.15
                + nl_wide.unsqueeze(2) * glow_aura * 0.65
            ) * float(city_lights_strength)

        # Composite crisp engraved editorial cartography (borders, ocean grid, serif labels) cleanly ON TOP!
        carto_np = np.asarray(carto_im, dtype=np.float32) / 255.0
        carto_t = torch.from_numpy(carto_np).to(dev)
        c_a = carto_t[:, :, 3:4]
        base_rgb = base_rgb * (1.0 - c_a) + carto_t[:, :, :3] * c_a

        # Store persistent GPU buffers for ultra-fast per-frame 3D projection!
        self.base_rgb_t = torch.clamp(base_rgb, 0.0, 2.0)  # (H, W, 3) HDR
        self.height_norm_t = torch.clamp(elev_smooth / 4500.0, 0.0, 1.5)  # normalized height for 3D POM
        self.water_mask_t = wmask_t  # (H, W)
        self.mpp = mpp
        self.span_deg = span_deg


# ==============================================================================
# 8. TRUE 3D CAMERA + POM + VOLUMETRIC CLOUDS + TILT-SHIFT DOF ENGINE
# ==============================================================================
class Relief3DMapEngine:
    """Global LRU-cached CinemaMap V10 GPU 3D Relief Renderer."""

    def __init__(self, max_cached_atlases: int = 4):
        self._atlases: Dict[str, ReliefRegionAtlas] = {}
        self._order: List[str] = []
        self._max_atlases = max_cached_atlases

    def _get_or_build_atlas(
        self,
        cx_lon: float, cy_lat: float, span_deg: float,
        sun_az: float, sun_alt: float, relief_exag: float,
        city_lights: float, style: str, show_labels: bool, show_borders: bool,
        custom_cities: Optional[List[Dict[str, Any]]], allow_online: bool,
        atlas_size: int = 2048,
    ) -> ReliefRegionAtlas:
        # Quantize region anchor so smooth camera pans/zooms/tilts REUSE the exact same GPU atlas!
        q_span = max(6.0, round(span_deg * 2.2 / 4.0) * 4.0)
        q_lon = round(cx_lon / max(2.0, q_span * 0.18)) * max(2.0, q_span * 0.18)
        q_lat = round(cy_lat / max(2.0, q_span * 0.18)) * max(2.0, q_span * 0.18)
        c_key = json.dumps(custom_cities or [], sort_keys=True)
        key = f"{q_lon:.1f}|{q_lat:.1f}|{q_span:.1f}|{sun_az:.0f}|{sun_alt:.0f}|{relief_exag:.1f}|{city_lights:.2f}|{style}|{show_labels}|{show_borders}|{atlas_size}|{hash(c_key)}"

        # Also check if any existing cached atlas generously contains our current camera frustum
        c_mx, c_my = lon_to_mx(cx_lon), lat_to_my(cy_lat)
        half_need = (span_deg / 360.0) * 0.72
        for k, atl in self._atlases.items():
            if k.split("|", 3)[3] == key.split("|", 3)[3]:
                if (atl.mx0 + half_need * 0.35 <= c_mx - half_need and atl.mx1 - half_need * 0.35 >= c_mx + half_need
                        and atl.my0 + half_need * 0.35 <= c_my - half_need and atl.my1 - half_need * 0.35 >= c_my + half_need
                        and (atl.mx1 - atl.mx0) <= (span_deg / 360.0) * 4.2):
                    return atl

        if key in self._atlases:
            return self._atlases[key]

        # Extra-generous oblique-safe padded Mercator box (wider Northward for 56-deg horizon!)
        half_m = min(0.48, (span_deg / 360.0) * 1.75)
        mx0 = max(0.001, c_mx - half_m)
        mx1 = min(0.999, c_mx + half_m)
        my0 = max(0.015, c_my - half_m * 1.25)
        my1 = min(0.985, c_my + half_m * 0.85)

        atlas = ReliefRegionAtlas(
            mx0, mx1, my0, my1,
            atlas_size=atlas_size,
            sun_az=sun_az, sun_alt=sun_alt, relief_exag=relief_exag,
            city_lights_strength=city_lights, style=style,
            show_labels=show_labels, show_borders=show_borders,
            custom_cities=custom_cities, allow_online=allow_online,
        )
        self._atlases[key] = atlas
        self._order.append(key)
        while len(self._order) > self._max_atlases:
            old_k = self._order.pop(0)
            self._atlases.pop(old_k, None)
            if _HAS_TORCH and torch.cuda.is_available():
                torch.cuda.empty_cache()
        return atlas

    def render_frame(
        self,
        W: int,
        H: int,
        cx_lon: float,
        cy_lat: float,
        span_deg: float,
        pitch_deg: float = 42.0,
        yaw_deg: float = 0.0,
        fov_deg: float = 36.0,
        sun_az: float = 285.0,
        sun_alt: float = 20.0,
        relief_exag: float = 11.0,
        city_lights: float = 1.15,
        style: str = "relief_3d_golden",
        clouds: bool = True,
        cloud_opacity: float = 0.88,
        storm_clouds: Optional[Dict[str, Any]] = None,
        glow_rivers: Optional[List[Dict[str, Any]]] = None,
        glow_routes: Optional[List[Dict[str, Any]]] = None,
        cities: Optional[List[Dict[str, Any]]] = None,
        show_labels: bool = True,
        show_borders: bool = True,
        dof_strength: float = 0.72,
        haze_strength: float = 0.42,
        vignette_strength: float = 0.26,
        t: float = 0.0,
        allow_online: bool = True,
        atlas_size: int = 2048,
    ) -> Image.Image:
        """Render a single 1920x1080 3D Relief CinemaMap V10 frame on GPU."""
        if not _HAS_TORCH:
            raise RuntimeError("PyTorch required for Relief3DMapEngine")

        dev = _DEVICE
        atlas = self._get_or_build_atlas(
            cx_lon, cy_lat, span_deg, sun_az, sun_alt, relief_exag,
            city_lights, style, show_labels, show_borders, cities, allow_online, atlas_size=atlas_size,
        )

        # 1. Composite per-frame animated glowing rivers & golden dashed routes into atlas texture
        tex_rgb = atlas.base_rgb_t
        vec_ov, vec_bloom = _render_glow_vectors_gpu(
            atlas.W, atlas.H, atlas.mx0, atlas.mx1, atlas.my0, atlas.my1,
            glow_rivers=glow_rivers, glow_routes=glow_routes, t=t,
        )
        if vec_bloom is not None:
            tex_rgb = tex_rgb + vec_bloom
        if vec_ov is not None:
            va = vec_ov[:, :, 3:4]
            tex_rgb = tex_rgb * (1.0 - va) + vec_ov[:, :, :3] * va

        # 2. Compute 3D Pinhole Camera Rays in Normalized Mercator World Space (x=East, y=South, z=Up)
        c_mx = lon_to_mx(cx_lon)
        c_my = lat_to_my(cy_lat)
        # World units scaled so horizontal visible width at target = span_mx
        span_mx = max(0.005, float(span_deg) / 360.0)
        aspect = float(W) / float(H)
        fov_y = math.radians(max(18.0, min(65.0, float(fov_deg))))
        tan_half_y = math.tan(fov_y * 0.5)
        tan_half_x = tan_half_y * aspect

        # Distance from camera to look-at target so horizontal span matches span_mx
        cam_dist = (span_mx * 0.5) / max(1e-4, tan_half_x)
        pitch = math.radians(max(0.5, min(62.0, float(pitch_deg))))
        yaw = math.radians(float(yaw_deg))

        # Camera sits South of target (+y in Mercator), rotated by yaw, elevated at z = cam_dist*cos(pitch)
        fwd_x = math.sin(pitch) * math.sin(yaw)
        fwd_y = -math.sin(pitch) * math.cos(yaw)
        fwd_z = -math.cos(pitch)

        cam_x = c_mx - fwd_x * cam_dist
        cam_y = c_my - fwd_y * cam_dist
        cam_z = -fwd_z * cam_dist  # positive altitude above terrain plane z=0

        # Camera basis (Right, Up, Forward)
        # Mercator world is left-handed (+x East, +y South, +z Up):
        # world_up x fwd points EAST (+x when yaw=0); fwd x right points NORTH-UP (-y, +z)!
        world_up = np.array([0.0, 0.0, 1.0], dtype=np.float64)
        fwd = np.array([fwd_x, fwd_y, fwd_z], dtype=np.float64)
        right = np.cross(world_up, fwd)
        rn = np.linalg.norm(right)
        if rn < 1e-6:
            right = np.array([math.cos(yaw), math.sin(yaw), 0.0], dtype=np.float64)
        else:
            right /= rn
        up = np.cross(fwd, right)

        # Build screen ray grid on GPU (H, W)
        sy = torch.linspace(1.0, -1.0, H, device=dev, dtype=torch.float32) * tan_half_y
        sx = torch.linspace(-1.0, 1.0, W, device=dev, dtype=torch.float32) * tan_half_x
        gy, gx = torch.meshgrid(sy, sx, indexing="ij")

        rd_x = float(fwd[0]) + gx * float(right[0]) + gy * float(up[0])
        rd_y = float(fwd[1]) + gx * float(right[1]) + gy * float(up[1])
        rd_z = float(fwd[2]) + gx * float(right[2]) + gy * float(up[2])
        inv_rd = torch.rsqrt(rd_x * rd_x + rd_y * rd_y + rd_z * rd_z + 1e-8)
        rd_x, rd_y, rd_z = rd_x * inv_rd, rd_y * inv_rd, rd_z * inv_rd

        # Ray-plane intersection with base terrain plane z = 0
        sky_mask = (rd_z >= -0.025).to(torch.float32)
        safe_rdz = torch.clamp(rd_z, max=-0.025)
        t_hit = -cam_z / safe_rdz  # positive distance along ray
        hit_x = cam_x + rd_x * t_hit
        hit_y = cam_y + rd_y * t_hit

        # 3. 6-Step GPU Parallax Occlusion Mapping (POM) for TRUE 3D Mountain Relief Displacement!
        # Scale physical elevation height into Mercator world Z units (sculptural diorama height)
        h_scale = span_mx * 0.042 * (relief_exag / 11.0)
        h_4d = atlas.height_norm_t.unsqueeze(0).unsqueeze(0)
        aw_m = max(1e-6, atlas.mx1 - atlas.mx0)
        ah_m = max(1e-6, atlas.my1 - atlas.my0)

        def _world_to_grid(wx: "torch.Tensor", wy: "torch.Tensor") -> "torch.Tensor":
            u = ((wx - atlas.mx0) / aw_m) * 2.0 - 1.0
            v = ((wy - atlas.my0) / ah_m) * 2.0 - 1.0
            return torch.stack([u, v], dim=-1).unsqueeze(0)

        # Iterative heightfield intersection refinement
        cur_x, cur_y = hit_x, hit_y
        for _ in range(6):
            g_uv = _world_to_grid(cur_x, cur_y)
            h_val = F.grid_sample(h_4d, g_uv, mode="bilinear", padding_mode="border", align_corners=True)[0, 0] * h_scale
            t_adj = (h_val - cam_z) / safe_rdz
            cur_x = cam_x + rd_x * t_adj
            cur_y = cam_y + rd_y * t_adj

        final_grid = _world_to_grid(cur_x, cur_y)
        tex_4d = tex_rgb.permute(2, 0, 1).unsqueeze(0)
        frame = F.grid_sample(tex_4d, final_grid, mode="bilinear", padding_mode="border", align_corners=True)[0].permute(1, 2, 0)
        wmask_s = F.grid_sample(atlas.water_mask_t.unsqueeze(0).unsqueeze(0), final_grid, mode="bilinear", padding_mode="border", align_corners=True)[0, 0]

        # 4. Dynamic Glossy Horizon Ocean Fresnel Sky Reflection & Golden Sun-Glint (Ref #2!)
        cos_theta = torch.clamp(-rd_z, 0.0, 1.0)
        fresnel = ((1.0 - cos_theta) ** 2.15) * wmask_s
        az_r = math.radians(sun_az)
        alt_r = math.radians(sun_alt)
        slx = math.cos(alt_r) * math.sin(az_r)
        sly = -math.cos(alt_r) * math.cos(az_r)
        slz = math.sin(alt_r)
        dot_vr = torch.clamp((-rd_x) * (-slx) + (-rd_y) * (-sly) + (-rd_z) * slz, 0.0, 1.0)
        sun_glint = (dot_vr ** 9.0) * wmask_s * (0.25 + 0.75 * fresnel)
        sky_refl_col = torch.tensor([0.82, 0.89, 0.95], device=dev).view(1, 1, 3)
        glint_col = torch.tensor([1.15, 0.98, 0.74], device=dev).view(1, 1, 3)
        refl_w = torch.clamp(fresnel * 0.78, 0.0, 0.82).unsqueeze(2)
        frame = frame * (1.0 - refl_w) + sky_refl_col * (refl_w * 1.05) + glint_col * (sun_glint.unsqueeze(2) * 0.48)

        # 5. Volumetric 3D Parallax Clouds + Cast Terrain Shadows (+ Optional Storm Rain & Lightning!)
        cloud_instances: List[Dict[str, Any]] = []
        if clouds:
            # Scattered natural cumulus clouds across the scene (drifting gently with t)
            drift_x = t * span_mx * 0.0055
            drift_y = t * span_mx * 0.0018
            base_seeds = [
                (-0.42, -0.18, 0.34, 0.020, 0.72, 11, False),
                ( 0.38, -0.26, 0.42, 0.024, 0.80, 17, False),
                ( 0.46,  0.04, 0.30, 0.022, 0.74, 23, False),
                (-0.34,  0.22, 0.28, 0.019, 0.65, 31, False),
                ( 0.24, -0.44, 0.46, 0.026, 0.78, 37, False),
            ]
            for ox, oy, sc, alt, op, sd, is_st in base_seeds:
                cloud_instances.append({
                    "cx": c_mx + ox * span_mx + drift_x,
                    "cy": c_my + oy * span_mx + drift_y,
                    "size": sc * span_mx,
                    "z": alt * span_mx,
                    "opacity": op * float(cloud_opacity),
                    "seed": sd,
                    "storm": is_st,
                })

        if storm_clouds:
            # Towering multi-slice convective 3D storm columns (Reference #4 & peta.mp4!)
            sc_list = storm_clouds if isinstance(storm_clouds, list) else [storm_clouds]
            for sc_cfg in sc_list:
                slon = float(sc_cfg.get("lon", cx_lon + span_deg * 0.12))
                slat = float(sc_cfg.get("lat", cy_lat - span_deg * 0.08))
                ssize = float(sc_cfg.get("size_deg", span_deg * 0.36)) / 360.0
                s_op = float(sc_cfg.get("opacity", 0.95))
                n_slices = int(sc_cfg.get("slices", 5))
                sd_base = int(sc_cfg.get("seed", 101))
                smx = lon_to_mx(slon) + t * span_mx * 0.0025
                smy = lat_to_my(slat) + t * span_mx * 0.001
                for k_sl in range(n_slices):
                    frac_z = (k_sl + 1) / float(n_slices)
                    cloud_instances.append({
                        "cx": smx + math.sin(k_sl * 1.9 + sd_base) * ssize * 0.09,
                        "cy": smy + math.cos(k_sl * 1.7 + sd_base) * ssize * 0.07,
                        "size": ssize * (0.96 - 0.22 * frac_z),
                        "z": span_mx * (0.022 + 0.072 * frac_z),
                        "opacity": s_op * (0.82 + 0.18 * frac_z),
                        "seed": sd_base + k_sl * 13,
                        "storm": True,
                        "rain": bool(sc_cfg.get("rain", False)) and (k_sl in (0, 1)),
                        "lightning": bool(sc_cfg.get("lightning", False)) and (k_sl == max(1, n_slices // 2)),
                        "lightning_times": sc_cfg.get("lightning_times", [4.2, 4.35]),
                    })

        # Pass 5A: Cast ALL Cloud Shadows onto the 3D Terrain Plane FIRST!
        if cloud_instances:
            total_cshadow = torch.zeros((H, W), device=dev, dtype=torch.float32)
            # Shadow offset vector on z=0 from sun vector
            sh_dx_unit = -slx / max(0.25, slz)
            sh_dy_unit = -sly / max(0.25, slz)
            for ci in cloud_instances:
                _, dens_t = _build_cloud_volume_gpu(384, seed=ci["seed"], storm_mode=ci["storm"])
                sh_cx = ci["cx"] + sh_dx_unit * ci["z"]
                sh_cy = ci["cy"] + sh_dy_unit * ci["z"]
                half_s = ci["size"] * 0.55
                u = ((cur_x - sh_cx) / max(1e-6, half_s))
                v = ((cur_y - sh_cy) / max(1e-6, half_s))
                g = torch.stack([u, v], dim=-1).unsqueeze(0)
                sh_s = F.grid_sample(dens_t, g, mode="bilinear", padding_mode="zeros", align_corners=True)[0, 0]
                total_cshadow = torch.maximum(total_cshadow, sh_s * ci["opacity"] * 0.68)
            total_cshadow = _t_gaussian_blur(total_cshadow.unsqueeze(0).unsqueeze(0), 2.5)[0, 0]
            frame = frame * (1.0 - total_cshadow.unsqueeze(2) * 0.72)

            # Pass 5B: Composite 3D Floating Cloud Layers sorted bottom -> top (TRUE 3D Parallax!)
            cloud_instances.sort(key=lambda c: c["z"])
            for ci in cloud_instances:
                z_c = ci["z"]
                if z_c >= cam_z * 0.92:
                    continue
                t_c = (z_c - cam_z) / safe_rdz
                cx_hit = cam_x + rd_x * t_c
                cy_hit = cam_y + rd_y * t_c
                half_s = ci["size"] * 0.5
                u = (cx_hit - ci["cx"]) / max(1e-6, half_s)
                v = (cy_hit - ci["cy"]) / max(1e-6, half_s)
                g = torch.stack([u, v], dim=-1).unsqueeze(0)

                # Optional subtle vertical storm rain streaks under lowest storm slice
                if ci.get("rain"):
                    rain_mask = torch.clamp(1.0 - torch.sqrt(u * u + v * v + 1e-6), 0.0, 1.0)
                    # Fine vertical streaks modulated by time t
                    stripe = torch.sin((u * 95.0 + v * 14.0) * math.pi) * torch.sin((v * 26.0 - t * 18.0) * math.pi)
                    rain_a = torch.clamp(stripe, 0.0, 1.0) * (rain_mask ** 1.6) * 0.24
                    rain_col = torch.tensor([0.78, 0.84, 0.90], device=dev).view(1, 1, 3)
                    frame = frame * (1.0 - rain_a.unsqueeze(2)) + rain_col * rain_a.unsqueeze(2)

                rgba_t, _ = _build_cloud_volume_gpu(384, seed=ci["seed"], storm_mode=ci["storm"])
                csamp = F.grid_sample(rgba_t, g, mode="bilinear", padding_mode="zeros", align_corners=True)[0]  # (4, H, W)
                c_rgb = csamp[:3].permute(1, 2, 0)
                c_a = torch.clamp(csamp[3] * ci["opacity"], 0.0, 0.98) * (1.0 - sky_mask)
                frame = frame * (1.0 - c_a.unsqueeze(2)) + c_rgb * c_a.unsqueeze(2)

                # Optional dramatic brief storm lightning flash inside cloud core (peta.mp4 00:11!)
                if ci.get("lightning"):
                    for lt_t in ci.get("lightning_times", []):
                        dt_l = abs(t - float(lt_t))
                        if dt_l < 0.14:
                            flash = (1.0 - dt_l / 0.14) ** 2
                            l_rad = torch.exp(-(u * u + v * v) * 9.0) * flash
                            frame = frame + l_rad.unsqueeze(2) * torch.tensor([1.15, 1.25, 1.45], device=dev).view(1, 1, 3)

        # 6. Atmospheric Aerial Perspective & Horizon Sky Blend
        rel_dist = t_hit / max(1e-6, cam_dist)
        haze_f = torch.clamp((rel_dist - 1.10) / 1.45, 0.0, 1.0) ** 1.35 * float(haze_strength) * (min(1.0, pitch_deg / 35.0))
        haze_col = torch.tensor([0.78, 0.84, 0.90], device=dev).view(1, 1, 3)
        frame = frame * (1.0 - haze_f.unsqueeze(2)) + haze_col * haze_f.unsqueeze(2)
        if sky_mask.sum() > 0:
            sky_grad = torch.tensor([0.72, 0.80, 0.88], device=dev).view(1, 1, 3)
            frame = frame * (1.0 - sky_mask.unsqueeze(2)) + sky_grad * sky_mask.unsqueeze(2)

        # 7. True Z-Depth Tilt-Shift Depth of Field (DoF) on GPU!
        if dof_strength > 0.02 and pitch_deg >= 12.0:
            coc = torch.clamp((torch.abs(rel_dist - 1.0) - 0.18) / 0.95, 0.0, 1.0) * float(dof_strength)
            # Also mild top-horizon & extreme bottom-edge miniature diorama defocus
            f4 = frame.permute(2, 0, 1).unsqueeze(0)
            blur_med = _t_gaussian_blur(f4, 3.2)[0].permute(1, 2, 0)
            blur_far = _t_gaussian_blur(f4, 9.5)[0].permute(1, 2, 0)
            w1 = torch.clamp(coc * 2.0, 0.0, 1.0).unsqueeze(2)
            w2 = torch.clamp((coc - 0.5) * 2.0, 0.0, 1.0).unsqueeze(2)
            frame = frame * (1.0 - w1) + blur_med * w1
            frame = frame * (1.0 - w2) + blur_far * w2

        # 8. ACES Filmic Tone Mapping + Warm Documentary Cinema Grade + Subtle Vignette
        x = torch.clamp(frame, min=0.0)
        aces = torch.clamp((x * (2.51 * x + 0.03)) / (x * (2.43 * x + 0.59) + 0.14), 0.0, 1.0)
        # Gentle sRGB-like lift & warmth
        aces = torch.pow(aces, 1.05)
        if vignette_strength > 0.01:
            vy = torch.linspace(-1.0, 1.0, H, device=dev)
            vx = torch.linspace(-1.0, 1.0, W, device=dev)
            vgy, vgx = torch.meshgrid(vy, vx, indexing="ij")
            vd = torch.clamp(torch.sqrt(vgx * vgx * 0.85 + vgy * vgy * 0.95), 0.0, 1.25)
            vig = 1.0 - float(vignette_strength) * torch.clamp((vd - 0.55) / 0.70, 0.0, 1.0) ** 1.8
            aces = aces * vig.unsqueeze(2)

        out_u8 = (torch.clamp(aces, 0.0, 1.0) * 255.0).to(torch.uint8).cpu().numpy()
        return Image.fromarray(out_u8, "RGB")


# Singleton GPU Engine Instance
_GLOBAL_RELIEF_ENGINE: Optional[Relief3DMapEngine] = None


def get_relief_3d_engine() -> Relief3DMapEngine:
    global _GLOBAL_RELIEF_ENGINE
    if _GLOBAL_RELIEF_ENGINE is None:
        _GLOBAL_RELIEF_ENGINE = Relief3DMapEngine(max_cached_atlases=4)
    return _GLOBAL_RELIEF_ENGINE
