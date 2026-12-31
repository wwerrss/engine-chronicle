# -*- coding: utf-8 -*-
"""
plugins/docu_pro_v4.py - Paket Elemen Dokumenter V4 (Johnny Harris / Vox / NatGeo)
Otomatis dimuat oleh render.py tanpa mengubah inti renderer.
"""
from __future__ import annotations
import logging

import math
import os
import re
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from render import (
    EASINGS, Sprite, blit, clamp01, col, ease_out, env,
    get_font, get_t, get_until, lerp, register_element,
)
logger = logging.getLogger(__name__)

_FONT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "fonts")

_FONT_MAP = {
    "serif_bold":   "PlayfairDisplay-Bold.ttf",
    "serif_italic": "PlayfairDisplay-Italic.ttf",
    "sans_reg":     "Inter-Regular.ttf",
    "sans_bold":    "Inter-Bold.ttf",
    "mono_bold":    "JetBrainsMono-Bold.ttf",
}


@lru_cache(maxsize=128)
def _doc_font(kind: str, size: int):
    size = max(8, int(round(size)))
    fname = _FONT_MAP.get(kind)
    if fname:
        fpath = os.path.join(_FONT_DIR, fname)
        if os.path.isfile(fpath):
            try:
                return ImageFont.truetype(fpath, size)
            except Exception as _exc:
                logger.warning("[_doc_font] gagal memuat font: %s", _exc)
                pass
    fallback = "serif" if "serif" in kind else ("mono" if "mono" in kind else "sans_bold")
    return get_font(fallback, size)


def _ease_expo(u: float) -> float:
    u = clamp01(u)
    return 1.0 if u >= 1.0 else 1.0 - (2.0 ** (-10.0 * u))


def _wrap_marked(text: str, font, max_w: float):
    """Bungkus teks menjadi baris token [(word, is_hl, x, w), ...] dengan tanda *...*."""
    lines = []
    space_w = font.getlength(" ")
    for para in str(text).split("\n"):
        tokens = []
        for idx, part in enumerate(para.split("*")):
            is_hl = (idx % 2 == 1)
            for word in re.findall(r"\S+", part):
                tokens.append((word, is_hl))
        if not tokens:
            lines.append([])
            continue
        cur, x = [], 0.0
        for word, is_hl in tokens:
            ww = font.getlength(word)
            if cur and (x + space_w + ww) > max_w:
                lines.append(cur)
                cur, x = [(word, is_hl, 0.0, ww)], ww
            else:
                if cur:
                    x += space_w
                cur.append((word, is_hl, x, ww))
                x += ww
        if cur:
            lines.append(cur)
    return lines


def _paper_texture(w: int, h: int, base_rgb=(244, 238, 226), seed: int = 7) -> Image.Image:
    rng = np.random.default_rng(seed)
    grain = rng.normal(0.0, 5.5, size=(h, w, 1)).astype(np.float32)
    base = np.array(base_rgb, dtype=np.float32)[None, None, :]
    # Sedikit gelapkan tepi kertas
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    edge = np.maximum(np.abs((xx / max(1, w) - 0.5) * 2), np.abs((yy / max(1, h) - 0.5) * 2))
    shade = np.clip((edge - 0.72) / 0.28, 0.0, 1.0)[..., None] * 18.0
    arr = np.clip(base + grain - shade, 0, 255).astype(np.uint8)
    im = Image.fromarray(arr).convert("RGBA")
    return im


