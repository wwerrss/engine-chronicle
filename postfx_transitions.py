
# -*- coding: utf-8 -*-
"""
postfx_transitions.py - Fase 4: Transisi Antar-Scene, PostFX & Safe-Zone
========================================================================
Fitur:
  1. Transisi antar-scene (`transition_out`):
       - `crossfade`    : melarutkan scene aktif ke scene berikutnya
       - `dip_to_black` : meredup ke hitam (atau warna kustom) lalu muncul ke scene berikutnya
       - `wipe`         : sapuan tepi lembut (left | right | up | down)
  2. `postfx` & pencahayaan dokumenter:
       - `grain`            : film grain organik ringan berbasis NumPy
       - `paper_texture`    : overlay serat kertas halus (multiply/soft-light)
       - `vignette_flicker` : vinyet dinamis dengan flicker proyektor tipis (1-2%) berbasis Perlin noise 1D per frame
  3. `--preview --safe-zone`:
       - Panduan area aman UI YouTube Shorts / Reels / TikTok (9:16) maupun Broadcast/Title-Safe (16:9).
"""
from __future__ import annotations
import logging

import math
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

import os as _os
from easing import EASINGS, YELLOW, clamp01, col, ease_io, lerp
from assets import get_font
logger = logging.getLogger(__name__)
BILINEAR = getattr(Image, "Resampling", Image).BILINEAR
ASSETS = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "assets")


# ============================================================================
# 1. PERLIN NOISE 1D UNTUK FLICKER PROYEKTOR & VIGNETTE DINAMIS
# ============================================================================
@lru_cache(maxsize=8)
def _perm_table(seed: int = 42) -> np.ndarray:
    rng = np.random.RandomState(seed)
    p = np.arange(256, dtype=np.int32)
    rng.shuffle(p)
    return np.concatenate([p, p])


def perlin1d(x: float, seed: int = 42) -> float:
    """Perlin noise 1D kontinu pada rentang [-1.0, 1.0]."""
    p = _perm_table(seed)
    xi = int(math.floor(x)) & 255
    xf = x - math.floor(x)
    u = xf * xf * xf * (xf * (xf * 6.0 - 15.0) + 10.0)
    g0 = 1.0 if (p[xi] & 1) == 0 else -1.0
    g1 = 1.0 if (p[xi + 1] & 1) == 0 else -1.0
    return lerp(g0 * xf, g1 * (xf - 1.0), u) * 2.0


@lru_cache(maxsize=8)
def _vignette_mask(w: int, h: int, radius: float = 0.78, softness: float = 0.45) -> np.ndarray:
    """Masker radial vinyet [0.0 di tengah .. 1.0 di sudut], di-cache per resolusi."""
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    nx = (xx / max(1.0, w - 1.0)) * 2.0 - 1.0
    ny = (yy / max(1.0, h - 1.0)) * 2.0 - 1.0
    dist = np.sqrt(nx * nx + ny * ny)
    v = np.clip((dist - radius) / max(1e-4, softness), 0.0, 1.0)
    # Kurva smoothstep agar gradasi vinyet alami seperti lensa proyektor
    return v * v * (3.0 - 2.0 * v)


