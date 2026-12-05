from __future__ import annotations
import logging
logger = logging.getLogger(__name__)
# -*- coding: utf-8 -*-
"""
plugins/kinetic_text_v7.py — Word-Level Kinetic Subtitles & Ink/Matte Reveal
=============================================================================
Menambahkan 2 elemen baru ke registry render.py:

  kineticSubtitle  (z_index=65)
      Subtitle animasi kata-per-kata bergaya Whisper timestamps. Setiap kata
      muncul dengan spring physics (overshoot 1.08), tracking 120%→100%, dan
      warna highlight aktif. Kompatibel dengan output Whisper word-level.

      Skema JSON:
      {
        "t": 2.0,
        "until": 8.5,
        "segments": [
          {
            "text": "Ini adalah kalimat pertama",
            "start": 2.0, "end": 5.5,
            "words": [
              {"word": "Ini",    "start": 2.0, "end": 2.3},
              {"word": "adalah", "start": 2.3, "end": 2.7},
              {"word": "kalimat","start": 2.7, "end": 3.1},
              {"word": "pertama","start": 3.1, "end": 3.6}
            ]
          }
        ],
        "pos": [0.5, 0.88],
        "size": 42,
        "color": "#ffffff",
        "highlight": "#ffd60a",
        "mode": "16:9"
      }

  inkReveal  (z_index=62)
      Matte reveal berbasis blob Gaussian yang tumbuh dari kiri ke kanan,
      menyingkap gambar atau teks di baliknya. Dapat membungkus elemen lain
      atau digunakan sebagai transisi.

      Skema JSON:
      {
        "t": 4.0,
        "dur": 0.5,
        "pos": [0.5, 0.5],
        "direction": "left_right" | "center_out" | "top_bottom",
        "color": "#000000",
        "reveal_target": null
      }

PENTING: kineticQuote di vox_netflix_fx.py TIDAK di-duplicate di sini.
         kineticSubtitle adalah elemen BERBEDA yang menangani word-timestamp
         (Whisper output) alih-alih per-karakter seperti kineticQuote.
"""

import math
import os
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from render import (
    EASINGS,
    Sprite,
    blit,
    clamp01,
    col,
    ease_out,
    env,
    get_font,
    get_t,
    get_until,
    lerp,
    register_element,
)