# ==============================================================================
# 1. NEWS CLIP + ANIMASI STABILO + POSTERIZE TIME (GAYA JOHNNY HARRIS)
# ==============================================================================
@register_element(
    "newsClip",
    z_index=76,
    sfx="paper",
    doc="Kliping koran/arsip editorial dengan sapuan stabilo pada teks *berbintang* & efek posterize time (10 FPS).",
    schema={
        "source": "nama media/arsip (mis. 'THE GEOPOLITICS ARCHIVE')",
        "date": "tanggal arsip (mis. '14 MAR 2024')",
        "headline": "judul berita utama",
        "body": "kutipan isi berita; kata dalam *...* disapu stabilo animatif",
        "pos": "[fx, fy] posisi layar (0.5, 0.5)",
        "w": "lebar kartu px (640)",
        "tilt": "kemiringan dasar derajat (-2.5)",
        "hl_color": "warna stabilo (#FFE047)",
        "hl_delay": "jeda mulai sapuan stabilo dalam detik (0.45)",
        "hl_dur": "durasi sapuan stabilo dalam detik (0.9)",
        "posterize_fps": "laju frame stop-motion analog (10; 0 untuk mulus)",
    },
    example={
        "t": 0.5, "source": "THE MARITIME DISPATCH", "date": "19 OKT 2025",
        "headline": "Jalur Dagang Baru Mengubah Peta Kekuatan",
        "body": "Lebih dari *60 persen pasokan energi global* melewati tiga selat sempit ini.",
        "pos": [0.32, 0.54], "w": 620, "tilt": -2.2
    },
)
def draw_news_clip(R, ctx, it):
    canvas, t = ctx.canvas, ctx.t
    t0, until = get_t(it), get_until(it, ctx.send)
    a = env(t, t0, until, 0.22, 0.30)
    if a <= 0:
        return

    k = R.k
    pfps = float(it.get("posterize_fps", 10.0))
    t_eff = (math.floor(t * pfps) / pfps) if pfps > 0 else t
    step_idx = int(math.floor(t * pfps)) if pfps > 0 else 0

    w = int(float(it.get("w", 640)) * k)
    pad = int(34 * k)
    inner_w = w - 2 * pad
    tilt = float(it.get("tilt", -2.2))
    hl_rgb = col(it.get("hl_color"), (255, 224, 71))
    paper_rgb = col(it.get("paper_color"), (245, 239, 227))

    f_meta = _doc_font("mono_bold", int(16 * k))
    f_head = _doc_font("serif_bold", int(34 * k))
    f_body = _doc_font("sans_reg", int(23 * k))

    source = str(it.get("source", "ARCHIVAL REPORT")).upper()
    date_str = str(it.get("date", "")).upper()
    headline = str(it.get("headline", ""))
    body = str(it.get("body", ""))

    head_lines = _wrap_marked(headline, f_head, inner_w) if headline else []
    body_lines = _wrap_marked(body, f_body, inner_w) if body else []

    head_lh = int(42 * k)
    body_lh = int(34 * k)
    h = pad + int(34 * k) + len(head_lines) * head_lh + (int(18 * k) if head_lines else 0) + len(body_lines) * body_lh + pad

    # Cache base paper card (tanpa stabilo dinamis)
    base_key = ("newsClip_base", source, date_str, headline, w, h, paper_rgb, R.W)

    def build_base():
        card = _paper_texture(w, h, paper_rgb, seed=abs(hash(headline)) % 997)
        dr = ImageDraw.Draw(card, "RGBA")
        # Garis editorial tipis atas & bawah header
        dr.line([pad, pad - int(6 * k), w - pad, pad - int(6 * k)], fill=(25, 24, 22, 220), width=max(1, int(3 * k)))
        dr.text((pad, pad + int(2 * k)), source, font=f_meta, fill=(45, 42, 38, 220))
        if date_str:
            dw = f_meta.getlength(date_str)
            dr.text((w - pad - dw, pad + int(2 * k)), date_str, font=f_meta, fill=(110, 102, 92, 220))
        y_rule = pad + int(26 * k)
        dr.line([pad, y_rule, w - pad, y_rule], fill=(40, 38, 35, 110), width=max(1, int(1.5 * k)))
        y = y_rule + int(12 * k)
        for line in head_lines:
            for word, _, x, _ in line:
                dr.text((pad + x, y), word, font=f_head, fill=(18, 18, 18, 255))
            y += head_lh
        # Garis pinggir kertas halus
        dr.rectangle([0, 0, w - 1, h - 1], outline=(190, 180, 162, 180), width=max(1, int(1.5 * k)))
        return card

    card = R._cache_spr(base_key, build_base, 24).copy()
    dr = ImageDraw.Draw(card, "RGBA")

    # Hitung progres sapuan stabilo
    hl_delay = float(it.get("hl_delay", 0.45))
    hl_dur = max(0.05, float(it.get("hl_dur", 0.90)))
    hl_prog = _ease_expo((t_eff - (t0 + hl_delay)) / hl_dur)

    # Kumpulkan segmen stabilo yang bersebelahan pada tiap baris
    y_body0 = pad + int(38 * k) + len(head_lines) * head_lh + (int(14 * k) if head_lines else 0)
    hl_spans = []
    space_w = f_body.getlength(" ")
    for li, line in enumerate(body_lines):
        y = y_body0 + li * body_lh
        span_start, span_end = None, None
        for word, is_hl, x, ww in line:
            if is_hl:
                if span_start is None:
                    span_start = x
                span_end = x + ww
            else:
                if span_start is not None:
                    hl_spans.append((y, span_start, span_end))
                    span_start, span_end = None, None
        if span_start is not None:
            hl_spans.append((y, span_start, span_end))

    total_hl_w = sum(max(1.0, x1 - x0) for _, x0, x1 in hl_spans)
    rem_w = total_hl_w * hl_prog

    # Gambar stabilo di lapisan bawah teks body
    if rem_w > 0 and hl_spans:
        hl_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        hdr = ImageDraw.Draw(hl_layer, "RGBA")
        pad_x = int(5 * k)
        for y, x0, x1 in hl_spans:
            seg_w = x1 - x0
            draw_w = min(seg_w, rem_w)
            if draw_w > 0:
                hdr.rounded_rectangle(
                    [pad + x0 - pad_x, y + int(2 * k), pad + x0 + draw_w + pad_x, y + int(29 * k)],
                    radius=max(2, int(4 * k)),
                    fill=hl_rgb + (195,),
                )
            rem_w -= seg_w
            if rem_w <= 0:
                break
        card = Image.alpha_composite(card, hl_layer)
        dr = ImageDraw.Draw(card, "RGBA")

    # Gambar teks body di atas stabilo agar tinta tetap tajam
    for li, line in enumerate(body_lines):
        y = y_body0 + li * body_lh
        for word, _, x, _ in line:
            dr.text((pad + x, y), word, font=f_body, fill=(26, 25, 23, 255))

    # Tambah drop shadow + jitter rotasi halus stop-motion (posterize time)
    m = int(32 * k)
    sh = Image.new("L", (w + 2 * m, h + 2 * m), 0)
    ImageDraw.Draw(sh).rectangle([m + int(8 * k), m + int(14 * k), m + w + int(8 * k), m + h + int(14 * k)], fill=135)
    sh = sh.filter(ImageFilter.GaussianBlur(12 * k))
    framed = Image.new("RGBA", (w + 2 * m, h + 2 * m), (0, 0, 0, 0))
    framed.putalpha(sh)
    framed.alpha_composite(card, (m, m))

    jitter_ang = (((step_idx * 37) % 5) - 2) * 0.22 if pfps > 0 else 0.0
    jitter_x = ((((step_idx * 53) % 3) - 1) * 1.4 * k) if pfps > 0 else 0.0
    jitter_y = ((((step_idx * 29) % 3) - 1) * 1.4 * k) if pfps > 0 else 0.0

    framed = framed.rotate(tilt + jitter_ang, resample=Image.BICUBIC, expand=True)
    spr = Sprite(framed, 0)

    # Animasi masuk pop-slide
    enter_u = _ease_expo((t_eff - t0) / float(it.get("enter_dur", 0.55)))
    sc = lerp(0.86, 1.0, enter_u)
    slide_y = lerp(38 * k, 0.0, enter_u)

    fx, fy = it.get("pos", [0.5, 0.5])
    cx, cy = R.par_xy(it, fx * R.W, fy * R.H, t0, t)
    blit(canvas, spr, cx - spr.w * sc / 2 + jitter_x, cy - spr.h * sc / 2 + slide_y + jitter_y, a, sc)