def _paper_overlay_arr(w: int, h: int) -> np.ndarray:
    """Tekstur serat kertas dokumenter (cached, aman walau ASSETS berupa string)."""
    key = (int(w), int(h))
    if not hasattr(_paper_overlay_arr, "_cache"):
        _paper_overlay_arr._cache = {}
    cached = _paper_overlay_arr._cache.get(key)
    if cached is not None:
        return cached

    if hasattr(ASSETS, "paper"):
        p = ASSETS.paper(w, h, edge=0, seed=99)
        arr = np.asarray(p.convert("RGB"), dtype=np.float32) / 255.0
        mod = 0.94 + 0.10 * arr
    else:
        rng = np.random.default_rng(99)
        lw, lh = max(16, w // 8), max(16, h // 8)
        coarse = rng.normal(0.0, 1.0, (lh, lw)).astype(np.float32)
        coarse_img = Image.fromarray(np.clip(coarse * 45.0 + 128.0, 0, 255).astype(np.uint8))
        coarse_up = (np.asarray(coarse_img.resize((w, h), BILINEAR), dtype=np.float32) - 128.0) / 45.0

        mw, mh = max(32, w // 2), max(32, h // 2)
        fine = rng.normal(0.0, 1.0, (mh, mw)).astype(np.float32)
        fine_img = Image.fromarray(np.clip(fine * 45.0 + 128.0, 0, 255).astype(np.uint8))
        fine_up = (np.asarray(fine_img.resize((w, h), BILINEAR), dtype=np.float32) - 128.0) / 45.0

        tex = 0.55 * coarse_up + 0.45 * fine_up
        mod = np.clip(1.0 + tex * 0.022, 0.94, 1.04).astype(np.float32)[..., None]

    _paper_overlay_arr._cache[key] = mod
    return mod



@lru_cache(maxsize=4)
def _grain_bank(w: int, h: int, slices: int = 12, seed: int = 101) -> np.ndarray:
    """Bank tile film grain precomputed (setengah resolusi lalu di-upscale cepat) agar hemat RAM & CPU."""
    rng = np.random.RandomState(seed)
    gh, gw = max(64, h // 2), max(64, w // 2)
    bank = rng.normal(0.0, 1.0, (slices, gh, gw)).astype(np.float32)
    return bank


# ============================================================================
# 2. TRANSISI ANTAR-SCENE (`transition_out`)
# ============================================================================
def get_active_transition(scenes: list[dict], t: float):
    """Cek apakah timestamp `t` berada di jendela `transition_out` suatu scene.
    Return (idx_curr, idx_next, progress_0_to_1, tr_cfg) atau None."""
    for i in range(len(scenes) - 1):
        sc = scenes[i]
        tr = sc.get("transition_out")
        if not tr:
            continue
        if isinstance(tr, str):
            tr = {"type": tr}
        if not isinstance(tr, dict) or not tr.get("type"):
            continue
        s_end = float(sc.get("end", 0.0))
        dur = max(0.05, float(tr.get("dur", 0.45)))
        t_start = s_end - dur
        if t_start <= t < s_end:
            u = clamp01((t - t_start) / dur)
            ef_name = str(tr.get("easing", "easeInOutCubic")).lower()
            ef = EASINGS.get(ef_name, ease_io)
            return i, i + 1, float(ef(u)), tr
    return None


def blend_transition(img_a: Image.Image, img_b: Image.Image, p: float, tr: dict) -> Image.Image:
    """Padukan frame scene A (`img_a`) menuju scene B (`img_b`) pada progres `p` (0..1)."""
    ttype = str(tr.get("type", "crossfade")).strip().lower()
    p = clamp01(p)

    if ttype in ("dip_to_black", "diptoblack", "fade_black"):
        dip_col = col(tr.get("color"), (0, 0, 0))
        black = Image.new("RGB", img_a.size, dip_col)
        if p < 0.5:
            return Image.blend(img_a, black, p * 2.0)
        return Image.blend(black, img_b, (p - 0.5) * 2.0)

    if ttype == "wipe":
        w, h = img_a.size
        direction = str(tr.get("dir", tr.get("direction", "left"))).strip().lower()
        feather = max(4.0, float(tr.get("feather", 48.0)))
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)

        if direction == "right":
            edge = lerp(-feather, w + feather, p)
            alpha = np.clip((edge - xx) / feather, 0.0, 1.0)
        elif direction == "up":
            edge = lerp(h + feather, -feather, p)
            alpha = np.clip((yy - edge) / feather, 0.0, 1.0)
        elif direction == "down":
            edge = lerp(-feather, h + feather, p)
            alpha = np.clip((edge - yy) / feather, 0.0, 1.0)
        else:  # "left" (sapuan dari kanan ke kiri, klasik dokumenter)
            edge = lerp(w + feather, -feather, p)
            alpha = np.clip((yy * 0.0 + xx - edge) / feather, 0.0, 1.0)

        a_arr = np.asarray(img_a, dtype=np.float32)
        b_arr = np.asarray(img_b, dtype=np.float32)
        out = a_arr * (1.0 - alpha[..., None]) + b_arr * alpha[..., None]
        return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))


    if ttype in ("zoom_through", "zoom"):
        from core.gpu_compositor import gpu_ken_burns
        w, h = img_a.size
        # Ease-in-out zoom push on A + zoom settle on B
        p_e = p * p * (3.0 - 2.0 * p)
        za = 1.0 + 0.55 * (p_e ** 1.4)
        zb = 1.28 - 0.28 * (1.0 - (1.0 - p_e) ** 2)
        fa = gpu_ken_burns(img_a, 0.5, 0.5, za, w, h)
        fb = gpu_ken_burns(img_b, 0.5, 0.5, zb, w, h)
        return Image.blend(fa, fb, p_e)

    if ttype in ("whip_pan", "whip", "slide_push", "push"):
        w, h = img_a.size
        direction = str(tr.get("dir", tr.get("direction", "left"))).strip().lower()
        p_e = p * p * (3.0 - 2.0 * p)
        a_arr = np.asarray(img_a, dtype=np.float32)
        b_arr = np.asarray(img_b, dtype=np.float32)
        out = np.zeros_like(a_arr)
        if direction in ("right",):
            shift = int(round(w * p_e))
            if shift < w: out[:, shift:] = a_arr[:, :w - shift]
            if shift > 0: out[:, :shift] = b_arr[:, w - shift:]
        elif direction in ("up",):
            shift = int(round(h * p_e))
            if shift < h: out[:h - shift, :] = a_arr[shift:, :]
            if shift > 0: out[h - shift:, :] = b_arr[:shift, :]
        else:  # left
            shift = int(round(w * p_e))
            if shift < w: out[:, :w - shift] = a_arr[:, shift:]
            if shift > 0: out[:, w - shift:] = b_arr[:, :shift]
        # Directional motion blur peak at mid-transition for whip_pan
        if ttype in ("whip_pan", "whip"):
            blur_str = math.sin(math.pi * p_e)
            if blur_str > 0.15:
                k_sz = max(3, int(round(18 * blur_str)))
                acc = out.copy()
                taps = [-k_sz, -k_sz // 2, k_sz // 2, k_sz]
                for off in taps:
                    acc += np.roll(out, off, axis=1 if direction in ("left", "right") else 0)
                out = acc / (1.0 + len(taps))
        return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))

    if ttype in ("ink_wipe", "dossier_wipe"):
        w, h = img_a.size
        p_e = p * p * (3.0 - 2.0 * p)
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        # Organic diagonal wipe with gentle wave
        wave = np.sin(yy * 0.018) * 28.0 + np.cos(yy * 0.043) * 14.0
        edge = lerp(-120.0, w + h * 0.35 + 120.0, p_e)
        alpha = np.clip((edge - (xx + yy * 0.35 + wave)) / 52.0, 0.0, 1.0)[..., None]
        out = np.asarray(img_a, dtype=np.float32) * (1.0 - alpha) + np.asarray(img_b, dtype=np.float32) * alpha
        return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))

    # Default: crossfade
    return Image.blend(img_a, img_b, p)


