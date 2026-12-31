# -*- coding: utf-8 -*-
"""
plugins/youtube_broll_stylizer.py — Visual Harmonizer untuk Klip B-Roll YouTube
=================================================================================
Menyatukan klip video YouTube mentah (dari video/video_decoder.py) ke dalam
estetika ENGINES V2:
  - archival_pip   : Bingkai arsip/kertas dengan drop shadow & badge "SUMBER: <channel>"
  - crt_monitor    : Layar CRT/VHS retro dengan bezel, scanline, dan badge sumber
  - full_bleed_dim : Layar penuh dengan zoom/pan halus, vignette gelap (dim_alpha),
                     dan dukungan kontras tinggi untuk kinetic_text_v7 & motion_bro icons.
"""
from __future__ import annotations

import logging
import math
import os
from typing import Any, Dict, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

logger = logging.getLogger(__name__)

try:
    from renderer import ELEMENT_REGISTRY, register_element
except Exception:
    ELEMENT_REGISTRY = {}

    def register_element(name: str, **kwargs):  # type: ignore
        def _dec(fn):
            ELEMENT_REGISTRY[name] = fn
            return fn
        return _dec


def _safe_register(name: str, **kwargs):
    def _dec(fn):
        if name in ELEMENT_REGISTRY and not kwargs.get("replace", False):
            return fn
        return register_element(name, **kwargs)(fn)
    return _dec


def _load_badge_font(size: int) -> ImageFont.ImageFont:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for rel in (
        "assets/fonts/Inter-Bold.ttf",
        "assets/fonts/JetBrainsMono-Bold.ttf",
        "assets/motion_bro/fonts/Montserrat-Bold.ttf",
    ):
        fp = os.path.join(root, rel)
        if os.path.isfile(fp):
            try:
                return ImageFont.truetype(fp, max(10, int(size)))
            except Exception:
                pass
    return ImageFont.load_default()


def _apply_lumetri_tint(img: Image.Image, preset: str) -> Image.Image:
    p = str(preset or "").strip().lower()
    if not p or p == "none":
        return img
    arr = np.asarray(img.convert("RGB"), dtype=np.float32)
    if p in ("warm", "warm_golden", "moody_warm", "cinema_warm"):
        arr[:, :, 0] = np.clip(arr[:, :, 0] * 1.08 + 6.0, 0, 255)
        arr[:, :, 1] = np.clip(arr[:, :, 1] * 1.01, 0, 255)
        arr[:, :, 2] = np.clip(arr[:, :, 2] * 0.90, 0, 255)
    elif p in ("cold", "noir", "investigative", "teal_orange"):
        arr[:, :, 0] = np.clip(arr[:, :, 0] * 0.92, 0, 255)
        arr[:, :, 1] = np.clip(arr[:, :, 1] * 0.98, 0, 255)
        arr[:, :, 2] = np.clip(arr[:, :, 2] * 1.08 + 5.0, 0, 255)
    elif p in ("vintage", "archival", "sepia"):
        gray = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
        arr[:, :, 0] = np.clip(gray * 1.08 + 14.0, 0, 255)
        arr[:, :, 1] = np.clip(gray * 0.99 + 6.0, 0, 255)
        arr[:, :, 2] = np.clip(gray * 0.85, 0, 255)
    return Image.fromarray(arr.astype(np.uint8), "RGB")


def _apply_vignette_and_dim(img: Image.Image, dim_alpha: float = 0.45) -> Image.Image:
    w, h = img.size
    arr = np.asarray(img.convert("RGB"), dtype=np.float32)
    yy, xx = np.ogrid[:h, :w]
    cx, cy = w * 0.5, h * 0.5
    dist = np.sqrt(((xx - cx) / max(1.0, cx)) ** 2 + ((yy - cy) / max(1.0, cy)) ** 2)
    vig = np.clip(1.0 - 0.45 * (dist ** 1.6), 0.25, 1.0)
    dim = max(0.0, min(0.9, float(dim_alpha)))
    factor = vig * (1.0 - dim)
    arr *= factor[:, :, None]
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")


def _apply_crt_scanlines(img: Image.Image) -> Image.Image:
    arr = np.asarray(img.convert("RGB"), dtype=np.float32)
    arr[::3, :, :] *= 0.72
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")


