from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, Optional, Sequence, Tuple, Union

import numpy as np


ArrayLike = Union[float, np.ndarray]

# ==============================================================================
# 1. KONSTANTA PROYEKSI KARTOGRAFI (MERCATOR, ROBINSON, EQUAL EARTH)
# ==============================================================================
MAX_MERCATOR_LAT = 85.05112878

# Tabel standar Robinson (0..90 derajat setiap 5 derajat)
_ROB_LAT_DEG = np.linspace(0.0, 90.0, 19, dtype=np.float64)
_ROB_X_COEFF = np.array([
    1.0000, 0.9986, 0.9954, 0.9900, 0.9822, 0.9730, 0.9600, 0.9427, 0.9216,
    0.8962, 0.8679, 0.8350, 0.7986, 0.7597, 0.7186, 0.6732, 0.6213, 0.5722, 0.5322
], dtype=np.float64)
_ROB_Y_COEFF = np.array([
    0.0000, 0.0620, 0.1240, 0.1860, 0.2480, 0.3100, 0.3720, 0.4340, 0.4958,
    0.5571, 0.6176, 0.6769, 0.7346, 0.7903, 0.8435, 0.8936, 0.9394, 0.9761, 1.0000
], dtype=np.float64)

# Koefisien Equal Earth (Savric et al., 2018)
_EE_A1 = 1.340264
_EE_A2 = -0.081106
_EE_A3 = 0.000893
_EE_A4 = 0.003796
_EE_SQRT3 = math.sqrt(3.0)
_EE_THETA_MAX = math.pi / 3.0
_EE_Y_MAX = _EE_THETA_MAX * (
    _EE_A1 + _EE_A2 * (_EE_THETA_MAX ** 2) + _EE_A3 * (_EE_THETA_MAX ** 6) + _EE_A4 * (_EE_THETA_MAX ** 8)
)


def wrap_lon(lon_deg: ArrayLike) -> np.ndarray:
    """Normalisasi bujur ke rentang [-180, 180)."""
    arr = np.asarray(lon_deg, dtype=np.float64)
    return ((arr + 180.0) % 360.0) - 180.0


# ==============================================================================
# 2. MATRIKS ROTASI KAMERA 3D ORTHOGRAPHIC (CENTER, ORBIT, TILT)
# ==============================================================================
def build_globe_rotation_matrix(
    center_lon: float = 0.0,
    center_lat: float = 0.0,
    orbit_deg: float = 0.0,
    tilt_deg: float = 0.0,
) -> np.ndarray:
    """
    Bangun matriks rotasi ortonormal 3x3 dari koordinat dunia ke koordinat kamera:
      - Dunia: +X = (0N, 90E), +Y = (90N Kutub Utara), +Z = (0N, 0E)
      - Kamera: +X = kanan layar, +Y = atas layar, +Z = mengarah ke penonton
    Karena M ortonormal, inversnya adalah M.T.
    """
    lam = math.radians(float(center_lon))
    phi = math.radians(float(center_lat))
    orb = math.radians(float(orbit_deg))
    tlt = math.radians(float(tilt_deg))

    # 1. Rotasi sumbu Y sebesar -center_lon agar center_lon menghadap +Z
    cy, sy = math.cos(-lam), math.sin(-lam)
    ry = np.array([
        [cy, 0.0, sy],
        [0.0, 1.0, 0.0],
        [-sy, 0.0, cy],
    ], dtype=np.float64)

    # 2. Rotasi sumbu X sebesar +center_lat agar center_lat berada di ekuator kamera
    cx, sx = math.cos(phi), math.sin(phi)
    rx_lat = np.array([
        [1.0, 0.0, 0.0],
        [0.0, cx, -sx],
        [0.0, sx, cx],
    ], dtype=np.float64)

    # 3. Rotasi sumbu Z sebesar -orbit (azimuth / roll)
    cz, sz = math.cos(-orb), math.sin(-orb)
    rz = np.array([
        [cz, -sz, 0.0],
        [sz, cz, 0.0],
        [0.0, 0.0, 1.0],
    ], dtype=np.float64)

    # 4. Rotasi sumbu X sebesar -tilt (memiringkan bola dunia untuk menampilkan relief/horizon)
    ct, st = math.cos(-tlt), math.sin(-tlt)
    rx_tilt = np.array([
        [1.0, 0.0, 0.0],
        [0.0, ct, -st],
        [0.0, st, ct],
    ], dtype=np.float64)

    return rx_tilt @ rz @ rx_lat @ ry


