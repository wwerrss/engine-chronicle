from __future__ import annotations
import logging

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from graphics.typography_engine import load_paired_font
from maps.earth_assets import (
    build_country_highlight_mask,
    load_earth_textures,
    load_world_countries,
)
logger = logging.getLogger(__name__)

# Equal Earth Constants (Savric et al. 2018)
_EE_A1 = 1.340264
_EE_A2 = -0.081106
_EE_A3 = 0.000893
_EE_A4 = 0.003796
_SQRT3 = math.sqrt(3.0)
_TILT_FOCAL_D = 2.05

DEFAULT_DOCUMENTARY_THEME = "netflix_geopolitical"

CINEMA_STYLES: Dict[str, Dict[str, Any]] = {
        "satellite_natural": {
        "bg_inner": (12, 18, 28),
        "bg_outer": (3, 5, 10),
        "ocean_deep": (0.016, 0.032, 0.064),
        "ocean_shallow": (0.042, 0.095, 0.155),
        "land_base": (0.24, 0.22, 0.18),
        "land_high": (0.48, 0.44, 0.38),
        "sat_blend": 1.0,
        "sat_raw": True,
        "hillshade_strength": 24.5,
        "spec_strength": 0.44,
        "spec_power": 34.0,
        "night_strength": 0.68,
        "atmo_color": (0.36, 0.64, 0.98),
        "atmo_strength": 0.78,
        "coast_color": (0.14, 0.22, 0.30),
        "coast_alpha": 0.42,
        "border_rgba": (255, 245, 225, 115),
        "highlight_color": (0.92, 0.24, 0.18),
        "highlight_alpha": 0.38,
        "graticule_color": (0.45, 0.60, 0.78),
        "graticule_alpha": 0.06,
        "paper_grain": 0.0,
        "light_dir": (-0.76, 0.28, 0.58),
        "sun_tint": (1.14, 0.96, 0.78),
        "ambient": 0.34,
        "route_core": (125, 225, 255),
        "route_glow": (14, 165, 233),
        "label_text": (250, 248, 242),
        "label_halo": (8, 12, 18),
        "pin_color": (56, 189, 248),
        "horizon_haze": (0.08, 0.11, 0.16),
        "vignette_strength": 0.30,
        "dark_mode": True,
    },
    "netflix_geopolitical": {
        "bg_inner": (10, 15, 25),
        "bg_outer": (4, 6, 11),
        "ocean_deep": (0.031, 0.047, 0.078),       # #080C14
        "ocean_shallow": (0.068, 0.125, 0.192),
        "land_base": (0.078, 0.110, 0.165),        # #0F172A-inspired high-contrast land
        "land_high": (0.168, 0.212, 0.278),
        "sat_blend": 0.16,
        "hillshade_strength": 17.5,
        "spec_strength": 0.36,
        "spec_power": 30.0,
        "night_strength": 1.05,
        "atmo_color": (0.22, 0.58, 0.96),
        "atmo_strength": 0.74,
        "coast_color": (0.30, 0.45, 0.62),
        "coast_alpha": 0.52,
        "border_rgba": (96, 122, 154, 115),        # ~45% opacity crisp borders
        "highlight_color": (0.898, 0.035, 0.078),  # #E50914 Netflix Crimson
        "highlight_alpha": 0.56,
        "graticule_color": (0.28, 0.44, 0.64),
        "graticule_alpha": 0.11,
        "paper_grain": 0.022,
        "light_dir": (-0.64, 0.42, 0.64),
        "ambient": 0.42,
        "route_core": (245, 198, 72),
        "route_glow": (245, 158, 11),
        "label_text": (244, 247, 252),
        "label_halo": (6, 10, 16),
        "pin_color": (229, 9, 20),
        "horizon_haze": (0.035, 0.055, 0.095),
        "vignette_strength": 0.36,
        "dark_mode": True,
    },
    "johnny_harris_editorial": {
        "bg_inner": (22, 27, 34),
        "bg_outer": (11, 14, 18),
        "ocean_deep": (0.115, 0.205, 0.265),
        "ocean_shallow": (0.195, 0.325, 0.405),
        "land_base": (0.855, 0.822, 0.758),
        "land_high": (0.715, 0.665, 0.585),
        "sat_blend": 0.08,
        "hillshade_strength": 17.0,
        "spec_strength": 0.10,
        "spec_power": 18.0,
        "night_strength": 0.0,
        "atmo_color": (0.55, 0.68, 0.78),
        "atmo_strength": 0.26,
        "coast_color": (0.20, 0.24, 0.26),
        "coast_alpha": 0.72,
        "border_rgba": (72, 66, 58, 130),
        "highlight_color": (0.79, 0.30, 0.21),
        "highlight_alpha": 0.74,
        "graticule_color": (0.82, 0.88, 0.92),
        "graticule_alpha": 0.14,
        "paper_grain": 0.055,
        "light_dir": (-0.54, 0.52, 0.66),
        "ambient": 0.62,
        "route_core": (248, 240, 224),
        "route_glow": (208, 78, 52),
        "label_text": (250, 246, 238),
        "label_halo": (18, 24, 30),
        "pin_color": (224, 88, 60),
        "horizon_haze": (0.10, 0.15, 0.20),
        "vignette_strength": 0.26,
        "dark_mode": False,
    },
    "vox_explainer": {
        "bg_inner": (224, 232, 238),
        "bg_outer": (196, 209, 219),
        "ocean_deep": (0.725, 0.808, 0.862),
        "ocean_shallow": (0.825, 0.888, 0.925),
        "land_base": (0.935, 0.918, 0.885),
        "land_high": (0.845, 0.822, 0.778),
        "sat_blend": 0.04,
        "hillshade_strength": 11.5,
        "spec_strength": 0.06,
        "spec_power": 16.0,
        "night_strength": 0.0,
        "atmo_color": (0.78, 0.86, 0.92),
        "atmo_strength": 0.16,
        "coast_color": (0.42, 0.50, 0.56),
        "coast_alpha": 0.62,
        "border_rgba": (120, 128, 136, 135),
        "highlight_color": (0.95, 0.78, 0.25),
        "highlight_alpha": 0.86,
        "graticule_color": (0.35, 0.45, 0.54),
        "graticule_alpha": 0.13,
        "paper_grain": 0.02,
        "light_dir": (-0.50, 0.55, 0.67),
        "ambient": 0.74,
        "route_core": (218, 68, 52),
        "route_glow": (245, 166, 62),
        "label_text": (24, 32, 42),
        "label_halo": (248, 246, 242),
        "pin_color": (218, 68, 52),
        "horizon_haze": (0.78, 0.84, 0.89),
        "vignette_strength": 0.10,
        "dark_mode": False,
    },
}

THEME_ALIASES: Dict[str, str] = {
    "default": "netflix_geopolitical",
    "satellite": "satellite_natural",
    "geolayers": "satellite_natural",
    "golden_hour": "satellite_natural",
    "geopolitical_dark": "netflix_geopolitical",
    "netflix": "netflix_geopolitical",
    "tactical_dark": "netflix_geopolitical",
    "editorial": "johnny_harris_editorial",
    "johnny_harris": "johnny_harris_editorial",
    "vintage_atlas": "johnny_harris_editorial",
    "vox": "vox_explainer",
    "clean_light": "vox_explainer",
    "modern_light": "vox_explainer",
}


