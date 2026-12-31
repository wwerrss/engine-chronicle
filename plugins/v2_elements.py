# -*- coding: utf-8 -*-
"""
plugins/v2_elements.py - Fase 2: Elemen Visual Baru & Upgrade v2
================================================================
Otomatis dimuat oleh render.py v2 dari folder plugins/.
Mencakup:
  - image        (Ken Burns, archive/clean/cutout, halftone, edge_distress, source)
  - video        (B-roll .mp4/.webm via ffmpeg, trim, loop, grayscale/sepia/duotone)
  - docCard v2   (redaction, callout, ==inverted==, ~gelombang merah~, typewriter humanize)
  - text v2      (dukungan typewriter humanize, tetap kompatibel penuh)
  - quoteCard, lowerThird, chapterCard
  - timeline     (horizontal | vertical, progresif)
  - lineChart    (multi-seri, arsiran area, pin anotasi)
  - waffleGrid   (grid 10x10 progresif)
  - versus       (split kiri-kanan di 16:9, atas-bawah di 9:16)
  - mapHud       (skala jarak dinamis km/mi/nm + koordinat pusat kamera)
  - route hidup  (marching ants dash + neon/LED outer glow)
"""
from __future__ import annotations
import logging

import hashlib
import math
import os
import re
import subprocess
logger = logging.getLogger(__name__)

try:
    from video.video_decoder import get_video_frame as _vd_get_frame, preload_video as _vd_preload
except Exception as _exc:
    logger.warning("[module_init] gagal memuat modul opsional (video.video_decoder): %s", _exc)
    _vd_get_frame = None
    _vd_preload = None

import imageio_ffmpeg
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageOps

from render import (
    ASSETS, BICUBIC, BILINEAR, BOX, EASINGS, INK, LANCZOS, PAPER, RED, WHITE, YELLOW,
    MaskCanvas, Sprite, blit, blit_col, clamp01, col, draw_text, ease_io, ease_out,
    env, fmt_num, get_font, get_t, get_until, layout_marked, lerp, lighten, luminance,
    make_easing, paste_masked, register_element, unmerc,
)


# ============================================================================
# HELPER UMUM FASE 2
# ============================================================================
def _resolve(R, path):
    if not path:
        return ""
    if hasattr(R, "resolve_path"):
        return R.resolve_path(path)
    p = str(path)
    if os.path.isabs(p) or os.path.exists(p):
        return p
    return os.path.join(getattr(R, "base_dir", "."), p)


def _pos_xy(R, it, default=(0.5, 0.5)):
    p = it.get("pos", default)
    if isinstance(p, str):
        m = {"left": (0.26, 0.50), "right": (0.74, 0.50), "center": (0.50, 0.50)}
        fx, fy = m.get(p.lower(), default)
    else:
        fx, fy = float(p[0]), float(p[1])
    return fx * R.W, fy * R.H


def _humanize_chars(text, elapsed, cfg):
    """Hitung jumlah karakter yang tampil untuk efek typewriter (deterministik per teks)."""
    if not cfg:
        return len(text)
    if elapsed <= 0:
        return 0
    cps = 26.0
    human = False
    if isinstance(cfg, dict):
        sp = cfg.get("speed", "humanize")
        if sp == "humanize":
            human = True
            cps = float(cfg.get("cps", 26.0))
        elif isinstance(sp, (int, float)):
            cps = max(1.0, float(sp))
        else:
            cps = float(cfg.get("cps", 26.0))
    elif cfg is True or cfg == "humanize":
        human = True
    if not human:
        return min(len(text), int(elapsed * cps))

    # Jeda mikro deterministik: tanda baca sedikit lebih lama, karakter lain +/- 35%
    seed = int(hashlib.md5(text.encode("utf-8")).hexdigest()[:8], 16)
    rng = np.random.RandomState(seed)
    base_dt = 1.0 / max(1.0, cps)
    acc = 0.0
    for i, ch in enumerate(text):
        mult = float(rng.uniform(0.65, 1.35))
        if ch in ".,!?;:":
            mult *= 2.4
        elif ch == " ":
            mult *= 1.15
        acc += base_dt * mult
        if acc > elapsed:
            return i
    return len(text)


def _apply_halftone(rgba, dot_step=6):
    """Efek matriks titik koran tua (halftone) berbasis NumPy."""
    arr = np.asarray(rgba, dtype=np.float32)
    rgb, a = arr[..., :3], arr[..., 3]
    lum = (0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]) / 255.0
    h, w = lum.shape
    step = max(3, int(dot_step))
    yy, xx = np.mgrid[0:h, 0:w]
    # Grid titik miring 45 derajat
    rx = (xx * 0.7071 - yy * 0.7071) % step - step * 0.5
    ry = (xx * 0.7071 + yy * 0.7071) % step - step * 0.5
    dist = np.sqrt(rx * rx + ry * ry) / (step * 0.65)
    dots = np.where(dist < (1.0 - lum) * 1.05, 0.22, 1.0)[..., None]
    out = np.empty_like(arr)
    # Campur 65% halftone agar warna arsip masih terbaca
    out[..., :3] = np.clip(rgb * (0.35 + 0.65 * dots), 0, 255)
    out[..., 3] = a
    return Image.fromarray(out.astype(np.uint8))


def _apply_edge_distress(rgba, strength=2.6, seed=13):
    """Noise displacement ringan di tepi alpha agar terlihat seperti guntingan kertas asli."""
    arr = np.asarray(rgba, dtype=np.uint8).copy()
    a = arr[..., 3]
    h, w = a.shape
    if h < 8 or w < 8:
        return rgba
    rng = np.random.RandomState(seed)
    # Noise frekuensi rendah-menengah untuk merusak tepi secara organik
    nh, nw = max(2, h // 6), max(2, w // 6)
    n = rng.uniform(-1.0, 1.0, (nh, nw)).astype(np.float32)
    n_img = Image.fromarray(((n + 1.0) * 127.5).astype(np.uint8)).resize((w, h), BILINEAR)
    nf = (np.asarray(n_img, dtype=np.float32) / 127.5 - 1.0) * float(strength)
    # Erosi/dilasi ringan pada area tepi (0 < alpha < 255 atau dekat batas)
    blur = np.asarray(Image.fromarray(a).filter(ImageFilter.GaussianBlur(2.0)), dtype=np.float32)
    edge_band = (blur > 8) & (blur < 248)
    shifted = np.clip(blur + nf * 42.0, 0, 255)
    # Threshold agak tajam supaya tidak terlalu mulus (anti-aliasing koran/guntingan)
    cut = np.where(shifted > 128.0, 255, 0).astype(np.uint8)
    arr[..., 3] = np.where(edge_band, cut, a)
    return Image.fromarray(arr)


def _apply_video_filter(img_rgb, flt):
    if not flt or flt == "none":
        return img_rgb
    arr = np.asarray(img_rgb, dtype=np.float32)
    lum = 0.299 * arr[..., 0] + 0.587 * arr[..., 1] + 0.114 * arr[..., 2]
    if flt == "grayscale":
        out = np.stack([lum, lum, lum], axis=-1)
    elif flt == "sepia":
        r = np.clip(lum * 1.08 + 18, 0, 255)
        g = np.clip(lum * 0.94 + 8, 0, 255)
        b = np.clip(lum * 0.74, 0, 255)
        out = np.stack([r, g, b], axis=-1)
    elif flt == "duotone":
        # Biru gelap investigatif -> kuning hangat
        t = (lum / 255.0)[..., None]
        c0 = np.array([12.0, 24.0, 42.0], dtype=np.float32)
        c1 = np.array([255.0, 214.0, 10.0], dtype=np.float32)
        out = c0 * (1.0 - t) + c1 * t
    else:
        return img_rgb
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))


def _rounded_mask(w, h, r):
    m = Image.new("L", (w, h), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, w - 1, h - 1], radius=max(1, int(r)), fill=255)
    return m


