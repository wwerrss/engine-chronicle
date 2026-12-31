# -*- coding: utf-8 -*-
"""
plugins/vintage_dossier_fx.py (v1.0) — Vintage Dossier Documentary Studio Pack
===============================================================================
Adaptasi native Python PIL/NumPy dari arsitektur Vintage Dossier (tokens.ts & kit.tsx)
dengan prefiks `vd*` (bebas bentrok dengan seluruh plugin lain).
"""
from __future__ import annotations

import logging
import math
import os
import random
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from render import (
    ELEMENT_REGISTRY,
    clamp01,
    get_font,
    get_t,
    get_until,
    register_element,
)

logger = logging.getLogger(__name__)

_BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_VD_DIR = os.path.join(_BASE_DIR, "assets", "vintage_dossier")
_TEX_DIR = os.path.join(_VD_DIR, "textures")
_SFX_DIR = "assets/vintage_dossier/sfx"
_VD_FONT_DIR = os.path.join(_VD_DIR, "fonts")
_SYS_FONT_DIR = os.path.join(_BASE_DIR, "assets", "fonts")

# Design Tokens (tokens.ts)
VD_TOKENS = {
    "desk": (21, 18, 15),
    "paper": (230, 220, 198),
    "paper_edge": (241, 233, 214),
    "ink": (29, 25, 20),
    "ink_soft": (40, 31, 22),
    "tape": (14, 12, 10),
    "tape_text": (239, 230, 210),
    "red": (184, 38, 43),
    "title": (239, 230, 210),
}

NATION_RGB = {
    "aggressor": (168, 44, 40),
    "defender": (58, 108, 168),
    "ally": (64, 138, 84),
    "neutral": (196, 160, 70),
}


def _safe_register(name: str, **kwargs):
    def _decorator(fn):
        if name in ELEMENT_REGISTRY and not kwargs.get("replace", False):
            logger.warning("[vintage_dossier_fx] Elemen '%s' sudah terdaftar.", name)
            return fn
        return register_element(name, **kwargs)(fn)
    return _decorator


def _ease_out_expo(u: float) -> float:
    u = clamp01(u)
    return 1.0 if u >= 1.0 else 1.0 - (2.0 ** (-10.0 * u))


def _ease_in_out(u: float) -> float:
    u = clamp01(u)
    return 4.0 * u * u * u if u < 0.5 else 1.0 - ((-2.0 * u + 2.0) ** 3) / 2.0


def _spring_val(dt: float, damping: float = 15.0, stiffness: float = 140.0, mass: float = 0.9) -> float:
    """Simulasi damped harmonic oscillator spring seperti Remotion spring()."""
    if dt <= 0.0:
        return 0.0
    if dt > 2.5:
        return 1.0
    w0 = math.sqrt(stiffness / max(0.05, mass))
    zeta = damping / (2.0 * math.sqrt(stiffness * mass))
    if zeta < 1.0:
        wd = w0 * math.sqrt(1.0 - zeta * zeta)
        val = 1.0 - math.exp(-zeta * w0 * dt) * (
            math.cos(wd * dt) + (zeta * w0 / wd) * math.sin(wd * dt)
        )
    else:
        val = 1.0 - math.exp(-w0 * dt) * (1.0 + w0 * dt)
    return float(val)


def _rgba(col: Any, alpha: int = 255) -> Tuple[int, int, int, int]:
    a = max(0, min(255, int(round(alpha))))
    if isinstance(col, str) and col.lower() in NATION_RGB:
        r, g, b = NATION_RGB[col.lower()]
        return (r, g, b, a)
    if isinstance(col, (tuple, list)) and len(col) >= 3:
        return (int(col[0]), int(col[1]), int(col[2]), a)
    if isinstance(col, str):
        s = col.strip().lstrip("#")
        if len(s) == 3:
            s = "".join(c * 2 for c in s)
        if len(s) >= 6:
            return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), a)
    return (184, 38, 43, a)


def _pos_px(raw: Any, W: int, H: int, default: Tuple[float, float]) -> Tuple[float, float]:
    if isinstance(raw, (list, tuple)) and len(raw) >= 2:
        fx, fy = float(raw[0]), float(raw[1])
        return (fx * W if abs(fx) <= 1.5 else fx, fy * H if abs(fy) <= 1.5 else fy)
    return default[0] * W, default[1] * H


def _composite(canvas: Image.Image, layer: Image.Image) -> None:
    if canvas.mode == "RGBA":
        canvas.alpha_composite(layer)
    else:
        canvas.paste(layer, (0, 0), layer)


@lru_cache(maxsize=64)
def _vd_font(kind: str, size: int) -> ImageFont.FreeTypeFont:
    sz = max(10, int(round(size)))
    mapping = {
        "mono_bold": ["CourierPrime-Bold.ttf", "DejaVuSansMono-Bold.ttf"],
        "mono": ["CourierPrime-Regular.ttf", "DejaVuSansMono.ttf"],
        "serif_bold": ["LibreBaskerville-Bold.ttf", "PlayfairDisplay-Bold.ttf"],
        "serif": ["LibreBaskerville-Regular.ttf", "PlayfairDisplay-Italic.ttf"],
    }
    for fn in mapping.get(kind, ["CourierPrime-Bold.ttf"]):
        for folder in (_VD_FONT_DIR, _SYS_FONT_DIR):
            p = os.path.join(folder, fn)
            if os.path.isfile(p):
                try:
                    return ImageFont.truetype(p, sz)
                except Exception:
                    pass
    return get_font("mono" if "mono" in kind else "serif_bold", sz)


@lru_cache(maxsize=12)
def _load_tex(name: str, w: int, h: int) -> Image.Image:
    p = os.path.join(_TEX_DIR, name)
    if os.path.isfile(p):
        try:
            im = Image.open(p).convert("RGBA")
            return im.resize((max(8, w), max(8, h)), Image.Resampling.BILINEAR)
        except Exception:
            pass
    base = VD_TOKENS["paper"] if "paper" in name else VD_TOKENS["desk"]
    return Image.new("RGBA", (max(8, w), max(8, h)), (*base, 255))


