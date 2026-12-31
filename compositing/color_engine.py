from __future__ import annotations
import logging

import os
from typing import Any, Dict, Optional, Tuple

import numpy as np
from PIL import Image
logger = logging.getLogger(__name__)


def srgb_to_linear(arr: np.ndarray) -> np.ndarray:
    c = np.clip(arr, 0.0, 1.0).astype(np.float32)
    return np.where(c <= 0.04045, c / 12.92, np.power((c + 0.055) / 1.055, 2.4))


def linear_to_srgb(arr: np.ndarray) -> np.ndarray:
    c = np.maximum(arr, 0.0).astype(np.float32)
    out = np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(c, 1.0 / 2.4) - 0.055)
    return np.clip(out, 0.0, 1.0)


def alpha_composite_linear(bottom: Image.Image, top: Image.Image) -> Image.Image:
    b_rgba = np.asarray(bottom.convert("RGBA"), dtype=np.float32) / 255.0
    t_rgba = np.asarray(top.convert("RGBA"), dtype=np.float32) / 255.0

    b_lin = srgb_to_linear(b_rgba[..., :3])
    t_lin = srgb_to_linear(t_rgba[..., :3])
    ba = b_rgba[..., 3:4]
    ta = t_rgba[..., 3:4]

    out_a = ta + ba * (1.0 - ta)
    safe_a = np.maximum(out_a, 1e-6)
    out_lin = (t_lin * ta + b_lin * ba * (1.0 - ta)) / safe_a
    out_srgb = linear_to_srgb(out_lin)

    res = np.concatenate([out_srgb, np.clip(out_a, 0.0, 1.0)], axis=-1)
    return Image.fromarray(np.clip(res * 255.0, 0.0, 255.0).astype(np.uint8))


def tone_map_aces(lin_rgb: np.ndarray) -> np.ndarray:
    x = np.maximum(lin_rgb, 0.0)
    num = x * (2.51 * x + 0.03)
    den = x * (2.43 * x + 0.59) + 0.14
    return np.clip(num / np.maximum(den, 1e-6), 0.0, 1.0)


def tone_map_agx(lin_rgb: np.ndarray) -> np.ndarray:
    x = np.maximum(lin_rgb, 0.0)
    mapped = x / (1.0 + np.power(x, 1.15))
    return np.clip(mapped * 1.88, 0.0, 1.0)


_LUT_CACHE: Dict[str, Tuple[np.ndarray, np.ndarray, np.ndarray]] = {}


def load_cube_lut(cube_path: str) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    abs_p = os.path.abspath(cube_path)
    if abs_p in _LUT_CACHE:
        return _LUT_CACHE[abs_p]

    size = 0
    d_min = np.array([0.0, 0.0, 0.0], dtype=np.float32)
    d_max = np.array([1.0, 1.0, 1.0], dtype=np.float32)
    rows = []

    with open(abs_p, "r", encoding="utf-8", errors="ignore") as f:
        for raw_line in f:
            line = raw_line.strip()
            if not line or line.startswith("#") or line.startswith("TITLE"):
                continue
            parts = line.split()
            key = parts[0].upper()
            if key == "LUT_3D_SIZE" and len(parts) >= 2:
                size = int(parts[1])
            elif key == "DOMAIN_MIN" and len(parts) >= 4:
                d_min = np.array([float(parts[1]), float(parts[2]), float(parts[3])], dtype=np.float32)
            elif key == "DOMAIN_MAX" and len(parts) >= 4:
                d_max = np.array([float(parts[1]), float(parts[2]), float(parts[3])], dtype=np.float32)
            elif len(parts) == 3:
                try:
                    rows.append((float(parts[0]), float(parts[1]), float(parts[2])))
                except ValueError as _exc:
                    logger.warning("[load_cube_lut] gagal menjalankan append(): %s", _exc)
                    continue

    if size <= 1 or len(rows) < size ** 3:
        raise ValueError(f"File 3D LUT tidak valid: {cube_path}")

    arr = np.array(rows[: size ** 3], dtype=np.float32).reshape(size, size, size, 3)
    lut_rgb = np.transpose(arr, (2, 1, 0, 3)).copy()
    _LUT_CACHE[abs_p] = (lut_rgb, d_min, d_max)
    return _LUT_CACHE[abs_p]


