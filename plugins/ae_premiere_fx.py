# -*- coding: utf-8 -*-
"""
plugins/ae_premiere_fx.py - Efek Profesional ala After Effects & Adobe Premiere Pro
====================================================================================
Elemen terdaftar:
  - cameraShake    : AE Wiggle / Handheld / Earthquake / Impact Punch tanpa tepi hitam.
  - lumetriGrade   : Premiere Pro Lumetri Color Adjustment Layer (Teal-Orange, Noir, Bleach Bypass, dll).
  - lightLeak      : 35mm Film Burn & Anamorphic Light Leak (transisi/overlay hangat).
  - chromaticSplit : Optical RGB Chromatic Aberration (pemisahan kanal merah-biru).
  - archiveGlitch  : AE VHS / Broadcast Intercept Glitch + SMPTE Timecode HUD.
"""
from __future__ import annotations
import logging

import math
from typing import Any, Dict

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

from render import (
    Sprite,
    blit,
    clamp01,
    env,
    get_font,
    get_t,
    get_until,
    register_element,
)
logger = logging.getLogger(__name__)


def _apply_canvas_array(canvas: Image.Image, arr: np.ndarray) -> None:
    """Tulis kembali array RGB/RGBA ke ctx.canvas secara in-place."""
    out = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), mode=canvas.mode)
    canvas.paste(out, (0, 0))


# ==============================================================================
# 1. CAMERA SHAKE (AE Wiggle / Handheld / Earthquake / Impact)
# ==============================================================================
@register_element(
    "cameraShake",
    z_index=93,
    doc="Efek guncangan kamera ala After Effects Wiggle (handheld | earthquake | impact).",
    schema={
        "mode": "handheld | earthquake | impact (default handheld)",
        "intensity": "kekuatan piksel (default 8.0)",
        "frequency": "frekuensi osilasi Hz (default 2.4)",
    },
)
def draw_camera_shake(R, ctx, it):
    t = ctx.t
    t0 = get_t(it, ctx.scene.get("start", 0.0))
    until = get_until(it, ctx.send)
    if t < t0 or t >= until:
        return

    mode = str(it.get("mode", "handheld")).lower().strip()
    inten = float(it.get("intensity", 8.0))
    freq = float(it.get("frequency", 2.4 if mode == "handheld" else 14.0))

    if mode == "impact":
        dt = max(0.0, t - t0)
        decay = math.exp(-dt * 6.5)
        amp = inten * 2.2 * decay
    elif mode == "earthquake":
        amp = inten * (0.85 + 0.35 * math.sin(t * 7.3))
    else:
        amp = inten

    if amp <= 0.15:
        return

    w_t = t * freq * 2.0 * math.pi
    dx = amp * (0.65 * math.sin(w_t) + 0.35 * math.cos(w_t * 1.73 + 0.9))
    dy = amp * (0.65 * math.cos(w_t * 1.17 + 0.4) + 0.35 * math.sin(w_t * 2.11))

    # Zoom sedikit (overscan ~3%) agar tidak ada tepi hitam saat digeser
    zoom = 1.0 + min(0.08, (amp * 2.4) / max(100.0, float(min(R.W, R.H))))
    nw, nh = int(round(R.W * zoom)), int(round(R.H * zoom))
    scaled = ctx.canvas.resize((nw, nh), Image.Resampling.BILINEAR)
    cx = (nw - R.W) * 0.5 + dx
    cy = (nh - R.H) * 0.5 + dy
    cx = max(0, min(nw - R.W, int(round(cx))))
    cy = max(0, min(nh - R.H, int(round(cy))))
    cropped = scaled.crop((cx, cy, cx + R.W, cy + R.H))
    ctx.canvas.paste(cropped, (0, 0))


