# -*- coding: utf-8 -*-
"""
plugins/vehicle_vfx_v4.py (v2) - Cinematic Aviation & Maritime VFX Engine untuk Chronicle V4
Fitur v2:
  - Auto-fade HUD saat kendaraan keluar viewport (anti-nyangkut di pojok layar)
  - Smart hudPos ("auto" | "above" | "below" | "left" | "right") + live Heading (HDG)
  - Arrival/docking shockwave ring saat kendaraan tiba di tujuan
"""
from __future__ import annotations
import logging

import json
import math
import os
from functools import lru_cache
from typing import List, Sequence, Tuple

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
logger = logging.getLogger(__name__)

try:
    from render import merc
except ImportError as _exc:
    logger.warning("[module_init] gagal memuat modul opsional (render): %s", _exc)
    def merc(lat: float) -> float:
        lat_c = max(-85.0511, min(85.0511, float(lat)))
        return math.degrees(math.log(math.tan(math.pi / 4.0 + math.radians(lat_c) / 2.0)))

try:
    from render import ease_io
except ImportError as _exc:
    logger.warning("[module_init] gagal memuat modul opsional (render): %s", _exc)
    def ease_io(u: float) -> float:
        u = clamp01(u)
        return 4 * u * u * u if u < 0.5 else 1 - ((-2 * u + 2) ** 3) / 2


_FONT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "fonts")
_FONT_MAP = {
    "sans_bold": "Inter-Bold.ttf",
    "sans_reg": "Inter-Regular.ttf",
    "mono_bold": "JetBrainsMono-Bold.ttf",
}


@lru_cache(maxsize=64)
def _vfx_font(kind: str, size: int):
    size = max(8, int(round(size)))
    fname = _FONT_MAP.get(kind)
    if fname:
        fpath = os.path.join(_FONT_DIR, fname)
        if os.path.isfile(fpath):
            try:
                return ImageFont.truetype(fpath, size)
            except Exception as _exc:
                logger.warning("[_vfx_font] gagal memuat font: %s", _exc)
                pass
    return get_font("mono" if "mono" in kind else "sans_bold", size)


