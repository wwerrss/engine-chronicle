# -*- coding: utf-8 -*-
"""
plugins/kinetic_text_v7.py — Word-Level Kinetic Subtitles & Ink/Matte Reveal
=============================================================================
Menambahkan 2 elemen ke registry render.py:
  - kineticSubtitle (z_index=65): subtitle kinetik kata-per-kata (format Whisper
    `segments[]` maupun string tunggal `text`).
  - inkReveal       (z_index=62): transisi/matte reveal Gaussian bleed.
"""
from __future__ import annotations

import logging
import math
import os
from functools import lru_cache
from typing import Any, Dict, List, Optional

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from render import (
    clamp01,
    col,
    get_font,
    get_t,
    get_until,
    register_element,
)

logger = logging.getLogger(__name__)

_FONT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "fonts")
_FONT_MAP = {
    "sans_bold":  "Inter-Bold.ttf",
    "sans_reg":   "Inter-Regular.ttf",
    "serif_bold": "PlayfairDisplay-Bold.ttf",
    "mono_bold":  "JetBrainsMono-Bold.ttf",
}

_SIZE_PRESETS = {
    "small":  30,
    "medium": 38,
    "large":  48,
    "xl":     58,
}

_POS_PRESETS = {
    "lower_third": (0.5, 0.86),
    "bottom":      (0.5, 0.88),
    "center":      (0.5, 0.50),
    "top":         (0.5, 0.14),
}


@lru_cache(maxsize=64)
def _kt_font(kind: str, size: int) -> ImageFont.FreeTypeFont:
    size = max(8, int(round(size)))
    fname = _FONT_MAP.get(kind)
    if fname:
        fp = os.path.join(_FONT_DIR, fname)
        if os.path.isfile(fp):
            try:
                return ImageFont.truetype(fp, size)
            except Exception as _exc:
                logger.warning("[_kt_font] gagal memuat font: %s", _exc)
    return get_font("sans_bold", size)


def _spring_val(u: float, stiffness: float = 180.0, damping: float = 15.0) -> float:
    if u <= 0.0:
        return 0.0
    if u >= 1.0:
        return 1.0
    w0 = math.sqrt(stiffness)
    z = max(0.05, damping / (2.0 * math.sqrt(stiffness)))
    if z < 1.0:
        wd = w0 * math.sqrt(1.0 - z * z)
        rate = z * w0
        span = 5.3 / rate
        t = u * span
        return float(1.0 - math.exp(-rate * t) * (math.cos(wd * t) + (rate / wd) * math.sin(wd * t)))
    rate = w0
    span = 5.3 / rate
    t = u * span
    return float(1.0 - math.exp(-rate * t) * (1.0 + rate * t))


def _resolve_size(raw_size: Any, scale: float, default: int = 40) -> int:
    if isinstance(raw_size, str):
        base = _SIZE_PRESETS.get(raw_size.strip().lower(), default)
    else:
        try:
            base = float(raw_size)
        except (TypeError, ValueError):
            base = float(default)
    return max(14, int(round(base * scale)))


def _resolve_pos(raw_pos: Any, W: int, H: int, default=(0.5, 0.88)) -> tuple[float, float]:
    if isinstance(raw_pos, str):
        fx, fy = _POS_PRESETS.get(raw_pos.strip().lower(), default)
        return fx * W, fy * H
    if isinstance(raw_pos, (list, tuple)) and len(raw_pos) >= 2:
        fx, fy = float(raw_pos[0]), float(raw_pos[1])
        return (fx * W if abs(fx) <= 1.5 else fx, fy * H if abs(fy) <= 1.5 else fy)
    return default[0] * W, default[1] * H


def _composite_rgba(canvas: Image.Image, layer: Image.Image) -> None:
    if canvas.mode == "RGBA":
        canvas.alpha_composite(layer)
    else:
        canvas.paste(layer, (0, 0), layer)


# ---------------------------------------------------------------------------
# ELEMENT 1: kineticSubtitle
# ---------------------------------------------------------------------------