# ============================================================================
# 1. ELEMEN: image (foto & bukti visual)
# ============================================================================
@register_element(
    "image",
    z_index=65,
    sfx="paper",
    doc="Foto/bukti visual (.jpg/.png) dengan Ken Burns, bingkai archive/clean/cutout, halftone & edge_distress.",
    schema={
        "src": "path file gambar (.jpg/.png)",
        "pos": "[fx,fy] pecahan layar (0.5,0.5)",
        "w": "lebar target px (640); h opsional (otomatis ikut rasio)",
        "h": "tinggi target px (opsional)",
        "frame": "archive | clean | cutout | none (default: clean)",
        "tilt": "kemiringan derajat (0 untuk clean, -2 untuk archive)",
        "source": "keterangan sumber di bawah bingkai",
        "effects": "daftar efek: ['halftone', 'edge_distress']",
        "kenBurns": "{scale:[1.0,1.08], pan:[dx,dy], easing:'linear'}",
        "until": "detik akhir tampil",
    },
    example=None,
)
def draw_image(R, ctx, it):
    canvas, t = ctx.canvas, ctx.t
    t0, until = get_t(it), get_until(it, ctx.send)
    a = env(t, t0, until, 0.30, 0.35)
    if a <= 0 or not it.get("src"):
        return

    path = _resolve(R, it["src"])
    try:
        src_img = R.assets.image(path, mode="RGBA")
    except Exception as _exc:
        # Placeholder arsip jika file belum ada saat preview cepat
        logger.warning("[draw_image] gagal menjalankan image(): %s", _exc)
        src_img = R.assets.paper(640, 420, edge=18, seed=11).convert("RGBA")
        d = ImageDraw.Draw(src_img)
        d.text((32, 180), f"[IMG: {os.path.basename(str(it['src']))}]", fill=INK + (255,), font=get_font("mono_bold", 24))

    k = R.k
    frame = str(it.get("frame", "clean")).lower()
    aspect = src_img.height / max(1, src_img.width)
    max_w = int(R.W * (1.0 if frame == "fullscreen" else 0.84))
    max_h = int(R.H * (1.0 if frame == "fullscreen" else 0.70))
    w = int(float(it.get("w", 1100)) * k)
    h = int(float(it.get("h")) * k) if it.get("h") else max(24, int(w * aspect))
    # Auto-fit agar foto 1:1 / potret tidak pernah meluap keluar kanvas 16:9
    if not it.get("allow_overflow", False) and (w > max_w or h > max_h):
        scale_fit = min(max_w / max(1, w), max_h / max(1, h))
        w = max(48, int(round(w * scale_fit)))
        h = max(48, int(round(h * scale_fit)))
    tilt = float(it.get("tilt", -1.2 if frame == "archive" else 0.0))
    effects = [str(e).lower() for e in (it.get("effects") or [])]
    source = it.get("source")

    # Ken Burns sub-piksel pada GPU Tesla T4 (mendukung kenBurns: true maupun dict)
    kb = it.get("kenBurns")
    if kb is True:
        kb = {"scale": [1.0, 1.09], "pan": [0.0, 0.0], "easing": "easeInOutCubic"}
    if isinstance(kb, dict):
        dur_kb = max(0.01, until - t0)
        u = clamp01((t - t0) / dur_kb)
        ef_kb = make_easing(kb.get("easing", "easeInOutCubic")) or (lambda x: x)
        p = ef_kb(u)
        sc_range = kb.get("scale", [1.0, 1.09])
        sc_kb = lerp(float(sc_range[0]), float(sc_range[1]), p)
        pan = kb.get("pan", [0.0, 0.0])
        cx_n = 0.5 + (float(pan[0]) / max(1.0, float(R.W))) * p
        cy_n = 0.5 + (float(pan[1]) / max(1.0, float(R.H))) * p
        try:
            from core.gpu_compositor import gpu_ken_burns
            img = gpu_ken_burns(src_img.convert("RGB"), cx_n, cy_n, sc_kb, w, h, cache_key=("img_kb", path)).convert("RGBA")
        except Exception:
            iw, ih = max(1, int(w * sc_kb)), max(1, int(h * sc_kb))
            resized = src_img.resize((iw, ih), BILINEAR)
            cx0 = max(0, min(iw - w, int((iw - w) * 0.5)))
            cy0 = max(0, min(ih - h, int((ih - h) * 0.5)))
            img = resized.crop((cx0, cy0, cx0 + w, cy0 + h))
    else:
        img = R.assets.cached(("img_res", path, w, h), lambda: src_img.resize((w, h), LANCZOS))

    if "halftone" in effects:
        img = _apply_halftone(img, dot_step=max(4, int(6 * k)))

    # Bingkai
    pad_sh = int(28 * k)
    if frame == "archive":
        pad = int(18 * k)
        bot = int(20 * k)
        bw, bh = w + 2 * pad, h + pad + bot
        def _mk_arch_base():
            p_base = R.assets.paper(bw, bh, edge=18 * k, seed=7).convert("RGBA")
            pass  # Single unified 22px SOURCE: footer via sourceCard (no redundant micro-caption)
            o_base = Image.new("RGBA", (bw + 2 * pad_sh, bh + 2 * pad_sh), (0, 0, 0, 0))
            sh_m = Image.new("L", o_base.size, 0)
            ImageDraw.Draw(sh_m).rectangle([pad_sh + 6 * k, pad_sh + 12 * k, pad_sh + bw + 6 * k, pad_sh + bh + 12 * k], fill=135)
            o_base.putalpha(sh_m.filter(ImageFilter.GaussianBlur(12 * k)))
            o_base.alpha_composite(p_base, (pad_sh, pad_sh))
            return o_base
        out = R.assets.cached(("arch_frame_base", bw, bh, pad_sh, str(source or "")), _mk_arch_base).copy()
        out.alpha_composite(img, (pad_sh + pad, pad_sh + pad))
    elif frame == "cutout":
        if "edge_distress" in effects:
            img = _apply_edge_distress(img, strength=2.6 * k)
        bw_px = max(3, int(9 * k))
        pad = bw_px + pad_sh
        out = Image.new("RGBA", (w + 2 * pad, h + 2 * pad), (0, 0, 0, 0))
        alpha_ch = img.getchannel("A")
        # Garis tepi putih tebal ala kolase Vox (dilasi mask alpha)
        outline = alpha_ch.filter(ImageFilter.MaxFilter(bw_px * 2 + 1))
        sh = outline.filter(ImageFilter.GaussianBlur(10 * k))
        sh_layer = Image.new("RGBA", out.size, (0, 0, 0, 0))
        sh_layer.paste((0, 0, 0, 120), (pad + int(6 * k), pad + int(10 * k)), sh)
        out.alpha_composite(sh_layer)
        white_edge = Image.new("RGBA", (w, h), WHITE + (255,))
        white_edge.putalpha(outline)
        out.alpha_composite(white_edge, (pad, pad))
        out.alpha_composite(img, (pad, pad))
    elif frame == "clean":
        r = int(16 * k)
        m = _rounded_mask(w, h, r)
        clean = img.copy()
        clean.putalpha(ImageOps.invert(ImageOps.invert(m)))
        out = Image.new("RGBA", (w + 2 * pad_sh, h + 2 * pad_sh + (int(34 * k) if source else 0)), (0, 0, 0, 0))
        sh = Image.new("L", out.size, 0)
        ImageDraw.Draw(sh).rounded_rectangle(
            [pad_sh + 4 * k, pad_sh + 10 * k, pad_sh + w + 4 * k, pad_sh + h + 10 * k], radius=r, fill=125
        )
        out.putalpha(sh.filter(ImageFilter.GaussianBlur(10 * k)))
        out.alpha_composite(clean, (pad_sh, pad_sh))
        if source:
            sf = get_font("mono", int(18 * k))
            ImageDraw.Draw(out).text((pad_sh + int(8 * k), pad_sh + h + int(8 * k)), str(source),
                                     fill=(220, 224, 230, 230), font=sf)
    else:
        out = img

    if abs(tilt) > 0.05:
        out = out.rotate(tilt, resample=BICUBIC, expand=True)

    spr = Sprite(out, 0)
    ef = R.ent(it, legacy=ease_out, new=EASINGS["easeoutexpo"])
    dur, dist = R.enter_params(it, 0.55, 42.0 * k)
    p_ent = ef(clamp01((t - t0) / dur))
    cx, cy = _pos_xy(R, it)
    cx, cy = R.par_xy(it, cx, cy, t0, t)
    cy += (1.0 - p_ent) * dist
    blit(canvas, spr, cx - spr.w * 0.5, cy - spr.h * 0.5, a)


# ============================================================================
# 2. ELEMEN: video (B-roll .mp4/.webm)
# ============================================================================
def _extract_video_frame(path, sec, w, h):
    """Ambil 1 frame dari video via ffmpeg (di-cache di AssetManager per timestamp kuantisasi)."""
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    cmd = [
        ffmpeg, "-ss", f"{max(0.0, sec):.3f}", "-i", path,
        "-frames:v", "1", "-vf", f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-v", "error", "pipe:1",
    ]
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=False)
    expected = w * h * 3
    if len(res.stdout) < expected:
        return Image.new("RGB", (w, h), (18, 22, 28))
    return Image.frombytes("RGB", (w, h), res.stdout[:expected])


