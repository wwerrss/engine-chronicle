# -*- coding: utf-8 -*-
"""
plugins/tactile_desk_fx.py — Tactile Physical Desk, Historical Cartography & 3D Investigation Board
====================================================================================================
Elemen baru yang terdaftar (tidak menduplikasi evidence_board_v6.py):
  - tactileDesk        : Kanvas meja kerja 3 gaya (historical_parchment | noir_detective_desk | corkboard_study_wall)
  - brassCompass       : Kompas saku kuningan antik dengan jarum berputar dinamis + drop shadow
  - antiqueTelescope   : Teropong kuningan klasik pembingkai sudut
  - quillInkwell       : Pena bulu & wadah tinta kuningan
  - postmarkStamp      : Stempel pos arsip melingkar/persegi panjang
  - classicSerifTitle  : Tipografi serif klasik (Playfair Display) dengan ornamen pemisah
  - polaroidEvidence   : Kartu Polaroid bertekstur, sidik jari, paperclip/pushpin & bayangan
  - yarnConnection     : Benang merah/multi-warna/tembaga 3D dengan catenary sag & bayangan jatuh di atas peta
  - deskProps          : Properti fisik meja (magnifying_glass refraksi, coffee_cup, coffee_stain, wooden_pen, notebook_scrap)
  - deskLighting       : DeskLightingRig (warm tungsten spotlight 2800-3200K + chiaroscuro + dust motes)
"""
from __future__ import annotations
import logging

import math
import os
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from render import (
    clamp01,
    ease_out,
    env,
    get_font,
    get_t,
    get_until,
    lerp,
    register_element,
)
logger = logging.getLogger(__name__)

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_PROPS_DIR = os.path.join(_ROOT, "assets", "props")
_TEX_DIR = os.path.join(_ROOT, "assets", "textures")
_FONTS_DIR = os.path.join(_ROOT, "assets", "fonts")


@lru_cache(maxsize=24)
def _load_prop(name: str) -> Optional[Image.Image]:
    p = os.path.join(_PROPS_DIR, name)
    if os.path.isfile(p):
        try:
            return Image.open(p).convert("RGBA")
        except Exception as _exc:
            logger.warning("[_load_prop] gagal mengakses berkas/direktori: %s", _exc)
            return None
    return None


@lru_cache(maxsize=12)
def _load_tex(name: str) -> Optional[Image.Image]:
    p = os.path.join(_TEX_DIR, name)
    if os.path.isfile(p):
        try:
            return Image.open(p).convert("RGBA")
        except Exception as _exc:
            logger.warning("[_load_tex] gagal mengakses berkas/direktori: %s", _exc)
            return None
    return None


def _load_serif_font(size: int, italic: bool = False):
    fname = "PlayfairDisplay-Italic.ttf" if italic else "PlayfairDisplay-Bold.ttf"
    fpath = os.path.join(_FONTS_DIR, fname)
    if os.path.isfile(fpath):
        try:
            return ImageFont.truetype(fpath, max(10, int(size)))
        except Exception as _exc:
            logger.warning("[_load_serif_font] gagal memuat font: %s", _exc)
            pass
    return get_font("serif_italic" if italic else "serif_bold", max(10, int(size)))


def _paste_with_shadow(
    canvas: Image.Image,
    sprite: Image.Image,
    cx: float,
    cy: float,
    alpha: float = 1.0,
    shadow_offset: Tuple[float, float] = (10.0, 14.0),
    shadow_blur: float = 10.0,
    shadow_alpha: float = 0.55,
) -> None:
    if alpha <= 0.01:
        return
    sp = sprite
    if alpha < 0.99:
        sp = sprite.copy()
        a_ch = sp.getchannel("A")
        sp.putalpha(a_ch.point(lambda v: int(v * alpha)))

    x0 = int(round(cx - sp.width * 0.5))
    y0 = int(round(cy - sp.height * 0.5))
    # Multi-pass soft drop shadow + ambient occlusion
    sh = Image.new("RGBA", (sp.width + 40, sp.height + 40), (0, 0, 0, 0))
    a_mask = sp.getchannel("A").point(lambda v: int(v * shadow_alpha))
    black = Image.new("RGBA", sp.size, (10, 8, 6, 255))
    black.putalpha(a_mask)
    sh.paste(black, (20, 20))
    sh = sh.filter(ImageFilter.GaussianBlur(radius=max(1.0, shadow_blur)))

    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    layer.alpha_composite(sh, (int(round(x0 + shadow_offset[0] - 20)), int(round(y0 + shadow_offset[1] - 20))))
    layer.alpha_composite(sp, (x0, y0))

    if canvas.mode == "RGBA":
        canvas.alpha_composite(layer)
    else:
        comp = Image.alpha_composite(canvas.convert("RGBA"), layer)
        canvas.paste(comp.convert(canvas.mode), (0, 0))


def _hex_rgb(h: str, default: Tuple[int, int, int] = (200, 38, 38)) -> Tuple[int, int, int]:
    s = str(h or "").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) != 6:
        return default
    return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))


