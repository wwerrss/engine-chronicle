# -*- coding: utf-8 -*-
"""
plugins/biography_history_fx.py — Visual Spesialis Dokumenter Biografi & Sejarah
=================================================================================
Elemen:
  - profileDossier   : Kartu profil tokoh (nama, rentang tahun, peran, kutipan, monogram/foto)
  - eraScrubber      : Penggaris kronologi/abad yang bergeser halus ke tahun fokus
  - archivalHeadline : Kliping koran/jurnal sejarah dengan masthead & kolom editorial
"""
from __future__ import annotations
import logging

import os
from functools import lru_cache
from PIL import Image, ImageDraw, ImageFont

from render import clamp01, col, ease_out, env, get_font, get_t, get_until, lerp, register_element
logger = logging.getLogger(__name__)

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@lru_cache(maxsize=64)
def _font(size: int, bold: bool = False, serif: bool = False, mono: bool = False):
    if mono:
        fname = "JetBrainsMono-Bold.ttf"
        fallback = "mono_bold"
    elif serif:
        fname = "PlayfairDisplay-Bold.ttf" if bold else "PlayfairDisplay-Italic.ttf"
        fallback = "serif_bold"
    else:
        fname = "Inter-Bold.ttf" if bold else "Inter-Regular.ttf"
        fallback = "sans_bold" if bold else "sans"
    fpath = os.path.join(_ROOT, "assets", "fonts", fname)
    try:
        if os.path.isfile(fpath):
            return ImageFont.truetype(fpath, max(10, int(size)))
    except Exception as _exc:
        logger.warning("[_font] gagal memuat font: %s", _exc)
    return get_font(fallback, max(10, int(size)))


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_w: int):
    words = str(text or "").split()
    lines, cur = [], []
    for w in words:
        cand = " ".join(cur + [w])
        bbox = draw.textbbox((0, 0), cand, font=font)
        if bbox[2] - bbox[0] <= max_w or not cur:
            cur.append(w)
        else:
            lines.append(" ".join(cur))
            cur = [w]
    if cur:
        lines.append(" ".join(cur))
    return lines


