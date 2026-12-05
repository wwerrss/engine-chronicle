from __future__ import annotations
import logging

import math
import os
from dataclasses import dataclass
from typing import Dict, Optional, Tuple

import numpy as np
from PIL import Image

from maps.projection_engine import (
    GlobeCamera,
    build_globe_rotation_matrix,
    lonlat_to_unit_xyz,
    project_inverse,
    project_morph,
    unit_xyz_to_lonlat,
    wrap_lon,
)
logger = logging.getLogger(__name__)


# ==============================================================================
# 1. PROCEDURAL EARTH, TERRAIN RELIEF & OCEAN BATHYMETRY GENERATOR (OFFLINE)
# ==============================================================================
_TEXTURE_CACHE: Dict[Tuple[int, int, str], Tuple[np.ndarray, np.ndarray]] = {}


def generate_procedural_earth_textures(
    tex_w: int = 1024,
    tex_h: int = 512,
    theme: str = "geopolitical_dark",
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Bangkitkan peta tekstur bumi equirectangular (RGB float32 0..1) dan heightmap relief (-1..1)
    secara offline tanpa memerlukan unduhan eksternal.
    """
    key = (int(tex_w), int(tex_h), str(theme))
    if key in _TEXTURE_CACHE:
        return _TEXTURE_CACHE[key]

    lon = np.linspace(-math.pi, math.pi, tex_w, endpoint=False)[None, :]
    lat = np.linspace(math.pi * 0.5, -math.pi * 0.5, tex_h, endpoint=False)[:, None]

    cos_p = np.cos(lat)
    x = cos_p * np.sin(lon)
    y = np.sin(lat)
    z = cos_p * np.cos(lon)

    # Sintesis benua, kepulauan (termasuk gugusan Nusantara), & pegunungan multi-oktaf
    elev = (
        0.52 * np.sin(2.1 * x + 0.4) * np.cos(1.9 * z - 0.3)
        + 0.34 * np.cos(3.3 * y - 0.2) * np.sin(2.7 * x + 1.1 * z)
        + 0.22 * np.sin(5.8 * x - 4.4 * y + 3.2 * z)
        + 0.14 * np.cos(11.5 * x + 9.2 * y - 8.7 * z)
        + 0.08 * np.sin(23.0 * x - 19.0 * y + 21.0 * z)
        + 0.04 * np.cos(45.0 * x + 39.0 * y - 41.0 * z)
    )
    # Kurangi daratan di kutub selatan/utara agar proporsi samudra realistis
    elev = elev - 0.14 * np.cos(2.0 * lat)

    sea_level = 0.04
    is_land = elev > sea_level
    land_h = np.clip((elev - sea_level) / 0.75, 0.0, 1.0)
    ocean_d = np.clip((sea_level - elev) / 0.75, 0.0, 1.0)

    rgb = np.zeros((tex_h, tex_w, 3), dtype=np.float32)
    abs_lat_deg = np.abs(np.rad2deg(lat))

    if theme == "satellite_natural":
        # Samudra biru dalam dengan paparan benua dangkal di pesisir
        ocean_shallow = np.array([0.11, 0.33, 0.48], dtype=np.float32)
        ocean_deep = np.array([0.03, 0.10, 0.22], dtype=np.float32)
        o_mix = ocean_d[..., None] ** 0.75
        ocean_col = ocean_shallow * (1.0 - o_mix) + ocean_deep * o_mix

        # Daratan: hutan tropis -> gurun subtropis -> pegunungan salju
        forest = np.array([0.16, 0.31, 0.17], dtype=np.float32)
        desert = np.array([0.66, 0.56, 0.38], dtype=np.float32)
        mountain = np.array([0.45, 0.43, 0.40], dtype=np.float32)
        snow = np.array([0.92, 0.94, 0.96], dtype=np.float32)

        arid_band = np.exp(-((abs_lat_deg - 24.0) / 11.0) ** 2)[..., None]
        land_col = forest * (1.0 - 0.75 * arid_band) + desert * (0.75 * arid_band)
        high_mask = np.clip((land_h - 0.45) / 0.35, 0.0, 1.0)[..., None]
        peak_mask = np.clip((land_h - 0.78) / 0.22, 0.0, 1.0)[..., None]
        land_col = land_col * (1.0 - high_mask) + mountain * high_mask
        land_col = land_col * (1.0 - peak_mask) + snow * peak_mask
    else:
        # Tema editorial Johnny Harris / Vox ("geopolitical_dark")
        ocean_shallow = np.array([0.08, 0.15, 0.24], dtype=np.float32)
        ocean_deep = np.array([0.03, 0.06, 0.11], dtype=np.float32)
        o_mix = ocean_d[..., None] ** 0.8
        ocean_col = ocean_shallow * (1.0 - o_mix) + ocean_deep * o_mix

        lowland = np.array([0.15, 0.19, 0.23], dtype=np.float32)
        highland = np.array([0.28, 0.31, 0.34], dtype=np.float32)
        ridge = np.array([0.42, 0.44, 0.46], dtype=np.float32)
        h_mix = (land_h ** 0.85)[..., None]
        r_mix = np.clip((land_h - 0.6) / 0.4, 0.0, 1.0)[..., None]
        land_col = lowland * (1.0 - h_mix) + highland * h_mix
        land_col = land_col * (1.0 - r_mix) + ridge * r_mix

    rgb = np.where(is_land[..., None], land_col, ocean_col)

    # Garis pantai tipis agar batas darat-laut tajam pada tampilan editorial
    coast = np.abs(elev - sea_level) < 0.012
    rgb[coast] = np.clip(rgb[coast] + 0.14, 0.0, 1.0)

    heightmap = np.where(is_land, land_h, -0.25 * ocean_d).astype(np.float32)
    _TEXTURE_CACHE[key] = (rgb, heightmap)
    return rgb, heightmap


def load_earth_textures(
    color_path: Optional[str] = None,
    heightmap_path: Optional[str] = None,
    theme: str = "geopolitical_dark",
) -> Tuple[np.ndarray, np.ndarray]:
    """Muat tekstur satelit/DEM dari file lokal, atau gunakan generator prosedural offline."""
    if color_path and os.path.isfile(color_path):
        img = Image.open(color_path).convert("RGB")
        rgb = np.asarray(img, dtype=np.float32) / 255.0
        if heightmap_path and os.path.isfile(heightmap_path):
            h_img = Image.open(heightmap_path).convert("L").resize(img.size, Image.Resampling.BILINEAR)
            hmap = (np.asarray(h_img, dtype=np.float32) / 255.0) * 2.0 - 0.5
        else:
            # Estimasi relief dari luminansi jika heightmap terpisah tidak diberikan
            lum = 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]
            hmap = (lum - 0.25).astype(np.float32)
        return rgb, hmap

    return generate_procedural_earth_textures(1024, 512, theme=theme)


# ==============================================================================
# 2. PENGATURAN PENCAHAYAAN, TERRAIN RELIEF & ATMOSFER
# ==============================================================================
@dataclass
class GlobeLighting:
    sun_lon: float = 65.0
    sun_lat: float = 18.0
    ambient: float = 0.28
    diffuse: float = 0.95
    specular: float = 0.25
    relief_strength: float = 2.4
    atmosphere_color: Tuple[float, float, float] = (0.22, 0.56, 0.95)
    atmosphere_intensity: float = 0.55
    show_graticule: bool = True
    graticule_step_deg: float = 15.0


# ==============================================================================
# 3. 3D GLOBE & TERRAIN RENDERER (VECTORIZED RAYCAST + 3D-TO-2D MORPH)
# ==============================================================================
class GlobeRenderer:
    """
    Mesin render 3D Globe, Terrain Relief, Ocean Specular, Graticule, & Morph 2D.
    """

    def __init__(
        self,
        color_texture: Optional[np.ndarray] = None,
        heightmap: Optional[np.ndarray] = None,
        theme: str = "geopolitical_dark",
    ):
        if color_texture is not None and heightmap is not None:
            self.tex_rgb = np.asarray(color_texture, dtype=np.float32)
            self.tex_h = np.asarray(heightmap, dtype=np.float32)
        else:
            self.tex_rgb, self.tex_h = load_earth_textures(theme=theme)

        self.th, self.tw = self.tex_rgb.shape[:2]

    def _sample_equirectangular(
        self,
        lon_deg: np.ndarray,
        lat_deg: np.ndarray,
    ) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """Sampling bilinear tekstur warna + gradien elevasi (dh/dlon, dh/dlat) untuk 3D relief."""
        u = ((wrap_lon(lon_deg) + 180.0) / 360.0) * self.tw
        v = ((90.0 - np.clip(lat_deg, -90.0, 90.0)) / 180.0) * (self.th - 1.0)

        x0 = np.floor(u).astype(np.int32) % self.tw
        y0 = np.clip(np.floor(v).astype(np.int32), 0, self.th - 1)
        x1 = (x0 + 1) % self.tw
        y1 = np.clip(y0 + 1, 0, self.th - 1)

        fx = (u - np.floor(u))[..., None].astype(np.float32)
        fy = (v - np.floor(v))[..., None].astype(np.float32)

        c00 = self.tex_rgb[y0, x0]
        c10 = self.tex_rgb[y0, x1]
        c01 = self.tex_rgb[y1, x0]
        c11 = self.tex_rgb[y1, x1]
        rgb = (c00 * (1.0 - fx) + c10 * fx) * (1.0 - fy) + (c01 * (1.0 - fx) + c11 * fx) * fy

        # Gradien tinggi untuk bump-mapped terrain shading
        xm = (x0 - 1) % self.tw
        ym = np.clip(y0 - 1, 0, self.th - 1)
        h_val = self.tex_h[y0, x0]
        grad_lon = (self.tex_h[y0, x1] - self.tex_h[y0, xm]) * 0.5
        grad_lat = (self.tex_h[ym, x0] - self.tex_h[y1, x0]) * 0.5

        return rgb, h_val, grad_lon, grad_lat

    def _inverse_morph_grid(
        self,
        sx: np.ndarray,
        sy: np.ndarray,
        cam: GlobeCamera,
    ) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Hitung koordinat (lon, lat) untuk seluruh layar saat morph_t berada di antara 0 dan 1."""
        m = max(0.0, min(1.0, float(cam.morph_t)))
        if m <= 1e-5:
            return project_inverse(
                sx / 2.2, sy / 2.2, "orthographic",
                cam.center_lon, cam.center_lat, cam.orbit_deg, cam.tilt_deg
            )
        if m >= 1.0 - 1e-5:
            return project_inverse(
                sx, sy, cam.flat_projection,
                cam.center_lon, cam.center_lat, 0.0, 0.0
            )

        # Inisialisasi dari campuran invers 3D & 2D lalu haluskan 4 langkah Newton
        lon3, lat3, vis3 = project_inverse(
            sx / 2.2, sy / 2.2, "orthographic",
            cam.center_lon, cam.center_lat, cam.orbit_deg, cam.tilt_deg
        )
        lon2, lat2, vis2 = project_inverse(
            sx, sy, cam.flat_projection,
            cam.center_lon, cam.center_lat, 0.0, 0.0
        )

        # Titik yang berada di dalam cakram 3D memakai awal dari bola 3D, sisanya dari peta datar
        w3 = (1.0 - m) * vis3.astype(np.float64)
        lon = np.where(w3 > 0.25, lon3, lon2)
        lat = np.where(w3 > 0.25, lat3, lat2)

        eps = 1e-3
        for _ in range(4):
            fx, fy, _ = project_morph(
                lon, lat, m, cam.flat_projection,
                cam.center_lon, cam.center_lat, cam.orbit_deg, cam.tilt_deg
            )
            rx = fx - sx
            ry = fy - sy

            fx_dlon, fy_dlon, _ = project_morph(
                lon + eps, lat, m, cam.flat_projection,
                cam.center_lon, cam.center_lat, cam.orbit_deg, cam.tilt_deg
            )
            fx_dlat, fy_dlat, _ = project_morph(
                lon, np.clip(lat + eps, -89.9, 89.9), m, cam.flat_projection,
                cam.center_lon, cam.center_lat, cam.orbit_deg, cam.tilt_deg
            )

            j11 = (fx_dlon - fx) / eps
            j21 = (fy_dlon - fy) / eps
            j12 = (fx_dlat - fx) / eps
            j22 = (fy_dlat - fy) / eps

            det = j11 * j22 - j12 * j21
            safe_det = np.where(np.abs(det) < 1e-8, 1e-8, det)
            dlon = (j22 * rx - j12 * ry) / safe_det
            dlat = (-j21 * rx + j11 * ry) / safe_det

            lon = wrap_lon(lon - np.clip(dlon, -15.0, 15.0))
            lat = np.clip(lat - np.clip(dlat, -15.0, 15.0), -89.99, 89.99)

        fx_end, fy_end, vis_end = project_morph(
            lon, lat, m, cam.flat_projection,
            cam.center_lon, cam.center_lat, cam.orbit_deg, cam.tilt_deg
        )
        err = np.hypot(fx_end - sx, fy_end - sy)
        valid = vis_end & (err < 0.08)
        return lon, lat, valid

    def render_frame(
        self,
        width: int,
        height: int,
        cam: Optional[GlobeCamera] = None,
        lighting: Optional[GlobeLighting] = None,
        bg_color: Tuple[int, int, int] = (10, 12, 16),
    ) -> Image.Image:
        """Render 1 frame peta/globe 3D lengkap ke PIL.Image RGB."""
        c = cam or GlobeCamera()
        lt = lighting or GlobeLighting()
        w, h = int(width), int(height)

        # Grid koordinat layar ternormalisasi dengan koreksi aspek rasio
        aspect = w / max(1.0, float(h))
        min_dim = min(w, h)
        # Radius dasar bola 3D ~ 0.42 dari sisi terpendek layar saat zoom=1.0
        base_scale = (2.2 * 2.38) / max(0.1, float(c.zoom))
        u = (np.arange(w, dtype=np.float64)[None, :] - (w * 0.5)) / min_dim
        v = ((h * 0.5) - np.arange(h, dtype=np.float64)[:, None]) / min_dim
        sx = u * base_scale
        sy = v * base_scale

        lon, lat, valid = self._inverse_morph_grid(sx, sy, c)
        tex_rgb, h_val, grad_lon, grad_lat = self._sample_equirectangular(lon, lat)

        # Normal permukaan 3D + perturbasi relief pegunungan
        nx, ny, nz = lonlat_to_unit_xyz(lon, lat)
        # Vektor tangen Timur & Utara pada bola
        lam = np.deg2rad(lon)
        phi = np.deg2rad(lat)
        ex, ey, ez = np.cos(lam), np.zeros_like(lam), -np.sin(lam)
        nx_north = -np.sin(phi) * np.sin(lam)
        ny_north = np.cos(phi)
        nz_north = -np.sin(phi) * np.cos(lam)

        rel = float(lt.relief_strength)
        nx = nx - rel * (grad_lon * ex + grad_lat * nx_north)
        ny = ny - rel * (grad_lon * ey + grad_lat * ny_north)
        nz = nz - rel * (grad_lon * ez + grad_lat * nz_north)
        n_len = np.sqrt(nx * nx + ny * ny + nz * nz) + 1e-8
        nx, ny, nz = nx / n_len, ny / n_len, nz / n_len

        # Vektor arah matahari
        sx_sun, sy_sun, sz_sun = lonlat_to_unit_xyz(np.array(lt.sun_lon), np.array(lt.sun_lat))
        ndotl = nx * sx_sun + ny * sy_sun + nz * sz_sun
        # Soft day/night terminator agar sisi malam tetap terbaca untuk dokumenter
        diffuse_term = np.clip((ndotl + 0.18) / 1.18, 0.0, 1.0)

        # Specular kilau laut (hanya pada area elevasi < 0)
        vx_cam, vy_cam, vz_cam = lonlat_to_unit_xyz(np.array(c.center_lon), np.array(c.center_lat))
        hx = sx_sun + vx_cam
        hy = sy_sun + vy_cam
        hz = sz_sun + vz_cam
        h_len = math.sqrt(hx * hx + hy * hy + hz * hz) + 1e-8
        hx, hy, hz = hx / h_len, hy / h_len, hz / h_len
        ndoth = np.clip(nx * hx + ny * hy + nz * hz, 0.0, 1.0)
        is_ocean = (h_val < 0.0).astype(np.float32)
        spec_term = (ndoth ** 28) * float(lt.specular) * is_ocean * (ndotl > 0.0)

        shade = (float(lt.ambient) + float(lt.diffuse) * diffuse_term)[..., None].astype(np.float32)
        lit_rgb = tex_rgb * shade + spec_term[..., None].astype(np.float32)

        # Graticule (garis lintang & bujur tipis)
        if lt.show_graticule and lt.graticule_step_deg > 0:
            step = float(lt.graticule_step_deg)
            dlon_grid = np.abs(((lon + step * 0.5) % step) - step * 0.5)
            dlat_grid = np.abs(((lat + step * 0.5) % step) - step * 0.5)
            line_w = 0.22 / max(0.5, float(c.zoom) ** 0.6)
            on_grid = (dlon_grid < line_w) | (dlat_grid < line_w)
            lit_rgb[on_grid] = lit_rgb[on_grid] * 0.72 + np.array([0.28, 0.34, 0.42], dtype=np.float32) * 0.28

        # Komposisi ke latar belakang + anti-aliasing tepi bola & atmosfer Fresnel
        bg_arr = np.empty((h, w, 3), dtype=np.float32)
        bg_arr[..., 0] = bg_color[0] / 255.0
        bg_arr[..., 1] = bg_color[1] / 255.0
        bg_arr[..., 2] = bg_color[2] / 255.0

        m = max(0.0, min(1.0, float(c.morph_t)))
        if m < 0.35:
            # Radius 3D dalam koordinat layar sx, sy adalah 2.2
            r_norm = np.hypot(sx, sy) / 2.2
            # Anti-aliased limb mask
            alpha = np.clip((1.004 - r_norm) / 0.008, 0.0, 1.0)[..., None].astype(np.float32)

            # Rim cahaya atmosfer biru di dalam dan sedikit di luar tepi bola
            rim_inner = np.exp(-((1.0 - np.clip(r_norm, 0.0, 1.0)) / 0.055) ** 2) * (r_norm <= 1.0)
            rim_outer = np.exp(-((np.maximum(0.0, r_norm - 1.0)) / 0.035) ** 2) * (r_norm > 1.0)
            atmo_mask = (rim_inner * 0.75 + rim_outer * 0.90) * float(lt.atmosphere_intensity) * (1.0 - m / 0.35)
            atmo_col = np.array(lt.atmosphere_color, dtype=np.float32)

            out = bg_arr * (1.0 - alpha) + lit_rgb * alpha
            out = out + atmo_mask[..., None].astype(np.float32) * atmo_col
        else:
            alpha = valid[..., None].astype(np.float32)
            out = bg_arr * (1.0 - alpha) + lit_rgb * alpha

        out_u8 = np.clip(out * 255.0, 0.0, 255.0).astype(np.uint8)
        return Image.fromarray(out_u8)

# === CINEMA_GLOBE_V35_HOOK ===
from maps.cinema_globe import (
    CinemaGlobeRenderer as _CinemaGlobeRenderer,
    DEFAULT_DOCUMENTARY_THEME as _DEFAULT_DOC_THEME,
)

_orig_globe_init = GlobeRenderer.__init__


def _cinema_globe_init(self, *args, **kwargs):
    theme = kwargs.get("theme", args[0] if args else _DEFAULT_DOC_THEME)
    highlight_countries = kwargs.pop("highlight_countries", None)
    show_graticule = kwargs.pop("show_graticule", True)
    show_country_borders = kwargs.pop("show_country_borders", True)
    default_tilt_deg = kwargs.pop("default_tilt_deg", 0.0)
    try:
        _orig_globe_init(self, *args, **kwargs)
    except Exception as _exc:
        logger.warning("[_cinema_globe_init] gagal menjalankan _orig_globe_init(): %s", _exc)
        self.theme = theme
    self._cinema = _CinemaGlobeRenderer(
        theme=str(theme or _DEFAULT_DOC_THEME),
        highlight_countries=highlight_countries,
        show_graticule=show_graticule,
        show_country_borders=show_country_borders,
        default_tilt_deg=default_tilt_deg,
    )


def _cinema_render_frame(self, width: int, height: int, cam=None, lighting=None, **kwargs):
    return self._cinema.render_frame(
        width=width,
        height=height,
        cam=cam,
        lighting=lighting,
        highlight_countries=kwargs.get("highlight_countries"),
        draw_borders=kwargs.get("draw_borders"),
        tilt_deg=kwargs.get("tilt_deg"),
    )


GlobeRenderer.__init__ = _cinema_globe_init
GlobeRenderer.render_frame = _cinema_render_frame