# ===========================================================================
# 1. TACTILE DESK SURFACE (historical_parchment | noir_detective_desk | corkboard_study_wall)
# ===========================================================================
@register_element(
    "tactileDesk",
    z_index=3,
    doc="Permukaan meja kerja taktil 3 gaya (historical_parchment | noir_detective_desk | corkboard_study_wall).",
    schema={
        "style": "historical_parchment | noir_detective_desk | corkboard_study_wall",
        "deckled_edges": "true/false tepi perkamen terbakar/sobek (default true)",
        "opacity": "0.0..1.0 (default 0.92)",
    },
)
def draw_tactile_desk(R, ctx, it):
    t = ctx.t
    t0, until = get_t(it, ctx.scene.get("start", 0.0)), get_until(it, ctx.send)
    if t < t0 or t >= until:
        return
    a = env(t, t0, until, 0.25, 0.25) * float(it.get("opacity", 0.92))
    if a <= 0.01:
        return

    style = str(it.get("style", "historical_parchment")).strip().lower()
    W, H, k = R.W, R.H, R.k
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))

    wood = _load_prop("dark_wood_desk.png")
    if style == "corkboard_study_wall":
        # Latar belakang rak buku perpustakaan bokeh blur (shallow DOF)
        study = Image.new("RGBA", (W, H), (22, 16, 12, 255))
        dr = ImageDraw.Draw(study, "RGBA")
        # Siluet rak buku + warm bokeh lights
        rng = np.random.default_rng(701)
        for bx in range(0, W, int(85 * k)):
            bh_shelf = int(rng.integers(int(H * 0.12), int(H * 0.42)))
            col_b = (int(rng.integers(28, 65)), int(rng.integers(20, 46)), int(rng.integers(14, 34)), 220)
            dr.rectangle([bx, 0, bx + int(76 * k), bh_shelf], fill=col_b)
        for _ in range(18):
            lx = int(rng.integers(40, max(41, W - 40)))
            ly = int(rng.integers(30, max(31, int(H * 0.45))))
            lr = int(rng.integers(int(14 * k), max(int(15 * k), int(38 * k))))
            dr.ellipse([lx - lr, ly - lr, lx + lr, ly + lr], fill=(255, 198, 110, 42))
        study = study.filter(ImageFilter.GaussianBlur(radius=max(3.0, 12.0 * k)))
        layer.alpha_composite(study)

        # Papan gabus berbingkai kayu di tengah
        cork = _load_prop("corkboard_bg.png")
        pad_x, pad_y = int(52 * k), int(42 * k)
        bw, bh = max(64, W - pad_x * 2), max(64, H - pad_y * 2)
        if cork is not None:
            cork_r = cork.resize((bw, bh), Image.Resampling.BILINEAR)
            layer.alpha_composite(cork_r, (pad_x, pad_y))
        dr_l = ImageDraw.Draw(layer, "RGBA")
        dr_l.rectangle([pad_x, pad_y, pad_x + bw, pad_y + bh], outline=(72, 46, 26, 255), width=max(4, int(14 * k)))

    elif style == "noir_detective_desk":
        if wood is not None:
            layer.alpha_composite(wood.resize((W, H), Image.Resampling.BILINEAR))
        else:
            ImageDraw.Draw(layer).rectangle([0, 0, W, H], fill=(32, 22, 16, 255))
        # Tumpukan lembaran arsip & koran miring di pinggir meja
        dr = ImageDraw.Draw(layer, "RGBA")
        dr.polygon([(int(W * 0.03), int(H * 0.08)), (int(W * 0.46), int(H * 0.04)),
                    (int(W * 0.48), int(H * 0.62)), (int(W * 0.05), int(H * 0.66))],
                   fill=(216, 206, 186, 65), outline=(90, 78, 60, 120))
        dr.polygon([(int(W * 0.54), int(H * 0.34)), (int(W * 0.96), int(H * 0.30)),
                    (int(W * 0.94), int(H * 0.94)), (int(W * 0.52), int(H * 0.96))],
                   fill=(208, 198, 178, 55), outline=(90, 78, 60, 110))

    else:  # historical_parchment
        if wood is not None:
            layer.alpha_composite(wood.resize((W, H), Image.Resampling.BILINEAR))
        if bool(it.get("deckled_edges", True)):
            # Bingkai tepi perkamen terbakar/sobek lembut di sekeliling peta
            dr = ImageDraw.Draw(layer, "RGBA")
            m = int(18 * k)
            dr.rectangle([0, 0, W, m], fill=(38, 25, 16, 170))
            dr.rectangle([0, H - m, W, H], fill=(38, 25, 16, 170))
            dr.rectangle([0, 0, m, H], fill=(38, 25, 16, 170))
            dr.rectangle([W - m, 0, W, H], fill=(38, 25, 16, 170))
            dr.rectangle([m, m, W - m, H - m], outline=(98, 66, 36, 180), width=max(2, int(4 * k)))

    if a < 0.99:
        ch = layer.getchannel("A")
        layer.putalpha(ch.point(lambda v: int(v * a)))

    comp = Image.alpha_composite(ctx.canvas.convert("RGBA"), layer)
    ctx.canvas.paste(comp.convert(ctx.canvas.mode), (0, 0))


