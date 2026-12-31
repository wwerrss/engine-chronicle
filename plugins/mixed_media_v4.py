# -*- coding: utf-8 -*-
"""
plugins/mixed_media_v4.py - Pilar #3: Media Campuran & Kartu Sumber Dokumenter
==============================================================================
Elemen terdaftar:
- sourceCard          : Kartu kredit sumber resmi ala Vox & DW (anti-tabrakan subtitle)
- archiveFrame        : Bingkai foto arsip dengan Ken Burns, sorotan highlighter, & kredit sumber
- interviewLowerThird : Lower-third narasumber wawancara (gaya vox | dw | netflix)
"""
from __future__ import annotations
import logging

import math
import os
import re
from typing import Any, Dict, Optional, Tuple
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter
logger = logging.getLogger(__name__)

_TEX_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "textures")
_MM_TEX_CACHE: Dict[Tuple[str, int, int], Image.Image] = {}


def _get_paper_texture(name: str, size: Tuple[int, int]) -> Optional[Image.Image]:
    """Muat tekstur overlay dari assets/textures/ dengan cache berbatas."""
    w, h = int(size[0]), int(size[1])
    key = (name, w, h)
    if key in _MM_TEX_CACHE:
        return _MM_TEX_CACHE[key]
    fpath = os.path.join(_TEX_DIR, name)
    if not os.path.isfile(fpath):
        return None
    try:
        im = Image.open(fpath).convert("RGBA")
        if im.size != (w, h):
            im = im.resize((w, h), Image.Resampling.BILINEAR)
        if len(_MM_TEX_CACHE) >= 12:
            _MM_TEX_CACHE.pop(next(iter(_MM_TEX_CACHE)))
        _MM_TEX_CACHE[key] = im
        return im
    except Exception as _exc:
        logger.warning("[_get_paper_texture] gagal mengakses berkas/direktori: %s", _exc)
        return None


def _composite_layer(canvas, layer, dest=(0, 0)):
    from PIL import Image as _PILImage
    if canvas.mode == "RGBA":
        canvas.alpha_composite(layer, dest)
    else:
        if dest != (0, 0) or layer.size != canvas.size:
            full = _PILImage.new("RGBA", canvas.size, (0, 0, 0, 0))
            full.paste(layer, (int(dest[0]), int(dest[1])))
            layer = full
        comp = _PILImage.alpha_composite(canvas.convert("RGBA"), layer)
        canvas.paste(comp.convert(canvas.mode), (0, 0))

def _safe_font(R, style: str, size: int):
    from PIL import ImageFont
    try:
        from render import get_font
        return get_font(style, max(8, int(size)))
    except Exception as _exc:
        logger.warning("[_safe_font] gagal memuat modul opsional (render): %s", _exc)
        try:
            from render import get_font
            return get_font("sans", max(8, int(size)))
        except Exception as _exc:
            logger.warning("[_safe_font] gagal memuat modul opsional (render): %s", _exc)
            return ImageFont.load_default()

try:
    from render import register_element
except ImportError as _exc:
    logger.warning("[module_init] gagal memuat modul opsional (render): %s", _exc)
    import __main__
    register_element = getattr(__main__, "register_element")



def _detect_scene_lang(ctx, it) -> str:
    explicit = str(it.get("lang") or (getattr(ctx, "scene", None) or {}).get("lang") or "").strip().lower()
    if explicit.startswith("en"):
        return "en"
    if explicit.startswith("id"):
        return "id"
    caps = (getattr(ctx, "scene", None) or {}).get("caption") or []
    sample = " ".join(str(c.get("text", "")) for c in caps if isinstance(c, dict)).lower()
    words = set(re.findall(r"[a-z]+", sample))
    en_hits = len(words & {"the", "and", "of", "in", "to", "is", "was", "for", "with", "that", "from"})
    id_hits = len(words & {"yang", "dan", "di", "dari", "untuk", "dengan", "ini", "itu", "pada", "adalah"})
    return "en" if en_hits > id_hits else "id"

def _hex_rgb(h: str, default: Tuple[int, int, int] = (244, 185, 66)) -> Tuple[int, int, int]:
    s = str(h or "").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) != 6:
        return default
    return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))


