# -*- coding: utf-8 -*-
"""
plugins/investigative_data_fx.py — Elemen Investigasi P1 (actorGraph, dataTable, stackedChart)
===============================================================================================
Elemen bergaya Vox/NYT dengan tipografi mobile-safe (>=26px @ 1080p) mengikuti Style Bible:
  - actorGraph   : Diagram hubungan antar-aktor / institusi / rantai komando dengan panah animasi
  - dataTable    : Tabel data investigatif dengan animasi baris & sorotan baris kunci
  - stackedChart : Grafik batang bertumpuk (stacked bar) horizontal/vertikal dengan legenda jelas
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Tuple

from PIL import Image, ImageDraw

from core.style_bible import get_style_theme, hex_to_rgb, resolve_style_font
from easing import clamp01, lerp

def ease_out_cubic(x: float) -> float:
    x = clamp01(x); return 1.0 - (1.0 - x) ** 3

def ease_out_quart(x: float) -> float:
    x = clamp01(x); return 1.0 - (1.0 - x) ** 4

def ease_in_out_cubic(x: float) -> float:
    x = clamp01(x); return 4*x*x*x if x < 0.5 else 1.0 - ((-2*x + 2) ** 3) / 2.0


try:
    from renderer import ELEMENT_REGISTRY, register_element
except Exception:
    ELEMENT_REGISTRY = {}
    def register_element(name: str, **kwargs):  # type: ignore
        def _dec(fn):
            ELEMENT_REGISTRY[name] = fn
            return fn
        return _dec


def _safe_register(name: str, **kwargs):
    def _dec(fn):
        if name in ELEMENT_REGISTRY and not kwargs.get("replace", False):
            return fn
        return register_element(name, **kwargs)(fn)
    return _dec


def _alpha_io(t: float, t0: float, until: float, fi: float = 0.40, fo: float = 0.30) -> float:
    a = 1.0
    if t - t0 < fi:
        a = min(a, ease_out_cubic(clamp01((t - t0) / max(0.05, fi))))
    if until - t < fo:
        a = min(a, clamp01((until - t) / max(0.05, fo)))
    return a


@_safe_register(
    "actorGraph",
    z_index=52,
    sfx="pop",
    doc="Diagram hubungan antar-aktor/institusi/aliran dana bergaya Vox dengan node berbayangan dan panah animasi.",
    schema={
        "title": "judul diagram di bagian atas",
        "subtitle": "subjudul singkat (opsional)",
        "nodes": "[{id, label, role, pos:[fx,fy], color, active}] daftar simpul (pos dalam 0.12..0.88)",
        "edges": "[{from, to, label, color, t, dashed}] daftar panah antar-simpul",
        "source": "sumber data (opsional)",
    },
)
def _el_actor_graph(R, ctx, it):
    t = float(ctx.t)
    t0 = float(it.get("t", ctx.scene.get("start", 0.0)))
    until = float(it.get("until", ctx.send))
    if t < t0 or t >= until:
        return
    a = _alpha_io(t, t0, until)
    if a <= 0.01:
        return

    W, H, k = R.W, R.H, float(getattr(R, "k", 1.0))
    th = get_style_theme(R.meta.get("theme"))
    accent = hex_to_rgb(it.get("accent", th["accent"]))
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dr = ImageDraw.Draw(layer, "RGBA")

    # Header
    title = str(it.get("title") or "").strip()
    sub = str(it.get("subtitle") or "").strip()
    if title:
        ft = resolve_style_font("serif_bold", int(52 * k))
        dr.text((int(120 * k), int(84 * k)), title, font=ft, fill=(241, 245, 249, int(255 * a)))
        dr.rectangle([int(120 * k), int(146 * k), int(280 * k), int(152 * k)], fill=accent + (int(240 * a),))
    if sub:
        fs = resolve_style_font("sans", int(26 * k))
        dr.text((int(120 * k), int(162 * k)), sub, font=fs, fill=(169, 184, 203, int(240 * a)))

    nodes = it.get("nodes") or []
    edges = it.get("edges") or []
    node_map: Dict[str, Tuple[float, float, int, int]] = {}

    f_lbl = resolve_style_font("sans_bold", int(32 * k))
    f_role = resolve_style_font("mono_bold", int(23 * k))
    f_edge = resolve_style_font("sans_bold", int(25 * k))

    # Precompute node geometry
    node_boxes = []
    for idx, nd in enumerate(nodes):
        if not isinstance(nd, dict):
            continue
        nid = str(nd.get("id") or idx)
        pos = nd.get("pos") or [0.5, 0.5]
        cx, cy = float(pos[0]) * W, float(pos[1]) * H
        lbl = str(nd.get("label") or nid)
        role = str(nd.get("role") or "").upper()
        bw = max(int(270 * k), int(max(dr.textlength(lbl, font=f_lbl), dr.textlength(role, font=f_role)) + 56 * k))
        bh = int((104 if role else 74) * k)
        node_map[nid] = (cx, cy, bw, bh)
        node_boxes.append((idx, nid, nd, cx, cy, bw, bh))

    # Draw animated edges first (under nodes)
    for eidx, ed in enumerate(edges):
        if not isinstance(ed, dict):
            continue
        src_id, dst_id = str(ed.get("from", "")), str(ed.get("to", ""))
        if src_id not in node_map or dst_id not in node_map:
            continue
        et0 = float(ed.get("t", t0 + 0.45 + eidx * 0.30))
        ep = ease_out_quart(clamp01((t - et0) / 0.55))
        if ep <= 0.01:
            continue
        x1, y1, _, _ = node_map[src_id]
        x2, y2, w2, h2 = node_map[dst_id]
        dx, dy = x2 - x1, y2 - y1
        dist = max(1.0, math.hypot(dx, dy))
        ux, uy = dx / dist, dy / dist
        # Stop arrow cleanly at target box perimeter
        trim = min(dist * 0.42, max(w2, h2) * 0.48)
        ex = lerp(x1, x2 - ux * trim, ep)
        ey = lerp(y1, y2 - uy * trim, ep)
        ecol = hex_to_rgb(ed.get("color", th["accent"]), accent)
        lw = max(3, int(round(4.5 * k)))
        dr.line([(x1, y1), (ex, ey)], fill=ecol + (int(230 * a),), width=lw)
        # Arrowhead
        if ep > 0.25:
            ah = 16 * k
            ang = math.atan2(dy, dx)
            p1 = (ex - ah * math.cos(ang - 0.45), ey - ah * math.sin(ang - 0.45))
            p2 = (ex - ah * math.cos(ang + 0.45), ey - ah * math.sin(ang + 0.45))
            dr.polygon([(ex, ey), p1, p2], fill=ecol + (int(245 * a),))
        elbl = str(ed.get("label") or "").strip()
        if elbl and ep > 0.55:
            lf = float(ed.get("label_frac", 0.50))
            mx, my = lerp(x1, x2, lf), lerp(y1, y2, lf) + int(float(ed.get("label_dy", -24)) * k)
            tw = dr.textlength(elbl, font=f_edge)
            dr.rounded_rectangle([mx - tw * 0.5 - 12 * k, my - 18 * k, mx + tw * 0.5 + 12 * k, my + 18 * k],
                                 radius=6, fill=(14, 22, 33, int(235 * a)), outline=ecol + (int(160 * a),), width=1)
            dr.text((mx, my), elbl, font=f_edge, fill=(241, 245, 249, int(250 * a)), anchor="mm")

    # Draw nodes
    for idx, nid, nd, cx, cy, bw, bh in node_boxes:
        nt0 = float(nd.get("t", t0 + idx * 0.16))
        np_ = ease_out_cubic(clamp01((t - nt0) / 0.40))
        if np_ <= 0.01:
            continue
        na = a * np_
        ncol = hex_to_rgb(nd.get("color", th["accent"]), accent)
        active = bool(nd.get("active", False))
        x0, y0 = cx - bw * 0.5, cy - bh * 0.5 + (1.0 - np_) * 18 * k
        # Drop shadow
        dr.rounded_rectangle([x0 + 8 * k, y0 + 10 * k, x0 + bw + 8 * k, y0 + bh + 10 * k],
                             radius=int(12 * k), fill=(0, 0, 0, int(130 * na)))
        bg_c = (28, 42, 62, int(245 * na)) if active else (18, 28, 42, int(242 * na))
        b_w = max(2, int((3.5 if active else 2.0) * k))
        dr.rounded_rectangle([x0, y0, x0 + bw, y0 + bh], radius=int(12 * k),
                             fill=bg_c, outline=ncol + (int(240 * na),), width=b_w)
        # Left color bar
        dr.rounded_rectangle([x0, y0, x0 + int(9 * k), y0 + bh], radius=int(4 * k), fill=ncol + (int(255 * na),))
        lbl = str(nd.get("label") or nid)
        role = str(nd.get("role") or "").upper()
        if role:
            dr.text((x0 + int(28 * k), y0 + int(20 * k)), role, font=f_role, fill=ncol + (int(245 * na),))
            dr.text((x0 + int(28 * k), y0 + int(50 * k)), lbl, font=f_lbl, fill=(241, 245, 249, int(255 * na)))
        else:
            dr.text((x0 + int(28 * k), y0 + bh * 0.5), lbl, font=f_lbl, fill=(241, 245, 249, int(255 * na)), anchor="lm")

    src_lbl = str(it.get("source") or "").strip()
    if src_lbl:
        fsrc = resolve_style_font("mono_bold", int(22 * k))
        dr.text((W - int(120 * k), H - int(54 * k)), f"SOURCE: {src_lbl}", font=fsrc, fill=(169, 184, 203, int(225 * a)), anchor="rm")

    base_rgba = ctx.canvas.convert("RGBA")
    base_rgba.alpha_composite(layer, (0, 0))
    ctx.canvas.paste(base_rgba.convert("RGB"), (0, 0))


@_safe_register(
    "dataTable",
    z_index=53,
    sfx="pop",
    doc="Tabel data investigatif dengan animasi masuk per baris dan sorotan baris kunci.",
    schema={
        "title": "judul tabel",
        "headers": "[str] daftar judul kolom",
        "rows": "[[str,...]] daftar baris data",
        "highlight_row": "indeks baris yang disorot (0-based, opsional)",
        "highlight_at": "detik sorotan muncul (opsional)",
        "source": "sumber data (opsional)",
    },
)
def _el_data_table(R, ctx, it):
    t = float(ctx.t)
    t0 = float(it.get("t", ctx.scene.get("start", 0.0)))
    until = float(it.get("until", ctx.send))
    if t < t0 or t >= until:
        return
    a = _alpha_io(t, t0, until)
    if a <= 0.01:
        return

    headers = it.get("headers") or []
    rows = it.get("rows") or []
    if not headers or not rows:
        return

    W, H, k = R.W, R.H, float(getattr(R, "k", 1.0))
    th = get_style_theme(R.meta.get("theme"))
    accent = hex_to_rgb(it.get("accent", th["accent"]))

    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dr = ImageDraw.Draw(layer, "RGBA")

    tw = int(W * float(it.get("w_frac", 0.84)))
    row_h = int(76 * k)
    head_h = int(72 * k)
    title = str(it.get("title") or "").strip()
    title_h = int(92 * k) if title else 0
    total_h = title_h + head_h + len(rows) * row_h + int(24 * k)
    x0 = (W - tw) // 2
    y0 = max(int(H * 0.08), (H - total_h) // 2)

    if title:
        ft = resolve_style_font("serif_bold", int(44 * k))
        dr.text((x0, y0), title, font=ft, fill=(241, 245, 249, int(255 * a)))
        dr.rectangle([x0, y0 + int(58 * k), x0 + int(140 * k), y0 + int(63 * k)], fill=accent + (int(240 * a),))

    ty = y0 + title_h
    # Card background + shadow
    dr.rounded_rectangle([x0 + 10 * k, ty + 12 * k, x0 + tw + 10 * k, ty + head_h + len(rows) * row_h + 12 * k],
                         radius=12, fill=(0, 0, 0, int(130 * a)))
    dr.rounded_rectangle([x0, ty, x0 + tw, ty + head_h + len(rows) * row_h],
                         radius=12, fill=(16, 25, 38, int(245 * a)), outline=(55, 75, 102, int(210 * a)), width=2)

    ncols = len(headers)
    col_ws = it.get("col_widths")
    if isinstance(col_ws, list) and len(col_ws) == ncols:
        s_cw = sum(float(c) for c in col_ws) or 1.0
        col_px = [int(tw * float(c) / s_cw) for c in col_ws]
    else:
        col_px = [tw // ncols] * ncols

    # Header bar
    dr.rounded_rectangle([x0, ty, x0 + tw, ty + head_h], radius=12, fill=(24, 38, 58, int(250 * a)))
    fh = resolve_style_font("mono_bold", int(24 * k))
    fr = resolve_style_font("sans", int(28 * k))
    fr_b = resolve_style_font("sans_bold", int(28 * k))

    cx = x0
    for c_i, htxt in enumerate(headers):
        dr.text((cx + int(24 * k), ty + head_h // 2), str(htxt).upper(), font=fh, fill=accent + (int(250 * a),), anchor="lm")
        cx += col_px[c_i]

    hl_row = it.get("highlight_row")
    hl_at = float(it.get("highlight_at", t0 + 0.8 + len(rows) * 0.16))

    for r_i, row in enumerate(rows):
        rp = ease_out_cubic(clamp01((t - (t0 + 0.25 + r_i * 0.16)) / 0.35))
        if rp <= 0.01:
            continue
        ra = a * rp
        ry = ty + head_h + r_i * row_h
        is_hl = (hl_row is not None and int(hl_row) == r_i and t >= hl_at)
        if is_hl:
            hp = ease_out_quart(clamp01((t - hl_at) / 0.45))
            dr.rectangle([x0 + 2, ry, x0 + 2 + int((tw - 4) * hp), ry + row_h], fill=accent + (int(55 * ra),))
            dr.rectangle([x0, ry, x0 + int(8 * k), ry + row_h], fill=accent + (int(250 * ra),))
        elif r_i % 2 == 1:
            dr.rectangle([x0 + 2, ry, x0 + tw - 2, ry + row_h], fill=(255, 255, 255, int(10 * ra)))
        dr.line([(x0 + 16, ry), (x0 + tw - 16, ry)], fill=(55, 75, 102, int(120 * ra)), width=1)
        cx = x0
        for c_i, cell in enumerate(row[:ncols]):
            f_use = fr_b if (c_i == 0 or is_hl) else fr
            col_txt = (255, 255, 255, int(255 * ra)) if (c_i == 0 or is_hl) else (220, 228, 238, int(245 * ra))
            dr.text((cx + int(24 * k), ry + row_h // 2), str(cell), font=f_use, fill=col_txt, anchor="lm")
            cx += col_px[c_i]

    src_lbl = str(it.get("source") or "").strip()
    if src_lbl:
        fsrc = resolve_style_font("mono_bold", int(22 * k))
        dr.text((x0 + tw, ty + head_h + len(rows) * row_h + int(32 * k)), f"SOURCE: {src_lbl}", font=fsrc, fill=(169, 184, 203, int(225 * a)), anchor="rm")

    base_rgba = ctx.canvas.convert("RGBA")
    base_rgba.alpha_composite(layer, (0, 0))
    ctx.canvas.paste(base_rgba.convert("RGB"), (0, 0))
