# -*- coding: utf-8 -*-
"""
plugins/geopolitics_v4.py - Pilar #6: Sensitivitas Batas Sengketa Geopolitik
Mendukung perspektif: indonesia | neutral | international | china | india | pakistan
"""
from __future__ import annotations
import logging
import re

import math
from typing import Any, Dict, List, Tuple
import numpy as np
logger = logging.getLogger(__name__)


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

from PIL import Image, ImageDraw

try:
    from render import register_element
except ImportError as _exc:
    logger.warning("[module_init] gagal memuat modul opsional (render): %s", _exc)
    import __main__
    register_element = getattr(__main__, "register_element")


DISPUTE_PRESETS: Dict[str, Dict[str, Any]] = {
    "natuna_utara": {
        "title": "LAUT NATUNA UTARA // ZEE & NINE-DASH LINE",
        "center": [108.5, 4.2],
        "claims": [
            {
                "id": "indonesia_zee",
                "owner": "indonesia",
                "label": "ZEE Indonesia (UNCLOS 1982)",
                "color": "#38BDF8",
                "type": "line",
                "coords": [
                    [104.9, 1.8], [105.6, 3.6], [106.8, 5.4],
                    [108.6, 6.3], [110.4, 5.2], [111.2, 3.4], [109.6, 1.9]
                ],
            },
            {
                "id": "china_nine_dash",
                "owner": "china",
                "label": "Klaim Nine-Dash Line (Tiongkok)",
                "color": "#F43F5E",
                "type": "dashed_segments",
                "segments": [
                    [[109.2, 16.5], [108.6, 14.2]],
                    [[108.5, 12.4], [108.3, 10.1]],
                    [[108.4, 8.2], [107.6, 5.9]],
                    [[107.8, 4.5], [109.5, 3.6]],
                    [[111.0, 3.9], [112.9, 5.2]],
                    [[114.2, 6.8], [115.8, 9.1]],
                ],
            },
        ],
        "notes": {
            "indonesia": "Batas ZEE Indonesia berdasarkan UNCLOS 1982; tumpang tindih klaim historis ditolak.",
            "neutral": "Wilayah sengketa yurisdiksi maritim antara ZEE Indonesia (UNCLOS) & klaim Tiongkok.",
            "international": "ZEE diakui hukum laut internasional (UNCLOS 1982); klaim Nine-Dash Line disengketakan.",
            "china": "Garis batas historis Sembilan Garis Putus menurut klaim maritim RRT.",
        },
    },
    "laut_cina_selatan": {
        "title": "SENGKETA LAUT CINA SELATAN",
        "center": [113.5, 11.5],
        "claims": [
            {
                "id": "scs_nine_dash",
                "owner": "china",
                "label": "Nine-Dash Line",
                "color": "#F43F5E",
                "type": "dashed_segments",
                "segments": [
                    [[119.5, 21.0], [118.4, 18.2]],
                    [[118.0, 16.0], [117.6, 13.2]],
                    [[116.8, 10.8], [115.5, 8.2]],
                    [[113.8, 6.2], [111.5, 4.1]],
                    [[109.5, 3.6], [107.8, 4.8]],
                    [[108.2, 7.2], [108.5, 10.5]],
                    [[108.6, 13.5], [109.0, 16.5]],
                ],
            }
        ],
        "notes": {
            "indonesia": "Sengketa multilateral Laut Cina Selatan; Indonesia menegaskan hak berdaulat di Natuna Utara.",
            "neutral": "Zona sengketa maritim multilateral (Tiongkok, Filipina, Vietnam, Malaysia, Brunei, Taiwan).",
            "international": "Putusan Arbitrase Den Haag 2016 menolak dasar hukum klaim historis Nine-Dash Line.",
            "china": "Klaim kedaulatan historis Tiongkok atas kepulauan & perairan Laut Cina Selatan.",
        },
    },
    "ambalat": {
        "title": "BLOK AMBALAT // LAUT SULAWESI",
        "center": [118.3, 3.8],
        "claims": [
            {
                "id": "ambalat_zone",
                "owner": "neutral",
                "label": "Zona Tumpang Tindih Ambalat",
                "color": "#FBBF24",
                "type": "polygon",
                "coords": [
                    [117.7, 4.15], [118.95, 4.15], [118.95, 3.35], [117.7, 3.35], [117.7, 4.15]
                ],
            }
        ],
        "notes": {
            "indonesia": "Blok Ambalat merupakan bagian landas kontinen sah NKRI berdasarkan UNCLOS 1982.",
            "neutral": "Zona sengketa batas landas kontinen antara Indonesia dan Malaysia di Laut Sulawesi.",
            "international": "Wilayah perundingan batas maritim bilateral Indonesia–Malaysia.",
        },
    },
    "kashmir": {
        "title": "WILAYAH SENGKETA KASHMIR",
        "center": [76.2, 34.5],
        "claims": [
            {
                "id": "kashmir_loc",
                "owner": "neutral",
                "label": "Line of Control (LoC)",
                "color": "#FBBF24",
                "type": "line",
                "coords": [
                    [73.8, 32.8], [74.1, 33.9], [74.8, 34.6], [75.9, 35.1], [77.0, 35.5]
                ],
            },
            {
                "id": "kashmir_region",
                "owner": "neutral",
                "label": "Zona Administrasi Terbagi",
                "color": "#F97316",
                "type": "polygon",
                "coords": [
                    [73.5, 32.5], [78.8, 32.5], [79.5, 35.8], [75.2, 36.8], [73.5, 35.2], [73.5, 32.5]
                ],
            },
        ],
        "notes": {
            "neutral": "Garis kendali de facto (LoC/LAC); wilayah dikelola terpisah oleh India, Pakistan, & Tiongkok.",
            "indonesia": "Garis kendali de facto (LoC); status final menunggu penyelesaian damai para pihak.",
            "international": "Garis kendali sementara PBB/bilateral; batas internasional belum disepakati.",
            "india": "Seluruh wilayah Jammu, Kashmir, & Ladakh diklaim sebagai bagian integral India.",
            "pakistan": "Wilayah sengketa yang menunggu plebisit sesuai resolusi Dewan Keamanan PBB.",
        },
    },
    "taiwan": {
        "title": "SELAT TAIWAN // STATUS GEOPOLITIK",
        "center": [120.8, 23.8],
        "claims": [
            {
                "id": "taiwan_median",
                "owner": "neutral",
                "label": "Garis Tengah Selat Taiwan",
                "color": "#38BDF8",
                "type": "line",
                "coords": [
                    [118.2, 22.4], [119.3, 23.8], [120.4, 25.3], [121.3, 26.2]
                ],
            }
        ],
        "notes": {
            "neutral": "Taiwan memiliki pemerintahan sendiri secara de facto; RRT mengklaimnya sebagai provinsi.",
            "indonesia": "Indonesia menganut kebijakan Satu Tiongkok dengan hubungan ekonomi non-resmi dengan Taiwan.",
            "international": "Status quo Selat Taiwan; sebagian besar negara mengakui RRT secara diplomatik.",
            "china": "Taiwan merupakan bagian tak terpisahkan dari wilayah Republik Rakyat Tiongkok.",
        },
    },
}


