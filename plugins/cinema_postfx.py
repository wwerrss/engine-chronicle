"""
cinema_postfx.py — Tahap 3: Cinema-Grade Post-FX Plugin
=========================================================
Elemen yang didaftarkan:
  - mapPin3D        : World-anchored 3D map pins dengan label & pulse
  - elbowCallout    : Elbow/leader callout annotation (animasi draw-on)
  - motionBlur      : Directional motion blur (linear / radial / zoom)
  - lensFlare       : Anamorphic / classic / subtle lens flare
  - scanlineOverlay : TV scanline / VHS / CRT / aged film overlay
  - filmicGrade     : ACES Tonemap + Optical Bloom + Film Grain + Vignette + LUT
"""

from __future__ import annotations
import logging

import math
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from render import register_element, get_font
logger = logging.getLogger(__name__)


# ─── UTILITAS INTERNAL ────────────────────────────────────────────────────────

def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def _progress(t: float, start: float, end: float) -> float:
    if end <= start:
        return 1.0
    return _clamp((t - start) / (end - start))


def _ease_out_back(t: float, overshoot: float = 1.5) -> float:
    t = _clamp(t)
    c3 = overshoot + 1.0
    return 1.0 + c3 * (t - 1.0) ** 3 + overshoot * (t - 1.0) ** 2


def _ease_in_out_cubic(t: float) -> float:
    t = _clamp(t)
    return 4 * t * t * t if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2


def _apply_alpha_composite(canvas: Image.Image, overlay: Image.Image, alpha: float = 1.0):
    if overlay.mode != "RGBA":
        overlay = overlay.convert("RGBA")
    if abs(alpha - 1.0) > 0.001:
        r, g, b, a = overlay.split()
        a = a.point(lambda p: int(p * alpha))
        overlay = Image.merge("RGBA", (r, g, b, a))
    canvas.paste(overlay, (0, 0), overlay)


def _parse_color(color: str, default=(255, 68, 68)):
    try:
        c = color.lstrip("#")
        return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
    except Exception as _exc:
        logger.warning("[_parse_color] gagal menjalankan lstrip(): %s", _exc)
        return default


def _resolve_xy(ctx, it: dict, w: int, h: int) -> tuple[int, int]:
    """Konversi lonlat / lat+lon (pakai ctx.cam.ll2px jika ada) atau px_x/px_y ke piksel."""
    if "lonlat" in it and isinstance(it["lonlat"], (list, tuple)) and len(it["lonlat"]) >= 2:
        lon, lat = float(it["lonlat"][0]), float(it["lonlat"][1])
        has_geo = True
    elif "lat" in it and "lon" in it:
        lat, lon = float(it["lat"]), float(it["lon"])
        has_geo = True
    else:
        has_geo = False

    if has_geo:
        if getattr(ctx, "cam", None) is not None and "map_lat" not in it:
            px, py = ctx.cam.ll2px(lon, lat)
            return int(px), int(py)
        map_lat = float(it.get("map_lat", 0.0))
        map_lon = float(it.get("map_lon", 20.0))
        zoom = float(it.get("map_zoom", 3.0))
        px_per_deg = w * zoom / 360.0
        dx = (lon - map_lon) * px_per_deg

        def merc_y(lat_d):
            lat_r = math.radians(max(-85.0, min(85.0, lat_d)))
            return math.log(math.tan(math.pi / 4 + lat_r / 2))

        dy = -(merc_y(lat) - merc_y(map_lat)) * px_per_deg * (180.0 / math.pi) * 0.85
        return int(w / 2 + dx), int(h / 2 + dy)

    return int(float(it.get("px_x", 0.5)) * w), int(float(it.get("px_y", 0.5)) * h)


def _time_window(ctx, it: dict, default_dur: float = 5.0) -> tuple[float, float, float]:
    t = float(ctx.t)
    t_start = float(it.get("t_start", it.get("t", it.get("start", ctx.scene.get("start", t)))))
    t_end = float(it.get("t_end", it.get("until", it.get("end", getattr(ctx, "send", t_start + default_dur)))))
    return t, t_start, t_end