def _draw_pin(draw: ImageDraw.ImageDraw, x: float, y: float, r: float) -> None:
    draw.ellipse([x - r + 2, y - r + 4, x + r + 2, y + r + 4], fill=(0, 0, 0, 140))
    draw.ellipse([x - r, y - r, x + r, y + r], fill=(184, 38, 43, 255), outline=(90, 15, 18, 255), width=max(1, int(r * 0.2)))
    hr = max(1.5, r * 0.32)
    draw.ellipse([x - r * 0.45, y - r * 0.45, x - r * 0.45 + hr * 2, y - r * 0.45 + hr * 2], fill=(235, 125, 118, 230))


# ==============================================================================
# 1. WORLD DESK & TACTICAL MAP
# ==============================================================================

@_safe_register(
    "vdDeskWorld",
    z_index=8,
    doc="Vintage Dossier continuous tactile desk surface dengan fBm texture & tungsten vignette.",
    schema={"drift": "kecepatan geser halus meja 0..2 (default 1.0)"},
)
def draw_vd_desk_world(R, ctx, it: Dict[str, Any]) -> None:
    t = float(ctx.t)
    t0 = get_t(it, float(ctx.scene.get("start", 0.0)))
    until = get_until(it, float(ctx.send))
    if t < t0 or t >= until:
        return

    W, H = R.W, R.H
    drift = float(it.get("drift", 1.0))
    pad_w, pad_h = int(W * 1.12), int(H * 1.12)
    desk = _load_tex("desk.jpg", pad_w, pad_h)

    ox = int(round((pad_w - W) * 0.5 + math.sin(t * 0.65 * drift) * (W * 0.02)))
    oy = int(round((pad_h - H) * 0.5 + math.cos(t * 0.52 * drift) * (H * 0.02)))
    ox = max(0, min(pad_w - W, ox))
    oy = max(0, min(pad_h - H, oy))

    crop = desk.crop((ox, oy, ox + W, oy + H))
    _composite(ctx.canvas, crop)


@_safe_register(
    "vdMapTactical",
    z_index=28,
    sfx=f"{_SFX_DIR}/paper.wav",
    doc="Vintage Dossier parchment map sheet dengan graticule grid, nation tint, route & pulse marker.",
    schema={
        "pos": "[fx, fy] pusat peta (default [0.5, 0.52])",
        "size": "[fw, fh] ukuran rasio (default [0.76, 0.72])",
        "region_label": "teks nama wilayah terukir (mis. 'EASTERN FRONT — 1939')",
        "nations": "list dict {name, role: aggressor|defender|ally|neutral, points: [[fx,fy],...]}",
        "markers": "list dict {pos: [fx,fy], label: 'WARSAW', t: detik}",
        "routes": "list dict {points: [[fx,fy],...], t: detik, dur: 0.8}",
    },
)
def draw_vd_map_tactical(R, ctx, it: Dict[str, Any]) -> None:
    t = float(ctx.t)
    t0 = get_t(it, float(ctx.scene.get("start", 0.0)))
    until = get_until(it, float(ctx.send))
    if t < t0 or t >= until:
        return

    p_in = _spring_val(t - t0, damping=16.0, stiffness=130.0, mass=1.0)
    if p_in <= 0.01:
        return

    W, H = R.W, R.H
    k = float(getattr(R, "k", 1.0))
    cx, cy = _pos_px(it.get("pos", [0.5, 0.52]), W, H, (0.5, 0.52))
    raw_sz = it.get("size", [0.76, 0.72])
    mw = int(round((raw_sz[0] * W if raw_sz[0] <= 1.5 else raw_sz[0]) * min(1.05, p_in)))
    mh = int(round((raw_sz[1] * H if raw_sz[1] <= 1.5 else raw_sz[1]) * min(1.05, p_in)))
    if mw < 40 or mh < 40:
        return

    pad = int(round(26 * k))
    x0 = int(round(cx - mw * 0.5))
    y0 = int(round(cy - mh * 0.5))

    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer, "RGBA")

    # Drop shadow + bingkai kertas perkamen (#f1e9d6)
    draw.rectangle([x0 - pad + 10, y0 - pad + 16, x0 + mw + pad + 10, y0 + mh + pad + 16], fill=(0, 0, 0, 145))
    draw.rectangle([x0 - pad, y0 - pad, x0 + mw + pad, y0 + mh + pad], fill=(*VD_TOKENS["paper_edge"], 255))

    plate = _load_tex("mapplate.jpg", mw, mh)
    layer.alpha_composite(plate, (x0, y0))

    # Graticule coordinate grid
    step = max(32, int(round(68 * k)))
    for gx in range(x0 + step, x0 + mw, step):
        draw.line([(gx, y0), (gx, y0 + mh)], fill=(40, 30, 20, 48), width=1)
    for gy in range(y0 + step, y0 + mh, step):
        draw.line([(x0, gy), (x0 + mw, gy)], fill=(40, 30, 20, 48), width=1)

    # Wilayah negara (NATION colors)
    nations = it.get("nations") or [
        {"name": "SECTOR A", "role": "aggressor", "points": [[0.14, 0.22], [0.46, 0.18], [0.48, 0.68], [0.16, 0.74]]},
        {"name": "SECTOR B", "role": "defender", "points": [[0.50, 0.20], [0.85, 0.24], [0.82, 0.76], [0.51, 0.70]]},
    ]
    for nat in nations:
        pts = [(x0 + float(px) * mw, y0 + float(py) * mh) for px, py in nat.get("points", [])]
        if len(pts) >= 3:
            role = str(nat.get("role", "neutral")).lower()
            rgb = NATION_RGB.get(role, NATION_RGB["neutral"])
            draw.polygon(pts, fill=(*rgb, 115), outline=(*rgb, 240))
            draw.line(pts + [pts[0]], fill=(45, 34, 22, 210), width=max(2, int(3 * k)))

    # Rute putus-putus (RouteLine)
    for rt in it.get("routes", []):
        rt_t = float(rt.get("t", t0 + 0.35))
        rt_dur = max(0.15, float(rt.get("dur", 0.75)))
        rp = clamp01((t - rt_t) / rt_dur)
        rpts = [(x0 + float(px) * mw, y0 + float(py) * mh) for px, py in rt.get("points", [])]
        if rp > 0.01 and len(rpts) >= 2:
            max_idx = max(1, int(round((len(rpts) - 1) * rp)))
            for idx in range(max_idx):
                draw.line([rpts[idx], rpts[idx + 1]], fill=(*VD_TOKENS["red"], 245), width=max(3, int(5 * k)))

    # Label wilayah terukir
    reg_lbl = str(it.get("region_label", "")).strip()
    if reg_lbl:
        f_map = _vd_font("serif", int(round(24 * k)))
        tw = draw.textlength(reg_lbl, font=f_map)
        draw.text((int(cx - tw * 0.5), y0 + int(16 * k)), reg_lbl, font=f_map, fill=(40, 30, 20, 165))

    # PulseMarkers
    for mk in it.get("markers", []):
        mt = float(mk.get("t", t0 + 0.3))
        if t >= mt:
            mx, my = x0 + float(mk["pos"][0]) * mw, y0 + float(mk["pos"][1]) * mh
            ph = ((t - mt) % 1.2) / 1.2
            rad = int(round(9 * k))
            ring_r = int(round(rad * (1.0 + ph * 2.8)))
            draw.ellipse([mx - ring_r, my - ring_r, mx + ring_r, my + ring_r],
                         outline=(*VD_TOKENS["red"], int(230 * (1.0 - ph))), width=max(2, int(3 * k)))
            draw.ellipse([mx - rad, my - rad, mx + rad, my + rad],
                         fill=(*VD_TOKENS["red"], 255), outline=(42, 33, 24, 255), width=2)
            mlbl = str(mk.get("label", "")).strip()
            if mlbl:
                f_mk = _vd_font("mono_bold", int(round(16 * k)))
                draw.text((mx + rad + 6, my - int(9 * k)), mlbl, font=f_mk, fill=(29, 25, 20, 240))

    _composite(ctx.canvas, layer)