# ==============================================================================
# 2. LUMETRI GRADE (Adobe Premiere Pro Color Adjustment Layer)
# ==============================================================================
@register_element(
    "lumetriGrade",
    z_index=91,
    doc="Adjustment Layer Lumetri Color ala Premiere Pro (teal_orange | noir_archive | golden_parchment | bleach_bypass | cold_thriller).",
    schema={
        "preset": "teal_orange | noir_archive | golden_parchment | bleach_bypass | cold_thriller",
        "strength": "kekuatan grading 0..1 (default 0.85)",
        "contrast": "pengali kontras (default 1.08)",
        "saturation": "pengali saturasi (default 1.0)",
    },
)
def draw_lumetri_grade(R, ctx, it):
    t = ctx.t
    t0 = get_t(it, ctx.scene.get("start", 0.0))
    until = get_until(it, ctx.send)
    if t < t0 or t >= until:
        return

    strength = clamp01(float(it.get("strength", 0.85))) * env(t, t0, until, 0.2, 0.2)
    if strength <= 0.01:
        return

    preset = str(it.get("preset", "teal_orange")).lower().strip()
    arr = np.asarray(ctx.canvas, dtype=np.float32)
    rgb = arr[..., :3] / 255.0
    lum = (0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2])[..., None]

    graded = rgb.copy()
    if preset == "teal_orange":
        # Shadows -> teal, Highlights -> warm amber
        l2 = lum[..., 0]
        sh = np.clip(1.0 - l2 * 1.4, 0.0, 1.0)
        hi = np.clip((l2 - 0.35) * 1.5, 0.0, 1.0)
        graded[..., 0] += hi * 0.11 - sh * 0.07
        graded[..., 1] += hi * 0.03 + sh * 0.04
        graded[..., 2] += sh * 0.12 - hi * 0.08
    elif preset == "noir_archive":
        # High-contrast B&W sepia tipis
        graded = lum * np.array([1.04, 0.99, 0.90], dtype=np.float32)
        graded = (graded - 0.5) * 1.24 + 0.5
    elif preset == "golden_parchment":
        graded[..., 0] = graded[..., 0] * 1.08 + 0.03
        graded[..., 1] = graded[..., 1] * 1.03 + 0.01
        graded[..., 2] = graded[..., 2] * 0.86
    elif preset == "bleach_bypass":
        desat = rgb * 0.45 + lum * 0.55
        graded = (desat - 0.5) * 1.28 + 0.5
    elif preset == "cold_thriller":
        graded[..., 0] *= 0.90
        graded[..., 1] *= 0.98
        graded[..., 2] = graded[..., 2] * 1.12 + 0.02

    contrast = float(it.get("contrast", 1.06))
    sat = float(it.get("saturation", 1.0))
    if abs(contrast - 1.0) > 1e-3:
        graded = (graded - 0.5) * contrast + 0.5
    if abs(sat - 1.0) > 1e-3:
        g_lum = (0.2126 * graded[..., 0] + 0.7152 * graded[..., 1] + 0.0722 * graded[..., 2])[..., None]
        graded = g_lum + (graded - g_lum) * sat

    final_rgb = np.clip(rgb * (1.0 - strength) + np.clip(graded, 0.0, 1.0) * strength, 0.0, 1.0) * 255.0
    if arr.shape[-1] == 4:
        arr[..., :3] = final_rgb
        _apply_canvas_array(ctx.canvas, arr)
    else:
        _apply_canvas_array(ctx.canvas, final_rgb)

    # Opsional P2B: Kodak 2383 / Lift-Gamma-Gain filmic grading
    kodak_str = float(it.get("kodak_2383", 0.0))
    if kodak_str > 1e-4 or any(k in it for k in ("lift", "gamma", "gain")):
        try:
            from compositing.color_engine import apply_filmic_grade
            graded_img = apply_filmic_grade(
                ctx.canvas,
                lift=tuple(it.get("lift", (0.0, 0.0, 0.0))),
                gamma=tuple(it.get("gamma", (1.0, 1.0, 1.0))),
                gain=tuple(it.get("gain", (1.0, 1.0, 1.0))),
                kodak_2383=kodak_str,
            )
            ctx.canvas.paste(graded_img, (0, 0))
        except Exception as _exc:
            logger.warning("[draw_lumetri_grade] gagal memuat modul opsional (compositing.color_engine): %s", _exc)
            pass