# ═══════════════════════════════════════════════════════════════════════════════
# ELEMEN: mapPin3D
# ═══════════════════════════════════════════════════════════════════════════════

@register_element(
    "mapPin3D", z_index=45, sfx="pop",
    doc="World-anchored 3D map pin dengan drop shadow, pulse ring, dan label.",
    schema={"lat": "lintang", "lon": "bujur", "lonlat": "[lon, lat]", "label": "teks label",
            "color": "#hex", "icon": "pin | dot | star", "size": "1.0", "pulse": "bool",
            "label_side": "right | left | top | bottom"}
)
def map_pin_3d(R, ctx, it: dict):
    t, t_start, t_end = _time_window(ctx, it)
    if t < t_start or t > t_end:
        return

    canvas = ctx.canvas
    w, h = canvas.size
    anim_in = float(it.get("anim_in", 0.4))
    anim_out = float(it.get("anim_out", 0.3))

    p_in = _ease_out_back(_progress(t, t_start, t_start + anim_in))
    p_out = _ease_in_out_cubic(_progress(t, t_end - anim_out, t_end))
    alpha = _clamp(p_in * (1.0 - p_out))
    if alpha < 0.01:
        return

    px, py = _resolve_xy(ctx, it, w, h)
    if px < -100 or px > w + 100 or py < -100 or py > h + 100:
        return

    label = it.get("label", "")
    color = it.get("color", "#FF4444")
    icon = it.get("icon", "pin")
    size_f = float(it.get("size", 1.0))
    do_pulse = bool(it.get("pulse", False))
    lbl_side = it.get("label_side", "right")
    show_lbl = bool(it.get("show_label", True))

    r_col, g_col, b_col = _parse_color(color)
    base_sz = int(22 * size_f * (w / 1920))
    pin_sz = max(4, int(base_sz * alpha))
    pin_col = (r_col, g_col, b_col, int(240 * alpha))

    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ldraw = ImageDraw.Draw(layer)

    if icon == "pin":
        _draw_pin(ldraw, px, py, pin_sz, pin_col, alpha)
    elif icon == "star":
        _draw_star(ldraw, px, py, pin_sz, pin_col)
    else:
        _draw_dot(ldraw, px, py, pin_sz, pin_col, alpha)

    if do_pulse and alpha > 0.1:
        pulse_t = ((t - t_start) % 1.5) / 1.5
        pulse_r = int(pin_sz * (1 + pulse_t * 2.5))
        pulse_a = int(180 * (1 - pulse_t) * alpha)
        if pulse_r > 0 and pulse_a > 0:
            ldraw.ellipse(
                [px - pulse_r, py - pulse_r, px + pulse_r, py + pulse_r],
                outline=(r_col, g_col, b_col, pulse_a), width=2
            )

    if show_lbl and label:
        _draw_pin_label(ldraw, px, py, label, lbl_side, pin_sz, alpha, w)

    _apply_alpha_composite(canvas, layer)


