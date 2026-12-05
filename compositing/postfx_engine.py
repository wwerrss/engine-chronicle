from __future__ import annotations
import logging

import hashlib
import os
from typing import Any, Dict, Optional, Tuple

import numpy as np
from PIL import Image, ImageFilter

from compositing.color_engine import apply_color_grade, linear_to_srgb, srgb_to_linear
logger = logging.getLogger(__name__)

_TEXTURES_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "textures")
_TEXTURE_CACHE: Dict[Tuple[str, int, int], np.ndarray] = {}


def _load_texture_overlay(name: str, w: int, h: int) -> Optional[np.ndarray]:
    """Muat tekstur overlay dari assets/textures/ dengan cache berbatas per resolusi."""
    key = (name, int(w), int(h))
    if key in _TEXTURE_CACHE:
        return _TEXTURE_CACHE[key]
    fpath = os.path.join(_TEXTURES_DIR, name)
    if not os.path.isfile(fpath):
        return None
    try:
        im = Image.open(fpath)
        if im.size != (w, h):
            im = im.resize((w, h), Image.Resampling.BILINEAR)
        arr = np.asarray(im, dtype=np.float32) / 255.0
        if len(_TEXTURE_CACHE) >= 16:
            _TEXTURE_CACHE.pop(next(iter(_TEXTURE_CACHE)))
        _TEXTURE_CACHE[key] = arr
        return arr
    except Exception as _exc:
        logger.warning("[_load_texture_overlay] gagal mengakses berkas/direktori: %s", _exc)
        return None


