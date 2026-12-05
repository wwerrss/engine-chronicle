from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw

from core.keyframe_engine import apply_easing, clamp01
from maps.geodata_manager import geo_to_screen_xy
from maps.projection_engine import GlobeCamera, lonlat_to_unit_xyz, unit_xyz_to_lonlat


# ==============================================================================
# 1. SPHERICAL GREAT-CIRCLE (SLERP) & MARITIME WAYPOINT INTERPOLATION
# ==============================================================================
def generate_great_circle_route(
    lon1: float,
    lat1: float,
    lon2: float,
    lat2: float,
    n_points: int = 80,
) -> List[Tuple[float, float]]:
    """
    Hitung lintasan lingkaran besar (great-circle) terpendek di permukaan bola bumi
    menggunakan Spherical Linear Interpolation (SLERP).
    """
    n = max(2, int(n_points))
    x0, y0, z0 = lonlat_to_unit_xyz(np.array(lon1), np.array(lat1))
    x1, y1, z1 = lonlat_to_unit_xyz(np.array(lon2), np.array(lat2))

    v0 = np.array([float(x0), float(y0), float(z0)], dtype=np.float64)
    v1 = np.array([float(x1), float(y1), float(z1)], dtype=np.float64)

    dot = max(-1.0, min(1.0, float(np.dot(v0, v1))))
    omega = math.acos(dot)

    if omega < 1e-6:
        return [(float(lon1), float(lat1)), (float(lon2), float(lat2))]

    sin_omega = math.sin(omega)
    us = np.linspace(0.0, 1.0, n)
    w0 = np.sin((1.0 - us) * omega) / sin_omega
    w1 = np.sin(us * omega) / sin_omega

    pts_xyz = w0[:, None] * v0[None, :] + w1[:, None] * v1[None, :]
    norms = np.linalg.norm(pts_xyz, axis=1, keepdims=True) + 1e-12
    pts_xyz = pts_xyz / norms

    lons, lats = unit_xyz_to_lonlat(pts_xyz[:, 0], pts_xyz[:, 1], pts_xyz[:, 2])
    return [(float(lo), float(la)) for lo, la in zip(lons, lats)]


def generate_maritime_route(
    waypoints: Sequence[Sequence[float]],
    points_per_leg: int = 32,
) -> List[Tuple[float, float]]:
    """Bangun rute pelayaran/perdagangan mulus melalui serangkaian titik transit (selat/pelabuhan)."""
    if len(waypoints) < 2:
        return [(float(w[0]), float(w[1])) for w in waypoints]

    full_path: List[Tuple[float, float]] = []
    for i in range(len(waypoints) - 1):
        p0 = waypoints[i]
        p1 = waypoints[i + 1]
        leg = generate_great_circle_route(float(p0[0]), float(p0[1]), float(p1[0]), float(p1[1]), n_points=points_per_leg)
        if i > 0 and full_path:
            full_path.extend(leg[1:])
        else:
            full_path.extend(leg)
    return full_path


# ==============================================================================
# 2. DEFINISI ROUTE & VEKTOR IKON KAPAL / PESAWAT / PANAH
# ==============================================================================
@dataclass
class GeoRoute:
    name: str
    waypoints: List[Tuple[float, float]]
    mode: str = "ship"               # ship | plane | trade | pipeline
    color: Tuple[int, int, int, int] = (255, 214, 10, 245)
    t_start: float = 0.0
    t_end: float = 4.0
    easing: str = "easeInOutCubic"
    width: int = 4
    show_guide: bool = True
    curved_great_circle: bool = True


def _draw_vehicle_icon(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    angle_rad: float,
    mode: str,
    color: Tuple[int, int, int, int],
    scale: float = 1.0,
) -> None:
    """Gambar ikon kapal kargo, pesawat, atau panah taktis menghadap angle_rad."""
    cos_a = math.cos(angle_rad)
    sin_a = math.sin(angle_rad)

    def _xf(pts: Sequence[Tuple[float, float]]) -> List[Tuple[float, float]]:
        out: List[Tuple[float, float]] = []
        for lx, ly in pts:
            rx = (lx * cos_a - ly * sin_a) * scale + cx
            ry = (lx * sin_a + ly * cos_a) * scale + cy
            out.append((rx, ry))
        return out

    m = str(mode).strip().lower()
    if m == "plane":
        # Siluet pesawat dengan sayap menyapu ke belakang
        poly = [
            (15.0, 0.0), (4.0, -3.0), (-2.0, -14.0), (-6.0, -14.0),
            (-3.0, -3.0), (-11.0, -2.0), (-14.0, -6.0), (-16.0, -6.0),
            (-14.0, 0.0), (-16.0, 6.0), (-14.0, 6.0), (-11.0, 2.0),
            (-3.0, 3.0), (-6.0, 14.0), (-2.0, 14.0), (4.0, 3.0),
        ]
        draw.polygon(_xf(poly), fill=color, outline=(15, 23, 42, 255))
    elif m == "ship":
        # Lambung kapal kargo/tanker runcing di haluan
        hull = [
            (15.0, 0.0), (8.0, -5.5), (-13.0, -5.5), (-13.0, 5.5), (8.0, 5.5),
        ]
        bridge = [
            (-9.0, -3.0), (-4.0, -3.0), (-4.0, 3.0), (-9.0, 3.0),
        ]
        draw.polygon(_xf(hull), fill=color, outline=(15, 23, 42, 255))
        draw.polygon(_xf(bridge), fill=(255, 255, 255, 240))
    else:
        # Panah aliran perdagangan (trade / pipeline)
        arrow = [
            (14.0, 0.0), (-7.0, -8.0), (-3.0, 0.0), (-7.0, 8.0),
        ]
        draw.polygon(_xf(arrow), fill=color, outline=(15, 23, 42, 255))


