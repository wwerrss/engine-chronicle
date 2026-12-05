from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from core.layout_engine import LayoutBox, resolve_label_collisions
from graphics.typography_engine import load_paired_font
from maps.projection_engine import GlobeCamera, project_morph


# ==============================================================================
# 1. DATA GEOPOLITIK BAWAAN (OFFLINE FALLBACK: NUSANTARA & CHOKEPOINT GLOBAL)
# ==============================================================================
BUILTIN_REGIONS: Dict[str, List[List[Tuple[float, float]]]] = {
    "indonesia_core": [
        # Sumatra
        [(95.3, 5.5), (98.8, 3.6), (103.5, -0.8), (105.8, -5.9), (104.2, -5.8), (100.3, -1.0), (96.2, 4.1), (95.3, 5.5)],
        # Jawa
        [(105.3, -6.0), (108.5, -6.7), (112.7, -7.2), (114.5, -8.2), (111.5, -8.3), (106.5, -7.4), (105.3, -6.0)],
        # Kalimantan
        [(108.9, 1.4), (114.5, 4.2), (118.6, 1.8), (116.5, -3.5), (111.2, -3.2), (108.9, 1.4)],
        # Sulawesi
        [(119.3, -5.2), (120.4, -1.5), (124.8, 1.5), (125.1, 0.6), (122.3, -4.5), (119.3, -5.2)],
        # Papua
        [(131.0, -1.2), (136.2, -2.2), (141.0, -2.6), (141.0, -8.8), (136.5, -5.2), (132.5, -3.3), (131.0, -1.2)],
    ],
    "malacca_corridor": [
        [(95.0, 6.2), (100.5, 5.8), (104.4, 1.5), (103.5, 0.8), (99.2, 2.5), (95.0, 5.2), (95.0, 6.2)],
    ],
}

BUILTIN_OCEAN_CURRENTS: List[Dict[str, Any]] = [
    {
        "name": "Arus Lintas Indonesia (Arlindo)",
        "points": [(126.5, 2.5), (123.5, -1.0), (119.0, -3.5), (117.5, -7.5), (115.6, -9.2), (111.0, -11.5)],
        "speed": 1.2,
    },
    {
        "name": "Alur Selat Malaka",
        "points": [(94.5, 6.0), (97.5, 4.5), (100.5, 2.6), (103.8, 1.2), (105.5, 2.2)],
        "speed": 1.0,
    },
    {
        "name": "Arus Khatulistiwa Hindia",
        "points": [(102.0, -8.5), (92.0, -8.0), (80.0, -7.5), (68.0, -7.0)],
        "speed": 0.9,
    },
    {
        "name": "Arus Laut Cina Selatan",
        "points": [(118.0, 18.0), (114.5, 13.0), (111.0, 8.0), (107.5, 4.0)],
        "speed": 1.1,
    },
]


@dataclass
class StrategicLocation:
    name: str
    lon: float
    lat: float
    kind: str = "city"       # city | capital | port | industrial | chokepoint
    importance: int = 3      # 1 (lokal) .. 5 (strategis global)
    country: str = ""


DEFAULT_LOCATIONS: List[StrategicLocation] = [
    StrategicLocation("JAKARTA", 106.845, -6.208, kind="capital", importance=5, country="IDN"),
    StrategicLocation("SINGAPURA", 103.819, 1.352, kind="chokepoint", importance=5, country="SGP"),
    StrategicLocation("SURABAYA", 112.752, -7.257, kind="port", importance=4, country="IDN"),
    StrategicLocation("BATAM", 104.030, 1.045, kind="industrial", importance=4, country="IDN"),
    StrategicLocation("SABANG", 95.321, 5.893, kind="chokepoint", importance=4, country="IDN"),
    StrategicLocation("MAKASSAR", 119.432, -5.147, kind="port", importance=4, country="IDN"),
    StrategicLocation("BITUNG", 125.189, 1.445, kind="port", importance=3, country="IDN"),
    StrategicLocation("MOROWALI", 121.965, -2.533, kind="industrial", importance=3, country="IDN"),
    StrategicLocation("SORONG", 131.258, -0.876, kind="port", importance=3, country="IDN"),
    StrategicLocation("KUALA LUMPUR", 101.686, 3.139, kind="capital", importance=4, country="MYS"),
    StrategicLocation("SHANGHAI", 121.473, 31.230, kind="port", importance=5, country="CHN"),
    StrategicLocation("ROTTERDAM", 4.477, 51.924, kind="port", importance=5, country="NLD"),
    StrategicLocation("TERUSAN SUEZ", 32.342, 30.585, kind="chokepoint", importance=5, country="EGY"),
    StrategicLocation("BAB EL-MANDEB", 43.333, 12.583, kind="chokepoint", importance=5, country="YEM"),
    StrategicLocation("SELAT HORMUZ", 56.250, 26.566, kind="chokepoint", importance=5, country="OMN"),
    StrategicLocation("TERUSAN PANAMA", -79.680, 9.080, kind="chokepoint", importance=5, country="PAN"),
]