@register_element(
    "sourceCard",
    z_index=32,
    sfx="tick",
    doc="Kartu sumber data/arsip di sudut layar ala Vox & DW.",
    schema={
        "source": "nama sumber (mis. 'UNCLOS 1982 / Kemenlu RI')",
        "year": "tahun publikasi/dokumen (opsional)",
        "corner": "bottom-right | bottom-left | top-right (default bottom-right)",
    },
)
def draw_source_card(R, ctx, it):
    src_txt = str(it.get("source", "")).strip()
    if not src_txt:
        return
    t = ctx.t
    t0 = float(it.get("t", (getattr(ctx, "scene", None) or {}).get("start", 0.0)))
    until = float(it.get("until", ctx.send))
    if t < t0 or t >= until:
        return

    alpha = min(1.0, (t - t0) / 0.3) * min(1.0, (until - t) / 0.3)
    if alpha <= 0.01:
        return

    yr = str(it.get("year", "")).strip()
    _loc = str(getattr(R, "locale", "") or (getattr(R, "meta", None) or {}).get("locale", "")).lower()
    prefix_src = "SOURCE" if (_loc.startswith("en") or _detect_scene_lang(ctx, it) == "en") else "SUMBER"
    full_label = f"{prefix_src}: {src_txt}" + (f" ({yr})" if yr else "")
    k = R.k
    layer = Image.new("RGBA", (R.W, R.H), (0, 0, 0, 0))
    dr = ImageDraw.Draw(layer, "RGBA")
    font = _safe_font(R, "mono_bold", max(18, int(22.0 * k)))

    tw = dr.textlength(full_label, font=font)
    pad_x, pad_y = 16 * k, 10 * k
    bw = tw + pad_x * 2 + 6 * k
    bh = font.size + pad_y * 2

    corner = str(it.get("corner", "bottom-right")).lower()
    if "left" in corner:
        bx = 64 * k
    else:
        bx = R.W - bw - 64 * k

    if "top" in corner:
        by = 24 * k
    else:
        by = R.H - bh - 48 * k

    # Hindari subtitle di bawah layar secara otomatis
    if hasattr(R, "box_overlaps") and R.box_overlaps((bx, by, bx + bw, by + bh), pad=4 * k):
        by = R.H * 0.77 if "bottom" in corner else R.H * 0.24
    if hasattr(R, "reserve_layout_box"):
        R.reserve_layout_box((bx, by, bx + bw, by + bh))

    dr.rounded_rectangle([bx, by, bx + bw, by + bh], radius=int(4 * k), fill=(10, 14, 22, int(205 * alpha)), outline=(148, 163, 184, int(110 * alpha)), width=1)
    dr.rectangle([bx, by, bx + 4 * k, by + bh], fill=(244, 185, 66, int(235 * alpha)))
    dr.text((bx + pad_x + 4 * k, by + pad_y), full_label, font=font, fill=(226, 232, 240, int(235 * alpha)))
    _composite_layer(ctx.canvas, layer)


