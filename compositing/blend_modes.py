from __future__ import annotations
# -*- coding: utf-8 -*-
"""
compositing/blend_modes.py — NLE-Grade Blend Modes & Per-Element Motion Blur
=============================================================================
Implementasi blend mode layar, multiply, overlay, soft-light, hard-light,
add, darken, lighten, dan difference — semua beroperasi di float32 linear light.

Juga menyediakan:
  apply_blend(canvas, layer, mode, opacity) → Image  — API tunggal blend
  apply_motion_blur(img, dx, dy, shutter_deg, samples) → Image — directional blur

Semua fungsi aman dipakai tanpa library tambahan (hanya NumPy + Pillow).
"""

import math
from typing import Optional

import numpy as np
from PIL import Image

from compositing.color_engine import linear_to_srgb, srgb_to_linear


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _to_lin_rgba(img: Image.Image) -> np.ndarray:
    """Konversi PIL Image RGBA → float32 (H,W,4) linear light (RGB terlinear, A tetap linear)."""
    arr = np.asarray(img.convert("RGBA"), dtype=np.float32) / 255.0
    lin = srgb_to_linear(arr[..., :3])
    return np.concatenate([lin, arr[..., 3:4]], axis=-1)


def _from_lin_rgba(arr: np.ndarray) -> Image.Image:
    """Konversi float32 (H,W,4) linear light → PIL Image RGBA."""
    srgb = linear_to_srgb(np.clip(arr[..., :3], 0.0, 1.0))
    alpha = np.clip(arr[..., 3:4], 0.0, 1.0)
    out = np.concatenate([srgb, alpha], axis=-1)
    return Image.fromarray((out * 255.0).astype(np.uint8), mode="RGBA")


# ---------------------------------------------------------------------------
# Core blend mode functions (operate on float32 linear RGB arrays, range 0–1)
# Input: b = bottom layer, t = top layer. Returns blended RGB.
# ---------------------------------------------------------------------------

def blend_normal(b: np.ndarray, t: np.ndarray) -> np.ndarray:
    return t


def blend_multiply(b: np.ndarray, t: np.ndarray) -> np.ndarray:
    return b * t


def blend_screen(b: np.ndarray, t: np.ndarray) -> np.ndarray:
    return 1.0 - (1.0 - b) * (1.0 - t)


def blend_overlay(b: np.ndarray, t: np.ndarray) -> np.ndarray:
    low = 2.0 * b * t
    high = 1.0 - 2.0 * (1.0 - b) * (1.0 - t)
    return np.where(b < 0.5, low, high)


def blend_soft_light(b: np.ndarray, t: np.ndarray) -> np.ndarray:
    # Peele / W3C formula
    t2 = t * t
    low = b - (1.0 - 2.0 * t) * b * (1.0 - b)
    # For t > 0.5 we need D(b):
    sq = np.sqrt(np.maximum(b, 0.0))
    db = np.where(b <= 0.25,
                  ((16.0 * b - 12.0) * b + 4.0) * b,
                  sq)
    high = b + (2.0 * t - 1.0) * (db - b)
    return np.where(t <= 0.5, low, high)


def blend_hard_light(b: np.ndarray, t: np.ndarray) -> np.ndarray:
    # Hard light = overlay dengan peran b dan t ditukar
    return blend_overlay(t, b)


def blend_add(b: np.ndarray, t: np.ndarray) -> np.ndarray:
    return np.clip(b + t, 0.0, 1.0)


def blend_darken(b: np.ndarray, t: np.ndarray) -> np.ndarray:
    return np.minimum(b, t)


def blend_lighten(b: np.ndarray, t: np.ndarray) -> np.ndarray:
    return np.maximum(b, t)


def blend_difference(b: np.ndarray, t: np.ndarray) -> np.ndarray:
    return np.abs(b - t)


def blend_exclusion(b: np.ndarray, t: np.ndarray) -> np.ndarray:
    return b + t - 2.0 * b * t


def blend_color_dodge(b: np.ndarray, t: np.ndarray) -> np.ndarray:
    return np.where(t >= 1.0, 1.0, np.minimum(1.0, b / np.maximum(1.0 - t, 1e-6)))


def blend_color_burn(b: np.ndarray, t: np.ndarray) -> np.ndarray:
    return np.where(t <= 0.0, 0.0, 1.0 - np.minimum(1.0, (1.0 - b) / np.maximum(t, 1e-6)))


# ---------------------------------------------------------------------------
# Dispatch table
# ---------------------------------------------------------------------------

_BLEND_FUNCS = {
    "normal":      blend_normal,
    "multiply":    blend_multiply,
    "screen":      blend_screen,
    "overlay":     blend_overlay,
    "softlight":   blend_soft_light,
    "soft_light":  blend_soft_light,
    "hardlight":   blend_hard_light,
    "hard_light":  blend_hard_light,
    "add":         blend_add,
    "linear_dodge": blend_add,
    "darken":      blend_darken,
    "lighten":     blend_lighten,
    "difference":  blend_difference,
    "exclusion":   blend_exclusion,
    "color_dodge": blend_color_dodge,
    "color_burn":  blend_color_burn,
}


def _normalize_mode(mode: Optional[str]) -> str:
    if not mode:
        return "normal"
    return str(mode).strip().lower().replace("-", "").replace(" ", "")


# ---------------------------------------------------------------------------
# Main public API
# ---------------------------------------------------------------------------