def _draw_pin(draw, cx, cy, sz, color, alpha):
    r = sz
    draw.ellipse([cx - r + 3, cy - r + 3, cx + r + 3, cy + r + 3], fill=(0, 0, 0, int(70 * alpha)))
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=color)
    tail = int(sz * 1.4)
    draw.polygon([(cx - r // 2, cy + r // 2), (cx + r // 2, cy + r // 2), (cx, cy + tail)], fill=color)
    hr = max(2, r // 3)
    draw.ellipse([cx - hr - r // 3, cy - hr - r // 3, cx + hr // 2 - r // 3, cy + hr // 2 - r // 3],
                 fill=(255, 255, 255, int(160 * alpha)))
    dr = max(2, r // 4)
    draw.ellipse([cx - dr, cy - dr, cx + dr, cy + dr], fill=(255, 255, 255, int(200 * alpha)))


def _draw_dot(draw, cx, cy, sz, color, alpha):
    r2 = sz
    draw.ellipse([cx - r2, cy - r2, cx + r2, cy + r2],
                 fill=(color[0], color[1], color[2], int(70 * alpha)))
    r1 = max(3, sz // 2)
    draw.ellipse([cx - r1, cy - r1, cx + r1, cy + r1], fill=color)
    dr = max(1, sz // 5)
    draw.ellipse([cx - dr, cy - dr, cx + dr, cy + dr], fill=(255, 255, 255, int(200 * alpha)))


def _draw_star(draw, cx, cy, sz, color):
    pts = []
    for i in range(10):
        angle = math.pi / 2 + i * math.pi / 5
        r = sz if i % 2 == 0 else sz // 2
        pts.append((cx + r * math.cos(angle), cy - r * math.sin(angle)))
    draw.polygon(pts, fill=color)


def _draw_pin_label(draw, px, py, label, side, pin_sz, alpha, w):
    font_sz = max(14, int(16 * w / 1920))
    font = get_font("sans_bold", font_sz)
    bbox = draw.textbbox((0, 0), label, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    pad = max(4, int(6 * w / 1920))

    if side == "right":
        tx, ty = px + pin_sz + pad + 4, py - th // 2
    elif side == "left":
        tx, ty = px - pin_sz - tw - pad * 2 - 4, py - th // 2
    elif side == "top":
        tx, ty = px - tw // 2, py - pin_sz - th - pad * 2 - 4
    else:
        tx, ty = px - tw // 2, py + pin_sz + pad

    bg_a = int(200 * alpha)
    draw.rounded_rectangle([tx - pad, ty - pad, tx + tw + pad, ty + th + pad],
                           radius=4, fill=(10, 10, 10, bg_a))
    draw.rounded_rectangle([tx - pad, ty - pad, tx + tw + pad, ty + th + pad],
                           radius=4, outline=(255, 255, 255, int(100 * alpha)), width=1)
    draw.text((tx, ty), label, font=font, fill=(255, 255, 255, int(240 * alpha)))


# ═══════════════════════════════════════════════════════════════════════════════
# ELEMEN: elbowCallout
# ═══════════════════════════════════════════════════════════════════════════════

@register_element(
    "elbowCallout", z_index=55, sfx="tick",
    doc="Elbow/leader callout — garis L + label dengan animasi draw-on.",
    schema={"lat": "lintang", "lon": "bujur", "label": "teks utama", "sublabel": "teks kecil",
            "color": "#hex", "elbow_dir": "left | right | up | down", "line_len": "80"}
)
def elbow_callout(R, ctx, it: dict):
    t, t_start, t_end = _time_window(ctx, it)
    if t < t_start or t > t_end:
        return

    canvas = ctx.canvas
    w, h = canvas.size
    anim_in = float(it.get("anim_in", 0.6))
    anim_out = float(it.get("anim_out", 0.3))

    p_in = _ease_in_out_cubic(_progress(t, t_start, t_start + anim_in))
    p_out = _ease_in_out_cubic(_progress(t, t_end - anim_out, t_end))
    alpha = _clamp(p_in * (1.0 - p_out))
    if alpha < 0.01:
        return

    ox, oy = _resolve_xy(ctx, it, w, h)
    label = it.get("label", "")
    sublabel = it.get("sublabel", "")
    color = it.get("color", "#FFFFFF")
    elbow_d = it.get("elbow_dir", "right")
    line_len = int(float(it.get("line_len", 80)) * w / 1920)

    rc, gc, bc = _parse_color(color, (255, 255, 255))
    line_col = (rc, gc, bc, int(230 * alpha))
    line_w = max(1, int(2 * w / 1920))

    vert = int(line_len * 0.6)
    horiz = line_len

    if elbow_d == "right":
        ex, ey = ox + vert, oy - vert
        fx, fy = ex + horiz, ey
    elif elbow_d == "left":
        ex, ey = ox - vert, oy - vert
        fx, fy = ex - horiz, ey
    elif elbow_d == "up":
        ex, ey = ox, oy - vert
        fx, fy = ex, ey - horiz
    else:
        ex, ey = ox, oy + vert
        fx, fy = ex, ey + horiz

    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ldraw = ImageDraw.Draw(layer)

    dr = max(3, int(4 * w / 1920))
    ldraw.ellipse([ox - dr, oy - dr, ox + dr, oy + dr], fill=line_col)
    _draw_animated_line(ldraw, [(ox, oy), (ex, ey), (fx, fy)], p_in, line_col, line_w)

    if p_in > 0.8 and (label or sublabel):
        label_a = ((p_in - 0.8) / 0.2) * (1.0 - p_out)
        font_sz = max(13, int(15 * w / 1920))
        sub_sz = max(10, int(12 * w / 1920))
        font = get_font("sans_bold", font_sz)
        sub_f = get_font("sans_bold", sub_sz)
        txt_col = (rc, gc, bc, int(240 * label_a))
        sub_col = (rc, gc, bc, int(170 * label_a))

        if elbow_d == "left":
            bbox = ldraw.textbbox((0, 0), label, font=font)
            tw = bbox[2] - bbox[0]
            tx = fx - tw - 8
        else:
            tx = fx + 8
        ty = fy - font_sz // 2
        ldraw.text((tx, ty), label, font=font, fill=txt_col)
        if sublabel:
            ldraw.text((tx, ty + font_sz + 3), sublabel, font=sub_f, fill=sub_col)

    _apply_alpha_composite(canvas, layer)


def _draw_animated_line(draw, points, progress, color, width):
    if len(points) < 2:
        return
    lengths = [math.hypot(points[i + 1][0] - points[i][0], points[i + 1][1] - points[i][1])
               for i in range(len(points) - 1)]
    total = sum(lengths) or 1.0
    target = total * progress
    drawn = 0.0
    prev = points[0]
    for nxt, seg_len in zip(points[1:], lengths):
        if drawn + seg_len <= target:
            draw.line([prev, nxt], fill=color, width=width)
            drawn += seg_len
            prev = nxt
        else:
            frac = (target - drawn) / max(seg_len, 1e-6)
            mid = (int(prev[0] + (nxt[0] - prev[0]) * frac),
                   int(prev[1] + (nxt[1] - prev[1]) * frac))
            draw.line([prev, mid], fill=color, width=width)
            break


# ═══════════════════════════════════════════════════════════════════════════════
# ELEMEN: motionBlur
# ═══════════════════════════════════════════════════════════════════════════════

@register_element(
    "motionBlur", z_index=92,
    doc="Directional motion blur (linear, radial, zoom).",
    schema={"mode": "linear | radial | zoom", "strength": "1..20", "angle_deg": "0", "cx": "0.5", "cy": "0.5"}
)
def motion_blur(R, ctx, it: dict):
    t, t_start, t_end = _time_window(ctx, it, default_dur=1.0)
    if t < t_start or t > t_end:
        return

    canvas = ctx.canvas
    w, h = canvas.size
    mode = it.get("mode", "zoom")
    strength = int(float(it.get("strength", 8)))
    angle = float(it.get("angle_deg", 0.0))
    cx = float(it.get("cx", 0.5))
    cy = float(it.get("cy", 0.5))
    base_a = float(it.get("alpha", 1.0))
    fade_in = float(it.get("fade_in", 0.3))
    fade_out = float(it.get("fade_out", 0.3))

    p_in = _ease_in_out_cubic(_progress(t, t_start, t_start + fade_in))
    p_out = _ease_in_out_cubic(_progress(t, t_end - fade_out, t_end))
    alpha = base_a * p_in * (1.0 - p_out)
    if alpha < 0.01 or strength < 1:
        return

    arr = np.array(canvas).astype(np.float32)
    if mode == "linear":
        blurred = _linear_mb(arr, strength, angle)
    elif mode == "radial":
        blurred = _radial_mb(arr, strength, int(cx * w), int(cy * h))
    else:
        blurred = _zoom_mb(arr, strength, int(cx * w), int(cy * h))

    result = (arr * (1 - alpha) + blurred * alpha).clip(0, 255).astype(np.uint8)
    canvas.paste(Image.fromarray(result))


def _linear_mb(arr, strength, angle_deg):
    rad = math.radians(angle_deg)
    dx, dy = math.cos(rad), -math.sin(rad)
    out = np.zeros_like(arr, dtype=np.float32)
    for i in range(strength):
        s = (i - strength // 2) / max(strength, 1)
        sx = int(dx * s * strength * 1.5)
        sy = int(dy * s * strength * 1.5)
        out += np.roll(np.roll(arr, sx, axis=1), sy, axis=0) / strength
    return out


def _zoom_mb(arr, strength, cx, cy):
    h, w = arr.shape[:2]
    out = np.zeros_like(arr, dtype=np.float32)
    y_idx, x_idx = np.mgrid[0:h, 0:w].astype(np.float32)
    for i in range(strength):
        scale = 1.0 + (i / max(strength, 1)) * 0.025 * strength
        nx = np.clip((x_idx - cx) / scale + cx, 0, w - 1).astype(np.int32)
        ny = np.clip((y_idx - cy) / scale + cy, 0, h - 1).astype(np.int32)
        out += arr[ny, nx] / strength
    return out


def _radial_mb(arr, strength, cx, cy):
    h, w = arr.shape[:2]
    out = np.zeros_like(arr, dtype=np.float32)
    max_a = math.radians(strength * 0.3)
    y_idx, x_idx = np.mgrid[0:h, 0:w].astype(np.float32)
    rx, ry = x_idx - cx, y_idx - cy
    for i in range(strength):
        angle = (i / max(strength, 1) - 0.5) * max_a
        ca, sa = math.cos(angle), math.sin(angle)
        nx = np.clip(rx * ca - ry * sa + cx, 0, w - 1).astype(np.int32)
        ny = np.clip(rx * sa + ry * ca + cy, 0, h - 1).astype(np.int32)
        out += arr[ny, nx] / strength
    return out


# ═══════════════════════════════════════════════════════════════════════════════
# ELEMEN: lensFlare
# ═══════════════════════════════════════════════════════════════════════════════

@register_element(
    "lensFlare", z_index=94,
    doc="Anamorphic / classic / subtle lens flare.",
    schema={"px_x": "0.5", "px_y": "0.5", "color": "#FFFFFF", "intensity": "0.6",
            "style": "anamorphic | classic | subtle", "streak_len": "0.6"}
)
def lens_flare(R, ctx, it: dict):
    t, t_start, t_end = _time_window(ctx, it, default_dur=3.0)
    if t < t_start or t > t_end:
        return

    canvas = ctx.canvas
    w, h = canvas.size
    intensity = float(it.get("intensity", 0.6))
    style = it.get("style", "anamorphic")
    streak_l = float(it.get("streak_len", 0.6))
    color = it.get("color", "#FFFFFF")
    fade_in = float(it.get("fade_in", 0.5))
    fade_out = float(it.get("fade_out", 0.5))

    p_in = _ease_in_out_cubic(_progress(t, t_start, t_start + fade_in))
    p_out = _ease_in_out_cubic(_progress(t, t_end - fade_out, t_end))
    alpha = intensity * p_in * (1.0 - p_out)
    if alpha < 0.01:
        return

    fx, fy = _resolve_xy(ctx, it, w, h)
    rc, gc, bc = _parse_color(color, (255, 255, 255))
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ldraw = ImageDraw.Draw(layer)

    if style == "anamorphic":
        _draw_anamorphic(layer, ldraw, fx, fy, w, rc, gc, bc, alpha, streak_l)
    elif style == "classic":
        _draw_classic_flare(ldraw, fx, fy, rc, gc, bc, alpha)
    else:
        _draw_subtle_flare(ldraw, fx, fy, rc, gc, bc, alpha)

    _apply_alpha_composite(canvas, layer)


def _draw_anamorphic(layer, draw, fx, fy, w, r, g, b, alpha, streak_len):
    sk = int(w * streak_len)
    streak = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(streak)
    for i in range(5):
        bw = max(1, 3 // (i + 1))
        ba = int(alpha * 180 / (i + 1))
        sdraw.line([(fx - sk, fy - i), (fx + sk, fy - i)], fill=(r, g, b, ba), width=bw)
        if i > 0:
            sdraw.line([(fx - sk, fy + i), (fx + sk, fy + i)], fill=(r, g, b, ba), width=bw)
    streak = streak.filter(ImageFilter.GaussianBlur(2))
    layer.paste(streak, (0, 0), streak)

    glow_r = int(w * 0.04)
    for ri in range(glow_r, 0, -1):
        ga = int(alpha * 180 * (1 - ri / glow_r) ** 2)
        draw.ellipse([fx - ri, fy - ri // 3, fx + ri, fy + ri // 3], fill=(r, g, b, ga))

    for gp, (gr, gg, gb_c) in zip(
        [0.3, 0.5, 0.7, -0.4, -0.6],
        [(r, min(g + 40, 255), b), (min(r + 20, 255), g, min(b + 60, 255)),
         (r, g, b), (min(r + 10, 255), min(g + 20, 255), b), (r, g, min(b + 80, 255))]
    ):
        gx = int(fx + w * gp)
        gs = int(w * abs(gp) * 0.04)
        ga = int(alpha * 100 * (1 - abs(gp)))
        if gs > 2 and ga > 0:
            draw.ellipse([gx - gs, fy - gs, gx + gs, fy + gs], fill=(gr, gg, gb_c, ga))


def _draw_classic_flare(draw, fx, fy, r, g, b, alpha):
    for radius in range(80, 5, -8):
        ga = int(alpha * 150 * (1 - radius / 80) ** 2)
        draw.ellipse([fx - radius, fy - radius, fx + radius, fy + radius], fill=(r, g, b, ga))
    for angle in range(0, 360, 20):
        rad = math.radians(angle)
        ex = int(fx + 60 * math.cos(rad))
        ey = int(fy + 60 * math.sin(rad))
        draw.line([(fx, fy), (ex, ey)], fill=(r, g, b, int(alpha * 100)), width=1)


def _draw_subtle_flare(draw, fx, fy, r, g, b, alpha):
    for radius in range(40, 2, -5):
        ga = int(alpha * 120 * (1 - radius / 40) ** 2)
        draw.ellipse([fx - radius, fy - radius, fx + radius, fy + radius], fill=(r, g, b, ga))


# ═══════════════════════════════════════════════════════════════════════════════
# ELEMEN: scanlineOverlay
# ═══════════════════════════════════════════════════════════════════════════════

@register_element(
    "scanlineOverlay", z_index=96,
    doc="TV scanline / VHS / CRT / aged film texture overlay.",
    schema={"style": "scanline | vhs | crt | aged_film", "strength": "0.3"}
)
def scanline_overlay(R, ctx, it: dict):
    t, t_start, t_end = _time_window(ctx, it)
    if t < t_start or t > t_end:
        return

    canvas = ctx.canvas
    w, h = canvas.size
    style = it.get("style", "scanline")
    strength = float(it.get("strength", 0.3))
    fade_in = float(it.get("fade_in", 0.3))
    fade_out = float(it.get("fade_out", 0.3))

    p_in = _ease_in_out_cubic(_progress(t, t_start, t_start + fade_in))
    p_out = _ease_in_out_cubic(_progress(t, t_end - fade_out, t_end))
    alpha = strength * p_in * (1.0 - p_out)
    if alpha < 0.005:
        return

    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)
    a_val = int(255 * alpha)

    if style == "scanline":
        for y in range(0, h, 3):
            odraw.line([(0, y), (w, y)], fill=(0, 0, 0, int(a_val * 0.6)))
    elif style in ("vhs", "crt"):
        rng = np.random.default_rng(int(t * 10) % (2 ** 31))
        for _ in range(int(rng.integers(2, 8))):
            y = int(rng.uniform(0, h))
            hh = int(rng.integers(1, 4))
            ox = int(rng.uniform(-20, 20))
            aa = int(a_val * rng.uniform(0.3, 0.8))
            odraw.rectangle([ox, y, w + ox, y + hh], fill=(200, 200, 220, aa))
        if style == "crt":
            for y in range(0, h, 2):
                odraw.line([(0, y), (w, y)], fill=(0, 0, 0, int(a_val * 0.3)))
    elif style == "aged_film":
        rng = np.random.default_rng(int(t * 5) % (2 ** 31))
        for _ in range(int(rng.integers(0, 4))):
            x = int(rng.uniform(0, w))
            y1 = int(rng.uniform(0, h * 0.5))
            y2 = int(rng.uniform(h * 0.5, h))
            aa = int(rng.uniform(0.3, 0.8) * a_val)
            odraw.line([(x, y1), (x + int(rng.integers(-2, 3)), y2)],
                       fill=(255, 255, 200, aa), width=1)
        for _ in range(int(rng.integers(5, 20))):
            x, y = int(rng.uniform(0, w)), int(rng.uniform(0, h))
            r = int(rng.integers(1, 4))
            aa = int(rng.uniform(0.2, 0.6) * a_val)
            odraw.ellipse([x, y, x + r, y + r], fill=(220, 210, 180, aa))

    _apply_alpha_composite(canvas, overlay)


# ═══════════════════════════════════════════════════════════════════════════════
# ELEMEN: filmicGrade
# ═══════════════════════════════════════════════════════════════════════════════

@register_element(
    "filmicGrade", z_index=98,
    doc="Filmic color grading: ACES Tonemap + Optical Bloom + Film Grain + Vignette + LUT.",
    schema={"exposure": "0.0", "contrast": "1.0", "saturation": "1.0", "temperature": "0",
            "bloom": "0.15", "grain": "0.03", "vignette": "0.35",
            "lut": "none | warm_cinema | cold_noir | teal_orange | fade_matte"}
)
def filmic_grade(R, ctx, it: dict):
    t, t_start, t_end = _time_window(ctx, it, default_dur=10.0)
    if t < t_start or t > t_end:
        return

    canvas = ctx.canvas
    w, h = canvas.size
    exposure = float(it.get("exposure", 0.0))
    contrast = float(it.get("contrast", 1.0))
    sat = float(it.get("saturation", 1.0))
    temp = float(it.get("temperature", 0))
    tint = float(it.get("tint", 0.0))
    bloom_str = float(it.get("bloom", 0.15))
    bloom_rad = max(2, int(float(it.get("bloom_radius", 40)) * w / 1920))
    bloom_thr = float(it.get("bloom_thresh", 0.75))
    grain_str = float(it.get("grain", 0.03))
    grain_sz = max(1, int(it.get("grain_size", 2)))
    vig_str = float(it.get("vignette", 0.35))
    vig_shape = it.get("vignette_shape", "oval")
    lut_name = it.get("lut", "none")
    base_a = float(it.get("alpha", 1.0))
    fade_in = float(it.get("fade_in", 0.5))
    fade_out = float(it.get("fade_out", 0.5))

    p_in = _ease_in_out_cubic(_progress(t, t_start, t_start + fade_in))
    p_out = _ease_in_out_cubic(_progress(t, t_end - fade_out, t_end))
    alpha = base_a * p_in * (1.0 - p_out)
    if alpha < 0.01:
        return

    orig = np.array(canvas).astype(np.float32) / 255.0
    arr = orig.copy()

    if abs(exposure) > 0.001:
        arr *= (2.0 ** exposure)

    # ACES Filmic Tonemap
    a2, b2, c2, d2, e2 = 2.51, 0.03, 2.43, 0.59, 0.14
    arr = ((arr * (a2 * arr + b2)) / (arr * (c2 * arr + d2) + e2)).clip(0, 1)

    if abs(contrast - 1.0) > 0.001:
        arr = ((arr - 0.5) * contrast + 0.5).clip(0, 1)

    if abs(sat - 1.0) > 0.001:
        lum = (0.2126 * arr[..., 0] + 0.7152 * arr[..., 1] + 0.0722 * arr[..., 2])[..., np.newaxis]
        arr = (lum + sat * (arr - lum)).clip(0, 1)

    if abs(temp) > 0.001:
        t_norm = temp / 3000.0
        arr[..., 0] = (arr[..., 0] + t_norm * 0.08).clip(0, 1)
        arr[..., 2] = (arr[..., 2] - t_norm * 0.06).clip(0, 1)
    if abs(tint) > 0.001:
        arr[..., 1] = (arr[..., 1] + tint * 0.05).clip(0, 1)

    if lut_name == "warm_cinema":
        arr[..., 0] = (arr[..., 0] * 1.08 + 0.02).clip(0, 1)
        arr[..., 2] = (arr[..., 2] * 0.88).clip(0, 1)
    elif lut_name == "cold_noir":
        lum = (0.2126 * arr[..., 0] + 0.7152 * arr[..., 1] + 0.0722 * arr[..., 2])[..., np.newaxis]
        arr = (lum + 0.6 * (arr - lum)).clip(0, 1)
        arr[..., 2] = (arr[..., 2] * 1.12 + 0.02).clip(0, 1)
    elif lut_name == "teal_orange":
        lum = 0.2126 * arr[..., 0] + 0.7152 * arr[..., 1] + 0.0722 * arr[..., 2]
        arr[..., 0] = (arr[..., 0] + lum * 0.08).clip(0, 1)
        arr[..., 2] = (arr[..., 2] - (1 - lum) * 0.08).clip(0, 1)
        arr[..., 1] = (arr[..., 1] + (1 - lum) * 0.04).clip(0, 1)
    elif lut_name == "fade_matte":
        arr = (arr * 0.85 + 0.08).clip(0, 1)

    if bloom_str > 0.001:
        highlight = np.where(arr > bloom_thr,
                             (arr - bloom_thr) / max(1 - bloom_thr, 0.001), 0.0).clip(0, 1)
        h_img = Image.fromarray((highlight * 255).astype(np.uint8))
        for _ in range(3):
            h_img = h_img.filter(ImageFilter.GaussianBlur(max(2, bloom_rad // 2)))
        h_blur = np.array(h_img).astype(np.float32) / 255.0
        arr = (arr + h_blur * bloom_str).clip(0, 1)

    if grain_str > 0.001:
        rng = np.random.default_rng(int(t * 24) % (2 ** 31))
        gh, gw = max(1, h // grain_sz), max(1, w // grain_sz)
        noise = rng.standard_normal((gh, gw, 1)).astype(np.float32)
        noise = np.repeat(np.repeat(noise, grain_sz, axis=0), grain_sz, axis=1)[:h, :w]
        lum = 0.2126 * arr[..., 0:1] + 0.7152 * arr[..., 1:2] + 0.0722 * arr[..., 2:3]
        mask = 4 * lum * (1 - lum)
        arr = (arr + noise * grain_str * mask).clip(0, 1)

    if vig_str > 0.001:
        y_g, x_g = np.mgrid[0:h, 0:w].astype(np.float32)
        xn = (x_g / w - 0.5) * 2
        yn = (y_g / h - 0.5) * 2
        d = np.sqrt(xn ** 2 + yn ** 2) / math.sqrt(2) if vig_shape == "oval" else np.maximum(np.abs(xn), np.abs(yn))
        vig = (np.cos(d.clip(0.0, 1.0) * math.pi / 2).clip(0.0, 1.0) ** (2.5 * vig_str))[..., np.newaxis]
        arr = (arr * vig).clip(0, 1)

    final = (orig * (1 - alpha) + arr * alpha).clip(0, 1)
    canvas.paste(Image.fromarray((final * 255).astype(np.uint8)))