# ===========================================================================
# 2. HISTORICAL EXPEDITION PROPS (brassCompass, antiqueTelescope, quillInkwell, postmarkStamp, classicSerifTitle)
# ===========================================================================
@register_element(
    "brassCompass",
    z_index=48,
    sfx="paper_flip",
    doc="Kompas saku kuningan antik dengan jarum berputar dinamis & drop shadow.",
    schema={
        "pos": "[fx, fy] (default [0.86, 0.78])",
        "size": "diameter px referensi 1080p (default 170)",
        "angle_from": "sudut jarum awal derajat (default -25)",
        "angle_to": "sudut jarum akhir derajat (default 18)",
    },
)
def draw_brass_compass(R, ctx, it):
    t = ctx.t
    t0, until = get_t(it, ctx.scene.get("start", 0.0)), get_until(it, ctx.send)
    if t < t0 or t >= until:
        return
    a = env(t, t0, until, 0.35, 0.35)
    if a <= 0.01:
        return
    body = _load_prop("brass_compass_body.png")
    needle = _load_prop("brass_compass_needle.png")
    if body is None or needle is None:
        return

    dur = max(0.1, until - t0)
    u = ease_out(clamp01((t - t0) / dur))
    ang = lerp(float(it.get("angle_from", -25.0)), float(it.get("angle_to", 18.0)), u)
    # Sedikit osilasi jarum magnetik
    ang += math.sin((t - t0) * 5.5) * 2.2 * max(0.0, 1.0 - u * 1.4)

    sz = max(48, int(round(float(it.get("size", 170)) * R.k)))
    pos = it.get("pos", [0.86, 0.78])
    cx, cy = float(pos[0]) * R.W, float(pos[1]) * R.H

    comp = body.resize((sz, sz), Image.Resampling.BILINEAR)
    nd_r = needle.rotate(-ang, resample=Image.Resampling.BICUBIC).resize((sz, sz), Image.Resampling.BILINEAR)
    comp.alpha_composite(nd_r)
    _paste_with_shadow(ctx.canvas, comp, cx, cy, alpha=a, shadow_offset=(12 * R.k, 16 * R.k), shadow_blur=10 * R.k)


@register_element(
    "antiqueTelescope",
    z_index=47,
    doc="Teropong kuningan klasik pembingkai sudut komposisi.",
    schema={"pos": "[fx, fy] (default [0.16, 0.84])", "width": "lebar px ref 1080p (default 280)", "tilt": "derajat (default -16)"},
)
def draw_antique_telescope(R, ctx, it):
    t = ctx.t
    t0, until = get_t(it, ctx.scene.get("start", 0.0)), get_until(it, ctx.send)
    if t < t0 or t >= until:
        return
    a = env(t, t0, until, 0.35, 0.35)
    tel = _load_prop("antique_telescope.png")
    if tel is None or a <= 0.01:
        return
    tw = max(80, int(round(float(it.get("width", 280)) * R.k)))
    th = max(28, int(round(tw * (tel.height / max(1, tel.width)))))
    sp = tel.resize((tw, th), Image.Resampling.BILINEAR).rotate(float(it.get("tilt", -16.0)), expand=True, resample=Image.Resampling.BICUBIC)
    pos = it.get("pos", [0.16, 0.84])
    _paste_with_shadow(ctx.canvas, sp, float(pos[0]) * R.W, float(pos[1]) * R.H, alpha=a, shadow_offset=(10 * R.k, 14 * R.k))


@register_element(
    "quillInkwell",
    z_index=47,
    doc="Pena bulu & wadah tinta kuningan klasik.",
    schema={"pos": "[fx, fy] (default [0.89, 0.24])", "size": "ukuran px ref 1080p (default 170)"},
)
def draw_quill_inkwell(R, ctx, it):
    t = ctx.t
    t0, until = get_t(it, ctx.scene.get("start", 0.0)), get_until(it, ctx.send)
    if t < t0 or t >= until:
        return
    a = env(t, t0, until, 0.35, 0.35)
    qi = _load_prop("quill_inkwell.png")
    if qi is None or a <= 0.01:
        return
    sz = max(48, int(round(float(it.get("size", 170)) * R.k)))
    sp = qi.resize((sz, int(sz * qi.height / max(1, qi.width))), Image.Resampling.BILINEAR)
    pos = it.get("pos", [0.89, 0.24])
    _paste_with_shadow(ctx.canvas, sp, float(pos[0]) * R.W, float(pos[1]) * R.H, alpha=a, shadow_offset=(10 * R.k, 14 * R.k))