@register_element(
    "kineticSubtitle",
    z_index=65,
    doc="Word-level kinetic subtitle animator (Whisper segments[] atau string 'text').",
    schema={
        "segments": "[{text, start, end, words:[{word,start,end}]}] (opsional jika 'text' diisi)",
        "text": "kalimat subtitle tunggal (auto word-timing)",
        "pos": "[fx, fy] atau 'lower_third' | 'bottom' | 'center' | 'top'",
        "size": "px atau 'small' | 'medium' | 'large'",
        "color": "warna teks utama (#ffffff)",
        "highlight": "warna kata aktif (#ffd60a)",
        "backdrop": "true/false kotak backdrop gelap tipis (default true)",
    },
)
def draw_kinetic_subtitle(R, ctx, it: Dict[str, Any]) -> None:
    t = float(ctx.t)
    t0 = get_t(it, float(ctx.scene.get("start", 0.0)))
    t_until = get_until(it, getattr(ctx, "send", t0 + 999.0))

    if t < t0 or t > t_until + 0.35:
        return

    W, H, k = R.W, R.H, R.k
    segments: List[Dict] = list(it.get("segments") or [])

    # Dukung input "text" langsung (mis. dari SmartDirectorV2) dengan word-timing otomatis
    if not segments and it.get("text"):
        raw_txt = str(it["text"]).strip()
        if raw_txt:
            toks = raw_txt.split()
            dur_tot = max(0.4, float(t_until) - float(t0))
            step = dur_tot / max(1, len(toks))
            words_auto = [
                {
                    "word": w,
                    "start": t0 + idx * step * 0.72,
                    "end": t0 + (idx + 1) * step * 0.72 + 0.18,
                }
                for idx, w in enumerate(toks)
            ]
            segments = [{"text": raw_txt, "start": t0, "end": t_until, "words": words_auto}]

    if not segments:
        return

    font_size = _resolve_size(it.get("size", 40), k, default=40)
    color_txt = col(it.get("color", "#ffffff"), (255, 255, 255))
    color_hl  = col(it.get("highlight", "#ffd60a"), (255, 214, 10))
    color_dim = tuple(min(255, int(c * 0.85)) for c in color_txt)

    cx, cy = _resolve_pos(it.get("pos", [0.5, 0.87]), W, H, default=(0.5, 0.87))
    fnt = _kt_font("sans_bold", font_size)

    active_seg: Optional[Dict] = None
    for seg in segments:
        seg_start = float(seg.get("start", t0))
        seg_end   = float(seg.get("end", t_until))
        if seg_start <= t <= seg_end + 0.35:
            active_seg = seg
            break

    if active_seg is None:
        return

    seg_end = float(active_seg.get("end", t_until))
    end_fade = 1.0 - clamp01((t - (seg_end - 0.18)) / 0.30) if t > seg_end - 0.18 else 1.0
    if end_fade <= 0.01:
        return

    words: List[Dict] = active_seg.get("words") or []
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)

    if not words:
        full_text = str(active_seg.get("text", "")).strip()
        if not full_text:
            return
        alpha_global = clamp01((t - float(active_seg.get("start", t0))) / 0.15) * end_fade
        bbox = fnt.getbbox(full_text)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        tx = int(cx - tw * 0.5)
        ty = int(cy - th * 0.5)
        if it.get("backdrop", True):
            pad_x, pad_y = int(18 * k), int(10 * k)
            draw.rounded_rectangle(
                [tx - pad_x, ty - pad_y, tx + tw + pad_x, ty + th + pad_y],
                radius=max(6, int(10 * k)),
                fill=(10, 14, 22, int(175 * alpha_global)),
            )
        draw.text((tx + 2, ty + 2), full_text, font=fnt, fill=(0, 0, 0, int(180 * alpha_global)))
        draw.text((tx, ty), full_text, font=fnt, fill=(*color_txt, int(255 * alpha_global)))
        _composite_rgba(ctx.canvas, layer)
        return

    max_line_w = int(W * 0.84)
    lines: List[List[Dict[str, Any]]] = []
    cur_line: List[Dict[str, Any]] = []
    cur_w = 0.0
    for wd in words:
        w_text = str(wd.get("word", "")).strip()
        if not w_text:
            continue
        w_start = float(wd.get("start", float(active_seg.get("start", t0))))
        w_end   = float(wd.get("end", w_start + 0.3))
        ww = float(fnt.getlength(w_text + " "))
        if cur_line and cur_w + ww > max_line_w:
            lines.append(cur_line)
            cur_line = [{"text": w_text, "start": w_start, "end": w_end, "w": ww}]
            cur_w = ww
        else:
            cur_line.append({"text": w_text, "start": w_start, "end": w_end, "w": ww})
            cur_w += ww
    if cur_line:
        lines.append(cur_line)

    if not lines:
        return

    lh = int(font_size * 1.32)
    block_h = len(lines) * lh
    max_lw = max(sum(item["w"] for item in ln) for ln in lines)

    if it.get("backdrop", True):
        vis_ratio = clamp01((t - float(active_seg.get("start", t0))) / 0.14) * end_fade
        pad_x, pad_y = int(20 * k), int(10 * k)
        bx0 = int(cx - max_lw * 0.5) - pad_x
        by0 = int(cy - block_h * 0.5) - pad_y
        draw.rounded_rectangle(
            [bx0, by0, bx0 + int(max_lw) + 2 * pad_x, by0 + block_h + pad_y],
            radius=max(6, int(10 * k)),
            fill=(10, 14, 22, int(165 * vis_ratio)),
        )

    for li, line in enumerate(lines):
        total_w = sum(wd["w"] for wd in line)
        x_cursor = cx - total_w * 0.5
        y_base = cy - block_h * 0.5 + li * lh
        for wd in line:
            w_text  = wd["text"]
            w_start = wd["start"]
            w_end   = wd["end"]
            ww      = wd["w"]

            appear_u = clamp01((t - w_start) / 0.12)
            spring_e = _spring_val(appear_u, stiffness=180.0, damping=15.0)
            alpha    = clamp01((t - w_start) / 0.08) * end_fade
            if alpha <= 0.01:
                x_cursor += ww
                continue

            y_off = int((1.0 - spring_e) * font_size * 0.45)
            is_active  = w_start <= t <= w_end
            is_past    = t > w_end
            word_color = color_hl if is_active else (color_dim if is_past else color_txt)

            tx, ty = int(x_cursor), int(y_base + y_off)
            a_u8 = max(0, min(255, int(255 * alpha)))
            draw.text((tx + 2, ty + 2), w_text, font=fnt, fill=(0, 0, 0, int(185 * alpha)))
            draw.text((tx, ty), w_text, font=fnt, fill=(*word_color, a_u8))
            x_cursor += ww

    _composite_rgba(ctx.canvas, layer)