def apply_3d_lut(
    srgb: np.ndarray,
    lut_rgb: np.ndarray,
    d_min: Optional[np.ndarray] = None,
    d_max: Optional[np.ndarray] = None,
    strength: float = 1.0,
) -> np.ndarray:
    st = max(0.0, min(1.0, float(strength)))
    if st <= 1e-4:
        return srgb

    n = lut_rgb.shape[0]
    lo = d_min if d_min is not None else np.zeros(3, dtype=np.float32)
    hi = d_max if d_max is not None else np.ones(3, dtype=np.float32)
    span = np.maximum(hi - lo, 1e-6)

    norm = np.clip((srgb - lo) / span, 0.0, 1.0) * (n - 1)
    i0 = np.floor(norm).astype(np.int32)
    i1 = np.minimum(i0 + 1, n - 1)
    f = (norm - i0).astype(np.float32)

    r0, g0, b0 = i0[..., 0], i0[..., 1], i0[..., 2]
    r1, g1, b1 = i1[..., 0], i1[..., 1], i1[..., 2]
    fr, fg, fb = f[..., 0:1], f[..., 1:2], f[..., 2:3]

    c00 = lut_rgb[r0, g0, b0] * (1.0 - fr) + lut_rgb[r1, g0, b0] * fr
    c10 = lut_rgb[r0, g1, b0] * (1.0 - fr) + lut_rgb[r1, g1, b0] * fr
    c01 = lut_rgb[r0, g0, b1] * (1.0 - fr) + lut_rgb[r1, g0, b1] * fr
    c11 = lut_rgb[r0, g1, b1] * (1.0 - fr) + lut_rgb[r1, g1, b1] * fr

    c0 = c00 * (1.0 - fg) + c10 * fg
    c1 = c01 * (1.0 - fg) + c11 * fg
    graded = c0 * (1.0 - fb) + c1 * fb

    return np.clip(srgb * (1.0 - st) + graded * st, 0.0, 1.0)


# ==============================================================================
# FILMIC COLOR GRADING — Lift / Gamma / Gain + Kodak 2383 + Auto Shot-Match
# ==============================================================================

def apply_lift_gamma_gain(
    arr: np.ndarray,
    lift: Tuple[float, float, float] = (0.0, 0.0, 0.0),
    gamma: Tuple[float, float, float] = (1.0, 1.0, 1.0),
    gain: Tuple[float, float, float] = (1.0, 1.0, 1.0),
) -> np.ndarray:
    """
    DaVinci Resolve-style Lift / Gamma / Gain wheels — semua di linear light.

    lift  : offset shadows (negatif = gelapi bayangan, positif = angkat)
    gamma : midtone power law (< 1 terangkan, > 1 gelapkan)
    gain  : highlight multiplier per channel (setara Gain knob di Resolve)

    Input  : float32 linear RGB array (H, W, 3), range 0–∞
    Output : float32 linear RGB array, range diklem 0–1
    """
    li = np.array(lift,  dtype=np.float32)   # shape (3,)
    ga = np.array(gamma, dtype=np.float32)
    gn = np.array(gain,  dtype=np.float32)

    # Lift: additive offset (applied before gamma)
    out = arr + li

    # Gain: multiplicative (applied after lift)
    out = out * gn

    # Gamma: power law — gunakan log-space aman agar eksponensial tidak meledak
    safe = np.maximum(out, 1e-6)
    # Gamma 1.0 → no-op; < 1 brighter midtones, > 1 darker
    out = np.where(out > 0.0, np.power(safe, 1.0 / np.maximum(ga, 1e-4)), out)

    return np.clip(out, 0.0, 1.0).astype(np.float32)