@register_element(
    "video",
    z_index=62,
    sfx=None,
    doc="B-roll video (.mp4/.webm) layar penuh atau berbingkai, dengan trim, loop, dan filter warna.",
    schema={
        "src": "path file video (.mp4/.webm)",
        "pos": "[fx,fy] pecahan layar (0.5,0.5); kosong + fullscreen:true = layar penuh",
        "fullscreen": "true untuk layar penuh (default false)",
        "w": "lebar px (720)",
        "h": "tinggi px (405)",
        "trim": "[start, end] atau angka detik mulai (default 0)",
        "loop": "true/false (default true)",
        "filter": "none | grayscale | sepia | duotone",
        "frame": "none | clean | archive (default clean)",
        "tilt": "kemiringan derajat (0)",
    },
    example=None,
)
def draw_video(R, ctx, it):
    canvas, t = ctx.canvas, ctx.t
    t0, until = get_t(it), get_until(it, ctx.send)
    a = env(t, t0, until, 0.25, 0.30)
    if a <= 0 or not it.get("src"):
        return

    path = _resolve(R, it["src"])
    fs = bool(it.get("fullscreen", False))
    k = R.k
    w = R.W if fs else int(float(it.get("w", 720)) * k)
    h = R.H if fs else int(float(it.get("h", int(w * 9 / 16))) * k)

    trim = it.get("trim", 0.0)
    if isinstance(trim, (list, tuple)) and len(trim) >= 2:
        tr_start, tr_end = float(trim[0]), float(trim[1])
    else:
        tr_start, tr_end = float(trim), None
    rel = max(0.0, t - t0)
    if tr_end is not None and tr_end > tr_start:
        span = tr_end - tr_start
        sec = tr_start + (rel % span if it.get("loop", True) else min(rel, span))
    else:
        sec = tr_start + rel

    if os.path.exists(path):
        if _vd_get_frame is not None:
            frame_rgb = _vd_get_frame(path, sec, target_size=(w, h), loop=bool(it.get("loop", True)))
        else:
            qsec = round(sec, 2)
            frame_rgb = R.assets.cached(("vidf", path, qsec, w, h), lambda: _extract_video_frame(path, qsec, w, h))
    else:
        frame_rgb = Image.new("RGB", (w, h), (22, 26, 34))
        ImageDraw.Draw(frame_rgb).text((int(24 * k), int(24 * k)), f"[VIDEO: {os.path.basename(path)}]",
                                       fill=YELLOW, font=get_font("mono_bold", int(24 * k)))

    frame_rgb = _apply_video_filter(frame_rgb, str(it.get("filter", "none")).lower())

    if fs:
        m = Image.new("L", (w, h), int(255 * a))
        paste_masked(canvas, frame_rgb, 0, 0, m)
        return

    frame_style = str(it.get("frame", "clean")).lower()
    rgba = frame_rgb.convert("RGBA")
    if frame_style == "clean":
        rgba.putalpha(_rounded_mask(w, h, int(14 * k)))
    elif frame_style == "archive":
        pad = int(16 * k)
        paper = R.assets.paper(w + 2 * pad, h + 2 * pad, edge=14 * k, seed=19).convert("RGBA")
        paper.alpha_composite(rgba, (pad, pad))
        rgba = paper

    tilt = float(it.get("tilt", 0.0))
    if abs(tilt) > 0.05:
        rgba = rgba.rotate(tilt, resample=BICUBIC, expand=True)

    spr = Sprite(rgba, 0)
    cx, cy = _pos_xy(R, it)
    cx, cy = R.par_xy(it, cx, cy, t0, t)
    blit(canvas, spr, cx - spr.w * 0.5, cy - spr.h * 0.5, a)


# ============================================================================
# 3. ELEMEN: docCard v2 (replace=True) + text v2 (typewriter humanize)
#    Sintaks markup docCard v2 (tidak bentrok dengan *kata*):
#      *kata*   -> stabilo kuning (kompatibel lama)
#      ==kata== -> inverted highlight (kotak hitam, teks putih/bolong)
#      ~kata~   -> garis bawah bergelombang merah (dokumen hukum)
# ============================================================================
_DOC_MARK_RE = re.compile(r"(==[^=]+==|\*[^*]+\*|~[^~]+~)")


def _parse_doc_tokens(line_text):
    """Pecah baris menjadi [(kata, style)] dengan style in ('plain','hl','inv','wave')."""
    out = []
    pos = 0
    for m in _DOC_MARK_RE.finditer(line_text):
        if m.start() > pos:
            for w in line_text[pos:m.start()].split():
                out.append((w, "plain"))
        tok = m.group(0)
        if tok.startswith("=="):
            inner, st = tok[2:-2], "inv"
        elif tok.startswith("*"):
            inner, st = tok[1:-1], "hl"
        else:
            inner, st = tok[1:-1], "wave"
        for w in inner.split():
            out.append((w, st))
        pos = m.end()
    if pos < len(line_text):
        for w in line_text[pos:].split():
            out.append((w, "plain"))
    return out


def _wrap_doc_lines(lines_in, font, max_w):
    wrapped = []
    sp = font.getlength(" ")
    for raw in lines_in:
        toks = _parse_doc_tokens(str(raw))
        if not toks:
            wrapped.append([])
            continue
        cur, cx = [], 0.0
        for w, st in toks:
            ww = font.getlength(w)
            x = cx + (sp if cur else 0.0)
            if cur and x + ww > max_w:
                wrapped.append(cur)
                cur, cx, x = [], 0.0, 0.0
            cur.append((w, st, x, ww))
            cx = x + ww
        if cur:
            wrapped.append(cur)
    return wrapped