@register_element(
    "postmarkStamp",
    z_index=36,
    sfx="stamp_thud",
    doc="Stempel pos arsip melingkar/persegi panjang bergaya historis.",
    schema={
        "pos": "[fx, fy] (default [0.76, 0.28])",
        "city": "nama kota/wilayah",
        "date": "tanggal historis",
        "size": "ukuran px ref 1080p (default 150)",
        "tilt": "rotasi derajat (default -12)",
    },
)
def draw_postmark_stamp(R, ctx, it):
    t = ctx.t
    t0, until = get_t(it, ctx.scene.get("start", 0.0)), get_until(it, ctx.send)
    if t < t0 or t >= until:
        return
    a = env(t, t0, until, 0.12, 0.30)
    if a <= 0.01:
        return
    pm = _load_prop("postmark_stamp.png")
    sz = max(60, int(round(float(it.get("size", 150)) * R.k)))
    stamp = pm.resize((sz, sz), Image.Resampling.BILINEAR).copy() if pm is not None else Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
    dr = ImageDraw.Draw(stamp, "RGBA")
    f_city = get_font("mono_bold", max(9, int(sz * 0.11)))
    f_date = get_font("mono", max(8, int(sz * 0.09)))
    city = str(it.get("city", "ARCHIVE")).upper()[:14]
    date_s = str(it.get("date", "1869")).upper()[:14]
    ink = (128, 38, 34, 210)
    tw_c = dr.textlength(city, font=f_city)
    tw_d = dr.textlength(date_s, font=f_date)
    dr.text(((sz - tw_c) * 0.5, sz * 0.44 - f_city.size * 0.4), city, font=f_city, fill=ink)
    dr.text(((sz - tw_d) * 0.5, sz * 0.62), date_s, font=f_date, fill=ink)
    stamp = stamp.rotate(float(it.get("tilt", -12.0)), expand=True, resample=Image.Resampling.BICUBIC)
    pos = it.get("pos", [0.76, 0.28])
    _paste_with_shadow(ctx.canvas, stamp, float(pos[0]) * R.W, float(pos[1]) * R.H, alpha=a * 0.85, shadow_offset=(2 * R.k, 2 * R.k), shadow_blur=2 * R.k, shadow_alpha=0.18)


@register_element(
    "classicSerifTitle",
    z_index=66,
    doc="Judul tipografi serif klasik (Playfair Display) dengan garis pemisah berornamen.",
    schema={
        "title": "Judul utama",
        "subtitle": "Subjudul italic",
        "pos": "[fx, fy] pusat (default [0.5, 0.18])",
        "color": "warna hex (default '#2B2116')",
        "accent": "warna garis pemisah hex (default '#B8862D')",
        "size": "ukuran font ref 1080p (default 56)",
    },
)
def draw_classic_serif_title(R, ctx, it):
    title = str(it.get("title", "")).strip()
    if not title:
        return
    t = ctx.t
    t0, until = get_t(it, ctx.scene.get("start", 0.0)), get_until(it, ctx.send)
    if t < t0 or t >= until:
        return
    a = env(t, t0, until, 0.40, 0.35)
    if a <= 0.01:
        return

    k = R.k
    sz = max(18, int(round(float(it.get("size", 56)) * k)))
    f_main = _load_serif_font(sz, italic=False)
    f_sub = _load_serif_font(max(12, int(sz * 0.46)), italic=True)
    sub = str(it.get("subtitle", "")).strip()
    c_main = _hex_rgb(it.get("color", "#2B2116"), (43, 33, 22))
    c_acc = _hex_rgb(it.get("accent", "#B8862D"), (184, 134, 45))

    layer = Image.new("RGBA", (R.W, R.H), (0, 0, 0, 0))
    dr = ImageDraw.Draw(layer, "RGBA")
    pos = it.get("pos", [0.5, 0.18])
    cx, cy = float(pos[0]) * R.W, float(pos[1]) * R.H
    tw = dr.textlength(title, font=f_main)
    dr.text((cx - tw * 0.5, cy - sz * 0.6), title, font=f_main, fill=(*c_main, int(245 * a)))

    # Garis pemisah berornamen berlian di tengah
    line_y = cy + sz * 0.55
    half_w = max(tw * 0.45, 90 * k)
    dr.line([(cx - half_w, line_y), (cx - 12 * k, line_y)], fill=(*c_acc, int(225 * a)), width=max(1, int(2 * k)))
    dr.line([(cx + 12 * k, line_y), (cx + half_w, line_y)], fill=(*c_acc, int(225 * a)), width=max(1, int(2 * k)))
    dr.polygon([(cx, line_y - 6 * k), (cx + 7 * k, line_y), (cx, line_y + 6 * k), (cx - 7 * k, line_y)], fill=(*c_acc, int(240 * a)))

    if sub:
        sw = dr.textlength(sub, font=f_sub)
        dr.text((cx - sw * 0.5, line_y + 12 * k), sub, font=f_sub, fill=(*c_main, int(215 * a)))

    comp = Image.alpha_composite(ctx.canvas.convert("RGBA"), layer)
    ctx.canvas.paste(comp.convert(ctx.canvas.mode), (0, 0))