# ==============================================================================
# 2. GEOJSON LOADER & SIMPLIFIER (OFFLINE-FIRST)
# ==============================================================================
_GEOJSON_CACHE: Dict[str, List[List[Tuple[float, float]]]] = {}


def _extract_rings_from_geometry(geom: Dict[str, Any]) -> List[List[Tuple[float, float]]]:
    gtype = geom.get("type", "")
    coords = geom.get("coordinates", [])
    rings: List[List[Tuple[float, float]]] = []

    if gtype == "Polygon":
        for ring in coords:
            rings.append([(float(pt[0]), float(pt[1])) for pt in ring if len(pt) >= 2])
    elif gtype == "MultiPolygon":
        for poly in coords:
            for ring in poly:
                rings.append([(float(pt[0]), float(pt[1])) for pt in ring if len(pt) >= 2])
    elif gtype == "LineString":
        rings.append([(float(pt[0]), float(pt[1])) for pt in coords if len(pt) >= 2])
    elif gtype == "MultiLineString":
        for line in coords:
            rings.append([(float(pt[0]), float(pt[1])) for pt in line if len(pt) >= 2])
    return rings


def load_geojson_rings(
    source: str,
    base_dir: str = ".",
    stride: int = 1,
) -> List[List[Tuple[float, float]]]:
    """
    Muat poligon/garis batas dari file GeoJSON lokal atau nama preset bawaan.
    Mendukung penyederhanaan stride agar rendering globe tetap ringan.
    """
    if source in BUILTIN_REGIONS:
        raw_rings = BUILTIN_REGIONS[source]
    else:
        path = source if (os.path.isabs(source) or os.path.exists(source)) else os.path.join(base_dir, source)
        abs_p = os.path.abspath(path)
        if abs_p not in _GEOJSON_CACHE:
            if not os.path.isfile(abs_p):
                return []
            with open(abs_p, "r", encoding="utf-8") as f:
                data = json.load(f)
            collected: List[List[Tuple[float, float]]] = []
            if data.get("type") == "FeatureCollection":
                for feat in data.get("features", []):
                    if isinstance(feat, dict) and isinstance(feat.get("geometry"), dict):
                        collected.extend(_extract_rings_from_geometry(feat["geometry"]))
            elif data.get("type") == "Feature" and isinstance(data.get("geometry"), dict):
                collected.extend(_extract_rings_from_geometry(data["geometry"]))
            elif "coordinates" in data:
                collected.extend(_extract_rings_from_geometry(data))
            _GEOJSON_CACHE[abs_p] = collected
        raw_rings = _GEOJSON_CACHE[abs_p]

    step = max(1, int(stride))
    if step == 1:
        return raw_rings
    simplified: List[List[Tuple[float, float]]] = []
    for ring in raw_rings:
        if len(ring) <= 6:
            simplified.append(ring)
        else:
            s_ring = ring[::step]
            if s_ring[-1] != ring[-1]:
                s_ring.append(ring[-1])
            simplified.append(s_ring)
    return simplified


