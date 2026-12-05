# -*- coding: utf-8 -*-
"""
plugins/vox_netflix_fx.py - Elemen Visual Khas Vox, Johnny Harris, & Netflix Documentary
======================================================================================
Menambahkan 7 elemen sinematik & editorial:
  1. donutChart       - Grafik donat animasi ala Vox (progressive arc + legenda)
  2. kineticQuote     - Tipografi kinetik kata-per-kata ala Johnny Harris / Vox
  3. redactionReveal  - Dokumen rahasia dengan sensor hitam yang tersibak otomatis
  4. splitScreen      - Perbandingan multi-panel (2-3 kolom/baris responsif 16:9 & 9:16)
  5. reconOverlay     - HUD satelit / pengintaian taktis ala Netflix Geopolitics
  6. netflixTitle     - Cold-open / judul bab sinematik dengan letterbox 2.39:1 & anamorphic flare
  7. audioWaveform    - Visualizer gelombang suara siaran / rekaman sadapan / narasi
"""
from __future__ import annotations
import logging

import math
import os
import re
from functools import lru_cache
from typing import Any, Dict, List, Tuple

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
logger = logging.getLogger(__name__)

_FONT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "fonts")
_FONT_MAP = {
    "serif_bold": "PlayfairDisplay-Bold.ttf",
    "serif_italic": "PlayfairDisplay-Italic.ttf",
    "sans_reg": "Inter-Regular.ttf",
    "sans_bold": "Inter-Bold.ttf",
    "mono_bold": "JetBrainsMono-Bold.ttf",
}


@lru_cache(maxsize=128)
def _vx_font(kind: str, size: int):
    size = max(8, int(round(size)))
    fname = _FONT_MAP.get(kind)
    if fname:
        fpath = os.path.join(_FONT_DIR, fname)
        if os.path.isfile(fpath):
            try:
                return ImageFont.truetype(fpath, size)
            except Exception as _exc:
                logger.warning("[_vx_font] gagal memuat font: %s", _exc)
                pass
    fallback = "serif" if "serif" in kind else ("mono" if "mono" in kind else "sans_bold")
    return get_font(fallback, size)


def _ease_val(it: Dict[str, Any], u: float, default: str = "easeoutexpo") -> float:
    ek = str(it.get("easing", default)).lower().replace("_", "").replace("-", "")
    fn = EASINGS.get(ek, ease_out)
    return float(fn(clamp01(u)))


def _resolve_pos(pos, W: int, H: int, default=(0.5, 0.5)) -> Tuple[float, float]:
    if isinstance(pos, (list, tuple)) and len(pos) >= 2:
        fx, fy = float(pos[0]), float(pos[1])
        return (fx * W if abs(fx) <= 1.5 else fx, fy * H if abs(fy) <= 1.5 else fy)
    return default[0] * W, default[1] * H


def _blit_layer(R, ctx, it: Dict[str, Any], img: Image.Image, px: float, py: float, t0: float, t: float, centered: bool = True) -> None:
    spr = Sprite(img, 0)
    cx, cy = R.par_xy(it, px, py, t0, t)
    ox = cx - spr.w / 2.0 if centered else cx
    oy = cy - spr.h / 2.0 if centered else cy
    blit(ctx.canvas, spr, ox, oy, 1.0, 1.0)


