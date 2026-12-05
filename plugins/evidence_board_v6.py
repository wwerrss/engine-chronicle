# -*- coding: utf-8 -*-
"""
plugins/evidence_board_v6.py - Tahap 1 s/d 4.1:
  - boardCanvas (infinite pan, multi-keyframe whip-pan + velocity tracking)
  - filmstripOverlay, tornPaper, polaroidCard, redString
  - dateStampBox, editorialReveal, deskSpotlight
  - boardPostFX (directional motion blur saat whip-pan + depth-of-field)
"""
from __future__ import annotations

import math
import os
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageOps

from render import (
    EASINGS, Sprite, blit, clamp01, col, ease_out, env,
    get_font, get_t, get_until, lerp, register_element
)

_RESAMPLE = getattr(Image, "Resampling", Image)
_BICUBIC = _RESAMPLE.BICUBIC
_BILINEAR = _RESAMPLE.BILINEAR
_LANCZOS = _RESAMPLE.LANCZOS
_AFFINE = getattr(Image, "Transform", Image).AFFINE


# ---------------------------------------------------------------------------
# Helper: Virtual Board Camera
# ---------------------------------------------------------------------------
def _get_board_cam(ctx):
    return ctx.scene.get("_board_cam", (0.5, 0.5, 1.0))


def _board_to_screen(R, ctx, it, fx, fy):
    space = str(it.get("space", "board")).lower()
    if space == "screen":
        return fx * R.W, fy * R.H, 1.0
    cx, cy, zoom = _get_board_cam(ctx)
    sx = (fx - cx) * zoom * R.W + R.W * 0.5
    sy = (fy - cy) * zoom * R.H + R.H * 0.5
    return sx, sy, zoom


def _eval_board_cam(it, t, t0, until):
    kfs = it.get("keyframes")
    if isinstance(kfs, list) and len(kfs) >= 2:
        pts = sorted(kfs, key=lambda x: float(x.get("t", 0.0)))
        if t <= float(pts[0].get("t", 0.0)):
            p = pts[0].get("pos", [0.5, 0.5, 1.0])
            return float(p[0]), float(p[1]), float(p[2])
        if t >= float(pts[-1].get("t", 0.0)):
            p = pts[-1].get("pos", [0.5, 0.5, 1.0])
            return float(p[0]), float(p[1]), float(p[2])
        for i in range(len(pts) - 1):
            ta, tb = float(pts[i].get("t", 0.0)), float(pts[i + 1].get("t", 0.0))
            if ta <= t <= tb:
                pa = pts[i].get("pos", [0.5, 0.5, 1.0])
                pb = pts[i + 1].get("pos", [0.5, 0.5, 1.0])
                u = clamp01((t - ta) / max(0.001, tb - ta))
                ek = str(pts[i + 1].get("easing", it.get("easing", "easeinoutcubic"))).lower().replace("_", "").replace("-", "")
                e = EASINGS.get(ek, ease_out)(u)
                vx = lerp(float(pa[0]), float(pb[0]), e)
                vy = lerp(float(pa[1]), float(pb[1]), e)
                vz = math.exp(lerp(math.log(max(0.2, float(pa[2]))), math.log(max(0.2, float(pb[2]))), e))
                return vx, vy, vz

    c_from = it.get("cam_from", [0.5, 0.5, 1.0])
    c_to = it.get("cam_to", c_from)
    dur = max(0.001, float(it.get("dur", until - t0)))
    u = clamp01((t - t0) / dur)
    ek = str(it.get("easing", "easeinoutcubic")).lower().replace("_", "").replace("-", "")
    e = EASINGS.get(ek, ease_out)(u)
    vx = lerp(float(c_from[0]), float(c_to[0]), e)
    vy = lerp(float(c_from[1]), float(c_to[1]), e)
    vz = math.exp(lerp(math.log(max(0.2, float(c_from[2]))), math.log(max(0.2, float(c_to[2]))), e))
    return vx, vy, vz