@register_element(
    "profileDossier",
    z_index=74,
    sfx="paper",
    doc="Kartu profil biografi tokoh sejarah/sains/publik dengan monogram atau foto.",
    schema={
        "name": "nama tokoh",
        "years": "rentang tahun (mis. 1879 - 1955)",
        "role": "peran atau gelar utama",
        "quote": "kutipan singkat atau pencapaian kunci",
        "photo": "path foto opsional",
        "pos": "[fx, fy] posisi pusat",
        "accent": "warna aksen (#D97706)",
    },
)
def _handle_profile_dossier(R, ctx, it):
    t0 = get_t(it, 0.0)
    until = get_until(it, t0 + 6.5)
    alpha = env(ctx.t, t0, until, fin=it.get("fade_in", 0.45), fout=it.get("fade_out", 0.4))
    if alpha <= 0.0:
        return

    W, H, k = R.W, R.H, R.k
    p = ease_out(clamp01((ctx.t - t0) / 0.5))
    accent = col(it.get("accent", "#D97706"))
    name = str(it.get("name", "Tokoh Sejarah"))
    years = str(it.get("years", ""))
    role = str(it.get("role", "Profil Biografi"))
    quote = str(it.get("quote", ""))

    cw = int((560 if not R.portrait else 760) * k)
    ch = int(230 * k)
    cx = int(float(it.get("pos", [0.5, 0.5])[0]) * W)
    cy = int(float(it.get("pos", [0.5, 0.5])[1]) * H + (1.0 - p) * 28 * k)
    x0, y0 = cx - cw // 2, cy - ch // 2

    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)

    # Kartu kertas arsip hangat
    d.rounded_rectangle([x0 + 6, y0 + 8, x0 + cw + 6, y0 + ch + 8], radius=int(10 * k), fill=(0, 0, 0, int(110 * alpha * p)))
    d.rounded_rectangle([x0, y0, x0 + cw, y0 + ch], radius=int(10 * k), fill=(246, 240, 226, int(248 * alpha * p)), outline=accent + (int(220 * alpha * p),), width=max(2, int(2 * k)))

    # Bingkai potret / monogram inisial
    av_size = int(156 * k)
    ax0, ay0 = x0 + int(24 * k), y0 + (ch - av_size) // 2
    photo_path = it.get("photo", "")
    resolved = R.resolve_path(photo_path) if (photo_path and hasattr(R, "resolve_path")) else photo_path
    loaded_photo = None
    if resolved and os.path.isfile(str(resolved)):
        try:
            loaded_photo = Image.open(resolved).convert("RGB").resize((av_size, av_size), Image.LANCZOS)
        except Exception as _exc:
            logger.warning("[_handle_profile_dossier] gagal mengakses berkas/direktori: %s", _exc)
            loaded_photo = None

    if loaded_photo is not None:
        overlay.paste(loaded_photo, (ax0, ay0))
        d.rectangle([ax0, ay0, ax0 + av_size, ay0 + av_size], outline=accent + (int(230 * alpha),), width=2)
    else:
        d.rounded_rectangle([ax0, ay0, ax0 + av_size, ay0 + av_size], radius=int(8 * k), fill=(36, 32, 28, int(245 * alpha * p)), outline=accent + (int(220 * alpha * p),), width=2)
        initials = "".join([part[0].upper() for part in name.split()[:2] if part]) or "DC"
        f_init = _font(int(48 * k), bold=True, serif=True)
        d.text((ax0 + av_size // 2, ay0 + av_size // 2), initials, font=f_init, fill=accent + (int(255 * alpha * p),), anchor="mm")

    tx0 = ax0 + av_size + int(24 * k)
    text_w = x0 + cw - tx0 - int(22 * k)

    if years:
        f_yr = _font(int(13 * k), mono=True)
        d.text((tx0, y0 + int(22 * k)), years.upper(), font=f_yr, fill=accent + (int(255 * alpha * p),))

    f_name = _font(int(26 * k), bold=True, serif=True)
    d.text((tx0, y0 + int(42 * k)), name[:28], font=f_name, fill=(28, 25, 23, int(250 * alpha * p)))

    f_role = _font(int(15 * k), bold=True)
    d.text((tx0, y0 + int(78 * k)), role[:40], font=f_role, fill=(87, 83, 78, int(235 * alpha * p)))

    d.line([(tx0, y0 + int(106 * k)), (x0 + cw - int(24 * k), y0 + int(106 * k))], fill=(180, 168, 148, int(200 * alpha * p)), width=1)

    if quote:
        f_q = _font(int(15 * k), bold=False, serif=True)
        q_lines = _wrap(d, f'"{quote}"', f_q, text_w)[:4]
        for li, ln in enumerate(q_lines):
            d.text((tx0, y0 + int((118 + li * 22) * k)), ln, font=f_q, fill=(45, 40, 36, int(235 * alpha * p)))

    ctx.canvas.paste(overlay, (0, 0), overlay)


@register_element(
    "eraScrubber",
    z_index=71,
    sfx="whoosh",
    doc="Penggaris kronologi sejarah beranimasi yang menyorot tahun peristiwa.",
    schema={
        "start_year": "tahun awal (1900)",
        "end_year": "tahun akhir (2000)",
        "focus_year": "tahun tujuan yang disorot (1945)",
        "label": "keterangan peristiwa pada tahun fokus",
        "pos": "[fx, fy] posisi pusat",
        "accent": "warna aksen (#EF4444)",
    },
)
def _handle_era_scrubber(R, ctx, it):
    t0 = get_t(it, 0.0)
    until = get_until(it, t0 + 6.0)
    alpha = env(ctx.t, t0, until, fin=it.get("fade_in", 0.35), fout=it.get("fade_out", 0.35))
    if alpha <= 0.0:
        return

    W, H, k = R.W, R.H, R.k
    y_start = int(it.get("start_year", 1900))
    y_end = int(it.get("end_year", 2000))
    y_focus = int(it.get("focus_year", (y_start + y_end) // 2))
    if y_end <= y_start:
        y_end = y_start + 50
    accent = col(it.get("accent", "#EF4444"))

    p = ease_out(clamp01((ctx.t - t0) / 1.1))
    cur_year = lerp(float(y_start), float(y_focus), p)

    cx = int(float(it.get("pos", [0.5, 0.80])[0]) * W)
    cy = int(float(it.get("pos", [0.5, 0.80])[1]) * H)
    bar_w = int(W * (0.76 if not R.portrait else 0.86))
    bar_h = int(84 * k)
    x0, y0 = cx - bar_w // 2, cy - bar_h // 2

    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    d.rounded_rectangle([x0, y0, x0 + bar_w, y0 + bar_h], radius=int(10 * k), fill=(16, 18, 24, int(225 * alpha)), outline=(90, 98, 112, int(160 * alpha)), width=1)

    pad_x = int(42 * k)
    track_x0, track_x1 = x0 + pad_x, x0 + bar_w - pad_x
    track_y = y0 + int(52 * k)
    d.line([(track_x0, track_y), (track_x1, track_y)], fill=(120, 130, 145, int(200 * alpha)), width=2)

    span = max(1, y_end - y_start)
    step = 10 if span <= 120 else (25 if span <= 300 else 50)
    f_tick = _font(int(22 * k), mono=True)
    for yr in range(y_start, y_end + 1, step):
        frac = (yr - y_start) / span
        tx = int(lerp(track_x0, track_x1, frac))
        d.line([(tx, track_y - int(8 * k)), (tx, track_y + int(8 * k))], fill=(180, 190, 205, int(210 * alpha)), width=2)
        d.text((tx, track_y + int(18 * k)), str(yr), font=f_tick, fill=(185, 195, 210, int(220 * alpha)), anchor="mm")

    # Jarum penunjuk tahun aktif
    f_frac = clamp01((cur_year - y_start) / span)
    fx = int(lerp(track_x0, track_x1, f_frac))
    d.line([(fx, y0 + int(12 * k)), (fx, y0 + bar_h - int(10 * k))], fill=accent + (int(255 * alpha),), width=max(2, int(3 * k)))

    badge_txt = f"{int(round(cur_year))}"
    lbl = str(it.get("label", "")).strip()
    if lbl:
        badge_txt += f"  •  {lbl[:34]}"
    f_badge = _font(int(15 * k), bold=True)
    bw = int(max(90 * k, len(badge_txt) * 9.5 * k))
    bx0 = max(x0 + 8, min(x0 + bar_w - bw - 8, fx - bw // 2))
    d.rounded_rectangle([bx0, y0 + int(8 * k), bx0 + bw, y0 + int(34 * k)], radius=int(6 * k), fill=accent + (int(245 * alpha),))
    d.text((bx0 + bw // 2, y0 + int(21 * k)), badge_txt, font=f_badge, fill=(255, 255, 255, int(255 * alpha)), anchor="mm")

    ctx.canvas.paste(overlay, (0, 0), overlay)


@register_element(
    "archivalHeadline",
    z_index=73,
    sfx="paper",
    doc="Kliping surat kabar/jurnal bersejarah dengan masthead dan tajuk utama.",
    schema={
        "publication": "nama koran/jurnal (mis. THE DAILY CHRONICLE)",
        "date": "tanggal terbit",
        "headline": "judul berita utama",
        "subheadline": "subjudul ringkas",
        "pos": "[fx, fy] posisi pusat",
        "tilt": "kemiringan derajat (-2.0)",
    },
)
def _handle_archival_headline(R, ctx, it):
    t0 = get_t(it, 0.0)
    until = get_until(it, t0 + 6.0)
    alpha = env(ctx.t, t0, until, fin=it.get("fade_in", 0.4), fout=it.get("fade_out", 0.35))
    if alpha <= 0.0:
        return

    W, H, k = R.W, R.H, R.k
    p = ease_out(clamp01((ctx.t - t0) / 0.45))
    cw = int((1260 if not R.portrait else 920) * k)
    ch = int(520 * k)

    card = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    d = ImageDraw.Draw(card)
    d.rounded_rectangle([0, 0, cw - 1, ch - 1], radius=int(10 * k), fill=(243, 237, 224, int(252 * alpha * p)), outline=(145, 132, 110, int(230 * alpha * p)), width=3)

    pub = str(it.get("publication", "ARCHIVAL CHRONICLE")).upper()
    dt = str(it.get("date", "HISTORICAL RECORD")).upper()
    f_pub = _font(int(28 * k), bold=True, serif=True)
    f_dt = _font(int(24 * k), mono=True)
    d.text((cw // 2, int(44 * k)), pub, font=f_pub, fill=(32, 28, 24, int(250 * alpha * p)), anchor="mm")
    d.line([(int(44 * k), int(76 * k)), (cw - int(44 * k), int(76 * k))], fill=(40, 36, 32, int(235 * alpha * p)), width=3)
    d.text((cw // 2, int(104 * k)), dt, font=f_dt, fill=(92, 82, 70, int(240 * alpha * p)), anchor="mm")
    d.line([(int(44 * k), int(130 * k)), (cw - int(44 * k), int(130 * k))], fill=(50, 45, 40, int(200 * alpha * p)), width=2)

    f_head = _font(int(56 * k), bold=True, serif=True)
    h_lines = _wrap(d, it.get("headline", "Historical Record"), f_head, cw - int(96 * k))[:3]
    for li, ln in enumerate(h_lines):
        d.text((int(48 * k), int((160 + li * 70) * k)), ln, font=f_head, fill=(18, 20, 24, int(255 * alpha * p)))

    sub = str(it.get("subheadline", ""))
    if sub:
        f_sub = _font(int(30 * k), bold=False)
        s_lines = _wrap(d, sub, f_sub, cw - int(96 * k))[:3]
        sy = int((178 + len(h_lines) * 70 + 16) * k)
        for li, ln in enumerate(s_lines):
            d.text((int(48 * k), sy + int(li * 42 * k)), ln, font=f_sub, fill=(65, 60, 54, int(242 * alpha * p)))

    tilt = float(it.get("tilt", -1.8))
    if abs(tilt) > 0.1:
        card = card.rotate(tilt, resample=Image.BICUBIC, expand=True)

    cx = int(float(it.get("pos", [0.5, 0.48])[0]) * W)
    cy = int(float(it.get("pos", [0.5, 0.48])[1]) * H)
    ctx.canvas.paste(card, (cx - card.width // 2, cy - card.height // 2), card)