# ==============================================================================
# 2. MASKED TEXT REVEAL (GAYA VOX / NETFLIX EDITORIAL)
# ==============================================================================
@register_element(
    "maskedTitle",
    z_index=85,
    sfx="whoosh",
    doc="Judul editorial dengan garis aksen memanjang dan teks yang meluncur keluar dari clipping mask.",
    schema={
        "eyebrow": "label kecil monospace di atas judul (mis. 'BAB 01 // GEOPOLITIK')",
        "title": "judul utama (Playfair Display Bold)",
        "subtitle": "subjudul singkat (Inter Regular)",
        "pos": "[fx, fy] titik jangkar kiri-atas atau tengah (0.08, 0.14)",
        "align": "'left' | 'center' ('left')",
        "accent": "warna garis aksen (#F4B942)",
        "size": "ukuran judul utama px (62)",
    },
    example={
        "t": 0.2, "eyebrow": "BAGIAN 01 // AUSTRALIA",
        "title": "Benua yang Kosong di Tengah", "subtitle": "Mengapa 85% penduduk tinggal di pesisir.",
        "pos": [0.07, 0.12], "accent": "#F4B942"
    },
)
def draw_masked_title(R, ctx, it):
    canvas, t = ctx.canvas, ctx.t
    t0, until = get_t(it), get_until(it, ctx.send)
    a = env(t, t0, until, 0.15, 0.35)
    if a <= 0:
        return

    k = R.k
    eyebrow = str(it.get("eyebrow", "")).upper()
    title = str(it.get("title") or it.get("text") or "")
    subtitle = str(it.get("subtitle", ""))
    align = str(it.get("align", "left")).lower()
    accent = col(it.get("accent"), (244, 185, 66))
    text_rgb = col(it.get("color"), (248, 250, 252))
    raw_sz = it.get("size", 60)
    if isinstance(raw_sz, str):
        sz_num = {"small": 38, "medium": 52, "large": 66, "xl": 78}.get(raw_sz.strip().lower(), 60)
    else:
        try:
            sz_num = float(raw_sz)
        except (TypeError, ValueError):
            sz_num = 60.0
    title_sz = int(sz_num * k)

    f_eye = _doc_font("mono_bold", int(18 * k))
    f_tit = _doc_font("serif_bold", title_sz)
    f_sub = _doc_font("sans_reg", int(24 * k))

    w_eye = int(f_eye.getlength(eyebrow)) + int(16 * k) if eyebrow else 0
    w_tit = int(f_tit.getlength(title)) + int(16 * k) if title else 0
    w_sub = int(f_sub.getlength(subtitle)) + int(16 * k) if subtitle else 0
    box_w = max(int(260 * k), w_eye, w_tit, w_sub) + int(28 * k)

    h_eye = int(28 * k) if eyebrow else 0
    h_tit = int(title_sz * 1.28) if title else 0
    h_sub = int(38 * k) if subtitle else 0
    pad = int(16 * k)
    box_h = pad + h_eye + int(12 * k) + h_tit + h_sub + pad

    p_line = _ease_expo((t - t0) / 0.45)
    p_eye = _ease_expo((t - (t0 + 0.08)) / 0.55)
    p_tit = _ease_expo((t - (t0 + 0.16)) / 0.65)
    p_sub = _ease_expo((t - (t0 + 0.30)) / 0.65)

    layer = Image.new("RGBA", (box_w, box_h), (0, 0, 0, 0))
    dr = ImageDraw.Draw(layer, "RGBA")

    # Garis aksen vertikal (kiri) atau horizontal (center)
    bar_w = max(3, int(5 * k))
    if align == "left":
        bar_h = int((box_h - 2 * pad) * p_line)
        if bar_h > 0:
            dr.rectangle([0, pad, bar_w, pad + bar_h], fill=accent + (255,))
        x_base = bar_w + int(18 * k)
    else:
        line_len = int(min(box_w * 0.45, 220 * k) * p_line)
        if line_len > 0:
            lx0 = (box_w - line_len) // 2
            dr.rectangle([lx0, pad, lx0 + line_len, pad + bar_w], fill=accent + (255,))
        x_base = 0

    def paste_masked(txt_str, font, rgb, slot_y, slot_h, prog, shadow_a=150):
        if not txt_str or prog <= 0.001:
            return
        strip = Image.new("RGBA", (box_w, slot_h), (0, 0, 0, 0))
        sdr = ImageDraw.Draw(strip, "RGBA")
        tw = font.getlength(txt_str)
        tx = x_base if align == "left" else (box_w - tw) / 2.0
        ty = lerp(slot_h + int(8 * k), 0.0, prog)
        # Drop shadow halus untuk keterbacaan di atas peta
        sdr.text((tx + 2 * k, ty + 3 * k), txt_str, font=font, fill=(0, 0, 0, int(shadow_a * prog)))
        sdr.text((tx, ty), txt_str, font=font, fill=rgb + (int(255 * clamp01(prog * 1.4)),))
        layer.alpha_composite(strip, (0, int(slot_y)))

    y_cur = pad + (int(12 * k) if align == "center" else 0)
    if eyebrow:
        paste_masked(eyebrow, f_eye, accent, y_cur, h_eye, p_eye)
        y_cur += h_eye + int(4 * k)
    if title:
        paste_masked(title, f_tit, text_rgb, y_cur, h_tit, p_tit)
        y_cur += h_tit + int(4 * k)
    if subtitle:
        paste_masked(subtitle, f_sub, (212, 222, 232), y_cur, h_sub, p_sub)

    spr = Sprite(layer, 0)
    fx, fy = it.get("pos", [0.07, 0.12])
    cx, cy = R.par_xy(it, fx * R.W, fy * R.H, t0, t)
    ox = cx if align == "left" else (cx - box_w / 2.0)
    blit(canvas, spr, ox, cy, a, 1.0)