def _merc(lat: float) -> float:
    lat_c = max(-85.0, min(85.0, float(lat)))
    return math.degrees(math.log(math.tan(math.pi / 4.0 + math.radians(lat_c) / 2.0)))


def _ll_to_xy(cam, lon: float, lat: float) -> Tuple[float, float]:
    lon_w = float(lon) + 360.0 * round((cam.cx - float(lon)) / 360.0)
    return cam.wxy(lon_w, _merc(lat))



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

def _hex_rgb(h: str) -> Tuple[int, int, int]:
    s = str(h or "#FBBF24").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) != 6:
        return (251, 191, 36)
    return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))


def _draw_dashed_polyline(dr: ImageDraw.ImageDraw, pts: List[Tuple[float, float]], fill: Tuple[int, int, int, int], width: int, dash: float, gap: float):
    if len(pts) < 2:
        return
    for i in range(len(pts) - 1):
        x0, y0 = pts[i]
        x1, y1 = pts[i + 1]
        seg_len = math.hypot(x1 - x0, y1 - y0)
        if seg_len < 1e-3:
            continue
        ux, uy = (x1 - x0) / seg_len, (y1 - y0) / seg_len
        pos = 0.0
        while pos < seg_len:
            end_p = min(seg_len, pos + dash)
            dr.line(
                [(x0 + ux * pos, y0 + uy * pos), (x0 + ux * end_p, y0 + uy * end_p)],
                fill=fill,
                width=width,
            )
            pos += dash + gap