# ---------------------------------------------------------------------------
# 1. BOARD CANVAS (Infinite Tiled Pan + Keyframes)
# ---------------------------------------------------------------------------
@register_element(
    "boardCanvas",
    z_index=2,
    doc="Latar papan bertekstur (corkboard | slate | parchment) dengan kamera pan/zoom multi-keyframe.",
    schema={
        "style": "corkboard | slate | parchment (default slate)",
        "cam_from": "[fx, fy, zoom] posisi awal",
        "cam_to": "[fx, fy, zoom] posisi akhir",
        "keyframes": "daftar [{'t':0, 'pos':[fx,fy,zoom], 'easing':'easeinoutcubic'}, ...]",
    },
)
def draw_board_canvas(R, ctx, it):
    t = ctx.t
    t0 = get_t(it, ctx.scene.get("start", 0.0))
    until = get_until(it, ctx.send)
    if t < t0 or t >= until:
        return

    style = str(it.get("style", "slate")).lower()
    vx, vy, vz = _eval_board_cam(it, t, t0, until)
    vx_p, vy_p, _ = _eval_board_cam(it, max(t0, t - 1.0 / 30.0), t0, until)
    ctx.scene["_board_cam"] = (vx, vy, vz)
    ctx.scene["_board_vel"] = ((vx - vx_p) * vz * R.W, (vy - vy_p) * vz * R.H)

    def build_tile():
        tw, th = max(256, R.W // 2), max(256, R.H // 2)
        rng = np.random.default_rng(42 if style == "corkboard" else 99)
        if style == "corkboard":
            base = np.array([154, 112, 74], dtype=np.float32)
            noise = rng.normal(0.0, 14.0, (th // 2, tw // 2, 3)).astype(np.float32)
            speck = (rng.random((th // 2, tw // 2, 1)) > 0.92).astype(np.float32) * -28.0
            arr = np.clip(base + noise + speck, 20, 230).astype(np.uint8)
            im = Image.fromarray(arr, "RGB").resize((tw, th), _BICUBIC)
        elif style == "parchment":
            base = np.array([216, 198, 166], dtype=np.float32)
            noise = rng.normal(0.0, 9.0, (th // 2, tw // 2, 1)).astype(np.float32)
            arr = np.clip(base + noise, 30, 245).astype(np.uint8)
            im = Image.fromarray(arr, "RGB").resize((tw, th), _BICUBIC)
        else:
            base = np.array([24, 26, 30], dtype=np.float32)
            noise = rng.normal(0.0, 6.0, (th // 2, tw // 2, 1)).astype(np.float32)
            arr = np.clip(base + noise, 8, 80).astype(np.uint8)
            im = Image.fromarray(arr, "RGB").resize((tw, th), _BICUBIC)
        return Sprite(im.convert("RGBA"), 0)

    tile = R._cache_spr(("board_tile", style, R.W, R.H), build_tile, 6)
    tw_s = max(64, int(round(tile.w * vz)))
    th_s = max(64, int(round(tile.h * vz)))
    ox = -int(round(vx * R.W * vz)) % tw_s
    oy = -int(round(vy * R.H * vz)) % th_s
    for tx in range(ox - tw_s, R.W, tw_s):
        for ty in range(oy - th_s, R.H, th_s):
            blit(ctx.canvas, tile, tx, ty, 1.0, vz)


# ---------------------------------------------------------------------------
# 2. FILMSTRIP OVERLAY
# ---------------------------------------------------------------------------
@register_element(
    "filmstripOverlay",
    z_index=25,
    doc="Overlay pita film 35mm semi-transparan yang bergerak perlahan di latar belakang.",
    schema={
        "pos": "[fx, fy] titik pusat pita film",
        "angle": "kemiringan pita film dalam derajat (default -14)",
        "speed": "kecepatan geser piksel/detik (default 35)",
        "opacity": "opasitas 0..1 (default 0.55)",
        "width": "lebar pita film px (default 140)",
    },
)
def draw_filmstrip_overlay(R, ctx, it):
    t = ctx.t
    t0, until = get_t(it), get_until(it, ctx.send)
    a = env(t, t0, until, 0.35, 0.35) * float(it.get("opacity", 0.55))
    if a <= 0.01:
        return

    k = R.k
    strip_h = max(48, int(round(float(it.get("width", 140)) * k)))
    angle = float(it.get("angle", -14.0))
    speed = float(it.get("speed", 35.0)) * k
    strip_w = int(round(max(R.W, R.H) * 1.8))

    def build_strip():
        im = Image.new("RGBA", (strip_w, strip_h), (48, 44, 40, 220))
        dr = ImageDraw.Draw(im, "RGBA")
        mask = Image.new("L", (strip_w, strip_h), 220)
        mdr = ImageDraw.Draw(mask)
        perf_w, perf_h = max(8, int(round(14 * k))), max(6, int(round(10 * k)))
        step, margin_y = max(16, int(round(26 * k))), max(4, int(round(8 * k)))
        for x in range(0, strip_w, step):
            mdr.rounded_rectangle([x, margin_y, x + perf_w, margin_y + perf_h], radius=2, fill=0)
            mdr.rounded_rectangle([x, strip_h - margin_y - perf_h, x + perf_w, strip_h - margin_y], radius=2, fill=0)
        frame_step = int(round(strip_h * 1.35))
        fy0, fy1 = margin_y + perf_h + int(round(6 * k)), strip_h - margin_y - perf_h - int(round(6 * k))
        for x in range(0, strip_w, frame_step):
            dr.rectangle([x + int(round(4 * k)), fy0, x + frame_step - int(round(6 * k)), fy1],
                         fill=(32, 30, 28, 220), outline=(190, 175, 150, 90), width=max(1, int(round(k))))
        dr.line([(0, 1), (strip_w, 1)], fill=(200, 185, 160, 75), width=max(1, int(round(k))))
        dr.line([(0, strip_h - 2), (strip_w, strip_h - 2)], fill=(200, 185, 160, 75), width=max(1, int(round(k))))
        im.putalpha(mask)
        im = im.rotate(angle, resample=_BICUBIC, expand=True)
        return Sprite(im, 0)

    spr = R._cache_spr(("filmstrip_v2", strip_w, strip_h, angle, R.W), build_strip, 8)
    fx, fy = it.get("pos", [0.5, 0.25])
    shift = ((t - t0) * speed) % max(40, int(round(140 * k)))
    rad = math.radians(-angle)
    cx = float(fx) * R.W + math.cos(rad) * shift
    cy = float(fy) * R.H + math.sin(rad) * shift
    blit(ctx.canvas, spr, cx - spr.w / 2, cy - spr.h / 2, a, 1.0)


# ---------------------------------------------------------------------------
# 3. TORN PAPER
# ---------------------------------------------------------------------------
def _make_torn_mask(w, h, seed=11, roughness=7):
    w, h = int(w), int(h)
    rng = np.random.default_rng(seed)
    mask = Image.new("L", (w, h), 0)
    pts = []
    step = max(8, w // 45)
    pad = min(12, w // 6, h // 6)
    for x in range(pad, w - pad, step):
        pts.append((x, pad + int(rng.integers(-roughness, roughness + 1))))
    for y in range(pad, h - pad, step):
        pts.append((w - pad + int(rng.integers(-roughness, roughness + 1)), y))
    for x in range(w - pad, pad, -step):
        pts.append((x, h - pad + int(rng.integers(-roughness, roughness + 1))))
    for y in range(h - pad, pad, -step):
        pts.append((pad + int(rng.integers(-roughness, roughness + 1)), y))
    if len(pts) >= 3:
        ImageDraw.Draw(mask).polygon(pts, fill=255)
    return mask


@register_element(
    "tornPaper",
    z_index=48,
    sfx="paper",
    doc="Kertas perkamen dengan pinggiran sobek prosedural, tekstur kertas tua, dan teks.",
    schema={"title": "judul", "text": "isi teks", "pos": "[fx, fy]", "w": "540", "tilt": "-2.0", "color": "#e8d7b8", "space": "board | screen"},
)
def draw_torn_paper(R, ctx, it):
    t = ctx.t
    t0, until = get_t(it), get_until(it, ctx.send)
    a = env(t, t0, until, 0.30, 0.30)
    if a <= 0.01:
        return

    k = R.k
    w = max(80, int(round(float(it.get("w", 540)) * k)))
    tilt = float(it.get("tilt", -2.0))
    base_rgb = col(it.get("color"), (232, 215, 184))
    title = str(it.get("title", "")).strip()
    body = str(it.get("text", "")).strip()
    seed = int(it.get("seed", abs(hash(title + body)) % 10000))

    def build():
        pad = int(round(42 * k))
        inner_w = max(40, w - pad * 2)
        spr_title = R.marked_sprite(title, "serif_bold", max(12, int(round(34 * k))), inner_w, (32, 26, 22), (180, 45, 40), "left", 0, 1.15) if title else None
        spr_body = R.marked_sprite(body, "mono", max(10, int(round(20 * k))), inner_w, (48, 42, 36), (200, 140, 20), "left", 0, 1.35) if body else None
        content_h = (int(round(spr_title.th + 16 * k)) if spr_title else 0) + (int(round(spr_body.th)) if spr_body else int(round(120 * k)))
        h = int(round(max(200 * k, content_h + pad * 2)))

        rng = np.random.default_rng(seed)
        noise = rng.normal(0.0, 6.5, (h, w, 1)).astype(np.float32)
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        edge = np.maximum(np.abs(xx / max(1, w) - 0.5) * 2.0, np.abs(yy / max(1, h) - 0.5) * 2.0)
        shade = np.clip((edge - 0.65) / 0.35, 0.0, 1.0)[..., None] * 28.0
        arr = np.clip(np.array(base_rgb, dtype=np.float32)[None, None, :] + noise - shade, 0, 255).astype(np.uint8)

        paper = Image.fromarray(arr, "RGB").convert("RGBA")
        mask = _make_torn_mask(w, h, seed=seed, roughness=max(3, int(round(7 * k))))
        paper.putalpha(mask)

        cy = pad
        if spr_title:
            tl = spr_title.rgb.convert("RGBA"); tl.putalpha(spr_title.a)
            paper.alpha_composite(tl, (int(round(pad - spr_title.m)), int(round(cy - spr_title.m))))
            cy += int(round(spr_title.th + 16 * k))
        if spr_body:
            bl = spr_body.rgb.convert("RGBA"); bl.putalpha(spr_body.a)
            paper.alpha_composite(bl, (int(round(pad - spr_body.m)), int(round(cy - spr_body.m))))

        m = int(round(32 * k))
        full = Image.new("RGBA", (w + m * 2, h + m * 2), (0, 0, 0, 0))
        sh = Image.new("RGBA", (w + m * 2, h + m * 2), (0, 0, 0, 0))
        sh.paste((0, 0, 0, 145), (m + int(round(8 * k)), m + int(round(12 * k))), mask)
        sh = sh.filter(ImageFilter.GaussianBlur(max(1, int(round(12 * k)))))
        full.alpha_composite(sh)
        full.alpha_composite(paper, (m, m))
        full = full.rotate(tilt, resample=_BICUBIC, expand=True)
        return Sprite(full, 0)

    spr = R._cache_spr(("tornPaper", title, body, w, tilt, base_rgb, seed, R.W), build, 24)
    ef = R.ent(it, legacy=ease_out, new=EASINGS.get("easeoutcubic", ease_out))
    dur, _ = R.enter_params(it, 0.45, 0.0)
    sc_in = lerp(0.92, 1.0, ef(clamp01((t - t0) / dur)))

    fx, fy = it.get("pos", [0.65, 0.5])
    cx, cy, zoom = _board_to_screen(R, ctx, it, float(fx), float(fy))
    cx, cy = R.par_xy(it, cx, cy, t0, t)
    sc = sc_in * zoom
    blit(ctx.canvas, spr, cx - spr.w * sc / 2, cy - spr.h * sc / 2, a, sc)


# ---------------------------------------------------------------------------
# 4. POLAROID CARD
# ---------------------------------------------------------------------------
@register_element(
    "polaroidCard",
    z_index=55,
    sfx="paper",
    doc="Bingkai foto Polaroid klasik dengan selotip (tape) atau paku pin (pushpin).",
    schema={"src": "path", "caption": "teks", "pos": "[fx, fy]", "w": "380", "tilt": "-5.0", "pin": "tape|pushpin|none", "space": "board|screen"},
)
def draw_polaroid_card(R, ctx, it):
    t = ctx.t
    t0, until = get_t(it), get_until(it, ctx.send)
    a = env(t, t0, until, 0.28, 0.30)
    if a <= 0.01:
        return

    k = R.k
    w = max(80, int(round(float(it.get("w", 380)) * k)))
    tilt = float(it.get("tilt", -5.0))
    caption = str(it.get("caption", "")).strip()
    pin_type = str(it.get("pin", "tape")).lower()
    pin_rgb = col(it.get("pin_color"), (220, 38, 38))
    src = str(it.get("src", "")).strip()
    sepia = bool(it.get("sepia", True))

    def build():
        border, bot_border = int(round(18 * k)), int(round(64 * k))
        pw, ph = max(40, w - border * 2), max(40, int(round((w - border * 2) * 0.85)))
        card_w, card_h = w, border + ph + bot_border

        resolved = R.resolve_path(src) if (src and hasattr(R, "resolve_path")) else src
        if resolved and os.path.isfile(resolved):
            photo = ImageOps.fit(Image.open(resolved).convert("RGB"), (pw, ph), method=_LANCZOS)
        else:
            photo = Image.new("RGB", (pw, ph), (72, 68, 62))
            ImageDraw.Draw(photo).rectangle([int(pw * 0.1), int(ph * 0.1), int(pw * 0.9), int(ph * 0.9)], outline=(120, 112, 98), width=2)

        if sepia:
            arr = np.asarray(photo, dtype=np.float32)
            gray = 0.299 * arr[..., 0] + 0.587 * arr[..., 1] + 0.114 * arr[..., 2]
            sep = np.stack([gray * 1.06 + 14, gray * 0.96 + 6, gray * 0.80 - 6], axis=-1)
            photo = Image.fromarray(np.clip(sep, 0, 255).astype(np.uint8), "RGB")

        m = int(round(44 * k))
        cw, ch = card_w + m * 2, card_h + m * 2
        card = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        sh = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        ImageDraw.Draw(sh).rectangle([m + int(round(7 * k)), m + int(round(11 * k)), m + card_w + int(round(7 * k)), m + card_h + int(round(11 * k))], fill=(0, 0, 0, 160))
        card.alpha_composite(sh.filter(ImageFilter.GaussianBlur(max(1, int(round(11 * k))))))

        dr = ImageDraw.Draw(card, "RGBA")
        dr.rectangle([m, m, m + card_w, m + card_h], fill=(241, 236, 224, 255), outline=(205, 198, 182, 255), width=max(1, int(round(k))))
        card.paste(photo, (m + border, m + border))

        if caption:
            cap_spr = R.marked_sprite(caption, "serif_italic", max(10, int(round(22 * k))), pw, (45, 40, 36), (180, 40, 40), "center", 0, 1.1)
            cl = cap_spr.rgb.convert("RGBA"); cl.putalpha(cap_spr.a)
            card.alpha_composite(cl, (int(round(m + border + (pw - cap_spr.tw) / 2 - cap_spr.m)), int(round(m + border + ph + 16 * k - cap_spr.m))))

        if pin_type == "tape":
            tw_t, th_t = int(round(96 * k)), int(round(28 * k))
            tx_t, ty_t = m + (card_w - tw_t) // 2, m - int(round(10 * k))
            dr.rectangle([tx_t, ty_t, tx_t + tw_t, ty_t + th_t], fill=(224, 206, 152, 185), outline=(196, 178, 126, 200), width=1)
        elif pin_type == "pushpin":
            px_p, py_p, pr = m + card_w // 2, m + int(round(10 * k)), int(round(11 * k))
            dr.ellipse([px_p - pr + 3 * k, py_p - pr + 5 * k, px_p + pr + 3 * k, py_p + pr + 5 * k], fill=(0, 0, 0, 120))
            dr.ellipse([px_p - pr, py_p - pr, px_p + pr, py_p + pr], fill=pin_rgb + (255,), outline=(255, 255, 255, 140), width=max(1, int(round(k))))
            dr.ellipse([px_p - pr * 0.4, py_p - pr * 0.4, px_p, py_p], fill=(255, 255, 255, 160))

        card = card.rotate(tilt, resample=_BICUBIC, expand=True)
        return Sprite(card, 0)

    spr = R._cache_spr(("polaroid", src, caption, w, tilt, pin_type, pin_rgb, sepia, R.W), build, 32)
    ef = R.ent(it, legacy=ease_out, new=EASINGS.get("snap", ease_out))
    dur, _ = R.enter_params(it, 0.45, 0.0)
    sc_in = lerp(1.18, 1.0, ef(clamp01((t - t0) / dur)))

    fx, fy = it.get("pos", [0.35, 0.5])
    cx, cy, zoom = _board_to_screen(R, ctx, it, float(fx), float(fy))
    cx, cy = R.par_xy(it, cx, cy, t0, t)
    sc = sc_in * zoom
    blit(ctx.canvas, spr, cx - spr.w * sc / 2, cy - spr.h * sc / 2, a, sc)


# ---------------------------------------------------------------------------
# 5. RED STRING
# ---------------------------------------------------------------------------
@register_element(
    "redString",
    z_index=62,
    sfx="whoosh",
    doc="Benang merah penghubung bukti antar titik koordinat dengan lengkungan gravitasi & bayangan.",
    schema={"from": "[fx, fy]", "to": "[fx, fy]", "dur": "0.7", "sag": "24", "space": "board|screen"},
)
def draw_red_string(R, ctx, it):
    t = ctx.t
    t0, until = get_t(it), get_until(it, ctx.send)
    a = env(t, t0, until, 0.15, 0.30)
    if a <= 0.01:
        return
    p0, p1 = it.get("from"), it.get("to")
    if not p0 or not p1:
        return

    k = R.k
    dur = max(0.05, float(it.get("dur", 0.7)))
    prog = EASINGS.get("easeoutcubic", ease_out)(clamp01((t - t0) / dur))
    if prog <= 0.005:
        return

    x0, y0, zoom = _board_to_screen(R, ctx, it, float(p0[0]), float(p0[1]))
    x1, y1, _ = _board_to_screen(R, ctx, it, float(p1[0]), float(p1[1]))
    sag = float(it.get("sag", 24.0)) * k * zoom
    lw = max(1, int(round(float(it.get("width", 4.5)) * k * zoom)))
    rgb = col(it.get("color"), (200, 35, 35))
    show_pins = bool(it.get("pins", True))

    steps = 36
    max_i = max(2, int(round(steps * prog)))
    pts, sh_pts = [], []
    sh_off = 10.0 * k * zoom
    for i in range(max_i + 1):
        u = i / steps
        px, py = lerp(x0, x1, u), lerp(y0, y1, u) + math.sin(math.pi * u) * sag
        pts.append((px, py))
        sh_pts.append((px + sh_off * 0.4, py + sh_off))

    layer = Image.new("RGBA", (R.W, R.H), (0, 0, 0, 0))
    dr = ImageDraw.Draw(layer, "RGBA")
    dr.line(sh_pts, fill=(0, 0, 0, int(95 * a)), width=max(1, lw + int(round(2 * k))))
    dr.line(pts, fill=rgb + (int(245 * a),), width=lw)
    dr.line(pts, fill=(255, 140, 140, int(90 * a)), width=max(1, lw // 3))

    if show_pins:
        pr = max(3, int(round(8 * k * zoom)))
        for px, py in ([pts[0]] + ([pts[-1]] if prog >= 0.98 else [])):
            dr.ellipse([px - pr + 2 * k, py - pr + 4 * k, px + pr + 2 * k, py + pr + 4 * k], fill=(0, 0, 0, int(120 * a)))
            dr.ellipse([px - pr, py - pr, px + pr, py + pr], fill=rgb + (int(255 * a),), outline=(255, 255, 255, int(150 * a)), width=max(1, int(round(k))))

    comp = Image.alpha_composite(ctx.canvas.convert("RGBA"), layer)
    ctx.canvas.paste(comp.convert("RGB"), (0, 0))


# ---------------------------------------------------------------------------
# 6. DATE STAMP BOX
# ---------------------------------------------------------------------------
@register_element(
    "dateStampBox",
    z_index=78,
    sfx="tick",
    doc="Kotak tanggal/tahun editorial bergaya dokumen rahasia.",
    schema={"day": "20", "month": "OCT", "year": "1985", "label": "ARCHIVED DATE", "pos": "[fx, fy]"},
)
def draw_date_stamp_box(R, ctx, it):
    t = ctx.t
    t0, until = get_t(it), get_until(it, ctx.send)
    a = env(t, t0, until, 0.25, 0.25)
    if a <= 0.01:
        return

    k = R.k
    day, month, year = str(it.get("day", "")).strip(), str(it.get("month", "")).strip().upper(), str(it.get("year", "1985")).strip()
    label = str(it.get("label", "")).strip().upper()
    box_rgb = col(it.get("accent"), (42, 46, 52))
    u = EASINGS.get("easeoutcubic", ease_out)(clamp01((t - t0) / 0.45))

    def build():
        f_big, f_sm, f_lbl = get_font("mono", max(14, int(round(46 * k)))), get_font("mono", max(10, int(round(22 * k)))), get_font("mono", max(9, int(round(13 * k))))
        parts = [(x, f) for x, f in ((day, f_sm), (month, f_sm), (year, f_big)) if x]
        gap, pad_x, pad_y = int(round(10 * k)), int(round(18 * k)), int(round(12 * k))
        lbl_h = int(round(24 * k)) if label else 0
        tmp = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
        boxes, total_w, max_h = [], 0, 0
        for txt, fnt in parts:
            bw, bh = int(round(tmp.textlength(txt, font=fnt))) + pad_x * 2, fnt.size + pad_y * 2
            boxes.append((txt, fnt, bw, bh))
            total_w += bw + gap
            max_h = max(max_h, bh)
        total_w = max(80, total_w - gap)
        im = Image.new("RGBA", (total_w + 8, max_h + lbl_h + 8), (0, 0, 0, 0))
        dr = ImageDraw.Draw(im, "RGBA")
        if label:
            lw_txt = int(round(tmp.textlength(label, font=f_lbl))) + int(round(14 * k))
            dr.rectangle([0, 0, lw_txt, int(round(20 * k))], fill=(180, 148, 92, 230))
            dr.text((int(round(7 * k)), int(round(3 * k))), label, font=f_lbl, fill=(20, 20, 20, 255))
        cx_b = 0
        for txt, fnt, bw, bh in boxes:
            by = lbl_h + (max_h - bh)
            dr.rectangle([cx_b + 3, by + 4, cx_b + bw + 3, by + bh + 4], fill=(0, 0, 0, 120))
            dr.rectangle([cx_b, by, cx_b + bw, by + bh], fill=box_rgb + (245,), outline=(220, 210, 190, 110), width=max(1, int(round(k))))
            dr.text((cx_b + pad_x, by + pad_y - int(round(2 * k))), txt, font=fnt, fill=(242, 238, 228, 255))
            cx_b += bw + gap
        return Sprite(im, 0)

    spr = R._cache_spr(("dateStamp", day, month, year, label, box_rgb, R.W), build, 24)
    fx, fy = it.get("pos", [0.72, 0.72])
    cx, cy, zoom = _board_to_screen(R, ctx, it, float(fx), float(fy))
    cx, cy = R.par_xy(it, cx, cy, t0, t)
    blit(ctx.canvas, spr, cx - spr.w * zoom / 2, cy - spr.h * zoom / 2 + (1.0 - u) * 24.0 * k, a * u, zoom)


# ---------------------------------------------------------------------------
# 7. EDITORIAL REVEAL
# ---------------------------------------------------------------------------
@register_element(
    "editorialReveal",
    z_index=79,
    doc="Judul editorial Serif & subteks monospace dengan animasi mask-wipe tersibak.",
    schema={"kicker": "tag", "title": "judul", "body": "isi", "pos": "[fx, fy]", "w": "520", "space": "board|screen"},
)
def draw_editorial_reveal(R, ctx, it):
    t = ctx.t
    t0, until = get_t(it), get_until(it, ctx.send)
    a = env(t, t0, until, 0.20, 0.30)
    if a <= 0.01:
        return

    k = R.k
    w = max(120, int(round(float(it.get("w", 520)) * k)))
    kicker = str(it.get("kicker", "")).strip().upper()
    title, body = str(it.get("title", "")).strip(), str(it.get("body", "")).strip()
    txt_rgb = col(it.get("color"), (239, 232, 216))

    def build():
        spr_t = R.marked_sprite(title, "serif_bold", max(14, int(round(44 * k))), w, txt_rgb, (244, 185, 66), "left", 2, 1.12) if title else None
        spr_b = R.marked_sprite(body, "mono", max(10, int(round(18 * k))), w, (195, 190, 180), (244, 185, 66), "left", 1, 1.35) if body else None
        kh = int(round(32 * k)) if kicker else 0
        th = int(round(spr_t.th + 12 * k)) if spr_t else 0
        bh = int(round(spr_b.th)) if spr_b else 0
        im = Image.new("RGBA", (w + 16, max(40, kh + th + bh + int(round(12 * k)))), (0, 0, 0, 0))
        dr = ImageDraw.Draw(im, "RGBA")
        cy_l = 0
        if kicker:
            fk = get_font("mono", max(9, int(round(14 * k))))
            dr.rectangle([0, 0, int(round(dr.textlength(kicker, font=fk))) + int(round(16 * k)), int(round(24 * k))], fill=(196, 164, 108, 235))
            dr.text((int(round(8 * k)), int(round(4 * k))), kicker, font=fk, fill=(18, 18, 18, 255))
            cy_l += kh
        if spr_t:
            tl = spr_t.rgb.convert("RGBA"); tl.putalpha(spr_t.a)
            im.alpha_composite(tl, (int(round(-spr_t.m)), int(round(cy_l - spr_t.m))))
            cy_l += th
        if spr_b:
            bl = spr_b.rgb.convert("RGBA"); bl.putalpha(spr_b.a)
            im.alpha_composite(bl, (int(round(-spr_b.m)), int(round(cy_l - spr_b.m))))
        return Sprite(im, 0)

    spr = R._cache_spr(("edReveal", kicker, title, body, w, txt_rgb, R.W), build, 24)
    u = EASINGS.get("easeoutcubic", ease_out)(clamp01((t - t0) / 0.65))
    revealed = spr.rgb.convert("RGBA"); revealed.putalpha(spr.a)
    revealed = revealed.crop((0, 0, max(2, int(round(spr.w * u))), spr.h))

    fx, fy = it.get("pos", [0.70, 0.42])
    cx, cy, zoom = _board_to_screen(R, ctx, it, float(fx), float(fy))
    cx, cy = R.par_xy(it, cx, cy, t0, t)
    blit(ctx.canvas, Sprite(revealed, 0), cx - spr.w * zoom / 2, cy - spr.h * zoom / 2, a, zoom)


# ---------------------------------------------------------------------------
# 8. DESK SPOTLIGHT
# ---------------------------------------------------------------------------
@register_element(
    "deskSpotlight",
    z_index=88,
    doc="Efek sorotan lampu meja hangat di titik fokus dan bayangan gelap di sudut papan.",
    schema={"pos": "[fx, fy]", "radius": "0.48", "ambient": "0.24", "space": "screen|board"},
)
def draw_desk_spotlight(R, ctx, it):
    t = ctx.t
    t0, until = get_t(it), get_until(it, ctx.send)
    a = env(t, t0, until, 0.35, 0.35)
    if a <= 0.01:
        return

    fx, fy = it.get("pos", [0.5, 0.42])
    cx, cy, zoom = _board_to_screen(R, ctx, it, float(fx), float(fy))
    cx_n, cy_n = cx / max(1, R.W), cy / max(1, R.H)
    rad = max(0.1, float(it.get("radius", 0.48))) * (zoom if str(it.get("space", "screen")).lower() == "board" else 1.0)
    ambient = clamp01(float(it.get("ambient", 0.24)))
    warmth = it.get("warmth", [1.18, 1.02, 0.80])

    dw, dh = max(64, R.W // 4), max(36, R.H // 4)
    yy, xx = np.mgrid[0:dh, 0:dw].astype(np.float32)
    aspect = R.W / max(1.0, float(R.H))
    dist = np.hypot((xx / dw - cx_n) * aspect, yy / dh - cy_n)
    spot = np.exp(-0.5 * (dist / rad) ** 2)

    light_small = np.empty((dh, dw, 3), dtype=np.float32)
    for c_idx in range(3):
        hi = float(warmth[c_idx])
        lo = ambient * (0.85 if c_idx == 0 else (0.92 if c_idx == 1 else 1.08))
        light_small[..., c_idx] = lerp(1.0, lo + (hi - lo) * spot, a)

    lm_img = Image.fromarray(np.clip(light_small * 128.0, 0, 255).astype(np.uint8), "RGB").resize((R.W, R.H), _BILINEAR)
    lm = np.asarray(lm_img, dtype=np.float32) / 128.0
    lit = np.clip(np.asarray(ctx.canvas, dtype=np.float32) * lm, 0, 255).astype(np.uint8)
    ctx.canvas.paste(Image.fromarray(lit, "RGB"), (0, 0))


# ---------------------------------------------------------------------------
# 9. BOARD POST-FX (Motion Blur Whip-Pan + Depth-of-Field)
# ---------------------------------------------------------------------------
@register_element(
    "boardPostFX",
    z_index=92,
    doc="Motion blur otomatis saat kamera whip-pan + Depth-of-Field (blur pinggiran).",
    schema={
        "motion_blur": "kekuatan motion blur 0..1.5 (default 0.75)",
        "dof_blur": "radius blur DoF di pinggiran layar px (default 4.0, 0 = nonaktif)",
        "dof_radius": "radius area fokus tajam 0..1 (default 0.36)",
        "focus_pos": "[fx, fy] titik fokus tajam (default [0.5, 0.5])",
    },
)
def draw_board_postfx(R, ctx, it):
    t = ctx.t
    t0, until = get_t(it), get_until(it, ctx.send)
    if t < t0 or t >= until:
        return

    img = ctx.canvas
    # 1. Directional Motion Blur saat kamera whip-pan
    mb = float(it.get("motion_blur", 0.75))
    dvx, dvy = ctx.scene.get("_board_vel", (0.0, 0.0))
    speed = math.hypot(dvx, dvy)
    if mb > 0.01 and speed > 3.0:
        dx = max(-45.0, min(45.0, dvx * mb * 0.55))
        dy = max(-45.0, min(45.0, dvy * mb * 0.55))
        acc = np.asarray(img, dtype=np.float32)
        taps = (-0.5, -0.25, 0.25, 0.5)
        for s in taps:
            shifted = img.transform(img.size, _AFFINE, (1.0, 0.0, dx * s, 0.0, 1.0, dy * s), resample=_BILINEAR)
            acc += np.asarray(shifted, dtype=np.float32)
        img = Image.fromarray(np.clip(acc / (1.0 + len(taps)), 0, 255).astype(np.uint8), "RGB")

    # 2. Depth-of-Field (DoF)
    dof_b = float(it.get("dof_blur", 4.0)) * R.k
    if dof_b > 0.4:
        fpos = it.get("focus_pos", [0.5, 0.5])
        frad = max(0.05, float(it.get("dof_radius", 0.36)))
        dw, dh = max(64, R.W // 4), max(36, R.H // 4)
        blurred = img.resize((dw, dh), _BILINEAR).filter(ImageFilter.GaussianBlur(max(0.8, dof_b * 0.25))).resize((R.W, R.H), _BILINEAR)
        yy, xx = np.mgrid[0:dh, 0:dw].astype(np.float32)
        aspect = R.W / max(1.0, float(R.H))
        dist = np.hypot((xx / dw - float(fpos[0])) * aspect, yy / dh - float(fpos[1]))
        alpha_s = np.clip((dist - frad) / max(0.1, frad * 1.1), 0.0, 1.0)
        alpha_full = np.asarray(Image.fromarray((alpha_s * 255).astype(np.uint8), "L").resize((R.W, R.H), _BILINEAR), dtype=np.float32)[..., None] / 255.0
        comp = np.asarray(img, dtype=np.float32) * (1.0 - alpha_full) + np.asarray(blurred, dtype=np.float32) * alpha_full
        img = Image.fromarray(np.clip(comp, 0, 255).astype(np.uint8), "RGB")

    ctx.canvas.paste(img, (0, 0))


# ---------------------------------------------------------------------------
# 10. CORKBOARD 3D PULL-BACK (Perspektif 3D Nyata + Meja + Lampu ala Video 1)
# ---------------------------------------------------------------------------
_PERSPECTIVE = getattr(Image, "Transform", Image).PERSPECTIVE


def _solve_perspective_coeffs(src_pts, dst_pts):
    """Hitung 8 koefisien Pillow PERSPECTIVE dari dst (x,y) -> src (u,v)."""
    matrix = []
    rhs = []
    for (u, v), (x, y) in zip(src_pts, dst_pts):
        matrix.append([x, y, 1.0, 0.0, 0.0, 0.0, -u * x, -u * y])
        matrix.append([0.0, 0.0, 0.0, x, y, 1.0, -v * x, -v * y])
        rhs.extend([u, v])
    A = np.array(matrix, dtype=np.float64)
    B = np.array(rhs, dtype=np.float64)
    return np.linalg.solve(A, B).tolist()


def _project_board_corners(W, H, yaw_deg, pitch_deg, roll_deg, dolly, fov=1.35):
    aspect = W / max(1.0, float(H))
    pts3d = np.array([
        [-aspect, -1.0, 0.0],
        [ aspect, -1.0, 0.0],
        [ aspect,  1.0, 0.0],
        [-aspect,  1.0, 0.0],
    ], dtype=np.float64)

    ry, rx, rz = math.radians(yaw_deg), math.radians(pitch_deg), math.radians(roll_deg)
    My = np.array([[math.cos(ry), 0, math.sin(ry)], [0, 1, 0], [-math.sin(ry), 0, math.cos(ry)]])
    Mx = np.array([[1, 0, 0], [0, math.cos(rx), -math.sin(rx)], [0, math.sin(rx), math.cos(rx)]])
    Mz = np.array([[math.cos(rz), -math.sin(rz), 0], [math.sin(rz), math.cos(rz), 0], [0, 0, 1]])
    R_mat = Mz @ Mx @ My

    rot = pts3d @ R_mat.T
    rot[:, 2] += max(0.6, dolly * fov)
    rot[:, 1] -= (dolly - 1.0) * 0.14  # Papan sedikit naik saat kamera mundur ke meja

    focal_px = (H * 0.5) * fov
    dst = []
    for X, Y, Z in rot:
        z_safe = max(0.2, Z)
        dst.append((W * 0.5 + (X / z_safe) * focal_px, H * 0.5 + (Y / z_safe) * focal_px))
    return dst


@register_element(
    "corkboard3D",
    z_index=94,
    doc="Efek kamera 3D pull-back dari papan bukti ke seluruh meja kerja, lampu meja, & siluet ruangan.",
    schema={
        "dolly_from": "jarak kamera awal (1.0 = layar penuh)",
        "dolly_to": "jarak kamera akhir (mis. 1.75 = pull-back ke meja)",
        "yaw_to": "sudut putar horizontal derajat (mis. -12)",
        "pitch_to": "sudut dongak vertikal derajat (mis. 6)",
        "lamp": "true/false tampilkan siluet lampu meja & cahaya kerucut (default true)",
    },
)
def draw_corkboard_3d(R, ctx, it):
    t = ctx.t
    t0, until = get_t(it), get_until(it, ctx.send)
    if t < t0 or t >= until:
        return

    dur = max(0.1, float(it.get("dur", until - t0)))
    ek = str(it.get("easing", "easeinoutcubic")).lower().replace("_", "").replace("-", "")
    u = EASINGS.get(ek, ease_out)(clamp01((t - t0) / dur))
    if u <= 0.002 and float(it.get("dolly_from", 1.0)) == 1.0:
        return

    dolly = lerp(float(it.get("dolly_from", 1.0)), float(it.get("dolly_to", 1.78)), u)
    yaw = lerp(float(it.get("yaw_from", 0.0)), float(it.get("yaw_to", -10.0)), u)
    pitch = lerp(float(it.get("pitch_from", 0.0)), float(it.get("pitch_to", 5.5)), u)
    roll = lerp(float(it.get("roll_from", 0.0)), float(it.get("roll_to", -1.2)), u)

    W, H, k = R.W, R.H, R.k
    board_src = ctx.canvas.copy()
    src_pts = [(0.0, 0.0), (float(W), 0.0), (float(W), float(H)), (0.0, float(H))]
    dst_pts = _project_board_corners(W, H, yaw, pitch, roll, dolly)
    coeffs = _solve_perspective_coeffs(src_pts, dst_pts)

    warped_board = board_src.transform((W, H), _PERSPECTIVE, coeffs, resample=_BICUBIC)
    board_mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(board_mask).polygon(dst_pts, fill=255)

    # 1. Latar dinding ruangan gelap + permukaan meja kayu di bawah
    room = Image.new("RGBA", (W, H), (14, 12, 11, 255))
    rdr = ImageDraw.Draw(room, "RGBA")
    desk_y = int(round(max(dst_pts[2][1], dst_pts[3][1]) - 12 * k))
    desk_y = max(int(H * 0.55), min(int(H * 0.88), desk_y))
    rdr.rectangle([0, desk_y, W, H], fill=(28, 20, 15, 255))
    rdr.line([(0, desk_y), (W, desk_y)], fill=(64, 48, 34, 180), width=max(2, int(round(3 * k))))

    # Bayangan papan di dinding & bingkai kayu 3D
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sh_pts = [(x + 14 * k, y + 18 * k) for x, y in dst_pts]
    ImageDraw.Draw(sh).polygon(sh_pts, fill=(0, 0, 0, 175))
    room.alpha_composite(sh.filter(ImageFilter.GaussianBlur(max(2, int(round(18 * k))))))

    board_rgba = warped_board.convert("RGBA")
    board_rgba.putalpha(board_mask)
    room.alpha_composite(board_rgba)
    rdr = ImageDraw.Draw(room, "RGBA")
    rdr.polygon(dst_pts, outline=(62, 42, 28, 255), width=max(4, int(round(10 * k))))

    # 2. Properti meja & siluet lampu meja (ala Video 1)
    if bool(it.get("lamp", True)) and u > 0.08:
        la = clamp01((u - 0.08) / 0.35)
        # Kerucut cahaya hangat dari lampu meja di sisi kiri atas
        lx, ly = int(round(W * 0.24)), int(round(H * 0.20))
        cone = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        cdr = ImageDraw.Draw(cone, "RGBA")
        cdr.polygon([(lx, ly), (int(W * 0.68), desk_y + int(40 * k)), (int(W * 0.04), desk_y + int(40 * k))],
                    fill=(255, 210, 130, int(36 * la)))
        room.alpha_composite(cone.filter(ImageFilter.GaussianBlur(max(4, int(round(28 * k))))))

        # Siluet lampu meja (tiang + kap lampu)
        rdr = ImageDraw.Draw(room, "RGBA")
        base_x, base_y = int(round(W * 0.14)), desk_y + int(round(36 * k))
        rdr.ellipse([base_x - 42 * k, base_y - 12 * k, base_x + 42 * k, base_y + 12 * k], fill=(12, 12, 14, int(245 * la)))
        rdr.line([(base_x, base_y), (int(W * 0.12), int(H * 0.42)), (lx, ly)], fill=(16, 16, 18, int(245 * la)), width=max(3, int(round(9 * k))))
        rdr.polygon([(lx - 45 * k, ly - 22 * k), (lx + 52 * k, ly + 8 * k), (lx + 32 * k, ly + 42 * k), (lx - 58 * k, ly + 12 * k)],
                    fill=(18, 18, 20, int(250 * la)))

        # Tumpukan berkas/buku di meja kanan bawah (foreground silhouette)
        bx0 = int(round(W * 0.72))
        rdr.rectangle([bx0, desk_y - 26 * k, bx0 + 180 * k, desk_y + 28 * k], fill=(18, 16, 15, int(240 * la)))
        rdr.rectangle([bx0 + 18 * k, desk_y - 44 * k, bx0 + 165 * k, desk_y - 26 * k], fill=(26, 22, 19, int(240 * la)))

    ctx.canvas.paste(room.convert("RGB"), (0, 0))