def apply_blend(
    canvas: Image.Image,
    layer: Image.Image,
    mode: str = "normal",
    opacity: float = 1.0,
) -> Image.Image:
    """
    Tempel *layer* di atas *canvas* menggunakan blend mode tertentu.

    Parameters
    ----------
    canvas  : gambar dasar (modus apa pun; akan dikonversi ke RGBA)
    layer   : layer atas (modus apa pun; akan dikonversi ke RGBA)
    mode    : nama blend mode (normal / multiply / screen / overlay / softlight /
              hardlight / add / darken / lighten / difference / exclusion / …)
    opacity : pengali opasitas layer atas (0.0–1.0)

    Returns
    -------
    PIL Image RGBA dengan ukuran yang sama dengan canvas
    """
    op = max(0.0, min(1.0, float(opacity)))
    key = _normalize_mode(mode)
    blend_fn = _BLEND_FUNCS.get(key, blend_normal)

    # Resize layer jika berbeda ukuran
    if layer.size != canvas.size:
        layer = layer.resize(canvas.size, Image.Resampling.BILINEAR)

    # Konversi ke linear float32 RGBA
    b_lin = _to_lin_rgba(canvas)   # (H, W, 4)
    t_lin = _to_lin_rgba(layer)    # (H, W, 4)

    b_rgb = b_lin[..., :3]
    t_rgb = t_lin[..., :3]
    b_a   = b_lin[..., 3:4]
    t_a   = t_lin[..., 3:4] * op  # opasitas diterapkan ke alpha layer

    # Blend RGB
    if key == "normal":
        blended_rgb = t_rgb
    else:
        blended_rgb = np.clip(blend_fn(b_rgb, t_rgb), 0.0, 1.0)

    # Porter-Duff: source-over dengan RGB yang sudah di-blend
    out_a = t_a + b_a * (1.0 - t_a)
    safe_a = np.maximum(out_a, 1e-6)
    out_rgb = (blended_rgb * t_a + b_rgb * b_a * (1.0 - t_a)) / safe_a

    result = np.concatenate([np.clip(out_rgb, 0.0, 1.0), np.clip(out_a, 0.0, 1.0)], axis=-1)
    return _from_lin_rgba(result)


# ---------------------------------------------------------------------------
# P1C — Per-Element Directional Motion Blur (shutter-angle model 180°)
# ---------------------------------------------------------------------------

def apply_motion_blur(
    img: Image.Image,
    dx: float,
    dy: float,
    shutter_deg: float = 180.0,
    samples: int = 7,
    threshold_px: float = 2.5,
) -> Image.Image:
    """
    Terapkan directional motion blur berdasarkan vektor kecepatan (dx, dy) piksel/frame.

    Parameters
    ----------
    img         : PIL Image sumber
    dx, dy      : perpindahan piksel antar frame (velocity vector)
    shutter_deg : sudut shutter kamera (180° = standar sinema)
    samples     : jumlah sampel akumulasi (lebih tinggi = lebih halus, lebih lambat)
    threshold_px: lewati blur jika total perpindahan di bawah threshold ini

    Returns
    -------
    PIL Image dengan motion blur terapan; sama persis jika kecepatan di bawah threshold
    """
    total_px = math.hypot(float(dx), float(dy))
    if total_px < float(threshold_px):
        return img

    # Sudut shutter: 180° → blur sepanjang 0.5 frame × velocity
    shutter_frac = max(0.0, min(1.0, float(shutter_deg) / 360.0))
    blur_len = total_px * shutter_frac  # panjang jejak blur dalam piksel

    n = max(2, int(samples))
    arr = np.asarray(img.convert("RGBA"), dtype=np.float32)
    H, W = arr.shape[:2]

    # Arah unit vector
    ux = float(dx) / max(total_px, 1e-6)
    uy = float(dy) / max(total_px, 1e-6)

    # Akumulasi sampel (distribusi seragam sepanjang jejak)
    accum = np.zeros_like(arr, dtype=np.float64)
    for i in range(n):
        # offset: dari -blur_len/2 (awal eksposur) sampai +blur_len/2 (akhir)
        t_samp = (i / (n - 1) - 0.5) * blur_len if n > 1 else 0.0
        ox = ux * t_samp
        oy = uy * t_samp

        # Geser gambar menggunakan grid sampling sederhana
        y_src = np.arange(H, dtype=np.float32)[:, None] - oy
        x_src = np.arange(W, dtype=np.float32)[None, :] - ox

        # Clamp ke batas gambar
        y_int = np.clip(np.round(y_src).astype(np.int32), 0, H - 1)
        x_int = np.clip(np.round(x_src).astype(np.int32), 0, W - 1)

        accum += arr[y_int, x_int].astype(np.float64)

    result = np.clip(accum / n, 0.0, 255.0).astype(np.uint8)
    out_mode = img.mode
    out = Image.fromarray(result, mode="RGBA")
    return out.convert(out_mode) if out_mode != "RGBA" else out


# ---------------------------------------------------------------------------
# 2.5D Parallax offset calculator
# ---------------------------------------------------------------------------

def compute_parallax_offset(
    z_depth: float,
    cam_dx_px: float,
    cam_dy_px: float,
    parallax_scale: float = 1.0,
) -> tuple:
    """
    Hitung offset piksel parallax untuk elemen pada kedalaman z_depth.

    Convention:
      z_depth = 0.0  → menempel layar (tidak bergerak)
      z_depth = 1.0  → midground (bergerak bersama kamera = no parallax)
      z_depth > 1.0  → foreground (bergerak lebih banyak dari kamera = parallax positif)
      z_depth < 1.0  → background (bergerak lebih sedikit)

    Returns (offset_x_px, offset_y_px) yang harus DITAMBAHKAN ke posisi render elemen.
    """
    if abs(z_depth) < 1e-6:
        return (0.0, 0.0)
    factor = (float(z_depth) - 1.0) * float(parallax_scale)
    return (cam_dx_px * factor, cam_dy_px * factor)
