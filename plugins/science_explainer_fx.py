# -*- coding: utf-8 -*-
"""
plugins/science_explainer_fx.py — Visual Spesialis Dokumenter Sains, Medis & Teknologi
======================================================================================
Elemen:
  - systemDiagram  : Diagram node & alur sinyal beranimasi (arsitektur, biologi, teknologi)
  - anatomyCallout : Penunjuk detail bagian objek/konsep dengan reticle & kartu spesifikasi
  - processSteps   : Tahapan proses berurutan (1 -> N) dengan indikator progres aktif
"""
from __future__ import annotations
import logging

import math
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


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_w: int):
    words = str(text or "").split()
    lines, cur = [], []
    for w in words:
        cand = " ".join(cur + [w])
        bbox = draw.textbbox((0, 0), cand, font=font)
        if bbox[2] - bbox[0] <= max_w or not cur:
            cur.append(w)
        else:
            lines.append(" ".join(cur))
            cur = [w]
    if cur:
        lines.append(" ".join(cur))
    return lines


@register_element(
    "systemDiagram",
    z_index=65,
    sfx="data",
    doc="Diagram arsitektur/sistem interaktif dengan node & pulsa aliran energi/data.",
    schema={
        "title": "judul diagram",
        "nodes": "list dict {id, label, sub, x, y, color}",
        "links": "list dict {from, to, label}",
        "accent": "warna aksen utama (#38BDF8)",
    },
)
def _handle_system_diagram(R, ctx, it):
    t0 = get_t(it, 0.0)
    until = get_until(it, t0 + 7.0)
    alpha = env(ctx.t, t0, until, fin=it.get("fade_in", 0.45), fout=it.get("fade_out", 0.4))
    if alpha <= 0.0:
        return

    W, H, k = R.W, R.H, R.k
    accent = col(it.get("accent", "#38BDF8"))
    nodes = it.get("nodes") or [
        {"id": "in", "label": "INPUT", "sub": "Stimulus Awal", "x": 0.22, "y": 0.50},
        {"id": "proc", "label": "PROSES INTI", "sub": "Transformasi", "x": 0.50, "y": 0.50},
        {"id": "out", "label": "DAMPAK", "sub": "Hasil Terukur", "x": 0.78, "y": 0.50},
    ]
    links = it.get("links") or [
        {"from": nodes[i]["id"], "to": nodes[i + 1]["id"], "label": ""}
        for i in range(len(nodes) - 1)
    ]

    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)

    title = it.get("title", "")
    if title:
        f_title = _font(int(26 * k), bold=True)
        d.text((int(W * 0.08), int(H * 0.14)), str(title).upper(), font=f_title, fill=(240, 245, 255, int(240 * alpha)))
        d.rectangle([int(W * 0.08), int(H * 0.14 + 36 * k), int(W * 0.08 + 72 * k), int(H * 0.14 + 40 * k)], fill=accent + (int(255 * alpha),))

    pos_map = {}
    for nd in nodes:
        nid = str(nd.get("id", nd.get("label", "")))
        nx = int(float(nd.get("x", 0.5)) * W)
        ny = int(float(nd.get("y", 0.5)) * H)
        pos_map[nid] = (nx, ny)

    elapsed = max(0.0, ctx.t - t0)
    # Gambar koneksi dan pulsa aliran
    for idx, lk in enumerate(links):
        p_a = pos_map.get(str(lk.get("from", "")))
        p_b = pos_map.get(str(lk.get("to", "")))
        if not p_a or not p_b:
            continue
        prog = ease_out(clamp01((elapsed - idx * 0.22) / 0.55))
        if prog <= 0.0:
            continue
        ex = int(lerp(p_a[0], p_b[0], prog))
        ey = int(lerp(p_a[1], p_b[1], prog))
        d.line([p_a, (ex, ey)], fill=accent + (int(190 * alpha),), width=max(2, int(3.5 * k)))

        # Pulsa sinyal bergerak sepanjang garis setelah garis terbentuk
        if prog >= 0.95:
            pulse_t = ((elapsed * 0.85) - idx * 0.3) % 1.0
            px = int(lerp(p_a[0], p_b[0], pulse_t))
            py = int(lerp(p_a[1], p_b[1], pulse_t))
            pr = max(4, int(7 * k))
            d.ellipse([px - pr, py - pr, px + pr, py + pr], fill=(255, 255, 255, int(245 * alpha)))

        lbl = str(lk.get("label", "")).strip()
        if lbl and prog > 0.6:
            mx, my = (p_a[0] + p_b[0]) // 2, (p_a[1] + p_b[1]) // 2 - int(18 * k)
            f_lk = _font(int(14 * k), mono=True)
            d.text((mx, my), lbl, font=f_lk, fill=(195, 215, 235, int(220 * alpha)), anchor="mm")

    # Gambar kartu node
    box_w = int((210 if not R.portrait else 240) * k)
    box_h = int(96 * k)
    f_lbl = _font(int(18 * k), bold=True)
    f_sub = _font(int(14 * k), bold=False)

    for idx, nd in enumerate(nodes):
        nid = str(nd.get("id", nd.get("label", "")))
        nx, ny = pos_map[nid]
        p_nd = ease_out(clamp01((elapsed - idx * 0.18) / 0.45))
        if p_nd <= 0.0:
            continue
        sc = 0.88 + 0.12 * p_nd
        bw = int(box_w * sc)
        bh = int(box_h * sc)
        nc = col(nd.get("color")) if nd.get("color") else accent
        x0, y0 = nx - bw // 2, ny - bh // 2
        x1, y1 = nx + bw // 2, ny + bh // 2

        d.rounded_rectangle([x0, y0, x1, y1], radius=int(12 * k), fill=(18, 25, 38, int(235 * alpha * p_nd)), outline=nc + (int(230 * alpha * p_nd),), width=max(2, int(2.2 * k)))
        d.rectangle([x0, y0 + int(12 * k), x0 + max(4, int(5 * k)), y1 - int(12 * k)], fill=nc + (int(255 * alpha * p_nd),))
        d.text((x0 + int(18 * k), y0 + int(22 * k)), str(nd.get("label", ""))[:26], font=f_lbl, fill=(248, 250, 252, int(250 * alpha * p_nd)))
        d.text((x0 + int(18 * k), y0 + int(54 * k)), str(nd.get("sub", ""))[:34], font=f_sub, fill=(165, 185, 210, int(225 * alpha * p_nd)))

    ctx.canvas.paste(overlay, (0, 0), overlay)


