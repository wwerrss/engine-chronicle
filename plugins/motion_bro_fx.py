# -*- coding: utf-8 -*-
"""
plugins/motion_bro_fx.py (v2.0) — Motion Bro Style Studio Pack
================================================================
10 Elemen Native Python PIL/NumPy dengan prefiks `mb*`:
[PACK 1 — Transitions & Camera Hits]
- mbWhipZoom       (z_index=95): Seamless Whip-Pan & Zoom Punch + directional motion blur.
- mbShapeWipe      (z_index=89): Multi-layer geometric wipe (circle, diamond, diagonal_bars, venetian, iris_box).
- mbSplitReveal    (z_index=58): Dynamic split-screen / dual-panel frame divider (di bawah layer teks).

[PACK 2 — Typography, Titles & Lower Thirds]
- mbTitleBox       (z_index=75): Kinetic title card + drop shadow + glass highlight.
- mbLowerThird     (z_index=74): Broadcast & YouTube lower third.
- mbCalloutPointer (z_index=73): Target reticle + animated 45° elbow leader line + label tag.
- mbHighlightSweep (z_index=72): Animated marker sweep / border highlight box untuk penekanan visual.

[PACK 3 — UI, HUD & SVG Icon Elements]
- mbIconBadge      (z_index=70): Pop-in badge untuk 298 ikon SVG asli (true even-odd hole cutout).
- mbProgressHud    (z_index=69): Animated progress bar / segmented bar / radial gauge.
- mbNotifyCard     (z_index=71): Glassmorphic notification & stat card dengan drop shadow.
"""
from __future__ import annotations

import logging
import math
import os
import re
import xml.etree.ElementTree as ET
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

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
_MB_DIR = os.path.join(_BASE_DIR, "assets", "motion_bro")
_MB_FONT_DIR = os.path.join(_MB_DIR, "fonts")
_MB_ICON_DIR = os.path.join(_MB_DIR, "icons")
_SYS_FONT_DIR = os.path.join(_BASE_DIR, "assets", "fonts")


# ==============================================================================
# HELPER ANTI-BENTROK, EASING, WARNA, SHADOW, FONT & EVEN-ODD SVG RASTERIZER
# ==============================================================================

def _safe_register(name: str, **kwargs):
    def _decorator(fn):
        if name in ELEMENT_REGISTRY and not kwargs.get("replace", False):
            logger.warning("[motion_bro_fx] Elemen '%s' sudah terdaftar, melewati duplikat.", name)
            return fn
        return register_element(name, **kwargs)(fn)
    return _decorator


def _ease_out_cubic(u: float) -> float:
    u = clamp01(u)
    return 1.0 - (1.0 - u) ** 3


def _ease_in_out_cubic(u: float) -> float:
    u = clamp01(u)
    return 4.0 * u * u * u if u < 0.5 else 1.0 - ((-2.0 * u + 2.0) ** 3) / 2.0


def _ease_out_back(u: float, overshoot: float = 1.45) -> float:
    u = clamp01(u)
    c3 = overshoot + 1.0
    return 1.0 + c3 * ((u - 1.0) ** 3) + overshoot * ((u - 1.0) ** 2)


def _anim_io(t: float, t0: float, until: float, t_in: float = 0.35, t_out: float = 0.30) -> float:
    dur = max(0.05, until - t0)
    ti = min(t_in, dur * 0.45)
    to = min(t_out, dur * 0.45)
    if t < t0 or t > until:
        return 0.0
    if t < t0 + ti and ti > 1e-4:
        return _ease_out_cubic((t - t0) / ti)
    if t > until - to and to > 1e-4:
        return _ease_out_cubic((until - t) / to)
    return 1.0


def _rgba(color: Any, alpha: int = 255) -> Tuple[int, int, int, int]:
    a_clamp = max(0, min(255, int(round(alpha))))
    if isinstance(color, (tuple, list)):
        if len(color) >= 4:
            return (int(color[0]), int(color[1]), int(color[2]), max(0, min(255, int(round(color[3] * (a_clamp / 255.0))))))
        if len(color) >= 3:
            return (int(color[0]), int(color[1]), int(color[2]), a_clamp)
    if isinstance(color, str):
        s = color.strip().lstrip("#")
        if len(s) == 3:
            s = "".join(ch * 2 for ch in s)
        if len(s) == 6:
            return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), a_clamp)
        if len(s) == 8:
            base_a = int(s[6:8], 16)
            return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), max(0, min(255, int(round(base_a * (a_clamp / 255.0))))))
    return (255, 255, 255, a_clamp)


def _composite(canvas: Image.Image, layer: Image.Image) -> None:
    if canvas.mode == "RGBA":
        canvas.alpha_composite(layer)
    else:
        canvas.paste(layer, (0, 0), layer)


def _draw_shadow_card(
    layer: Image.Image,
    bbox: Tuple[int, int, int, int],
    radius: int,
    fill_rgba: Tuple[int, int, int, int],
    border_rgba: Optional[Tuple[int, int, int, int]] = None,
    border_w: int = 2,
    shadow_alpha: int = 110,
    k: float = 1.0,
) -> None:
    """Gambar kartu rounded dengan soft drop shadow & subtle top specular rim."""
    x0, y0, x1, y1 = bbox
    if x1 <= x0 + 2 or y1 <= y0 + 2:
        return
    pad = max(14, int(round(20 * k)))
    sw = (x1 - x0) + pad * 2
    sh = (y1 - y0) + pad * 2

    sh_img = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh_img, "RGBA")
    off_y = max(3, int(round(6 * k)))
    sd.rounded_rectangle(
        [pad, pad + off_y, pad + (x1 - x0), pad + (y1 - y0) + off_y],
        radius=radius,
        fill=(0, 0, 0, max(0, min(255, shadow_alpha))),
    )
    sh_img = sh_img.filter(ImageFilter.GaussianBlur(radius=max(3.0, 8.0 * k)))
    layer.alpha_composite(sh_img, (x0 - pad, y0 - pad))

    draw = ImageDraw.Draw(layer, "RGBA")
    draw.rounded_rectangle([x0, y0, x1, y1], radius=radius, fill=fill_rgba, outline=border_rgba, width=border_w)
    # Specular highlight tipis di tepi atas kartu
    rim_a = int(round(36 * (fill_rgba[3] / 255.0)))
    if rim_a > 2 and (x1 - x0) > radius * 2 + 8:
        draw.line([(x0 + radius, y0 + 1), (x1 - radius, y0 + 1)], fill=(255, 255, 255, rim_a), width=1)