# ==============================================================================
# 3. LIGHT LEAK / 35MM FILM BURN (Premiere Pro Transition & Overlay)
# ==============================================================================
@register_element(
    "lightLeak",
    z_index=94,
    sfx="whoosh",
    doc="Efek 35mm Film Burn & Anamorphic Light Leak ala Premiere Pro / After Effects.",
    schema={
        "style": "amber_burn | crimson_flare | cyan_anamorphic (default amber_burn)",
        "intensity": "intensitas cahaya 0..1 (default 0.65)",
    },
)
def draw_light_leak(R, ctx, it):
    t = ctx.t
    t0 = get_t(it, ctx.scene.get("start", 0.0))
    until = get_until(it, ctx.send)
    if t < t0 or t >= until:
        return

    dur = max(0.2, until - t0)
    u = clamp01((t - t0) / dur)
    bell = math.sin(math.pi * u) ** 0.8
    inten = clamp01(float(it.get("intensity", 0.65))) * bell
    if inten <= 0.01:
        return

    style = str(it.get("style", "amber_burn")).lower().strip()
    rw, rh = max(160, R.W // 4), max(90, R.H // 4)
    yy, xx = np.mgrid[0:rh, 0:rw].astype(np.float32)
    nx = xx / max(1.0, rw)
    ny = yy / max(1.0, rh)

    cx = 0.15 + 0.75 * u
    cy = 0.5 + 0.25 * math.sin(u * 4.2)

    leak = np.zeros((rh, rw, 3), dtype=np.float32)
    if style == "cyan_anamorphic":
        streak = np.exp(-((ny - 0.5) ** 2) / 0.004) * np.exp(-((nx - cx) ** 2) / 0.18)
        leak[..., 0] = streak * 0.25
        leak[..., 1] = streak * 0.80
        leak[..., 2] = streak * 1.00
    elif style == "crimson_flare":
        glow = np.exp(-(((nx - cx) ** 2) / 0.16 + ((ny - cy) ** 2) / 0.22))
        leak[..., 0] = glow * 1.00
        leak[..., 1] = glow * 0.24
        leak[..., 2] = glow * 0.18
    else:  # amber_burn
        g1 = np.exp(-(((nx - cx) ** 2) / 0.18 + ((ny - 0.25) ** 2) / 0.26))
        g2 = np.exp(-(((nx - (1.0 - cx * 0.6)) ** 2) / 0.12 + ((ny - 0.78) ** 2) / 0.20))
        leak[..., 0] = np.clip(g1 * 1.0 + g2 * 0.95, 0, 1)
        leak[..., 1] = np.clip(g1 * 0.52 + g2 * 0.28, 0, 1)
        leak[..., 2] = np.clip(g1 * 0.10, 0, 1)

    leak_u8 = np.clip(leak * inten * 255.0, 0, 255).astype(np.uint8)
    leak_img = Image.fromarray(leak_u8, "RGB").resize((R.W, R.H), Image.Resampling.BILINEAR)
    if ctx.canvas.mode == "RGBA":
        base_rgb = ctx.canvas.convert("RGB")
        blended = ImageChops.screen(base_rgb, leak_img).convert("RGBA")
        blended.putalpha(ctx.canvas.split()[-1])
        ctx.canvas.paste(blended, (0, 0))
    else:
        ctx.canvas.paste(ImageChops.screen(ctx.canvas, leak_img), (0, 0))


# ==============================================================================
# 4. CHROMATIC SPLIT (AE RGB Chromatic Aberration)
# ==============================================================================
@register_element(
    "chromaticSplit",
    z_index=92,
    doc="Efek Chromatic Aberration / pemisahan kanal RGB optik ala After Effects.",
    schema={"amount": "pergeseran piksel kanal R/B (default 4)"},
)
def draw_chromatic_split(R, ctx, it):
    t = ctx.t
    t0 = get_t(it, ctx.scene.get("start", 0.0))
    until = get_until(it, ctx.send)
    if t < t0 or t >= until:
        return

    amt = int(round(float(it.get("amount", 4.0)) * env(t, t0, until, 0.15, 0.15)))
    if amt <= 0:
        return

    arr = np.asarray(ctx.canvas, dtype=np.uint8).copy()
    arr[..., 0] = np.roll(arr[..., 0], amt, axis=1)
    arr[..., 2] = np.roll(arr[..., 2], -amt, axis=1)
    _apply_canvas_array(ctx.canvas, arr)


# ==============================================================================
# 5. ARCHIVE GLITCH + TIMECODE (VHS / Intercept Glitch + SMPTE TC)
# ==============================================================================
@register_element(
    "archiveGlitch",
    z_index=90,
    sfx="glitch",
    doc="Efek glitch VHS/rekaman sadapan & SMPTE timecode broadcast ala After Effects.",
    schema={
        "intensity": "kekuatan glitch 0..1 (default 0.55)",
        "timecode": "tampilkan SMPTE timecode di sudut (default true)",
    },
)
def draw_archive_glitch(R, ctx, it):
    t = ctx.t
    t0 = get_t(it, ctx.scene.get("start", 0.0))
    until = get_until(it, ctx.send)
    if t < t0 or t >= until:
        return

    a = env(t, t0, until, 0.15, 0.15)
    inten = clamp01(float(it.get("intensity", 0.55))) * a
    if inten <= 0.01:
        return

    arr = np.asarray(ctx.canvas, dtype=np.uint8).copy()
    # Scanline halus
    arr[::3, :, :3] = (arr[::3, :, :3].astype(np.float32) * (1.0 - 0.16 * inten)).astype(np.uint8)

    fps = max(1.0, float(getattr(R, "fps", (getattr(R, "meta", None) or {}).get("fps", 30.0))))
    fps_int = max(1, int(round(fps)))
    k = float(getattr(R, "k", 1.0))

    # Periodic horizontal tear bursts
    burst = math.sin(t * 21.0) * math.cos(t * 13.7)
    if burst > 0.35:
        rng = np.random.default_rng(int(t * fps))
        for _ in range(int(6 * inten) + 1):
            y0 = int(rng.integers(0, max(1, R.H - 24)))
            bh = int(rng.integers(4, 22))
            shift = int(rng.integers(-int(28 * inten), int(28 * inten) + 1))
            arr[y0 : min(R.H, y0 + bh)] = np.roll(arr[y0 : min(R.H, y0 + bh)], shift, axis=1)

    _apply_canvas_array(ctx.canvas, arr)

    if it.get("timecode", True):
        hh = int(t // 3600)
        mm = int((t % 3600) // 60)
        ss = int(t % 60)
        ff = int((t - int(t)) * fps) % fps_int
        tc = f"REC ● TC {hh:02d}:{mm:02d}:{ss:02d}:{ff:02d}"
        hud = Image.new("RGBA", (R.W, R.H), (0, 0, 0, 0))
        d = ImageDraw.Draw(hud, "RGBA")
        f_tc = get_font("mono", max(10, int(round(16 * k))))
        tx0 = int(round(26 * k))
        ty0 = int(round(R.H * 0.14)) if getattr(R, "portrait", False) else int(round(22 * k))
        tw_box = max(int(round(248 * k)), int(d.textlength(tc, font=f_tc)) + int(round(24 * k)))
        th_box = int(round(30 * k))
        d.rounded_rectangle(
            [tx0, ty0, tx0 + tw_box, ty0 + th_box],
            radius=max(2, int(round(4 * k))),
            fill=(10, 12, 16, int(190 * a)),
        )
        d.text((tx0 + int(round(12 * k)), ty0 + int(round(6 * k))), tc, font=f_tc, fill=(248, 113, 113, int(240 * a)))
        blit(ctx.canvas, Sprite(hud, 0), 0.0, 0.0, 1.0, 1.0)