# ---------------------------------------------------------------------------
# ELEMENT 2: inkReveal
# ---------------------------------------------------------------------------

@register_element(
    "inkReveal",
    z_index=62,
    doc="Ink/brush matte reveal — Gaussian bleed mask expanding over canvas.",
    schema={
        "dur": "durasi reveal detik (default 0.5)",
        "direction": "left_right | right_left | top_bottom | center_out",
        "color": "warna tinta mask (#000000)",
        "pos": "[fx, fy] pusat untuk mode center_out",
    },
)
def draw_ink_reveal(R, ctx, it: Dict[str, Any]) -> None:
    t = float(ctx.t)
    t0 = get_t(it, float(ctx.scene.get("start", 0.0)))
    dur = max(0.05, float(it.get("dur", 0.5)))
    t_end = t0 + dur

    if t < t0 - 0.05 or t > t_end:
        return

    W, H = R.W, R.H
    u = clamp01((t - t0) / dur)
    u_ease = u * u * (3.0 - 2.0 * u)

    direction = str(it.get("direction", "left_right")).lower()
    ink_color = col(it.get("color", "#000000"), (0, 0, 0))
    pos = it.get("pos", [0.5, 0.5])
    if isinstance(pos, (list, tuple)) and len(pos) >= 2:
        fx, fy = float(pos[0]), float(pos[1])
    else:
        fx, fy = 0.5, 0.5

    mask = Image.new("L", (W, H), 0)
    draw = ImageDraw.Draw(mask)

    if direction == "left_right":
        draw.rectangle([0, 0, int(u_ease * W), H], fill=255)
    elif direction == "right_left":
        draw.rectangle([int((1.0 - u_ease) * W), 0, W, H], fill=255)
    elif direction == "top_bottom":
        draw.rectangle([0, 0, W, int(u_ease * H)], fill=255)
    elif direction == "center_out":
        cx, cy = int(fx * W), int(fy * H)
        max_r = max(1, int(math.hypot(W, H) * u_ease * 0.9))
        draw.ellipse([cx - max_r, cy - max_r, cx + max_r, cy + max_r], fill=255)
    else:
        draw.rectangle([0, 0, int(u_ease * W), H], fill=255)

    mask = mask.filter(ImageFilter.GaussianBlur(radius=max(1, int(W * 0.018))))
    inv_mask = Image.eval(mask, lambda p: 255 - p)
    overlay = Image.new("RGBA", (W, H), (*ink_color, 0))
    overlay.putalpha(inv_mask)
    _composite_rgba(ctx.canvas, overlay)