# ==============================================================================
# 2. ARCHIVAL PRINTS, TYPEWRITER LABELS, YEAR ROLL & PINS
# ==============================================================================

@_safe_register(
    "vdArchivalPrint",
    z_index=32,
    sfx=f"{_SFX_DIR}/paper.wav",
    doc="Vintage Dossier archival print dengan bingkai kertas, pin merah, drop-in spring & shrink-aside.",
    schema={
        "src": "path gambar relatif (opsional; otomatis membuat dokumen arsip jika kosong)",
        "pos": "[fx, fy] posisi utama (default [0.5, 0.48])",
        "width": "lebar foto dalam px (default 460)",
        "aspect": "rasio lebar:tinggi (default 1.45)",
        "rot": "sudut kemiringan derajat (default -2.5)",
        "caption": "teks pita sensor di bawah foto (opsional)",
        "doc_title": "judul dokumen jika mode dokumen arsip (opsional)",
        "doc_body": "isi catatan arsip jika mode dokumen arsip (opsional)",
        "shrink_at": "detik mulai mengecil ke samping (opsional)",
        "shrink_to": "[fx, fy, scale, rot] target posisi samping (opsional)",
    },
)
def draw_vd_archival_print(R, ctx, it: Dict[str, Any]) -> None:
    t = float(ctx.t)
    t0 = get_t(it, float(ctx.scene.get("start", 0.0)))
    until = get_until(it, float(ctx.send))
    if t < t0 or t >= until:
        return

    dt = t - t0
    p = _spring_val(dt, damping=15.0, stiffness=140.0, mass=0.9)
    if p <= 0.01:
        return

    W, H = R.W, R.H
    k = float(getattr(R, "k", 1.0))
    cx, cy = _pos_px(it.get("pos", [0.5, 0.48]), W, H, (0.5, 0.48))
    sc = 1.0 + 0.25 * (1.0 - p)
    rot = float(it.get("rot", -2.5)) + (1.0 - p) * 9.0
    ty_off = (1.0 - p) * (-110.0 * k)

    # Dukungan animasi shrink-aside seperti WPrint
    shrink_at = it.get("shrink_at")
    if shrink_at is not None and t >= float(shrink_at):
        sp = _ease_in_out((t - float(shrink_at)) / 0.55)
        st = it.get("shrink_to", [0.20, 0.32, 0.56, -6.5])
        tx_end, ty_end = _pos_px([st[0], st[1]], W, H, (0.20, 0.32))
        cx = cx + (tx_end - cx) * sp
        cy = cy + (ty_end - cy) * sp
        sc = sc * (1.0 + (float(st[2]) - 1.0) * sp)
        rot = rot + (float(st[3]) - rot) * sp

    cy += ty_off
    pw = max(80, int(round(float(it.get("width", 460)) * k * sc)))
    aspect = max(0.5, float(it.get("aspect", 1.45)))
    ph = max(60, int(round(pw / aspect)))
    b = max(10, int(round(pw * 0.045)))
    card_w = pw + b * 2
    card_h = ph + int(round(b * 2.35))

    card = Image.new("RGBA", (card_w + 40, card_h + 50), (0, 0, 0, 0))
    cd = ImageDraw.Draw(card, "RGBA")

    # Drop shadow + kertas perkamen
    cd.rectangle([26, 34, 26 + card_w, 34 + card_h], fill=(0, 0, 0, 145))
    cd.rectangle([20, 20, 20 + card_w, 20 + card_h], fill=(*VD_TOKENS["paper_edge"], 255))

    paper_tex = _load_tex("paper.jpg", card_w, card_h)
    paper_tex.putalpha(135)
    card.alpha_composite(paper_tex, (20, 20))

    # Isi foto atau dokumen arsip prosedural
    src = str(it.get("src", "")).strip()
    img_loaded = None
    if src:
        for cand in (src, os.path.join(_BASE_DIR, src), os.path.join("/content", src)):
            if os.path.isfile(cand):
                try:
                    img_loaded = Image.open(cand).convert("RGBA").resize((pw, ph), Image.Resampling.BILINEAR)
                    break
                except Exception:
                    pass

    ix0, iy0 = 20 + b, 20 + b
    if img_loaded is not None:
        card.alpha_composite(img_loaded, (ix0, iy0))
    else:
        # Render lembar bukti/dokumen arsip bergaya intelijen
        cd.rectangle([ix0, iy0, ix0 + pw, iy0 + ph], fill=(224, 212, 186, 255), outline=(65, 52, 38, 180), width=2)
        f_hdr = _vd_font("mono_bold", max(12, int(round(17 * k * sc))))
        f_txt = _vd_font("mono", max(10, int(round(13 * k * sc))))
        doc_title = str(it.get("doc_title", "ARCHIVE DOSSIER // FILE 409-B")).upper()
        doc_body = str(it.get("doc_body", "DECLASSIFIED INTELLIGENCE RECORD — VERIFIED EXHIBIT"))
        cd.rectangle([ix0 + 12, iy0 + 12, ix0 + pw - 12, iy0 + 16], fill=(*VD_TOKENS["ink"], 220))
        cd.text((ix0 + 14, iy0 + 24), doc_title[:36], font=f_hdr, fill=(*VD_TOKENS["ink"], 245))
        cd.line([(ix0 + 14, iy0 + 50), (ix0 + pw - 14, iy0 + 50)], fill=(*VD_TOKENS["red"], 210), width=2)
        # Garis teks dokumen
        words = doc_body.split()
        lines, cur = [], ""
        for w_tok in words:
            if len(cur + " " + w_tok) <= 38:
                cur = (cur + " " + w_tok).strip()
            else:
                lines.append(cur)
                cur = w_tok
        if cur:
            lines.append(cur)
        for li, ln in enumerate(lines[:5]):
            cd.text((ix0 + 14, iy0 + 62 + li * int(22 * k * sc)), ln, font=f_txt, fill=(40, 31, 22, 225))

    # Inner shadow & Red Pushpin
    cd.rectangle([ix0, iy0, ix0 + pw, iy0 + ph], outline=(50, 35, 20, 110), width=max(2, int(4 * k)))
    _draw_pin(cd, 20 + card_w * 0.5, 20 + b * 0.52, max(5.0, 9.0 * k * sc))

    # Optional redaction-tape caption
    cap = str(it.get("caption", "")).strip()
    if cap and dt > 0.25:
        n_chars = min(len(cap), int((dt - 0.25) * 26) + 1)
        vis_txt = cap[:n_chars]
        f_cap = _vd_font("mono_bold", max(11, int(round(16 * k * sc))))
        tw = int(cd.textlength(vis_txt, font=f_cap) + 18 * k)
        th = int(round(26 * k * sc))
        tx = 20 + (card_w - tw) // 2
        ty = 20 + card_h - th - int(round(6 * k))
        cd.rectangle([tx, ty, tx + tw, ty + th], fill=(*VD_TOKENS["tape"], 248))
        cd.text((tx + int(9 * k), ty + int(4 * k)), vis_txt, font=f_cap, fill=(*VD_TOKENS["tape_text"], 255))

    rotated = card.rotate(-rot, resample=Image.Resampling.BICUBIC, expand=True)
    px = int(round(cx - rotated.width * 0.5))
    py = int(round(cy - rotated.height * 0.5))
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    layer.alpha_composite(rotated, (px, py))
    _composite(ctx.canvas, layer)