@register_element(
    "archiveFrame",
    z_index=28,
    sfx="paper",
    doc="Bingkai foto arsip dengan efek Ken Burns, sorotan kuning dokumen, dan kredit sumber.",
    schema={
        "src": "path gambar arsip (.jpg/.png)",
        "pos": "[x_frac, y_frac] pusat bingkai (default [0.72, 0.48])",
        "width": "lebar bingkai dalam pecahan layar (default 0.42)",
        "caption": "keterangan foto arsip",
        "source": "kredit sumber arsip (mis. 'Arsip Nasional / 1945')",
        "zoom_from": "skala Ken Burns awal (default 1.0)",
        "zoom_to": "skala Ken Burns akhir (default 1.14)",
        "highlight_box": "[x0, y0, x1, y1] rasio 0..1 kotak sorot kuning di atas dokumen (opsional)",
    },
)
def draw_archive_frame(R, ctx, it):
    src = str(it.get("src", "")).strip()
    if not src:
        return
    resolved = R.resolve_path(src) if hasattr(R, "resolve_path") else src
    if not os.path.isfile(resolved):
        return

    t = ctx.t
    t0 = float(it.get("t", (getattr(ctx, "scene", None) or {}).get("start", 0.0)))
    until = float(it.get("until", ctx.send))
    if t < t0 or t >= until:
        return

    dur = max(0.2, until - t0)
    u = max(0.0, min(1.0, (t - t0) / dur))
    alpha = min(1.0, (t - t0) / 0.4) * min(1.0, (until - t) / 0.35)
    if alpha <= 0.01:
        return

    k = R.k
    im = Image.open(resolved).convert("RGB")
    if it.get("sepia", False):
        im = ImageEnhance.Color(im).enhance(0.25)

    fw = int(float(it.get("width", 0.42)) * R.W)
    aspect = im.height / max(1, im.width)
    fh = int(fw * aspect)

    # Efek Ken Burns (pan & zoom halus di dalam bingkai)
    z0 = float(it.get("zoom_from", 1.0))
    z1 = float(it.get("zoom_to", 1.14))
    zf = z0 + (z1 - z0) * u
    crop_w = max(10, int(im.width / zf))
    crop_h = max(10, int(im.height / zf))
    cx_off = int((im.width - crop_w) * (0.35 + 0.30 * u))
    cy_off = int((im.height - crop_h) * (0.35 + 0.30 * u))
    cropped = im.crop((cx_off, cy_off, cx_off + crop_w, cy_off + crop_h)).resize((fw, fh), Image.LANCZOS)

    pos = it.get("pos") or [0.72, 0.48]
    pad = int(12 * k)
    foot_h = int(42 * k) if (it.get("caption") or it.get("source")) else int(12 * k)
    card_w = fw + pad * 2
    card_h = fh + pad + foot_h

    bx = int(float(pos[0]) * R.W - card_w * 0.5)
    by = int(float(pos[1]) * R.H - card_h * 0.5)
    bx = max(int(16 * k), min(R.W - card_w - int(16 * k), bx))
    by = max(int(16 * k), min(R.H - card_h - int(16 * k), by))
    if hasattr(R, "reserve_layout_box"):
        R.reserve_layout_box((bx, by, bx + card_w, by + card_h))

    layer = Image.new("RGBA", (R.W, R.H), (0, 0, 0, 0))
    dr = ImageDraw.Draw(layer, "RGBA")
    # Bayangan & bingkai arsip kertas hangat + tekstur paper_crumpled jika tersedia
    dr.rounded_rectangle([bx + 6 * k, by + 8 * k, bx + card_w + 6 * k, by + card_h + 8 * k], radius=int(6 * k), fill=(0, 0, 0, int(130 * alpha)))
    dr.rounded_rectangle([bx, by, bx + card_w, by + card_h], radius=int(6 * k), fill=(242, 237, 226, int(245 * alpha)), outline=(180, 170, 150, int(220 * alpha)), width=max(1, int(1.5 * k)))
    tex_paper = _get_paper_texture("paper_crumpled.png", (int(card_w), int(card_h)))
    if tex_paper is not None:
        tex_alpha = tex_paper.copy()
        tex_alpha.putalpha(int(36 * alpha))
        layer.alpha_composite(tex_alpha, (int(bx), int(by)))

    photo_rgba = cropped.convert("RGBA")
    photo_rgba.putalpha(int(255 * alpha))
    layer.paste(photo_rgba, (bx + pad, by + pad), photo_rgba)

    # Kotak sorotan highlighter kuning di atas kutipan dokumen arsip
    hbox = it.get("highlight_box")
    if isinstance(hbox, (list, tuple)) and len(hbox) == 4 and u > 0.15:
        hu = min(1.0, (u - 0.15) / 0.35)
        hx0 = bx + pad + float(hbox[0]) * fw
        hy0 = by + pad + float(hbox[1]) * fh
        hx1 = hx0 + (float(hbox[2]) - float(hbox[0])) * fw * hu
        hy1 = by + pad + float(hbox[3]) * fh
        dr.rectangle([hx0, hy0, hx1, hy1], fill=(253, 224, 71, int(105 * alpha)))

    f_cap = _safe_font(R, "serif_italic", max(11, int(13 * k)))
    f_src = _safe_font(R, "mono_bold", max(9, int(10.5 * k)))
    ty = by + pad + fh + int(6 * k)
    if it.get("caption"):
        dr.text((bx + pad, ty), str(it["caption"]), font=f_cap, fill=(30, 32, 36, int(240 * alpha)))
        ty += int(16 * k)
    if it.get("source"):
        prefix_arc = "ARCHIVE" if _detect_scene_lang(ctx, it) == "en" else "ARSIP"
        dr.text((bx + pad, ty), f"{prefix_arc}: {it['source']}", font=f_src, fill=(100, 92, 78, int(225 * alpha)))

    _composite_layer(ctx.canvas, layer)


