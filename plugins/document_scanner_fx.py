# -*- coding: utf-8 -*-
"""
plugins/document_scanner_fx.py — Penampil Dokumen Scan Investigatif (`docScan`)
===============================================================================
Memuat scan dokumen asli (PDF->PNG/JPG), menampilkan di atas meja editorial
bertekstur dengan bayangan realistis, mendukung:
  - Zoom & pan kamera halus (GPU sub-pixel) ke area/paragraf tertentu
  - Stabilo sorotan animasi (`highlights`) terkunci 100% ke koordinat teks scan
  - Efek redaction bar yang tersibak (`redactions`) untuk mengungkap isi dokumen
  - Stempel klasifikasi non-overlapping (`stamp`)
  - Lencana wajib `RECONSTRUCTION` / `ILLUSTRATION` jika bukan dokumen asli
  - Label sumber lower-third terbaca di ponsel (`source`, `year`)
"""
from __future__ import annotations

import logging
import os
from functools import lru_cache
from typing import Any, Dict, List, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from core.gpu_compositor import gpu_ken_burns
from core.style_bible import hex_to_rgb, resolve_style_font
from easing import clamp01, lerp

def ease_out_cubic(x: float) -> float:
    x = clamp01(x); return 1.0 - (1.0 - x) ** 3

def ease_out_quart(x: float) -> float:
    x = clamp01(x); return 1.0 - (1.0 - x) ** 4

def ease_in_out_cubic(x: float) -> float:
    x = clamp01(x); return 4*x*x*x if x < 0.5 else 1.0 - ((-2*x + 2) ** 3) / 2.0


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


@lru_cache(maxsize=16)
def _load_doc_image(abs_path: str) -> Image.Image:
    im = Image.open(abs_path).convert("RGB")
    # Limit extreme scans to 3200px wide for fast GPU/CPU compositing while staying ultra-sharp
    if im.width > 3200:
        nh = int(round(im.height * (3200.0 / im.width)))
        im = im.resize((3200, nh), Image.Resampling.LANCZOS)
    return im


def _apply_doc_annotations(
    doc_img: Image.Image,
    highlights: List[Dict[str, Any]],
    redactions: List[Dict[str, Any]],
    t: float,
    t0: float,
) -> Image.Image:
    """Gambar stabilo multiply & bar redaction tersibak langsung di ruang dokumen (terkunci saat zoom/pan)."""
    if not highlights and not redactions:
        return doc_img
    iw, ih = doc_img.size
    arr = np.asarray(doc_img, dtype=np.float32)

    # 1. Animated translucent highlighter sweeps (multiply blend -> tinta hitam tetap tajam!)
    for hl in highlights or []:
        if not isinstance(hl, dict):
            continue
        box = hl.get("box")
        if not isinstance(box, (list, tuple)) or len(box) < 4:
            continue
        ht = float(hl.get("t", t0 + 0.5))
        hdur = max(0.1, float(hl.get("dur", 0.65)))
        if t < ht:
            continue
        p = ease_out_quart(clamp01((t - ht) / hdur))
        x0 = int(round(clamp01(float(box[0])) * iw))
        y0 = int(round(clamp01(float(box[1])) * ih))
        x1_full = int(round(clamp01(float(box[2])) * iw))
        y1 = int(round(clamp01(float(box[3])) * ih))
        x1 = x0 + int(round((x1_full - x0) * p))
        if x1 <= x0 or y1 <= y0:
            continue
        rgb = np.array(hex_to_rgb(hl.get("color", "#F6C945"), (246, 201, 69)), dtype=np.float32) / 255.0
        strength = float(hl.get("alpha", 0.65))
        region = arr[y0:y1, x0:x1]
        # Multiply tint keeps dark ink crisp while illuminating paper white
        tinted = region * (1.0 - strength + strength * rgb[None, None, :])
        arr[y0:y1, x0:x1] = np.clip(tinted, 0.0, 255.0)

    # 2. Animated redaction bars that SLIDE AWAY to reveal text
    for rd in redactions or []:
        if not isinstance(rd, dict):
            continue
        box = rd.get("box")
        if not isinstance(box, (list, tuple)) or len(box) < 4:
            continue
        rev_t = float(rd.get("reveal_at", rd.get("t", t0 + 1.5)))
        rdur = max(0.1, float(rd.get("dur", 0.55)))
        p = ease_out_cubic(clamp01((t - rev_t) / rdur)) if t >= rev_t else 0.0
        if p >= 0.999:
            continue
        x0_full = int(round(clamp01(float(box[0])) * iw))
        y0 = int(round(clamp01(float(box[1])) * ih))
        x1 = int(round(clamp01(float(box[2])) * iw))
        y1 = int(round(clamp01(float(box[3])) * ih))
        x0 = x0_full + int(round((x1 - x0_full) * p))
        if x1 > x0 and y1 > y0:
            arr[y0:y1, x0:x1] = np.array([16.0, 18.0, 22.0], dtype=np.float32)

    return Image.fromarray(arr.astype(np.uint8), "RGB")