def geo_to_screen_xy(
    lon_deg: np.ndarray,
    lat_deg: np.ndarray,
    width: int,
    height: int,
    cam: GlobeCamera,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Konversi koordinat geografis (lon, lat) ke koordinat piksel layar (px, py) + mask visibilitas."""
    sx, sy, vis = project_morph(
        lon_deg,
        lat_deg,
        morph_t=cam.morph_t,
        flat_projection=cam.flat_projection,
        center_lon=cam.center_lon,
        center_lat=cam.center_lat,
        orbit_deg=cam.orbit_deg,
        tilt_deg=cam.tilt_deg,
    )
    min_dim = min(float(width), float(height))
    base_scale = (2.2 * 2.38) / max(0.1, float(cam.zoom))
    px = (sx / base_scale) * min_dim + (width * 0.5)
    py = (height * 0.5) - (sy / base_scale) * min_dim
    return px, py, vis


# ==============================================================================
# 3. BORDER ENGINE (GARIS NEGARA, ARSIRAN WILAYAH & GLOW)
# ==============================================================================
def render_borders(
    canvas: Image.Image,
    rings: Sequence[Sequence[Tuple[float, float]]],
    cam: GlobeCamera,
    stroke_color: Tuple[int, int, int, int] = (255, 214, 10, 235),
    glow_color: Optional[Tuple[int, int, int, int]] = (255, 214, 10, 75),
    fill_color: Optional[Tuple[int, int, int, int]] = (255, 214, 10, 38),
    stroke_width: int = 2,
) -> Image.Image:
    """Gambar batas negara/wilayah di atas bola bumi 3D maupun peta datar 2D."""
    w, h = canvas.size
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay, "RGBA")
    jump_limit = w * 0.42

    for ring in rings:
        if len(ring) < 2:
            continue
        lons = np.array([p[0] for p in ring], dtype=np.float64)
        lats = np.array([p[1] for p in ring], dtype=np.float64)
        px, py, vis = geo_to_screen_xy(lons, lats, w, h, cam)

        # Pecah menjadi segmen kontinu yang terlihat & tidak melompati antimeridian
        segments: List[List[Tuple[float, float]]] = []
        curr: List[Tuple[float, float]] = []
        for i in range(len(ring)):
            if not vis[i]:
                if len(curr) >= 2:
                    segments.append(curr)
                curr = []
                continue
            pt = (float(px[i]), float(py[i]))
            if curr and math.hypot(pt[0] - curr[-1][0], pt[1] - curr[-1][1]) > jump_limit:
                if len(curr) >= 2:
                    segments.append(curr)
                curr = [pt]
            else:
                curr.append(pt)
        if len(curr) >= 2:
            segments.append(curr)

        for seg in segments:
            if fill_color is not None and len(seg) >= 3 and math.hypot(seg[0][0] - seg[-1][0], seg[0][1] - seg[-1][1]) < 40.0:
                draw.polygon(seg, fill=fill_color)
            if glow_color is not None:
                draw.line(seg, fill=glow_color, width=max(3, int(stroke_width) * 3), joint="curve")
            draw.line(seg, fill=stroke_color, width=max(1, int(stroke_width)), joint="curve")

    base_rgba = canvas.convert("RGBA")
    out = Image.alpha_composite(base_rgba, overlay)
    return out.convert(canvas.mode)


# ==============================================================================
# 4. OCEAN ENGINE (ARUS LAUT ANIMASI & CHOKEPOINT FLOW)
# ==============================================================================
def render_ocean_currents(
    canvas: Image.Image,
    cam: GlobeCamera,
    t: float = 0.0,
    currents: Optional[Sequence[Dict[str, Any]]] = None,
    color: Tuple[int, int, int, int] = (56, 189, 248, 175),
) -> Image.Image:
    """Gambar aliran arus laut dinamis dengan partikel/dash bergerak mengikuti waktu `t`."""
    w, h = canvas.size
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay, "RGBA")
    flows = list(currents) if currents is not None else BUILTIN_OCEAN_CURRENTS

    for flow in flows:
        pts = flow.get("points", [])
        if len(pts) < 2:
            continue
        speed = float(flow.get("speed", 1.0))

        # Interpolasi padat di sepanjang jalur arus
        lons_raw = np.array([p[0] for p in pts], dtype=np.float64)
        lats_raw = np.array([p[1] for p in pts], dtype=np.float64)
        u_src = np.linspace(0.0, 1.0, len(pts))
        u_dense = np.linspace(0.0, 1.0, 48)
        lons = np.interp(u_dense, u_src, lons_raw)
        lats = np.interp(u_dense, u_src, lats_raw)

        px, py, vis = geo_to_screen_xy(lons, lats, w, h, cam)
        phase = (float(t) * speed * 12.0) % 8.0

        for i in range(len(u_dense) - 1):
            if not (vis[i] and vis[i + 1]):
                continue
            # Pola dash bergerak maju sepanjang arus
            if ((i - phase) % 8.0) < 4.5:
                x0, y0 = float(px[i]), float(py[i])
                x1, y1 = float(px[i + 1]), float(py[i + 1])
                if math.hypot(x1 - x0, y1 - y0) < w * 0.35:
                    draw.line([(x0, y0), (x1, y1)], fill=color, width=2)

    out = Image.alpha_composite(canvas.convert("RGBA"), overlay)
    return out.convert(canvas.mode)


# ==============================================================================
# 5. CITY ENGINE (KOTA, PELABUHAN, INDUSTRI & ANTI-COLLISION LABELS)
# ==============================================================================
def render_cities(
    canvas: Image.Image,
    cam: GlobeCamera,
    locations: Optional[Sequence[StrategicLocation]] = None,
    t: float = 0.0,
    font_size: int = 20,
) -> Image.Image:
    """
    Render kota, pelabuhan, pusat industri, & chokepoint strategis dengan
    LOD otomatis berdasarkan zoom serta label anti-tabrakan (LayoutEngine).
    """
    w, h = canvas.size
    locs = list(locations) if locations is not None else DEFAULT_LOCATIONS

    # Filter LOD berdasarkan zoom kamera
    if cam.zoom < 1.4:
        min_imp = 5
    elif cam.zoom < 2.6:
        min_imp = 4
    else:
        min_imp = 2

    filtered = [loc for loc in locs if loc.importance >= min_imp]
    if not filtered:
        return canvas

    lons = np.array([loc.lon for loc in filtered], dtype=np.float64)
    lats = np.array([loc.lat for loc in filtered], dtype=np.float64)
    px, py, vis = geo_to_screen_xy(lons, lats, w, h, cam)

    font = load_paired_font("mono_bold", size=font_size, pairing_name="johnny_harris_map")
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay, "RGBA")

    visible_items: List[Tuple[StrategicLocation, float, float]] = []
    poi_circles: List[Tuple[float, float, float]] = []
    label_boxes: List[LayoutBox] = []

    for idx, loc in enumerate(filtered):
        if not vis[idx]:
            continue
        x, y = float(px[idx]), float(py[idx])
        if not (20 <= x <= w - 20 and 20 <= y <= h - 20):
            continue

        visible_items.append((loc, x, y))
        poi_circles.append((x, y, 14.0))

        bb = draw.textbbox((0, 0), loc.name, font=font)
        tw = float(bb[2] - bb[0]) + 14.0
        th = float(bb[3] - bb[1]) + 8.0
        label_boxes.append(
            LayoutBox(
                box_id=loc.name,
                x=x + tw * 0.5 + 14.0,
                y=y - 10.0,
                w=tw,
                h=th,
                priority=loc.importance + 3,
            )
        )

    resolved_boxes = resolve_label_collisions(label_boxes, w, h, poi_circles=poi_circles, min_gap=6.0)
    box_map = {b.box_id: b for b in resolved_boxes}

    pulse = 0.5 + 0.5 * math.sin(float(t) * 5.0)

    for loc, x, y in visible_items:
        # Gambar penanda vektor sesuai kategori lokasi
        if loc.kind == "chokepoint":
            r_pulse = 9.0 + 5.0 * pulse
            draw.ellipse([x - r_pulse, y - r_pulse, x + r_pulse, y + r_pulse], outline=(239, 68, 68, 210), width=2)
            draw.ellipse([x - 4, y - 4, x + 4, y + 4], fill=(239, 68, 68, 255))
        elif loc.kind == "port":
            # Berlian biru pelabuhan
            pts = [(x, y - 6), (x + 6, y), (x, y + 6), (x - 6, y)]
            draw.polygon(pts, fill=(56, 189, 248, 255), outline=(15, 23, 42, 255))
        elif loc.kind == "industrial":
            # Kotak oranye pusat industri
            draw.rectangle([x - 5, y - 5, x + 5, y + 5], fill=(249, 115, 22, 255), outline=(15, 23, 42, 255))
        else:
            # Ibu kota / kota utama: cincin kuning + inti putih
            draw.ellipse([x - 6, y - 6, x + 6, y + 6], outline=(255, 214, 10, 255), width=2)
            draw.ellipse([x - 3, y - 3, x + 3, y + 3], fill=(255, 255, 255, 255))

        box = box_map.get(loc.name)
        if box is not None:
            # Garis penghubung tipis dari titik kota ke kotak label jika bergeser
            if math.hypot(box.x - x, box.y - y) > 22.0:
                draw.line([(x, y), (box.left, box.y)], fill=(200, 210, 220, 140), width=1)
            draw.rounded_rectangle(
                [box.left, box.top, box.right, box.bottom],
                radius=4,
                fill=(15, 18, 24, 210),
                outline=(255, 214, 10, 160) if loc.kind in ("capital", "chokepoint") else (148, 163, 184, 140),
                width=1,
            )
            draw.text((box.left + 7, box.top + 3), loc.name, font=font, fill=(248, 250, 252, 255))

    out = Image.alpha_composite(canvas.convert("RGBA"), overlay)
    return out.convert(canvas.mode)