@register_element(
    "interviewLowerThird",
    z_index=33,
    sfx="whoosh",
    doc="Lower-third narasumber wawancara dokumenter (gaya vox | dw | netflix).",
    schema={
        "name": "Nama Narasumber",
        "role": "Jabatan / Keterangan",
        "style": "vox | dw | netflix (default vox)",
        "accent": "warna aksen hex (default '#F4B942')",
    },
)
def draw_interview_lower_third(R, ctx, it):
    name = str(it.get("name", "")).strip()
    if not name:
        return
    t = ctx.t
    t0 = float(it.get("t", (getattr(ctx, "scene", None) or {}).get("start", 0.0)))
    until = float(it.get("until", min(ctx.send, t0 + 5.0)))
    if t < t0 or t >= until:
        return

    slide = min(1.0, (t - t0) / 0.35)
    slide = 1.0 - (1.0 - slide) ** 3
    alpha = slide * min(1.0, (until - t) / 0.3)
    if alpha <= 0.01:
        return

    k = R.k
    role = str(it.get("role", "")).strip()
    style = str(it.get("style", "vox")).strip().lower()
    default_acc = "#E50914" if style == "netflix" else ("#0099FF" if style == "dw" else "#F4B942")
    accent = _hex_rgb(it.get("accent") or default_acc)

    layer = Image.new("RGBA", (R.W, R.H), (0, 0, 0, 0))
    dr = ImageDraw.Draw(layer, "RGBA")
    f_nm = _safe_font(R, "sans_bold", max(16, int(22 * k)))
    f_rl = _safe_font(R, "mono" if style == "vox" else "sans", max(11, int(13 * k)))

    bw = max(dr.textlength(name, font=f_nm), dr.textlength(role, font=f_rl)) + 40 * k
    bh = (60 if role else 38) * k
    bx = 36 * k - (1.0 - slide) * 40 * k
    by = R.H - bh - 38 * k
    if hasattr(R, "box_overlaps") and R.box_overlaps((bx, by, bx + bw, by + bh), pad=4 * k):
        by = R.H * 0.74
    if hasattr(R, "reserve_layout_box"):
        R.reserve_layout_box((bx, by, bx + bw, by + bh))

    if style == "dw":
        # Gaya DW: bar dua-lapis tegas tanpa sudut membulat
        top_h = 34 * k
        dr.rectangle([bx, by, bx + bw, by + top_h], fill=(242, 245, 250, int(242 * alpha)))
        dr.rectangle([bx, by, bx + 7 * k, by + bh], fill=accent + (int(255 * alpha),))
        dr.text((bx + 18 * k, by + 6 * k), name, font=f_nm, fill=(15, 23, 42, int(250 * alpha)))
        if role:
            dr.rectangle([bx + 7 * k, by + top_h, bx + bw, by + bh], fill=(15, 32, 65, int(235 * alpha)))
            dr.text((bx + 18 * k, by + top_h + 5 * k), role.upper(), font=f_rl, fill=(226, 232, 240, int(240 * alpha)))
    elif style == "netflix":
        # Gaya Netflix: panel sinematik gelap minimalis dengan aksen garis tipis
        dr.rectangle([bx, by, bx + bw, by + bh], fill=(8, 10, 14, int(205 * alpha)))
        dr.rectangle([bx, by, bx + bw, by + max(1, int(2 * k))], fill=accent + (int(235 * alpha),))
        dr.text((bx + 16 * k, by + 9 * k), name.upper(), font=f_nm, fill=(255, 255, 255, int(250 * alpha)))
        if role:
            dr.text((bx + 16 * k, by + 35 * k), role, font=f_rl, fill=(203, 213, 225, int(230 * alpha)))
    else:
        # Gaya Vox (default): kartu editorial gelap membulat dengan bilah aksen kiri
        dr.rounded_rectangle([bx, by, bx + bw, by + bh], radius=int(6 * k), fill=(12, 17, 26, int(225 * alpha)))
        dr.rectangle([bx, by, bx + 6 * k, by + bh], fill=accent + (int(250 * alpha),))
        dr.text((bx + 18 * k, by + 8 * k), name, font=f_nm, fill=(255, 255, 255, int(248 * alpha)))
        if role:
            dr.text((bx + 18 * k, by + 34 * k), role, font=f_rl, fill=accent + (int(235 * alpha),))

    _composite_layer(ctx.canvas, layer)
