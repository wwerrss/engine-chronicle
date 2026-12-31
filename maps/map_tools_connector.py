# -*- coding: utf-8 -*-
"""
maps/map_tools_connector.py — Shared Map Tools Connector for Map 2 (paperMap) & Map 5 (natgeoTerrain)
=====================================================================================================
Menghubungkan alat-alat peta (borders, cities, routes, ocean_currents, clouds, graticule, fly-to)
ke Map 2 (Dokumenter) dan Map 5 (Non-Dokumenter) tanpa duplikasi kode.
"""
from __future__ import annotations

import logging
import math
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw

logger = logging.getLogger(__name__)


def ease_in_out_cubic(u: float) -> float:
    x = max(0.0, min(1.0, float(u)))
    return 4.0 * x * x * x if x < 0.5 else 1.0 - ((-2.0 * x + 2.0) ** 3) / 2.0


def apply_fly_to_offset(cam, it: Dict[str, Any], t: float, t0: float, until: float) -> Tuple[float, float]:
    """Hitung offset kamera jika parameter fly-to (from_lon/from_lat -> to_lon/to_lat) diberikan."""
    if "from_lon" not in it or "to_lon" not in it:
        return 0.0, 0.0
    dur = max(0.1, until - t0)
    u = ease_in_out_cubic((t - t0) / dur)
    lon = float(it["from_lon"]) + (float(it["to_lon"]) - float(it["from_lon"])) * u
    lat = float(it.get("from_lat", 0.0)) + (float(it.get("to_lat", 0.0)) - float(it.get("from_lat", 0.0))) * u
    return lon - cam.cx, lat - cam.cy


def draw_graticule_overlay(
    img: Image.Image,
    cam,
    step_deg: float = 15.0,
    line_rgba: Tuple[int, int, int, int] = (90, 80, 68, 36),
) -> Image.Image:
    """Gambar garis grid lintang/bujur halus pada peta."""
    W, H = img.size
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dr = ImageDraw.Draw(overlay, "RGBA")

    lon_min = cam.cx - cam.hw
    lon_max = cam.cx + cam.hw
    start_lon = math.floor(lon_min / step_deg) * step_deg
    lon = start_lon
    while lon <= lon_max + step_deg:
        x, _ = cam.wxy(lon, cam.cy)
        if 0 <= x <= W:
            dr.line([(x, 0), (x, H)], fill=line_rgba, width=1)
        lon += step_deg

    lat_min = max(-80.0, cam.cy - cam.hh)
    lat_max = min(80.0, cam.cy + cam.hh)
    start_lat = math.floor(lat_min / step_deg) * step_deg
    lat = start_lat
    while lat <= lat_max + step_deg:
        _, y = cam.wxy(cam.cx, lat)
        if 0 <= y <= H:
            dr.line([(0, y), (W, y)], fill=line_rgba, width=1)
        lat += step_deg

    return Image.alpha_composite(img.convert("RGBA"), overlay)


def draw_country_borders(
    img: Image.Image,
    R,
    cam,
    border_rgba: Tuple[int, int, int, int] = (78, 66, 54, 115),
    width_px: int = 1,
) -> Image.Image:
    """Gambar batas negara dari R.world secara presisi mengikuti kamera."""
    world = getattr(R, "world", None)
    if world is None:
        return img
    W, H = img.size
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dr = ImageDraw.Draw(overlay, "RGBA")
    for pi in range(world.n_base):
        bb = world.bb[pi]
        off = 360.0 * round((cam.cx - 0.5 * (bb[0] + bb[2])) / 360.0)
        if bb[2] + off < cam.cx - cam.hw or bb[0] + off > cam.cx + cam.hw:
            continue
        if bb[3] < cam.cy - cam.hh or bb[1] > cam.cy + cam.hh:
            continue
        pts = cam.arr(world.ext[pi], off)
        if len(pts) >= 3:
            poly = [tuple(p) for p in pts]
            poly.append(poly[0])
            dr.line(poly, fill=border_rgba, width=max(1, width_px))
    return Image.alpha_composite(img.convert("RGBA"), overlay)