# ==============================================================================
# 3. LEADER-LINE CALLOUT (GAYA NATIONAL GEOGRAPHIC / GEOPOLITICS)
# ==============================================================================
@register_element(
    "leaderCallout",
    z_index=78,
    sfx="tick",
    doc="Titik target berdenyut dengan garis penunjuk siku 2-segmen menuju kartu fakta editorial.",
    schema={
        "target": "[fx, fy] titik lokasi pada layar (0.55, 0.62)",
        "box": "[fx, fy] posisi kartu label pada layar (0.72, 0.36)",
        "label": "judul kecil monospace (mis. 'PEDALAMAN OUTBACK')",
        "value": "angka/headline utama (mis. '< 0.1 jiwa/km²')",
        "note": "keterangan tambahan singkat",
        "accent": "warna titik & aksen (#55D6C2)",
    },
    example={
        "t": 0.4, "target": [0.52, 0.56], "box": [0.74, 0.34],
        "label": "ZONA ARID", "value": "70% Wilayah", "note": "Curah hujan < 500 mm/tahun",
        "accent": "#F4B942"
    },
)
def draw_leader_callout(R, ctx, it):
    canvas, t = ctx.canvas, ctx.t
    t0, until = get_t(it), get_until(it, ctx.send)
    a = env(t, t0, until, 0.18, 0.30)
    if a <= 0:
        return

    k = R.k
    tx_f, ty_f = it.get("target", [0.5, 0.55])
    bx_f, by_f = it.get("box", [0.72, 0.34])
    tx, ty = tx_f * R.W, ty_f * R.H
    bx, by = bx_f * R.W, by_f * R.H

    accent = col(it.get("accent"), (244, 185, 66))
    label = str(it.get("label", "")).upper()
    value = str(it.get("value", ""))
    note = str(it.get("note", ""))

    f_lbl = _doc_font("mono_bold", int(16 * k))
    f_val = _doc_font("sans_bold", int(30 * k))
    f_not = _doc_font("sans_reg", int(19 * k))

    pad = int(18 * k)
    cw = max(
        int(240 * k),
        int(f_lbl.getlength(label)) + 2 * pad,
        int(f_val.getlength(value)) + 2 * pad,
        int(f_not.getlength(note)) + 2 * pad,
    )
    ch = pad + (int(24 * k) if label else 0) + (int(38 * k) if value else 0) + (int(26 * k) if note else 0) + pad

    # Titik jangkar garis ke kartu (sisi kiri kartu jika kartu di kanan target, atau sebaliknya)
    card_x0 = bx if bx >= tx else (bx - cw)
    card_y0 = by - ch / 2.0
    anchor_x = card_x0 if bx >= tx else (card_x0 + cw)
    anchor_y = by
    # Titik siku (45 derajat lalu horizontal)
    dy = anchor_y - ty
    elbow_x = tx + (abs(dy) * 0.65 * (1 if anchor_x >= tx else -1))
    if (anchor_x >= tx and elbow_x > anchor_x) or (anchor_x < tx and elbow_x < anchor_x):
        elbow_x = (tx + anchor_x) * 0.5
    elbow_y = anchor_y

    # Bounding box aman untuk kanvas lokal
    margin = int(42 * k)
    min_x = int(math.floor(min(tx, elbow_x, card_x0) - margin))
    min_y = int(math.floor(min(ty, elbow_y, card_y0) - margin))
    max_x = int(math.ceil(max(tx, elbow_x, card_x0 + cw) + margin))
    max_y = int(math.ceil(max(ty, elbow_y, card_y0 + ch) + margin))
    lw, lh = max(2, max_x - min_x), max(2, max_y - min_y)

    layer = Image.new("RGBA", (lw, lh), (0, 0, 0, 0))
    dr = ImageDraw.Draw(layer, "RGBA")

    lx = lambda v: v - min_x
    ly = lambda v: v - min_y

    # 1. Titik target berdenyut
    p_dot = _ease_expo((t - t0) / 0.25)
    pulse = 0.5 + 0.5 * math.sin((t - t0) * 5.0)
    r_outer = (10 + 10 * pulse) * k * p_dot
    if r_outer > 1:
        dr.ellipse(
            [lx(tx) - r_outer, ly(ty) - r_outer, lx(tx) + r_outer, ly(ty) + r_outer],
            outline=accent + (int(150 * (1.0 - 0.5 * pulse)),), width=max(1, int(2 * k)),
        )
    r_in = 5.5 * k * p_dot
    if r_in > 0.5:
        dr.ellipse([lx(tx) - r_in, ly(ty) - r_in, lx(tx) + r_in, ly(ty) + r_in], fill=accent + (255,))
        dr.ellipse([lx(tx) - r_in * 0.45, ly(ty) - r_in * 0.45, lx(tx) + r_in * 0.45, ly(ty) + r_in * 0.45], fill=(255, 255, 255, 255))

    # 2. Garis siku animatif
    p_line = _ease_expo((t - (t0 + 0.10)) / 0.45)
    seg1 = math.hypot(elbow_x - tx, elbow_y - ty)
    seg2 = math.hypot(anchor_x - elbow_x, anchor_y - elbow_y)
    tot_len = max(1e-3, seg1 + seg2)
    cur_len = tot_len * p_line
    lw_px = max(2, int(2.4 * k))

    if cur_len > 0:
        if cur_len <= seg1:
            u = cur_len / max(1e-3, seg1)
            ex, ey = lerp(tx, elbow_x, u), lerp(ty, elbow_y, u)
            dr.line([lx(tx), ly(ty), lx(ex), ly(ey)], fill=accent + (235,), width=lw_px)
        else:
            u = (cur_len - seg1) / max(1e-3, seg2)
            ax, ay = lerp(elbow_x, anchor_x, u), lerp(elbow_y, anchor_y, u)
            dr.line([lx(tx), ly(ty), lx(elbow_x), ly(elbow_y), lx(ax), ly(ay)], fill=accent + (235,), width=lw_px)

    # 3. Kartu editorial glass
    p_card = _ease_expo((t - (t0 + 0.28)) / 0.45)
    if p_card > 0.01:
        ca = int(255 * p_card)
        cx0, cy0 = lx(card_x0), ly(card_y0)
        slide = (1.0 - p_card) * 14 * k * (1 if bx >= tx else -1)
        cx0 += slide
        # Panel gelap semi-transparan
        dr.rounded_rectangle([cx0, cy0, cx0 + cw, cy0 + ch], radius=int(8 * k), fill=(11, 18, 28, int(225 * p_card)), outline=(255, 255, 255, int(45 * p_card)), width=max(1, int(1.5 * k)))
        # Bar aksen kiri
        dr.rectangle([cx0, cy0 + int(8 * k), cx0 + int(4.5 * k), cy0 + ch - int(8 * k)], fill=accent + (ca,))
        yc = cy0 + pad
        if label:
            dr.text((cx0 + pad, yc), label, font=f_lbl, fill=accent + (ca,))
            yc += int(24 * k)
        if value:
            dr.text((cx0 + pad, yc), value, font=f_val, fill=(248, 250, 252, ca))
            yc += int(38 * k)
        if note:
            dr.text((cx0 + pad, yc), note, font=f_not, fill=(195, 208, 222, ca))

    spr = Sprite(layer, 0)
    blit(canvas, spr, min_x, min_y, a, 1.0)


