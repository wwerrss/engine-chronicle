from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PIL import Image, ImageDraw, ImageFilter

from graphics.typography_engine import load_paired_font
from maps.cinema_globe import _sample_great_circle, project_point_cinema

TACTICAL_PALETTES: Dict[str, Dict[str, Tuple[int, int, int]]] = {
    "conflict": {
        "accent": (229, 9, 20),     # #E50914 Netflix Red
        "core": (255, 92, 92),
        "glow": (229, 9, 20),
    },
    "economy": {
        "accent": (245, 158, 11),   # #F59E0B Gold
        "core": (254, 219, 118),
        "glow": (245, 158, 11),
    },
    "maritime": {
        "accent": (56, 189, 248),   # #38BDF8 Cyan
        "core": (148, 228, 255),
        "glow": (56, 189, 248),
    },
}


def expo_out(t: float) -> float:
    """Kurva gerak Expo Out ala dokumenter Netflix (cepat di awal, mendarat sangat halus)."""
    t = max(0.0, min(1.0, float(t)))
    if t <= 0.0:
        return 0.0
    if t >= 1.0:
        return 1.0
    return 1.0 - (2.0 ** (-10.0 * t))


def _resolve_palette(category: str) -> Dict[str, Tuple[int, int, int]]:
    low = str(category or "economy").strip().lower()
    if low in ("conflict", "red", "alert", "military"):
        return TACTICAL_PALETTES["conflict"]
    if low in ("maritime", "cyan", "sea", "naval", "ally"):
        return TACTICAL_PALETTES["maritime"]
    return TACTICAL_PALETTES["economy"]


def _draw_dashed_polyline(
    draw: ImageDraw.ImageDraw,
    pts: List[Tuple[float, float]],
    fill: Tuple[int, int, int, int],
    width: int,
    dash_px: float = 14.0,
    gap_px: float = 8.0,
) -> None:
    if len(pts) < 2:
        return
    drawing = True
    rem = dash_px
    for i in range(len(pts) - 1):
        x0, y0 = pts[i]
        x1, y1 = pts[i + 1]
        dx, dy = x1 - x0, y1 - y0
        seg_len = math.hypot(dx, dy)
        if seg_len < 1e-4:
            continue
        ux, uy = dx / seg_len, dy / seg_len
        pos = 0.0
        while pos < seg_len:
            step = min(rem, seg_len - pos)
            sx0, sy0 = x0 + ux * pos, y0 + uy * pos
            sx1, sy1 = x0 + ux * (pos + step), y0 + uy * (pos + step)
            if drawing:
                draw.line([(sx0, sy0), (sx1, sy1)], fill=fill, width=width)
            pos += step
            rem -= step
            if rem <= 1e-3:
                drawing = not drawing
                rem = dash_px if drawing else gap_px


def _draw_chevron_arrowhead(
    draw: ImageDraw.ImageDraw,
    tip: Tuple[float, float],
    prev: Tuple[float, float],
    size: float,
    fill: Tuple[int, int, int, int],
) -> None:
    dx = tip[0] - prev[0]
    dy = tip[1] - prev[1]
    ang = math.atan2(dy, dx)
    ca, sa = math.cos(ang), math.sin(ang)
    px, py = -sa, ca  # normal tegak lurus

    back_x = tip[0] - ca * size
    back_y = tip[1] - sa * size
    notch_x = tip[0] - ca * (size * 0.62)
    notch_y = tip[1] - sa * (size * 0.62)
    half_w = size * 0.56

    poly = [
        tip,
        (back_x + px * half_w, back_y + py * half_w),
        (notch_x, notch_y),
        (back_x - px * half_w, back_y - py * half_w),
    ]
    draw.polygon(poly, fill=fill)