@_safe_register(
    "vdTypeLabel",
    z_index=64,
    sfx=f"{_SFX_DIR}/key0.wav",
    doc="Vintage Dossier typewriter label dengan pita sensor hitam & kursor berkedip.",
    schema={
        "text": "teks label mesin tik",
        "pos": "[fx, fy] (default [0.5, 0.16])",
        "cps": "kecepatan ketik karakter/detik (default 22)",
        "size": "ukuran font px (default 28)",
        "bar": "True untuk pita sensor hitam, False untuk tinta di kertas (default True)",
    },
)
def draw_vd_type_label(R, ctx, it: Dict[str, Any]) -> None:
    t = float(ctx.t)
    t0 = get_t(it, float(ctx.scene.get("start", 0.0)))
    until = get_until(it, float(ctx.send))
    if t < t0 or t >= until:
        return

    text = str(it.get("text", "CASE FILE // 1939")).strip()
    if not text:
        return

    W, H = R.W, R.H
    k = float(getattr(R, "k", 1.0))
    cx, cy = _pos_px(it.get("pos", [0.5, 0.16]), W, H, (0.5, 0.16))
    cps = max(4.0, float(it.get("cps", 22.0)))
    sz = int(round(float(it.get("size", 28)) * k))
    use_bar = bool(it.get("bar", True))

    dt = t - t0
    n = min(len(text), int(dt * cps) + 1)
    done = n >= len(text)
    cursor = "_" if (not done or (dt - len(text) / cps < 0.7 and int(t * 4) % 2 == 0)) else ""
    shown = text[:n] + cursor

    f_mono = _vd_font("mono_bold", sz)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer, "RGBA")

    tw = draw.textlength(shown, font=f_mono)
    pad_x = int(round(sz * 0.48)) if use_bar else 0
    pad_y = int(round(sz * 0.24)) if use_bar else 0
    bw = int(round(tw + pad_x * 2))
    bh = int(round(sz * 1.25 + pad_y * 2))
    x0 = int(round(cx - bw * 0.5))
    y0 = int(round(cy - bh * 0.5))

    if use_bar:
        draw.rectangle([x0 + 4, y0 + 6, x0 + bw + 4, y0 + bh + 6], fill=(0, 0, 0, 130))
        draw.rectangle([x0, y0, x0 + bw, y0 + bh], fill=(*VD_TOKENS["tape"], 250))
        txt_col = (*VD_TOKENS["tape_text"], 255)
    else:
        txt_col = (*VD_TOKENS["ink"], 250)

    draw.text((x0 + pad_x, y0 + pad_y), shown, font=f_mono, fill=txt_col)
    _composite(ctx.canvas, layer)