@register_element(
    "docCard",
    z_index=70,
    sfx="paper",
    replace=True,
    doc="Kartu arsip/dokumen v2: stabilo *kata*, ==inverted==, ~gelombang merah~, redaction, callout, typewriter.",
    schema={
        "pos": "left|right|center|[fx,fy]",
        "w": "lebar kartu px (640)",
        "tilt": "kemiringan derajat (-2.0)",
        "header": "teks metadata kecil di kiri atas",
        "year": "tahun/label di kanan atas",
        "title": "judul kartu",
        "lines": "daftar paragraf (atau 'text' tunggal); dukung *stabilo*, ==inverted==, ~gelombang merah~",
        "text": "alternatif singkat pengganti 'lines'",
        "source": "sumber di footer",
        "stamp": "stempel merah (mis. RAHASIA)",
        "hlAt": "detik animasi stabilo/sorotan mulai",
        "redaction": "{lines:[1,2], t:4.5} atau list objek sensor hitam",
        "callout": "{line:1, text:'..', t:5.0} kotak pembesar",
        "typewriter": "{speed:'humanize', cps:28} efek mesin tik",
    },
    example={
        "t": 2.0, "pos": [0.28, 0.5], "w": 620, "header": "ARSIP #04", "year": "1998",
        "title": "Laporan *Rahasia*",
        "lines": ["Ditemukan ==transaksi gelap== pada ~pasal 14 ayat 2~."],
        "typewriter": {"speed": "humanize"},
        "redaction": {"lines": [1], "t": 4.2},
    },
)
def draw_doccard_v2(R, ctx, it):
    canvas, t = ctx.canvas, ctx.t
    t0, until = get_t(it), get_until(it, ctx.send)
    a = env(t, t0, until, 0.28, 0.35)
    if a <= 0:
        return

    k = R.k
    w = int(float(it.get("w", 640)) * k)
    pad = int(34 * k)
    inner_w = w - 2 * pad
    tilt = float(it.get("tilt", -2.0))

    raw_lines = list(it.get("lines") or ([] if not it.get("text") else str(it["text"]).split("\n")))
    tw_cfg = it.get("typewriter")
    if tw_cfg:
        full_str = "\n".join(str(x) for x in raw_lines)
        n_vis = _humanize_chars(full_str, t - t0 - 0.15, tw_cfg)
        vis_str = full_str[:n_vis]
        raw_lines = vis_str.split("\n")

    f_meta = get_font("mono", int(18 * k))
    f_title = get_font("serif_bold", int(34 * k))
    f_body = get_font("mono", int(24 * k)) if tw_cfg else get_font("sans", int(25 * k))
    f_src = get_font("mono", int(17 * k))

    body_lines = _wrap_doc_lines(raw_lines, f_body, inner_w)
    line_h = int(38 * k)
    y_cur = pad
    has_head = bool(it.get("header") or it.get("year"))
    if has_head:
        y_cur += int(30 * k)
    if it.get("title"):
        y_cur += int(50 * k)
    body_y0 = y_cur
    y_cur += max(1, len(body_lines)) * line_h + int(24 * k)
    if it.get("source"):
        y_cur += int(30 * k)
    h = y_cur + pad

    paper = R.assets.paper(w, h, edge=20 * k, seed=7).convert("RGBA")
    d = ImageDraw.Draw(paper)

    # Header & year
    yc = pad
    if has_head:
        if it.get("header"):
            d.text((pad, yc), str(it["header"]), fill=(95, 90, 82, 255), font=f_meta)
        if it.get("year"):
            yw = f_meta.getlength(str(it["year"]))
            d.text((w - pad - yw, yc), str(it["year"]), fill=RED + (255,), font=f_meta)
        yc += int(24 * k)
        d.line([pad, yc, w - pad, yc], fill=(195, 188, 175, 255), width=max(1, int(2 * k)))
        yc += int(12 * k)

    # Title
    if it.get("title"):
        t_clean = str(it["title"]).replace("*", "")
        d.text((pad, yc), t_clean, fill=INK + (255,), font=f_title)
        yc += int(46 * k)

    # Body dengan penyorotan berlapis (*stabilo*, ==inverted==, ~gelombang merah~)
    hl_at = float(it.get("hlAt", t0 + 0.35))
    hl_p = ease_out(clamp01((t - hl_at) / 0.45))

    for li, toks in enumerate(body_lines):
        ly = body_y0 + li * line_h
        for word, st, wx, ww in toks:
            x = pad + wx
            if st == "hl" and hl_p > 0.01:
                d.rectangle([x - 3 * k, ly + 2 * k, x + ww * hl_p + 3 * k, ly + int(28 * k)],
                            fill=YELLOW + (215,))
                d.text((x, ly), word, fill=INK + (255,), font=f_body)
            elif st == "inv" and hl_p > 0.01:
                d.rectangle([x - 4 * k, ly + 1 * k, x + ww * hl_p + 4 * k, ly + int(29 * k)],
                            fill=INK + (255,))
                d.text((x, ly), word, fill=PAPER + (255,), font=f_body)
            elif st == "wave":
                d.text((x, ly), word, fill=INK + (255,), font=f_body)
                if hl_p > 0.01:
                    wy = ly + int(29 * k)
                    pts = []
                    steps = max(4, int((ww * hl_p) / max(2.0, 5.0 * k)))
                    for s in range(steps + 1):
                        px = x + (ww * hl_p) * (s / steps)
                        py = wy + math.sin(s * 2.4) * (2.6 * k)
                        pts.append((px, py))
                    if len(pts) >= 2:
                        d.line(pts, fill=RED + (235,), width=max(2, int(2.6 * k)))
            else:
                d.text((x, ly), word, fill=INK + (255,), font=f_body)

    # Redaction (animasi sensor hitam)
    reds = it.get("redaction")
    if reds:
        if isinstance(reds, dict):
            reds = [reds]
        for rd in reds:
            rt = float(rd.get("t", t0 + 1.0))
            rp = ease_out(clamp01((t - rt) / float(rd.get("dur", 0.35))))
            if rp <= 0.01:
                continue
            for ln_idx in rd.get("lines", []):
                # 1-based atau 0-based: jika >=1 dan dalam rentang 1..len, pakai 1-based
                idx = int(ln_idx) - 1 if int(ln_idx) >= 1 else int(ln_idx)
                if 0 <= idx < len(body_lines):
                    ly = body_y0 + idx * line_h
                    bar_w = inner_w * rp
                    d.rectangle([pad - 4 * k, ly + 1 * k, pad + bar_w + 4 * k, ly + int(30 * k)], fill=(14, 14, 14, 250))

    # Source
    if it.get("source"):
        d.text((pad, h - pad - int(20 * k)), str(it["source"]), fill=(105, 100, 92, 255), font=f_src)

    # Stamp
    if it.get("stamp"):
        st_f = get_font("sans_bold", int(28 * k))
        st_txt = str(it["stamp"]).upper()
        tw_s = st_f.getlength(st_txt)
        st_img = Image.new("RGBA", (int(tw_s + 36 * k), int(48 * k)), (0, 0, 0, 0))
        sd = ImageDraw.Draw(st_img)
        sd.rectangle([2, 2, st_img.width - 3, st_img.height - 3], outline=RED + (205,), width=max(2, int(4 * k)))
        sd.text((int(18 * k), int(8 * k)), st_txt, fill=RED + (205,), font=st_f)
        st_img = st_img.rotate(-12, resample=BICUBIC, expand=True)
        paper.alpha_composite(st_img, (max(0, w - st_img.width - int(22 * k)), int(18 * k)))

    # Bayangan + tilt
    m = int(34 * k)
    out = Image.new("RGBA", (w + 2 * m, h + 2 * m), (0, 0, 0, 0))
    sh = Image.new("L", out.size, 0)
    ImageDraw.Draw(sh).rectangle([m + 8 * k, m + 14 * k, m + w + 8 * k, m + h + 14 * k], fill=140)
    out.putalpha(sh.filter(ImageFilter.GaussianBlur(12 * k)))
    out.alpha_composite(paper, (m, m))
    if abs(tilt) > 0.05:
        out = out.rotate(tilt, resample=BICUBIC, expand=True)

    spr = Sprite(out, 0)
    ef = R.ent(it, legacy=ease_out, new=EASINGS["easeoutexpo"])
    dur, dist = R.enter_params(it, 0.55, 54.0 * k)
    p = ef(clamp01((t - t0) / dur))
    cx, cy = _pos_xy(R, it)
    cx, cy = R.par_xy(it, cx, cy, t0, t)
    cy += (1.0 - p) * dist
    blit(canvas, spr, cx - spr.w * 0.5, cy - spr.h * 0.5, a)

    # Callout (kotak pembesar di atas/samping kartu)
    co = it.get("callout")
    if isinstance(co, dict):
        ct = float(co.get("t", t0 + 0.8))
        cp = ease_out(clamp01((t - ct) / 0.35))
        if cp > 0.01:
            ctxt = str(co.get("text", ""))
            cf = get_font("sans_bold", int(30 * k))
            cw = int(max(260 * k, cf.getlength(ctxt) + 48 * k))
            ch = int(68 * k)
            box = Image.new("RGBA", (cw, ch), PAPER + (255,))
            bd = ImageDraw.Draw(box)
            bd.rectangle([0, 0, cw - 1, ch - 1], outline=RED + (255,), width=max(2, int(4 * k)))
            bd.text((int(24 * k), int(18 * k)), ctxt, fill=INK + (255,), font=cf)
            cspr = Sprite(box, 0)
            sc = lerp(0.82, 1.05, cp)
            blit(canvas, cspr, cx - cspr.w * sc * 0.5, cy - spr.h * 0.42 - cspr.h * sc * 0.5, a * cp, sc)


@register_element(
    "text",
    z_index=60,
    sfx=None,
    replace=True,
    doc="Teks layar dengan stabilo *kata* dan dukungan typewriter humanize (kompatibel v1).",
    schema={
        "text": "isi teks (*kata* = kuning)",
        "pos": "[fx,fy] pecahan layar (0.5,0.2)",
        "size": "ukuran font px (72)",
        "color": "warna teks (#ffffff)",
        "typewriter": "{speed:'humanize', cps:28} (opsional)",
    },
)
def draw_text_v2(R, ctx, it):
    canvas, t = ctx.canvas, ctx.t
    t0, until = get_t(it), get_until(it, ctx.send)
    a = env(t, t0, until, 0.25, 0.30)
    if a <= 0 or not it.get("text"):
        return
    txt = str(it["text"])
    tw_cfg = it.get("typewriter")
    if tw_cfg:
        txt = txt[:_humanize_chars(txt, t - t0, tw_cfg)]
        if not txt:
            return
    k = R.k
    size = int(float(it.get("size", 72)) * k)
    color = col(it.get("color"), WHITE)
    max_w = int(float(it.get("w", R.W * 0.85)))
    spr = R.marked_sprite(txt, "sans_bold", size, max_w, color, YELLOW, it.get("align", "center"), int(4 * k), 1.18)
    ef = R.ent(it, legacy=ease_out, new=EASINGS["easeoutexpo"])
    dur, dist = R.enter_params(it, 0.45, float(it.get("enterDist", 32.0)) * k)
    p = ef(clamp01((t - t0) / dur))
    cx, cy = _pos_xy(R, it, (0.5, 0.2))
    cx, cy = R.par_xy(it, cx, cy, t0, t)
    cy += (1.0 - p) * dist
    blit(canvas, spr, cx - spr.w * 0.5, cy - spr.h * 0.5, a)