def render_tactical_arrows(
    img: Image.Image,
    routes: Sequence[Dict[str, Any]],
    cam: Any,
    progress: float = 1.0,
    tilt_deg: Optional[float] = None,
    use_easing: bool = True,
) -> Image.Image:
    """
    Merender Animasi Panah Taktis 3D:
    - Elevasi lengkung di sumbu Z + bayangan di permukaan peta (ground shadow)
    - Trim-path dengan easing Expo Out
    - Outer glow tipis + garis inti (solid atau dashed) + kepala panah chevron
    """
    if not routes:
        return img

    w, h = img.size
    scale = max(0.5, w / 1280.0)
    eff_tilt = float(tilt_deg if tilt_deg is not None else getattr(cam, "tilt_deg", 0.0))

    shadow_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    glow_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    core_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d_sh = ImageDraw.Draw(shadow_layer)
    d_gl = ImageDraw.Draw(glow_layer)
    d_co = ImageDraw.Draw(core_layer)

    for rt in routes:
        wps = rt.get("waypoints", [])
        if len(wps) < 2:
            continue

        delay = float(rt.get("delay", 0.0))
        local_p = max(0.0, min(1.0, (float(progress) - delay) / max(0.15, 1.0 - delay)))
        eased_p = expo_out(local_p) if use_easing else local_p
        if eased_p <= 0.01:
            continue

        pal = _resolve_palette(str(rt.get("category", rt.get("color", "economy"))))
        dashed = bool(rt.get("dashed", False))
        arc_height = float(rt.get("arc_height", 0.055 if eff_tilt > 8.0 else 0.015))
        lw_core = max(2, int(round(float(rt.get("width", 4.5)) * scale)))
        lw_glow = max(6, int(round(lw_core * 2.4)))

        dense: List[Tuple[float, float]] = []
        for i in range(len(wps) - 1):
            seg = _sample_great_circle(
                (float(wps[i][0]), float(wps[i][1])),
                (float(wps[i + 1][0]), float(wps[i + 1][1])),
                steps=28,
            )
            dense.extend(seg[:-1] if i < len(wps) - 2 else seg)

        total_n = len(dense)
        n_cut = max(2, int(round(total_n * eased_p)))
        ground_pts: List[Tuple[float, float]] = []
        lifted_pts: List[Tuple[float, float]] = []

        for idx in range(n_cut):
            lon, lat = dense[idx]
            frac = idx / float(max(1, total_n - 1))
            z_lift = arc_height * math.sin(math.pi * frac)
            gx, gy, gvis = project_point_cinema(lon, lat, cam, w, h, tilt_deg=eff_tilt, z_lift=0.0)
            lx, ly, lvis = project_point_cinema(lon, lat, cam, w, h, tilt_deg=eff_tilt, z_lift=z_lift)
            if gvis and lvis:
                ground_pts.append((gx, gy))
                lifted_pts.append((lx, ly))

        if len(lifted_pts) < 2:
            continue

        # 1. Bayangan lembut di permukaan peta (menegaskan elevasi 3D)
        if arc_height > 0.005:
            d_sh.line(ground_pts, fill=(2, 4, 8, 125), width=max(3, int(lw_core * 1.4)), joint="curve")

        # 2. Outer Glow (25-35% visual intensity setelah blur)
        d_gl.line(lifted_pts, fill=(*pal["glow"], 145), width=lw_glow, joint="curve")

        # 3. Garis Inti (solid atau putus-putus untuk jalur logistik/maritim)
        if dashed:
            _draw_dashed_polyline(
                d_co,
                lifted_pts,
                fill=(*pal["core"], 248),
                width=lw_core,
                dash_px=13.0 * scale,
                gap_px=7.5 * scale,
            )
        else:
            d_co.line(lifted_pts, fill=(*pal["core"], 248), width=lw_core, joint="curve")

        # 4. Origin anchor dot + Oriented Chevron Arrowhead
        x0, y0 = lifted_pts[0]
        r0 = max(3.0, 4.2 * scale)
        d_co.ellipse([x0 - r0, y0 - r0, x0 + r0, y0 + r0], fill=(*pal["core"], 255))

        tip = lifted_pts[-1]
        prev = lifted_pts[max(0, len(lifted_pts) - 4)]
        head_sz = max(10.0, 15.0 * scale)
        _draw_chevron_arrowhead(d_gl, tip, prev, size=head_sz * 1.18, fill=(*pal["glow"], 180))
        _draw_chevron_arrowhead(d_co, tip, prev, size=head_sz, fill=(*pal["core"], 255))

    shadow_blur = shadow_layer.filter(ImageFilter.GaussianBlur(radius=max(2.5, 5.0 * scale)))
    glow_blur = glow_layer.filter(ImageFilter.GaussianBlur(radius=max(3.0, 6.0 * scale)))
    comp = Image.alpha_composite(img.convert("RGBA"), shadow_blur)
    comp = Image.alpha_composite(comp, glow_blur)
    comp = Image.alpha_composite(comp, core_layer)
    return comp.convert("RGB")