# ==============================================================================
# 1. GEODESIC, SPLINE & DISTANCE UTILITIES
# ==============================================================================
def _haversine_km(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * r * math.asin(min(1.0, math.sqrt(a)))


def _path_distance_km(waypoints: Sequence[Sequence[float]]) -> float:
    total = 0.0
    for i in range(len(waypoints) - 1):
        total += _haversine_km(waypoints[i][0], waypoints[i][1], waypoints[i + 1][0], waypoints[i + 1][1])
    return total


def _slerp_great_circle(lon1: float, lat1: float, lon2: float, lat2: float, n: int = 96) -> List[Tuple[float, float]]:
    p1, l1 = math.radians(lat1), math.radians(lon1)
    p2, l2 = math.radians(lat2), math.radians(lon2)
    v0 = np.array([math.cos(p1) * math.cos(l1), math.cos(p1) * math.sin(l1), math.sin(p1)], dtype=np.float64)
    v1 = np.array([math.cos(p2) * math.cos(l2), math.cos(p2) * math.sin(l2), math.sin(p2)], dtype=np.float64)
    dot = max(-1.0, min(1.0, float(np.dot(v0, v1))))
    omega = math.acos(dot)
    if omega < 1e-6:
        return [(float(lon1), float(lat1)), (float(lon2), float(lat2))]
    sin_o = math.sin(omega)
    us = np.linspace(0.0, 1.0, max(2, int(n)))
    w0 = np.sin((1.0 - us) * omega) / sin_o
    w1 = np.sin(us * omega) / sin_o
    xyz = w0[:, None] * v0[None, :] + w1[:, None] * v1[None, :]
    xyz /= (np.linalg.norm(xyz, axis=1, keepdims=True) + 1e-12)
    lats = np.degrees(np.arcsin(np.clip(xyz[:, 2], -1.0, 1.0)))
    lons = np.degrees(np.arctan2(xyz[:, 1], xyz[:, 0]))
    return [(float(lo), float(la)) for lo, la in zip(lons, lats)]


def _unwrap_lons(lons: Sequence[float], ref_cx: float) -> np.ndarray:
    arr = np.array(lons, dtype=np.float64)
    for i in range(1, len(arr)):
        while arr[i] - arr[i - 1] > 180.0:
            arr[i] -= 360.0
        while arr[i] - arr[i - 1] < -180.0:
            arr[i] += 360.0
    mid = 0.5 * (arr[0] + arr[-1])
    shift = 360.0 * round((ref_cx - mid) / 360.0)
    return arr + shift


def _project_lonlats_to_screen(cam, lonlats: Sequence[Tuple[float, float]]) -> np.ndarray:
    lons = _unwrap_lons([p[0] for p in lonlats], cam.cx)
    ys = np.array([merc(p[1]) for p in lonlats], dtype=np.float64)
    world = np.column_stack([lons, ys])
    return cam.arr(world)


def _catmull_rom_chain(pts: np.ndarray, samples_per_seg: int = 36, alpha: float = 0.5) -> np.ndarray:
    if len(pts) < 2:
        return pts
    if len(pts) == 2:
        t = np.linspace(0.0, 1.0, samples_per_seg)[:, None]
        return (1.0 - t) * pts[0] + t * pts[1]

    p_start = 2.0 * pts[0] - pts[1]
    p_end = 2.0 * pts[-1] - pts[-2]
    ext = np.vstack([p_start, pts, p_end])

    out = []
    for i in range(len(pts) - 1):
        P0, P1, P2, P3 = ext[i], ext[i + 1], ext[i + 2], ext[i + 3]

        def tj(ti, pa, pb):
            d = float(np.hypot(*(pb - pa)))
            return ti + max(d, 1e-4) ** alpha

        t0 = 0.0
        t1 = tj(t0, P0, P1)
        t2 = tj(t1, P1, P2)
        t3 = tj(t2, P2, P3)

        ts = np.linspace(t1, t2, samples_per_seg, endpoint=(i == len(pts) - 2))
        for tv in ts:
            A1 = (t1 - tv) / (t1 - t0) * P0 + (tv - t0) / (t1 - t0) * P1
            A2 = (t2 - tv) / (t2 - t1) * P1 + (tv - t1) / (t2 - t1) * P2
            A3 = (t3 - tv) / (t3 - t2) * P2 + (tv - t2) / (t3 - t2) * P3
            B1 = (t2 - tv) / (t2 - t0) * A1 + (tv - t0) / (t2 - t0) * A2
            B2 = (t3 - tv) / (t3 - t1) * A2 + (tv - t1) / (t3 - t1) * A3
            C = (t2 - tv) / (t2 - t1) * B1 + (tv - t1) / (t2 - t1) * B2
            out.append(C)
    return np.array(out, dtype=np.float64)


def _polyline_metrics(pts: np.ndarray):
    diffs = np.diff(pts, axis=0)
    seg = np.hypot(diffs[:, 0], diffs[:, 1])
    cum = np.concatenate([[0.0], np.cumsum(seg)])
    total = float(cum[-1])
    return cum, total


def _sample_polyline_at(pts: np.ndarray, cum: np.ndarray, dist: float) -> Tuple[np.ndarray, float, float]:
    total = float(cum[-1])
    if total < 1e-6 or len(pts) < 2:
        return pts[0].copy(), 0.0, 0.0
    d = max(0.0, min(total, dist))
    x = float(np.interp(d, cum, pts[:, 0]))
    y = float(np.interp(d, cum, pts[:, 1]))

    eps = max(2.0, total * 0.008)
    d_prev = max(0.0, d - eps)
    d_next = min(total, d + eps)
    x0, y0 = float(np.interp(d_prev, cum, pts[:, 0])), float(np.interp(d_prev, cum, pts[:, 1]))
    x1, y1 = float(np.interp(d_next, cum, pts[:, 0])), float(np.interp(d_next, cum, pts[:, 1]))
    ang = math.atan2(y1 - y0, x1 - x0)

    d_p2 = max(0.0, d - eps * 2.5)
    d_n2 = min(total, d + eps * 2.5)
    a_prev = math.atan2(y - float(np.interp(d_p2, cum, pts[:, 1])), x - float(np.interp(d_p2, cum, pts[:, 0])))
    a_next = math.atan2(float(np.interp(d_n2, cum, pts[:, 1])) - y, float(np.interp(d_n2, cum, pts[:, 0])) - x)
    da = (a_next - a_prev + math.pi) % (2.0 * math.pi) - math.pi
    bank = max(-1.0, min(1.0, da * 2.2))
    return np.array([x, y], dtype=np.float64), ang, bank


def _subpath_between(pts: np.ndarray, cum: np.ndarray, d0: float, d1: float) -> np.ndarray:
    if d1 <= d0 + 0.5:
        return np.empty((0, 2), dtype=np.float64)
    ia = int(np.searchsorted(cum, d0, "right"))
    ib = int(np.searchsorted(cum, d1, "left"))
    xs = np.concatenate([[np.interp(d0, cum, pts[:, 0])], pts[ia:ib, 0], [np.interp(d1, cum, pts[:, 0])]])
    ys = np.concatenate([[np.interp(d0, cum, pts[:, 1])], pts[ia:ib, 1], [np.interp(d1, cum, pts[:, 1])]])
    return np.column_stack([xs, ys])


def _compass_deg(heading_rad: float) -> int:
    # Konversi sudut layar (0 = timur, +pi/2 = selatan) menjadi kompas 0..359°
    deg = (math.degrees(heading_rad) + 90.0) % 360.0
    return int(round(deg)) % 360



# ==============================================================================
# 1B. MARITIME LAND-AVOIDANCE ROUTER (RASTERIZED OCEAN A* + SPLINE GUARD)
# ==============================================================================
_LAND_GEO_CACHE = {}
_SEA_ROUTE_CACHE = {}


def _get_land_union_deg(geojson_path: str = "ne_50m_admin_0_countries.geojson", buffer_deg: float = 0.08):
    key = (os.path.abspath(geojson_path), round(buffer_deg, 3))
    if key in _LAND_GEO_CACHE:
        return _LAND_GEO_CACHE[key]
    from shapely.geometry import shape
    from shapely.ops import unary_union
    from shapely.prepared import prep

    if not os.path.isfile(geojson_path):
        try:
            from maps.earth_assets import resolve_geojson_path
            geojson_path = resolve_geojson_path(geojson_path)
        except Exception as _exc:
            logger.warning("[_get_land_union_deg] gagal memuat modul opsional (maps.earth_assets): %s", _exc)
            pass
    if not os.path.isfile(geojson_path):
        raise FileNotFoundError(f"GeoJSON daratan tidak ditemukan: {geojson_path}")
    with open(geojson_path, "r", encoding="utf-8") as f:
        gj = json.load(f)
    polys = []
    for feat in gj.get("features", []):
        geom = feat.get("geometry")
        if geom and geom.get("type") in ("Polygon", "MultiPolygon"):
            g = shape(geom)
            if not g.is_valid:
                g = g.buffer(0)
            if not g.is_empty:
                polys.append(g)
    merged = unary_union(polys)
    if buffer_deg > 0:
        merged = merged.buffer(buffer_deg)
    res = (merged, prep(merged))
    _LAND_GEO_CACHE[key] = res
    return res


def _astar_ocean_path_raster(
    p0: Tuple[float, float],
    p1: Tuple[float, float],
    geojson_path: str,
    buffer_deg: float,
    margin_deg: float = 16.0,
) -> Optional[List[Tuple[float, float]]]:
    """Pure Pillow + NumPy maritime A* land-avoidance router saat shapely tidak tersedia."""
    import heapq
    from PIL import ImageFilter

    resolved_gj = geojson_path
    if not os.path.isfile(resolved_gj):
        try:
            from maps.earth_assets import resolve_geojson_path
            resolved_gj = resolve_geojson_path(geojson_path)
        except Exception as _exc:
            logger.warning("[_astar_ocean_path_raster] gagal resolve GeoJSON: %s", _exc)
    if not os.path.isfile(resolved_gj):
        return [p0, p1]

    with open(resolved_gj, "r", encoding="utf-8") as f:
        gj = json.load(f)

    min_lon = max(-180.0, min(p0[0], p1[0]) - margin_deg)
    max_lon = min(180.0, max(p0[0], p1[0]) + margin_deg)
    min_lat = max(-85.0, min(p0[1], p1[1]) - margin_deg)
    max_lat = min(85.0, max(p0[1], p1[1]) + margin_deg)
    span = max(max_lon - min_lon, max_lat - min_lat)
    step = 0.08 if span <= 65.0 else (0.18 if span <= 130.0 else 0.35)
    cols = max(8, int(round((max_lon - min_lon) / step)) + 1)
    rows = max(8, int(round((max_lat - min_lat) / step)) + 1)

    mask_img = Image.new("L", (cols, rows), 0)
    dr = ImageDraw.Draw(mask_img)

    def _draw_poly_rings(rings_coords):
        if not rings_coords:
            return
        ext = [((float(x) - min_lon) / step, (float(y) - min_lat) / step) for x, y in rings_coords[0]]
        if len(ext) >= 3:
            dr.polygon(ext, fill=255)
        for hole in rings_coords[1:]:
            hpts = [((float(x) - min_lon) / step, (float(y) - min_lat) / step) for x, y in hole]
            if len(hpts) >= 3:
                dr.polygon(hpts, fill=0)

    for feat in gj.get("features", []):
        geom = feat.get("geometry") or {}
        gtype = geom.get("type")
        coords = geom.get("coordinates") or []
        if gtype == "Polygon":
            _draw_poly_rings(coords)
        elif gtype == "MultiPolygon":
            for poly_rings in coords:
                _draw_poly_rings(poly_rings)

    raw_land_arr = np.asarray(mask_img) > 0
    buf_px = max(0, int(round(buffer_deg / step)))
    if buf_px > 0:
        dilated_img = mask_img.filter(ImageFilter.MaxFilter(size=buf_px * 2 + 1))
        blocked_arr = np.asarray(dilated_img) > 0
    else:
        blocked_arr = raw_land_arr

    def to_rc(lon: float, lat: float) -> Tuple[int, int]:
        c = max(0, min(cols - 1, int(round((lon - min_lon) / step))))
        r = max(0, min(rows - 1, int(round((lat - min_lat) / step))))
        return (r, c)

    def to_ll(r: int, c: int) -> Tuple[float, float]:
        return (round(min_lon + c * step, 4), round(min_lat + r * step, 4))

    def seg_hits_land(pa: Tuple[float, float], pb: Tuple[float, float], mask_mat: np.ndarray) -> bool:
        ra, ca = to_rc(pa[0], pa[1])
        rb, cb = to_rc(pb[0], pb[1])
        steps_n = max(4, int(math.hypot(rb - ra, cb - ca) * 2))
        for si in range(1, steps_n):
            u = si / float(steps_n)
            rr = max(0, min(rows - 1, int(round(ra + (rb - ra) * u))))
            cc = max(0, min(cols - 1, int(round(ca + (cb - ca) * u))))
            if mask_mat[rr, cc]:
                return True
        return False

    if not seg_hits_land(p0, p1, raw_land_arr) and not seg_hits_land(p0, p1, blocked_arr):
        return [p0, p1]

    def nearest_water(rc: Tuple[int, int]) -> Tuple[int, int]:
        if not raw_land_arr[rc[0], rc[1]] and not blocked_arr[rc[0], rc[1]]:
            return rc
        for rad in range(1, 35):
            best = None
            best_d = 1e9
            for dr_i in range(-rad, rad + 1):
                for dc_i in range(-rad, rad + 1):
                    nr, nc = rc[0] + dr_i, rc[1] + dc_i
                    if 0 <= nr < rows and 0 <= nc < cols and not raw_land_arr[nr, nc] and not blocked_arr[nr, nc]:
                        d = dr_i * dr_i + dc_i * dc_i
                        if d < best_d:
                            best_d = d
                            best = (nr, nc)
            if best is not None:
                return best
        return rc

    start_rc = nearest_water(to_rc(p0[0], p0[1]))
    goal_rc = nearest_water(to_rc(p1[0], p1[1]))

    pq = [(math.hypot(goal_rc[0] - start_rc[0], goal_rc[1] - start_rc[1]), 0.0, start_rc)]
    came_from = {}
    g_score = {start_rc: 0.0}
    neighbors = [(-1, 0, 1.0), (1, 0, 1.0), (0, -1, 1.0), (0, 1, 1.0),
                 (-1, -1, 1.414), (-1, 1, 1.414), (1, -1, 1.414), (1, 1, 1.414)]

    found = False
    while pq:
        _, cur_g, cur = heapq.heappop(pq)
        if cur == goal_rc:
            found = True
            break
        if cur_g > g_score.get(cur, 1e18):
            continue
        for dr_i, dc_i, cost in neighbors:
            nr, nc = cur[0] + dr_i, cur[1] + dc_i
            nxt = (nr, nc)
            if not (0 <= nr < rows and 0 <= nc < cols):
                continue
            if blocked_arr[nr, nc] and nxt != goal_rc:
                continue
            ng = cur_g + cost
            if ng < g_score.get(nxt, 1e18):
                g_score[nxt] = ng
                came_from[nxt] = cur
                heapq.heappush(pq, (ng + math.hypot(goal_rc[0] - nr, goal_rc[1] - nc), ng, nxt))

    if not found:
        return None

    grid_path = []
    cur = goal_rc
    while cur in came_from:
        grid_path.append(to_ll(*cur))
        cur = came_from[cur]
    grid_path.append(to_ll(*start_rc))
    grid_path.reverse()

    simplified = [grid_path[0]]
    idx = 0
    while idx < len(grid_path) - 1:
        far = idx + 1
        for test_i in range(len(grid_path) - 1, idx + 1, -1):
            if not seg_hits_land(grid_path[idx], grid_path[test_i], raw_land_arr):
                far = test_i
                break
        simplified.append(grid_path[far])
        idx = far

    if simplified[0] != p0 and not seg_hits_land(p0, simplified[0], raw_land_arr):
        simplified.insert(0, p0)
    if simplified[-1] != p1 and not seg_hits_land(simplified[-1], p1, raw_land_arr):
        simplified.append(p1)
    return simplified


def _astar_ocean_path(
    p0: Tuple[float, float],
    p1: Tuple[float, float],
    geojson_path: str,
    buffer_deg: float,
    margin_deg: float = 16.0,
) -> Optional[List[Tuple[float, float]]]:
    try:
        import heapq
        from shapely.geometry import LineString, Point
    except ImportError:
        return _astar_ocean_path_raster(p0, p1, geojson_path, buffer_deg, margin_deg=margin_deg)

    _, land_prep0 = _get_land_union_deg(geojson_path, buffer_deg=0.0)
    land_geom, land_prep = _get_land_union_deg(geojson_path, buffer_deg=buffer_deg)
    if not land_prep0.intersects(LineString([p0, p1])) and not land_prep.intersects(LineString([p0, p1])):
        return [p0, p1]

    min_lon = max(-180.0, min(p0[0], p1[0]) - margin_deg)
    max_lon = min(180.0, max(p0[0], p1[0]) + margin_deg)
    min_lat = max(-85.0, min(p0[1], p1[1]) - margin_deg)
    max_lat = min(85.0, max(p0[1], p1[1]) + margin_deg)

    span = max(max_lon - min_lon, max_lat - min_lat)
    step = 0.08 if span <= 65.0 else (0.18 if span <= 130.0 else 0.35)

    cols = int(round((max_lon - min_lon) / step)) + 1
    rows = int(round((max_lat - min_lat) / step)) + 1

    mask_img = Image.new("L", (cols, rows), 0)
    dr = ImageDraw.Draw(mask_img)
    geoms = list(land_geom.geoms) if hasattr(land_geom, "geoms") else [land_geom]
    for poly in geoms:
        if poly.is_empty:
            continue
        ext_pts = [((x - min_lon) / step, (y - min_lat) / step) for x, y in poly.exterior.coords]
        if len(ext_pts) >= 3:
            dr.polygon(ext_pts, fill=255)
        for interior in poly.interiors:
            hole_pts = [((x - min_lon) / step, (y - min_lat) / step) for x, y in interior.coords]
            if len(hole_pts) >= 3:
                dr.polygon(hole_pts, fill=0)
    blocked_arr = np.asarray(mask_img) > 0

    def to_rc(lon: float, lat: float) -> Tuple[int, int]:
        c = max(0, min(cols - 1, int(round((lon - min_lon) / step))))
        r = max(0, min(rows - 1, int(round((lat - min_lat) / step))))
        return (r, c)

    def to_ll(r: int, c: int) -> Tuple[float, float]:
        return (round(min_lon + c * step, 4), round(min_lat + r * step, 4))

    def is_true_water(r: int, c: int) -> bool:
        if blocked_arr[r, c]:
            return False
        lon_v, lat_v = to_ll(r, c)
        return not land_prep0.contains(Point(lon_v, lat_v))

    def nearest_water(rc: Tuple[int, int]) -> Tuple[int, int]:
        if is_true_water(rc[0], rc[1]):
            return rc
        for rad in range(1, 35):
            best = None
            best_d = 1e9
            for dr_i in range(-rad, rad + 1):
                for dc_i in range(-rad, rad + 1):
                    nr, nc = rc[0] + dr_i, rc[1] + dc_i
                    if 0 <= nr < rows and 0 <= nc < cols and is_true_water(nr, nc):
                        d = dr_i * dr_i + dc_i * dc_i
                        if d < best_d:
                            best_d = d
                            best = (nr, nc)
            if best is not None:
                return best
        return rc

    start_rc = nearest_water(to_rc(p0[0], p0[1]))
    goal_rc = nearest_water(to_rc(p1[0], p1[1]))

    pq = [(math.hypot(goal_rc[0] - start_rc[0], goal_rc[1] - start_rc[1]), 0.0, start_rc)]
    came_from = {}
    g_score = {start_rc: 0.0}
    neighbors = [(-1, 0, 1.0), (1, 0, 1.0), (0, -1, 1.0), (0, 1, 1.0),
                 (-1, -1, 1.414), (-1, 1, 1.414), (1, -1, 1.414), (1, 1, 1.414)]

    found = False
    while pq:
        _, cur_g, cur = heapq.heappop(pq)
        if cur == goal_rc:
            found = True
            break
        if cur_g > g_score.get(cur, 1e18):
            continue
        for dr_i, dc_i, cost in neighbors:
            nr, nc = cur[0] + dr_i, cur[1] + dc_i
            nxt = (nr, nc)
            if not (0 <= nr < rows and 0 <= nc < cols):
                continue
            if blocked_arr[nr, nc] and nxt != goal_rc:
                continue
            if land_prep0.intersects(LineString([to_ll(*cur), to_ll(*nxt)])):
                continue
            ng = cur_g + cost
            if ng < g_score.get(nxt, 1e18):
                g_score[nxt] = ng
                came_from[nxt] = cur
                heapq.heappush(pq, (ng + math.hypot(goal_rc[0] - nr, goal_rc[1] - nc), ng, nxt))

    if not found:
        return None

    grid_path = []
    cur = goal_rc
    while cur in came_from:
        grid_path.append(to_ll(*cur))
        cur = came_from[cur]
    grid_path.append(to_ll(*start_rc))
    grid_path.reverse()

    p0_sea = to_ll(*start_rc)
    p1_sea = to_ll(*goal_rc)
    raw_chain = [p0_sea] + grid_path[1:-1] + [p1_sea]

    # String-pulling: pastikan setiap segmen lulus cek poligon daratan asli (land_prep0)
    simplified = [raw_chain[0]]
    idx = 0
    while idx < len(raw_chain) - 1:
        far = idx + 1
        for test_i in range(len(raw_chain) - 1, idx + 1, -1):
            cand_line = LineString([raw_chain[idx], raw_chain[test_i]])
            if not land_prep0.intersects(cand_line):
                far = test_i
                break
        simplified.append(raw_chain[far])
        idx = far

    if simplified[0] != p0 and not land_prep0.intersects(LineString([p0, simplified[0]])):
        simplified.insert(0, p0)
    if simplified[-1] != p1 and not land_prep0.intersects(LineString([simplified[-1], p1])):
        simplified.append(p1)
    return simplified


def _route_leg_avoid_land(
    p0: Tuple[float, float],
    p1: Tuple[float, float],
    geojson_path: str = "ne_50m_admin_0_countries.geojson",
    buffer_deg: float = 0.015,
) -> List[Tuple[float, float]]:
    for buf, margin in ((buffer_deg, 16.0), (0.005, 22.0), (0.0, 28.0)):
        res = _astar_ocean_path(p0, p1, geojson_path=geojson_path, buffer_deg=buf, margin_deg=margin)
        if res is not None:
            return res
    return [p0, p1]


def route_maritime_waypoints(
    waypoints: Sequence[Sequence[float]],
    geojson_path: str = "ne_50m_admin_0_countries.geojson",
    avoid_land: bool = True,
    buffer_deg: float = 0.015,
) -> List[Tuple[float, float]]:
    pts = [(float(w[0]), float(w[1])) for w in waypoints]
    if not avoid_land or len(pts) < 2:
        return pts
    cache_key = (tuple(pts), os.path.abspath(geojson_path), round(buffer_deg, 4))
    if cache_key in _SEA_ROUTE_CACHE:
        return _SEA_ROUTE_CACHE[cache_key]

    out: List[Tuple[float, float]] = [pts[0]]
    for i in range(len(pts) - 1):
        leg = _route_leg_avoid_land(out[-1], pts[i + 1], geojson_path=geojson_path, buffer_deg=buffer_deg)
        if i == 0:
            out = list(leg)
        else:
            out.extend(leg[1:])
    _SEA_ROUTE_CACHE[cache_key] = out
    return out


# ==============================================================================
# 2. SUPERSAMPLED VECTOR SPRITES (PESAWAT & KAPAL)
# ==============================================================================
def _render_aircraft_sprite(
    aircraft: str,
    size_px: float,
    angle_rad: float,
    color_rgb: Tuple[int, int, int],
    accent_rgb: Tuple[int, int, int],
    bank: float = 0.0,
    shadow_only: bool = False,
    shadow_alpha: int = 120,
    strobe_on: bool = False,
) -> Image.Image:
    ss = 3
    dim = max(32, int(math.ceil(size_px * 2.5)))
    hr = dim * ss
    img = Image.new("RGBA", (hr, hr), (0, 0, 0, 0))
    dr = ImageDraw.Draw(img, "RGBA")

    cx = cy = hr * 0.5
    sc = (size_px * ss) / 36.0
    cos_a = math.cos(angle_rad)
    sin_a = math.sin(angle_rad)
    bank_sq = 1.0 - min(0.30, abs(bank) * 0.24)

    def xf(poly: Sequence[Tuple[float, float]]) -> List[Tuple[float, float]]:
        out = []
        for lx, ly in poly:
            ly_b = ly * bank_sq
            rx = (lx * cos_a - ly_b * sin_a) * sc + cx
            ry = (lx * sin_a + ly_b * cos_a) * sc + cy
            out.append((rx, ry))
        return out

    kind = str(aircraft).lower().strip()
    if kind == "jet":
        body = [
            (20, 0), (11, -2.4), (3, -3.2), (-4, -14.5), (-9, -14.5),
            (-6, -3.5), (-13, -3.0), (-17, -7.8), (-19.5, -7.8),
            (-16.5, -1.6), (-18.5, 0), (-16.5, 1.6), (-19.5, 7.8),
            (-17, 7.8), (-13, 3.0), (-6, 3.5), (-9, 14.5), (-4, 14.5),
            (3, 3.2), (11, 2.4),
        ]
        cockpit = [(12.5, 0), (8.5, -1.2), (5.5, 0), (8.5, 1.2)]
        engines = []
    elif kind == "cargo":
        body = [
            (18.5, 0), (15.0, -3.2), (5.0, -3.6), (0.0, -18.5), (-4.5, -18.5),
            (-3.2, -3.6), (-12.5, -3.0), (-16.5, -8.5), (-19.0, -8.5),
            (-16.8, -1.8), (-18.5, 0), (-16.8, 1.8), (-19.0, 8.5),
            (-16.5, 8.5), (-12.5, 3.0), (-3.2, 3.6), (-4.5, 18.5),
            (0.0, 18.5), (5.0, 3.6), (15.0, 3.2),
        ]
        cockpit = [(15.2, -1.4), (13.2, -2.0), (13.2, 2.0), (15.2, 1.4)]
        engines = [
            [(4.5, -7.5), (1.0, -7.5), (1.0, -5.8), (4.5, -5.8)],
            [(4.5, 5.8), (1.0, 5.8), (1.0, 7.5), (4.5, 7.5)],
            [(2.5, -12.5), (-0.8, -12.5), (-0.8, -10.8), (2.5, -10.8)],
            [(2.5, 10.8), (-0.8, 10.8), (-0.8, 12.5), (2.5, 12.5)],
        ]
    elif kind == "drone":
        body = [
            (16, 0), (9, -2.2), (2, -2.5), (-1, -19.5), (-4, -19.5),
            (-2.5, -2.5), (-13, -1.8), (-17.5, -6.5), (-19, -5.5),
            (-15.5, 0), (-19, 5.5), (-17.5, 6.5), (-13, 1.8),
            (-2.5, 2.5), (-4, 19.5), (-1, 19.5), (2, 2.5), (9, 2.2),
        ]
        cockpit = [(10, -1.0), (7, -1.0), (7, 1.0), (10, 1.0)]
        engines = []
    else:  # "airliner"
        body = [
            (20.0, 0.0), (16.5, -2.2), (10.0, -2.8), (4.5, -2.9),
            (-2.8, -17.5), (-6.8, -17.5), (-2.2, -2.9), (-11.5, -2.3),
            (-16.2, -8.2), (-18.8, -8.2), (-16.0, -1.6), (-18.8, 0.0),
            (-16.0, 1.6), (-18.8, 8.2), (-16.2, 8.2), (-11.5, 2.3),
            (-2.2, 2.9), (-6.8, 17.5), (-2.8, 17.5), (4.5, 2.9),
            (10.0, 2.8), (16.5, 2.2),
        ]
        cockpit = [(16.5, 0.0), (14.2, -1.4), (13.0, -1.2), (13.0, 1.2), (14.2, 1.4)]
        engines = [
            [(3.0, -8.2), (-1.2, -8.2), (-1.2, -6.2), (3.0, -6.2)],
            [(3.0, 6.2), (-1.2, 6.2), (-1.2, 8.2), (3.0, 8.2)],
        ]

    if shadow_only:
        sh_col = (4, 8, 16, int(max(0, min(255, shadow_alpha))))
        dr.polygon(xf(body), fill=sh_col)
    else:
        dr.polygon(xf(body), fill=color_rgb + (255,), outline=(12, 18, 30, 220))
        stripe = [(14.0, -0.5), (-14.5, -0.5), (-14.5, 0.5), (14.0, 0.5)]
        dr.polygon(xf(stripe), fill=accent_rgb + (185,))
        for eng in engines:
            dr.polygon(xf(eng), fill=(45, 55, 72, 240))
        dr.polygon(xf(cockpit), fill=(15, 24, 38, 235))

        wt_l = xf([(-4.8, -16.8)])[0]
        wt_r = xf([(-4.8, 16.8)])[0]
        r_nav = max(2.2, 1.6 * sc)
        dr.ellipse([wt_l[0] - r_nav, wt_l[1] - r_nav, wt_l[0] + r_nav, wt_l[1] + r_nav], fill=(255, 75, 75, 235))
        dr.ellipse([wt_r[0] - r_nav, wt_r[1] - r_nav, wt_r[0] + r_nav, wt_r[1] + r_nav], fill=(75, 245, 130, 235))
        if strobe_on:
            r_st = r_nav * 2.4
            for wt in (wt_l, wt_r):
                dr.ellipse([wt[0] - r_st, wt[1] - r_st, wt[0] + r_st, wt[1] + r_st], fill=(255, 255, 255, 210))

    return img.resize((dim, dim), Image.Resampling.LANCZOS)


def _render_ship_sprite(
    vessel: str,
    size_px: float,
    angle_rad: float,
    color_rgb: Tuple[int, int, int],
    accent_rgb: Tuple[int, int, int],
) -> Image.Image:
    ss = 3
    dim = max(32, int(math.ceil(size_px * 2.4)))
    hr = dim * ss
    img = Image.new("RGBA", (hr, hr), (0, 0, 0, 0))
    dr = ImageDraw.Draw(img, "RGBA")

    cx = cy = hr * 0.5
    sc = (size_px * ss) / 36.0
    cos_a = math.cos(angle_rad)
    sin_a = math.sin(angle_rad)

    def xf(poly: Sequence[Tuple[float, float]]) -> List[Tuple[float, float]]:
        return [((lx * cos_a - ly * sin_a) * sc + cx, (lx * sin_a + ly * cos_a) * sc + cy) for lx, ly in poly]

    kind = str(vessel).lower().strip()
    if kind == "warship":
        hull = [(21, 0), (12, -3.8), (-15, -4.0), (-18.5, -2.5), (-18.5, 2.5), (-15, 4.0), (12, 3.8)]
        deck = [(16, 0), (10, -2.8), (-15, -2.9), (-15, 2.9), (10, 2.8)]
        dr.polygon(xf(hull), fill=(62, 74, 88, 255), outline=(10, 16, 26, 235))
        dr.polygon(xf(deck), fill=(96, 110, 126, 255))
        dr.polygon(xf([(4, -2.0), (-4, -2.0), (-4, 2.0), (4, 2.0)]), fill=(140, 154, 170, 255))
        dr.polygon(xf([(-10, -1.8), (-15, -1.8), (-15, 1.8), (-10, 1.8)]), fill=(70, 82, 95, 255))
        pt = xf([(11.5, 0)])[0]
        r_g = max(2.0, 1.4 * sc)
        dr.ellipse([pt[0] - r_g, pt[1] - r_g, pt[0] + r_g, pt[1] + r_g], fill=accent_rgb + (245,))
    elif kind == "tanker":
        hull = [(19.5, 0), (13.5, -6.0), (-15.5, -6.0), (-18.5, -4.0), (-18.5, 4.0), (-15.5, 6.0), (13.5, 6.0)]
        deck = [(15.5, 0), (11.5, -4.7), (-13.5, -4.7), (-13.5, 4.7), (11.5, 4.7)]
        dr.polygon(xf(hull), fill=(150, 42, 42, 255), outline=(12, 18, 28, 235))
        dr.polygon(xf(deck), fill=color_rgb + (255,))
        dr.polygon(xf([(11, -0.7), (-9, -0.7), (-9, 0.7), (11, 0.7)]), fill=(235, 240, 248, 220))
        dr.polygon(xf([(-10.5, -4.2), (-15.0, -4.2), (-15.0, 4.2), (-10.5, 4.2)]), fill=(248, 250, 252, 255))
    elif kind == "explorer":
        hull = [(19, 0), (10, -5.2), (-13, -4.5), (-16, -2.5), (-16, 2.5), (-13, 4.5), (10, 5.2)]
        dr.polygon(xf(hull), fill=(120, 74, 42, 255), outline=(25, 15, 8, 235))
        sail1 = [(6.5, -7.2), (3.5, -6.5), (3.5, 6.5), (6.5, 7.2)]
        sail2 = [(-2.5, -8.5), (-6.0, -7.5), (-6.0, 7.5), (-2.5, 8.5)]
        dr.polygon(xf(sail1), fill=(248, 241, 224, 245), outline=(85, 65, 45, 200))
        dr.polygon(xf(sail2), fill=(252, 246, 232, 250), outline=(85, 65, 45, 200))
    else:  # "cargo"
        hull = [(20.0, 0.0), (13.0, -5.6), (-16.0, -5.6), (-18.5, -3.8), (-18.5, 3.8), (-16.0, 5.6), (13.0, 5.6)]
        deck = [(16.0, 0.0), (11.5, -4.5), (-14.5, -4.5), (-14.5, 4.5), (11.5, 4.5)]
        dr.polygon(xf(hull), fill=(26, 36, 52, 255), outline=(8, 12, 20, 240))
        dr.polygon(xf(deck), fill=color_rgb + (255,))
        boxes = [
            ((9.5, -3.5), (4.5, -0.5), accent_rgb),
            ((9.5, 0.5), (4.5, 3.5), (235, 94, 72)),
            ((3.5, -3.5), (-2.0, -0.5), (72, 185, 215)),
            ((3.5, 0.5), (-2.0, 3.5), accent_rgb),
            ((-3.0, -3.5), (-8.5, -0.5), (235, 94, 72)),
            ((-3.0, 0.5), (-8.5, 3.5), (242, 201, 76)),
        ]
        for (x1, y1), (x2, y2), c_box in boxes:
            dr.polygon(xf([(x1, y1), (x2, y1), (x2, y2), (x1, y2)]), fill=c_box + (250,), outline=(18, 24, 34, 180))
        dr.polygon(xf([(-10.0, -4.0), (-14.2, -4.0), (-14.2, 4.0), (-10.0, 4.0)]), fill=(246, 250, 255, 255))
        dr.polygon(xf([(-11.4, -2.5), (-12.8, -2.5), (-12.8, 2.5), (-11.4, 2.5)]), fill=(40, 56, 78, 230))

    return img.resize((dim, dim), Image.Resampling.LANCZOS)


# ==============================================================================
# 3. HELPER VISUAL: HUD ANTI-CLIPPING, ARRIVAL RING & DASHED PATH
# ==============================================================================
def _draw_endpoint_pulse(
    dr: ImageDraw.ImageDraw,
    x: float,
    y: float,
    k: float,
    color_rgb: Tuple[int, int, int],
    t: float,
    active: bool = True,
    alpha_mul: float = 1.0,
    arrival_burst: float = 0.0,
):
    if alpha_mul <= 0.01:
        return
    r_core = 4.5 * k
    dr.ellipse(
        [x - r_core, y - r_core, x + r_core, y + r_core],
        fill=color_rgb + (int(245 * alpha_mul),),
        outline=(10, 16, 26, int(230 * alpha_mul)),
    )
    if active:
        phase = (t * 0.85) % 1.0
        r_ring = (6.0 + 22.0 * ease_out(phase)) * k
        a_ring = int(185 * (1.0 - phase) * alpha_mul)
        if a_ring > 4:
            dr.ellipse([x - r_ring, y - r_ring, x + r_ring, y + r_ring], outline=color_rgb + (a_ring,), width=max(1, int(2.0 * k)))

    # Shockwave tiba saat kendaraan menyentuh tujuan
    if 0.0 < arrival_burst < 1.0:
        r_b = (8.0 + 44.0 * ease_out(arrival_burst)) * k
        a_b = int(220 * (1.0 - arrival_burst) * alpha_mul)
        if a_b > 4:
            dr.ellipse([x - r_b, y - r_b, x + r_b, y + r_b], outline=(255, 255, 255, a_b), width=max(1, int(2.4 * k)))


def _resolve_hud_offset(hud_pos: str, custom_offset, heading_rad: float) -> Tuple[float, float]:
    if custom_offset is not None:
        return float(custom_offset[0]), float(custom_offset[1])
    mode = str(hud_pos or "auto").lower().strip()
    if mode == "above":
        return (28.0, -34.0)
    if mode == "below":
        return (28.0, 34.0)
    if mode == "left":
        return (-28.0, -24.0)
    if mode == "right":
        return (34.0, -24.0)
    # "auto": letakkan HUD berlawanan arah gerak vertikal agar tidak menutupi jalur depan
    dy = -34.0 if math.sin(heading_rad) >= -0.15 else 34.0
    dx = 32.0 if math.cos(heading_rad) >= -0.35 else -32.0
    return (dx, dy)


def _draw_telemetry_hud(
    canvas,
    anchor_xy: Tuple[float, float],
    title: str,
    subtitle: str,
    accent_rgb: Tuple[int, int, int],
    k: float,
    W: int,
    H: int,
    alpha: float,
    offset_xy: Tuple[float, float] = (32.0, -34.0),
    renderer=None,
):
    if alpha <= 0.01 or (not title and not subtitle):
        return

    ax, ay = float(anchor_xy[0]), float(anchor_xy[1])
    # Hitung faktor visibilitas viewport: otomatis fade-out mulus jika kendaraan keluar layar
    margin_in = 36.0 * k
    margin_out = 28.0 * k
    vis_x = clamp01((ax + margin_out) / (margin_in + margin_out)) * clamp01((W - ax + margin_out) / (margin_in + margin_out))
    vis_y = clamp01((ay + margin_out) / (margin_in + margin_out)) * clamp01((H - ay + margin_out) / (margin_in + margin_out))
    vis_alpha = alpha * vis_x * vis_y
    if vis_alpha <= 0.02:
        return

    f_title = _vfx_font("sans_bold", int(14.5 * k))
    f_sub = _vfx_font("mono_bold", int(12.0 * k))
    pad_x = int(11 * k)
    pad_y = int(7 * k)
    tw = max(int(f_title.getlength(title)) if title else 0, int(f_sub.getlength(subtitle)) if subtitle else 0)
    bw = tw + pad_x * 2 + int(8 * k)
    bh = pad_y * 2 + (int(18 * k) if title else 0) + (int(15 * k) if subtitle else 0)

    ox, oy = offset_xy[0] * k, offset_xy[1] * k
    bx = (ax + ox) if ox >= 0 else (ax + ox - bw)
    by = (ay + oy - bh) if oy < 0 else (ay + oy)

    # Flip sisi secara cerdas jika dekat tepi layar (tanpa memaksa menempel pojok)
    if bx + bw > W - 18 * k:
        bx = ax - abs(ox) - bw
    if bx < 18 * k:
        bx = ax + abs(ox)
    # Hindari zona judul utama di kiri atas layar (x < 46% W dan y < 23% H)
    if bx < W * 0.46 and by < H * 0.23:
        by = max(ay + 26 * k, H * 0.24)
    if by < 18 * k:
        by = ay + abs(oy)
    if by + bh > H - 18 * k:
        by = ay - abs(oy) - bh

    bx = max(14.0, min(W - bw - 14.0, bx))
    by = max(14.0, min(H - bh - 14.0, by))
    if renderer is not None and hasattr(renderer, "box_overlaps"):
        if renderer.box_overlaps((bx, by, bx + bw, by + bh), pad=4.0 * k):
            alt_by = ay + abs(oy) if by < ay else ay - abs(oy) - bh
            alt_by = max(14.0, min(H - bh - 14.0, alt_by))
            if not renderer.box_overlaps((bx, alt_by, bx + bw, alt_by + bh), pad=4.0 * k):
                by = alt_by
        renderer.reserve_layout_box((bx, by, bx + bw, by + bh))

    x0 = int(max(0, min(ax, bx) - 8 * k))
    y0 = int(max(0, min(ay, by) - 8 * k))
    x1 = int(min(W, max(ax, bx + bw) + 8 * k))
    y1 = int(min(H, max(ay, by + bh) + 8 * k))
    if x1 - x0 < 4 or y1 - y0 < 4:
        return

    layer = Image.new("RGBA", (x1 - x0, y1 - y0), (0, 0, 0, 0))
    dr = ImageDraw.Draw(layer, "RGBA")

    lx0, ly0 = ax - x0, ay - y0
    conn_x = (bx if bx > ax else bx + bw) - x0
    conn_y = (by + bh * 0.5) - y0
    dr.line([(lx0, ly0), (conn_x, conn_y)], fill=accent_rgb + (190,), width=max(1, int(1.5 * k)))
    r_dot = 2.5 * k
    dr.ellipse([lx0 - r_dot, ly0 - r_dot, lx0 + r_dot, ly0 + r_dot], fill=accent_rgb + (240,))

    rx0, ry0 = bx - x0, by - y0
    dr.rounded_rectangle(
        [rx0, ry0, rx0 + bw, ry0 + bh],
        radius=int(6 * k),
        fill=(10, 16, 26, 218),
        outline=(255, 255, 255, 48),
        width=max(1, int(1.2 * k)),
    )
    dr.rounded_rectangle(
        [rx0 + int(3 * k), ry0 + int(4 * k), rx0 + int(6.5 * k), ry0 + bh - int(4 * k)],
        radius=int(2 * k),
        fill=accent_rgb + (255,),
    )
    ty = ry0 + pad_y - int(1 * k)
    tx = rx0 + pad_x + int(4 * k)
    if title:
        dr.text((tx, ty), title, font=f_title, fill=(248, 251, 255, 255))
        ty += int(18 * k)
    if subtitle:
        dr.text((tx, ty), subtitle, font=f_sub, fill=accent_rgb + (242,))

    blit(canvas, Sprite(layer, 0), x0, y0, vis_alpha, 1.0)


def _draw_dashed_path(dr: ImageDraw.ImageDraw, pts: np.ndarray, cum: np.ndarray, d_max: float, color_rgba, width: float, dash_on: float, dash_off: float, phase: float = 0.0):
    period = max(2.0, dash_on + dash_off)
    s0 = -(phase % period)
    w_int = max(1, int(round(width)))
    while s0 < d_max:
        lo = max(0.0, s0)
        hi = min(d_max, s0 + dash_on)
        if hi - lo > 1.0:
            sub = _subpath_between(pts, cum, lo, hi)
            if len(sub) >= 2:
                dr.line([(float(p[0]), float(p[1])) for p in sub], fill=color_rgba, width=w_int, joint="curve")
        s0 += period


# ==============================================================================
# 4. ELEMEN 1: FLIGHT ROUTE
# ==============================================================================
@register_element(
    "flightRoute",
    z_index=46,
    sfx="whoosh",
    doc="Efek pesawat terbang sinematik: Great-Circle arc, 3D altitude shadow, dual contrails, banking, strobe, dan telemetry HUD.",
    schema={
        "from": "[lon, lat] bandara asal",
        "to": "[lon, lat] bandara tujuan",
        "waypoints": "opsional list [[lon, lat], ...] untuk rute transit",
        "dur": "durasi penerbangan (detik, default 4.0)",
        "aircraft": "'airliner' | 'jet' | 'cargo' | 'drone'",
        "color": "warna badan pesawat (default #F8FAFC)",
        "accent": "warna jalur & HUD (default #F4B942)",
        "size": "ukuran dasar pesawat (default 38)",
        "altitude": "tinggi efek bayangan 3D (default 1.0)",
        "contrail": "aktifkan dual engine contrail (default true)",
        "guide": "tampilkan garis rencana rute putus-putus (default true)",
        "label": "teks judul HUD",
        "hudPos": "'auto' | 'above' | 'below' | 'left' | 'right'",
        "showHud": "tampilkan telemetry HUD (default true)",
    },
    example={
        "t": 0.4,
        "from": [106.845, -6.208],
        "to": [151.209, -33.868],
        "dur": 5.5,
        "aircraft": "airliner",
        "accent": "#F4B942",
        "hudPos": "above",
        "label": "GA-712 · JKT → SYD",
    },
)
def draw_flight_route(R, ctx, it):
    canvas, cam, t = ctx.canvas, ctx.cam, ctx.t
    t0, until = get_t(it), get_until(it, ctx.send)
    a = env(t, t0, until, 0.25, 0.35)
    if a <= 0.0:
        return

    raw_wps = it.get("waypoints")
    if not raw_wps:
        if "from" not in it or "to" not in it:
            return
        raw_wps = [it["from"], it["to"]]
    if len(raw_wps) < 2:
        return

    k = R.k
    dur = max(0.2, float(it.get("dur", 4.0)))
    elapsed = max(0.0, t - t0)
    raw_u = clamp01(elapsed / dur)
    u = ease_io(raw_u)

    geo_pts: List[Tuple[float, float]] = []
    for i in range(len(raw_wps) - 1):
        seg_pts = _slerp_great_circle(raw_wps[i][0], raw_wps[i][1], raw_wps[i + 1][0], raw_wps[i + 1][1], n=84)
        geo_pts.extend(seg_pts[1:] if i > 0 else seg_pts)

    pts = _project_lonlats_to_screen(cam, geo_pts)
    cum, total = _polyline_metrics(pts)
    if total < 2.0:
        return

    body_col = col(it.get("color"), (248, 250, 252))
    accent_col = col(it.get("accent"), (244, 185, 66))
    aircraft = str(it.get("aircraft", "airliner"))
    base_size = float(it.get("size", 38.0)) * k
    alt_mul = float(it.get("altitude", 1.0))

    alt = (math.sin(math.pi * u) ** 0.72) if (0.0 < u < 1.0) else 0.0
    plane_scale = lerp(0.76, 1.18, alt)
    cur_dist = u * total
    pos, heading, bank = _sample_polyline_at(pts, cum, cur_dist)

    route_layer = Image.new("RGBA", (R.W, R.H), (0, 0, 0, 0))
    dr = ImageDraw.Draw(route_layer, "RGBA")

    if it.get("guide", True):
        _draw_dashed_path(dr, pts, cum, total, accent_col + (78,), max(1.5, 2.2 * k), 12 * k, 10 * k, phase=0.0)

    if cur_dist > 1.5:
        trav = _subpath_between(pts, cum, 0.0, cur_dist)
        if len(trav) >= 2:
            xy_trav = [(float(p[0]), float(p[1])) for p in trav]
            dr.line(xy_trav, fill=accent_col + (55,), width=max(2, int(8.5 * k)), joint="curve")
            dr.line(xy_trav, fill=accent_col + (215,), width=max(1, int(2.8 * k)), joint="curve")

    arr_burst = clamp01((elapsed - dur) / 0.9) if elapsed >= dur else 0.0
    _draw_endpoint_pulse(dr, float(pts[0, 0]), float(pts[0, 1]), k, accent_col, t, active=(raw_u < 0.98), alpha_mul=1.0)
    _draw_endpoint_pulse(
        dr, float(pts[-1, 0]), float(pts[-1, 1]), k, accent_col, t + 0.4,
        active=(raw_u >= 0.95), alpha_mul=(1.0 if raw_u >= 0.95 else 0.55), arrival_burst=arr_burst,
    )

    if it.get("contrail", True) and cur_dist > 4.0 and alt > 0.08:
        tail_px = min(cur_dist, max(115.0 * k, total * 0.28))
        n_steps = 28
        ds = np.linspace(max(0.0, cur_dist - tail_px), cur_dist, n_steps)
        left_pts, right_pts = [], []
        wing_sep = 6.2 * (base_size / 36.0) * plane_scale
        for idx_s, d_s in enumerate(ds):
            p_s, ang_s, _ = _sample_polyline_at(pts, cum, float(d_s))
            nx_s, ny_s = -math.sin(ang_s), math.cos(ang_s)
            age = 1.0 - (idx_s / max(1, n_steps - 1))
            spread = wing_sep * (1.0 + age * 0.45)
            wobble = math.sin(d_s * 0.08 - t * 3.0) * (1.4 * k * age)
            left_pts.append((p_s[0] + nx_s * (spread + wobble), p_s[1] + ny_s * (spread + wobble)))
            right_pts.append((p_s[0] - nx_s * (spread - wobble), p_s[1] - ny_s * (spread - wobble)))

        for idx_s in range(n_steps - 1):
            frac = (idx_s + 1) / float(n_steps - 1)
            c_alpha = int(175 * (frac ** 1.5) * min(1.0, alt * 1.4))
            w_c = max(1, int((1.6 + (1.0 - frac) * 3.8) * k))
            if c_alpha > 4:
                dr.line([left_pts[idx_s], left_pts[idx_s + 1]], fill=(240, 247, 255, c_alpha), width=w_c)
                dr.line([right_pts[idx_s], right_pts[idx_s + 1]], fill=(240, 247, 255, c_alpha), width=w_c)

    blit(canvas, Sprite(route_layer, 0), 0, 0, a, 1.0)

    sh_dx = (5.0 + 34.0 * alt * alt_mul) * k
    sh_dy = (6.0 + 40.0 * alt * alt_mul) * k
    sh_alpha = int(lerp(155, 68, alt))
    sh_spr = _render_aircraft_sprite(
        aircraft=aircraft,
        size_px=base_size * lerp(0.74, 0.94, alt),
        angle_rad=heading,
        color_rgb=(0, 0, 0),
        accent_rgb=(0, 0, 0),
        bank=bank,
        shadow_only=True,
        shadow_alpha=sh_alpha,
    )
    blur_r = max(0.8, (1.4 + 6.5 * alt * alt_mul) * k)
    pad_sh = int(math.ceil(blur_r * 3))
    sh_padded = Image.new("RGBA", (sh_spr.width + pad_sh * 2, sh_spr.height + pad_sh * 2), (0, 0, 0, 0))
    sh_padded.paste(sh_spr, (pad_sh, pad_sh))
    sh_padded = sh_padded.filter(ImageFilter.GaussianBlur(radius=blur_r))
    blit(canvas, Sprite(sh_padded, 0), pos[0] + sh_dx - sh_padded.width / 2.0, pos[1] + sh_dy - sh_padded.height / 2.0, a, 1.0)

    strobe_on = ((t - t0) % 1.15) < 0.10
    plane_img = _render_aircraft_sprite(
        aircraft=aircraft,
        size_px=base_size * plane_scale,
        angle_rad=heading,
        color_rgb=body_col,
        accent_rgb=accent_col,
        bank=bank,
        shadow_only=False,
        strobe_on=strobe_on,
    )
    blit(canvas, Sprite(plane_img, 0), pos[0] - plane_img.width / 2.0, pos[1] - plane_img.height / 2.0, a, 1.0)

    if it.get("showHud", True):
        total_km = _path_distance_km(raw_wps)
        traveled_km = total_km * u
        fl_val = int(round(alt * float(it.get("cruiseFL", 360))))
        hdg = _compass_deg(heading)
        lbl = str(it.get("label", "FLIGHT TRACK"))
        sub = f"FL{fl_val:03d} · HDG {hdg:03d}° · {traveled_km:,.0f}/{total_km:,.0f} KM" if raw_u < 0.99 else f"LANDED · {total_km:,.0f} KM"
        hud_off = _resolve_hud_offset(it.get("hudPos", "auto"), it.get("hudOffset"), heading)
        _draw_telemetry_hud(canvas, (pos[0], pos[1]), lbl, sub, accent_col, k, R.W, R.H, a * clamp01((t - t0) / 0.45), hud_off, renderer=R)


# ==============================================================================
# 5. ELEMEN 2: SHIP ROUTE
# ==============================================================================
@register_element(
    "shipRoute",
    z_index=42,
    sfx="marker",
    doc="Efek kapal berlayar sinematik: Catmull-Rom sea-lane, Kelvin V-wake (±19.5°), bow wave, bobbing, sonar pulse, dan maritime HUD.",
    schema={
        "waypoints": "list titik laut [[lon, lat], ...] agar menghindari daratan",
        "from": "opsional [lon, lat]",
        "to": "opsional [lon, lat]",
        "dur": "durasi pelayaran (detik, default 5.5)",
        "vessel": "'cargo' | 'tanker' | 'warship' | 'explorer'",
        "color": "warna dek kapal (default #2A4365)",
        "accent": "warna rute maritim & HUD (default #55D6C2)",
        "size": "ukuran kapal (default 36)",
        "wake": "aktifkan efek Kelvin V-wake & riak ombak (default true)",
        "sonar": "aktifkan cincin sonar/radar (default false)",
        "label": "teks judul HUD",
        "hudPos": "'auto' | 'above' | 'below' | 'left' | 'right'",
        "showHud": "tampilkan maritime HUD (default true)",
    },
    example={
        "t": 0.3,
        "waypoints": [[106.88, -6.10], [105.60, -5.80], [104.20, 0.85], [103.85, 1.25]],
        "dur": 6.0,
        "vessel": "cargo",
        "accent": "#55D6C2",
        "sonar": True,
        "hudPos": "below",
        "label": "MV NUSANTARA · SELAT MALAKA",
    },
)
def draw_ship_route(R, ctx, it):
    canvas, cam, t = ctx.canvas, ctx.cam, ctx.t
    t0, until = get_t(it), get_until(it, ctx.send)
    a = env(t, t0, until, 0.25, 0.35)
    if a <= 0.0:
        return

    raw_wps = it.get("waypoints")
    if not raw_wps:
        if "from" not in it or "to" not in it:
            return
        raw_wps = [it["from"], it["to"]]
    if len(raw_wps) < 2:
        return

    k = R.k
    dur = max(0.2, float(it.get("dur", 5.5)))
    elapsed = max(0.0, t - t0)
    raw_u = clamp01(elapsed / dur)
    u = ease_io(raw_u)

    gj_path = getattr(getattr(R, "world", None), "path", "ne_50m_admin_0_countries.geojson")
    avoid_land = bool(it.get("avoidLand", True))
    safe_wps = route_maritime_waypoints(
        raw_wps,
        geojson_path=gj_path,
        avoid_land=avoid_land,
        buffer_deg=float(it.get("landBuffer", 0.015)),
    )
    lons = _unwrap_lons([p[0] for p in safe_wps], cam.cx)
    merc_pts = np.column_stack([lons, [merc(p[1]) for p in safe_wps]])
    smooth_world = _catmull_rom_chain(merc_pts, samples_per_seg=36, alpha=0.25)
    # Spline Guard: jika lengkungan Catmull-Rom menyerempet daratan, gunakan jalur segmen laut langsung
    if avoid_land and len(safe_wps) > 2:
        try:
            from shapely.geometry import LineString
            _, land_prep0 = _get_land_union_deg(gj_path, buffer_deg=0.01)
            chk_lats = [math.degrees(2.0 * math.atan(math.exp(math.radians(my))) - math.pi / 2.0) for my in smooth_world[:, 1]]
            chk_lons = [((lx + 180.0) % 360.0) - 180.0 for lx in smooth_world[:, 0]]
            if land_prep0.intersects(LineString(list(zip(chk_lons, chk_lats)))):
                segs = []
                for si in range(len(merc_pts) - 1):
                    ts = np.linspace(0.0, 1.0, 28, endpoint=(si == len(merc_pts) - 2))
                    segs.append(merc_pts[si][None, :] * (1.0 - ts[:, None]) + merc_pts[si + 1][None, :] * ts[:, None])
                smooth_world = np.vstack(segs)
        except ImportError:
            pass
        except Exception as _exc:
            logger.warning("[draw_ship_route] gagal memproses geometri spasial: %s", _exc)
            pass
    pts = cam.arr(smooth_world)
    cum, total = _polyline_metrics(pts)
    if total < 2.0:
        return

    deck_col = col(it.get("color"), (45, 72, 102))
    accent_col = col(it.get("accent"), (85, 214, 194))
    vessel = str(it.get("vessel", "cargo"))
    base_size = float(it.get("size", 36.0)) * k

    cur_dist = u * total
    pos, heading, _ = _sample_polyline_at(pts, cum, cur_dist)
    bob_ang = math.sin(t * 2.8) * 0.028 if raw_u < 0.99 else 0.0
    heading_bob = heading + bob_ang

    layer = Image.new("RGBA", (R.W, R.H), (0, 0, 0, 0))
    dr = ImageDraw.Draw(layer, "RGBA")

    if it.get("guide", True):
        _draw_dashed_path(dr, pts, cum, total, accent_col + (75,), max(1.4, 2.0 * k), 10 * k, 10 * k, phase=0.0)
    if cur_dist > 1.5:
        _draw_dashed_path(dr, pts, cum, cur_dist, accent_col + (210,), max(1.8, 3.0 * k), 16 * k, 8 * k, phase=-t * 18.0 * k)

    arr_burst = clamp01((elapsed - dur) / 0.9) if elapsed >= dur else 0.0
    _draw_endpoint_pulse(dr, float(pts[0, 0]), float(pts[0, 1]), k, accent_col, t, active=(raw_u < 0.98), alpha_mul=0.95)
    _draw_endpoint_pulse(
        dr, float(pts[-1, 0]), float(pts[-1, 1]), k, accent_col, t + 0.5,
        active=(raw_u >= 0.95), alpha_mul=(1.0 if raw_u >= 0.95 else 0.55), arrival_burst=arr_burst,
    )

    if it.get("wake", True) and 0.005 < raw_u < 0.995:
        cos_h, sin_h = math.cos(heading), math.sin(heading)
        stern_x = pos[0] - cos_h * (base_size * 0.42)
        stern_y = pos[1] - sin_h * (base_size * 0.42)
        bow_x = pos[0] + cos_h * (base_size * 0.52)
        bow_y = pos[1] + sin_h * (base_size * 0.52)

        wake_len = min(max(55.0 * k, base_size * 2.5), max(12.0 * k, cur_dist * 0.95))
        kelvin_angle = math.radians(19.5)

        for side in (-1.0, 1.0):
            arm_ang = heading + math.pi + side * kelvin_angle
            ca, sa = math.cos(arm_ang), math.sin(arm_ang)
            n_seg = 12
            for s in range(n_seg):
                f0 = s / float(n_seg)
                f1 = (s + 1) / float(n_seg)
                d0, d1 = f0 * wake_len, f1 * wake_len
                wob0 = math.sin(f0 * 14.0 - t * 6.5) * (1.8 * k * f0)
                wob1 = math.sin(f1 * 14.0 - t * 6.5) * (1.8 * k * f1)
                px_n, py_n = -sa, ca
                p0 = (stern_x + ca * d0 + px_n * wob0, stern_y + sa * d0 + py_n * wob0)
                p1 = (stern_x + ca * d1 + px_n * wob1, stern_y + sa * d1 + py_n * wob1)
                alpha_w = int(175 * ((1.0 - f0) ** 1.45))
                w_w = max(1, int((2.6 - 1.4 * f0) * k))
                if alpha_w > 4:
                    dr.line([p0, p1], fill=(215, 245, 255, alpha_w), width=w_w)

            arm_ang2 = heading + math.pi + side * math.radians(27.0)
            ca2, sa2 = math.cos(arm_ang2), math.sin(arm_ang2)
            p_end2 = (stern_x + ca2 * (wake_len * 0.65), stern_y + sa2 * (wake_len * 0.65))
            dr.line([(stern_x, stern_y), p_end2], fill=(175, 230, 250, 58), width=max(1, int(3.2 * k)))

        foam_len = min(cur_dist, wake_len * 1.15)
        n_foam = 18
        for idx_f in range(n_foam):
            frac = idx_f / float(n_foam)
            d_f = cur_dist - (base_size * 0.42) - frac * foam_len
            if d_f < 0:
                break
            pf, _, _ = _sample_polyline_at(pts, cum, d_f)
            r_f = (2.4 + frac * 4.5 + 0.8 * math.sin(t * 7.0 - idx_f)) * k
            a_f = int(125 * ((1.0 - frac) ** 1.6))
            if a_f > 4:
                dr.ellipse([pf[0] - r_f, pf[1] - r_f, pf[0] + r_f, pf[1] + r_f], fill=(235, 250, 255, a_f))

        for side in (-1.0, 1.0):
            bw_ang = heading + math.pi + side * math.radians(48.0)
            bx2 = bow_x + math.cos(bw_ang) * (base_size * 0.36)
            by2 = bow_y + math.sin(bw_ang) * (base_size * 0.36)
            dr.line([(bow_x, bow_y), (bx2, by2)], fill=(240, 252, 255, 195), width=max(1, int(2.2 * k)))

    if it.get("sonar", False):
        for ring_i in range(2):
            ph = (t * 0.65 + ring_i * 0.5) % 1.0
            r_s = base_size * 0.4 + base_size * 2.2 * ease_out(ph)
            a_s = int(145 * (1.0 - ph))
            if a_s > 4:
                dr.ellipse([pos[0] - r_s, pos[1] - r_s, pos[0] + r_s, pos[1] + r_s], outline=accent_col + (a_s,), width=max(1, int(1.8 * k)))

    r_sh = base_size * 0.42
    dr.ellipse([pos[0] - r_sh + 3 * k, pos[1] - r_sh * 0.6 + 4 * k, pos[0] + r_sh + 3 * k, pos[1] + r_sh * 0.6 + 4 * k], fill=(4, 12, 22, 90))

    blit(canvas, Sprite(layer, 0), 0, 0, a, 1.0)

    ship_img = _render_ship_sprite(
        vessel=vessel,
        size_px=base_size,
        angle_rad=heading_bob,
        color_rgb=deck_col,
        accent_rgb=accent_col,
    )
    blit(canvas, Sprite(ship_img, 0), pos[0] - ship_img.width / 2.0, pos[1] - ship_img.height / 2.0, a, 1.0)

    if it.get("showHud", True):
        total_km = _path_distance_km(safe_wps)
        total_nm = total_km * 0.539957
        traveled_nm = total_nm * u
        hdg = _compass_deg(heading)
        lbl = str(it.get("label", "VESSEL TRACK"))
        sub = f"HDG {hdg:03d}° · {traveled_nm:,.0f}/{total_nm:,.0f} NM" if raw_u < 0.99 else f"DOCKED · {total_nm:,.0f} NM"
        hud_off = _resolve_hud_offset(it.get("hudPos", "auto"), it.get("hudOffset"), heading)
        _draw_telemetry_hud(canvas, (pos[0], pos[1]), lbl, sub, accent_col, k, R.W, R.H, a * clamp01((t - t0) / 0.45), hud_off, renderer=R)