@_safe_register(
    "vdYearRoll",
    z_index=63,
    sfx=f"{_SFX_DIR}/tick.wav",
    doc="Vintage Dossier rolling date/year/number ticker card dengan landing pulse.",
    schema={
        "from_val": "angka awal (default 1931)",
        "to_val": "angka akhir (default 1939)",
        "prefix": "teks sebelum angka (opsional)",
        "suffix": "teks sesudah angka (opsional)",
        "label": "label pita sensor di atas angka (opsional)",
        "pos": "[fx, fy] (default [0.5, 0.48])",
        "dur": "durasi roll detik (default 0.8)",
    },
)
def draw_vd_year_roll(R, ctx, it: Dict[str, Any]) -> None:
    t = float(ctx.t)
    t0 = get_t(it, float(ctx.scene.get("start", 0.0)))
    until = get_until(it, float(ctx.send))
    if t < t0 or t >= until:
        return

    W, H = R.W, R.H
    k = float(getattr(R, "k", 1.0))
    cx, cy = _pos_px(it.get("pos", [0.5, 0.48]), W, H, (0.5, 0.48))

    v0 = float(it.get("from_val", 1931))
    v1 = float(it.get("to_val", 1939))
    dur = max(0.2, float(it.get("dur", 0.8)))
    u = clamp01((t - t0) / dur)
    eased = 1.0 - (1.0 - u) ** 2
    cur_v = int(round(v0 + (v1 - v0) * eased))

    pulse = 1.0
    if t >= t0 + dur:
        pu = clamp01((t - (t0 + dur)) / 0.25)
        pulse = 1.0 + 0.08 * (1.0 - pu)

    num_str = f"{it.get('prefix', '')}{cur_v}{it.get('suffix', '')}"
    f_big = _vd_font("serif_bold", int(round(86 * k * pulse)))
    f_lbl = _vd_font("mono_bold", int(round(20 * k)))

    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer, "RGBA")

    nw = draw.textlength(num_str, font=f_big)
    cw = int(round(max(240 * k, nw + 70 * k)))
    ch = int(round(145 * k))
    x0, y0 = int(round(cx - cw * 0.5)), int(round(cy - ch * 0.5))

    draw.rectangle([x0 + 8, y0 + 12, x0 + cw + 8, y0 + ch + 12], fill=(0, 0, 0, 140))
    draw.rectangle([x0, y0, x0 + cw, y0 + ch], fill=(*VD_TOKENS["paper_edge"], 252), outline=(*VD_TOKENS["ink"], 190), width=2)
    draw.text((int(cx - nw * 0.5), int(cy - 44 * k * pulse)), num_str, font=f_big, fill=(*VD_TOKENS["ink"], 255))

    lbl = str(it.get("label", "")).strip()
    if lbl:
        lw = int(draw.textlength(lbl, font=f_lbl) + 22 * k)
        lh = int(round(30 * k))
        draw.rectangle([int(cx - lw * 0.5), y0 - lh // 2, int(cx + lw * 0.5), y0 + lh // 2], fill=(*VD_TOKENS["tape"], 255))
        draw.text((int(cx - lw * 0.5 + 11 * k), y0 - lh // 2 + int(5 * k)), lbl, font=f_lbl, fill=(*VD_TOKENS["tape_text"], 255))

    _composite(ctx.canvas, layer)


# ==============================================================================
# 3. RED PEN, PIN STRINGS & RUBBER STAMP
# ==============================================================================

@_safe_register(
    "vdRedPen",
    z_index=62,
    sfx=f"{_SFX_DIR}/pen.wav",
    doc="Vintage Dossier wobbly red ink pen mark (ellipse | strike | underline | arrow).",
    schema={
        "shape": "ellipse | strike | underline | arrow (default ellipse)",
        "pos": "[fx, fy] pusat (default [0.5, 0.48])",
        "size": "[fw, fh] radius/bentang (default [0.18, 0.10])",
        "start_pt": "[fx, fy] khusus shape='arrow'",
        "end_pt": "[fx, fy] khusus shape='arrow'",
        "dur": "durasi goresan detik (default 0.5)",
    },
)
def draw_vd_red_pen(R, ctx, it: Dict[str, Any]) -> None:
    t = float(ctx.t)
    t0 = get_t(it, float(ctx.scene.get("start", 0.0)))
    until = get_until(it, float(ctx.send))
    if t < t0 or t >= until:
        return

    dur = max(0.12, float(it.get("dur", 0.5)))
    p = _ease_in_out((t - t0) / dur)
    if p <= 0.01:
        return

    W, H = R.W, R.H
    k = float(getattr(R, "k", 1.0))
    shape = str(it.get("shape", "ellipse")).lower().strip()
    pen_w = max(3, int(round(5 * k)))
    red_c = (*VD_TOKENS["red"], 242)

    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer, "RGBA")

    if shape == "arrow":
        ax, ay = _pos_px(it.get("start_pt", [0.28, 0.62]), W, H, (0.28, 0.62))
        bx, by = _pos_px(it.get("end_pt", [0.68, 0.36]), W, H, (0.68, 0.36))
        cx, cy = (ax + bx) * 0.5, min(ay, by) - abs(bx - ax) * 0.25
        steps = max(4, int(round(40 * p)))
        pts = []
        for i in range(steps + 1):
            u = (i / 40.0)
            qx = (1 - u) ** 2 * ax + 2 * (1 - u) * u * cx + (u ** 2) * bx
            qy = (1 - u) ** 2 * ay + 2 * (1 - u) * u * cy + (u ** 2) * by
            pts.append((qx, qy))
        if len(pts) >= 2:
            draw.line(pts, fill=red_c, width=max(4, int(8 * k)))
            ex, ey = pts[-1]
            px0, py0 = pts[-2]
            ang = math.atan2(ey - py0, ex - px0)
            hs = 18 * k
            head = [
                (ex + math.cos(ang) * hs, ey + math.sin(ang) * hs),
                (ex + math.cos(ang + 2.4) * hs * 0.85, ey + math.sin(ang + 2.4) * hs * 0.85),
                (ex + math.cos(ang - 2.4) * hs * 0.85, ey + math.sin(ang - 2.4) * hs * 0.85),
            ]
            draw.polygon(head, fill=red_c)
    else:
        cx, cy = _pos_px(it.get("pos", [0.5, 0.48]), W, H, (0.5, 0.48))
        raw_sz = it.get("size", [0.18, 0.10])
        rx = (raw_sz[0] * W if raw_sz[0] <= 1.5 else float(raw_sz[0])) * 0.5
        ry = (raw_sz[1] * H if raw_sz[1] <= 1.5 else float(raw_sz[1])) * 0.5

        if shape in ("strike", "underline"):
            y_ln = cy if shape == "strike" else cy + ry
            x_start = cx - rx
            x_end = x_start + (rx * 2.0) * p
            draw.line([(x_start, y_ln), (x_end, y_ln - 3 * k)], fill=red_c, width=max(4, int(6 * k)))
        else:
            # wobblyEllipse persis seperti kit.tsx
            N = 64
            max_i = max(2, int(round(N * p)))
            pts = []
            for i in range(max_i + 1):
                a = -2.2 + (i / N) * math.pi * 2.12
                wob = 1.0 + 0.035 * math.sin(a * 3.0 + 1.0) + 0.02 * math.sin(a * 7.0 + 2.0)
                drift = 1.0 + (i / N) * 0.05
                pts.append((cx + math.cos(a) * rx * wob * drift, cy + math.sin(a) * ry * wob))
            if len(pts) >= 2:
                draw.line(pts, fill=red_c, width=pen_w)

    _composite(ctx.canvas, layer)


@_safe_register(
    "vdPinString",
    z_index=61,
    sfx=f"{_SFX_DIR}/string.wav",
    doc="Vintage Dossier sagging red investigation thread antara dua pin.",
    schema={
        "a": "[fx, fy] titik pin awal",
        "b": "[fx, fy] titik pin tujuan",
        "sag": "kelengkungan tali dalam px (default 55)",
        "dur": "durasi tarikan benang (default 0.4)",
    },
)
def draw_vd_pin_string(R, ctx, it: Dict[str, Any]) -> None:
    t = float(ctx.t)
    t0 = get_t(it, float(ctx.scene.get("start", 0.0)))
    until = get_until(it, float(ctx.send))
    if t < t0 or t >= until:
        return

    dur = max(0.12, float(it.get("dur", 0.4)))
    p = clamp01((t - t0) / dur)
    p = 1.0 - (1.0 - p) ** 3
    if p <= 0.01:
        return

    W, H = R.W, R.H
    k = float(getattr(R, "k", 1.0))
    ax, ay = _pos_px(it.get("a", [0.24, 0.34]), W, H, (0.24, 0.34))
    bx, by = _pos_px(it.get("b", [0.74, 0.46]), W, H, (0.74, 0.46))

    sway = 0.0
    if t > t0 + dur:
        damp = clamp01(1.0 - (t - (t0 + dur)) / 0.9)
        sway = math.sin((t - t0) * 7.0) * 10.0 * k * damp

    sag = float(it.get("sag", 55)) * k + sway
    cx, cy = (ax + bx) * 0.5, max(ay, by) + sag

    steps = max(3, int(round(36 * p)))
    pts = []
    sh_pts = []
    for i in range(steps + 1):
        u = i / 36.0
        qx = (1 - u) ** 2 * ax + 2 * (1 - u) * u * cx + (u ** 2) * bx
        qy = (1 - u) ** 2 * ay + 2 * (1 - u) * u * cy + (u ** 2) * by
        pts.append((qx, qy))
        sh_pts.append((qx + 3 * k, qy + 6 * k))

    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer, "RGBA")
    if len(pts) >= 2:
        draw.line(sh_pts, fill=(0, 0, 0, 115), width=max(2, int(4 * k)))
        draw.line(pts, fill=(*VD_TOKENS["red"], 245), width=max(2, int(3.2 * k)))

    _draw_pin(draw, ax, ay, 8.0 * k)
    if p > 0.92:
        _draw_pin(draw, bx, by, 8.0 * k)

    _composite(ctx.canvas, layer)


@_safe_register(
    "vdRubberStamp",
    z_index=68,
    sfx=f"{_SFX_DIR}/stamp.wav",
    doc="Vintage Dossier high-impact rubber stamp (CLASSIFIED / GUILTY / CASE CLOSED).",
    schema={
        "text": "teks stempel (default 'CLASSIFIED')",
        "pos": "[fx, fy] (default [0.68, 0.68])",
        "rot": "sudut rotasi derajat (default -9.0)",
        "size": "ukuran font px (default 54)",
    },
)
def draw_vd_rubber_stamp(R, ctx, it: Dict[str, Any]) -> None:
    t = float(ctx.t)
    t0 = get_t(it, float(ctx.scene.get("start", 0.0)))
    until = get_until(it, float(ctx.send))
    if t < t0 or t >= until:
        return

    dt = t - t0
    p = _spring_val(dt, damping=14.0, stiffness=420.0, mass=0.5)
    sc = max(0.85, 2.15 - 1.15 * p)
    op = clamp01(dt / 0.14) * 0.92
    if op <= 0.01:
        return

    W, H = R.W, R.H
    k = float(getattr(R, "k", 1.0))
    cx, cy = _pos_px(it.get("pos", [0.68, 0.68]), W, H, (0.68, 0.68))
    rot = float(it.get("rot", -9.0))
    text = str(it.get("text", "CLASSIFIED")).strip().upper()
    sz = max(14, int(round(float(it.get("size", 54)) * k * sc)))

    f_st = _vd_font("mono_bold", sz)
    dummy = ImageDraw.Draw(Image.new("RGBA", (16, 16)))
    tw = dummy.textlength(text, font=f_st)
    bw = int(round(tw + 44 * k * sc))
    bh = int(round(sz * 1.45))

    st_img = Image.new("RGBA", (bw + 24, bh + 24), (0, 0, 0, 0))
    sd = ImageDraw.Draw(st_img, "RGBA")
    col = (*VD_TOKENS["red"], int(255 * op))

    b_outer = max(3, int(round(6 * k * sc)))
    b_inner = max(1, int(round(2 * k * sc)))
    sd.rectangle([12, 12, 12 + bw, 12 + bh], outline=col, width=b_outer)
    sd.rectangle([12 + b_outer + 4, 12 + b_outer + 4, 12 + bw - b_outer - 4, 12 + bh - b_outer - 4], outline=col, width=b_inner)
    sd.text((12 + (bw - tw) * 0.5, 12 + (bh - sz) * 0.42), text, font=f_st, fill=col)

    # Efek tekstur tinta stempel sedikit usang
    rng_st = np.random.default_rng(42)
    wear = rng_st.uniform(0.72, 1.0, (st_img.height, st_img.width)).astype(np.float32)
    arr = np.asarray(st_img, dtype=np.float32)
    arr[..., 3] *= wear
    st_img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGBA")

    rotated = st_img.rotate(-rot, resample=Image.Resampling.BICUBIC, expand=True)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    layer.alpha_composite(rotated, (int(round(cx - rotated.width * 0.5)), int(round(cy - rotated.height * 0.5))))
    _composite(ctx.canvas, layer)


# ==============================================================================
# 4. TACTICAL WAR UNITS & FILM GATE POST-FX
# ==============================================================================

@_safe_register(
    "vdWarUnit",
    z_index=48,
    sfx=f"{_SFX_DIR}/tank.wav",
    doc="Vintage Dossier cartoon tactical map icons (tank | plane | ship | missile | troops | burst | fire).",
    schema={
        "unit": "tank | plane | ship | missile | troops | burst | fire (default tank)",
        "a": "[fx, fy] posisi awal / posisi tetap",
        "b": "[fx, fy] posisi tujuan (untuk tank/plane/missile/troops)",
        "size": "skala piksel (default 85)",
    },
)
def draw_vd_war_unit(R, ctx, it: Dict[str, Any]) -> None:
    t = float(ctx.t)
    t0 = get_t(it, float(ctx.scene.get("start", 0.0)))
    until = get_until(it, float(ctx.send))
    if t < t0 or t >= until:
        return

    dt = t - t0
    pop = _spring_val(dt, damping=9.0, stiffness=220.0, mass=0.6)
    if pop <= 0.01:
        return

    W, H = R.W, R.H
    k = float(getattr(R, "k", 1.0))
    unit = str(it.get("unit", "tank")).lower().strip()
    ax, ay = _pos_px(it.get("a", it.get("pos", [0.35, 0.50])), W, H, (0.35, 0.50))
    bx, by = _pos_px(it.get("b", [0.65, 0.50]), W, H, (0.65, 0.50))
    dur = max(0.2, until - t0)
    u = clamp01(dt / dur)

    x = ax + (bx - ax) * u
    y = ay + (by - ay) * u
    sc = (float(it.get("size", 85)) / 100.0) * k * pop
    ink = (*VD_TOKENS["ink"], 255)
    olive = (91, 74, 54, 255)
    red_c = (*VD_TOKENS["red"], 255)

    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer, "RGBA")

    if unit == "burst":
        fade = clamp01(1.0 - max(0.0, dt - 0.45) / 0.85)
        if fade <= 0.01:
            return
        pts = []
        for i in range(20):
            ang = (i / 20.0) * math.pi * 2.0
            rr = (58.0 if i % 2 == 0 else 28.0) * sc
            pts.append((ax + math.cos(ang) * rr, ay + math.sin(ang) * rr))
        draw.polygon(pts, fill=(184, 38, 43, int(245 * fade)), outline=(29, 25, 20, int(255 * fade)))
        inner_r = 16 * sc
        draw.ellipse([ax - inner_r, ay - inner_r, ax + inner_r, ay + inner_r], fill=(240, 180, 90, int(250 * fade)))
    elif unit == "fire":
        fl = 1.0 + 0.09 * math.sin(t * 28.0)
        r_out = 34 * sc
        draw.ellipse([ax - r_out, ay - r_out * 1.4 * fl, ax + r_out, ay + r_out * 0.3], fill=red_c, outline=ink, width=2)
        r_in = 17 * sc
        draw.ellipse([ax - r_in, ay - r_in * 1.2 * fl, ax + r_in, ay + r_in * 0.2], fill=(240, 180, 90, 255))
    elif unit == "plane":
        ang = math.atan2(by - ay, bx - ax)
        # Ground shadow
        draw.ellipse([x + 30 * k - 38 * sc, y + 48 * k - 14 * sc, x + 30 * k + 38 * sc, y + 48 * k + 14 * sc], fill=(0, 0, 0, 65))
        ca, sa = math.cos(ang), math.sin(ang)
        rot_p = lambda lx, ly: (x + lx * ca - ly * sa, y + lx * sa + ly * ca)
        wings = [rot_p(-6, -54 * sc), rot_p(14 * sc, -54 * sc), rot_p(14 * sc, 54 * sc), rot_p(-6, 54 * sc)]
        fuse = [rot_p(-48 * sc, -7 * sc), rot_p(46 * sc, 0), rot_p(-48 * sc, 7 * sc)]
        draw.polygon(wings, fill=olive, outline=ink)
        draw.polygon(fuse, fill=ink)
    elif unit == "ship":
        bob = math.sin(t * 5.0) * 2.5 * k
        cy_s = ay + bob
        hull = [(ax - 55 * sc, cy_s), (ax + 55 * sc, cy_s), (ax + 42 * sc, cy_s + 16 * sc), (ax - 44 * sc, cy_s + 16 * sc)]
        draw.polygon(hull, fill=ink)
        draw.rectangle([ax - 24 * sc, cy_s - 14 * sc, ax + 22 * sc, cy_s], fill=olive, outline=ink, width=2)
        draw.rectangle([ax - 6 * sc, cy_s - 28 * sc, ax + 6 * sc, cy_s - 14 * sc], fill=ink)
    elif unit == "troops":
        for i, dx in enumerate((-32 * sc, 0.0, 32 * sc)):
            bob = math.sin(t * 14.0 + i) * 3.5 * k
            hx, hy = x + dx, y + bob
            draw.chord([hx - 15 * sc, hy - 20 * sc, hx + 15 * sc, hy + 12 * sc], 180, 360, fill=olive, outline=ink, width=2)
            draw.rectangle([hx - 18 * sc, hy - 3 * sc, hx + 18 * sc, hy + 2 * sc], fill=ink)
    else:
        # Default: tank rolling along route
        bob = math.sin(t * 20.0) * 1.5 * k
        ty = y + bob
        draw.ellipse([x - 48 * sc, ty + 15 * sc, x + 48 * sc, ty + 26 * sc], fill=(0, 0, 0, 70))
        draw.rounded_rectangle([x - 44 * sc, ty, x + 44 * sc, ty + 18 * sc], radius=max(3, int(9 * sc)), fill=ink)
        for wx in (-30, -15, 0, 15, 30):
            draw.ellipse([x + (wx - 5) * sc, ty + 4 * sc, x + (wx + 5) * sc, ty + 14 * sc], fill=(216, 204, 176, 255))
        draw.rectangle([x - 34 * sc, ty - 13 * sc, x + 34 * sc, ty], fill=olive, outline=ink, width=2)
        draw.rectangle([x - 16 * sc, ty - 27 * sc, x + 16 * sc, ty - 13 * sc], fill=olive, outline=ink, width=2)
        draw.rectangle([x + 14 * sc, ty - 22 * sc, x + 52 * sc, ty - 16 * sc], fill=ink)
        draw.ellipse([x - 4 * sc, ty - 22 * sc, x + 4 * sc, ty - 14 * sc], fill=red_c)

    _composite(ctx.canvas, layer)


@_safe_register(
    "vdFilmGate",
    z_index=94,
    sfx=f"{_SFX_DIR}/flash.wav",
    doc="Vintage Dossier archival film gate weave, impact shake, grain, dust, vignette & burn flash.",
    schema={
        "vignette": "intensitas vignette 0..1 (default 0.45)",
        "grain_opacity": "opasitas grain 0..1 (default 0.16)",
        "shake_at": "list timestamp detik untuk guncangan dampak (opsional)",
        "burn_at": "timestamp detik untuk kilatan cahaya film burn (opsional)",
    },
)
def draw_vd_film_gate(R, ctx, it: Dict[str, Any]) -> None:
    t = float(ctx.t)
    t0 = get_t(it, float(ctx.scene.get("start", 0.0)))
    until = get_until(it, float(ctx.send))
    if t < t0 or t >= until:
        return

    W, H = R.W, R.H
    fps = float(getattr(R, "fps", 30.0))
    frame_idx = int(round(t * fps))
    rng = random.Random(frame_idx + 1337)

    # Gate weave + impact shake
    dx = (rng.random() - 0.5) * 1.4
    dy = (rng.random() - 0.5) * 1.4
    for st in it.get("shake_at", []) or []:
        st_f = float(st)
        if st_f <= t <= st_f + 0.45:
            decay = (1.0 - (t - st_f) / 0.45) ** 2
            dx += math.sin(frame_idx * 2.1) * 14.0 * decay
            dy += math.cos(frame_idx * 2.7) * 10.0 * decay

    if abs(dx) > 0.3 or abs(dy) > 0.3:
        shifted = ImageChops.offset(ctx.canvas, int(round(dx)), int(round(dy)))
        ctx.canvas.paste(shifted, (0, 0))

    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer, "RGBA")

    # Dust specks & vertical scratch
    for _ in range(3):
        if rng.random() > 0.68:
            px, py = rng.uniform(0, W), rng.uniform(0, H)
            pr = rng.uniform(1.0, 2.8)
            draw.ellipse([px - pr, py - pr, px + pr, py + pr], fill=(235, 225, 200, 95))

    if rng.random() > 0.84:
        sx = rng.uniform(0, W)
        draw.line([(sx, 0), (sx + 4, H)], fill=(230, 220, 195, 34), width=2)

    # Warm projector flicker
    flick_a = int(round(max(0.0, (rng.random() - 0.45) * 16.0)))
    if flick_a > 0:
        draw.rectangle([0, 0, W, H], fill=(255, 236, 200, flick_a))

    # Burn flash transition
    burn_at = it.get("burn_at")
    if burn_at is not None:
        bt = float(burn_at)
        dist = abs(t - bt)
        if dist < 0.28:
            bo = int(round((1.0 - dist / 0.28) * 195))
            draw.rectangle([0, 0, W, H], fill=(255, 226, 180, bo))

    _composite(ctx.canvas, layer)
