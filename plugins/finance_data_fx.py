# -*- coding: utf-8 -*-
"""
plugins/finance_data_fx.py — Visual Spesialis Dokumenter Ekonomi, Bisnis & Data
===============================================================================
Elemen:
  - milestoneChart      : Grafik tren area/garis beranimasi dengan penanda peristiwa penting
  - metricDelta         : Kartu perbandingan metrik Sebelum vs Sesudah / A vs B
  - proportionalTreemap : Diagram blok proporsional untuk pangsa pasar atau alokasi anggaran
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
def _font(size: int, bold: bool = False, mono: bool = False):
    fname = "JetBrainsMono-Bold.ttf" if mono else ("Inter-Bold.ttf" if bold else "Inter-Regular.ttf")
    fallback = "mono_bold" if mono else ("sans_bold" if bold else "sans")
    fpath = os.path.join(_ROOT, "assets", "fonts", fname)
    try:
        if os.path.isfile(fpath):
            return ImageFont.truetype(fpath, max(10, int(size)))
    except Exception as _exc:
        logger.warning("[_font] gagal memuat font: %s", _exc)
    return get_font(fallback, max(10, int(size)))


@register_element(
    "milestoneChart",
    z_index=70,
    sfx="data",
    doc="Grafik garis/area beranimasi dengan pin peristiwa penting pada titik data.",
    schema={
        "title": "judul grafik",
        "unit": "satuan nilai (mis. %, Miliar USD)",
        "labels": "list label sumbu X",
        "values": "list nilai numerik",
        "milestones": "list dict {index, label}",
        "pos": "[fx, fy] posisi pusat",
        "accent": "warna garis utama (#F59E0B)",
    },
)
def _handle_milestone_chart(R, ctx, it):
    t0 = get_t(it, 0.0)
    until = get_until(it, t0 + 7.0)
    alpha = env(ctx.t, t0, until, fin=it.get("fade_in", 0.4), fout=it.get("fade_out", 0.4))
    if alpha <= 0.0:
        return

    W, H, k = R.W, R.H, R.k
    accent = col(it.get("accent", "#F59E0B"))
    labels = [str(x) for x in (it.get("labels") or ["2019", "2020", "2021", "2022", "2023", "2024"])]
    values = [float(v) for v in (it.get("values") or [42, 38, 55, 74, 89, 112])]
    n = min(len(labels), len(values))
    if n < 2:
        return
    labels, values = labels[:n], values[:n]
    milestones = {int(m.get("index", -1)): str(m.get("label", "")) for m in (it.get("milestones") or []) if isinstance(m, dict)}

    cw = int((680 if not R.portrait else 860) * k)
    ch = int(340 * k)
    cx = int(float(it.get("pos", [0.5, 0.52])[0]) * W)
    cy = int(float(it.get("pos", [0.5, 0.52])[1]) * H)
    x0, y0 = cx - cw // 2, cy - ch // 2

    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    d.rounded_rectangle([x0, y0, x0 + cw, y0 + ch], radius=int(12 * k), fill=(15, 20, 30, int(238 * alpha)), outline=(75, 90, 115, int(170 * alpha)), width=2)

    title = str(it.get("title", "Tren Indikator Utama"))
    unit = str(it.get("unit", ""))
    f_title = _font(int(20 * k), bold=True)
    f_unit = _font(int(13 * k), mono=True)
    d.text((x0 + int(24 * k), y0 + int(18 * k)), title, font=f_title, fill=(245, 248, 252, int(250 * alpha)))
    if unit:
        d.text((x0 + cw - int(24 * k), y0 + int(22 * k)), unit.upper(), font=f_unit, fill=accent + (int(240 * alpha),), anchor="ra")

    px0, py0 = x0 + int(48 * k), y0 + int(68 * k)
    px1, py1 = x0 + cw - int(36 * k), y0 + ch - int(48 * k)
    vmin, vmax = min(values), max(values)
    if abs(vmax - vmin) < 1e-6:
        vmax = vmin + 1.0
    pad_v = (vmax - vmin) * 0.15
    lo, hi = vmin - pad_v, vmax + pad_v

    # Grid horizontal
    f_ax = _font(int(12 * k), mono=True)
    for g in range(4):
        gy = int(lerp(py1, py0, g / 3.0))
        d.line([(px0, gy), (px1, gy)], fill=(45, 56, 74, int(160 * alpha)), width=1)

    pts = []
    for i, val in enumerate(values):
        fx = px0 + int((px1 - px0) * (i / (n - 1)))
        fy = py1 - int((py1 - py0) * ((val - lo) / (hi - lo)))
        pts.append((fx, fy))

    reveal = ease_out(clamp01((ctx.t - t0) / 1.4))
    vis_f = reveal * (n - 1)
    vis_idx = int(vis_f)
    rem = vis_f - vis_idx
    drawn_pts = pts[:vis_idx + 1]
    if vis_idx + 1 < n and rem > 0.01:
        nx = int(lerp(pts[vis_idx][0], pts[vis_idx + 1][0], rem))
        ny = int(lerp(pts[vis_idx][1], pts[vis_idx + 1][1], rem))
        drawn_pts.append((nx, ny))

    if len(drawn_pts) >= 2:
        poly = [(drawn_pts[0][0], py1)] + drawn_pts + [(drawn_pts[-1][0], py1)]
        d.polygon(poly, fill=accent + (int(45 * alpha),))
        d.line(drawn_pts, fill=accent + (int(255 * alpha),), width=max(3, int(4 * k)))

    for i, (px, py) in enumerate(pts):
        d.text((px, py1 + int(18 * k)), labels[i][:8], font=f_ax, fill=(175, 190, 210, int(220 * alpha)), anchor="mm")
        if i <= vis_idx:
            r_pt = max(4, int(5.5 * k))
            d.ellipse([px - r_pt, py - r_pt, px + r_pt, py + r_pt], fill=(255, 255, 255, int(250 * alpha)), outline=accent + (int(255 * alpha),), width=2)
            if i in milestones and milestones[i]:
                m_lbl = milestones[i][:22]
                d.line([(px, py - r_pt), (px, py - int(28 * k))], fill=(248, 113, 113, int(240 * alpha)), width=2)
                bw = int(max(70 * k, len(m_lbl) * 8.5 * k))
                d.rounded_rectangle([px - bw // 2, py - int(50 * k), px + bw // 2, py - int(28 * k)], radius=int(5 * k), fill=(239, 68, 68, int(240 * alpha)))
                d.text((px, py - int(39 * k)), m_lbl, font=f_ax, fill=(255, 255, 255, int(255 * alpha)), anchor="mm")

    ctx.canvas.paste(overlay, (0, 0), overlay)


@register_element(
    "metricDelta",
    z_index=74,
    sfx="data",
    doc="Kartu perbandingan kuantitatif Sebelum vs Sesudah atau A vs B.",
    schema={
        "title": "judul perbandingan",
        "before_label": "label kondisi awal",
        "before_value": "nilai awal (mis. $1.2B)",
        "after_label": "label kondisi akhir",
        "after_value": "nilai akhir (mis. $4.8B)",
        "delta": "badge perubahan (mis. +300%)",
        "pos": "[fx, fy] posisi pusat",
        "accent": "warna aksen (#22C55E)",
    },
)
def _handle_metric_delta(R, ctx, it):
    t0 = get_t(it, 0.0)
    until = get_until(it, t0 + 6.0)
    alpha = env(ctx.t, t0, until, fin=it.get("fade_in", 0.35), fout=it.get("fade_out", 0.35))
    if alpha <= 0.0:
        return

    W, H, k = R.W, R.H, R.k
    p = ease_out(clamp01((ctx.t - t0) / 0.5))
    accent = col(it.get("accent", "#22C55E"))

    cw = int((560 if not R.portrait else 760) * k)
    ch = int(200 * k)
    cx = int(float(it.get("pos", [0.5, 0.5])[0]) * W)
    cy = int(float(it.get("pos", [0.5, 0.5])[1]) * H)
    x0, y0 = cx - cw // 2, cy - ch // 2

    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    d.rounded_rectangle([x0, y0, x0 + cw, y0 + ch], radius=int(12 * k), fill=(16, 22, 34, int(242 * alpha * p)), outline=(80, 95, 120, int(180 * alpha * p)), width=2)

    f_title = _font(int(16 * k), bold=True)
    d.text((cx, y0 + int(22 * k)), str(it.get("title", "PERBANDINGAN METRIK")).upper(), font=f_title, fill=(180, 195, 215, int(235 * alpha * p)), anchor="mm")

    f_sub = _font(int(14 * k), bold=False)
    f_val = _font(int(36 * k), bold=True, mono=True)
    left_x = x0 + int(cw * 0.25)
    right_x = x0 + int(cw * 0.75)

    d.text((left_x, y0 + int(66 * k)), str(it.get("before_label", "SEBELUM")), font=f_sub, fill=(160, 175, 195, int(225 * alpha * p)), anchor="mm")
    d.text((left_x, y0 + int(112 * k)), str(it.get("before_value", "100")), font=f_val, fill=(225, 232, 240, int(245 * alpha * p)), anchor="mm")

    d.text((right_x, y0 + int(66 * k)), str(it.get("after_label", "SESUDAH")), font=f_sub, fill=accent + (int(240 * alpha * p),), anchor="mm")
    d.text((right_x, y0 + int(112 * k)), str(it.get("after_value", "240")), font=f_val, fill=accent + (int(255 * alpha * p),), anchor="mm")

    delta = str(it.get("delta", "+140%"))
    f_del = _font(int(15 * k), bold=True, mono=True)
    bw = int(max(86 * k, len(delta) * 11 * k))
    d.rounded_rectangle([cx - bw // 2, y0 + int(94 * k), cx + bw // 2, y0 + int(128 * k)], radius=int(16 * k), fill=accent + (int(235 * alpha * p),))
    d.text((cx, y0 + int(111 * k)), delta, font=f_del, fill=(10, 16, 24, int(255 * alpha * p)), anchor="mm")

    ctx.canvas.paste(overlay, (0, 0), overlay)


@register_element(
    "proportionalTreemap",
    z_index=69,
    sfx="data",
    doc="Diagram blok proporsional untuk komposisi anggaran, pangsa pasar, atau sumber daya.",
    schema={
        "title": "judul komposisi",
        "items": "list dict {label, value, color}",
        "pos": "[fx, fy] posisi pusat",
    },
)
def _handle_proportional_treemap(R, ctx, it):
    t0 = get_t(it, 0.0)
    until = get_until(it, t0 + 6.5)
    alpha = env(ctx.t, t0, until, fin=it.get("fade_in", 0.4), fout=it.get("fade_out", 0.4))
    if alpha <= 0.0:
        return

    W, H, k = R.W, R.H, R.k
    p = ease_out(clamp01((ctx.t - t0) / 0.7))
    palette = ["#38BDF8", "#F59E0B", "#10B981", "#A855F7", "#F43F5E", "#64748B"]
    raw_items = it.get("items") or [
        {"label": "Sektor Utama", "value": 52},
        {"label": "Infrastruktur", "value": 28},
        {"label": "Riset & Inovasi", "value": 20},
    ]
    items = [x for x in raw_items if float(x.get("value", 0)) > 0][:6]
    total = sum(float(x["value"]) for x in items) or 1.0

    cw = int((640 if not R.portrait else 840) * k)
    ch = int(280 * k)
    cx = int(float(it.get("pos", [0.5, 0.52])[0]) * W)
    cy = int(float(it.get("pos", [0.5, 0.52])[1]) * H)
    x0, y0 = cx - cw // 2, cy - ch // 2

    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    d.rounded_rectangle([x0, y0, x0 + cw, y0 + ch], radius=int(12 * k), fill=(15, 20, 30, int(235 * alpha)), outline=(75, 90, 115, int(160 * alpha)), width=2)

    f_title = _font(int(19 * k), bold=True)
    d.text((x0 + int(20 * k), y0 + int(16 * k)), str(it.get("title", "Distribusi Proporsional")), font=f_title, fill=(245, 248, 252, int(248 * alpha)))

    bx0, by0 = x0 + int(20 * k), y0 + int(52 * k)
    bx1, by1 = x0 + cw - int(20 * k), y0 + ch - int(20 * k)
    cur_x, cur_y = bx0, by0
    rem_w, rem_h = bx1 - bx0, by1 - by0
    rem_val = total

    f_lbl = _font(int(15 * k), bold=True)
    f_pct = _font(int(13 * k), mono=True)

    for i, item in enumerate(items):
        val = float(item["value"])
        share = val / max(1e-6, rem_val)
        c = col(item.get("color")) if item.get("color") else col(palette[i % len(palette)])
        if rem_w >= rem_h:
            bw = int(rem_w * share) if i < len(items) - 1 else rem_w
            rx0, ry0, rx1, ry1 = cur_x, cur_y, cur_x + bw, cur_y + rem_h
            cur_x += bw
            rem_w -= bw
        else:
            bh = int(rem_h * share) if i < len(items) - 1 else rem_h
            rx0, ry0, rx1, ry1 = cur_x, cur_y, cur_x + rem_w, cur_y + bh
            cur_y += bh
            rem_h -= bh
        rem_val -= val

        pad = int(3 * k)
        if rx1 - rx0 > pad * 2 and ry1 - ry0 > pad * 2:
            d.rounded_rectangle([rx0 + pad, ry0 + pad, rx1 - pad, ry1 - pad], radius=int(8 * k), fill=c + (int(215 * alpha * p),))
            if (rx1 - rx0) > int(75 * k) and (ry1 - ry0) > int(46 * k):
                pct = int(round((val / total) * 100))
                d.text((rx0 + int(12 * k), ry0 + int(10 * k)), str(item.get("label", ""))[:18], font=f_lbl, fill=(12, 18, 28, int(250 * alpha * p)))
                d.text((rx0 + int(12 * k), ry0 + int(32 * k)), f"{pct}%", font=f_pct, fill=(12, 18, 28, int(230 * alpha * p)))

    ctx.canvas.paste(overlay, (0, 0), overlay)