# ==============================================================================
# 4. STAT COUNTER ANIMATIF (GAYA VOX DATA STORYTELLING)
# ==============================================================================
@register_element(
    "statCounter",
    z_index=82,
    sfx="tick",
    doc="Penghitung angka statistik editorial (JetBrains Mono) yang berhitung naik dengan garis progres.",
    schema={
        "from": "nilai awal (0)",
        "to": "nilai akhir (7692000)",
        "prefix": "awalan mis. '$' atau ''",
        "suffix": "akhiran mis. ' km²' atau '%'",
        "decimals": "jumlah angka di belakang koma (0)",
        "label": "keterangan di bawah angka",
        "pos": "[fx, fy] posisi layar (0.82, 0.80)",
        "accent": "warna aksen (#3A86FF)",
        "dur": "durasi hitung dalam detik (1.2)",
    },
    example={
        "t": 0.5, "from": 0, "to": 85.4, "decimals": 1, "suffix": "%",
        "label": "PENDUDUK DI PESISIR", "pos": [0.80, 0.78], "accent": "#55D6C2"
    },
)
def draw_stat_counter(R, ctx, it):
    canvas, t = ctx.canvas, ctx.t
    t0, until = get_t(it), get_until(it, ctx.send)
    a = env(t, t0, until, 0.20, 0.30)
    if a <= 0:
        return

    k = R.k
    v0 = float(it.get("from", 0.0))
    v1 = float(it.get("to", it.get("value", 100.0)))
    raw_dec = it.get("decimals", 1 if (abs(v1 - round(v1)) > 1e-4) else 0)
    dec = int(raw_dec) if not isinstance(raw_dec, str) else (1 if abs(v1 - round(v1)) > 1e-4 else 0)
    prefix = str(it.get("prefix", ""))
    suffix = str(it.get("suffix", ""))
    label = str(it.get("label", "")).upper()
    accent = col(it.get("accent"), (85, 214, 194))
    dur = max(0.1, float(it.get("dur", 1.25)))

    prog = _ease_expo((t - t0) / dur)
    val = lerp(v0, v1, prog)
    _no_comma_year = (dec == 0 and not prefix and not suffix and 1800 <= round(v1) <= 2200)
    num_str = f"{prefix}{int(round(val))}{suffix}" if _no_comma_year else f"{prefix}{val:,.{dec}f}{suffix}"

    _is_hero = abs(float((it.get("pos") or [0.8, 0.8])[0]) - 0.50) < 0.08
    _num_sz = int(float(it.get("size", 124 if _is_hero else 72)) * k)
    _lbl_sz = int((32 if _is_hero else 23) * k)
    f_num = _doc_font("mono_bold", _num_sz)
    f_lbl = _doc_font("sans_bold", _lbl_sz)

    # Hitung ukuran tetap berdasarkan nilai akhir agar kotak tidak bergoyang saat angka bertambah digit
    final_str = f"{prefix}{int(round(v1))}{suffix}" if _no_comma_year else f"{prefix}{v1:,.{dec}f}{suffix}"
    pad = int((38 if _is_hero else 24) * k)
    num_h = int(_num_sz * 1.16)
    lbl_h = int(_lbl_sz * 1.38) if label else 0
    cw = max(int((560 if _is_hero else 280) * k), int(f_num.getlength(final_str)) + 2 * pad, int(f_lbl.getlength(label)) + 2 * pad)
    ch = pad + num_h + int(20 * k) + lbl_h + pad

    layer = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    dr = ImageDraw.Draw(layer, "RGBA")
    dr.rounded_rectangle([0, 0, cw - 1, ch - 1], radius=int(12 * k), fill=(10, 16, 26, 224), outline=(255, 255, 255, 48), width=max(1, int(1.5 * k)))

    nx = int((cw - f_num.getlength(num_str)) / 2) if _is_hero else pad
    dr.text((nx, pad - int(2 * k)), num_str, font=f_num, fill=(250, 252, 255, 255))
    # Garis progres horizontal
    bar_y = pad + num_h + int(6 * k)
    bar_w = cw - 2 * pad
    dr.rectangle([pad, bar_y, pad + bar_w, bar_y + int(5 * k)], fill=(255, 255, 255, 40))
    dr.rectangle([pad, bar_y, pad + int(bar_w * prog), bar_y + int(5 * k)], fill=accent + (255,))
    if label:
        lx = int((cw - f_lbl.getlength(label)) / 2) if _is_hero else pad
        dr.text((lx, bar_y + int(16 * k)), label, font=f_lbl, fill=accent + (248,))

    spr = Sprite(layer, 0)
    fx, fy = it.get("pos", [0.80, 0.78])
    cx, cy = R.par_xy(it, fx * R.W, fy * R.H, t0, t)
    blit(canvas, spr, cx - cw / 2.0, cy - ch / 2.0, a, 1.0)