def _resolve_pos(raw_pos: Any, W: int, H: int, default: Tuple[float, float]) -> Tuple[float, float]:
    presets = {
        "center": (0.5, 0.5),
        "top": (0.5, 0.16),
        "bottom": (0.5, 0.84),
        "bottom_left": (0.08, 0.84),
        "bottom_right": (0.92, 0.84),
        "top_left": (0.08, 0.14),
        "top_right": (0.92, 0.14),
        "lower_third": (0.08, 0.82),
    }
    if isinstance(raw_pos, str):
        fx, fy = presets.get(raw_pos.strip().lower(), default)
        return fx * W, fy * H
    if isinstance(raw_pos, (list, tuple)) and len(raw_pos) >= 2:
        fx, fy = float(raw_pos[0]), float(raw_pos[1])
        return (fx * W if abs(fx) <= 1.5 else fx, fy * H if abs(fy) <= 1.5 else fy)
    return default[0] * W, default[1] * H


@lru_cache(maxsize=96)
def _mb_font(weight: str, size: int) -> ImageFont.FreeTypeFont:
    sz = max(10, int(round(size)))
    candidates = {
        "black": ["Montserrat-Black.ttf", "Lato-Black.ttf", "Inter-Bold.ttf"],
        "bold": ["Montserrat-Bold.ttf", "Lato-Bold.ttf", "Inter-Bold.ttf"],
        "semibold": ["Montserrat-SemiBold.ttf", "Lato-Bold.ttf", "Inter-Bold.ttf"],
        "regular": ["Lato-Regular.ttf", "Montserrat-Regular.ttf", "Inter-Regular.ttf"],
        "italic": ["Montserrat-Italic.ttf", "PlayfairDisplay-Italic.ttf", "Inter-Regular.ttf"],
    }.get(weight.lower(), ["Montserrat-Bold.ttf", "Inter-Bold.ttf"])

    for fname in candidates:
        for folder in (_MB_FONT_DIR, _SYS_FONT_DIR):
            fp = os.path.join(folder, fname)
            if os.path.isfile(fp):
                try:
                    return ImageFont.truetype(fp, sz)
                except Exception:
                    pass
    return get_font("sans_bold" if "bold" in weight or "black" in weight else "sans_reg", sz)


# --- Pure-Python Even-Odd SVG Path Parser untuk 298 ikon SVG Motion Bro ---

_CMD_RE = re.compile(r"([MmLlHhVvCcSsQqTtAaZz])|([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)")


def _sample_cubic(p0, p1, p2, p3, steps=10):
    pts = []
    for i in range(1, steps + 1):
        t = i / steps
        mt = 1.0 - t
        x = mt**3 * p0[0] + 3 * mt**2 * t * p1[0] + 3 * mt * t**2 * p2[0] + t**3 * p3[0]
        y = mt**3 * p0[1] + 3 * mt**2 * t * p1[1] + 3 * mt * t**2 * p2[1] + t**3 * p3[1]
        pts.append((x, y))
    return pts


def _sample_quad(p0, p1, p2, steps=8):
    pts = []
    for i in range(1, steps + 1):
        t = i / steps
        mt = 1.0 - t
        x = mt**2 * p0[0] + 2 * mt * t * p1[0] + t**2 * p2[0]
        y = mt**2 * p0[1] + 2 * mt * t * p1[1] + t**2 * p2[1]
        pts.append((x, y))
    return pts


def _parse_svg_subpaths(d: str) -> List[List[Tuple[float, float]]]:
    tokens = _CMD_RE.findall(d)
    items = [c if c else float(n) for c, n in tokens]
    subpaths: List[List[Tuple[float, float]]] = []
    cur: List[Tuple[float, float]] = []
    cx, cy = 0.0, 0.0
    sx, sy = 0.0, 0.0
    last_ctrl: Optional[Tuple[float, float]] = None
    cmd = ""
    idx = 0

    def _next_f() -> float:
        nonlocal idx
        val = float(items[idx])
        idx += 1
        return val

    while idx < len(items):
        if isinstance(items[idx], str):
            cmd = items[idx]
            idx += 1
        if cmd in ("M", "m"):
            if cur:
                subpaths.append(cur)
                cur = []
            x, y = _next_f(), _next_f()
            if cmd == "m":
                x += cx
                y += cy
            cx, cy = x, y
            sx, sy = cx, cy
            cur.append((cx, cy))
            cmd = "L" if cmd == "M" else "l"
            last_ctrl = None
        elif cmd in ("L", "l"):
            x, y = _next_f(), _next_f()
            if cmd == "l":
                x += cx
                y += cy
            cx, cy = x, y
            cur.append((cx, cy))
            last_ctrl = None
        elif cmd in ("H", "h"):
            cx = _next_f() + (cx if cmd == "h" else 0.0)
            cur.append((cx, cy))
            last_ctrl = None
        elif cmd in ("V", "v"):
            cy = _next_f() + (cy if cmd == "v" else 0.0)
            cur.append((cx, cy))
            last_ctrl = None
        elif cmd in ("C", "c"):
            x1, y1, x2, y2, x, y = (_next_f() for _ in range(6))
            if cmd == "c":
                x1, y1 = x1 + cx, y1 + cy
                x2, y2 = x2 + cx, y2 + cy
                x, y = x + cx, y + cy
            cur.extend(_sample_cubic((cx, cy), (x1, y1), (x2, y2), (x, y)))
            cx, cy = x, y
            last_ctrl = (x2, y2)
        elif cmd in ("S", "s"):
            x2, y2, x, y = (_next_f() for _ in range(4))
            if cmd == "s":
                x2, y2 = x2 + cx, y2 + cy
                x, y = x + cx, y + cy
            x1, y1 = (2 * cx - last_ctrl[0], 2 * cy - last_ctrl[1]) if last_ctrl is not None else (cx, cy)
            cur.extend(_sample_cubic((cx, cy), (x1, y1), (x2, y2), (x, y)))
            cx, cy = x, y
            last_ctrl = (x2, y2)
        elif cmd in ("Q", "q"):
            x1, y1, x, y = (_next_f() for _ in range(4))
            if cmd == "q":
                x1, y1 = x1 + cx, y1 + cy
                x, y = x + cx, y + cy
            cur.extend(_sample_quad((cx, cy), (x1, y1), (x, y)))
            cx, cy = x, y
            last_ctrl = (x1, y1)
        elif cmd in ("T", "t"):
            x, y = _next_f(), _next_f()
            if cmd == "t":
                x += cx
                y += cy
            x1, y1 = (2 * cx - last_ctrl[0], 2 * cy - last_ctrl[1]) if last_ctrl is not None else (cx, cy)
            cur.extend(_sample_quad((cx, cy), (x1, y1), (x, y)))
            cx, cy = x, y
            last_ctrl = (x1, y1)
        elif cmd in ("A", "a"):
            rx, ry, rot, large, sweep, x, y = (_next_f() for _ in range(7))
            if cmd == "a":
                x += cx
                y += cy
            mx, my = (cx + x) * 0.5, (cy + y) * 0.5
            dx, dy = x - cx, y - cy
            sign = 1.0 if sweep > 0.5 else -1.0
            ctrl = (mx - sign * dy * 0.28, my + sign * dx * 0.28)
            cur.extend(_sample_quad((cx, cy), ctrl, (x, y), steps=8))
            cx, cy = x, y
            last_ctrl = None
        elif cmd in ("Z", "z"):
            if cur:
                cur.append((sx, sy))
                subpaths.append(cur)
                cur = []
            cx, cy = sx, sy
            last_ctrl = None
        else:
            idx += 1

    if cur:
        subpaths.append(cur)
    return subpaths