# ============================================================================
# 3. POSTFX & PENCAHAYAAN (GRAIN, PAPER TEXTURE, PERLIN VIGNETTE FLICKER)
# ============================================================================
def apply_postfx(frame: Image.Image, postfx_cfg: dict | None, t: float, frame_idx: int) -> Image.Image:
    """Terapkan post-processing dokumenter pada frame akhir."""
    if not postfx_cfg or not isinstance(postfx_cfg, dict):
        return frame

    grain_amt = float(postfx_cfg.get("grain", 0.0))
    use_paper = bool(postfx_cfg.get("paper_texture", False))
    vig_flicker = float(postfx_cfg.get("vignette_flicker", 0.0))
    vig_base = float(postfx_cfg.get("vignette", 0.28 if vig_flicker > 0 else 0.0))
    hal_cfg = postfx_cfg.get("halation")

    if grain_amt <= 0 and not use_paper and vig_base <= 0 and vig_flicker <= 0 and not hal_cfg:
        return frame

    w, h = frame.size
    arr = np.asarray(frame, dtype=np.float32)

    # 1. Tekstur kertas ringan (serat taktil menyatu dengan gambar)
    if use_paper:
        paper_mod = _paper_overlay_arr(w, h)
        arr *= paper_mod

    # 2. Film grain organik
    if grain_amt > 0:
        bank = _grain_bank(w, h)
        g_small = bank[frame_idx % bank.shape[0]]
        g_img = Image.fromarray(np.clip(g_small * 48.0 + 128.0, 0, 255).astype(np.uint8)).resize((w, h), BILINEAR)
        g_norm = (np.asarray(g_img, dtype=np.float32) - 128.0) / 48.0
        # Grain lebih terasa di midtone, lebih halus di highlight ekstrem
        arr += (g_norm * (grain_amt * 255.0))[..., None]

    # 3. Vinyet dinamis + flicker proyektor tipis berbasis Perlin noise per frame
    if vig_base > 0 or vig_flicker > 0:
        vmask = _vignette_mask(w, h)
        # Frekuensi ~7.5 Hz menghasilkan kedipan proyektor film analog yang organik
        n_val = perlin1d(t * 7.5 + frame_idx * 0.07)
        # Variasi opasitas tipis (sekitar +/- 1-2% sesuai vignette_flicker)
        vig_strength = max(0.0, vig_base + n_val * vig_flicker)
        # Sedikit fluktuasi eksposur global proyektor (+/- 0.6%)
        proj_flicker = 1.0 + n_val * (vig_flicker * 0.35)
        arr *= proj_flicker * (1.0 - vmask[..., None] * vig_strength)

    out_img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    if hal_cfg:
        try:
            from compositing.postfx_engine import apply_film_halation
            if isinstance(hal_cfg, dict):
                out_img = apply_film_halation(
                    out_img,
                    threshold=float(hal_cfg.get("threshold", 0.82)),
                    intensity=float(hal_cfg.get("intensity", 0.35)),
                    radius=float(hal_cfg.get("radius", 14.0)),
                )
            else:
                out_img = apply_film_halation(out_img, intensity=float(hal_cfg))
        except Exception as _exc:
            logger.warning("[apply_postfx] gagal memuat modul opsional (compositing.postfx_engine): %s", _exc)
            pass
    return out_img