# ==============================================================================
# 5. STICKY NOTE EDITORIAL (Dipromosikan dari template -> elemen aktif)
# ==============================================================================
@register_element(
    "stickyNote",
    z_index=75,
    sfx="paper",
    doc="Catatan editorial tempel miring dengan pantulan spring dan sorotan *kata*.",
    schema={
        "text": "isi catatan; *kata* ditampilkan berwarna oranye",
        "pos": "[fx,fy] pecahan layar (0.5,0.5)",
        "w": "lebar px (360)",
        "tilt": "kemiringan derajat (-4)",
        "color": "warna kertas (#ffe066)",
        "size": "ukuran huruf px (34)",
    },
    example={"t": 0.8, "text": "Catatan kunci: *verifikasi data* lintas sumber.", "pos": [0.5, 0.5], "tilt": -5, "easing": "snap"},
)
def draw_sticky_note(R, ctx, it):
    from render import EASINGS, lerp as _lerp, ease_out as _ease_out
    canvas, t = ctx.canvas, ctx.t
    t0, until = get_t(it, ctx.scene.get("start", 0.0)), get_until(it, ctx.send)
    a = env(t, t0, until, 0.25, 0.35)
    if a <= 0 or not it.get("text"):
        return

    k = R.k
    w = max(120, int(float(it.get("w", 360)) * k))
    size = max(12, int(float(it.get("size", 34)) * k))
    note_col = col(it.get("color"), (255, 224, 102))
    tilt = float(it.get("tilt", -4.0))

    def build():
        txt = R.marked_sprite(it["text"], "sans_bold", size, w - int(56 * k), (40, 36, 30), (255, 140, 26), "left", 0, 1.25)
        h = int(txt.th + 64 * k)
        m = int(40 * k)
        sh = Image.new("L", (w + 2 * m, h + 2 * m), 0)
        ImageDraw.Draw(sh).rectangle([m + 6 * k, m + 12 * k, m + w + 6 * k, m + h + 12 * k], fill=120)
        sh = sh.filter(ImageFilter.GaussianBlur(10 * k))
        paper = Image.new("RGBA", (w + 2 * m, h + 2 * m), (0, 0, 0, 0))
        paper.putalpha(sh)
        body = Image.new("RGBA", (w, h), note_col + (255,))
        shade = Image.new("L", (w, h), 0)
        for y in range(h):
            shade.paste(int(34 * (y / max(1, h)) ** 2), (0, y, w, y + 1))
        body.paste((0, 0, 0), None, shade)
        paper.alpha_composite(body, (m, m))
        tl = txt.rgb.convert("RGBA")
        tl.putalpha(txt.a)
        paper.alpha_composite(tl, (m + int(28 * k) - txt.m, m + int(32 * k) - txt.m))
        paper = paper.rotate(tilt, resample=Image.BICUBIC, expand=True)
        return Sprite(paper, 0)

    spr = R._cache_spr(("stickyNote", it["text"], w, size, note_col, tilt, R.W), build, 24)
    ef = R.ent(it, legacy=_ease_out, new=EASINGS["snap"])
    dur, _ = R.enter_params(it, 0.55, 0.0)
    sc = _lerp(0.55, 1.0, ef(clamp01((t - t0) / max(0.01, dur))))
    fx, fy = it.get("pos", [0.5, 0.5])
    cx, cy = R.par_xy(it, fx * R.W, fy * R.H, t0, t)
    blit(canvas, spr, cx - spr.w * sc / 2, cy - spr.h * sc / 2, a, sc)