def resolve_style(theme: Optional[str] = None) -> Tuple[str, Dict[str, Any]]:
    raw = str(theme or DEFAULT_DOCUMENTARY_THEME).strip().lower()
    key = THEME_ALIASES.get(raw, raw)
    if key not in CINEMA_STYLES:
        key = DEFAULT_DOCUMENTARY_THEME
    return key, CINEMA_STYLES[key]


def apply_3d_tilt(
    sx: float,
    sy: float,
    w: int,
    h: int,
    tilt_deg: float,
    z_lift: float = 0.0,
) -> Tuple[float, float, float, bool]:
    """
    Transformasi perspektif 3D Camera Pitch persis terhadap bidang peta:
    - tilt_deg: sudut miring sumbu X (0..52 derajat)
    - z_lift: elevasi di atas permukaan peta (satuan ternormalisasi terhadap h)
    Mengembalikan (dx, dy, persp_scale, valid).
    """
    theta_deg = max(0.0, min(52.0, float(tilt_deg)))
    if theta_deg <= 1e-4 and abs(z_lift) <= 1e-5:
        return sx, sy, 1.0, True

    cx, cy = w * 0.5, h * 0.5
    inv_h = 1.0 / max(1.0, float(h))
    u = (sx - cx) * inv_h
    v = (sy - cy) * inv_h

    th = math.radians(theta_deg)
    ct = math.cos(th)
    st = math.sin(th)
    D = _TILT_FOCAL_D

    X = u
    Y = v * ct - z_lift * st
    Z = D - v * st - z_lift * ct
    if Z <= 0.18:
        return sx, sy, 0.0, False

    scale = D / Z
    dx = cx + (X * scale) * h
    dy = cy + (Y * scale) * h
    return dx, dy, scale, True