def apply_kodak_2383(
    arr: np.ndarray,
    strength: float = 0.85,
) -> np.ndarray:
    """
    Emulasi parametrik Kodak Vision 2383 print stock.

    Karakter khas:
      • Shadow density lebih tinggi (Lift +0.015 di R/G/B)
      • Warm highlight rolloff di R, slight B rolloff (orange-teal)
      • Slight contrast S-curve di midtones
      • Overall saturation sedikit menurun (film look)

    Input  : float32 linear RGB (H, W, 3), range 0–1
    Output : float32 linear RGB, range 0–1
    """
    st = max(0.0, min(1.0, float(strength)))
    if st < 1e-4:
        return arr

    # 1. Shadow density (Lift)
    lift_arr = apply_lift_gamma_gain(
        arr,
        lift=(0.015, 0.012, 0.010),
        gamma=(1.0, 1.0, 1.0),
        gain=(1.0, 1.0, 1.0),
    )

    # 2. Warm highlight rolloff: boost R, slight drop B for highlights
    lum = (0.2126 * lift_arr[..., 0] + 0.7152 * lift_arr[..., 1] + 0.0722 * lift_arr[..., 2])[..., None]
    hi_mask = np.clip((lum - 0.6) / 0.3, 0.0, 1.0)

    warm = lift_arr.copy()
    warm[..., 0] = np.clip(lift_arr[..., 0] + hi_mask[..., 0] * 0.04, 0.0, 1.0)
    warm[..., 1] = np.clip(lift_arr[..., 1] + hi_mask[..., 0] * 0.01, 0.0, 1.0)
    warm[..., 2] = np.clip(lift_arr[..., 2] - hi_mask[..., 0] * 0.03, 0.0, 1.0)

    # 3. Slight contrast S-curve di linear space
    # S-curve: kompres low & high, angkat midtone (pivot 0.18)
    pivot = 0.18
    contrast_power = 1.08
    s_curve = np.where(
        warm > 0.0,
        pivot * np.power(np.maximum(warm / pivot, 1e-6), contrast_power),
        0.0,
    )
    s_curve = np.clip(s_curve, 0.0, 1.0)

    # 4. Slight desaturation (film look)
    lum2 = (0.2126 * s_curve[..., 0] + 0.7152 * s_curve[..., 1] + 0.0722 * s_curve[..., 2])[..., None]
    desat = lum2 + (s_curve - lum2) * 0.92

    # Blend dengan strength
    result = arr * (1.0 - st) + desat * st
    return np.clip(result, 0.0, 1.0).astype(np.float32)


def auto_shot_match(
    src: np.ndarray,
    target_stats: Optional[Dict[str, Any]] = None,
    target_image: Optional[np.ndarray] = None,
) -> np.ndarray:
    """
    Cocokkan tampilan warna *src* ke *target* berdasarkan mean & std per-channel.

    Dua cara penggunaan:
      A. target_stats = {"mean": [R, G, B], "std": [R, G, B]}  — statistik pre-computed
      B. target_image  = np.ndarray (H2,W2,3) float32 linear — hitung langsung

    Input  : float32 linear RGB array (H, W, 3)
    Output : float32 linear RGB array, matched

    Cocok untuk menyamakan warna footage arsip/B-roll agar selaras dengan grade utama.
    """
    src_arr = np.asarray(src, dtype=np.float32)
    H, W, C = src_arr.shape
    if C < 3:
        return src_arr

    if target_image is not None:
        tgt = np.asarray(target_image, dtype=np.float32)
        t_mean = np.mean(tgt.reshape(-1, C), axis=0)[:3]
        t_std  = np.std(tgt.reshape(-1, C), axis=0)[:3]
    elif target_stats is not None:
        t_mean = np.array(target_stats.get("mean", [0.5, 0.5, 0.5]), dtype=np.float32)
        t_std  = np.array(target_stats.get("std",  [0.1, 0.1, 0.1]), dtype=np.float32)
    else:
        return src_arr  # tidak ada target → passthrough

    flat = src_arr.reshape(-1, C)
    s_mean = np.mean(flat, axis=0)[:3]
    s_std  = np.std(flat, axis=0)[:3]

    # z-score normalisasi → rescale ke distribusi target
    safe_std = np.maximum(s_std, 1e-6)
    matched_flat = flat.copy()
    for ch in range(3):
        z = (flat[:, ch] - s_mean[ch]) / safe_std[ch]
        matched_flat[:, ch] = z * max(1e-6, t_std[ch]) + t_mean[ch]

    return np.clip(matched_flat.reshape(H, W, C), 0.0, 1.0).astype(np.float32)