@_safe_register(
    "docScan",
    z_index=45,
    sfx="paper",
    doc="Penampil scan dokumen asli dengan zoom/pan sub-piksel, stabilo animasi terkunci, redaction reveal, stempel, dan badge sumber/rekonstruksi.",
    schema={
        "src": "path gambar scan dokumen asli (.png/.jpg)",
        "focus_from": "[cx, cy, zoom] posisi & zoom awal kamera dokumen (default [0.5, 0.45, 1.05])",
        "focus_to": "[cx, cy, zoom] posisi & zoom akhir kamera dokumen (default [0.5, 0.45, 1.55])",
        "highlights": "[{box:[x0,y0,x1,y1], t, dur, color}] stabilo animasi dalam koordinat 0..1 dokumen",
        "redactions": "[{box:[x0,y0,x1,y1], reveal_at, dur}] bar sensor hitam yang tersibak mengungkap teks",
        "title": "judul singkat dokumen di bar atas (opsional)",
        "source": "nama sumber & tanggal dokumen untuk lower-third",
        "stamp": "teks stempel (mis. DECLASSIFIED / EXHIBIT A)",
        "is_reconstruction": "true -> tampilkan lencana RECONSTRUCTION/ILLUSTRATION wajib",
        "reconstruction_label": "teks lencana (default: RECONSTRUCTION)",
        "w_frac": "lebar jendela dokumen relatif kanvas (default 0.80)",
        "h_frac": "tinggi jendela dokumen relatif kanvas (default 0.78)",
    },
)
def _el_doc_scan(R, ctx, it):
    t = float(ctx.t)
    t0 = float(it.get("t", ctx.scene.get("start", 0.0)))
    until = float(it.get("until", ctx.send))
    if t < t0 or t >= until:
        return

    fi = max(0.05, float(it.get("fade_in", 0.40)))
    fo = max(0.05, float(it.get("fade_out", 0.30)))
    alpha = 1.0
    if t - t0 < fi:
        alpha = min(alpha, ease_out_cubic(clamp01((t - t0) / fi)))
    if until - t < fo:
        alpha = min(alpha, clamp01((until - t) / fo))
    if alpha <= 0.01:
        return

    src = str(it.get("src") or "").strip()
    abs_src = R.resolve_path(src) if hasattr(R, "resolve_path") else src
    if not abs_src or not os.path.isfile(abs_src):
        return

    W, H, k = R.W, R.H, float(getattr(R, "k", 1.0))
    win_w = int(round(W * min(0.82, clamp01(float(it.get("w_frac", 0.80))))))
    win_h = int(round(H * min(0.74, clamp01(float(it.get("h_frac", 0.74))))))
    cx_scr = int(round(W * float((it.get("pos") or [0.50, 0.49])[0])))
    cy_scr = int(round(H * float((it.get("pos") or [0.50, 0.49])[1])))
    x0 = max(int(W * 0.05), min(W - win_w - int(W * 0.05), cx_scr - win_w // 2))
    y0 = max(int(H * 0.11), min(H - win_h - int(H * 0.11), cy_scr - win_h // 2))

    # Animate focus_from -> focus_to smoothly
    prog = ease_in_out_cubic(clamp01((t - t0) / max(0.1, until - t0)))
    ff = it.get("focus_from") or [0.50, 0.45, 1.05]
    ft = it.get("focus_to") or [0.50, 0.45, 1.55]
    # Clamp zoom/pan strictly so left/right/top text margins NEVER clip off-screen
    _is_rec = bool(it.get("is_reconstruction", False))
    _max_z = float(it.get("max_zoom", 1.08 if _is_rec else 1.18))
    fcx = max(0.46, min(0.54, lerp(float(ff[0]), float(ft[0]), prog)))
    fcy = max(0.44, min(0.56, lerp(float(ff[1]), float(ft[1]), prog)))
    fzoom = max(1.00, min(_max_z, lerp(float(ff[2]), float(ft[2]), prog)))

    raw_doc = _load_doc_image(abs_src)
    hls = it.get("highlights") or []
    rds = it.get("redactions") or []
    annotated = _apply_doc_annotations(raw_doc, hls, rds, t, t0)
    use_ck = ("doc_raw", abs_src) if (not hls and not rds) else None
    cropped = gpu_ken_burns(annotated, fcx, fcy, fzoom, win_w, win_h, cache_key=use_ck)

    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay, "RGBA")

    # Soft realistic drop shadow on editorial desk
    pad = int(round(12 * k))
    sh_off = int(round(16 * k))
    odraw.rounded_rectangle(
        [x0 - pad + sh_off, y0 - pad + sh_off, x0 + win_w + pad + sh_off, y0 + win_h + pad + sh_off],
        radius=int(round(10 * k)),
        fill=(0, 0, 0, int(135 * alpha)),
    )
    # Paper frame backing
    odraw.rounded_rectangle(
        [x0 - pad, y0 - pad, x0 + win_w + pad, y0 + win_h + pad],
        radius=int(round(8 * k)),
        fill=(243, 237, 224, int(250 * alpha)),
        outline=(195, 184, 164, int(230 * alpha)),
        width=max(2, int(round(2 * k))),
    )

    doc_rgba = cropped.convert("RGBA")
    if alpha < 0.999:
        r, g, b, a_ch = doc_rgba.split()
        a_ch = a_ch.point(lambda p: int(p * alpha))
        doc_rgba = Image.merge("RGBA", (r, g, b, a_ch))
    overlay.alpha_composite(doc_rgba, (x0, y0))

    # Optional document title header pill (top-left, clear of document text)
    doc_title = str(it.get("title") or "").strip()
    if doc_title:
        ftitle = resolve_style_font("mono_bold", int(round(24 * k)))
        tw = odraw.textlength(doc_title, font=ftitle)
        px, py = int(round(18 * k)), int(round(10 * k))
        bx0, by0 = x0, max(int(H * 0.04), y0 - int(round(52 * k)))
        odraw.rounded_rectangle(
            [bx0, by0, bx0 + int(tw) + px * 2, by0 + int(round(40 * k))],
            radius=int(round(6 * k)),
            fill=(14, 22, 33, int(235 * alpha)),
            outline=(229, 169, 60, int(210 * alpha)),
            width=max(1, int(round(2 * k))),
        )
        odraw.text((bx0 + px, by0 + py - int(round(2 * k))), doc_title, font=ftitle, fill=(241, 245, 249, int(255 * alpha)))

    # Optional rubber stamp (top-right inside safe border, never colliding with title)
    stamp = str(it.get("stamp") or "").strip()
    if stamp:
        st_t = float(it.get("stamp_at", t0 + 0.35))
        if t >= st_t:
            sp = ease_out_cubic(clamp01((t - st_t) / 0.25))
            fstamp = resolve_style_font("mono_bold", int(round(28 * k)))
            stw = int(odraw.textlength(stamp, font=fstamp))
            sw, sh_b = stw + int(round(36 * k)), int(round(48 * k))
            st_img = Image.new("RGBA", (sw + 16, sh_b + 16), (0, 0, 0, 0))
            sd = ImageDraw.Draw(st_img, "RGBA")
            s_col = (214, 69, 69, int(225 * alpha * sp))
            sd.rounded_rectangle([8, 8, sw + 8, sh_b + 8], radius=6, outline=s_col, width=max(3, int(round(3 * k))), fill=(214, 69, 69, int(26 * alpha * sp)))
            sd.text((8 + sw // 2, 8 + sh_b // 2), stamp, font=fstamp, fill=s_col, anchor="mm")
            rot = st_img.rotate(-8, expand=True, resample=Image.Resampling.BICUBIC)
            sx = x0 + win_w - rot.width - int(round(22 * k))
            sy = y0 + int(round(18 * k))
            overlay.alpha_composite(rot, (sx, sy))

    # Mandatory RECONSTRUCTION / ILLUSTRATION badge if non-original
    if bool(it.get("is_reconstruction", False)):
        rec_lbl = str(it.get("reconstruction_label") or "RECONSTRUCTION — EDITORIAL SUMMARY").upper()
        frec = resolve_style_font("mono_bold", int(round(23 * k)))
        rw = int(odraw.textlength(rec_lbl, font=frec)) + int(round(32 * k))
        rh = int(round(40 * k))
        # Persistent screen-space HUD pill inside 6% safe zone (bottom-left, aligned with SOURCE bar)
        rx = max(int(W * 0.06), x0)
        ry = min(H - rh - int(H * 0.055), y0 + win_h + int(round(16 * k)))
        odraw.rounded_rectangle([rx, ry, rx + rw, ry + rh], radius=6, fill=(185, 38, 38, int(245 * alpha)), outline=(255, 210, 210, int(190 * alpha)), width=2)
        odraw.text((rx + rw // 2, ry + rh // 2), rec_lbl, font=frec, fill=(255, 255, 255, int(255 * alpha)), anchor="mm")

    # Mobile-legible Source Lower-Third (bottom-right)
    src_lbl = str(it.get("source") or "").strip()
    if src_lbl:
        fsrc = resolve_style_font("sans_bold", int(round(24 * k)))
        txt = f"SOURCE: {src_lbl}" if not src_lbl.upper().startswith("SOURCE") else src_lbl
        sw = int(odraw.textlength(txt, font=fsrc)) + int(round(32 * k))
        sh_s = int(round(40 * k))
        sx0 = x0 + win_w - sw
        sy0 = min(H - sh_s - int(H * 0.04), y0 + win_h + int(round(14 * k)))
        odraw.rounded_rectangle([sx0, sy0, sx0 + sw, sy0 + sh_s], radius=6, fill=(14, 22, 33, int(235 * alpha)), outline=(229, 169, 60, int(190 * alpha)), width=2)
        odraw.text((sx0 + int(round(16 * k)), sy0 + sh_s // 2), txt, font=fsrc, fill=(241, 245, 249, int(250 * alpha)), anchor="lm")

    base_rgba = ctx.canvas.convert("RGBA")
    base_rgba.alpha_composite(overlay, (0, 0))
    ctx.canvas.paste(base_rgba.convert("RGB"), (0, 0))