def _draw_source_badge(canvas: Image.Image, label: str, box: Tuple[int, int, int, int], alpha: float = 1.0) -> None:
    if not label:
        return
    x0, y0, x1, y1 = box
    draw = ImageDraw.Draw(canvas, "RGBA")
    font = _load_badge_font(max(12, int((y1 - y0) * 0.032)))
    text = f"SUMBER: {label}" if not label.upper().startswith("SUMBER") else label
    tw = draw.textlength(text, font=font)
    pad_x, pad_y = 12, 6
    bx1 = x1 - 14
    bx0 = max(x0 + 10, int(bx1 - tw - pad_x * 2))
    by1 = y1 - 14
    by0 = max(y0 + 10, int(by1 - 24 - pad_y))
    a_bg = int(205 * alpha)
    a_fg = int(245 * alpha)
    draw.rounded_rectangle([bx0, by0, bx1, by1], radius=6, fill=(12, 16, 24, a_bg), outline=(245, 158, 11, int(180 * alpha)), width=1)
    draw.text((bx0 + pad_x, by0 + pad_y // 2 + 2), text, font=font, fill=(241, 245, 249, a_fg))


def render_youtube_broll_item(
    canvas: Image.Image,
    item: Dict[str, Any],
    t: float,
    scene_start: float = 0.0,
    scene_end: float = 10.0,
) -> Image.Image:
    """Render satu layer youtubeBroll / videoOverlay ke atas canvas PIL RGBA/RGB."""
    t0 = float(item.get("t", scene_start))
    until = float(item.get("until", scene_end))
    if t < t0 or t >= until:
        return canvas

    fade_in = max(0.05, float(item.get("fade_in", 0.35)))
    fade_out = max(0.05, float(item.get("fade_out", 0.35)))
    alpha = 1.0
    if t - t0 < fade_in:
        alpha = min(alpha, max(0.0, (t - t0) / fade_in))
    if until - t < fade_out:
        alpha = min(alpha, max(0.0, (until - t) / fade_out))
    if alpha <= 0.01:
        return canvas

    W, H = canvas.size
    mode = str(item.get("mode") or "archival_pip").strip().lower()
    path = str(item.get("path") or item.get("src") or "").strip()
    source_label = str(item.get("source_label") or item.get("source_channel") or item.get("source") or "").strip()
    lumetri = str(item.get("lumetri_preset") or ("vintage" if mode in ("archival_pip", "crt_monitor") else "warm_golden"))
    dim_alpha = float(item.get("dim_alpha", 0.48 if mode == "full_bleed_dim" else 0.0))

    local_t = max(0.0, t - t0)
    prog = (t - t0) / max(0.01, until - t0)

    if mode == "full_bleed_dim":
        target_w, target_h = W, H
    else:
        scale_frac = float(item.get("scale", 0.44))
        target_w = max(240, int(round(W * scale_frac)))
        target_h = max(135, int(round(target_w * 9.0 / 16.0)))

    try:
        from video.video_decoder import get_video_frame

        frame = get_video_frame(path, local_t, target_size=(target_w, target_h), loop=True)
    except Exception as exc:
        logger.warning("[youtube_broll_stylizer] gagal decode frame (%s): %s", path, exc)
        frame = Image.new("RGB", (target_w, target_h), (20, 24, 34))

    frame = _apply_lumetri_tint(frame, lumetri)

    if mode == "full_bleed_dim":
        # Smooth Ken Burns zoom-in
        z = 1.0 + 0.08 * prog
        zw, zh = int(round(W * z)), int(round(H * z))
        zoomed = frame.resize((zw, zh), Image.Resampling.BILINEAR)
        cx = (zw - W) // 2
        cy = (zh - H) // 2
        cropped = zoomed.crop((cx, cy, cx + W, cy + H))
        graded = _apply_vignette_and_dim(cropped, dim_alpha=dim_alpha).convert("RGBA")
        if alpha < 0.999:
            r, g, b, a_ch = graded.split()
            a_ch = a_ch.point(lambda p: int(p * alpha))
            graded = Image.merge("RGBA", (r, g, b, a_ch))
        base_rgba = canvas.convert("RGBA")
        base_rgba.alpha_composite(graded, (0, 0))
        if source_label:
            _draw_source_badge(base_rgba, source_label, (0, 0, W, H), alpha=alpha * 0.85)
        return base_rgba

    # archival_pip atau crt_monitor
    if mode == "crt_monitor":
        frame = _apply_crt_scanlines(frame)

    pos = item.get("pos") or [0.70, 0.48]
    px = int(round(float(pos[0]) * W))
    py = int(round(float(pos[1]) * H))
    x0 = max(16, min(W - target_w - 16, px - target_w // 2))
    y0 = max(16, min(H - target_h - 16, py - target_h // 2))
    x1, y1 = x0 + target_w, y0 + target_h

    base_rgba = canvas.convert("RGBA")
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay, "RGBA")

    # Drop shadow
    pad = 14 if mode == "crt_monitor" else 10
    odraw.rounded_rectangle(
        [x0 - pad + 10, y0 - pad + 12, x1 + pad + 10, y1 + pad + 12],
        radius=12,
        fill=(0, 0, 0, int(145 * alpha)),
    )
    frame_bg = (24, 26, 30, int(250 * alpha)) if mode == "crt_monitor" else (242, 236, 222, int(250 * alpha))
    border_col = (72, 82, 96, int(255 * alpha)) if mode == "crt_monitor" else (180, 165, 140, int(255 * alpha))
    odraw.rounded_rectangle([x0 - pad, y0 - pad, x1 + pad, y1 + pad], radius=10, fill=frame_bg, outline=border_col, width=2)

    frm_rgba = frame.convert("RGBA")
    if alpha < 0.999:
        r, g, b, a_ch = frm_rgba.split()
        a_ch = a_ch.point(lambda p: int(p * alpha))
        frm_rgba = Image.merge("RGBA", (r, g, b, a_ch))
    overlay.alpha_composite(frm_rgba, (x0, y0))

    if source_label:
        _draw_source_badge(overlay, source_label, (x0, y0, x1, y1), alpha=alpha)

    base_rgba.alpha_composite(overlay, (0, 0))
    return base_rgba


@_safe_register("youtubeBroll", z_index=22)
def _render_youtube_broll(R, ctx, it, t):
    res = render_youtube_broll_item(
        ctx.canvas,
        it,
        float(t),
        scene_start=float(getattr(ctx, "sstart", 0.0)),
        scene_end=float(getattr(ctx, "send", 10.0)),
    )
    if res is not ctx.canvas:
        ctx.canvas.paste(res, (0, 0))


@_safe_register("videoOverlay", z_index=24)
def _render_video_overlay(R, ctx, it, t):
    res = render_youtube_broll_item(
        ctx.canvas,
        it,
        float(t),
        scene_start=float(getattr(ctx, "sstart", 0.0)),
        scene_end=float(getattr(ctx, "send", 10.0)),
    )
    if res is not ctx.canvas:
        ctx.canvas.paste(res, (0, 0))