_FONT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "fonts")
_FONT_MAP = {
    "sans_bold":  "Inter-Bold.ttf",
    "sans_reg":   "Inter-Regular.ttf",
    "serif_bold": "PlayfairDisplay-Bold.ttf",
    "mono_bold":  "JetBrainsMono-Bold.ttf",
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
                pass
    return get_font("sans_bold", size)


def _spring_val(u: float, stiffness: float = 180.0, damping: float = 15.0) -> float:
    """Ringan spring physics inline (tanpa impor core/keyframe_engine)."""
    if u <= 0.0:
        return 0.0
    if u >= 1.0:
        return 1.0
    w0 = math.sqrt(stiffness)
    z = damping / (2.0 * math.sqrt(stiffness))
    z = max(0.05, z)
    if z < 1.0:
        wd = w0 * math.sqrt(1.0 - z * z)
        rate = z * w0
        span = 5.3 / rate
        t = u * span
        v = 1.0 - math.exp(-rate * t) * (math.cos(wd * t) + (rate / wd) * math.sin(wd * t))
    else:
        rate = w0
        span = 5.3 / rate
        t = u * span
        v = 1.0 - math.exp(-rate * t) * (1.0 + rate * t)
    return float(v)


# ---------------------------------------------------------------------------
# ELEMENT 1: kineticSubtitle
# ---------------------------------------------------------------------------

@register_element("kineticSubtitle", z_index=65,
                  doc="Word-level kinetic subtitle animator (Whisper timestamp format)")
def draw_kinetic_subtitle(R, ctx, it: Dict[str, Any]) -> None:
    t = ctx["t"]
    t0 = get_t(it, 0.0)
    t_until = get_until(it, t0 + 999.0)

    if t < t0 or t > t_until + 0.5:
        return

    W, H = ctx["W"], ctx["H"]
    segments: List[Dict] = it.get("segments", [])
    if not segments:
        return

    font_size = max(14, int(it.get("size", 42)))
    color_txt = col(it.get("color", "#ffffff"), (255, 255, 255))
    color_hl  = col(it.get("highlight", "#ffd60a"), (255, 214, 10))
    color_dim = tuple(max(0, int(c * 0.5)) for c in color_txt)

    pos = it.get("pos", [0.5, 0.88])
    if isinstance(pos, (list, tuple)) and len(pos) >= 2:
        cx = float(pos[0]) * W if abs(float(pos[0])) <= 1.5 else float(pos[0])
        cy = float(pos[1]) * H if abs(float(pos[1])) <= 1.5 else float(pos[1])
    else:
        cx, cy = W * 0.5, H * 0.88

    fnt = _kt_font("sans_bold", font_size)

    # Cari segmen aktif saat ini
    active_seg: Optional[Dict] = None
    for seg in segments:
        seg_start = float(seg.get("start", t0))
        seg_end   = float(seg.get("end", t_until))
        if seg_start <= t <= seg_end + 0.4:
            active_seg = seg
            break

    if active_seg is None:
        return

    words: List[Dict] = active_seg.get("words", [])
    if not words:
        # Fallback: render teks penuh tanpa animasi kata
        full_text = active_seg.get("text", "")
        if not full_text:
            return
        alpha_global = clamp01((t - float(active_seg.get("start", t0))) / 0.15)
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        draw = ImageDraw.Draw(layer)
        bbox = fnt.getbbox(full_text) if hasattr(fnt, "getbbox") else (0, 0, font_size * len(full_text) // 2, font_size)
        tw = bbox[2] - bbox[0]
        draw.text((cx - tw // 2, cy - font_size // 2), full_text, font=fnt, fill=(*color_txt, int(255 * alpha_global)))
        ctx["canvas"].alpha_composite(layer)
        return

    # --- Per-word animation ---
    # Hitung total lebar baris untuk centering
    word_data = []
    for wd in words:
        w_text  = str(wd.get("word", "")).strip()
        w_start = float(wd.get("start", float(active_seg.get("start", t0))))
        w_end   = float(wd.get("end",   w_start + 0.3))
        bbox = fnt.getbbox(w_text + " ") if hasattr(fnt, "getbbox") else (0, 0, font_size * (len(w_text) + 1), font_size)
        word_data.append({"text": w_text, "start": w_start, "end": w_end, "w": bbox[2] - bbox[0]})

    total_w = sum(wd["w"] for wd in word_data)
    x_cursor = cx - total_w // 2

    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)

    for wd in word_data:
        w_text  = wd["text"]
        w_start = wd["start"]
        w_end   = wd["end"]
        ww      = wd["w"]

        # Animasi masuk: spring bounce dari bawah
        appear_u = clamp01((t - w_start) / 0.12)
        spring_e = _spring_val(appear_u, stiffness=180.0, damping=15.0)
        alpha    = clamp01((t - w_start) / 0.08)

        if alpha <= 0.0:
            x_cursor += ww
            continue

        # Offset vertikal (slide up dari bawah)
        y_off = int((1.0 - spring_e) * font_size * 0.6)

        # Warna: highlighted jika sedang diucapkan, dim jika sudah selesai
        is_active  = w_start <= t <= w_end
        is_past    = t > w_end
        word_color = color_hl if is_active else (color_dim if is_past else color_txt)

        draw.text(
            (int(x_cursor), int(cy - font_size // 2 + y_off)),
            w_text,
            font=fnt,
            fill=(*word_color, max(0, min(255, int(255 * alpha)))),
        )
        x_cursor += ww

    ctx["canvas"].alpha_composite(layer)


# ---------------------------------------------------------------------------
# ELEMENT 2: inkReveal
# ---------------------------------------------------------------------------

@register_element("inkReveal", z_index=62,
                  doc="Ink/brush matte reveal — Gaussian blob expanding over canvas")
def draw_ink_reveal(R, ctx, it: Dict[str, Any]) -> None:
    t  = ctx["t"]
    t0 = get_t(it, 0.0)
    dur = max(0.05, float(it.get("dur", 0.5)))
    t_end = t0 + dur

    if t < t0 - 0.05 or t > t_end + 0.3:
        return

    W, H = ctx["W"], ctx["H"]
    u = clamp01((t - t0) / dur)
    # ease-in-out cubic para reveal yang mulus
    u_ease = u * u * (3.0 - 2.0 * u)

    direction = str(it.get("direction", "left_right")).lower()
    ink_color = col(it.get("color", "#000000"), (0, 0, 0))
    pos = it.get("pos", [0.5, 0.5])
    if isinstance(pos, (list, tuple)) and len(pos) >= 2:
        fx = float(pos[0])
        fy = float(pos[1])
    else:
        fx, fy = 0.5, 0.5

    # Buat mask reveal (white = tampak, black = tersembunyi)
    mask = Image.new("L", (W, H), 0)
    draw = ImageDraw.Draw(mask)

    if direction == "left_right":
        reveal_x = int(u_ease * W)
        draw.rectangle([0, 0, reveal_x, H], fill=255)
    elif direction == "right_left":
        reveal_x = int((1.0 - u_ease) * W)
        draw.rectangle([reveal_x, 0, W, H], fill=255)
    elif direction == "top_bottom":
        reveal_y = int(u_ease * H)
        draw.rectangle([0, 0, W, reveal_y], fill=255)
    elif direction == "center_out":
        # Lingkaran tumbuh dari titik tengah
        cx = int(fx * W)
        cy = int(fy * H)
        max_r = int(math.hypot(W, H) * u_ease * 0.9)
        draw.ellipse([cx - max_r, cy - max_r, cx + max_r, cy + max_r], fill=255)
    else:
        # Default: left_right
        reveal_x = int(u_ease * W)
        draw.rectangle([0, 0, reveal_x, H], fill=255)

    # Blur tepi untuk tampilan "ink bleed" organik
    mask = mask.filter(ImageFilter.GaussianBlur(radius=max(1, int(W * 0.018))))

    # Buat overlay layer warna tinta (alpha dari mask terbalik saat revealing)
    # saat t < t0+dur: mask hitam (tutup); setelah reveal lengkap: transparan
    if t > t_end:
        # Reveal selesai — hapus overlay sepenuhnya
        return

    overlay = Image.new("RGBA", (W, H), (*ink_color, 0))
    # Inverse mask: bagian yang belum terungkap
    inv_mask = Image.eval(mask, lambda p: 255 - p)
    overlay.putalpha(inv_mask)
    ctx["canvas"].alpha_composite(overlay)