# ============================================================================
# 4. ELEMEN: quoteCard, lowerThird, chapterCard
# ============================================================================
@register_element(
    "quoteCard",
    z_index=72,
    sfx="paper",
    doc="Kartu kutipan dengan foto profil bulat, isi kutipan, nama, dan peran/sumber.",
    schema={
        "quote": "teks kutipan",
        "author": "nama narasumber",
        "role": "jabatan / sumber",
        "avatar": "path foto profil (opsional)",
        "pos": "[fx,fy] (0.5,0.5)",
        "w": "lebar kartu px (820)",
    },
    example={"t": 1.0, "quote": "Energi adalah geopolitik abad ke-21.", "author": "Dr. A. Pratama", "role": "Analis Energi"},
)
def draw_quotecard(R, ctx, it):
    canvas, t = ctx.canvas, ctx.t
    t0, until = get_t(it), get_until(it, ctx.send)
    a = env(t, t0, until, 0.30, 0.35)
    quote_txt = it.get("quote") or it.get("text")
    if a <= 0 or not quote_txt:
        return

    k = R.k
    w = int(float(it.get("w", 820 if not R.portrait else 760)) * k)
    pad = int(38 * k)
    av_sz = int(112 * k)
    f_q = get_font("serif_bold", int(34 * k))
    f_a = get_font("sans_bold", int(24 * k))
    f_r = get_font("mono", int(18 * k))

    txt_w = w - 2 * pad - av_sz - int(28 * k)
    q_lines = layout_marked(f'"{quote_txt}"', f_q, txt_w)
    lh = int(44 * k)
    h = max(av_sz + 2 * pad, len(q_lines) * lh + int(110 * k))

    card = Image.new("RGBA", (w, h), (16, 20, 28, 238))
    d = ImageDraw.Draw(card)
    d.rectangle([0, 0, int(8 * k), h], fill=YELLOW + (255,))

    # Avatar bulat
    av_x, av_y = pad, pad
    av_path = _resolve(R, it.get("avatar", ""))
    if av_path and os.path.exists(av_path):
        av = ImageOps.fit(R.assets.image(av_path, "RGBA"), (av_sz, av_sz), LANCZOS)
    else:
        av = Image.new("RGBA", (av_sz, av_sz), (42, 52, 68, 255))
        ini = (str(it.get("author", "?"))[:1]).upper()
        ImageDraw.Draw(av).text((av_sz * 0.5, av_sz * 0.5), ini, fill=YELLOW + (255,),
                                font=get_font("sans_bold", int(48 * k)), anchor="mm")
    cm = Image.new("L", (av_sz, av_sz), 0)
    ImageDraw.Draw(cm).ellipse([0, 0, av_sz - 1, av_sz - 1], fill=255)
    av.putalpha(cm)
    card.alpha_composite(av, (av_x, av_y))

    tx = pad + av_sz + int(28 * k)
    ty = pad
    for toks, _, _ in q_lines:
        for word, hl, wx, _ in toks:
            d.text((tx + wx, ty), word, fill=(YELLOW if hl else WHITE) + (255,), font=f_q)
        ty += lh
    ty += int(12 * k)
    if it.get("author"):
        d.text((tx, ty), str(it["author"]), fill=YELLOW + (255,), font=f_a)
        ty += int(30 * k)
    if it.get("role"):
        d.text((tx, ty), str(it["role"]), fill=(185, 195, 210, 255), font=f_r)

    spr = Sprite(card, 0)
    ef = R.ent(it, legacy=ease_out, new=EASINGS["easeoutexpo"])
    dur, dist = R.enter_params(it, 0.50, 48.0 * k)
    p = ef(clamp01((t - t0) / dur))
    cx, cy = _pos_xy(R, it)
    cx, cy = R.par_xy(it, cx, cy, t0, t)
    blit(canvas, spr, cx - spr.w * 0.5, cy - spr.h * 0.5 + (1.0 - p) * dist, a)


@register_element(
    "lowerThird",
    z_index=88,
    sfx="whoosh",
    doc="Pita identitas narasumber/lokasi di sudut bawah layar.",
    schema={
        "name": "nama utama",
        "role": "jabatan / keterangan baris kedua",
        "side": "left | right (default left)",
        "color": "warna aksen pita (#ffd60a)",
    },
    example={"t": 1.0, "until": 5.0, "name": "Budi Santoso", "role": "Kepala Riset Geologi", "side": "left"},
)
def draw_lowerthird(R, ctx, it):
    canvas, t = ctx.canvas, ctx.t
    t0, until = get_t(it), get_until(it, ctx.send)
    a = env(t, t0, until, 0.22, 0.30)
    if a <= 0 or not it.get("name"):
        return

    k = R.k
    f_n = get_font("sans_bold", int(34 * k))
    f_r = get_font("mono", int(20 * k))
    name, role = str(it["name"]), str(it.get("role", ""))
    accent = col(it.get("color"), YELLOW)
    bw = int(max(f_n.getlength(name), f_r.getlength(role)) + 56 * k)
    bh = int(96 * k if role else 64 * k)

    bar = Image.new("RGBA", (bw, bh), (14, 18, 24, 235))
    d = ImageDraw.Draw(bar)
    d.rectangle([0, 0, int(10 * k), bh], fill=accent + (255,))
    d.text((int(26 * k), int(14 * k)), name, fill=WHITE + (255,), font=f_n)
    if role:
        d.text((int(26 * k), int(56 * k)), role, fill=(190, 200, 212, 255), font=f_r)

    ef = R.ent(it, legacy=ease_out, new=EASINGS["easeoutexpo"])
    p = ef(clamp01((t - t0) / 0.45))
    side = str(it.get("side", "left")).lower()
    y = R.H - int((220 if R.portrait else 150) * k)
    if side == "right":
        x = lerp(R.W + 20, R.W - bw - int(72 * k), p)
    else:
        x = lerp(-bw - 20, int(72 * k), p)
    blit(canvas, Sprite(bar, 0), x, y, a)


@register_element(
    "chapterCard",
    z_index=95,
    sfx="whoosh",
    doc="Layar pembatas bab layar penuh dengan nomor bab, judul, dan subjudul.",
    schema={
        "number": "nomor/label bab (mis. 'BAB 01' atau 'PART II')",
        "title": "judul bab",
        "subtitle": "subjudul opsional",
        "bg": "warna latar (#10141c)",
        "accent": "warna aksen (#ffd60a)",
    },
    example={"t": 0.0, "until": 3.0, "number": "BAB 01", "title": "Peta Baru Energi", "subtitle": "1990 - 2026"},
)
def draw_chaptercard(R, ctx, it):
    canvas, t = ctx.canvas, ctx.t
    t0, until = get_t(it), get_until(it, ctx.send)
    a = env(t, t0, until, 0.35, 0.40)
    if a <= 0:
        return

    k = R.k
    bg = col(it.get("bg"), (14, 18, 24))
    accent = col(it.get("accent"), YELLOW)
    layer = Image.new("RGB", (R.W, R.H), bg)
    m = Image.new("L", (R.W, R.H), int(255 * a))
    paste_masked(canvas, layer, 0, 0, m)

    ef = R.ent(it, legacy=ease_out, new=EASINGS["easeoutexpo"])
    p = ef(clamp01((t - t0) / 0.6))
    cx, cy = R.W * 0.5, R.H * 0.5

    if it.get("number"):
        draw_text(canvas, (cx, cy - 88 * k), str(it["number"]).upper(),
                  get_font("mono_bold", int(28 * k)), accent, a * p, anchor="mm")
    if it.get("title"):
        draw_text(canvas, (cx, cy + (1.0 - p) * 28 * k), str(it["title"]),
                  get_font("serif_bold", int((84 if not R.portrait else 64) * k)), WHITE, a, anchor="mm", shadow=6)
    # Garis aksen melebar dari tengah
    lw = int(220 * k * p)
    if lw > 2:
        bar_m = Image.new("L", (lw, max(2, int(5 * k))), 255)
        blit_col(canvas, accent, bar_m, int(cx - lw * 0.5), int(cy + 58 * k), a)
    if it.get("subtitle"):
        draw_text(canvas, (cx, cy + 96 * k), str(it["subtitle"]),
                  get_font("sans", int(30 * k)), (200, 208, 220), a * p, anchor="mm")