def draw_connected_cities(
    img: Image.Image,
    cam,
    cities: Any,
    accent_rgba: Tuple[int, int, int, int] = (185, 52, 42, 235),
    text_rgba: Tuple[int, int, int, int] = (42, 34, 28, 240),
    font=None,
) -> Image.Image:
    """Gambar pin kota strategis (dari parameter cities atau DEFAULT_LOCATIONS)."""
    if not cities:
        return img
    W, H = img.size
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dr = ImageDraw.Draw(overlay, "RGBA")

    items: List[Dict[str, Any]] = []
    if cities is True:
        try:
            from maps.geodata_manager import DEFAULT_LOCATIONS
            for loc in DEFAULT_LOCATIONS[:12]:
                items.append({"name": loc.name, "lon": loc.lon, "lat": loc.lat})
        except Exception:
            pass
    elif isinstance(cities, list):
        for c in cities:
            if isinstance(c, dict) and "lon" in c and "lat" in c:
                items.append(c)

    for c in items:
        lon = float(c["lon"])
        lat = float(c["lat"])
        off = 360.0 * round((cam.cx - lon) / 360.0)
        x, y = cam.wxy(lon + off, lat)
        if -20 <= x <= W + 20 and -20 <= y <= H + 20:
            r = 5
            dr.ellipse([x - r - 2, y - r - 2, x + r + 2, y + r + 2], outline=(255, 255, 255, 190), width=2)
            dr.ellipse([x - r, y - r, x + r, y + r], fill=accent_rgba)
            label = str(c.get("name") or c.get("label") or "").strip()
            if label:
                dr.text((x + 8, y - 6), label, font=font, fill=text_rgba)

    return Image.alpha_composite(img.convert("RGBA"), overlay)


def draw_connected_routes(
    img: Image.Image,
    cam,
    routes: Any,
    progress: float = 1.0,
    route_rgba: Tuple[int, int, int, int] = (195, 55, 45, 220),
    width_px: int = 3,
) -> Image.Image:
    """Gambar rute melengkung antar koordinat [lon, lat] terhubung ke Map 2 & Map 5."""
    if not routes or not isinstance(routes, list):
        return img
    W, H = img.size
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dr = ImageDraw.Draw(overlay, "RGBA")
    p = max(0.0, min(1.0, float(progress)))

    for rt in routes:
        if not isinstance(rt, dict):
            continue
        src = rt.get("from")
        dst = rt.get("to")
        if not (isinstance(src, (list, tuple)) and isinstance(dst, (list, tuple)) and len(src) >= 2 and len(dst) >= 2):
            continue
        lon0, lat0 = float(src[0]), float(src[1])
        lon1, lat1 = float(dst[0]), float(dst[1])
        off0 = 360.0 * round((cam.cx - lon0) / 360.0)
        off1 = 360.0 * round((cam.cx - lon1) / 360.0)
        x0, y0 = cam.wxy(lon0 + off0, lat0)
        x1, y1 = cam.wxy(lon1 + off1, lat1)

        mx, my = (x0 + x1) * 0.5, (y0 + y1) * 0.5
        dx, dy = x1 - x0, y1 - y0
        cx_ctrl = mx - dy * 0.18
        cy_ctrl = my + dx * 0.18

        steps = 32
        max_i = max(1, int(round(steps * p)))
        pts = []
        for i in range(max_i + 1):
            u = i / steps
            bx = (1 - u) ** 2 * x0 + 2 * (1 - u) * u * cx_ctrl + u ** 2 * x1
            by = (1 - u) ** 2 * y0 + 2 * (1 - u) * u * cy_ctrl + u ** 2 * y1
            pts.append((bx, by))
        if len(pts) >= 2:
            dr.line(pts, fill=route_rgba, width=max(1, width_px))
            ex, ey = pts[-1]
            dr.ellipse([ex - 4, ey - 4, ex + 4, ey + 4], fill=route_rgba)

    return Image.alpha_composite(img.convert("RGBA"), overlay)


def draw_soft_vignette(img: Image.Image, strength: float = 0.22) -> Image.Image:
    """Tambahkan vignette halus di tepi frame untuk kedalaman sinematik."""
    import numpy as np
    arr = np.asarray(img.convert("RGBA"), dtype=np.float32)
    H, W = arr.shape[:2]
    yy = np.linspace(-1.0, 1.0, H, dtype=np.float32)[:, None]
    xx = np.linspace(-1.0, 1.0, W, dtype=np.float32)[None, :]
    r2 = np.clip((xx * xx + yy * yy) * 0.5, 0.0, 1.0)
    mask = (1.0 - strength * (r2 ** 1.35))[..., None]
    arr[..., :3] = np.clip(arr[..., :3] * mask, 0, 255)
    return Image.fromarray(arr.astype(np.uint8), "RGBA")