@register_element(
    "disputeZone",
    z_index=24,
    sfx="pop",
    doc="Menampilkan batas sengketa geopolitik & catatan perspektif resmi di layar.",
    schema={
        "preset": "natuna_utara | laut_cina_selatan | ambalat | kashmir | taiwan",
        "perspective": "indonesia | neutral | international | china | india | pakistan",
        "showNote": "true/false tampilkan kotak catatan batas wilayah di sudut layar",
        "note": "override teks catatan kustom",
    },
)
def _el_dispute_zone(R, ctx, it):
    t = ctx.t
    t0 = float(it.get("t", (getattr(ctx, "scene", None) or {}).get("start", 0.0)))
    until = float(it.get("until", ctx.send))
    if t < t0 or t >= until:
        return

    fade_in = min(1.0, max(0.0, (t - t0) / 0.45))
    fade_out = min(1.0, max(0.0, (until - t) / 0.35))
    alpha = fade_in * fade_out
    if alpha <= 0.01:
        return

    preset_key = str(it.get("preset", "natuna_utara")).lower().strip()
    spec = DISPUTE_PRESETS.get(preset_key, DISPUTE_PRESETS["natuna_utara"])
    perspective = str(it.get("perspective", "neutral")).lower().strip()

    k = R.k
    layer = Image.new("RGBA", (R.W, R.H), (0, 0, 0, 0))
    dr = ImageDraw.Draw(layer, "RGBA")

    pulse = 0.75 + 0.25 * math.sin(t * 2.0 * math.pi * 0.8)

    for cl in spec.get("claims", []):
        owner = cl.get("owner", "neutral")
        rgb = _hex_rgb(cl.get("color", "#FBBF24"))
        # Sesuaikan ketebalan/opasitas berdasarkan perspektif yang dipilih
        is_primary = (perspective == owner) or (owner == "neutral")
        line_a = int((230 if is_primary else 165) * alpha * pulse)
        fill_a = int((52 if is_primary else 28) * alpha)
        lw = max(2, int((4.2 if is_primary else 3.0) * k))

        ctype = cl.get("type", "line")
        if ctype == "polygon":
            pts = [_ll_to_xy(ctx.cam, lon, lat) for lon, lat in cl.get("coords", [])]
            if len(pts) >= 3:
                dr.polygon(pts, fill=rgb + (fill_a,))
                _draw_dashed_polyline(dr, pts, rgb + (line_a,), lw, 16 * k, 10 * k)
        elif ctype == "dashed_segments":
            for seg in cl.get("segments", []):
                pts = [_ll_to_xy(ctx.cam, lon, lat) for lon, lat in seg]
                _draw_dashed_polyline(dr, pts, rgb + (line_a,), lw, 14 * k, 9 * k)
        else:
            pts = [_ll_to_xy(ctx.cam, lon, lat) for lon, lat in cl.get("coords", [])]
            _draw_dashed_polyline(dr, pts, rgb + (line_a,), lw, 18 * k, 10 * k)

    # Catatan Sensitivitas Geopolitik di pojok kanan atas / bawah (menghindari subtitle & judul)
    if it.get("showNote", True):
        notes_map = spec.get("notes", {})
        note_txt = it.get("note") or notes_map.get(perspective) or notes_map.get("neutral", "")
        if note_txt:
            p_lbl = "PERSPECTIVE" if _detect_scene_lang(ctx, it) == "en" else "PERSPEKTIF"
            badge_title = f"{p_lbl}: {perspective.upper()} // {spec.get('title', 'BOUNDARY')}"
            font_hd = _safe_font(R, "mono_bold", max(11, int(13 * k)))
            font_bd = _safe_font(R, "sans", max(11, int(14 * k)))

            # Bungkus teks catatan agar muat rapi di kartu
            words = note_txt.split()
            lines_bd = []
            cur = ""
            max_w = int(430 * k)
            for w in words:
                cand = (cur + " " + w).strip()
                if dr.textlength(cand, font=font_bd) <= max_w:
                    cur = cand
                else:
                    if cur:
                        lines_bd.append(cur)
                    cur = w
            if cur:
                lines_bd.append(cur)

            pad_x, pad_y = int(14 * k), int(10 * k)
            box_w = int(max(dr.textlength(badge_title, font=font_hd), max((dr.textlength(ln, font=font_bd) for ln in lines_bd), default=120)) + pad_x * 2)
            box_h = int(pad_y * 2 + 20 * k + len(lines_bd) * 19 * k)

            bx = R.W - box_w - int(24 * k)
            by = int(24 * k)
            if hasattr(R, "box_overlaps") and R.box_overlaps((bx, by, bx + box_w, by + box_h), pad=4 * k):
                by = int(R.H * 0.24)
            if hasattr(R, "reserve_layout_box"):
                R.reserve_layout_box((bx, by, bx + box_w, by + box_h))

            bg_a = int(210 * alpha)
            dr.rounded_rectangle([bx, by, bx + box_w, by + box_h], radius=int(8 * k), fill=(12, 18, 28, bg_a), outline=(251, 191, 36, int(185 * alpha)), width=max(1, int(1.5 * k)))
            dr.rectangle([bx, by + int(6 * k), bx + int(4 * k), by + box_h - int(6 * k)], fill=(251, 191, 36, int(240 * alpha)))
            dr.text((bx + pad_x, by + pad_y), badge_title, font=font_hd, fill=(251, 191, 36, int(245 * alpha)))
            ty = by + pad_y + int(20 * k)
            for ln in lines_bd:
                dr.text((bx + pad_x, ty), ln, font=font_bd, fill=(235, 241, 248, int(235 * alpha)))
                ty += int(19 * k)

    _composite_layer(ctx.canvas, layer)