# ============================================================================
# 5. ELEMEN: timeline (horizontal | vertical, progresif)
# ============================================================================
@register_element(
    "timeline",
    z_index=74,
    sfx="tick",
    doc="Garis waktu progresif horizontal atau vertikal yang menyorot tonggak aktif.",
    schema={
        "orient": "horizontal | vertical (default horizontal)",
        "pos": "[fx,fy] pusat timeline (0.5,0.3)",
        "w": "lebar px untuk horizontal (1300)",
        "h": "tinggi px untuk vertical (700)",
        "dur": "durasi animasi progresif (default 2.0)",
        "events": "[{year:'1990', label:'Tahap Awal', active:true}, ...]",
        "color": "warna aksen (#ffd60a)",
    },
    example={
        "t": 0.5, "orient": "horizontal", "pos": [0.5, 0.3],
        "events": [{"year": "1990", "label": "Awal"}, {"year": "2008", "label": "Titik Balik", "active": True}],
    },
)
def draw_timeline(R, ctx, it):
    canvas, t = ctx.canvas, ctx.t
    t0, until = get_t(it), get_until(it, ctx.send)
    a = env(t, t0, until, 0.25, 0.30)
    events = it.get("events") or []
    if a <= 0 or not events:
        return

    k = R.k
    orient = str(it.get("orient", "vertical" if R.portrait else "horizontal")).lower()
    accent = col(it.get("color"), YELLOW)
    dur = max(0.2, float(it.get("dur", 2.0)))
    ef = R.ent(it, legacy=ease_out, new=EASINGS["easeoutcubic"])
    prog = ef(clamp01((t - t0) / dur))

    cx, cy = _pos_xy(R, it, (0.5, 0.3))
    cx, cy = R.par_xy(it, cx, cy, t0, t)
    n = len(events)
    f_yr = get_font("mono_bold", int(28 * k))
    f_lb = get_font("sans", int(22 * k))

    if orient == "vertical":
        span = float(it.get("h", 680 if not R.portrait else 920)) * k
        y0, y1 = cy - span * 0.5, cy + span * 0.5
        mc = MaskCanvas((cx - 40 * k, y0 - 40 * k, cx + 40 * k, y1 + 40 * k), ss=R.ss)
        mc.line([[cx, y0], [cx, y1]], width=4 * k, fill=100)
        mc.line([[cx, y0], [cx, lerp(y0, y1, prog)]], width=6 * k, fill=255)
        blit_col(canvas, accent, mc.done(), mc.x0, mc.y0, a)
        for i, ev in enumerate(events):
            frac = i / max(1, n - 1)
            ep = clamp01((prog - frac * 0.85) / 0.15)
            if ep <= 0.01:
                continue
            ey = lerp(y0, y1, frac)
            act = bool(ev.get("active"))
            r = (14 if act else 9) * k
            cm = MaskCanvas((cx - 24 * k, ey - 24 * k, cx + 24 * k, ey + 24 * k), ss=R.ss)
            cm.circle(cx, ey, r, fill=255)
            blit_col(canvas, RED if act else accent, cm.done(), cm.x0, cm.y0, a * ep)
            draw_text(canvas, (cx - 26 * k, ey), str(ev.get("year", "")), f_yr,
                      accent if act else WHITE, a * ep, anchor="rm", shadow=3)
            draw_text(canvas, (cx + 26 * k, ey), str(ev.get("label", "")), f_lb,
                      WHITE, a * ep, anchor="lm", shadow=3)
    else:
        span = float(it.get("w", 1280 if not R.portrait else 820)) * k
        x0, x1 = cx - span * 0.5, cx + span * 0.5
        mc = MaskCanvas((x0 - 40 * k, cy - 40 * k, x1 + 40 * k, cy + 40 * k), ss=R.ss)
        mc.line([[x0, cy], [x1, cy]], width=4 * k, fill=100)
        mc.line([[x0, cy], [lerp(x0, x1, prog), cy]], width=6 * k, fill=255)
        blit_col(canvas, accent, mc.done(), mc.x0, mc.y0, a)
        for i, ev in enumerate(events):
            frac = i / max(1, n - 1)
            ep = clamp01((prog - frac * 0.85) / 0.15)
            if ep <= 0.01:
                continue
            ex = lerp(x0, x1, frac)
            act = bool(ev.get("active"))
            r = (15 if act else 10) * k
            cm = MaskCanvas((ex - 26 * k, cy - 26 * k, ex + 26 * k, cy + 26 * k), ss=R.ss)
            cm.circle(ex, cy, r, fill=255)
            blit_col(canvas, RED if act else accent, cm.done(), cm.x0, cm.y0, a * ep)
            draw_text(canvas, (ex, cy - 30 * k), str(ev.get("year", "")), f_yr,
                      accent if act else WHITE, a * ep, anchor="ms", shadow=3)
            draw_text(canvas, (ex, cy + 36 * k), str(ev.get("label", "")), f_lb,
                      WHITE, a * ep, anchor="mt", shadow=3)


# ============================================================================
# 6. ELEMEN: lineChart (kurva progresif multi-seri + arsiran + pin anotasi)
# ============================================================================
@register_element(
    "lineChart",
    z_index=76,
    sfx="tick",
    doc="Grafik garis progresif multi-seri dengan area arsiran dan pin anotasi.",
    schema={
        "title": "judul grafik",
        "pos": "[fx,fy] pusat (0.5,0.65)",
        "w": "lebar px (1100)",
        "h": "tinggi px (380)",
        "unit": "satuan sumbu Y (mis. '%')",
        "dur": "durasi animasi kurva (default 2.2)",
        "series": "[{label, color, points:[[x,y],..], pins:[{x,text}]}]",
    },
    example={
        "t": 1.0, "title": "Pertumbuhan", "pos": [0.5, 0.65], "w": 1000, "h": 340, "unit": "%",
        "series": [{"label": "Tren", "color": "#ffd60a", "points": [[1990, 12], [2008, 64], [2026, 91]],
                    "pins": [{"x": 2008, "text": "Lonjakan"}]}],
    },
)
def draw_linechart(R, ctx, it):
    canvas, t = ctx.canvas, ctx.t
    t0, until = get_t(it), get_until(it, ctx.send)
    a = env(t, t0, until, 0.25, 0.30)
    series = it.get("series") or []
    if not series and (it.get("values") or it.get("data") or it.get("auto_gen")):
        raw_vals = it.get("values") or it.get("data") or [22, 35, 48, 64, 82, 95]
        pts = [[i + 1, float(v[1] if isinstance(v, (list, tuple)) and len(v) >= 2 else v)] for i, v in enumerate(raw_vals)]
        series = [{"label": str(it.get("label", "Tren")), "color": it.get("color", "#ffd60a"), "points": pts}]
    if a <= 0 or not series:
        return

    k = R.k
    w = int(float(it.get("w", 1100 if not R.portrait else 900)) * k)
    h = int(float(it.get("h", 380)) * k)
    cx, cy = _pos_xy(R, it, (0.5, 0.65))
    cx, cy = R.par_xy(it, cx, cy, t0, t)
    x0, y0 = cx - w * 0.5, cy - h * 0.5

    # Panel latar semi-transparan
    bg = Image.new("RGBA", (w, h), (12, 16, 24, 215))
    blit(canvas, Sprite(bg, 0), x0, y0, a)

    pad_l, pad_r, pad_t, pad_b = int(76 * k), int(40 * k), int(64 * k), int(54 * k)
    gx0, gy0 = x0 + pad_l, y0 + pad_t
    gx1, gy1 = x0 + w - pad_r, y0 + h - pad_b
    gw, gh = max(10.0, gx1 - gx0), max(10.0, gy1 - gy0)

    if it.get("title"):
        draw_text(canvas, (gx0, y0 + 22 * k), str(it["title"]),
                  get_font("sans_bold", int(26 * k)), WHITE, a, anchor="lt")

    all_pts = [pt for s in series for pt in (s.get("points") or [])]
    if len(all_pts) < 2:
        return
    xs = [float(p[0]) for p in all_pts]
    ys = [float(p[1]) for p in all_pts]
    xmin, xmax = min(xs), max(xs)
    ymin = float(it.get("ymin", min(0.0, min(ys))))
    ymax = float(it.get("ymax", max(ys) * 1.12 or 1.0))
    if xmax <= xmin:
        xmax = xmin + 1.0
    if ymax <= ymin:
        ymax = ymin + 1.0

    # Grid horizontal tipis
    f_ax = get_font("mono_bold", int(22 * k))
    unit = str(it.get("unit", ""))
    grid_mc = MaskCanvas((gx0 - 4, gy0 - 4, gx1 + 4, gy1 + 4), ss=1)
    for gi in range(5):
        frac = gi / 4.0
        yy = lerp(gy1, gy0, frac)
        grid_mc.line([[gx0, yy], [gx1, yy]], width=1, fill=70)
        val = lerp(ymin, ymax, frac)
        draw_text(canvas, (gx0 - 10 * k, yy), f"{fmt_num(val, 0, R.locale)}{unit}", f_ax, (170, 180, 195), a, anchor="rm")
    blit_col(canvas, WHITE, grid_mc.done(), grid_mc.x0, grid_mc.y0, a)

    dur = max(0.2, float(it.get("dur", 2.2)))
    ef = R.ent(it, legacy=ease_out, new=EASINGS["easeoutcubic"])
    prog = ef(clamp01((t - t0) / dur))

    for s in series:
        pts_raw = sorted(s.get("points") or [], key=lambda p: float(p[0]))
        if len(pts_raw) < 2:
            continue
        c = col(s.get("color"), YELLOW)
        sc_pts = [(gx0 + (float(px) - xmin) / (xmax - xmin) * gw,
                   gy1 - (float(py) - ymin) / (ymax - ymin) * gh) for px, py in pts_raw]

        # Potong kurva sesuai prog (0..1)
        x_cut = lerp(sc_pts[0][0], sc_pts[-1][0], prog)
        vis = [sc_pts[0]]
        for p1, p2 in zip(sc_pts, sc_pts[1:]):
            if p2[0] <= x_cut:
                vis.append(p2)
            elif p1[0] < x_cut:
                f = (x_cut - p1[0]) / max(1e-6, p2[0] - p1[0])
                vis.append((x_cut, lerp(p1[1], p2[1], f)))
                break
        if len(vis) < 2:
            continue

        # Area arsiran di bawah kurva
        area_mc = MaskCanvas((gx0 - 4, gy0 - 4, gx1 + 4, gy1 + 4), ss=1)
        poly = [(vis[0][0], gy1)] + vis + [(vis[-1][0], gy1)]
        area_mc.poly(poly, fill=65)
        blit_col(canvas, c, area_mc.done(), area_mc.x0, area_mc.y0, a)

        # Garis kurva utama
        line_mc = MaskCanvas((gx0 - 8, gy0 - 8, gx1 + 8, gy1 + 8), ss=R.ss)
        line_mc.line(vis, width=5 * k, fill=255, round_caps=True)
        blit_col(canvas, c, line_mc.done(), line_mc.x0, line_mc.y0, a)

        # Label sumbu X
        for px, _ in pts_raw:
            sx = gx0 + (float(px) - xmin) / (xmax - xmin) * gw
            draw_text(canvas, (sx, gy1 + 14 * k), str(int(px) if float(px).is_integer() else px),
                      f_ax, (175, 185, 200), a, anchor="mt")

        # Pin anotasi
        for pin in (s.get("pins") or []):
            px_val = float(pin.get("x", 0))
            sx = gx0 + (px_val - xmin) / (xmax - xmin) * gw
            if sx > x_cut + 2:
                continue
            # Interpolasi Y
            sy = vis[-1][1]
            for p1, p2 in zip(pts_raw, pts_raw[1:]):
                if float(p1[0]) <= px_val <= float(p2[0]):
                    f = (px_val - float(p1[0])) / max(1e-6, float(p2[0]) - float(p1[0]))
                    py_v = lerp(float(p1[1]), float(p2[1]), f)
                    sy = gy1 - (py_v - ymin) / (ymax - ymin) * gh
                    break
            pm = MaskCanvas((sx - 18 * k, sy - 18 * k, sx + 18 * k, sy + 18 * k), ss=R.ss)
            pm.circle(sx, sy, 8 * k, fill=255)
            blit_col(canvas, WHITE, pm.done(), pm.x0, pm.y0, a)
            draw_text(canvas, (sx, sy - 22 * k), str(pin.get("text", "")),
                      get_font("sans_bold", int(20 * k)), c, a, anchor="ms", shadow=3)