@lru_cache(maxsize=160)
def _render_mb_svg_icon(icon_name: str, size: int, color_rgba: Tuple[int, int, int, int]) -> Image.Image:
    """Render ikon SVG dengan aturan even-odd hole cutout & 2x supersampling."""
    sz = max(16, int(round(size)))
    ss = sz * 2
    clean_name = os.path.splitext(str(icon_name).strip())[0]
    svg_path = os.path.join(_MB_ICON_DIR, f"{clean_name}.svg")

    mask_acc = np.zeros((ss, ss), dtype=bool)
    rendered = False

    if os.path.isfile(svg_path):
        try:
            tree = ET.parse(svg_path)
            root = tree.getroot()
            vb = root.attrib.get("viewBox", "0 0 512 512").split()
            vx, vy, vw, vh = [float(v) for v in vb[:4]]
            pad = ss * 0.12
            scale = min((ss - 2 * pad) / max(1.0, vw), (ss - 2 * pad) / max(1.0, vh))
            ox = (ss - vw * scale) * 0.5 - vx * scale
            oy = (ss - vh * scale) * 0.5 - vy * scale

            for elem in root.iter():
                tag = elem.tag.split("}")[-1]
                if tag == "path" and elem.attrib.get("d"):
                    subs = _parse_svg_subpaths(elem.attrib["d"])
                    for pts in subs:
                        if len(pts) < 3:
                            continue
                        scaled_pts = [(p[0] * scale + ox, p[1] * scale + oy) for p in pts]
                        sub_m = Image.new("L", (ss, ss), 0)
                        ImageDraw.Draw(sub_m, "L").polygon(scaled_pts, fill=255)
                        # XOR boolean (even-odd rule): lubang di dalam bentuk otomatis terpotong!
                        mask_acc ^= (np.asarray(sub_m, dtype=np.uint8) > 127)
                    rendered = True
                elif tag == "circle":
                    cx = float(elem.attrib.get("cx", 0)) * scale + ox
                    cy = float(elem.attrib.get("cy", 0)) * scale + oy
                    r = float(elem.attrib.get("r", 0)) * scale
                    sub_m = Image.new("L", (ss, ss), 0)
                    ImageDraw.Draw(sub_m, "L").ellipse([cx - r, cy - r, cx + r, cy + r], fill=255)
                    mask_acc |= (np.asarray(sub_m, dtype=np.uint8) > 127)
                    rendered = True
                elif tag == "rect":
                    rx0 = float(elem.attrib.get("x", 0)) * scale + ox
                    ry0 = float(elem.attrib.get("y", 0)) * scale + oy
                    rw = float(elem.attrib.get("width", 0)) * scale
                    rh = float(elem.attrib.get("height", 0)) * scale
                    sub_m = Image.new("L", (ss, ss), 0)
                    ImageDraw.Draw(sub_m, "L").rectangle([rx0, ry0, rx0 + rw, ry0 + rh], fill=255)
                    mask_acc |= (np.asarray(sub_m, dtype=np.uint8) > 127)
                    rendered = True
        except Exception as exc:
            logger.warning("[_render_mb_svg_icon] gagal parsing %s: %s", svg_path, exc)

    if rendered:
        out_arr = np.zeros((ss, ss, 4), dtype=np.uint8)
        out_arr[mask_acc] = color_rgba
        img = Image.fromarray(out_arr, "RGBA")
    else:
        img = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img, "RGBA")
        m = ss * 0.22
        cx, cy = ss * 0.5, ss * 0.5
        pts = [(cx, m), (ss - m, cy), (cx, ss - m), (m, cy)]
        draw.polygon(pts, fill=color_rgba)

    return img.resize((sz, sz), Image.Resampling.LANCZOS)


# ==============================================================================
# PACK 1: TRANSITIONS & CAMERA HITS
# ==============================================================================