@register_element(
    "anatomyCallout",
    z_index=72,
    sfx="data",
    doc="Penunjuk detail teknis/ilmiah dengan reticle target dan kartu penjelasan.",
    schema={
        "target": "[fx, fy] titik sasaran",
        "pos": "[fx, fy] posisi kartu penjelasan",
        "title": "judul komponen",
        "badge": "label kategori/rumus singkat",
        "body": "penjelasan ringkas",
        "accent": "warna aksen (#22D3EE)",
    },
)
def _handle_anatomy_callout(R, ctx, it):
    t0 = get_t(it, 0.0)
    until = get_until(it, t0 + 6.0)
    alpha = env(ctx.t, t0, until, fin=it.get("fade_in", 0.35), fout=it.get("fade_out", 0.35))
    if alpha <= 0.0:
        return

    W, H, k = R.W, R.H, R.k
    accent = col(it.get("accent", "#22D3EE"))
    tx, ty = int(float(it.get("target", [0.42, 0.52])[0]) * W), int(float(it.get("target", [0.42, 0.52])[1]) * H)
    px, py = int(float(it.get("pos", [0.70, 0.36])[0]) * W), int(float(it.get("pos", [0.70, 0.36])[1]) * H)

    p = ease_out(clamp01((ctx.t - t0) / 0.55))
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)

    # Reticle berdenyut pada target
    pulse = 1.0 + 0.14 * math.sin((ctx.t - t0) * 5.0)
    r_outer = int(18 * k * pulse)
    r_inner = max(4, int(6 * k))
    d.ellipse([tx - r_outer, ty - r_outer, tx + r_outer, ty + r_outer], outline=accent + (int(220 * alpha),), width=max(2, int(2 * k)))
    d.ellipse([tx - r_inner, ty - r_inner, tx + r_inner, ty + r_inner], fill=accent + (int(255 * alpha),))

    # Garis siku ke kartu
    elbow_x = int(lerp(tx, px, 0.45))
    d.line([(tx, ty), (elbow_x, py), (px, py)], fill=accent + (int(210 * alpha * p),), width=max(2, int(2.2 * k)))

    cw = int(340 * k)
    ch = int(136 * k)
    x0 = max(int(20 * k), min(W - cw - int(20 * k), px - cw // 2))
    y0 = max(int(20 * k), min(H - ch - int(20 * k), py - ch // 2))
    d.rounded_rectangle([x0, y0, x0 + cw, y0 + ch], radius=int(10 * k), fill=(15, 22, 34, int(238 * alpha * p)), outline=accent + (int(210 * alpha * p),), width=2)

    badge = str(it.get("badge", "ANALISIS")).upper()
    f_badge = _font(int(12 * k), mono=True)
    d.text((x0 + int(16 * k), y0 + int(14 * k)), badge, font=f_badge, fill=accent + (int(255 * alpha * p),))

    f_title = _font(int(20 * k), bold=True)
    d.text((x0 + int(16 * k), y0 + int(34 * k)), str(it.get("title", "Komponen"))[:30], font=f_title, fill=(250, 252, 255, int(250 * alpha * p)))

    f_body = _font(int(14 * k), bold=False)
    lines = _wrap(d, it.get("body", ""), f_body, cw - int(32 * k))[:3]
    for li, ln in enumerate(lines):
        d.text((x0 + int(16 * k), y0 + int((66 + li * 20) * k)), ln, font=f_body, fill=(195, 210, 228, int(230 * alpha * p)))

    ctx.canvas.paste(overlay, (0, 0), overlay)


@register_element(
    "processSteps",
    z_index=68,
    sfx="data",
    doc="Kartu langkah proses berurutan (1 -> N) dengan sorotan progres bertahap.",
    schema={
        "title": "judul proses",
        "steps": "list dict {title, detail}",
        "pos": "[fx, fy] posisi pusat",
        "accent": "warna aksen (#10B981)",
    },
)
def _handle_process_steps(R, ctx, it):
    t0 = get_t(it, 0.0)
    until = get_until(it, t0 + 7.0)
    alpha = env(ctx.t, t0, until, fin=it.get("fade_in", 0.4), fout=it.get("fade_out", 0.4))
    if alpha <= 0.0:
        return

    W, H, k = R.W, R.H, R.k
    accent = col(it.get("accent", "#10B981"))
    steps = it.get("steps") or [
        {"title": "Tahap 1", "detail": "Inisiasi sistem"},
        {"title": "Tahap 2", "detail": "Reaksi & pengolahan"},
        {"title": "Tahap 3", "detail": "Hasil akhir"},
    ]
    n = min(5, max(1, len(steps)))
    steps = steps[:n]

    dur = max(0.5, until - t0)
    prog_all = clamp01((ctx.t - t0) / dur)
    active_idx = min(n - 1, int(prog_all * n))

    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)

    cx, cy = int(float(it.get("pos", [0.5, 0.52])[0]) * W), int(float(it.get("pos", [0.5, 0.52])[1]) * H)
    gap = int(20 * k)
    card_w = int((260 if not R.portrait else 680) * k)
    card_h = int((165 if not R.portrait else 110) * k)

    f_num = _font(int(14 * k), mono=True)
    f_t = _font(int(18 * k), bold=True)
    f_d = _font(int(14 * k), bold=False)

    for i, st in enumerate(steps):
        if R.portrait:
            x0 = cx - card_w // 2
            y0 = cy - (n * card_h + (n - 1) * gap) // 2 + i * (card_h + gap)
        else:
            total_w = n * card_w + (n - 1) * gap
            x0 = cx - total_w // 2 + i * (card_w + gap)
            y0 = cy - card_h // 2

        is_active = (i == active_idx)
        is_done = (i <= active_idx)
        bg_c = (24, 34, 48, int(242 * alpha)) if is_active else (16, 22, 32, int(210 * alpha))
        border_c = accent + (int(255 * alpha),) if is_active else ((100, 125, 150, int(140 * alpha)) if is_done else (60, 75, 95, int(100 * alpha)))
        d.rounded_rectangle([x0, y0, x0 + card_w, y0 + card_h], radius=int(12 * k), fill=bg_c, outline=border_c, width=max(2, int((3 if is_active else 1.5) * k)))

        d.text((x0 + int(16 * k), y0 + int(14 * k)), f"STEP 0{i+1}", font=f_num, fill=accent + (int(255 * alpha),) if is_done else (130, 145, 165, int(180 * alpha)))
        d.text((x0 + int(16 * k), y0 + int(38 * k)), str(st.get("title", ""))[:24], font=f_t, fill=(248, 250, 252, int(245 * alpha)))
        lines = _wrap(d, st.get("detail", ""), f_d, card_w - int(32 * k))[:3]
        for li, ln in enumerate(lines):
            d.text((x0 + int(16 * k), y0 + int((70 + li * 20) * k)), ln, font=f_d, fill=(185, 200, 220, int(225 * alpha)))

    ctx.canvas.paste(overlay, (0, 0), overlay)