def lonlat_to_unit_xyz(lon_deg: np.ndarray, lat_deg: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    lam = np.deg2rad(lon_deg)
    phi = np.deg2rad(lat_deg)
    cos_p = np.cos(phi)
    x = cos_p * np.sin(lam)
    y = np.sin(phi)
    z = cos_p * np.cos(lam)
    return x, y, z


def unit_xyz_to_lonlat(x: np.ndarray, y: np.ndarray, z: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    lat = np.rad2deg(np.arcsin(np.clip(y, -1.0, 1.0)))
    lon = np.rad2deg(np.arctan2(x, z))
    return lon, lat


# ==============================================================================
# 3. FORWARD & INVERSE PROJECTION ENGINE (4 SISTEM KARTOGRAFI)
# ==============================================================================
def project_forward(
    lon_deg: ArrayLike,
    lat_deg: ArrayLike,
    projection: str = "orthographic",
    center_lon: float = 0.0,
    center_lat: float = 0.0,
    orbit_deg: float = 0.0,
    tilt_deg: float = 0.0,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    Proyeksikan (lon, lat) derajat ke bidang proyeksi ternormalisasi (x, y) dan mask visibilitas.
    Skala horizontal kira-kira [-pi, pi] untuk peta datar dan [-1, 1] untuk bola 3D.
    """
    proj = str(projection or "orthographic").strip().lower()
    lon_arr = np.asarray(lon_deg, dtype=np.float64)
    lat_arr = np.asarray(lat_deg, dtype=np.float64)
    dlon_deg = wrap_lon(lon_arr - float(center_lon))
    dlon = np.deg2rad(dlon_deg)

    if proj == "mercator":
        lat_c = np.clip(lat_arr, -MAX_MERCATOR_LAT, MAX_MERCATOR_LAT)
        phi = np.deg2rad(lat_c)
        x = dlon
        y = np.log(np.tan(math.pi * 0.25 + phi * 0.5))
        visible = np.abs(lat_arr) <= MAX_MERCATOR_LAT
        return x, y, visible

    if proj == "robinson":
        lat_c = np.clip(lat_arr, -90.0, 90.0)
        abs_lat = np.abs(lat_c)
        x_c = np.interp(abs_lat, _ROB_LAT_DEG, _ROB_X_COEFF)
        y_c = np.interp(abs_lat, _ROB_LAT_DEG, _ROB_Y_COEFF)
        x = 0.8487 * x_c * dlon
        y = 1.3523 * y_c * np.sign(lat_c)
        visible = np.abs(lat_arr) <= 90.0
        return x, y, visible

    if proj == "equal_earth":
        lat_c = np.clip(lat_arr, -90.0, 90.0)
        sin_theta = (_EE_SQRT3 * 0.5) * np.sin(np.deg2rad(lat_c))
        theta = np.arcsin(np.clip(sin_theta, -1.0, 1.0))
        t2 = theta * theta
        t6 = t2 * t2 * t2
        t8 = t6 * t2
        denom = 3.0 * (_EE_A1 + 3.0 * _EE_A2 * t2 + 7.0 * _EE_A3 * t6 + 9.0 * _EE_A4 * t8)
        x = (2.0 * _EE_SQRT3 * dlon * np.cos(theta)) / denom
        y = theta * (_EE_A1 + _EE_A2 * t2 + _EE_A3 * t6 + _EE_A4 * t8)
        visible = np.abs(lat_arr) <= 90.0
        return x, y, visible

    # Default: "orthographic" (3D Globe)
    wx, wy, wz = lonlat_to_unit_xyz(lon_arr, lat_arr)
    rot = build_globe_rotation_matrix(center_lon, center_lat, orbit_deg, tilt_deg)
    cx = rot[0, 0] * wx + rot[0, 1] * wy + rot[0, 2] * wz
    cy = rot[1, 0] * wx + rot[1, 1] * wy + rot[1, 2] * wz
    cz = rot[2, 0] * wx + rot[2, 1] * wy + rot[2, 2] * wz
    visible = cz >= 0.0
    return cx, cy, visible


def project_inverse(
    x: ArrayLike,
    y: ArrayLike,
    projection: str = "orthographic",
    center_lon: float = 0.0,
    center_lat: float = 0.0,
    orbit_deg: float = 0.0,
    tilt_deg: float = 0.0,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    Proyeksi balik dari bidang (x, y) ke koordinat geografis (lon, lat) derajat + mask valid.
    """
    proj = str(projection or "orthographic").strip().lower()
    x_arr = np.asarray(x, dtype=np.float64)
    y_arr = np.asarray(y, dtype=np.float64)

    if proj == "mercator":
        valid = np.abs(x_arr) <= math.pi
        lon = wrap_lon(np.rad2deg(x_arr) + float(center_lon))
        lat = np.rad2deg(2.0 * np.arctan(np.exp(np.clip(y_arr, -12.0, 12.0))) - math.pi * 0.5)
        valid = valid & (np.abs(lat) <= MAX_MERCATOR_LAT)
        return lon, lat, valid

    if proj == "robinson":
        y_norm = np.abs(y_arr) / 1.3523
        valid_y = y_norm <= 1.0
        abs_lat = np.interp(np.clip(y_norm, 0.0, 1.0), _ROB_Y_COEFF, _ROB_LAT_DEG)
        lat = abs_lat * np.sign(y_arr)
        x_c = np.interp(abs_lat, _ROB_LAT_DEG, _ROB_X_COEFF)
        dlon = x_arr / np.maximum(1e-6, 0.8487 * x_c)
        valid = valid_y & (np.abs(dlon) <= math.pi)
        lon = wrap_lon(np.rad2deg(dlon) + float(center_lon))
        return lon, lat, valid

    if proj == "equal_earth":
        valid_y = np.abs(y_arr) <= (_EE_Y_MAX + 1e-9)
        y_c = np.clip(y_arr, -_EE_Y_MAX, _EE_Y_MAX)
        theta = y_c.copy()
        for _ in range(7):
            t2 = theta * theta
            t6 = t2 * t2 * t2
            t8 = t6 * t2
            f = theta * (_EE_A1 + _EE_A2 * t2 + _EE_A3 * t6 + _EE_A4 * t8) - y_c
            df = _EE_A1 + 3.0 * _EE_A2 * t2 + 7.0 * _EE_A3 * t6 + 9.0 * _EE_A4 * t8
            theta = theta - f / np.maximum(1e-6, df)

        t2 = theta * theta
        t6 = t2 * t2 * t2
        t8 = t6 * t2
        df = _EE_A1 + 3.0 * _EE_A2 * t2 + 7.0 * _EE_A3 * t6 + 9.0 * _EE_A4 * t8
        dlon = (3.0 * x_arr * df) / np.maximum(1e-6, 2.0 * _EE_SQRT3 * np.cos(theta))
        sin_phi = np.clip((2.0 / _EE_SQRT3) * np.sin(theta), -1.0, 1.0)
        lat = np.rad2deg(np.arcsin(sin_phi))
        lon = wrap_lon(np.rad2deg(dlon) + float(center_lon))
        valid = valid_y & (np.abs(dlon) <= math.pi)
        return lon, lat, valid

    # Default: "orthographic" (3D Globe)
    r2 = x_arr * x_arr + y_arr * y_arr
    valid = r2 <= 1.0
    z_cam = np.sqrt(np.maximum(0.0, 1.0 - r2))

    rot = build_globe_rotation_matrix(center_lon, center_lat, orbit_deg, tilt_deg)
    inv_rot = rot.T
    wx = inv_rot[0, 0] * x_arr + inv_rot[0, 1] * y_arr + inv_rot[0, 2] * z_cam
    wy = inv_rot[1, 0] * x_arr + inv_rot[1, 1] * y_arr + inv_rot[1, 2] * z_cam
    wz = inv_rot[2, 0] * x_arr + inv_rot[2, 1] * y_arr + inv_rot[2, 2] * z_cam

    lon, lat = unit_xyz_to_lonlat(wx, wy, wz)
    return lon, lat, valid


# ==============================================================================
# 4. SEAMLESS 3D GLOBE <-> 2D FLAT MAP MORPHING
# ==============================================================================
def project_morph(
    lon_deg: ArrayLike,
    lat_deg: ArrayLike,
    morph_t: float = 0.0,
    flat_projection: str = "equal_earth",
    center_lon: float = 0.0,
    center_lat: float = 0.0,
    orbit_deg: float = 0.0,
    tilt_deg: float = 0.0,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    Interpolasi mulus antara bola bumi 3D (morph_t = 0.0) dan peta datar 2D (morph_t = 1.0).
    Skala 3D dikalibrasi (x * 2.2) agar ukuran visual ekuator seimbang saat transisi.
    """
    m = max(0.0, min(1.0, float(morph_t)))
    if m <= 1e-5:
        x3, y3, vis = project_forward(lon_deg, lat_deg, "orthographic", center_lon, center_lat, orbit_deg, tilt_deg)
        return x3 * 2.2, y3 * 2.2, vis
    if m >= 1.0 - 1e-5:
        return project_forward(lon_deg, lat_deg, flat_projection, center_lon, center_lat, 0.0, 0.0)

    x3, y3, vis3 = project_forward(lon_deg, lat_deg, "orthographic", center_lon, center_lat, orbit_deg, tilt_deg)
    x2, y2, vis2 = project_forward(lon_deg, lat_deg, flat_projection, center_lon, center_lat, 0.0, 0.0)

    x = (1.0 - m) * (x3 * 2.2) + m * x2
    y = (1.0 - m) * (y3 * 2.2) + m * y2
    # Saat morph > 0.35, belahan belakang bumi mulai terbuka menjadi peta datar
    vis = vis3 if m < 0.35 else vis2
    return x, y, vis


# ==============================================================================
# 5. CAMERA RIG HIERARKIS (GLOBAL -> REGIONAL -> COUNTRY -> CITY)
# ==============================================================================
CAMERA_VIEW_PRESETS: Dict[str, Dict[str, float]] = {
    "global": {"zoom": 1.0, "tilt": 12.0},
    "regional": {"zoom": 2.4, "tilt": 18.0},
    "country": {"zoom": 4.8, "tilt": 22.0},
    "city": {"zoom": 11.5, "tilt": 28.0},
}


@dataclass
class GlobeCamera:
    center_lon: float = 105.0
    center_lat: float = -2.0
    zoom: float = 1.0
    orbit_deg: float = 0.0
    tilt_deg: float = 10.0
    morph_t: float = 0.0
    flat_projection: str = "equal_earth"

    @classmethod
    def from_view_level(
        cls,
        level: str,
        lon: float,
        lat: float,
        orbit_deg: float = 0.0,
        morph_t: float = 0.0,
        flat_projection: str = "equal_earth",
    ) -> "GlobeCamera":
        preset = CAMERA_VIEW_PRESETS.get(str(level).strip().lower(), CAMERA_VIEW_PRESETS["global"])
        return cls(
            center_lon=float(lon),
            center_lat=float(lat),
            zoom=preset["zoom"],
            orbit_deg=float(orbit_deg),
            tilt_deg=preset["tilt"],
            morph_t=float(morph_t),
            flat_projection=flat_projection,
        )

    def interpolate_to(self, target: "GlobeCamera", progress: float) -> "GlobeCamera":
        u = max(0.0, min(1.0, float(progress)))
        # Shortest angular path untuk bujur
        dlon = ((target.center_lon - self.center_lon + 180.0) % 360.0) - 180.0
        # Logarithmic zoom interpolation agar terasa natural secara optik
        z0 = max(0.1, self.zoom)
        z1 = max(0.1, target.zoom)
        zoom = math.exp(math.log(z0) + (math.log(z1) - math.log(z0)) * u)

        return GlobeCamera(
            center_lon=float(wrap_lon(self.center_lon + dlon * u)),
            center_lat=self.center_lat + (target.center_lat - self.center_lat) * u,
            zoom=zoom,
            orbit_deg=self.orbit_deg + (target.orbit_deg - self.orbit_deg) * u,
            tilt_deg=self.tilt_deg + (target.tilt_deg - self.tilt_deg) * u,
            morph_t=self.morph_t + (target.morph_t - self.morph_t) * u,
            flat_projection=target.flat_projection if u >= 0.5 else self.flat_projection,
        )