# ==============================================================================
# 3. RENDERER RUTE PERDAGANGAN & TRANSPORTASI PROGRESIF
# ==============================================================================
def render_routes(
    canvas: Image.Image,
    routes: Sequence[GeoRoute],
    cam: GlobeCamera,
    t: float = 0.0,
) -> Image.Image:
    """
    Render jalur kapal, pesawat, dan perdagangan pada peta 3D/2D dengan
    animasi penggambaran progresif serta ikon bergerak otomatis (auto-orient).
    """
    if not routes:
        return canvas

    w, h = canvas.size
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay, "RGBA")
    jump_limit = w * 0.42

    for rt in routes:
        if len(rt.waypoints) < 2:
            continue

        if rt.curved_great_circle:
            geo_pts = generate_maritime_route(rt.waypoints, points_per_leg=36)
        else:
            geo_pts = [(float(p[0]), float(p[1])) for p in rt.waypoints]

        lons = np.array([p[0] for p in geo_pts], dtype=np.float64)
        lats = np.array([p[1] for p in geo_pts], dtype=np.float64)
        px, py, vis = geo_to_screen_xy(lons, lats, w, h, cam)

        # Hitung progress animasi 0..1 pada timestamp `t`
        span = max(1e-4, float(rt.t_end) - float(rt.t_start))
        raw_u = clamp01((float(t) - float(rt.t_start)) / span)
        prog = apply_easing(raw_u, easing=rt.easing, seg_duration=span)

        total_n = len(geo_pts)
        active_n = max(2, int(round(prog * (total_n - 1))) + 1) if raw_u > 0.0 else 0

        # 1. Garis panduan putus-putus penuh (jika show_guide=True)
        if rt.show_guide:
            guide_col = (rt.color[0], rt.color[1], rt.color[2], 70)
            for i in range(0, total_n - 1, 2):
                if vis[i] and vis[i + 1]:
                    x0, y0 = float(px[i]), float(py[i])
                    x1, y1 = float(px[i + 1]), float(py[i + 1])
                    if math.hypot(x1 - x0, y1 - y0) < jump_limit:
                        draw.line([(x0, y0), (x1, y1)], fill=guide_col, width=max(1, rt.width - 1))

        # 2. Jalur aktif yang sudah ditempuh + glow lembut
        if active_n >= 2:
            glow_col = (rt.color[0], rt.color[1], rt.color[2], 80)
            seg: List[Tuple[float, float]] = []
            for i in range(min(active_n, total_n)):
                if not vis[i]:
                    if len(seg) >= 2:
                        draw.line(seg, fill=glow_col, width=rt.width * 3, joint="curve")
                        draw.line(seg, fill=rt.color, width=rt.width, joint="curve")
                    seg = []
                    continue
                pt = (float(px[i]), float(py[i]))
                if seg and math.hypot(pt[0] - seg[-1][0], pt[1] - seg[-1][1]) > jump_limit:
                    if len(seg) >= 2:
                        draw.line(seg, fill=glow_col, width=rt.width * 3, joint="curve")
                        draw.line(seg, fill=rt.color, width=rt.width, joint="curve")
                    seg = [pt]
                else:
                    seg.append(pt)
            if len(seg) >= 2:
                draw.line(seg, fill=glow_col, width=rt.width * 3, joint="curve")
                draw.line(seg, fill=rt.color, width=rt.width, joint="curve")

            # 3. Ikon kapal / pesawat / panah di ujung jalur aktif
            tip_idx = min(active_n - 1, total_n - 1)
            prev_idx = max(0, tip_idx - 1)
            if vis[tip_idx]:
                tx, ty = float(px[tip_idx]), float(py[tip_idx])
                bx, by = float(px[prev_idx]), float(py[prev_idx])
                ang = math.atan2(ty - by, tx - bx) if math.hypot(tx - bx, ty - by) > 1e-3 else 0.0
                _draw_vehicle_icon(draw, tx, ty, ang, mode=rt.mode, color=rt.color, scale=1.0)

    out = Image.alpha_composite(canvas.convert("RGBA"), overlay)
    return out.convert(canvas.mode)