def _inverse_tilt_grid(
    xx: np.ndarray,
    yy: np.ndarray,
    w: int,
    h: int,
    tilt_deg: float,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Memetakan grid layar miring (xx, yy) -> koordinat bidang peta (xx_s, yy_s) + peta kedalaman."""
    theta_deg = max(0.0, min(52.0, float(tilt_deg)))
    if theta_deg <= 1e-4:
        return xx, yy, np.zeros_like(yy, dtype=np.float32)

    cx, cy = w * 0.5, h * 0.5
    inv_h = 1.0 / max(1.0, float(h))
    u_d = (xx - cx) * inv_h
    v_d = (yy - cy) * inv_h

    th = math.radians(theta_deg)
    ct = math.cos(th)
    st = math.sin(th)
    D = _TILT_FOCAL_D

    denom = np.maximum(0.18, D * ct + v_d * st)
    u = (D * ct * u_d) / denom
    v = (D * v_d) / denom

    xx_s = cx + u * h
    yy_s = cy + v * h
    # Faktor kedalaman relatif (0 di tengah/dekat, 1 di horizon atas terjauh)
    depth_far = np.clip((-v_d - 0.08) / 0.44, 0.0, 1.0) * (theta_deg / 45.0)
    return xx_s.astype(np.float32), yy_s.astype(np.float32), depth_far.astype(np.float32)


def _bilinear_sample(arr: np.ndarray, u: np.ndarray, v: np.ndarray) -> np.ndarray:
    H, W = arr.shape[0], arr.shape[1]
    fx = (u % 1.0) * W - 0.5
    fy = np.clip(v, 0.0, 1.0) * H - 0.5
    x0 = np.floor(fx).astype(np.int32)
    y0 = np.floor(fy).astype(np.int32)
    dx = fx - x0
    dy = fy - y0
    x0 = x0 % W
    x1 = (x0 + 1) % W
    y0 = np.clip(y0, 0, H - 1)
    y1 = np.clip(y0 + 1, 0, H - 1)

    if arr.ndim == 3:
        dx = dx[:, None]
        dy = dy[:, None]
    c00 = arr[y0, x0]
    c10 = arr[y0, x1]
    c01 = arr[y1, x0]
    c11 = arr[y1, x1]
    return (c00 * (1.0 - dx) + c10 * dx) * (1.0 - dy) + (c01 * (1.0 - dx) + c11 * dx) * dy


def _ee_forward_scalar(dlon_rad: float, lat_rad: float) -> Tuple[float, float]:
    st = (_SQRT3 * 0.5) * math.sin(lat_rad)
    th = math.asin(max(-1.0, min(1.0, st)))
    t2 = th * th
    t6 = t2 * t2 * t2
    df = _EE_A1 + 3.0 * _EE_A2 * t2 + t6 * (7.0 * _EE_A3 + 9.0 * _EE_A4 * t2)
    x = (2.0 * _SQRT3 * dlon_rad * math.cos(th)) / (3.0 * df)
    y = th * (_EE_A1 + _EE_A2 * t2 + t6 * (_EE_A3 + _EE_A4 * t2))
    return x, y


def _probe_cam_project(cam: Any, lon_deg: float, lat_deg: float, w: int, h: int) -> Optional[Tuple[float, float, bool]]:
    for fn_name in ("project", "lonlat_to_screen", "geo_to_screen", "world_to_screen"):
        fn = getattr(cam, fn_name, None)
        if callable(fn):
            for args in ((lon_deg, lat_deg, w, h), (lon_deg, lat_deg)):
                try:
                    res = fn(*args)
                    if isinstance(res, (tuple, list)) and len(res) >= 2:
                        x, y = float(res[0]), float(res[1])
                        vis = bool(res[2]) if len(res) >= 3 else True
                        if math.isfinite(x) and math.isfinite(y):
                            return x, y, vis
                except Exception as _exc:
                    logger.warning("[_probe_cam_project] gagal menjalankan fn(): %s", _exc)
                    continue
    return None


def _calibrate_camera_scales(cam: Any, w: int, h: int) -> Tuple[float, float, float, float, float, float]:
    lon0 = float(getattr(cam, "center_lon", getattr(cam, "lon", 108.0)))
    lat0 = float(getattr(cam, "center_lat", getattr(cam, "lat", -2.0)))
    zoom = max(0.25, float(getattr(cam, "zoom", 1.5)))
    morph_t = float(np.clip(getattr(cam, "morph_t", 0.0), 0.0, 1.0))

    radius_px = min(w, h) * 0.44 * zoom
    scale_ee = min(w, h) * 0.255 * zoom

    p0 = _probe_cam_project(cam, lon0, lat0, w, h)
    p1 = _probe_cam_project(cam, lon0 + 2.0, lat0, w, h)
    if p0 is not None and p1 is not None:
        dx = abs(p1[0] - p0[0])
        if morph_t < 0.2:
            denom = max(1e-5, math.cos(math.radians(lat0)) * math.sin(math.radians(2.0)))
            est_r = dx / denom
            if 0.12 * min(w, h) <= est_r <= 40.0 * max(w, h):
                radius_px = est_r
        elif morph_t > 0.8:
            ex0, _ = _ee_forward_scalar(0.0, math.radians(lat0))
            ex1, _ = _ee_forward_scalar(math.radians(2.0), math.radians(lat0))
            denom = max(1e-5, abs(ex1 - ex0))
            est_s = dx / denom
            if 0.08 * min(w, h) <= est_s <= 40.0 * max(w, h):
                scale_ee = est_s

    return lon0, lat0, zoom, morph_t, radius_px, scale_ee


def project_point_cinema(
    lon_deg: float,
    lat_deg: float,
    cam: Any,
    w: int,
    h: int,
    tilt_deg: Optional[float] = None,
    z_lift: float = 0.0,
) -> Tuple[float, float, bool]:
    """Proyeksi titik (lon, lat) -> (x, y, visible) konsisten penuh dengan 3D Tilt & Elevasi Z."""
    lon0, lat0, _zoom, morph_t, radius_px, scale_ee = _calibrate_camera_scales(cam, w, h)
    lon0_r = math.radians(lon0)
    lat0_r = math.radians(lat0)
    lon_r = math.radians(lon_deg)
    lat_r = math.radians(lat_deg)

    dlon = ((lon_r - lon0_r + math.pi) % (2.0 * math.pi)) - math.pi

    ox = math.cos(lat_r) * math.sin(dlon)
    oy = math.cos(lat0_r) * math.sin(lat_r) - math.sin(lat0_r) * math.cos(lat_r) * math.cos(dlon)
    cos_c = math.sin(lat0_r) * math.sin(lat_r) + math.cos(lat0_r) * math.cos(lat_r) * math.cos(dlon)
    sx_o = w * 0.5 + ox * radius_px
    sy_o = h * 0.5 - oy * radius_px

    if morph_t <= 1e-4:
        sx, sy, vis = sx_o, sy_o, cos_c > 0.03
    else:
        ex, ey = _ee_forward_scalar(dlon, lat_r)
        _, ey0 = _ee_forward_scalar(0.0, lat0_r)
        sx_e = w * 0.5 + ex * scale_ee
        sy_e = h * 0.5 - (ey - ey0) * scale_ee
        if morph_t >= 1.0 - 1e-4:
            sx, sy, vis = sx_e, sy_e, abs(dlon) < math.pi * 0.99
        else:
            sx = sx_o * (1.0 - morph_t) + sx_e * morph_t
            sy = sy_o * (1.0 - morph_t) + sy_e * morph_t
            vis = (cos_c > -0.15) if morph_t < 0.5 else (abs(dlon) < math.pi * 0.98)

    eff_tilt = float(tilt_deg if tilt_deg is not None else getattr(cam, "tilt_deg", 0.0))
    if vis and (eff_tilt > 1e-4 or abs(z_lift) > 1e-5):
        tx, ty, _sc, ok = apply_3d_tilt(sx, sy, w, h, eff_tilt, z_lift=z_lift)
        return tx, ty, ok
    return sx, sy, vis


class CinemaGlobeRenderer:
    """
    Mesin render dokumenter Netflix Geopolitical (Default) / Johnny Harris / Vox
    dengan True 3D Camera Tilt, Horizon Depth-of-Field, dan Vignette Sinematik.
    """

    def __init__(
        self,
        theme: str = DEFAULT_DOCUMENTARY_THEME,
        highlight_countries: Optional[Sequence[str]] = None,
        show_graticule: bool = True,
        show_country_borders: bool = True,
        default_tilt_deg: float = 0.0,
        enable_postfx: bool = True,
    ) -> None:
        self.style_name, self.style = resolve_style(theme)
        self.highlight_countries = list(highlight_countries) if highlight_countries else []
        self.show_graticule = show_graticule
        self.show_country_borders = show_country_borders
        self.default_tilt_deg = float(default_tilt_deg)
        self.enable_postfx = bool(enable_postfx)
        self.tex = load_earth_textures()

    def _make_background(self, w: int, h: int, style: Dict[str, Any]) -> np.ndarray:
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        nx = (xx - w * 0.5) / max(1.0, w * 0.55)
        ny = (yy - h * 0.5) / max(1.0, h * 0.55)
        rad = np.clip(np.sqrt(nx * nx + ny * ny), 0.0, 1.0)
        c_in = np.array(style["bg_inner"], dtype=np.float32) / 255.0
        c_out = np.array(style["bg_outer"], dtype=np.float32) / 255.0
        bg = c_in[None, None, :] * (1.0 - rad[..., None]) + c_out[None, None, :] * rad[..., None]

        if style.get("dark_mode", False):
            rng = np.random.default_rng(108)
            n_stars = max(40, int((w * h) / 6000))
            sy = rng.integers(0, h, size=n_stars)
            sx = rng.integers(0, w, size=n_stars)
            sb = rng.uniform(0.16, 0.50, size=n_stars).astype(np.float32)
            bg[sy, sx, :] = np.clip(bg[sy, sx, :] + sb[:, None] * np.array([0.85, 0.90, 1.0], dtype=np.float32), 0.0, 1.0)
        return bg

    def _apply_cinematic_postfx(
        self,
        img: Image.Image,
        style: Dict[str, Any],
        tilt_deg: float,
        depth_far: np.ndarray,
    ) -> Image.Image:
        w, h = img.size
        arr = np.asarray(img, dtype=np.float32) / 255.0

        # 1. Shallow Depth-of-Field (tilt-shift lembut di horizon terjauh & tepi bawah)
        if tilt_deg > 6.0:
            blur_r = max(1.6, (w / 1280.0) * 3.8 * min(1.0, tilt_deg / 38.0))
            blurred = np.asarray(img.filter(ImageFilter.GaussianBlur(radius=blur_r)), dtype=np.float32) / 255.0
            yy = np.linspace(-0.5, 0.5, h, dtype=np.float32)[:, None]
            dof_mask = np.clip(np.power(np.maximum(0.0, (-yy - 0.14) / 0.36), 1.7) * 0.88, 0.0, 0.85)
            dof_mask = np.maximum(dof_mask, np.clip(np.power(np.maximum(0.0, (yy - 0.34) / 0.16), 2.0) * 0.35, 0.0, 0.35))
            arr = arr * (1.0 - dof_mask[..., None]) + blurred * dof_mask[..., None]

            # Subtle tactical horizon mist
            haze_rgb = np.array(style.get("horizon_haze", (0.035, 0.055, 0.095)), dtype=np.float32)
            haze_w = np.clip(np.power(depth_far, 1.6) * 0.52, 0.0, 0.55)[..., None]
            arr = arr * (1.0 - haze_w) + haze_rgb[None, None, :] * haze_w

        # 2. Cinematic Vignette
        vig_str = float(style.get("vignette_strength", 0.30))
        if vig_str > 0.0:
            yy_n = np.linspace(-1.0, 1.0, h, dtype=np.float32)[:, None]
            xx_n = np.linspace(-1.0, 1.0, w, dtype=np.float32)[None, :]
            rad2 = xx_n * xx_n * 0.72 + yy_n * yy_n * 0.95
            vig = 1.0 - vig_str * np.clip((rad2 - 0.35) / 1.15, 0.0, 1.0)
            arr = arr * vig[..., None]

        return Image.fromarray((np.clip(arr, 0.0, 1.0) * 255.0).astype(np.uint8), mode="RGB")

    def render_frame(
        self,
        width: int,
        height: int,
        cam: Any,
        lighting: Any = None,
        highlight_countries: Optional[Sequence[str]] = None,
        draw_borders: Optional[bool] = None,
        tilt_deg: Optional[float] = None,
    ) -> Image.Image:
        w, h = int(width), int(height)
        style = self.style
        lon0, lat0, _zoom, morph_t, radius_px, scale_ee = _calibrate_camera_scales(cam, w, h)
        eff_tilt = float(tilt_deg if tilt_deg is not None else getattr(cam, "tilt_deg", self.default_tilt_deg))
        lon0_r = math.radians(lon0)
        lat0_r = math.radians(lat0)

        bg = self._make_background(w, h, style)
        yy_scr, xx_scr = np.mgrid[0:h, 0:w].astype(np.float32)
        xx, yy, depth_far = _inverse_tilt_grid(xx_scr, yy_scr, w, h, eff_tilt)
        cx, cy = w * 0.5, h * 0.5

        px_o = (xx - cx) / max(1.0, radius_px)
        py_o = (cy - yy) / max(1.0, radius_px)
        r2 = px_o * px_o + py_o * py_o
        r_dist = np.sqrt(r2)

        if morph_t < 0.5:
            aa_w = 1.6 / max(1.0, radius_px)
            alpha_sphere = np.clip((1.0 - r_dist) / aa_w + 0.5, 0.0, 1.0)
            valid = alpha_sphere > 0.002

            halo_band = np.exp(-np.maximum(0.0, r_dist - 0.99) * 26.0) * (r_dist >= 0.985)
            l_dir = np.array(style["light_dir"], dtype=np.float32)
            l_dir = l_dir / np.linalg.norm(l_dir)
            sun_side = np.clip((px_o * l_dir[0] + py_o * l_dir[1]) * 0.65 + 0.45, 0.0, 1.0)
            atmo_rgb = np.array(style["atmo_color"], dtype=np.float32)
            bg = np.clip(bg + halo_band[..., None] * sun_side[..., None] * atmo_rgb[None, None, :] * (style["atmo_strength"] * 0.48), 0.0, 1.0)

            px_v = px_o[valid]
            py_v = py_o[valid]
            pz_v = np.sqrt(np.maximum(0.0, 1.0 - np.minimum(1.0, px_v * px_v + py_v * py_v)))

            sin_lat = np.clip(pz_v * math.sin(lat0_r) + py_v * math.cos(lat0_r), -1.0, 1.0)
            lat_v = np.arcsin(sin_lat)
            lon_v = lon0_r + np.arctan2(px_v, pz_v * math.cos(lat0_r) - py_v * math.sin(lat0_r))

            if morph_t > 0.01:
                blend = morph_t * 2.0
                _, ey0 = _ee_forward_scalar(0.0, lat0_r)
                ex_m = (xx[valid] - cx) / max(1.0, scale_ee)
                ey_m = (cy - yy[valid]) / max(1.0, scale_ee) + ey0
                th = np.clip(ey_m, -1.3, 1.3)
                for _ in range(5):
                    t2 = th * th
                    t6 = t2 * t2 * t2
                    f = th * (_EE_A1 + _EE_A2 * t2 + t6 * (_EE_A3 + _EE_A4 * t2)) - ey_m
                    df = _EE_A1 + 3.0 * _EE_A2 * t2 + t6 * (7.0 * _EE_A3 + 9.0 * _EE_A4 * t2)
                    th = th - f / np.maximum(0.1, df)
                lat_f = np.arcsin(np.clip((2.0 / _SQRT3) * np.sin(th), -1.0, 1.0))
                t2 = th * th
                t6 = t2 * t2 * t2
                df = _EE_A1 + 3.0 * _EE_A2 * t2 + t6 * (7.0 * _EE_A3 + 9.0 * _EE_A4 * t2)
                lon_f = lon0_r + (ex_m * 3.0 * df) / np.maximum(0.08, 2.0 * _SQRT3 * np.cos(th))
                lat_v = lat_v * (1.0 - blend * 0.45) + lat_f * (blend * 0.45)
                lon_v = lon_v * (1.0 - blend * 0.45) + lon_f * (blend * 0.45)

            nx_v, ny_v, nz_v = px_v, py_v, pz_v
            alpha_valid = alpha_sphere[valid]
            is_3d = True
        else:
            _, ey0 = _ee_forward_scalar(0.0, lat0_r)
            ex = (xx - cx) / max(1.0, scale_ee)
            ey = (cy - yy) / max(1.0, scale_ee) + ey0

            th = np.clip(ey, -1.35, 1.35)
            for _ in range(6):
                t2 = th * th
                t6 = t2 * t2 * t2
                f = th * (_EE_A1 + _EE_A2 * t2 + t6 * (_EE_A3 + _EE_A4 * t2)) - ey
                df = _EE_A1 + 3.0 * _EE_A2 * t2 + t6 * (7.0 * _EE_A3 + 9.0 * _EE_A4 * t2)
                th = th - f / np.maximum(0.1, df)

            sin_lat_all = (2.0 / _SQRT3) * np.sin(th)
            t2 = th * th
            t6 = t2 * t2 * t2
            df = _EE_A1 + 3.0 * _EE_A2 * t2 + t6 * (7.0 * _EE_A3 + 9.0 * _EE_A4 * t2)
            dlon_all = (ex * 3.0 * df) / np.maximum(0.05, 2.0 * _SQRT3 * np.cos(th))

            valid = (np.abs(sin_lat_all) <= 0.9998) & (np.abs(dlon_all) <= math.pi)
            lat_v = np.arcsin(np.clip(sin_lat_all[valid], -1.0, 1.0))
            lon_v = lon0_r + dlon_all[valid]
            nx_v = np.zeros_like(lat_v)
            ny_v = np.zeros_like(lat_v)
            nz_v = np.ones_like(lat_v)
            alpha_valid = np.ones_like(lat_v)
            is_3d = False

        lon_deg = ((np.degrees(lon_v) + 180.0) % 360.0) - 180.0
        lat_deg = np.degrees(lat_v)
        u = (lon_deg + 180.0) / 360.0
        v = (90.0 - lat_deg) / 180.0

        sat_col = _bilinear_sample(self.tex["color"], u, v)
        topo = _bilinear_sample(self.tex["topo"], u, v)
        gx = _bilinear_sample(self.tex["gx"], u, v)
        gy = _bilinear_sample(self.tex["gy"], u, v)
        land = _bilinear_sample(self.tex["land_mask"], u, v)
        shelf = _bilinear_sample(self.tex["coast_shelf"], u, v)
        cshadow = _bilinear_sample(self.tex["coast_shadow"], u, v)
        cedge = _bilinear_sample(self.tex["coast_edge"], u, v)
        night = _bilinear_sample(self.tex["night"], u, v)
        grain = _bilinear_sample(self.tex["paper_grain"], u, v)

        if lighting is not None and hasattr(lighting, "sun_lon") and hasattr(lighting, "sun_lat"):
            slon_r = math.radians(float(lighting.sun_lon) - lon0)
            slat_r = math.radians(float(lighting.sun_lat))
            lx = math.cos(slat_r) * math.sin(slon_r)
            ly = math.cos(lat0_r) * math.sin(slat_r) - math.sin(lat0_r) * math.cos(slat_r) * math.cos(slon_r)
            lz = math.sin(lat0_r) * math.sin(slat_r) + math.cos(lat0_r) * math.cos(slat_r) * math.cos(slon_r)
            l_dir = np.array([lx, ly, max(0.18, lz)], dtype=np.float32)
        else:
            l_dir = np.array(style["light_dir"], dtype=np.float32)
        l_dir = l_dir / np.linalg.norm(l_dir)

        ex_t = nz_v
        ey_t = np.zeros_like(nz_v)
        ez_t = -nx_v
        e_len = np.maximum(1e-5, np.sqrt(ex_t * ex_t + ez_t * ez_t))
        ex_t, ez_t = ex_t / e_len, ez_t / e_len

        nx_t = ny_v * ez_t - nz_v * ey_t
        ny_t = nz_v * ex_t - nx_v * ez_t
        nz_t = nx_v * ey_t - ny_v * ex_t

        h_str = float(style["hillshade_strength"]) * (0.45 + 0.55 * land)
        bnx = nx_v - h_str * gx * ex_t + h_str * gy * nx_t
        bny = ny_v - h_str * gx * ey_t + h_str * gy * ny_t
        bnz = nz_v - h_str * gx * ez_t + h_str * gy * nz_t
        b_len = np.maximum(1e-5, np.sqrt(bnx * bnx + bny * bny + bnz * bnz))
        bnx, bny, bnz = bnx / b_len, bny / b_len, bnz / b_len

        ndotl_raw = nx_v * l_dir[0] + ny_v * l_dir[1] + nz_v * l_dir[2]
        ndotl_bump = bnx * l_dir[0] + bny * l_dir[1] + bnz * l_dir[2]

        amb = float(style["ambient"])
        if is_3d:
            diff_sphere = np.clip(ndotl_raw, 0.0, 1.0)
            diff_bump = np.clip(ndotl_bump, 0.0, 1.0)
            shade = amb + (1.0 - amb) * (0.35 * diff_sphere + 0.65 * diff_bump)
            term = np.clip((ndotl_raw + 0.25) / 0.85, 0.24 if style["dark_mode"] else 0.58, 1.0)
            shade = shade * term
        else:
            shade = amb + (1.0 - amb) * np.clip(ndotl_bump * 1.18, 0.28, 1.18)

        ocean_deep = np.array(style["ocean_deep"], dtype=np.float32)
        ocean_shallow = np.array(style["ocean_shallow"], dtype=np.float32)
        ocean_col = ocean_deep[None, :] * (1.0 - shelf[:, None]) + ocean_shallow[None, :] * shelf[:, None]

        if not style["dark_mode"]:
            ocean_col = ocean_col * (1.0 - 0.14 * cshadow[:, None])

        land_base = np.array(style["land_base"], dtype=np.float32)
        land_high = np.array(style["land_high"], dtype=np.float32)
        elev_t = np.clip(topo * 1.45, 0.0, 1.0)
        land_col = land_base[None, :] * (1.0 - elev_t[:, None]) + land_high[None, :] * elev_t[:, None]

        sat_blend = float(style["sat_blend"])
        if sat_blend > 0.0:
            if style.get("sat_raw", False):
                # Pertahankan warna satelit alami dengan kontras golden hour
                sat_rich = np.clip(np.power(np.clip(sat_col, 0.0, 1.0), 0.92) * 1.12, 0.0, 1.0)
                land_col = land_col * (1.0 - sat_blend) + sat_rich * sat_blend
            else:
                sat_gray = (sat_col[:, 0] * 0.299 + sat_col[:, 1] * 0.587 + sat_col[:, 2] * 0.114)[:, None]
                sat_desat = sat_gray * 0.45 + sat_col * 0.55
                land_col = land_col * (1.0 - sat_blend) + sat_desat * sat_blend

        hl_list = list(highlight_countries) if highlight_countries is not None else self.highlight_countries
        if hl_list:
            hl_mask_tex = build_country_highlight_mask(hl_list)
            hl_val = _bilinear_sample(hl_mask_tex, u, v)
            hl_rgb = np.array(style["highlight_color"], dtype=np.float32)
            hl_a = float(style["highlight_alpha"]) * hl_val[:, None]
            land_col = land_col * (1.0 - hl_a) + hl_rgb[None, :] * hl_a

        albedo = ocean_col * (1.0 - land[:, None]) + land_col * land[:, None]

        coast_rgb = np.array(style["coast_color"], dtype=np.float32)
        c_a = np.clip(cedge * float(style["coast_alpha"]), 0.0, 0.85)[:, None]
        albedo = albedo * (1.0 - c_a) + coast_rgb[None, :] * c_a

        if self.show_graticule:
            g_step = 10.0 if _zoom >= 2.2 else 15.0
            dlon_g = np.abs(((lon_deg + g_step * 0.5) % g_step) - g_step * 0.5)
            dlat_g = np.abs(((lat_deg + g_step * 0.5) % g_step) - g_step * 0.5)
            line_w = 0.20 / max(0.7, min(4.0, _zoom))
            grat = np.maximum(
                np.clip(1.0 - dlon_g / line_w, 0.0, 1.0) * np.clip(np.cos(lat_v), 0.25, 1.0),
                np.clip(1.0 - dlat_g / line_w, 0.0, 1.0),
            )
            grat_w = grat * (0.25 + 0.75 * (1.0 - land)) * float(style["graticule_alpha"])
            grat_rgb = np.array(style["graticule_color"], dtype=np.float32)
            albedo = albedo * (1.0 - grat_w[:, None]) + grat_rgb[None, :] * grat_w[:, None]

        sun_tint = np.array(style.get("sun_tint", (1.0, 1.0, 1.0)), dtype=np.float32)
        rgb = albedo * shade[:, None] * sun_tint[None, :]

        if is_3d and style["spec_strength"] > 0.0:
            hv = l_dir + np.array([0.0, 0.0, 1.0], dtype=np.float32)
            hv = hv / np.linalg.norm(hv)
            ndoth = np.clip(nx_v * hv[0] + ny_v * hv[1] + nz_v * hv[2], 0.0, 1.0)
            spec = (ndoth ** float(style["spec_power"])) * (1.0 - land) * float(style["spec_strength"])
            rgb = rgb + spec[:, None] * np.array([0.82, 0.90, 1.0], dtype=np.float32)

        if style["night_strength"] > 0.0:
            night_w = np.clip(0.55 - ndotl_raw * 0.55, 0.28, 1.0) if is_3d else 0.78
            city_glow = night * land[:, None] * (night_w[:, None] if is_3d else night_w) * float(style["night_strength"])
            city_glow = city_glow * np.array([1.28, 0.92, 0.52], dtype=np.float32)
            rgb = rgb + city_glow

        if is_3d and style["atmo_strength"] > 0.0:
            fresnel = np.power(np.clip(1.0 - nz_v, 0.0, 1.0), 3.8)
            sun_mask = np.clip(ndotl_raw * 0.75 + 0.45, 0.15, 1.0)
            atmo_rgb = np.array(style["atmo_color"], dtype=np.float32)
            atmo_a = fresnel * sun_mask * float(style["atmo_strength"])
            rgb = rgb * (1.0 - atmo_a[:, None] * 0.45) + atmo_rgb[None, :] * atmo_a[:, None]

        pg = float(style["paper_grain"])
        if pg > 0.0:
            rgb = rgb + (grain[:, None] * pg)

        rgb = np.clip(rgb, 0.0, 1.0)
        out = bg.copy()
        out[valid] = bg[valid] * (1.0 - alpha_valid[:, None]) + rgb * alpha_valid[:, None]
        img = Image.fromarray((np.clip(out, 0.0, 1.0) * 255.0).astype(np.uint8), mode="RGB")

        should_borders = self.show_country_borders if draw_borders is None else draw_borders
        if should_borders:
            img = render_world_country_borders(img, cam=cam, rgba=style["border_rgba"], tilt_deg=eff_tilt)

        if self.enable_postfx:
            img = self._apply_cinematic_postfx(img, style=style, tilt_deg=eff_tilt, depth_far=depth_far)

        return img


def render_world_country_borders(
    img: Image.Image,
    cam: Any,
    rgba: Tuple[int, int, int, int] = (96, 122, 154, 115),
    line_width: int = 1,
    tilt_deg: Optional[float] = None,
) -> Image.Image:
    countries = load_world_countries()
    if not countries:
        return img

    w, h = img.size
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    max_jump = w * 0.18

    for c in countries:
        for ring in c["rings"]:
            seg: List[Tuple[float, float]] = []
            prev: Optional[Tuple[float, float]] = None
            for lon, lat in ring:
                sx, sy, vis = project_point_cinema(lon, lat, cam, w, h, tilt_deg=tilt_deg)
                if vis and -60 <= sx <= w + 60 and -60 <= sy <= h + 60:
                    if prev is not None and (abs(sx - prev[0]) > max_jump or abs(sy - prev[1]) > max_jump):
                        if len(seg) >= 2:
                            draw.line(seg, fill=rgba, width=line_width)
                        seg = [(sx, sy)]
                    else:
                        seg.append((sx, sy))
                    prev = (sx, sy)
                else:
                    if len(seg) >= 2:
                        draw.line(seg, fill=rgba, width=line_width)
                    seg = []
                    prev = None
            if len(seg) >= 2:
                draw.line(seg, fill=rgba, width=line_width)

    return Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")


def _draw_tracked_text(
    draw: ImageDraw.ImageDraw,
    pos: Tuple[float, float],
    text: str,
    font: Any,
    fill: Tuple[int, int, int, int],
    halo: Tuple[int, int, int, int],
    tracking: float = 0.0,
) -> None:
    x, y = pos
    for ch in text:
        for ox, oy in ((-1, 0), (1, 0), (0, -1), (0, 1), (1, 1)):
            draw.text((x + ox, y + oy), ch, font=font, fill=halo)
        draw.text((x, y), ch, font=font, fill=fill)
        bbox = draw.textbbox((0, 0), ch, font=font)
        x += (bbox[2] - bbox[0]) + tracking


def _sample_great_circle(p1: Tuple[float, float], p2: Tuple[float, float], steps: int = 32) -> List[Tuple[float, float]]:
    lon1, lat1 = math.radians(p1[0]), math.radians(p1[1])
    lon2, lat2 = math.radians(p2[0]), math.radians(p2[1])
    v1 = np.array([math.cos(lat1) * math.cos(lon1), math.cos(lat1) * math.sin(lon1), math.sin(lat1)])
    v2 = np.array([math.cos(lat2) * math.cos(lon2), math.cos(lat2) * math.sin(lon2), math.sin(lat2)])
    dot = float(np.clip(np.dot(v1, v2), -1.0, 1.0))
    omega = math.acos(dot)
    pts: List[Tuple[float, float]] = []
    for i in range(steps + 1):
        t = i / float(steps)
        if omega < 1e-5:
            v = v1 * (1.0 - t) + v2 * t
        else:
            v = (math.sin((1.0 - t) * omega) * v1 + math.sin(t * omega) * v2) / math.sin(omega)
        v = v / np.linalg.norm(v)
        pts.append((math.degrees(math.atan2(v[1], v[0])), math.degrees(math.asin(np.clip(v[2], -1.0, 1.0)))))
    return pts


def render_editorial_routes(
    img: Image.Image,
    routes: Sequence[Dict[str, Any]],
    cam: Any,
    theme: str = DEFAULT_DOCUMENTARY_THEME,
    progress: float = 1.0,
    tilt_deg: Optional[float] = None,
) -> Image.Image:
    from maps.tactical_overlays import render_tactical_arrows
    return render_tactical_arrows(img, routes=routes, cam=cam, progress=progress, tilt_deg=tilt_deg)


def render_editorial_labels(
    img: Image.Image,
    cam: Any,
    theme: str = DEFAULT_DOCUMENTARY_THEME,
    cities: Optional[Sequence[Dict[str, Any]]] = None,
    regions: Optional[Sequence[Dict[str, Any]]] = None,
    tilt_deg: Optional[float] = None,
) -> Image.Image:
    _, style = resolve_style(theme)
    w, h = img.size
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    scale = max(0.55, w / 1280.0)
    f_region = load_paired_font("display_bold", size=max(11, int(17 * scale)), pairing_name="johnny_harris_map")
    f_city = load_paired_font("mono_bold", size=max(10, int(13 * scale)), pairing_name="johnny_harris_map")

    txt_rgba = (*style["label_text"], 235)
    reg_rgba = (*style["label_text"], 145)
    halo_rgba = (*style["label_halo"], 195)
    pin_rgba = (*style["pin_color"], 255)

    if regions is None:
        regions = [
            {"name": "INDONESIA", "lon": 115.5, "lat": -1.6},
            {"name": "SAMUDRA HINDIA", "lon": 90.0, "lat": -7.5},
            {"name": "LAUT CINA SELATAN", "lon": 113.5, "lat": 10.5},
        ]

    for reg in regions:
        sx, sy, vis = project_point_cinema(float(reg["lon"]), float(reg["lat"]), cam, w, h, tilt_deg=tilt_deg)
        if vis and 30 < sx < w - 120 and 24 < sy < h - 30:
            _draw_tracked_text(draw, (sx - 45 * scale, sy - 8 * scale), str(reg["name"]).upper(), f_region, reg_rgba, halo_rgba, tracking=3.5 * scale)

    if cities is None:
        cities = [
            {"name": "SELAT MALAKA", "lon": 100.6, "lat": 2.9, "offset": (-110, -24)},
            {"name": "SINGAPURA", "lon": 103.82, "lat": 1.35, "offset": (16, -20)},
            {"name": "JAKARTA", "lon": 106.85, "lat": -6.21, "offset": (-26, 16)},
            {"name": "SURABAYA", "lon": 112.75, "lat": -7.25, "offset": (14, 14)},
        ]

    placed_boxes: List[Tuple[float, float, float, float]] = []
    for ct in cities:
        sx, sy, vis = project_point_cinema(float(ct["lon"]), float(ct["lat"]), cam, w, h, tilt_deg=tilt_deg)
        if not (vis and 24 < sx < w - 24 and 24 < sy < h - 24):
            continue
        ox, oy = ct.get("offset", (14, -14))
        tx = sx + ox * scale
        ty = sy + oy * scale
        bw = len(str(ct["name"])) * 8.5 * scale
        bh = 16 * scale
        box = (tx, ty, tx + bw, ty + bh)

        if any(not (box[2] < b[0] or box[0] > b[2] or box[3] < b[1] or box[1] > b[3]) for b in placed_boxes):
            continue
        placed_boxes.append(box)

        r_in = max(2.5, 3.2 * scale)
        r_out = max(5.5, 7.0 * scale)
        if abs(ox) > 18 or abs(oy) > 18:
            draw.line([(sx, sy), (tx + bw * 0.25, ty + bh * 0.5)], fill=(*style["label_text"], 145), width=max(1, int(1.2 * scale)))

        draw.ellipse([sx - r_out, sy - r_out, sx + r_out, sy + r_out], outline=(*style["pin_color"], 165), width=max(1, int(1.3 * scale)))
        draw.ellipse([sx - r_in, sy - r_in, sx + r_in, sy + r_in], fill=pin_rgba)
        _draw_tracked_text(draw, (tx, ty), str(ct["name"]), f_city, txt_rgba, halo_rgba, tracking=1.0 * scale)

    return Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")


# ==============================================================================
# 4. 3D TILTED GLOWING RIVERS & ROUTES + 3D CUMULUS TOWERS WITH CAST SHADOWS
# ==============================================================================
_GLOBAL_CLOUD_SEEDS: List[Dict[str, Any]] = [
    {"lon": 36.5, "lat": 8.5, "radius": 3.8, "height": 1.25, "rain": True, "lightning": True, "seed": 11},
    {"lon": 33.2, "lat": 1.8, "radius": 3.2, "height": 1.15, "rain": True, "lightning": False, "seed": 12},
    {"lon": 30.8, "lat": 12.5, "radius": 2.8, "height": 0.95, "rain": False, "lightning": False, "seed": 13},
    {"lon": 22.0, "lat": -1.5, "radius": 4.5, "height": 1.20, "rain": True, "lightning": True, "seed": 14},
    {"lon": 101.5, "lat": 0.5, "radius": 4.2, "height": 1.20, "rain": True, "lightning": True, "seed": 21},
    {"lon": 114.0, "lat": -1.2, "radius": 4.6, "height": 1.25, "rain": True, "lightning": True, "seed": 22},
    {"lon": 138.0, "lat": -4.5, "radius": 4.0, "height": 1.15, "rain": True, "lightning": False, "seed": 23},
    {"lon": 88.0, "lat": 14.0, "radius": 4.8, "height": 1.20, "rain": True, "lightning": True, "seed": 24},
    {"lon": -62.0, "lat": -4.0, "radius": 5.2, "height": 1.25, "rain": True, "lightning": True, "seed": 31},
    {"lon": -74.0, "lat": 4.5, "radius": 3.8, "height": 1.10, "rain": True, "lightning": False, "seed": 32},
    {"lon": 12.0, "lat": 47.5, "radius": 3.4, "height": 0.95, "rain": False, "lightning": False, "seed": 41},
    {"lon": 138.5, "lat": 36.0, "radius": 3.2, "height": 1.00, "rain": True, "lightning": False, "seed": 42},
]


def render_3d_tilted_routes(
    img: Image.Image,
    routes: Sequence[Dict[str, Any]],
    cam: Any,
    t: float = 0.0,
    tilt_deg: Optional[float] = None,
) -> Image.Image:
    """Render jalur sungai/rute bercahaya mengikuti perspektif 3D tilt & lengkung bumi."""
    if not routes:
        return img
    w, h = img.size
    eff_tilt = float(tilt_deg if tilt_deg is not None else getattr(cam, "tilt_deg", 0.0))
    glow_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    core_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    dg = ImageDraw.Draw(glow_layer)
    dc = ImageDraw.Draw(core_layer)

    for r in routes:
        wps = r.get("waypoints") or []
        if len(wps) < 2:
            continue
        ts = float(r.get("t_start", 0.0))
        te = float(r.get("t_end", 10.0))
        prog = 1.0 if te <= ts else max(0.0, min(1.0, (t - ts) / (te - ts)))
        if prog <= 0.005:
            continue

        # Interpolasi padat antar waypoints agar menempel mulus di permukaan 3D
        dense_geo: List[Tuple[float, float]] = []
        for i in range(len(wps) - 1):
            p1 = (float(wps[i][0]), float(wps[i][1]))
            p2 = (float(wps[i + 1][0]), float(wps[i + 1][1]))
            sub = _sample_great_circle(p1, p2, steps=18)
            if i > 0:
                sub = sub[1:]
            dense_geo.extend(sub)

        max_idx = max(2, int(round(len(dense_geo) * prog)))
        active_geo = dense_geo[:max_idx]

        pts_px: List[Tuple[float, float]] = []
        for lon, lat in active_geo:
            sx, sy, vis = project_point_cinema(lon, lat, cam, w, h, tilt_deg=eff_tilt, z_lift=0.001)
            if vis and -120 <= sx <= w + 120 and -120 <= sy <= h + 120:
                pts_px.append((sx, sy))

        if len(pts_px) < 2:
            continue

        c_raw = r.get("color", "#38BDF8")
        if isinstance(c_raw, str) and c_raw.startswith("#") and len(c_raw.lstrip("#")) >= 6:
            s = c_raw.lstrip("#")
            rgb = (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
        elif isinstance(c_raw, (list, tuple)) and len(c_raw) >= 3:
            rgb = (int(c_raw[0]), int(c_raw[1]), int(c_raw[2]))
        else:
            rgb = (56, 189, 248)

        base_w = max(2, int(round(float(r.get("width", 4)) * (w / 1280.0))))
        dg.line(pts_px, fill=(rgb[0], rgb[1], rgb[2], 145), width=base_w * 3)
        dc.line(pts_px, fill=(225, 248, 255, 245), width=max(1, base_w))

    glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(radius=max(3.0, 5.5 * (w / 1280.0))))
    out = Image.alpha_composite(img.convert("RGBA"), glow_layer)
    out = Image.alpha_composite(out, core_layer)
    return out.convert("RGB")


def render_3d_weather_clouds(
    img: Image.Image,
    clouds_cfg: Any,
    cam: Any,
    t: float = 0.0,
    lighting: Any = None,
    tilt_deg: Optional[float] = None,
) -> Image.Image:
    """
    Render menara awan kumulus 3D (z_lift) dengan pencahayaan golden hour,
    bayangan jatuh di permukaan peta (z=0), serta tirai hujan vertikal.
    """
    if not clouds_cfg:
        return img

    w, h = img.size
    eff_tilt = float(tilt_deg if tilt_deg is not None else getattr(cam, "tilt_deg", 0.0))
    lon0 = float(getattr(cam, "center_lon", 30.0))
    lat0 = float(getattr(cam, "center_lat", 10.0))
    zoom = max(0.5, float(getattr(cam, "zoom", 1.5)))

    if clouds_cfg is True or clouds_cfg == "auto":
        cloud_list = _GLOBAL_CLOUD_SEEDS
    elif isinstance(clouds_cfg, list):
        cloud_list = clouds_cfg
    else:
        return img

    # Arah matahari untuk orientasi cahaya puncak awan & arah bayangan di tanah
    if lighting is not None and hasattr(lighting, "sun_lon") and hasattr(lighting, "sun_lat"):
        slon_r = math.radians(float(lighting.sun_lon) - lon0)
        slat_r = math.radians(float(lighting.sun_lat))
        lat0_r = math.radians(lat0)
        lx = math.cos(slat_r) * math.sin(slon_r)
        ly = math.cos(lat0_r) * math.sin(slat_r) - math.sin(lat0_r) * math.cos(slat_r) * math.cos(slon_r)
    else:
        lx, ly = -0.75, 0.30

    shadow_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    rain_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    cloud_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))

    d_sh = ImageDraw.Draw(shadow_layer)
    d_rn = ImageDraw.Draw(rain_layer)
    d_cl = ImageDraw.Draw(cloud_layer)

    for idx, cl in enumerate(cloud_list):
        if not isinstance(cl, dict):
            continue
        ts = float(cl.get("t", 0.0))
        te = float(cl.get("until", 9999.0))
        if t < ts or t > te:
            continue

        drift = float(cl.get("drift", 0.22))
        clon = float(cl.get("lon", 35.0)) + (t - ts) * drift
        clat = float(cl.get("lat", 8.0))
        r_deg = float(cl.get("radius", 3.5))
        height = float(cl.get("height", 1.15))
        has_rain = bool(cl.get("rain", True))
        has_lightning = bool(cl.get("lightning", False))
        seed = int(cl.get("seed", 100 + idx * 17))

        # Proyeksi pusat dasar tanah (z=0) & ukuran perspektif di permukaan bumi
        gx, gy, vis = project_point_cinema(clon, clat, cam, w, h, tilt_deg=eff_tilt, z_lift=0.0)
        if not vis or gx < -260 or gx > w + 260 or gy < -260 or gy > h + 260:
            continue

        ex, ey, _ = project_point_cinema(clon + r_deg, clat, cam, w, h, tilt_deg=eff_tilt, z_lift=0.0)
        nx, ny, _ = project_point_cinema(clon, clat + r_deg * 0.72, cam, w, h, tilt_deg=eff_tilt, z_lift=0.0)

        rx = max(14.0, math.hypot(ex - gx, ey - gy))
        ry_g = max(8.0, math.hypot(nx - gx, ny - gy))

        # Ketinggian 3D awan berskala dengan zoom
        z_scale = min(1.85, max(0.30, zoom * 0.24)) * height
        z_base = 0.016 * z_scale
        z_top = 0.058 * z_scale

        rng = np.random.default_rng(seed)
        n_lobes = 16
        lobe_dx = rng.uniform(-0.72, 0.72, n_lobes)
        lobe_dy = rng.uniform(-0.62, 0.62, n_lobes)
        lobe_r = rng.uniform(0.32, 0.56, n_lobes)
        lobe_h = rng.uniform(0.25, 1.0, n_lobes)
        # Urutkan dari belakang ke depan (lobe_dy besar = lebih utara/jauh saat tilt)
        order = np.argsort(-lobe_dy)

        # 1. Bayangan jatuh di permukaan bumi (z = 0, tergeser menjauhi arah matahari)
        sh_lon = clon - lx * (r_deg * 0.95 * height)
        sh_lat = clat - ly * (r_deg * 0.65 * height)
        sh_x, sh_y, sh_vis = project_point_cinema(sh_lon, sh_lat, cam, w, h, tilt_deg=eff_tilt, z_lift=0.0)
        if sh_vis:
            for k in order:
                ox = sh_x + lobe_dx[k] * rx * 0.85
                oy = sh_y + lobe_dy[k] * ry_g * 0.85
                lrx = lobe_r[k] * rx * 0.92
                lry = lobe_r[k] * ry_g * 0.92
                d_sh.ellipse([ox - lrx, oy - lry, ox + lrx, oy + lry], fill=(6, 10, 18, 85))

        # 2. Tirai hujan vertikal dari dasar awan (z_base) ke permukaan bumi (z = 0)
        if has_rain:
            bx, by, _ = project_point_cinema(clon, clat, cam, w, h, tilt_deg=eff_tilt, z_lift=z_base)
            # Kabut hujan lembut di zona jatuh
            d_rn.polygon(
                [
                    (bx - rx * 0.58, by),
                    (bx + rx * 0.58, by),
                    (gx + rx * 0.62, gy + ry_g * 0.15),
                    (gx - rx * 0.62, gy + ry_g * 0.15),
                ],
                fill=(165, 195, 225, 38),
            )
            n_streaks = min(130, max(35, int(rx * 0.85)))
            r_u = rng.uniform(-0.62, 0.62, n_streaks)
            r_v = rng.uniform(-0.35, 0.35, n_streaks)
            r_ph = rng.uniform(0.0, 1.0, n_streaks)
            for s_i in range(n_streaks):
                top_x = bx + r_u[s_i] * rx
                top_y = by + r_v[s_i] * ry_g
                bot_x = gx + r_u[s_i] * rx * 1.04
                bot_y = gy + r_v[s_i] * ry_g
                seg_p = (t * 2.1 + r_ph[s_i]) % 1.0
                seg_p2 = min(1.0, seg_p + 0.24)
                x1 = top_x + (bot_x - top_x) * seg_p
                y1 = top_y + (bot_y - top_y) * seg_p
                x2 = top_x + (bot_x - top_x) * seg_p2
                y2 = top_y + (bot_y - top_y) * seg_p2
                d_rn.line([(x1, y1), (x2, y2)], fill=(205, 228, 250, 135), width=1)

        # 3. Menara Awan Kumulus 3D (Underbelly gelap -> Badan awan -> Puncak keemasan matahari)
        sun_shift_x = lx * rx * 0.14
        sun_shift_y = -ly * ry_g * 0.12

        # Pass A: Dasar awan gelap (rain-heavy base)
        for k in order:
            z_k = z_base + (z_top - z_base) * (lobe_h[k] * 0.35)
            px, py, _ = project_point_cinema(
                clon + lobe_dx[k] * r_deg * 0.65,
                clat + lobe_dy[k] * r_deg * 0.50,
                cam, w, h, tilt_deg=eff_tilt, z_lift=z_k,
            )
            lrx = lobe_r[k] * rx * 0.88
            lry = lobe_r[k] * max(ry_g * 0.72, rx * 0.36)
            d_cl.ellipse([px - lrx, py - lry, px + lrx, py + lry], fill=(42, 50, 66, 215))

        # Pass B: Badan tengah awan kumulus
        for k in order:
            z_k = z_base + (z_top - z_base) * (0.28 + lobe_h[k] * 0.52)
            px, py, _ = project_point_cinema(
                clon + lobe_dx[k] * r_deg * 0.60,
                clat + lobe_dy[k] * r_deg * 0.45,
                cam, w, h, tilt_deg=eff_tilt, z_lift=z_k,
            )
            lrx = lobe_r[k] * rx * 0.78
            lry = lobe_r[k] * max(ry_g * 0.68, rx * 0.34)
            d_cl.ellipse([px - lrx, py - lry, px + lrx, py + lry], fill=(168, 174, 184, 225))

        # Pass C: Puncak menara awan terkena sinar matahari golden hour
        for k in order:
            if lobe_h[k] < 0.35:
                continue
            z_k = z_base + (z_top - z_base) * (0.45 + lobe_h[k] * 0.55)
            px, py, _ = project_point_cinema(
                clon + lobe_dx[k] * r_deg * 0.55,
                clat + lobe_dy[k] * r_deg * 0.42,
                cam, w, h, tilt_deg=eff_tilt, z_lift=z_k,
            )
            px += sun_shift_x
            py += sun_shift_y
            lrx = lobe_r[k] * rx * 0.64
            lry = lobe_r[k] * max(ry_g * 0.58, rx * 0.30)
            d_cl.ellipse([px - lrx, py - lry, px + lrx, py + lry], fill=(255, 243, 216, 235))

        # Kilat internal di dalam awan badai
        if has_lightning:
            cyc = 2.8
            lt_loc = (t - ts + idx * 0.9) % cyc
            if lt_loc < 0.22:
                fp = math.exp(-lt_loc * 16.0)
                lx_c, ly_c, _ = project_point_cinema(clon, clat, cam, w, h, tilt_deg=eff_tilt, z_lift=z_base * 1.35)
                d_cl.ellipse(
                    [lx_c - rx * 0.45, ly_c - ry_g * 0.35, lx_c + rx * 0.45, ly_c + ry_g * 0.35],
                    fill=(235, 248, 255, int(195 * fp)),
                )

    shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=max(3.5, 6.0 * (w / 1280.0))))
    cloud_layer = cloud_layer.filter(ImageFilter.GaussianBlur(radius=max(1.8, 3.0 * (w / 1280.0))))

    out = Image.alpha_composite(img.convert("RGBA"), shadow_layer)
    out = Image.alpha_composite(out, rain_layer)
    out = Image.alpha_composite(out, cloud_layer)
    return out.convert("RGB")