# ---------------------------------------------------------------------------
# Convenience wrapper yang bisa dipanggil dari apply_color_grade
# ---------------------------------------------------------------------------

def apply_filmic_grade(
    image: Image.Image,
    lift: Tuple[float, float, float] = (0.0, 0.0, 0.0),
    gamma: Tuple[float, float, float] = (1.0, 1.0, 1.0),
    gain: Tuple[float, float, float] = (1.0, 1.0, 1.0),
    kodak_2383: float = 0.0,
    shot_match_stats: Optional[Dict[str, Any]] = None,
) -> Image.Image:
    """
    Terapkan Lift/Gamma/Gain + (opsional) Kodak 2383 + (opsional) auto shot-match.

    Menerima PIL Image (modus apa pun), mengembalikan PIL Image mode asli.
    Semua operasi di linear light.
    """
    orig_mode = image.mode
    rgb = np.asarray(image.convert("RGB"), dtype=np.float32) / 255.0
    lin = srgb_to_linear(rgb)

    # Lift / Gamma / Gain
    if any(abs(v) > 1e-5 for v in lift) or any(abs(v - 1.0) > 1e-5 for v in gamma) \
            or any(abs(v - 1.0) > 1e-5 for v in gain):
        lin = apply_lift_gamma_gain(lin, lift, gamma, gain)

    # Kodak 2383
    if kodak_2383 > 1e-4:
        lin = apply_kodak_2383(lin, strength=float(kodak_2383))

    # Auto shot-match
    if shot_match_stats:
        lin = auto_shot_match(lin, target_stats=shot_match_stats)

    srgb_out = linear_to_srgb(lin)
    out_img = Image.fromarray(np.clip(srgb_out * 255.0, 0.0, 255.0).astype(np.uint8))
    return out_img.convert(orig_mode) if orig_mode != "RGB" else out_img


COLOR_GRADE_PRESETS: Dict[str, Dict[str, Any]] = {
    "neutral": {
        "exposure": 0.0, "contrast": 1.0, "saturation": 1.0,
        "temperature": 0.0, "tint": 0.0,
        "shadows_tint": (0.0, 0.0, 0.0), "highlights_tint": (0.0, 0.0, 0.0),
        "tone_map": "none",
    },
    "vox_editorial": {
        "exposure": 0.06, "contrast": 1.08, "saturation": 1.06,
        "temperature": 0.03, "tint": 0.0,
        "shadows_tint": (-0.01, 0.005, 0.02), "highlights_tint": (0.02, 0.015, -0.01),
        "tone_map": "agx",
    },
    "johnny_harris_archival": {
        "exposure": 0.02, "contrast": 1.14, "saturation": 0.90,
        "temperature": 0.11, "tint": 0.02,
        "shadows_tint": (0.02, 0.01, -0.02), "highlights_tint": (0.05, 0.03, -0.03),
        "tone_map": "aces",
    },
    "geopolitical_intel": {
        "exposure": 0.04, "contrast": 1.12, "saturation": 0.94,
        "temperature": -0.09, "tint": -0.01,
        "shadows_tint": (-0.02, 0.005, 0.035), "highlights_tint": (-0.01, 0.01, 0.03),
        "tone_map": "aces",
    },
    "noir_investigation": {
        "exposure": -0.05, "contrast": 1.24, "saturation": 0.62,
        "temperature": -0.05, "tint": 0.0,
        "shadows_tint": (-0.015, -0.01, 0.015), "highlights_tint": (0.02, 0.015, 0.0),
        "tone_map": "aces",
    },
    "teal_orange_cinema": {
        "exposure": 0.05, "contrast": 1.15, "saturation": 1.10,
        "temperature": 0.05, "tint": 0.01,
        "shadows_tint": (-0.03, 0.015, 0.04), "highlights_tint": (0.05, 0.02, -0.03),
        "tone_map": "aces",
    },
}