# ===========================================================================
# 3. NOIR DETECTIVE & CORKBOARD EVIDENCE (polaroidEvidence, yarnConnection, deskProps)
# ===========================================================================
@register_element(
    "polaroidEvidence",
    z_index=44,
    sfx="camera_shutter",
    doc="Kartu foto Polaroid investigasi bertekstur, sidik jari, paperclip/pushpin & bayangan.",
    schema={
        "src": "path foto (opsional; fallback placeholder arsip jika kosong)",
        "caption": "teks tulisan tangan di bawah foto",
        "pos": "[fx, fy] (default [0.28, 0.42])",
        "width": "lebar px ref 1080p (default 260)",
        "tilt": "rotasi derajat (default -6)",
        "pin": "red | brass | silver | paperclip | none (default red)",
    },
)
def draw_polaroid_evidence(R, ctx, it):
    t = ctx.t
    t0, until = get_t(it, ctx.scene.get("start", 0.0)), get_until(it, ctx.send)
    if t < t0 or t >= until:
        return
    a = env(t, t0, until, 0.28, 0.28)
    if a <= 0.01:
        return

    k = R.k
    pw = max(100, int(round(float(it.get("width", 260)) * k)))
    pad = max(8, int(round(pw * 0.065)))
    foot = max(24, int(round(pw * 0.22)))
    ph = pw - pad * 2
    card_w, card_h = pw, ph + pad + foot

    card = Image.new("RGBA", (card_w, card_h), (242, 238, 228, 255))
    dr = ImageDraw.Draw(card, "RGBA")
    dr.rectangle([0, 0, card_w - 1, card_h - 1], outline=(196, 188, 172, 235), width=max(1, int(2 * k)))

    src = str(it.get("src", "")).strip()
    resolved = R.resolve_path(src) if (src and hasattr(R, "resolve_path")) else src
    if resolved and os.path.isfile(resolved):
        photo = Image.open(resolved).convert("RGB").resize((pw - pad * 2, ph), Image.Resampling.BILINEAR)
        card.paste(photo, (pad, pad))
    else:
        # Placeholder arsip monokrom bertekstur
        dr.rectangle([pad, pad, pad + (pw - pad * 2), pad + ph], fill=(42, 46, 52, 255))
        dr.line([(pad + 18 * k, pad + ph * 0.72), (pad + pw * 0.45, pad + ph * 0.38), (pad + pw * 0.80, pad + ph * 0.65)],
                fill=(90, 96, 104, 200), width=max(2, int(3 * k)))

    # Sidik jari / noda halus pada bingkai kertas
    dr.ellipse([card_w - int(36 * k), card_h - int(30 * k), card_w - int(10 * k), card_h - int(8 * k)], fill=(150, 128, 102, 32))

    cap = str(it.get("caption", "")).strip()
    if cap:
        f_cap = _load_serif_font(max(11, int(15 * k)), italic=True)
        dr.text((pad + int(4 * k), pad + ph + int(8 * k)), cap[:26], font=f_cap, fill=(38, 34, 30, 235))

    tilt = float(it.get("tilt", -6.0))
    card_rot = card.rotate(tilt, expand=True, resample=Image.Resampling.BICUBIC)
    pos = it.get("pos", [0.28, 0.42])
    cx, cy = float(pos[0]) * R.W, float(pos[1]) * R.H
    _paste_with_shadow(ctx.canvas, card_rot, cx, cy, alpha=a, shadow_offset=(12 * k, 16 * k), shadow_blur=12 * k)

    # Pin / paperclip di bagian atas foto
    pin_kind = str(it.get("pin", "red")).lower().strip()
    pin_map = {
        "red": "pushpin_red.png",
        "brass": "pushpin_brass.png",
        "silver": "pushpin_silver.png",
        "paperclip": "paperclip_metal.png",
    }
    if pin_kind in pin_map:
        p_img = _load_prop(pin_map[pin_kind])
        if p_img is not None:
            psz = max(20, int(round(36 * k)))
            p_r = p_img.resize((psz, int(psz * p_img.height / max(1, p_img.width))), Image.Resampling.BILINEAR)
            _paste_with_shadow(ctx.canvas, p_r, cx, cy - card_rot.height * 0.42, alpha=a, shadow_offset=(4 * k, 6 * k), shadow_blur=4 * k)