def apply_optical_bloom(
    image: Image.Image,
    threshold: float = 0.76,
    intensity: float = 0.45,
    radius: float = 18.0,
) -> Image.Image:
    inten = max(0.0, float(intensity))
    if inten <= 1e-4:
        return image

    w, h = image.size
    rgb = np.asarray(image.convert("RGB"), dtype=np.float32) / 255.0
    lin = srgb_to_linear(rgb)

    lum = 0.2126 * lin[..., 0] + 0.7152 * lin[..., 1] + 0.0722 * lin[..., 2]
    excess = np.maximum(0.0, lum - float(threshold)) / max(1e-4, 1.0 - float(threshold))
    bright_lin = lin * (excess[..., None] ** 1.4)

    dw, dh = max(32, w // 4), max(32, h // 4)
    bright_u8 = np.clip(linear_to_srgb(bright_lin) * 255.0, 0.0, 255.0).astype(np.uint8)
    glow_small = Image.fromarray(bright_u8, mode="RGB").resize((dw, dh), Image.Resampling.BILINEAR)
    glow_blurred = glow_small.filter(ImageFilter.GaussianBlur(radius=max(1.0, float(radius) * 0.25)))
    glow_full = glow_blurred.resize((w, h), Image.Resampling.BILINEAR)

    glow_lin = srgb_to_linear(np.asarray(glow_full, dtype=np.float32) / 255.0)
    combined = linear_to_srgb(lin + glow_lin * inten)
    return Image.fromarray(np.clip(combined * 255.0, 0.0, 255.0).astype(np.uint8), mode="RGB")


def apply_film_halation(
    image: Image.Image,
    threshold: float = 0.82,
    intensity: float = 0.35,
    radius: float = 14.0,
) -> Image.Image:
    inten = max(0.0, float(intensity))
    if inten <= 1e-4:
        return image

    w, h = image.size
    rgb = np.asarray(image.convert("RGB"), dtype=np.float32) / 255.0
    lum = 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]
    hi_mask = np.clip((lum - float(threshold)) / max(1e-4, 1.0 - float(threshold)), 0.0, 1.0)

    dw, dh = max(32, w // 3), max(32, h // 3)
    mask_img = Image.fromarray((hi_mask * 255.0).astype(np.uint8), mode="L").resize((dw, dh), Image.Resampling.BILINEAR)
    blur_wide = np.asarray(mask_img.filter(ImageFilter.GaussianBlur(radius=max(1.0, radius * 0.35))).resize((w, h)), dtype=np.float32) / 255.0
    blur_tight = np.asarray(mask_img.filter(ImageFilter.GaussianBlur(radius=max(0.8, radius * 0.16))).resize((w, h)), dtype=np.float32) / 255.0

    hal = np.zeros_like(rgb)
    hal[..., 0] = blur_wide * 1.00 * inten
    hal[..., 1] = blur_tight * 0.32 * inten
    hal[..., 2] = blur_tight * 0.04 * inten

    out = 1.0 - (1.0 - rgb) * (1.0 - np.clip(hal, 0.0, 1.0))
    return Image.fromarray(np.clip(out * 255.0, 0.0, 255.0).astype(np.uint8), mode="RGB")


def apply_depth_of_field(
    image: Image.Image,
    focus_xy: Tuple[float, float] = (0.5, 0.5),
    focus_radius: float = 0.28,
    blur_radius: float = 10.0,
    tilt_shift: bool = False,
) -> Image.Image:
    b_rad = max(0.0, float(blur_radius))
    if b_rad <= 0.2:
        return image

    w, h = image.size
    fx, fy = float(focus_xy[0]), float(focus_xy[1])
    y_grid, x_grid = np.mgrid[0:h, 0:w].astype(np.float32)
    nx = x_grid / max(1.0, float(w))
    ny = y_grid / max(1.0, float(h))

    if tilt_shift:
        dist = np.abs(ny - fy)
    else:
        aspect = w / max(1.0, float(h))
        dist = np.hypot((nx - fx) * aspect, ny - fy)

    f_rad = max(0.02, float(focus_radius))
    blur_alpha = np.clip((dist - f_rad) / max(0.08, f_rad * 1.2), 0.0, 1.0)
    blur_alpha = (blur_alpha * blur_alpha * (3.0 - 2.0 * blur_alpha))[..., None]

    blurred_img = image.filter(ImageFilter.GaussianBlur(radius=b_rad))
    sharp_arr = np.asarray(image.convert("RGB"), dtype=np.float32)
    blur_arr = np.asarray(blurred_img.convert("RGB"), dtype=np.float32)

    out = sharp_arr * (1.0 - blur_alpha) + blur_arr * blur_alpha
    return Image.fromarray(np.clip(out, 0.0, 255.0).astype(np.uint8), mode="RGB")


def apply_film_grain_and_ca(
    image: Image.Image,
    grain_amount: float = 0.0,
    ca_px: float = 0.0,
    frame_seed: int = 0,
) -> Image.Image:
    g_amt = max(0.0, float(grain_amount))
    ca = max(0.0, float(ca_px))
    if g_amt <= 1e-4 and ca <= 1e-4:
        return image

    arr = np.asarray(image.convert("RGB"), dtype=np.float32) / 255.0
    h, w = arr.shape[:2]

    if ca > 0.05:
        shift = max(1, int(round(ca)))
        r_ch = np.roll(arr[..., 0], shift, axis=1)
        b_ch = np.roll(arr[..., 2], -shift, axis=1)
        x_norm = np.abs(np.linspace(-1.0, 1.0, w, dtype=np.float32))[None, :]
        edge_w = np.clip((x_norm - 0.35) / 0.65, 0.0, 1.0) ** 2
        arr[..., 0] = arr[..., 0] * (1.0 - edge_w) + r_ch * edge_w
        arr[..., 2] = arr[..., 2] * (1.0 - edge_w) + b_ch * edge_w

    if g_amt > 1e-4:
        digest = hashlib.sha256(f"gp_grain_{int(frame_seed)}".encode("utf-8")).digest()
        seed_u32 = int.from_bytes(digest[:4], "little")
        cached_grain = _load_texture_overlay("film_grain.png", w, h)
        if cached_grain is not None:
            # Geser pola grain secara deterministik per frame agar hidup namun jauh lebih cepat
            sx = int((seed_u32 % max(1, w)))
            sy = int(((seed_u32 >> 16) % max(1, h)))
            g2d = np.roll(np.roll(cached_grain, sy, axis=0), sx, axis=1)
            if g2d.ndim == 3:
                g2d = g2d[..., 0]
            noise = ((g2d - 0.5) * (g_amt * 0.36))[..., None].astype(np.float32)
        else:
            rng = np.random.default_rng(seed_u32)
            noise = rng.normal(0.0, g_amt * 0.06, size=(h, w, 1)).astype(np.float32)
        lum = (0.299 * arr[..., 0] + 0.587 * arr[..., 1] + 0.114 * arr[..., 2])[..., None]
        mid_weight = 4.0 * lum * (1.0 - lum)
        arr = np.clip(arr + noise * (0.35 + 0.65 * mid_weight), 0.0, 1.0)

    return Image.fromarray(np.clip(arr * 255.0, 0.0, 255.0).astype(np.uint8), mode="RGB")


def run_cinematic_postfx(
    image: Image.Image,
    meta: Optional[Dict[str, Any]] = None,
    t: float = 0.0,
    fps: int = 30,
    base_dir: str = ".",
) -> Image.Image:
    if not meta:
        return image

    out = image
    postfx_sub = meta.get("postfx") if isinstance(meta.get("postfx"), dict) else {}
    transitions_done = bool(meta.get("_postfx_transitions_applied", False))

    dof_cfg = meta.get("dof")
    if isinstance(dof_cfg, dict) and dof_cfg.get("enabled", True):
        out = apply_depth_of_field(
            out,
            focus_xy=tuple(dof_cfg.get("focus", (0.5, 0.5))),
            focus_radius=float(dof_cfg.get("radius", 0.28)),
            blur_radius=float(dof_cfg.get("blur", 10.0)),
            tilt_shift=bool(dof_cfg.get("tilt_shift", False)),
        )

    bloom_val = meta.get("bloom")
    if bloom_val:
        if isinstance(bloom_val, dict):
            out = apply_optical_bloom(
                out,
                threshold=float(bloom_val.get("threshold", 0.76)),
                intensity=float(bloom_val.get("intensity", 0.45)),
                radius=float(bloom_val.get("radius", 18.0)),
            )
        else:
            out = apply_optical_bloom(out, intensity=float(bloom_val))

    hal_val = meta.get("halation") or (None if transitions_done else postfx_sub.get("halation"))
    if hal_val:
        if isinstance(hal_val, dict):
            out = apply_film_halation(
                out,
                threshold=float(hal_val.get("threshold", 0.82)),
                intensity=float(hal_val.get("intensity", 0.35)),
                radius=float(hal_val.get("radius", 14.0)),
            )
        else:
            out = apply_film_halation(out, intensity=float(hal_val))

    grade_cfg = meta.get("grade") or meta.get("lut_style")
    if grade_cfg or meta.get("lut"):
        if isinstance(grade_cfg, dict):
            preset_name = str(grade_cfg.get("preset", "neutral"))
            overrides = dict(grade_cfg)
        elif isinstance(grade_cfg, str):
            preset_name = grade_cfg
            overrides = {}
        else:
            preset_name = "neutral"
            overrides = {}
        if meta.get("lut"):
            overrides.setdefault("lut", meta["lut"])
        out = apply_color_grade(out, preset=preset_name, overrides=overrides, base_dir=base_dir)

    grain_top = meta.get("film_grain")
    if grain_top is None:
        grain_top = meta.get("v5_grain")
    if grain_top is not None:
        grain_amt = float(grain_top)
    elif not transitions_done and postfx_sub.get("grain") is not None:
        grain_amt = float(postfx_sub.get("grain", 0.0))
    else:
        grain_amt = 0.0

    ca_px = float(meta.get("chromatic_aberration", 0.0))
    if grain_amt > 0.0 or ca_px > 0.0:
        frame_idx = int(round(float(t) * max(1, int(fps))))
        out = apply_film_grain_and_ca(out, grain_amount=grain_amt, ca_px=ca_px, frame_seed=frame_idx)

    # Overlay tekstur tambahan dari assets/textures/ jika diaktifkan di meta / postfx
    paper_amt = float(meta.get("paper_texture") or (0.0 if transitions_done else postfx_sub.get("paper_texture") or 0.0))
    if paper_amt > 1e-4:
        w_out, h_out = out.size
        p_tex = _load_texture_overlay("paper_crumpled.png", w_out, h_out)
        if p_tex is not None:
            rgb_arr = np.asarray(out.convert("RGB"), dtype=np.float32) / 255.0
            blend = np.clip(rgb_arr * (1.0 - paper_amt + paper_amt * p_tex), 0.0, 1.0)
            out = Image.fromarray((blend * 255.0).astype(np.uint8), mode="RGB")

    vig_amt = float(meta.get("vignette_overlay", 0.0))
    if vig_amt > 1e-4:
        w_out, h_out = out.size
        v_tex = _load_texture_overlay("vignette.png", w_out, h_out)
        if v_tex is not None and v_tex.ndim == 3 and v_tex.shape[2] >= 4:
            alpha = np.clip(v_tex[..., 3:4] * vig_amt, 0.0, 1.0)
            rgb_arr = np.asarray(out.convert("RGB"), dtype=np.float32) / 255.0
            out = Image.fromarray(np.clip(rgb_arr * (1.0 - alpha) * 255.0, 0.0, 255.0).astype(np.uint8), mode="RGB")

    # P2C — Tracked Power Window Vignette
    tv_cfg = meta.get("tracked_vignette")
    if isinstance(tv_cfg, dict) and tv_cfg.get("enabled", True):
        focus = tv_cfg.get("focus", (0.5, 0.5))
        if isinstance(focus, (list, tuple)) and len(focus) >= 2:
            fxy = (float(focus[0]), float(focus[1]))
        else:
            fxy = (0.5, 0.5)
        out = apply_tracked_vignette(
            out,
            focus_xy=fxy,
            intensity=float(tv_cfg.get("intensity", 0.5)),
            radius=float(tv_cfg.get("radius", 0.42)),
            shape=str(tv_cfg.get("shape", "oval")),
        )

    return out


def apply_tracked_vignette(
    image: Image.Image,
    focus_xy: Tuple[float, float] = (0.5, 0.5),
    intensity: float = 0.5,
    radius: float = 0.42,
    shape: str = "oval",
) -> Image.Image:
    """
    P2C — Tracked Power Window Vignette:
    Vignette dinamis yang titik terangnya mengikuti koordinat focus_xy (0..1).
    """
    inten = max(0.0, min(1.0, float(intensity)))
    if inten <= 1e-4:
        return image

    w, h = image.size
    fx = float(focus_xy[0])
    fy = float(focus_xy[1])
    y_grid, x_grid = np.mgrid[0:h, 0:w].astype(np.float32)
    nx = x_grid / max(1.0, float(w))
    ny = y_grid / max(1.0, float(h))

    if str(shape).lower() == "circle":
        aspect = w / max(1.0, float(h))
        dist = np.hypot((nx - fx) * aspect, ny - fy)
    else:
        dist = np.hypot(nx - fx, ny - fy)

    r_safe = max(0.05, float(radius))
    falloff = np.clip((dist - r_safe) / max(0.15, 1.0 - r_safe), 0.0, 1.0)
    falloff = (falloff * falloff * (3.0 - 2.0 * falloff))[..., None]
    darken = 1.0 - falloff * inten

    orig_mode = image.mode
    rgb_arr = np.asarray(image.convert("RGB"), dtype=np.float32) / 255.0
    out_arr = np.clip(rgb_arr * darken, 0.0, 1.0)
    out_img = Image.fromarray((out_arr * 255.0).astype(np.uint8), mode="RGB")
    return out_img.convert(orig_mode) if orig_mode != "RGB" else out_img