@_safe_register(
    "mbWhipZoom",
    z_index=95,
    sfx="whoosh",
    doc="Motion Bro Seamless Whip-Pan & Zoom Punch transition/hit dengan directional motion blur.",
    schema={
        "direction": "left | right | up | down | zoom_in | zoom_out (default zoom_in)",
        "intensity": "kekuatan dorongan 0.1..2.0 (default 1.0)",
        "blur_samples": "jumlah tap motion blur (default 5)",
        "flash": "intensitas kilatan optik di puncak transisi 0..1 (default 0.35)",
    },
)
def draw_mb_whip_zoom(R, ctx, it: Dict[str, Any]) -> None:
    t = float(ctx.t)
    t0 = get_t(it, float(ctx.scene.get("start", 0.0)))
    until = get_until(it, float(ctx.send))
    if t < t0 or t >= until:
        return

    dur = max(0.12, until - t0)
    u = clamp01((t - t0) / dur)
    bell = math.sin(math.pi * u) ** 1.6
    if bell <= 0.01:
        return

    direction = str(it.get("direction", "zoom_in")).lower().strip()
    inten = float(it.get("intensity", 1.0))
    samples = max(1, min(8, int(it.get("blur_samples", 5))))
    flash = clamp01(float(it.get("flash", 0.35)))
    W, H = R.W, R.H

    base = ctx.canvas.convert("RGBA")

    if direction in ("zoom_in", "zoom_out"):
        sign = 1.0 if direction == "zoom_in" else -1.0
        acc = np.zeros((H, W, 4), dtype=np.float32)
        for s in range(samples):
            frac = (s + 1) / samples
            z = max(0.55, 1.0 + sign * 0.26 * inten * bell * frac)
            nw, nh = max(16, int(round(W * z))), max(16, int(round(H * z)))
            scaled = base.resize((nw, nh), Image.Resampling.BILINEAR)
            if nw >= W and nh >= H:
                x0, y0 = (nw - W) // 2, (nh - H) // 2
                crop = scaled.crop((x0, y0, x0 + W, y0 + H))
            else:
                tiled = Image.new("RGBA", (W, H), (0, 0, 0, 255))
                tiled.paste(scaled, ((W - nw) // 2, (H - nh) // 2))
                crop = tiled
            acc += np.asarray(crop, dtype=np.float32)
        out_img = Image.fromarray(np.clip(acc / samples, 0, 255).astype(np.uint8), "RGBA")
    else:
        mir_x = ImageOps.mirror(base)
        mir_y = ImageOps.flip(base)
        mir_xy = ImageOps.flip(mir_x)
        grid = Image.new("RGBA", (W * 3, H * 3))
        grid.paste(mir_xy, (0, 0))
        grid.paste(mir_y, (W, 0))
        grid.paste(mir_xy, (W * 2, 0))
        grid.paste(mir_x, (0, H))
        grid.paste(base, (W, H))
        grid.paste(mir_x, (W * 2, H))
        grid.paste(mir_xy, (0, H * 2))
        grid.paste(mir_y, (W, H * 2))
        grid.paste(mir_xy, (W * 2, H * 2))

        max_dx = W * 0.42 * inten * bell
        max_dy = H * 0.42 * inten * bell
        vx = {"left": -max_dx, "right": max_dx}.get(direction, 0.0)
        vy = {"up": -max_dy, "down": max_dy}.get(direction, 0.0)

        acc = np.zeros((H, W, 4), dtype=np.float32)
        for s in range(samples):
            frac = (s + 1) / samples
            ox = max(0, min(W * 2, int(round(W + vx * frac))))
            oy = max(0, min(H * 2, int(round(H + vy * frac))))
            acc += np.asarray(grid.crop((ox, oy, ox + W, oy + H)), dtype=np.float32)
        out_img = Image.fromarray(np.clip(acc / samples, 0, 255).astype(np.uint8), "RGBA")

    if flash > 0.01:
        f_alpha = int(round(255 * flash * (bell ** 1.4)))
        if f_alpha > 1:
            out_img.alpha_composite(Image.new("RGBA", (W, H), (255, 252, 245, f_alpha)))

    if ctx.canvas.mode == "RGBA":
        ctx.canvas.paste(out_img, (0, 0))
    else:
        ctx.canvas.paste(out_img.convert("RGB"), (0, 0))


@_safe_register(
    "mbShapeWipe",
    z_index=89,
    sfx="whoosh",
    doc="Motion Bro Multi-Layer Geometric Shape Wipe (circle | diamond | diagonal_bars | venetian | iris_box).",
    schema={
        "shape": "circle | diamond | diagonal_bars | venetian | iris_box (default diagonal_bars)",
        "mode": "cover | reveal (default cover)",
        "color": "warna lapisan utama (#0f172a)",
        "accent": "warna lapisan aksen (#38bdf8)",
        "accent2": "warna lapisan aksen kedua (#f43f5e)",
    },
)
def draw_mb_shape_wipe(R, ctx, it: Dict[str, Any]) -> None:
    t = float(ctx.t)
    t0 = get_t(it, float(ctx.scene.get("start", 0.0)))
    until = get_until(it, float(ctx.send))
    if t < t0 or t >= until:
        return

    dur = max(0.15, until - t0)
    u = clamp01((t - t0) / dur)
    shape = str(it.get("shape", "diagonal_bars")).lower().strip()
    mode = str(it.get("mode", "cover")).lower().strip()
    c_main = _rgba(it.get("color", "#0f172a"), 255)
    c_acc1 = _rgba(it.get("accent", "#38bdf8"), 255)
    c_acc2 = _rgba(it.get("accent2", "#f43f5e"), 255)

    W, H = R.W, R.H
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer, "RGBA")

    staggers = [(0.0, c_acc2), (0.07, c_acc1), (0.14, c_main)]
    for delay, col_fill in staggers:
        raw_p = clamp01((u - delay) / max(0.1, 1.0 - delay))
        p = _ease_in_out_cubic(raw_p)
        if mode == "reveal":
            p = 1.0 - p
        if p <= 0.001:
            continue

        if shape == "circle":
            r = math.hypot(W * 0.5, H * 0.5) * 1.05 * p
            draw.ellipse([W * 0.5 - r, H * 0.5 - r, W * 0.5 + r, H * 0.5 + r], fill=col_fill)
        elif shape == "diamond":
            span = (W + H) * 0.65 * p
            cx, cy = W * 0.5, H * 0.5
            draw.polygon([(cx, cy - span), (cx + span, cy), (cx, cy + span), (cx - span, cy)], fill=col_fill)
        elif shape == "iris_box":
            hw, hh = W * 0.52 * p, H * 0.52 * p
            draw.rectangle([W * 0.5 - hw, H * 0.5 - hh, W * 0.5 + hw, H * 0.5 + hh], fill=col_fill)
        elif shape == "venetian":
            n_bars = 7
            bh = H / n_bars
            for i in range(n_bars):
                y0 = i * bh
                draw.rectangle([0, y0, W, y0 + bh * p * 1.04], fill=col_fill)
        else:  # diagonal_bars
            n_bars = 5
            skew = H * 0.35
            total_w = W + skew * 2.0
            bar_w = total_w / n_bars
            for i in range(n_bars):
                bx0 = -skew + i * bar_w
                w_cur = bar_w * p * 1.06
                draw.polygon([(bx0, 0), (bx0 + w_cur, 0), (bx0 + w_cur + skew, H), (bx0 + skew, H)], fill=col_fill)

    _composite(ctx.canvas, layer)


@_safe_register(
    "mbSplitReveal",
    z_index=58,  # Di bawah layer teks/HUD (70-75) agar garis pembagi tidak menimpa judul
    sfx="whoosh",
    doc="Motion Bro Split-Screen Frame & Sliding Divider (vertical_2 | horizontal_2 | diagonal_2).",
    schema={
        "layout": "vertical_2 | horizontal_2 | diagonal_2 (default vertical_2)",
        "divider_color": "warna garis pemisah (#ffffff)",
        "divider_width": "lebar garis piksel (default 5)",
        "matte_color": "warna panel penutup sebelum terbuka (#090d16)",
    },
)
def draw_mb_split_reveal(R, ctx, it: Dict[str, Any]) -> None:
    t = float(ctx.t)
    t0 = get_t(it, float(ctx.scene.get("start", 0.0)))
    until = get_until(it, float(ctx.send))
    if t < t0 or t >= until:
        return

    a = _anim_io(t, t0, until, 0.38, 0.32)
    if a <= 0.01:
        return

    layout = str(it.get("layout", "vertical_2")).lower().strip()
    div_col = _rgba(it.get("divider_color", "#ffffff"), int(220 * a))
    matte_col = _rgba(it.get("matte_color", "#090d16"), 255)
    k = float(getattr(R, "k", 1.0))
    dw = max(2, int(round(float(it.get("divider_width", 5)) * k)))
    W, H = R.W, R.H

    open_p = _ease_out_cubic(clamp01((t - t0) / 0.45))
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer, "RGBA")

    if open_p < 0.999:
        if layout == "horizontal_2":
            half_h = H * 0.5 * (1.0 - open_p)
            draw.rectangle([0, 0, W, half_h], fill=matte_col)
            draw.rectangle([0, H - half_h, W, H], fill=matte_col)
        else:
            half_w = W * 0.5 * (1.0 - open_p)
            draw.rectangle([0, 0, half_w, H], fill=matte_col)
            draw.rectangle([W - half_w, 0, W, H], fill=matte_col)

    line_len = _ease_out_cubic(clamp01((t - t0) / 0.42))
    if layout == "horizontal_2":
        cy = H // 2
        span = int(W * 0.5 * line_len)
        draw.rectangle([W // 2 - span, cy - dw // 2, W // 2 + span, cy + dw // 2], fill=div_col)
    elif layout == "diagonal_2":
        p1 = (W * 0.58, 0)
        p2 = (W * 0.42, H)
        draw.line([p1, (p1[0] + (p2[0] - p1[0]) * line_len, p1[1] + (p2[1] - p1[1]) * line_len)], fill=div_col, width=dw)
    else:
        cx = W // 2
        span = int(H * 0.5 * line_len)
        draw.rectangle([cx - dw // 2, H // 2 - span, cx + dw // 2, H // 2 + span], fill=div_col)

    _composite(ctx.canvas, layer)


# ==============================================================================
# PACK 2: TYPOGRAPHY, TITLES & LOWER THIRDS
# ==============================================================================

@_safe_register(
    "mbTitleBox",
    z_index=75,
    sfx="whoosh",
    doc="Motion Bro Kinetic Title Box dengan font Montserrat, drop shadow & masked reveal.",
    schema={
        "title": "teks judul utama",
        "subtitle": "teks subjudul (opsional)",
        "style": "kinetic_bar | minimal_line | highlight_block | glitch_reveal (default kinetic_bar)",
        "pos": "[fx, fy] atau preset (default 'center')",
        "accent": "warna aksen (#38bdf8)",
        "color": "warna teks utama (#ffffff)",
        "bg_color": "warna kotak latar (#0f172a)",
    },
)
def draw_mb_title_box(R, ctx, it: Dict[str, Any]) -> None:
    t = float(ctx.t)
    t0 = get_t(it, float(ctx.scene.get("start", 0.0)))
    until = get_until(it, float(ctx.send))
    if t < t0 or t >= until:
        return

    title = str(it.get("title", "MOTION BRO TITLE")).strip()
    subtitle = str(it.get("subtitle", "")).strip()
    if not title:
        return

    a = _anim_io(t, t0, until, 0.36, 0.30)
    if a <= 0.01:
        return

    style = str(it.get("style", "kinetic_bar")).lower().strip()
    W, H = R.W, R.H
    k = float(getattr(R, "k", 1.0))
    cx, cy = _resolve_pos(it.get("pos", "center"), W, H, (0.5, 0.5))

    f_title = _mb_font("black", int(round(54 * k)))
    f_sub = _mb_font("regular", int(round(24 * k)))

    dummy = ImageDraw.Draw(Image.new("RGBA", (16, 16)))
    tw = dummy.textlength(title, font=f_title)
    th = int(round(58 * k))
    sw = dummy.textlength(subtitle, font=f_sub) if subtitle else 0.0
    sh = int(round(30 * k)) if subtitle else 0

    pad_x = int(round(34 * k))
    pad_y = int(round(22 * k))
    box_w = int(round(max(tw, sw) + pad_x * 2))
    box_h = int(round(th + (sh + 10 * k if subtitle else 0) + pad_y * 2))

    x0 = int(round(cx - box_w * 0.5))
    y0 = int(round(cy - box_h * 0.5))

    acc_col = _rgba(it.get("accent", "#38bdf8"), int(255 * a))
    txt_col = _rgba(it.get("color", "#ffffff"), int(255 * a))
    bg_col = _rgba(it.get("bg_color", "#0f172a"), int(235 * a))

    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer, "RGBA")

    slide = int(round((1.0 - _ease_out_back(clamp01((t - t0) / 0.42), 1.2)) * 28 * k))

    if style == "highlight_block":
        cur_w = int(round(box_w * a))
        _draw_shadow_card(layer, (x0, y0, x0 + cur_w, y0 + box_h), int(8 * k), acc_col, shadow_alpha=int(100 * a), k=k)
        txt_col = _rgba("#090d16", int(255 * a))
    elif style == "minimal_line":
        bar_w = int(round(box_w * 0.65 * a))
        draw.rectangle([int(cx - bar_w * 0.5), y0 - int(8 * k), int(cx + bar_w * 0.5), y0 - int(3 * k)], fill=acc_col)
        draw.rectangle([int(cx - bar_w * 0.5), y0 + box_h + int(3 * k), int(cx + bar_w * 0.5), y0 + box_h + int(8 * k)], fill=acc_col)
    else:
        cur_w = int(round(box_w * a))
        _draw_shadow_card(
            layer, (x0, y0, x0 + cur_w, y0 + box_h), int(10 * k), bg_col,
            border_rgba=_rgba(it.get("accent", "#38bdf8"), int(75 * a)), border_w=1,
            shadow_alpha=int(125 * a), k=k
        )
        bar_h = int(round(box_h * a))
        draw.rectangle([x0, y0, x0 + max(4, int(7 * k)), y0 + bar_h], fill=acc_col)

    txt_mask = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    td = ImageDraw.Draw(txt_mask, "RGBA")
    tx = int(round(cx - tw * 0.5))
    ty = y0 + pad_y + slide

    if style == "glitch_reveal" and (t - t0) < 0.28:
        jit = int(round(6 * k * math.sin(t * 95.0)))
        td.text((tx + jit, ty), title, font=f_title, fill=(244, 63, 94, int(200 * a)))
        td.text((tx - jit, ty), title, font=f_title, fill=(56, 189, 248, int(200 * a)))

    td.text((tx, ty), title, font=f_title, fill=txt_col)
    if subtitle:
        sx = int(round(cx - sw * 0.5))
        sy = ty + th + int(round(8 * k))
        sub_c = acc_col if style != "highlight_block" else _rgba("#0f172a", int(230 * a))
        td.text((sx, sy), subtitle, font=f_sub, fill=sub_c)

    clip = Image.new("L", (W, H), 0)
    ImageDraw.Draw(clip, "L").rectangle([max(0, x0 - 10), max(0, y0), min(W, x0 + box_w + 10), min(H, y0 + box_h)], fill=255)
    txt_mask.putalpha(ImageChops.multiply(txt_mask.split()[-1], clip))

    layer.alpha_composite(txt_mask)
    _composite(ctx.canvas, layer)


@_safe_register(
    "mbLowerThird",
    z_index=74,
    sfx="data_pop",
    doc="Motion Bro Modern Broadcast Lower Third dengan drop shadow & glass rim.",
    schema={
        "name": "nama pembicara / judul utama",
        "role": "jabatan / keterangan baris kedua",
        "style": "accent_pill | slash_modern | glass_card | editorial_tag (default slash_modern)",
        "pos": "[fx, fy] (default [0.07, 0.82])",
        "accent": "warna aksen (#f59e0b)",
    },
)
def draw_mb_lower_third(R, ctx, it: Dict[str, Any]) -> None:
    t = float(ctx.t)
    t0 = get_t(it, float(ctx.scene.get("start", 0.0)))
    until = get_until(it, float(ctx.send))
    if t < t0 or t >= until:
        return

    name = str(it.get("name", "NAMA PEMBICARA")).strip()
    role = str(it.get("role", "Analis & Kontributor")).strip()
    a = _anim_io(t, t0, until, 0.35, 0.28)
    if a <= 0.01:
        return

    style = str(it.get("style", "slash_modern")).lower().strip()
    W, H = R.W, R.H
    k = float(getattr(R, "k", 1.0))
    x0, y0 = _resolve_pos(it.get("pos", [0.07, 0.82]), W, H, (0.07, 0.82))
    x0, y0 = int(round(x0)), int(round(y0))

    f_name = _mb_font("bold", int(round(32 * k)))
    f_role = _mb_font("regular", int(round(20 * k)))
    dummy = ImageDraw.Draw(Image.new("RGBA", (16, 16)))
    nw = dummy.textlength(name, font=f_name)
    rw = dummy.textlength(role, font=f_role) if role else 0.0

    card_w = int(round(max(nw, rw) + 54 * k))
    card_h = int(round((78 if role else 52) * k))
    acc = _rgba(it.get("accent", "#f59e0b"), int(255 * a))
    bg = _rgba("#0b1120", int(232 * a))
    txt_main = _rgba("#ffffff", int(255 * a))
    txt_sub = _rgba("#cbd5e1", int(245 * a))

    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer, "RGBA")

    reveal_w = int(round(card_w * a))
    bar_w = max(5, int(round(8 * k)))

    if style == "accent_pill":
        _draw_shadow_card(layer, (x0, y0, x0 + reveal_w, y0 + card_h), card_h // 2, bg, shadow_alpha=int(115 * a), k=k)
        draw.rounded_rectangle([x0 + int(8 * k), y0 + int(8 * k), x0 + int(8 * k) + bar_w, y0 + card_h - int(8 * k)],
                               radius=bar_w // 2, fill=acc)
    elif style == "editorial_tag":
        top_h = int(round(card_h * 0.56))
        draw.rectangle([x0, y0, x0 + reveal_w, y0 + top_h], fill=acc)
        if role:
            draw.rectangle([x0, y0 + top_h, x0 + int(round((rw + 36 * k) * a)), y0 + card_h], fill=bg)
        txt_main = _rgba("#090d16", int(255 * a))
    else:
        skew = int(round(14 * k))
        pts = [(x0, y0), (x0 + reveal_w, y0), (x0 + max(0, reveal_w - skew), y0 + card_h), (x0, y0 + card_h)]
        draw.polygon(pts, fill=bg)
        draw.rectangle([x0, y0, x0 + bar_w, y0 + card_h], fill=acc)

    tx = x0 + int(round(22 * k))
    ty = y0 + int(round(10 * k))
    if a > 0.25:
        draw.text((tx, ty), name, font=f_name, fill=txt_main)
        if role:
            draw.text((tx, ty + int(round(36 * k))), role, font=f_role, fill=txt_sub)

    _composite(ctx.canvas, layer)


@_safe_register(
    "mbCalloutPointer",
    z_index=73,
    sfx="data_pop",
    doc="Motion Bro Target Callout dengan titik fokus, garis siku animasi, dan label modern.",
    schema={
        "target": "[fx, fy] titik sasaran di layar (0..1)",
        "label": "judul callout",
        "sublabel": "detail tambahan (opsional)",
        "elbow": "right | left (default right)",
        "color": "warna garis & aksen (#38bdf8)",
    },
)
def draw_mb_callout_pointer(R, ctx, it: Dict[str, Any]) -> None:
    t = float(ctx.t)
    t0 = get_t(it, float(ctx.scene.get("start", 0.0)))
    until = get_until(it, float(ctx.send))
    if t < t0 or t >= until:
        return

    a = _anim_io(t, t0, until, 0.40, 0.28)
    if a <= 0.01:
        return

    W, H = R.W, R.H
    k = float(getattr(R, "k", 1.0))
    tx, ty = _resolve_pos(it.get("target", [0.45, 0.52]), W, H, (0.45, 0.52))
    label = str(it.get("label", "TITIK FOKUS")).strip()
    sublabel = str(it.get("sublabel", "")).strip()
    side = -1.0 if str(it.get("elbow", "right")).lower().strip() == "left" else 1.0

    col_acc = _rgba(it.get("color", "#38bdf8"), int(255 * a))

    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer, "RGBA")

    pulse = 1.0 + 0.35 * math.sin((t - t0) * 6.5)
    r_dot = max(4, int(round(6 * k)))
    r_ring = max(8, int(round(15 * k * pulse)))
    draw.ellipse([tx - r_ring, ty - r_ring, tx + r_ring, ty + r_ring], outline=col_acc, width=max(2, int(2 * k)))
    draw.ellipse([tx - r_dot, ty - r_dot, tx + r_dot, ty + r_dot], fill=col_acc)

    dx1 = side * 48 * k
    dy1 = -48 * k
    ex1, ey1 = tx + dx1, ty + dy1
    dx2 = side * 155 * k
    ex2, ey2 = ex1 + dx2, ey1

    p_line = clamp01(a * 1.35)
    if p_line <= 0.4:
        sub_p = p_line / 0.4
        draw.line([(tx, ty), (tx + dx1 * sub_p, ty + dy1 * sub_p)], fill=col_acc, width=max(2, int(3 * k)))
    else:
        sub_p = (p_line - 0.4) / 0.6
        draw.line([(tx, ty), (ex1, ey1)], fill=col_acc, width=max(2, int(3 * k)))
        draw.line([(ex1, ey1), (ex1 + dx2 * sub_p, ey2)], fill=col_acc, width=max(2, int(3 * k)))

    if p_line > 0.55:
        b_alpha = clamp01((p_line - 0.55) / 0.45)
        f_lbl = _mb_font("bold", int(round(22 * k)))
        f_sub = _mb_font("regular", int(round(16 * k)))
        lw = draw.textlength(label, font=f_lbl)
        sw = draw.textlength(sublabel, font=f_sub) if sublabel else 0.0
        bw = int(round(max(lw, sw) + 26 * k))
        bh = int(round((54 if sublabel else 36) * k))
        bx0 = int(round(ex2 if side > 0 else ex2 - bw))
        by0 = int(round(ey2 - bh * 0.5))

        _draw_shadow_card(
            layer, (bx0, by0, bx0 + bw, by0 + bh), int(6 * k),
            _rgba("#090d16", int(230 * b_alpha)),
            border_rgba=_rgba(it.get("color", "#38bdf8"), int(255 * b_alpha)),
            border_w=max(1, int(2 * k)), shadow_alpha=int(110 * b_alpha), k=k
        )
        draw.text((bx0 + int(12 * k), by0 + int(6 * k)), label, font=f_lbl, fill=_rgba("#ffffff", int(255 * b_alpha)))
        if sublabel:
            draw.text((bx0 + int(12 * k), by0 + int(30 * k)), sublabel, font=f_sub,
                      fill=_rgba("#94a3b8", int(245 * b_alpha)))

    _composite(ctx.canvas, layer)


@_safe_register(
    "mbHighlightSweep",
    z_index=72,
    sfx="marker_highlight",
    doc="Motion Bro Animated Marker Sweep / Focus Box untuk menyorot area atau kutipan.",
    schema={
        "pos": "[fx, fy] pusat sorotan (default [0.5, 0.5])",
        "size": "[fw, fh] ukuran rasio 0..1 atau piksel (default [0.32, 0.08])",
        "style": "marker | border_box | underline (default marker)",
        "color": "warna sorotan (#facc15)",
        "opacity": "opasitas 0..1 (default 0.35 untuk marker, 0.95 untuk border_box)",
    },
)
def draw_mb_highlight_sweep(R, ctx, it: Dict[str, Any]) -> None:
    t = float(ctx.t)
    t0 = get_t(it, float(ctx.scene.get("start", 0.0)))
    until = get_until(it, float(ctx.send))
    if t < t0 or t >= until:
        return

    a = _anim_io(t, t0, until, 0.35, 0.25)
    if a <= 0.01:
        return

    W, H = R.W, R.H
    k = float(getattr(R, "k", 1.0))
    cx, cy = _resolve_pos(it.get("pos", [0.5, 0.5]), W, H, (0.5, 0.5))
    raw_sz = it.get("size", [0.32, 0.08])
    bw = raw_sz[0] * W if raw_sz[0] <= 1.5 else float(raw_sz[0])
    bh = raw_sz[1] * H if raw_sz[1] <= 1.5 else float(raw_sz[1])

    style = str(it.get("style", "marker")).lower().strip()
    def_op = 0.35 if style == "marker" else 0.95
    op = clamp01(float(it.get("opacity", def_op))) * a
    col_c = _rgba(it.get("color", "#facc15"), int(255 * op))

    x0 = int(round(cx - bw * 0.5))
    y0 = int(round(cy - bh * 0.5))
    x1 = int(round(x0 + bw * a))
    y1 = int(round(y0 + bh))

    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer, "RGBA")

    if style == "border_box":
        draw.rounded_rectangle([x0, y0, x1, y1], radius=int(8 * k), outline=col_c, width=max(2, int(4 * k)))
    elif style == "underline":
        uh = max(4, int(round(7 * k)))
        draw.rounded_rectangle([x0, y1 - uh, x1, y1], radius=uh // 2, fill=col_c)
    else:
        draw.rounded_rectangle([x0, y0, x1, y1], radius=int(6 * k), fill=col_c)

    _composite(ctx.canvas, layer)


# ==============================================================================
# PACK 3: UI, HUD & SVG ICON ELEMENTS
# ==============================================================================

@_safe_register(
    "mbIconBadge",
    z_index=70,
    sfx="data_pop",
    doc="Motion Bro SVG Icon Pop-In Badge (298 ikon SVG asli dengan even-odd hole cutout).",
    schema={
        "icon": "nama file ikon SVG tanpa .svg (mis. 'rocket', 'chart-line', 'gear', 'globe', 'eye')",
        "pos": "[fx, fy] (default [0.5, 0.5])",
        "size": "diameter badge dalam px (default 96)",
        "shape": "circle | rounded_square | ring (default circle)",
        "bg_color": "warna latar badge (#0f172a)",
        "icon_color": "warna ikon (#38bdf8)",
        "label": "label kecil di bawah badge (opsional)",
    },
)
def draw_mb_icon_badge(R, ctx, it: Dict[str, Any]) -> None:
    t = float(ctx.t)
    t0 = get_t(it, float(ctx.scene.get("start", 0.0)))
    until = get_until(it, float(ctx.send))
    if t < t0 or t >= until:
        return

    a = _anim_io(t, t0, until, 0.34, 0.26)
    if a <= 0.01:
        return

    W, H = R.W, R.H
    k = float(getattr(R, "k", 1.0))
    cx, cy = _resolve_pos(it.get("pos", [0.5, 0.5]), W, H, (0.5, 0.5))
    pop = _ease_out_back(clamp01((t - t0) / 0.38), 1.55) if (t - t0) < 0.38 else a
    base_sz = int(round(float(it.get("size", 96)) * k * max(0.05, pop)))

    shape = str(it.get("shape", "circle")).lower().strip()
    bg_col = _rgba(it.get("bg_color", "#0f172a"), int(238 * a))
    ic_col = _rgba(it.get("icon_color", "#38bdf8"), int(255 * a))
    ring_col = _rgba(it.get("icon_color", "#38bdf8"), int(190 * a))

    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer, "RGBA")

    x0, y0 = int(round(cx - base_sz * 0.5)), int(round(cy - base_sz * 0.5))
    x1, y1 = x0 + base_sz, y0 + base_sz

    if shape == "rounded_square":
        _draw_shadow_card(layer, (x0, y0, x1, y1), max(6, base_sz // 4), bg_col,
                          border_rgba=ring_col, border_w=max(2, int(3 * k)), shadow_alpha=int(110 * a), k=k)
    elif shape == "ring":
        draw.ellipse([x0, y0, x1, y1], outline=ring_col, width=max(3, int(4 * k)))
    else:
        _draw_shadow_card(layer, (x0, y0, x1, y1), base_sz // 2, bg_col,
                          border_rgba=ring_col, border_w=max(2, int(3 * k)), shadow_alpha=int(110 * a), k=k)

    ico_sz = max(14, int(round(base_sz * 0.54)))
    ico_img = _render_mb_svg_icon(str(it.get("icon", "bolt-lightning")), ico_sz, ic_col)
    layer.alpha_composite(ico_img, (int(round(cx - ico_sz * 0.5)), int(round(cy - ico_sz * 0.5))))

    label = str(it.get("label", "")).strip()
    if label and a > 0.3:
        f_lbl = _mb_font("bold", int(round(18 * k)))
        lw = draw.textlength(label, font=f_lbl)
        draw.text((int(round(cx - lw * 0.5)), y1 + int(round(10 * k))), label, font=f_lbl, fill=_rgba("#ffffff", int(245 * a)))

    _composite(ctx.canvas, layer)


@_safe_register(
    "mbProgressHud",
    z_index=69,
    doc="Motion Bro Animated Progress Bar / Segmented HUD / Radial Gauge.",
    schema={
        "style": "bar | segmented | radial (default bar)",
        "label": "judul indikator (mis. 'KAPASITAS PRODUKSI')",
        "value": "target nilai 0..100 (default 78)",
        "unit": "satuan teks (default '%')",
        "pos": "[fx, fy] (default [0.5, 0.72])",
        "width": "lebar bar dalam px (default 440)",
        "accent": "warna utama (#10b981)",
    },
)
def draw_mb_progress_hud(R, ctx, it: Dict[str, Any]) -> None:
    t = float(ctx.t)
    t0 = get_t(it, float(ctx.scene.get("start", 0.0)))
    until = get_until(it, float(ctx.send))
    if t < t0 or t >= until:
        return

    a = _anim_io(t, t0, until, 0.32, 0.26)
    if a <= 0.01:
        return

    W, H = R.W, R.H
    k = float(getattr(R, "k", 1.0))
    cx, cy = _resolve_pos(it.get("pos", [0.5, 0.72]), W, H, (0.5, 0.72))
    style = str(it.get("style", "bar")).lower().strip()
    label = str(it.get("label", "PROGRESS")).strip()
    target_val = max(0.0, min(100.0, float(it.get("value", 78.0))))
    unit = str(it.get("unit", "%"))

    fill_p = _ease_out_cubic(clamp01((t - t0) / 0.85))
    cur_val = target_val * fill_p
    frac = cur_val / 100.0

    acc = _rgba(it.get("accent", "#10b981"), int(255 * a))
    track = _rgba("#1e293b", int(220 * a))
    txt_c = _rgba("#ffffff", int(255 * a))

    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer, "RGBA")

    f_lbl = _mb_font("bold", int(round(19 * k)))
    f_val = _mb_font("black", int(round(22 * k)))
    val_str = f"{int(round(cur_val))}{unit}"

    if style == "radial":
        rad = max(32, int(round(58 * k)))
        thick = max(6, int(round(11 * k)))
        bbox = [cx - rad, cy - rad, cx + rad, cy + rad]
        draw.arc(bbox, start=0, end=360, fill=track, width=thick)
        if frac > 0.005:
            draw.arc(bbox, start=-90, end=-90 + 360 * frac, fill=acc, width=thick)
        vw = draw.textlength(val_str, font=f_val)
        draw.text((int(cx - vw * 0.5), int(cy - 12 * k)), val_str, font=f_val, fill=txt_c)
        if label:
            lw = draw.textlength(label, font=f_lbl)
            draw.text((int(cx - lw * 0.5), int(cy + rad + 10 * k)), label, font=f_lbl, fill=txt_c)
    else:
        bw = int(round(float(it.get("width", 440)) * k))
        bh = int(round(16 * k))
        x0 = int(round(cx - bw * 0.5))
        y0 = int(round(cy))
        draw.text((x0, y0 - int(28 * k)), label, font=f_lbl, fill=txt_c)
        vw = draw.textlength(val_str, font=f_val)
        draw.text((x0 + bw - vw, y0 - int(30 * k)), val_str, font=f_val, fill=acc)

        if style == "segmented":
            segs = 16
            gap = max(2, int(round(4 * k)))
            sw = (bw - gap * (segs - 1)) / segs
            active_segs = int(round(segs * frac))
            for i in range(segs):
                sx0 = x0 + i * (sw + gap)
                c_seg = acc if i < active_segs else track
                draw.rounded_rectangle([sx0, y0, sx0 + sw, y0 + bh], radius=int(3 * k), fill=c_seg)
        else:
            draw.rounded_rectangle([x0, y0, x0 + bw, y0 + bh], radius=bh // 2, fill=track)
            fw = int(round(bw * frac))
            if fw > 4:
                draw.rounded_rectangle([x0, y0, x0 + fw, y0 + bh], radius=bh // 2, fill=acc)

    _composite(ctx.canvas, layer)


@_safe_register(
    "mbNotifyCard",
    z_index=71,
    sfx="data_pop",
    doc="Motion Bro Social / Tech Notification & Stat Card dengan drop shadow & ikon SVG.",
    schema={
        "icon": "nama ikon SVG Motion Bro (default 'bell')",
        "title": "judul kartu notifikasi",
        "body": "isi pesan / deskripsi singkat",
        "badge": "teks badge waktu/status (mis. 'BARU')",
        "pos": "[fx, fy] (default [0.76, 0.20])",
        "accent": "warna aksen (#38bdf8)",
    },
)
def draw_mb_notify_card(R, ctx, it: Dict[str, Any]) -> None:
    t = float(ctx.t)
    t0 = get_t(it, float(ctx.scene.get("start", 0.0)))
    until = get_until(it, float(ctx.send))
    if t < t0 or t >= until:
        return

    a = _anim_io(t, t0, until, 0.36, 0.28)
    if a <= 0.01:
        return

    W, H = R.W, R.H
    k = float(getattr(R, "k", 1.0))
    cx, cy = _resolve_pos(it.get("pos", [0.76, 0.20]), W, H, (0.76, 0.20))
    slide_x = int(round((1.0 - _ease_out_back(clamp01((t - t0) / 0.40), 1.25)) * 45 * k))

    cw = int(round(390 * k))
    ch = int(round(92 * k))
    x0 = int(round(cx - cw * 0.5)) + slide_x
    y0 = int(round(cy - ch * 0.5))

    acc = _rgba(it.get("accent", "#38bdf8"), int(255 * a))
    bg = _rgba("#0f172a", int(236 * a))
    border = _rgba(it.get("accent", "#38bdf8"), int(150 * a))

    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer, "RGBA")

    _draw_shadow_card(
        layer, (x0, y0, x0 + cw, y0 + ch), int(14 * k), bg,
        border_rgba=border, border_w=max(1, int(2 * k)), shadow_alpha=int(120 * a), k=k
    )

    ico_box = int(round(54 * k))
    ix0 = x0 + int(round(16 * k))
    iy0 = y0 + (ch - ico_box) // 2
    draw.rounded_rectangle([ix0, iy0, ix0 + ico_box, iy0 + ico_box], radius=int(12 * k),
                           fill=_rgba(it.get("accent", "#38bdf8"), int(45 * a)))
    ico_sz = int(round(28 * k))
    ico_img = _render_mb_svg_icon(str(it.get("icon", "bell")), ico_sz, acc)
    layer.alpha_composite(ico_img, (ix0 + (ico_box - ico_sz) // 2, iy0 + (ico_box - ico_sz) // 2))

    tx = ix0 + ico_box + int(round(14 * k))
    f_t = _mb_font("bold", int(round(21 * k)))
    f_b = _mb_font("regular", int(round(16 * k)))
    f_tag = _mb_font("bold", int(round(12 * k)))

    title = str(it.get("title", "Pembaruan Sistem")).strip()
    body = str(it.get("body", "Data real-time berhasil disinkronkan.")).strip()
    badge = str(it.get("badge", "LIVE")).strip()

    draw.text((tx, y0 + int(round(18 * k))), title, font=f_t, fill=_rgba("#ffffff", int(255 * a)))
    draw.text((tx, y0 + int(round(48 * k))), body, font=f_b, fill=_rgba("#94a3b8", int(245 * a)))

    if badge:
        bw = int(draw.textlength(badge, font=f_tag) + 14 * k)
        bh = int(round(20 * k))
        bx = x0 + cw - bw - int(round(14 * k))
        by = y0 + int(round(16 * k))
        draw.rounded_rectangle([bx, by, bx + bw, by + bh], radius=bh // 2, fill=acc)
        draw.text((bx + int(7 * k), by + int(3 * k)), badge, font=f_tag, fill=_rgba("#090d16", int(255 * a)))

    _composite(ctx.canvas, layer)