@register_element(
    "yarnConnection",
    z_index=46,
    sfx="data_pop",
    doc="Benang merah/multi-warna/tembaga 3D dengan catenary sag & bayangan jatuh di atas peta.",
    schema={
        "from": "[fx, fy]",
        "to": "[fx, fy]",
        "color": "red | blue | green | copper | #hex (default red)",
        "sag": "kelengkungan catenary px ref 1080p (default 34)",
        "pins": "true/false gambar paku payung di ujung (default true)",
    },
)
def draw_yarn_connection(R, ctx, it):
    t = ctx.t
    t0, until = get_t(it, ctx.scene.get("start", 0.0)), get_until(it, ctx.send)
    if t < t0 or t >= until:
        return
    a = env(t, t0, until, 0.15, 0.25)
    if a <= 0.01:
        return

    k = R.k
    dur = max(0.15, float(it.get("draw_dur", 0.65)))
    prog = ease_out(clamp01((t - t0) / dur))

    p0 = it.get("from", [0.25, 0.40])
    p1 = it.get("to", [0.70, 0.55])
    x0, y0 = float(p0[0]) * R.W, float(p0[1]) * R.H
    x1, y1 = float(p1[0]) * R.W, float(p1[1]) * R.H

    sag = float(it.get("sag", 34.0)) * k
    steps = 36
    pts: List[Tuple[float, float]] = []
    max_step = max(2, int(round(steps * prog)))
    for i in range(max_step + 1):
        u = i / float(steps)
        px = lerp(x0, x1, u)
        # Catenary sag (parabola halus ke bawah)
        py = lerp(y0, y1, u) + 4.0 * sag * u * (1.0 - u)
        pts.append((px, py))

    color_map = {
        "red": (196, 32, 32),
        "blue": (46, 125, 210),
        "green": (42, 148, 86),
        "copper": (194, 118, 62),
    }
    c_str = str(it.get("color", "red")).lower().strip()
    rgb = color_map.get(c_str) or _hex_rgb(c_str, (196, 32, 32))

    # 1. Bayangan benang jatuh di atas permukaan peta (offset bawah-kanan + blur)
    sh_layer = Image.new("RGBA", (R.W, R.H), (0, 0, 0, 0))
    sh_dr = ImageDraw.Draw(sh_layer, "RGBA")
    sh_pts = [(x + 8 * k, y + 14 * k) for x, y in pts]
    sh_dr.line(sh_pts, fill=(0, 0, 0, int(115 * a)), width=max(2, int(round(4.5 * k))), joint="curve")
    sh_layer = sh_layer.filter(ImageFilter.GaussianBlur(radius=max(1.0, 3.5 * k)))

    # 2. Benang utama + highlight serat halus
    fg_layer = Image.new("RGBA", (R.W, R.H), (0, 0, 0, 0))
    fg_dr = ImageDraw.Draw(fg_layer, "RGBA")
    w_yarn = max(2, int(round(4.0 * k)))
    fg_dr.line(pts, fill=(*rgb, int(245 * a)), width=w_yarn, joint="curve")
    hi_col = (min(255, rgb[0] + 45), min(255, rgb[1] + 45), min(255, rgb[2] + 45), int(145 * a))
    fg_dr.line([(x, y - 0.8 * k) for x, y in pts], fill=hi_col, width=max(1, int(1.2 * k)), joint="curve")

    comp = Image.alpha_composite(ctx.canvas.convert("RGBA"), sh_layer)
    comp = Image.alpha_composite(comp, fg_layer)
    ctx.canvas.paste(comp.convert(ctx.canvas.mode), (0, 0))

    if bool(it.get("pins", True)):
        pin = _load_prop("pushpin_red.png" if c_str in ("red", "copper") else "pushpin_silver.png")
        if pin is not None:
            psz = max(18, int(round(28 * k)))
            pr = pin.resize((psz, psz), Image.Resampling.BILINEAR)
            _paste_with_shadow(ctx.canvas, pr, x0, y0, alpha=a, shadow_offset=(3 * k, 5 * k), shadow_blur=3 * k)
            if prog > 0.92:
                _paste_with_shadow(ctx.canvas, pr, x1, y1, alpha=a, shadow_offset=(3 * k, 5 * k), shadow_blur=3 * k)