# ============================================================================
# 4. SAFE-ZONE OVERLAY (--preview --safe-zone)
# ============================================================================
def draw_safe_zone_overlay(frame: Image.Image, portrait: bool) -> Image.Image:
    """Gambar batas area aman UI (YouTube Shorts / Reels / TikTok pada 9:16, Title-Safe pada 16:9)."""
    w, h = frame.size
    k = min(w, h) / 1080.0
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    font = get_font("mono_bold", max(14, int(18 * k)))

    if portrait:
        # Zona UI Vertikal (YouTube Shorts / Instagram Reels / TikTok)
        top_ui = int(h * 0.13)      # Status bar, kamera, tab Following/For You
        bot_ui = int(h * 0.24)      # Judul video, nama channel, audio ticker
        right_ui = int(w * 0.17)    # Tombol Like, Comment, Share, Remix
        left_pad = int(w * 0.05)

        danger = (230, 57, 70, 52)
        border = (230, 57, 70, 210)
        safe_col = (45, 212, 191, 220)

        # Area tertutup UI platform
        d.rectangle([0, 0, w, top_ui], fill=danger)
        d.rectangle([0, h - bot_ui, w, h], fill=danger)
        d.rectangle([w - right_ui, top_ui, w, h - bot_ui], fill=danger)

        # Kotak area aman konten utama
        sx0, sy0, sx1, sy1 = left_pad, top_ui, w - right_ui, h - bot_ui
        d.rectangle([sx0, sy0, sx1, sy1], outline=safe_col, width=max(2, int(3 * k)))
        d.line([0, top_ui, w, top_ui], fill=border, width=max(1, int(2 * k)))
        d.line([0, h - bot_ui, w, h - bot_ui], fill=border, width=max(1, int(2 * k)))

        d.text((sx0 + int(12 * k), sy0 + int(10 * k)),
               "SAFE ZONE (SHORTS / REELS UI CLEAR)", fill=safe_col, font=font)
        d.text((w - right_ui + int(8 * k), h * 0.5),
               "UI\nBTN", fill=(255, 180, 185, 230), font=font)
        d.text((left_pad, h - bot_ui + int(12 * k)),
               "CAPTION / CHANNEL / AUDIO BAR AREA", fill=(255, 180, 185, 230), font=font)
    else:
        # 16:9 Broadcast Action-Safe (93%) & Title-Safe (90%)
        ax, ay = int(w * 0.035), int(h * 0.035)
        tx, ty = int(w * 0.05), int(h * 0.05)
        d.rectangle([ax, ay, w - ax, h - ay], outline=(255, 214, 10, 160), width=max(1, int(2 * k)))
        d.rectangle([tx, ty, w - tx, h - ty], outline=(45, 212, 191, 210), width=max(2, int(3 * k)))
        d.text((tx + int(12 * k), ty + int(10 * k)),
               "TITLE SAFE (90%) / ACTION SAFE (93%)", fill=(45, 212, 191, 230), font=font)

    # Garis bantu sepertiga (Rule of Thirds) tipis
    grid_col = (255, 255, 255, 45)
    for frac in (1.0 / 3.0, 2.0 / 3.0):
        d.line([int(w * frac), 0, int(w * frac), h], fill=grid_col, width=1)
        d.line([0, int(h * frac), w, int(h * frac)], fill=grid_col, width=1)

    return Image.alpha_composite(frame.convert("RGBA"), overlay).convert("RGB")