def _draw_tracked_plain(
    draw: ImageDraw.ImageDraw,
    pos: Tuple[float, float],
    text: str,
    font: Any,
    fill: Tuple[int, int, int, int],
    tracking: float = 0.0,
) -> None:
    x, y = pos
    for ch in text:
        draw.text((x, y), ch, font=font, fill=fill)
        bbox = draw.textbbox((0, 0), ch, font=font)
        x += (bbox[2] - bbox[0]) + tracking


def render_callout_cards(
    img: Image.Image,
    cards: Sequence[Dict[str, Any]],
    cam: Any,
    anim_t: float = 1.0,
    tilt_deg: Optional[float] = None,
) -> Image.Image:
    """
    Merender Callout Card bergaya Netflix Geopolitical:
    1. Anchor dot + radar pulse di koordinat permukaan peta
    2. Elbow leader line siku ke arah kartu
    3. Kartu auto-orient tegak lurus (frosted glass blur + 3px bilah aksen kiri + tipografi intelijen)
    """
    if not cards:
        return img

    w, h = img.size
    scale = max(0.5, w / 1280.0)
    eff_tilt = float(tilt_deg if tilt_deg is not None else getattr(cam, "tilt_deg", 0.0))

    base_rgba = img.convert("RGBA")
    ui_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(ui_layer)

    f_kicker = load_paired_font("mono_bold", size=max(9, int(11 * scale)), pairing_name="johnny_harris_map")
    f_title = load_paired_font("display_bold", size=max(12, int(16 * scale)), pairing_name="johnny_harris_map")
    f_body = load_paired_font("body_regular", size=max(10, int(13 * scale)), pairing_name="johnny_harris_map")

    for idx, cd in enumerate(cards):
        delay = float(cd.get("delay", idx * 0.14))
        t_loc = max(0.0, min(1.0, (float(anim_t) - delay) / max(0.25, 1.0 - delay)))
        if t_loc <= 0.01:
            continue

        ax, ay, vis = project_point_cinema(float(cd["lon"]), float(cd["lat"]), cam, w, h, tilt_deg=eff_tilt, z_lift=0.0)
        if not vis or not (-20 <= ax <= w + 20 and -20 <= ay <= h + 20):
            continue

        pal = _resolve_palette(str(cd.get("category", "conflict")))
        accent = pal["accent"]

        # ---- Tahap 1 (0.00 - 0.35): Anchor Dot + Pulse ----
        p_dot = expo_out(min(1.0, t_loc / 0.32))
        r_core = max(2.8, 4.2 * scale * p_dot)
        pulse_r = (7.0 + 13.0 * ((t_loc * 1.4) % 1.0)) * scale
        pulse_a = int(190 * (1.0 - ((t_loc * 1.4) % 1.0)) * p_dot)

        draw.ellipse([ax - pulse_r, ay - pulse_r, ax + pulse_r, ay + pulse_r], outline=(*accent, pulse_a), width=max(1, int(1.6 * scale)))
        draw.ellipse([ax - r_core * 1.7, ay - r_core * 1.7, ax + r_core * 1.7, ay + r_core * 1.7], fill=(11, 18, 32, 220), outline=(*accent, 235), width=max(1, int(1.5 * scale)))
        draw.ellipse([ax - r_core, ay - r_core, ax + r_core, ay + r_core], fill=(*pal["core"], 255))

        # Hitung posisi kartu auto-orient
        ox, oy = cd.get("offset", (90, -105))
        card_w = int(round(float(cd.get("width", 260)) * scale))
        body_raw = cd.get("body", [])
        body_lines = [body_raw] if isinstance(body_raw, str) else list(body_raw)
        card_h = int(round((54 + len(body_lines) * 18) * scale))

        cx0 = int(round(ax + ox * scale - (card_w if ox < 0 else 0)))
        cy0 = int(round(ay + oy * scale - card_h * 0.5))
        cx0 = max(14, min(w - card_w - 14, cx0))
        cy0 = max(14, min(h - card_h - 14, cy0))
        cx1, cy1 = cx0 + card_w, cy0 + card_h

        # Titik sambung elbow leader line ke sisi terdekat kartu
        attach_x = float(cx0 if ax < cx0 else (cx1 if ax > cx1 else (cx0 + cx1) * 0.5))
        attach_y = float(cy0 + card_h * 0.5)
        elbow_x = ax + (attach_x - ax) * 0.45
        elbow_y = attach_y

        # ---- Tahap 2 (0.22 - 0.58): Elbow Leader Line ----
        if t_loc > 0.20:
            p_line = expo_out(min(1.0, (t_loc - 0.20) / 0.36))
            d1 = math.hypot(elbow_x - ax, elbow_y - ay)
            d2 = math.hypot(attach_x - elbow_x, attach_y - elbow_y)
            tot = max(1e-4, d1 + d2)
            cur = tot * p_line
            lw = max(1, int(round(1.6 * scale)))
            line_col = (203, 213, 225, 215)
            if cur <= d1:
                f1 = cur / max(1e-4, d1)
                ex = ax + (elbow_x - ax) * f1
                ey = ay + (elbow_y - ay) * f1
                draw.line([(ax, ay), (ex, ey)], fill=line_col, width=lw)
            else:
                f2 = (cur - d1) / max(1e-4, d2)
                ex = elbow_x + (attach_x - elbow_x) * f2
                ey = elbow_y + (attach_y - elbow_y) * f2
                draw.line([(ax, ay), (elbow_x, elbow_y), (ex, ey)], fill=line_col, width=lw)

        # ---- Tahap 3 (0.48 - 1.00): Frosted-Glass Callout Card Reveal ----
        if t_loc > 0.48:
            p_card = expo_out(min(1.0, (t_loc - 0.48) / 0.48))
            rev_w = max(4, int(round(card_w * p_card)))
            rx0 = cx0 if ox >= 0 else (cx1 - rev_w)
            rx1 = rx0 + rev_w

            # Backdrop blur nyata dari area peta di belakang kartu
            crop_bg = base_rgba.crop((rx0, cy0, rx1, cy1)).filter(ImageFilter.GaussianBlur(radius=max(4.0, 8.0 * scale)))
            tint = Image.new("RGBA", crop_bg.size, (14, 21, 34, int(218 * p_card)))
            frosted = Image.alpha_composite(crop_bg, tint)

            # Render konten kartu pada kanvas kartu penuh lalu crop sesuai mask reveal
            card_img = Image.new("RGBA", (card_w, card_h), (0, 0, 0, 0))
            cdraw = ImageDraw.Draw(card_img)

            # Border tipis 1px (#334155) + bilah aksen vertikal 4px di kiri
            bar_w = max(3, int(round(4.0 * scale)))
            cdraw.rectangle([0, 0, card_w - 1, card_h - 1], outline=(71, 85, 105, int(215 * p_card)), width=1)
            cdraw.rectangle([0, 0, bar_w, card_h], fill=(*accent, int(255 * p_card)))

            pad_x = bar_w + int(11 * scale)
            kicker = str(cd.get("kicker", "INTEL BRIEF")).upper()
            title = str(cd.get("title", "TARGET")).upper()

            _draw_tracked_plain(cdraw, (pad_x, int(9 * scale)), kicker, f_kicker, (*pal["core"], int(235 * p_card)), tracking=1.4 * scale)
            _draw_tracked_plain(cdraw, (pad_x, int(25 * scale)), title, f_title, (248, 250, 252, int(250 * p_card)), tracking=1.6 * scale)

            # Garis pemisah tipis
            div_y = int(46 * scale)
            cdraw.line([(pad_x, div_y), (card_w - int(10 * scale), div_y)], fill=(51, 65, 85, int(170 * p_card)), width=1)

            by = div_y + int(6 * scale)
            for bline in body_lines:
                cdraw.text((pad_x, by), str(bline), font=f_body, fill=(203, 213, 225, int(235 * p_card)))
                by += int(17 * scale)

            if ox >= 0:
                card_crop = card_img.crop((0, 0, rev_w, card_h))
            else:
                card_crop = card_img.crop((card_w - rev_w, 0, card_w, card_h))

            final_card = Image.alpha_composite(frosted, card_crop)
            ui_layer.paste(final_card, (rx0, cy0))

    return Image.alpha_composite(base_rgba, ui_layer).convert("RGB")