def apply_color_grade(
    image: Image.Image,
    preset: str = "neutral",
    overrides: Optional[Dict[str, Any]] = None,
    base_dir: str = ".",
) -> Image.Image:
    cfg = dict(COLOR_GRADE_PRESETS.get(str(preset or "neutral").strip().lower(), COLOR_GRADE_PRESETS["neutral"]))
    if overrides:
        cfg.update(overrides)

    lut_path = cfg.get("lut") or cfg.get("lut_path")
    kodak_amt = float(cfg.get("kodak_2383", 0.0) or 0.0)
    shot_stats = cfg.get("shot_match_stats")
    is_identity = (
        not lut_path
        and kodak_amt <= 1e-4
        and not shot_stats
        and abs(float(cfg.get("exposure", 0.0))) < 1e-4
        and abs(float(cfg.get("contrast", 1.0)) - 1.0) < 1e-4
        and abs(float(cfg.get("saturation", 1.0)) - 1.0) < 1e-4
        and abs(float(cfg.get("temperature", 0.0))) < 1e-4
        and abs(float(cfg.get("tint", 0.0))) < 1e-4
        and cfg.get("tone_map", "none") == "none"
    )
    if is_identity:
        return image

    orig_mode = image.mode
    rgb = np.asarray(image.convert("RGB"), dtype=np.float32) / 255.0
    lin = srgb_to_linear(rgb)

    ev = float(cfg.get("exposure", 0.0))
    if abs(ev) > 1e-4:
        lin = lin * (2.0 ** ev)

    temp = float(cfg.get("temperature", 0.0))
    tint = float(cfg.get("tint", 0.0))
    if abs(temp) > 1e-4 or abs(tint) > 1e-4:
        wb = np.array([1.0 + temp * 0.35, 1.0 + tint * 0.25, 1.0 - temp * 0.35], dtype=np.float32)
        lin = lin * np.maximum(0.2, wb)

    lum = (0.2126 * lin[..., 0] + 0.7152 * lin[..., 1] + 0.0722 * lin[..., 2])[..., None]
    sh_tint = np.array(cfg.get("shadows_tint", (0.0, 0.0, 0.0)), dtype=np.float32)
    hi_tint = np.array(cfg.get("highlights_tint", (0.0, 0.0, 0.0)), dtype=np.float32)
    sh_mask = np.clip(1.0 - lum * 2.0, 0.0, 1.0)
    hi_mask = np.clip((lum - 0.35) * 1.6, 0.0, 1.0)
    lin = np.maximum(0.0, lin + sh_mask * sh_tint + hi_mask * hi_tint)

    contrast = float(cfg.get("contrast", 1.0))
    if abs(contrast - 1.0) > 1e-4:
        pivot = 0.18
        lin = np.maximum(0.0, pivot * np.power(np.maximum(lin / pivot, 1e-6), contrast))

    sat = float(cfg.get("saturation", 1.0))
    if abs(sat - 1.0) > 1e-4:
        lum_new = (0.2126 * lin[..., 0] + 0.7152 * lin[..., 1] + 0.0722 * lin[..., 2])[..., None]
        lin = np.maximum(0.0, lum_new + (lin - lum_new) * sat)

    tmap = str(cfg.get("tone_map", "none")).strip().lower()
    if tmap == "aces":
        lin = tone_map_aces(lin)
    elif tmap == "agx":
        lin = tone_map_agx(lin)

    if kodak_amt > 1e-4:
        lin = apply_kodak_2383(lin, strength=kodak_amt)

    if isinstance(shot_stats, dict) and shot_stats:
        lin = auto_shot_match(lin, target_stats=shot_stats)

    srgb_out = linear_to_srgb(lin)

    if lut_path:
        full_lut = lut_path if os.path.isabs(lut_path) else os.path.join(base_dir, lut_path)
        if os.path.isfile(full_lut):
            lut_tensor, d_min, d_max = load_cube_lut(full_lut)
            srgb_out = apply_3d_lut(srgb_out, lut_tensor, d_min, d_max, strength=float(cfg.get("lut_strength", 1.0)))

    out_img = Image.fromarray(np.clip(srgb_out * 255.0, 0.0, 255.0).astype(np.uint8))
    return out_img.convert(orig_mode) if orig_mode != "RGB" else out_img