# ==============================================================================
# 1. DONUT CHART (Gaya Vox)
# ==============================================================================
@register_element(
    "donutChart",
    z_index=75,
    sfx="tick",
    doc="Grafik donat animasi ala Vox dengan sweep progresif, persentase, dan legenda.",
    schema={
        "title": "Judul grafik",
        "center_label": "Teks di tengah donat (mis. '100%')",
        "center_sub": "Subteks di tengah donat",
        "slices": "[{'label': 'Tiongkok', 'value': 68, 'color': '#E63946'}, ...]",
        "pos": "[fx, fy] posisi tengah kartu (default [0.5, 0.5])",
        "radius": "radius luar dalam piksel (default otomatis)",
        "dur": "durasi animasi sweep (detik, default 1.1)",
    },
)
def draw_donut_chart(R, ctx, it):
    t = ctx.t
    t0 = get_t(it, ctx.scene.get("start", 0.0))
    until = get_until(it, ctx.send)
    if t < t0 or t >= until:
        return

    a_env = env(t, t0, until, 0.28, 0.25) * float(it.get("opacity", 1.0))
    if a_env <= 0.01:
        return

    slices = it.get("slices")
    if not slices and "value" in it:
        _v = max(0.0, min(100.0, float(it.get("value", 50.0))))
        _lbl = str(it.get("label", "DATA"))
        _acc = str(it.get("accent", "#F4B942"))
        slices = [
            {"label": _lbl, "value": _v, "color": _acc},
            {"label": "Lainnya", "value": round(max(0.0, 100.0 - _v), 1), "color": "#475569"},
        ]
    if not slices:
        slices = [
            {"label": "Sektor A", "value": 55, "color": "#F4B942"},
            {"label": "Sektor B", "value": 30, "color": "#3A86FF"},
            {"label": "Lainnya", "value": 15, "color": "#64748B"},
        ]
    total = sum(max(0.0, float(s.get("value", 0))) for s in slices) or 1.0

    is_portrait = R.H > R.W
    rad = int(it.get("radius", min(R.W, R.H) * (0.17 if is_portrait else 0.19)))
    card_w = int(it.get("w", min(R.W - 80, rad * 2 + (120 if is_portrait else 380))))
    card_h = int(it.get("h", (rad * 2 + 230) if is_portrait else max(rad * 2 + 120, 340)))

    img = Image.new("RGBA", (card_w, card_h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img, "RGBA")

    # Panel editorial gelap
    bg_col = col(it.get("bg_color", "#0F172A"))[:3] + (int(232 * a_env),)
    border_col = col(it.get("border_color", "#334155"))[:3] + (int(190 * a_env),)
    d.rounded_rectangle([0, 0, card_w - 1, card_h - 1], radius=18, fill=bg_col, outline=border_col, width=2)

    title = str(it.get("title", "")).strip()
    f_title = _vx_font("sans_bold", max(18, int(rad * 0.16)))
    f_leg = _vx_font("sans_reg", max(14, int(rad * 0.115)))
    f_pct = _vx_font("mono_bold", max(14, int(rad * 0.115)))
    f_center = _vx_font("mono_bold", max(22, int(rad * 0.25)))
    f_csub = _vx_font("sans_reg", max(12, int(rad * 0.095)))

    top_pad = 22
    if title:
        d.text((28, top_pad), title, font=f_title, fill=(248, 250, 252, int(255 * a_env)))
        top_pad += int(rad * 0.26)

    if is_portrait:
        cx, cy = card_w // 2, top_pad + rad + 10
    else:
        cx, cy = 36 + rad, top_pad + (card_h - top_pad - 20) // 2

    # Ring track
    thickness = max(18, int(rad * 0.32))
    bbox = [cx - rad, cy - rad, cx + rad, cy + rad]
    d.arc(bbox, start=0, end=360, fill=(30, 41, 59, int(220 * a_env)), width=thickness)

    dur = max(0.25, float(it.get("dur", 1.1)))
    sweep_p = _ease_val(it, (t - t0) / dur)
    max_angle = 360.0 * sweep_p

    cur_ang = -90.0
    gap = 2.2 if len(slices) > 1 else 0.0
    for s in slices:
        val = max(0.0, float(s.get("value", 0)))
        ang = (val / total) * 360.0
        drawn_end = min(cur_ang + ang - gap, -90.0 + max_angle)
        if drawn_end > cur_ang + 0.5:
            sc = col(s.get("color", "#F4B942"))[:3] + (int(250 * a_env),)
            d.arc(bbox, start=cur_ang, end=drawn_end, fill=sc, width=thickness)
        cur_ang += ang

    # Center text
    c_lbl = str(it.get("center_label", f"{int(round(total))}" if total != 100 else "100%"))
    c_sub = str(it.get("center_sub", "TOTAL"))
    tb = d.textbbox((0, 0), c_lbl, font=f_center)
    d.text((cx - (tb[2] - tb[0]) / 2, cy - (tb[3] - tb[1]) * 0.65), c_lbl, font=f_center, fill=(255, 255, 255, int(255 * a_env)))
    if c_sub:
        sb = d.textbbox((0, 0), c_sub, font=f_csub)
        d.text((cx - (sb[2] - sb[0]) / 2, cy + (tb[3] - tb[1]) * 0.25), c_sub, font=f_csub, fill=(148, 163, 184, int(230 * a_env)))

    # Legend
    if is_portrait:
        lx, ly = 32, cy + rad + 26
    else:
        lx, ly = cx + rad + 36, top_pad + 18

    row_h = max(28, int(rad * 0.21))
    for i, s in enumerate(slices):
        ry = ly + i * row_h
        if ry + row_h > card_h - 10:
            break
        sc = col(s.get("color", "#F4B942"))[:3] + (int(255 * a_env),)
        d.rounded_rectangle([lx, ry + 4, lx + 14, ry + 18], radius=3, fill=sc)
        lbl = str(s.get("label", f"Item {i+1}"))
        pct = (max(0.0, float(s.get("value", 0))) / total) * 100.0
        d.text((lx + 24, ry + 1), lbl, font=f_leg, fill=(226, 232, 240, int(245 * a_env)))
        ptxt = f"{pct:.1f}%"
        pb = d.textbbox((0, 0), ptxt, font=f_pct)
        d.text((card_w - 28 - (pb[2] - pb[0]), ry + 1), ptxt, font=f_pct, fill=(248, 250, 252, int(255 * a_env)))

    px, py = _resolve_pos(it.get("pos"), R.W, R.H, (0.5, 0.5))
    _blit_layer(R, ctx, it, img, px, py, t0, t, centered=True)


# ==============================================================================
# 2. KINETIC QUOTE (Tipografi Kinetik Kata-per-Kata ala Johnny Harris / Vox)
# ==============================================================================
@register_element(
    "kineticQuote",
    z_index=78,
    sfx="typewriter",
    doc="Tipografi kinetik kata-per-kata dengan *sorotan stabilo* dan ~garis bawah~.",
    schema={
        "text": "Kalimat dengan *highlight* atau ~underline~",
        "pos": "[fx, fy] posisi pusat (default [0.5, 0.48])",
        "size": "ukuran font (default 54)",
        "word_interval": "jeda antar kata dalam detik (default 0.11)",
        "card": "true/false panel gelap di belakang teks (default true)",
        "accent": "warna stabilo (default #FFE047)",
    },
)
def draw_kinetic_quote(R, ctx, it):
    t = ctx.t
    t0 = get_t(it, ctx.scene.get("start", 0.0))
    until = get_until(it, ctx.send)
    if t < t0 or t >= until:
        return

    a_env = env(t, t0, until, 0.18, 0.25) * float(it.get("opacity", 1.0))
    if a_env <= 0.01:
        return

    raw_text = str(it.get("text", "")).strip()
    if not raw_text:
        return

    f_size = int(it.get("size", 46 if R.H > R.W else 54))
    font = _vx_font("serif_bold" if it.get("serif", False) else "sans_bold", f_size)
    max_w = int(it.get("max_w", R.W * (0.86 if R.H > R.W else 0.72)))

    # Parse tokens for *highlight* and ~underline~
    tokens: List[Tuple[str, bool, bool]] = []
    for raw_w in raw_text.split():
        is_hl = raw_w.startswith("*") and raw_w.endswith("*") and len(raw_w) > 2
        is_ul = raw_w.startswith("~") and raw_w.endswith("~") and len(raw_w) > 2
        clean = raw_w.strip("*~")
        tokens.append((clean, is_hl, is_ul))

    space_w = font.getlength(" ")
    lines: List[List[Tuple[str, bool, bool, float, float, int]]] = []
    cur: List[Tuple[str, bool, bool, float, float, int]] = []
    cx = 0.0
    for idx, (w_txt, is_hl, is_ul) in enumerate(tokens):
        ww = font.getlength(w_txt)
        if cur and (cx + space_w + ww) > max_w:
            lines.append(cur)
            cur = [(w_txt, is_hl, is_ul, 0.0, ww, idx)]
            cx = ww
        else:
            if cur:
                cx += space_w
            cur.append((w_txt, is_hl, is_ul, cx, ww, idx))
            cx += ww
    if cur:
        lines.append(cur)

    line_h = int(f_size * 1.38)
    pad_x, pad_y = 38, 28
    box_w = min(max_w + pad_x * 2, R.W - 40)
    box_h = len(lines) * line_h + pad_y * 2

    img = Image.new("RGBA", (int(box_w), int(box_h)), (0, 0, 0, 0))
    d = ImageDraw.Draw(img, "RGBA")

    if it.get("card", True):
        bg_c = col(it.get("bg_color", "#0B1120"))[:3] + (int(210 * a_env),)
        d.rounded_rectangle([0, 0, box_w - 1, box_h - 1], radius=16, fill=bg_c, outline=(255, 255, 255, int(28 * a_env)), width=1)

    accent = col(it.get("accent", "#FFE047"))[:3]
    ul_col = col(it.get("underline_color", "#E63946"))[:3]
    step = float(it.get("word_interval", 0.11))

    for li, line in enumerate(lines):
        line_w = line[-1][3] + line[-1][4] if line else 0.0
        start_x = (box_w - line_w) / 2.0
        base_y = pad_y + li * line_h
        for w_txt, is_hl, is_ul, wx, ww, idx in line:
            wt = t0 + idx * step
            if t < wt:
                continue
            wp = _ease_val(it, (t - wt) / 0.22, "easeoutback")
            dy = (1.0 - wp) * 14.0
            wa = clamp01((t - wt) / 0.12) * a_env
            x0 = start_x + wx
            y0 = base_y + dy

            if is_hl:
                hl_w = ww * clamp01((t - wt) / 0.24)
                d.rounded_rectangle(
                    [x0 - 5, y0 + 2, x0 + hl_w + 5, y0 + f_size * 1.12],
                    radius=4,
                    fill=accent + (int(230 * wa),),
                )
                txt_fill = (15, 23, 42, int(255 * wa))
            else:
                txt_fill = (248, 250, 252, int(255 * wa))

            d.text((x0, y0), w_txt, font=font, fill=txt_fill)

            if is_ul:
                ul_w = ww * clamp01((t - wt) / 0.24)
                uy = y0 + f_size * 1.16
                d.line([(x0, uy), (x0 + ul_w, uy)], fill=ul_col + (int(240 * wa),), width=max(3, f_size // 12))

    px, py = _resolve_pos(it.get("pos"), R.W, R.H, (0.5, 0.48))
    _blit_layer(R, ctx, it, img, px, py, t0, t, centered=True)


# ==============================================================================
# 3. REDACTION REVEAL (Dokumen Rahasia / CIA Declassified ala Vox & Johnny Harris)
# ==============================================================================
@register_element(
    "redactionReveal",
    z_index=77,
    sfx="paper",
    doc="Kartu dokumen rahasia dengan bar sensor hitam yang tersibak pada waktu tertentu.",
    schema={
        "header": "Label klasifikasi (mis. 'DECLASSIFIED // CIA-1973')",
        "lines": "Daftar baris teks; apit bagian rahasia dengan [teks rahasia]",
        "reveal_at": "detik absolut saat sensor terbuka (default t + 1.2)",
        "pos": "[fx, fy] posisi (default [0.5, 0.5])",
        "w": "lebar kartu (default 740)",
    },
)
def draw_redaction_reveal(R, ctx, it):
    t = ctx.t
    t0 = get_t(it, ctx.scene.get("start", 0.0))
    until = get_until(it, ctx.send)
    if t < t0 or t >= until:
        return

    a_env = env(t, t0, until, 0.25, 0.25) * float(it.get("opacity", 1.0))
    if a_env <= 0.01:
        return

    card_w = int(it.get("w", min(R.W - 80, 740)))
    raw_in = it.get("lines")
    if not raw_in and it.get("text"):
        raw_in = [str(it.get("text"))]
    if not raw_in:
        raw_in = ["Operation [CLASSIFIED] approved in [1973]."]
    header = str(it.get("header", "TOP SECRET // DECLASSIFIED")).upper()
    reveal_at = float(it.get("reveal_at", t0 + 1.1))
    rev_p = _ease_val(it, (t - reveal_at) / 0.55, "easeoutcubic") if t >= reveal_at else 0.0

    f_hdr = _vx_font("mono_bold", 16)
    f_body = _vx_font("mono_bold", 22 if R.H > R.W else 24)
    line_h = 38
    pad_x, pad_y = 32, 26
    max_text_w = max(200, card_w - pad_x * 2)

    # Word-wrap otomatis sambil mempertahankan blok sensor [teks]
    lines_in = []
    for _rl in raw_in:
        _tokens = []
        for _seg in re.split(r"(\[[^\]]+\])", str(_rl)):
            if not _seg:
                continue
            if _seg.startswith("[") and _seg.endswith("]"):
                _tokens.append(_seg)
            else:
                _tokens.extend(re.findall(r"\S+\s*|\s+", _seg))
        _cur = ""
        _cur_w = 0.0
        for _tok in _tokens:
            _clean = _tok[1:-1] if (_tok.startswith("[") and _tok.endswith("]")) else _tok
            _tw = f_body.getlength(_clean)
            if _cur and (_cur_w + _tw > max_text_w):
                lines_in.append(_cur.rstrip())
                _cur = _tok.lstrip()
                _cur_w = f_body.getlength(_cur[1:-1] if (_cur.startswith("[") and _cur.endswith("]")) else _cur)
            else:
                _cur += _tok
                _cur_w += _tw
        if _cur.strip():
            lines_in.append(_cur.rstrip())
    if not lines_in:
        lines_in = ["Operation [CLASSIFIED] approved in [1973]."]

    card_h = pad_y * 2 + 44 + len(lines_in) * line_h

    # Kertas arsip hangat
    img = Image.new("RGBA", (card_w, card_h), (242, 236, 222, int(248 * a_env)))
    d = ImageDraw.Draw(img, "RGBA")
    d.rectangle([0, 0, card_w - 1, card_h - 1], outline=(160, 148, 128, int(220 * a_env)), width=2)

    # Header bar + stamp
    d.text((pad_x, pad_y), header, font=f_hdr, fill=(185, 28, 28, int(240 * a_env)))
    d.line([(pad_x, pad_y + 26), (card_w - pad_x, pad_y + 26)], fill=(40, 40, 40, int(120 * a_env)), width=2)

    y = pad_y + 42
    for raw_line in lines_in:
        # Split on [secret]
        parts = re.split(r"(\[[^\]]+\])", str(raw_line))
        x = float(pad_x)
        for part in parts:
            if not part:
                continue
            is_secret = part.startswith("[") and part.endswith("]")
            txt = part[1:-1] if is_secret else part
            tw = f_body.getlength(txt)
            if is_secret:
                # Stabilo kuning di bawah teks saat terbuka
                if rev_p > 0.05:
                    d.rectangle([x - 2, y + 1, x + tw * rev_p + 2, y + 28], fill=(254, 240, 138, int(235 * a_env)))
                d.text((x, y), txt, font=f_body, fill=(20, 20, 20, int(255 * a_env)))
                # Bar sensor hitam yang bergeser ke kanan
                bar_left = x + (tw + 4) * rev_p
                bar_right = x + tw + 4
                if bar_right > bar_left + 1:
                    d.rectangle([bar_left, y, bar_right, y + 29], fill=(15, 15, 18, int(252 * a_env)))
            else:
                d.text((x, y), txt, font=f_body, fill=(30, 30, 34, int(250 * a_env)))
            x += tw
        y += line_h

    px, py = _resolve_pos(it.get("pos"), R.W, R.H, (0.5, 0.5))
    _blit_layer(R, ctx, it, img, px, py, t0, t, centered=True)


# ==============================================================================
# 4. SPLIT SCREEN (Perbandingan 2-3 Panel ala Netflix & Vox)
# ==============================================================================
@register_element(
    "splitScreen",
    z_index=66,
    sfx="whoosh",
    doc="Perbandingan layar terbelah 2-3 panel (horizontal di 16:9, vertikal di 9:16).",
    schema={
        "panels": "[{'label': '1990', 'sub': 'Sebelum reklamasi', 'color': '#1E293B', 'accent': '#3A86FF', 'value': '12%'}, ...]",
        "divider_color": "warna garis pemisah (default #FFFFFF)",
    },
)
def draw_split_screen(R, ctx, it):
    t = ctx.t
    t0 = get_t(it, ctx.scene.get("start", 0.0))
    until = get_until(it, ctx.send)
    if t < t0 or t >= until:
        return

    a_env = env(t, t0, until, 0.25, 0.25) * float(it.get("opacity", 1.0))
    if a_env <= 0.01:
        return

    panels = it.get("panels") or [
        {"label": "SEBELUM", "sub": "Kondisi awal", "color": "#1E293B", "accent": "#3A86FF"},
        {"label": "SESUDAH", "sub": "Perubahan drastis", "color": "#2B192E", "accent": "#E63946"},
    ]
    n = max(2, min(4, len(panels)))
    panels = panels[:n]

    wipe_p = _ease_val(it, (t - t0) / 0.55, "easeoutexpo")
    is_portrait = R.H > R.W

    img = Image.new("RGBA", (R.W, R.H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img, "RGBA")
    f_lbl = _vx_font("sans_bold", 34 if is_portrait else 44)
    f_sub = _vx_font("sans_reg", 20 if is_portrait else 24)
    f_val = _vx_font("mono_bold", 48 if is_portrait else 64)

    for i, p in enumerate(panels):
        # Stagger each panel slightly
        local_p = _ease_val(it, (t - (t0 + i * 0.12)) / 0.50, "easeoutexpo")
        if local_p <= 0.01:
            continue
        pcol = col(p.get("color", "#1E293B"))[:3] + (int(220 * a_env * local_p),)
        ac = col(p.get("accent", "#F4B942"))[:3] + (int(255 * a_env),)

        if is_portrait:
            ph = R.H / n
            x0, y0 = 0, int(i * ph)
            x1, y1 = int(R.W * local_p), int((i + 1) * ph)
        else:
            pw = R.W / n
            x0, y0 = int(i * pw), 0
            x1, y1 = int((i + 1) * pw), int(R.H * local_p)

        d.rectangle([x0, y0, x1, y1], fill=pcol)
        # Top accent strip
        d.rectangle([x0, y0, min(x1, x0 + (R.W if is_portrait else int(R.W / n))), y0 + 8], fill=ac)

        cx = (x0 + x1) / 2.0
        cy = (y0 + y1) / 2.0
        lbl = str(p.get("label", f"PANEL {i+1}"))
        lb = d.textbbox((0, 0), lbl, font=f_lbl)
        d.text((cx - (lb[2] - lb[0]) / 2, cy - 42), lbl, font=f_lbl, fill=(248, 250, 252, int(255 * a_env * local_p)))

        if p.get("value"):
            val = str(p["value"])
            vb = d.textbbox((0, 0), val, font=f_val)
            d.text((cx - (vb[2] - vb[0]) / 2, cy - 115), val, font=f_val, fill=ac)

        if p.get("sub"):
            sub = str(p["sub"])
            sb = d.textbbox((0, 0), sub, font=f_sub)
            d.text((cx - (sb[2] - sb[0]) / 2, cy + 16), sub, font=f_sub, fill=(203, 213, 225, int(235 * a_env * local_p)))

    # Divider lines
    div_c = col(it.get("divider_color", "#FFFFFF"))[:3] + (int(210 * a_env * wipe_p),)
    for i in range(1, n):
        if is_portrait:
            yy = int(i * (R.H / n))
            d.line([(0, yy), (int(R.W * wipe_p), yy)], fill=div_c, width=4)
        else:
            xx = int(i * (R.W / n))
            d.line([(xx, 0), (xx, int(R.H * wipe_p))], fill=div_c, width=4)

    sp = Sprite(img, 0)
    blit(ctx.canvas, sp, 0.0, 0.0, 1.0, 1.0)


# ==============================================================================
# 5. RECON OVERLAY (HUD Satelit / Pengintaian ala Netflix Geopolitics)
# ==============================================================================
@register_element(
    "reconOverlay",
    z_index=87,
    sfx="tick",
    doc="HUD taktis satelit: sudut reticle, garis pindai, indikator REC, dan telemetri koordinat.",
    schema={
        "label": "Label misi (default 'SAT-RECON // LIVE FEED')",
        "target": "[fx, fy] posisi crosshair lock-on (default [0.5, 0.5])",
        "coords": "teks koordinat opsional (default '01°17'N 103°51'E')",
        "accent": "warna HUD (default #55D6C2)",
    },
)
def draw_recon_overlay(R, ctx, it):
    t = ctx.t
    t0 = get_t(it, ctx.scene.get("start", 0.0))
    until = get_until(it, ctx.send)
    if t < t0 or t >= until:
        return

    a_env = env(t, t0, until, 0.25, 0.25) * float(it.get("opacity", 1.0))
    if a_env <= 0.01:
        return

    accent = col(it.get("accent", "#55D6C2"))[:3]
    img = Image.new("RGBA", (R.W, R.H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img, "RGBA")

    # Corner brackets
    m = 36
    blen = 34
    bc = accent + (int(200 * a_env),)
    corners = [
        [(m, m + blen), (m, m), (m + blen, m)],
        [(R.W - m - blen, m), (R.W - m, m), (R.W - m, m + blen)],
        [(m, R.H - m - blen), (m, R.H - m), (m + blen, R.H - m)],
        [(R.W - m - blen, R.H - m), (R.W - m, R.H - m), (R.W - m, R.H - m - blen)],
    ]
    for pts in corners:
        d.line(pts, fill=bc, width=3)

    # Horizontal scanline
    scan_y = int(((t * 0.22) % 1.0) * R.H)
    d.line([(0, scan_y), (R.W, scan_y)], fill=accent + (int(70 * a_env),), width=2)

    # Crosshair lock-on
    tx, ty = _resolve_pos(it.get("target"), R.W, R.H, (0.5, 0.5))
    pulse = 1.0 + 0.14 * math.sin(t * 5.0)
    rr = int(34 * pulse)
    d.ellipse([tx - rr, ty - rr, tx + rr, ty + rr], outline=accent + (int(210 * a_env),), width=2)
    d.line([(tx - rr - 14, ty), (tx - 10, ty)], fill=bc, width=2)
    d.line([(tx + 10, ty), (tx + rr + 14, ty)], fill=bc, width=2)
    d.line([(tx, ty - rr - 14), (tx, ty - 10)], fill=bc, width=2)
    d.line([(tx, ty + 10), (tx, ty + rr + 14)], fill=bc, width=2)

    # Top-left REC + label
    f_hud = _vx_font("mono_bold", 16)
    blink = (int(t * 2.0) % 2) == 0
    if blink:
        d.ellipse([m + 14, m + 14, m + 26, m + 26], fill=(239, 68, 68, int(240 * a_env)))
    lbl = str(it.get("label", "SAT-RECON // LIVE FEED"))
    d.text((m + 34, m + 10), lbl, font=f_hud, fill=accent + (int(235 * a_env),))

    coords = str(it.get("coords", f"T+{t:05.2f}s // LOCKED"))
    d.text((m + 14, R.H - m - 30), coords, font=f_hud, fill=accent + (int(215 * a_env),))

    sp = Sprite(img, 0)
    blit(ctx.canvas, sp, 0.0, 0.0, 1.0, 1.0)


# ==============================================================================
# 6. NETFLIX TITLE (Cold-Open / Chapter Title Sinematik + Letterbox 2.39:1)
# ==============================================================================
@register_element(
    "netflixTitle",
    z_index=96,
    sfx="braam",
    doc="Judul bab/pembuka sinematik ala Netflix dengan letterbox 2.39:1 & anamorphic flare.",
    schema={
        "eyebrow": "Teks kecil atas (mis. 'EPISODE 01')",
        "title": "Judul utama besar",
        "subtitle": "Subjudul singkat",
        "accent": "warna flare & aksen (default #E50914)",
        "letterbox": "true/false bilah sinematik atas-bawah (default true)",
    },
)
def draw_netflix_title(R, ctx, it):
    t = ctx.t
    t0 = get_t(it, ctx.scene.get("start", 0.0))
    until = get_until(it, ctx.send)
    if t < t0 or t >= until:
        return

    a_env = env(t, t0, until, 0.45, 0.45) * float(it.get("opacity", 1.0))
    if a_env <= 0.01:
        return

    img = Image.new("RGBA", (R.W, R.H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img, "RGBA")

    # Subtle dark scrim
    d.rectangle([0, 0, R.W, R.H], fill=(4, 6, 12, int(135 * a_env)))

    # Letterbox bars (2.39:1 on 16:9)
    if it.get("letterbox", True) and R.W > R.H:
        bar_h = int(R.H * 0.115 * _ease_val(it, (t - t0) / 0.55))
        d.rectangle([0, 0, R.W, bar_h], fill=(0, 0, 0, int(250 * a_env)))
        d.rectangle([0, R.H - bar_h, R.W, R.H], fill=(0, 0, 0, int(250 * a_env)))

    accent = col(it.get("accent", "#E50914"))[:3]
    prog = clamp01((t - t0) / max(0.5, until - t0))
    scale_push = 1.0 + 0.035 * prog

    eyebrow = str(it.get("eyebrow", "")).upper()
    title = str(it.get("title", "UNTITLED")).upper()
    subtitle = str(it.get("subtitle", ""))

    f_eye = _vx_font("mono_bold", max(14, int(18 * scale_push)))
    f_tit = _vx_font("serif_bold", max(36, int((52 if R.H > R.W else 78) * scale_push)))
    f_sub = _vx_font("sans_reg", max(16, int(24 * scale_push)))

    cx, cy = R.W / 2.0, R.H / 2.0
    if eyebrow:
        eb = d.textbbox((0, 0), eyebrow, font=f_eye)
        d.text((cx - (eb[2] - eb[0]) / 2, cy - 92), eyebrow, font=f_eye, fill=accent + (int(240 * a_env),))

    # Anamorphic flare streak
    flare_w = int(R.W * 0.62 * _ease_val(it, (t - t0) / 0.70))
    d.line([(cx - flare_w / 2, cy - 48), (cx + flare_w / 2, cy - 48)], fill=accent + (int(190 * a_env),), width=3)

    tb = d.textbbox((0, 0), title, font=f_tit)
    d.text((cx - (tb[2] - tb[0]) / 2, cy - 32), title, font=f_tit, fill=(255, 255, 255, int(255 * a_env)))

    if subtitle:
        sb = d.textbbox((0, 0), subtitle, font=f_sub)
        d.text((cx - (sb[2] - sb[0]) / 2, cy + 58), subtitle, font=f_sub, fill=(203, 213, 225, int(225 * a_env)))

    sp = Sprite(img, 0)
    blit(ctx.canvas, sp, 0.0, 0.0, 1.0, 1.0)


# ==============================================================================
# 7. AUDIO WAVEFORM (Visualizer Rekaman / Intercept / VO ala Netflix & Vox)
# ==============================================================================
@register_element(
    "audioWaveform",
    z_index=73,
    sfx="tick",
    doc="Visualizer gelombang suara animasi untuk rekaman wawancara, sadapan, atau narasi.",
    schema={
        "speaker": "Nama pembicara / sumber rekaman",
        "badge": "Label status (default 'AUDIO TRANSCRIPT')",
        "pos": "[fx, fy] posisi kartu (default [0.5, 0.78])",
        "w": "lebar kartu (default 620)",
        "accent": "warna bar gelombang (default #55D6C2)",
    },
)
def draw_audio_waveform(R, ctx, it):
    t = ctx.t
    t0 = get_t(it, ctx.scene.get("start", 0.0))
    until = get_until(it, ctx.send)
    if t < t0 or t >= until:
        return

    a_env = env(t, t0, until, 0.22, 0.22) * float(it.get("opacity", 1.0))
    if a_env <= 0.01:
        return

    card_w = int(it.get("w", min(R.W - 80, 620)))
    card_h = int(it.get("h", 124))
    accent = col(it.get("accent", "#55D6C2"))[:3]

    img = Image.new("RGBA", (card_w, card_h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img, "RGBA")
    d.rounded_rectangle(
        [0, 0, card_w - 1, card_h - 1],
        radius=14,
        fill=(15, 23, 42, int(226 * a_env)),
        outline=accent + (int(140 * a_env),),
        width=2,
    )

    f_badge = _vx_font("mono_bold", 13)
    f_spk = _vx_font("sans_bold", 18)
    badge = str(it.get("badge", "AUDIO INTERCEPT")).upper()
    speaker = str(it.get("speaker", "NARASUMBER"))

    d.text((22, 14), badge, font=f_badge, fill=accent + (int(235 * a_env),))
    d.text((22, 34), speaker, font=f_spk, fill=(248, 250, 252, int(250 * a_env)))
    d.text((card_w - 96, 14), f"{max(0.0, t - t0):05.2f}s", font=f_badge, fill=(148, 163, 184, int(220 * a_env)))

    # Waveform bars
    n_bars = 44
    bar_area_x = 22
    bar_area_w = card_w - 44
    bw = max(3, int(bar_area_w / (n_bars * 1.65)))
    step_x = bar_area_w / float(n_bars)
    base_y = card_h - 32
    for i in range(n_bars):
        # Deterministic multi-harmonic wave
        amp = (
            0.45
            + 0.35 * math.sin(t * 11.0 + i * 0.55)
            + 0.20 * math.cos(t * 17.0 - i * 0.9)
        )
        env_shape = math.sin(math.pi * (i + 0.5) / n_bars)
        bh = max(4, int(26 * abs(amp) * (0.45 + 0.55 * env_shape)))
        bx = int(bar_area_x + i * step_x)
        d.rounded_rectangle(
            [bx, base_y - bh, bx + bw, base_y + bh // 2],
            radius=2,
            fill=accent + (int(235 * a_env),),
        )

    px, py = _resolve_pos(it.get("pos"), R.W, R.H, (0.5, 0.78))
    _blit_layer(R, ctx, it, img, px, py, t0, t, centered=True)