# ============================================================================
# 7. ELEMEN: waffleGrid (grid 10x10 titik untuk persentase)
# ============================================================================
@register_element(
    "waffleGrid",
    z_index=75,
    sfx="tick",
    doc="Grid 10x10 titik/kotak untuk visualisasi persentase secara intuitif.",
    schema={
        "value": "persentase 0..100 (mis. 68)",
        "label": "keterangan di bawah/samping grid",
        "pos": "[fx,fy] pusat (0.5,0.5)",
        "size": "ukuran sisi grid px (340)",
        "shape": "circle | square (default circle)",
        "color": "warna aktif (#ffd60a)",
        "bg_color": "warna non-aktif (#334155)",
    },
    example={"t": 1.0, "value": 68, "label": "68% pasokan global", "pos": [0.5, 0.5], "color": "#ffd60a"},
)
def draw_wafflegrid(R, ctx, it):
    canvas, t = ctx.canvas, ctx.t
    t0, until = get_t(it), get_until(it, ctx.send)
    a = env(t, t0, until, 0.25, 0.30)
    if a <= 0:
        return

    k = R.k
    val = clamp01(float(it.get("value", 50)) / 100.0) * 100.0
    size = float(it.get("size", 340)) * k
    c_on = col(it.get("color"), YELLOW)
    c_off = col(it.get("bg_color"), (55, 65, 82))
    shape = str(it.get("shape", "circle")).lower()

    ef = R.ent(it, legacy=ease_out, new=EASINGS["easeoutexpo"])
    prog = ef(clamp01((t - t0) / float(it.get("dur", 1.2))))
    filled = int(round(val * prog))

    cx, cy = _pos_xy(R, it)
    cx, cy = R.par_xy(it, cx, cy, t0, t)
    x0, y0 = cx - size * 0.5, cy - size * 0.5
    step = size / 10.0
    r = step * 0.36

    mc_on = MaskCanvas((x0 - 8, y0 - 8, x0 + size + 8, y0 + size + 8), ss=R.ss)
    mc_off = MaskCanvas((x0 - 8, y0 - 8, x0 + size + 8, y0 + size + 8), ss=R.ss)
    for idx in range(100):
        row = 9 - (idx // 10)  # isi dari bawah ke atas
        col_i = idx % 10
        px = x0 + (col_i + 0.5) * step
        py = y0 + (row + 0.5) * step
        target = mc_on if idx < filled else mc_off
        if shape == "square":
            target.rrect(px - r, py - r, px + r, py + r, r * 0.25, fill=255)
        else:
            target.circle(px, py, r, fill=255)

    blit_col(canvas, c_off, mc_off.done(), mc_off.x0, mc_off.y0, a)
    blit_col(canvas, c_on, mc_on.done(), mc_on.x0, mc_on.y0, a)

    draw_text(canvas, (cx, y0 - 24 * k), f"{int(round(val * prog))}%",
              get_font("sans_bold", int(56 * k)), c_on, a, anchor="ms", shadow=4)
    if it.get("label"):
        draw_text(canvas, (cx, y0 + size + 28 * k), str(it["label"]),
                  get_font("sans", int(26 * k)), WHITE, a, anchor="mt", shadow=3)


# ============================================================================
# 8. ELEMEN: versus (layar terbelah 2 sisi: kiri-kanan 16:9, atas-bawah 9:16)
# ============================================================================
@register_element(
    "versus",
    z_index=68,
    sfx="whoosh",
    doc="Perbandingan layar terbelah dua sisi: kiri-kanan di 16:9, atas-bawah di 9:16.",
    schema={
        "left": "{title, value, subtitle, color}",
        "right": "{title, value, subtitle, color}",
        "badge": "teks pemisah di tengah (default 'VS')",
    },
    example={
        "t": 0.5, "until": 5.0,
        "left": {"title": "Baterai LFP", "value": "Rp 95 jt", "subtitle": "Tahan lama", "color": "#2dd4bf"},
        "right": {"title": "Baterai NMC", "value": "Rp 140 jt", "subtitle": "Kepadatan tinggi", "color": "#e63946"},
    },
)
def draw_versus(R, ctx, it):
    canvas, t = ctx.canvas, ctx.t
    t0, until = get_t(it), get_until(it, ctx.send)
    a = env(t, t0, until, 0.30, 0.35)
    if a <= 0:
        return

    k = R.k
    items = it.get("items") or [it.get("left", {}), it.get("right", {})]
    if len(items) < 2:
        return
    a_it, b_it = items[0], items[1]
    ca = col(a_it.get("color"), (45, 212, 191))
    cb = col(b_it.get("color"), RED)

    ef = R.ent(it, legacy=ease_out, new=EASINGS["easeoutexpo"])
    p = ef(clamp01((t - t0) / 0.55))

    W, H = R.W, R.H
    if R.portrait:
        hh = H // 2
        off = int((1.0 - p) * hh * 0.25)
        for idx, (side, c, y0) in enumerate(((a_it, ca, -off), (b_it, cb, hh + off))):
            bg = Image.new("RGB", (W, hh), tuple(int(v * 0.24) for v in c))
            paste_masked(canvas, bg, 0, y0, Image.new("L", (W, hh), int(235 * a)))
            cy = y0 + hh * 0.5
            draw_text(canvas, (W * 0.5, cy - 64 * k), str(side.get("title", "")),
                      get_font("sans_bold", int(46 * k)), WHITE, a, anchor="mm", shadow=4)
            draw_text(canvas, (W * 0.5, cy + 16 * k), str(side.get("value", "")),
                      get_font("sans_bold", int(84 * k)), c, a, anchor="mm", shadow=5)
            if side.get("subtitle"):
                draw_text(canvas, (W * 0.5, cy + 84 * k), str(side["subtitle"]),
                          get_font("sans", int(28 * k)), (215, 222, 232), a, anchor="mm")
    else:
        hw = W // 2
        off = int((1.0 - p) * hw * 0.25)
        for side, c, x0 in ((a_it, ca, -off), (b_it, cb, hw + off)):
            bg = Image.new("RGB", (hw, H), tuple(int(v * 0.24) for v in c))
            paste_masked(canvas, bg, x0, 0, Image.new("L", (hw, H), int(235 * a)))
            cx = x0 + hw * 0.5
            draw_text(canvas, (cx, H * 0.5 - 88 * k), str(side.get("title", "")),
                      get_font("sans_bold", int(50 * k)), WHITE, a, anchor="mm", shadow=4)
            draw_text(canvas, (cx, H * 0.5 + 8 * k), str(side.get("value", "")),
                      get_font("sans_bold", int(104 * k)), c, a, anchor="mm", shadow=5)
            if side.get("subtitle"):
                draw_text(canvas, (cx, H * 0.5 + 94 * k), str(side["subtitle"]),
                          get_font("sans", int(30 * k)), (215, 222, 232), a, anchor="mm")

    # Badge tengah "VS"
    r = int(46 * k)
    cm = MaskCanvas((W * 0.5 - r - 4, H * 0.5 - r - 4, W * 0.5 + r + 4, H * 0.5 + r + 4), ss=R.ss)
    cm.circle(W * 0.5, H * 0.5, r, fill=255)
    blit_col(canvas, YELLOW, cm.done(), cm.x0, cm.y0, a)
    draw_text(canvas, (W * 0.5, H * 0.5), str(it.get("badge", "VS")),
              get_font("sans_bold", int(34 * k)), INK, a, anchor="mm")


# ============================================================================
# 9. ELEMEN: mapHud (skala jarak dinamis km/mi/nm + koordinat pusat kamera)
# ============================================================================
@register_element(
    "mapHud",
    z_index=86,
    sfx=None,
    doc="HUD peta: bilah skala jarak dinamis (km/mi/nm) dan koordinat pusat kamera.",
    schema={
        "scaleBar": "tampilkan bilah skala jarak (default true)",
        "coords": "tampilkan koordinat pusat kamera (default true)",
        "unit": "km | mi | nm (default km)",
        "pos": "[fx,fy] sudut kiri-bawah HUD (opsional)",
    },
    example={"scaleBar": True, "coords": True, "unit": "km"},
)
def draw_maphud(R, ctx, it):
    canvas, cam, t = ctx.canvas, ctx.cam, ctx.t
    if cam is None:
        return
    t0, until = get_t(it, ctx.scene.get("start", 0.0)), get_until(it, ctx.send)
    a = env(t, t0, until, 0.25, 0.25)
    if a <= 0:
        return

    k = R.k
    lat = unmerc(getattr(cam, "ym", getattr(cam, "cy", 0.0)))
    lon = float(getattr(cam, "lon", getattr(cam, "cx", 0.0)))
    km_per_px = cam.km_per_px(lat)
    unit = str(it.get("unit", "km")).lower()
    factor = {"km": 1.0, "mi": 0.621371, "nm": 0.539957}.get(unit, 1.0)
    u_per_px = km_per_px * factor

    # Pilih angka bulat rapi mendekati ~180 px
    target_val = u_per_px * (180.0 * k)
    mag = 10.0 ** math.floor(math.log10(max(1e-6, target_val)))
    nice = min((1, 2, 5, 10), key=lambda m: abs(m * mag - target_val)) * mag
    bar_px = max(30.0, nice / max(1e-9, u_per_px))

    x = int(52 * k)
    y = int(R.H - (130 if R.portrait else 74) * k)
    f_hud = get_font("mono_bold", int(18 * k))

    if it.get("scaleBar", True):
        mc = MaskCanvas((x - 4, y - 16 * k, x + bar_px + 8, y + 12 * k), ss=R.ss)
        mc.line([[x, y - 8 * k], [x, y], [x + bar_px, y], [x + bar_px, y - 8 * k]], width=3 * k, fill=255)
        blit_col(canvas, WHITE, mc.done(), mc.x0, mc.y0, a * 0.9)
        lbl = f"{int(nice) if nice >= 1 else nice:.0f} {unit}" if nice >= 1 else f"{nice:.2f} {unit}"
        draw_text(canvas, (x + bar_px * 0.5, y - 12 * k), lbl, f_hud, WHITE, a * 0.9, anchor="ms", shadow=2)

    if it.get("coords", True):
        ns = "N" if lat >= 0 else "S"
        ew = "E" if lon >= 0 else "W"
        ctext = f"{abs(lat):05.2f}°{ns}  {abs(lon):06.2f}°{ew}"
        cx_c = R.W - int(52 * k)
        draw_text(canvas, (cx_c, y), ctext, f_hud, (220, 228, 238), a * 0.9, anchor="rs", shadow=2)


# ============================================================================
# 10. ELEMEN: route hidup (replace=True: marching ants dash + neon outer glow)
# ============================================================================
@register_element(
    "route",
    z_index=30,
    sfx="whoosh",
    replace=True,
    doc="Rute lengkung peta hidup: dash bergerak (marching ants) + outer glow tipis bergaya neon/LED.",
    schema={
        "from": "[lon,lat] titik asal",
        "to": "[lon,lat] titik tujuan",
        "dur": "durasi animasi garis (2.0)",
        "color": "warna rute (#ffd60a)",
        "curve": "kelengkungan (0.22)",
        "width": "tebal garis px (7)",
        "dash": "[on, off] pola putus-putus (opsional)",
        "dash_speed": "kecepatan marching ants px/detik (default 55)",
        "glow": "true/false atau radius glow (default true)",
        "arrow": "panah ujung (default true)",
        "label": "label di tengah rute",
    },
    example={"from": [106.8, -6.2], "to": [121.5, 31.2], "t": 1.0, "dur": 2.0, "dash": [26, 16], "glow": True},
)
def draw_route_v2(R, ctx, it):
    canvas, cam, t = ctx.canvas, ctx.cam, ctx.t
    if cam is None:
        return
    t0, until = get_t(it), get_until(it, ctx.send)
    a = env(t, t0, until, 0.20, 0.30)
    if a <= 0 or "from" not in it or "to" not in it:
        return

    k = R.k
    p0 = np.array(cam.xy(*it["from"]), dtype=np.float64)
    p1 = np.array(cam.xy(*it["to"]), dtype=np.float64)
    mid = (p0 + p1) * 0.5
    dv = p1 - p0
    perp = np.array([-dv[1], dv[0]])
    ctrl = mid + perp * float(it.get("curve", 0.22))

    # Sample kurva Bezier kuadratik
    n_seg = 96
    us = np.linspace(0.0, 1.0, n_seg)
    pts = ((1 - us)[:, None] ** 2) * p0 + (2 * (1 - us) * us)[:, None] * ctrl + (us[:, None] ** 2) * p1

    dur = max(0.1, float(it.get("dur", 2.0)))
    ef = R.ent(it, legacy=ease_io, new=EASINGS["easeinoutcubic"])
    prog = ef(clamp01((t - t0) / dur))
    if prog <= 0.01:
        return

    # Panjang kumulatif untuk potong progres & marching ants
    seglen = np.linalg.norm(np.diff(pts, axis=0), axis=1)
    cum = np.concatenate(([0.0], np.cumsum(seglen)))
    total_len = cum[-1]
    if total_len < 2.0:
        return
    max_d = total_len * prog
    idx_end = int(np.searchsorted(cum, max_d))
    vis = pts[:max(2, min(len(pts), idx_end + 1))]

    pad = int(42 * k)
    x0, y0 = vis[:, 0].min() - pad, vis[:, 1].min() - pad
    x1, y1 = vis[:, 0].max() + pad, vis[:, 1].max() + pad
    if x1 < 0 or y1 < 0 or x0 > R.W or y0 > R.H:
        return

    color = col(it.get("color"), YELLOW)
    width = float(it.get("width", 7)) * k
    dash = it.get("dash")

    mc = MaskCanvas((x0, y0, x1, y1), ss=R.ss)
    if dash and len(dash) >= 2:
        on_l, off_l = max(4.0, float(dash[0]) * k), max(4.0, float(dash[1]) * k)
        period = on_l + off_l
        speed = float(it.get("dash_speed", 55.0)) * k
        offset = ((t - t0) * speed) % period if it.get("animate_dash", True) else 0.0
        # Gambar segmen putus-putus sepanjang vis
        d_cur = -offset
        while d_cur < max_d:
            s_a, s_b = max(0.0, d_cur), min(max_d, d_cur + on_l)
            if s_b - s_a > 1.0:
                sub = []
                for dd in np.linspace(s_a, s_b, max(2, int((s_b - s_a) / 8) + 2)):
                    i = min(len(pts) - 2, max(0, int(np.searchsorted(cum, dd) - 1)))
                    f = (dd - cum[i]) / max(1e-6, cum[i + 1] - cum[i])
                    sub.append(pts[i] * (1 - f) + pts[i + 1] * f)
                mc.line(sub, width=width, fill=255, round_caps=True)
            d_cur += period
    else:
        mc.line(vis, width=width, fill=255, round_caps=True)

    # Panah ujung
    if it.get("arrow", True) and len(vis) >= 2:
        tip = vis[-1]
        tan = vis[-1] - vis[-2]
        nrm = np.linalg.norm(tan)
        if nrm > 1e-3:
            tan /= nrm
            ort = np.array([-tan[1], tan[0]])
            sz = width * 2.4
            mc.poly([tip + tan * sz * 0.4, tip - tan * sz + ort * sz * 0.65, tip - tan * sz - ort * sz * 0.65], fill=255)

    mask = mc.done()

    # Outer glow tipis bergaya neon/LED map
    glow = it.get("glow", True)
    if glow:
        rad = float(glow) * k if isinstance(glow, (int, float)) and not isinstance(glow, bool) else 7.0 * k
        gmask = mask.filter(ImageFilter.GaussianBlur(max(1.5, rad)))
        blit_col(canvas, lighten(color, 0.25), gmask, mc.x0, mc.y0, a * 0.55)

    blit_col(canvas, color, mask, mc.x0, mc.y0, a)

    if it.get("label") and prog > 0.45:
        mp = vis[len(vis) // 2]
        draw_text(canvas, (mp[0], mp[1] - 18 * k), str(it["label"]),
                  get_font("sans_bold", int(24 * k)), WHITE, a, anchor="ms", shadow=4)