@register_element(
    "deskProps",
    z_index=49,
    doc="Properti meja investigasi (magnifying_glass refraksi | coffee_cup | coffee_stain | wooden_pen | notebook_scrap).",
    schema={
        "kind": "magnifying_glass | coffee_cup | coffee_stain | wooden_pen | notebook_scrap",
        "pos": "[fx, fy]",
        "size": "ukuran px ref 1080p (default 200)",
        "label": "teks catatan (untuk notebook_scrap, mis. '???' atau 'CASE FILE')",
    },
)
def draw_desk_props(R, ctx, it):
    t = ctx.t
    t0, until = get_t(it, ctx.scene.get("start", 0.0)), get_until(it, ctx.send)
    if t < t0 or t >= until:
        return
    a = env(t, t0, until, 0.30, 0.30)
    if a <= 0.01:
        return

    k = R.k
    kind = str(it.get("kind", "magnifying_glass")).lower().strip()
    pos = it.get("pos", [0.78, 0.72])
    cx, cy = float(pos[0]) * R.W, float(pos[1]) * R.H
    sz = max(48, int(round(float(it.get("size", 200)) * k)))

    if kind == "magnifying_glass":
        # Efek refraksi/pembesaran halus di dalam lingkaran lensa pada peta di bawahnya
        rad = int(sz * 0.25)
        x0, y0 = max(0, int(cx - rad)), max(0, int(cy - rad))
        x1, y1 = min(R.W, int(cx + rad)), min(R.H, int(cy + rad))
        if x1 - x0 > 12 and y1 - y0 > 12:
            cw, ch = x1 - x0, y1 - y0
            inner_w, inner_h = max(6, int(cw / 1.28)), max(6, int(ch / 1.28))
            ix0 = int(cx - inner_w * 0.5)
            iy0 = int(cy - inner_h * 0.5)
            ix0 = max(0, min(R.W - inner_w, ix0))
            iy0 = max(0, min(R.H - inner_h, iy0))
            zoomed = ctx.canvas.crop((ix0, iy0, ix0 + inner_w, iy0 + inner_h)).resize((cw, ch), Image.Resampling.BICUBIC).convert("RGBA")
            l_mask = Image.new("L", (cw, ch), 0)
            ImageDraw.Draw(l_mask).ellipse([2, 2, cw - 3, ch - 3], fill=int(235 * a))
            zoomed.putalpha(l_mask)
            comp = ctx.canvas.convert("RGBA")
            comp.alpha_composite(zoomed, (x0, y0))
            ctx.canvas.paste(comp.convert(ctx.canvas.mode), (0, 0))
        mg = _load_prop("magnifying_glass.png")
        if mg is not None:
            sp = mg.resize((sz, sz), Image.Resampling.BILINEAR)
            _paste_with_shadow(ctx.canvas, sp, cx, cy, alpha=a, shadow_offset=(14 * k, 18 * k), shadow_blur=12 * k)

    elif kind == "coffee_cup":
        cc = _load_prop("coffee_cup.png")
        if cc is not None:
            _paste_with_shadow(ctx.canvas, cc.resize((sz, sz), Image.Resampling.BILINEAR), cx, cy, alpha=a, shadow_offset=(14 * k, 18 * k))

    elif kind == "coffee_stain":
        cs = _load_prop("coffee_stain.png")
        if cs is not None:
            _paste_with_shadow(ctx.canvas, cs.resize((sz, sz), Image.Resampling.BILINEAR), cx, cy, alpha=a * 0.78, shadow_offset=(0, 0), shadow_blur=1.0, shadow_alpha=0.0)

    elif kind == "wooden_pen":
        pen = Image.new("RGBA", (sz, max(24, int(sz * 0.14))), (0, 0, 0, 0))
        dp = ImageDraw.Draw(pen, "RGBA")
        ph = pen.height
        dp.rectangle([int(sz * 0.15), int(ph * 0.25), int(sz * 0.88), int(ph * 0.75)], fill=(208, 152, 62, 255), outline=(92, 64, 24, 255), width=2)
        dp.polygon([(int(sz * 0.15), int(ph * 0.25)), (int(sz * 0.03), ph // 2), (int(sz * 0.15), int(ph * 0.75))], fill=(235, 206, 164, 255))
        dp.polygon([(int(sz * 0.06), int(ph * 0.39)), (int(sz * 0.03), ph // 2), (int(sz * 0.06), int(ph * 0.61))], fill=(32, 32, 36, 255))
        dp.rectangle([int(sz * 0.88), int(ph * 0.23), int(sz * 0.96), int(ph * 0.77)], fill=(190, 96, 92, 255))
        pen_r = pen.rotate(float(it.get("tilt", 24.0)), expand=True, resample=Image.Resampling.BICUBIC)
        _paste_with_shadow(ctx.canvas, pen_r, cx, cy, alpha=a, shadow_offset=(6 * k, 9 * k), shadow_blur=5 * k)

    elif kind == "notebook_scrap":
        nw, nh = sz, int(sz * 0.72)
        note = Image.new("RGBA", (nw, nh), (244, 238, 218, 255))
        dn = ImageDraw.Draw(note, "RGBA")
        for ly in range(int(nh * 0.22), nh - 8, max(12, int(20 * k))):
            dn.line([(8, ly), (nw - 8, ly)], fill=(140, 170, 210, 120), width=1)
        dn.line([(int(nw * 0.16), 0), (int(nw * 0.16), nh)], fill=(210, 95, 95, 130), width=2)
        lbl = str(it.get("label", "CASE FILE // ???"))
        f_nt = get_font("mono_bold", max(11, int(16 * k)))
        dn.text((int(nw * 0.22), int(nh * 0.32)), lbl[:18], font=f_nt, fill=(42, 34, 30, 235))
        note_r = note.rotate(float(it.get("tilt", -4.0)), expand=True, resample=Image.Resampling.BICUBIC)
        _paste_with_shadow(ctx.canvas, note_r, cx, cy, alpha=a, shadow_offset=(8 * k, 12 * k))


# ===========================================================================
# 4. DESK LIGHTING RIG (Warm Tungsten Spotlight + Chiaroscuro + Dust Motes)
# ===========================================================================
class DeskLightingRig:
    """Pencahayaan lampu meja directional (2800K-3200K) + dust motes + tekstur overlay."""

    @staticmethod
    def apply(
        canvas: Image.Image,
        focus_xy: Tuple[float, float] = (0.45, 0.45),
        warmth: float = 0.65,
        falloff: float = 0.62,
        dust_motes: bool = True,
        t: float = 0.0,
        paper_overlay: float = 0.14,
    ) -> Image.Image:
        W, H = canvas.size
        arr = np.asarray(canvas.convert("RGB"), dtype=np.float32)

        # Directional tungsten beam mask (1/4 resolusi lalu bilinear untuk kecepatan tinggi)
        dw, dh = max(64, W // 4), max(36, H // 4)
        yy, xx = np.mgrid[0:dh, 0:dw].astype(np.float32)
        nx = xx / max(1.0, float(dw))
        ny = yy / max(1.0, float(dh))
        aspect = W / max(1.0, float(H))
        dist = np.hypot((nx - focus_xy[0]) * aspect, ny - focus_xy[1])
        beam = np.clip(1.0 - (dist / 0.85) ** 1.4, 0.0, 1.0)
        dark = max(0.18, 1.0 - float(falloff))
        luma = dark + (1.0 - dark) * beam

        # Warm tungsten tint (2800K-3200K) di titik sorotan, lebih dingin di bayangan
        tint = np.zeros((dh, dw, 3), dtype=np.float32)
        tint[..., 0] = luma * (1.0 + 0.16 * warmth * beam)
        tint[..., 1] = luma * (1.0 + 0.05 * warmth * beam)
        tint[..., 2] = luma * (1.0 - 0.12 * warmth * (1.0 - beam * 0.5))

        tint_full = np.asarray(
            Image.fromarray(np.clip(tint * 128.0, 0, 255).astype(np.uint8), "RGB").resize((W, H), Image.Resampling.BILINEAR),
            dtype=np.float32,
        ) / 128.0
        lit = np.clip(arr * tint_full, 0, 255).astype(np.uint8)
        out = Image.fromarray(lit, mode="RGB")

        # Subtle dust motes di dalam sorotan lampu meja
        if dust_motes:
            dust_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            dr = ImageDraw.Draw(dust_layer, "RGBA")
            for idx_d in range(28):
                bx = ((idx_d * 173 + t * (12.0 + (idx_d % 5) * 4.0)) % W)
                by = ((idx_d * 97 + math.sin(t * 0.8 + idx_d) * 28.0) % H)
                r_d = max(1, int(round((1.2 + (idx_d % 3) * 0.9) * (W / 1920.0))))
                al = int(28 + 38 * max(0.0, math.sin(t * 1.3 + idx_d * 0.7)))
                dr.ellipse([bx - r_d, by - r_d, bx + r_d, by + r_d], fill=(255, 232, 185, al))
            out = Image.alpha_composite(out.convert("RGBA"), dust_layer).convert("RGB")

        # Integrasi tekstur kertas/vignette dari assets/textures/
        if paper_overlay > 0.01:
            ptex = _load_tex("paper_crumpled.png")
            if ptex is not None:
                p_arr = np.asarray(ptex.convert("RGB").resize((W, H), Image.Resampling.BILINEAR), dtype=np.float32) / 255.0
                o_arr = np.asarray(out, dtype=np.float32)
                o_arr = o_arr * (1.0 - paper_overlay + paper_overlay * p_arr)
                out = Image.fromarray(np.clip(o_arr, 0, 255).astype(np.uint8), mode="RGB")

        return out


@register_element(
    "deskLighting",
    z_index=90,
    doc="DeskLightingRig: pencahayaan lampu meja tungsten hangat (2800-3200K), chiaroscuro falloff, & dust motes.",
    schema={
        "focus": "[fx, fy] titik sorotan lampu (default [0.46, 0.44])",
        "warmth": "kehangatan tungsten 0..1 (default 0.65)",
        "falloff": "kegelapan tepi 0..0.85 (default 0.58)",
        "dust_motes": "true/false partikel debu melayang (default true)",
        "paper_overlay": "opasitas tekstur kertas 0..0.4 (default 0.12)",
    },
)
def draw_desk_lighting(R, ctx, it):
    t = ctx.t
    t0, until = get_t(it, ctx.scene.get("start", 0.0)), get_until(it, ctx.send)
    if t < t0 or t >= until:
        return
    a = env(t, t0, until, 0.25, 0.25)
    if a <= 0.01:
        return
    f = it.get("focus", [0.46, 0.44])
    lit = DeskLightingRig.apply(
        ctx.canvas,
        focus_xy=(float(f[0]), float(f[1])),
        warmth=float(it.get("warmth", 0.65)) * a,
        falloff=float(it.get("falloff", 0.58)) * a,
        dust_motes=bool(it.get("dust_motes", True)),
        t=t,
        paper_overlay=float(it.get("paper_overlay", 0.12)) * a,
    )
    ctx.canvas.paste(lit, (0, 0))
