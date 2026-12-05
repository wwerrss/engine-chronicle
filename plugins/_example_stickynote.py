# -*- coding: utf-8 -*-
"""
plugins/example_stickynote.py - TEMPLATE plugin render.py v2
============================================================
Cara membuat elemen baru TANPA mengedit render.py:

  1. Salin file ini ke  plugins/namamu.py   (file berawalan "_" diabaikan; sisanya dimuat otomatis).
  2. Ubah nama elemen, skema, dan fungsi gambarnya.
  3. Pakai di scene.json:   "stickyNote": [ { "t": 2.0, "text": "Halo *dunia*", "pos": [0.5, 0.5] } ]
  4. Cek dokumentasinya:    python render.py --schema     (elemen ini ikut tampil otomatis)

Kontrak fungsi gambar:   fn(R, ctx, it)
    R    = Renderer. Yang berguna: R.W, R.H, R.k (skala UI), R.portrait, R.assets (AssetManager),
           R.marked_sprite(...), R.panel(...), R.pill(...), R.ent(it) (easing masuk), R.par_xy(...) (parallax),
           R.enter_params(...), R.resolve_path(file), R._cache_spr(key, builder) (cache sprite).
    ctx  = FrameCtx: ctx.canvas (PIL RGB, gambar langsung di sini), ctx.cam, ctx.t (detik), ctx.send (akhir scene),
           ctx.scene (dict scene saat ini).
    it   = dict item dari scene.json.

Properti umum (easing, z_depth, blend_mode, opacity, z_index) otomatis berlaku untuk elemen plugin juga:
blend_mode/opacity ditangani registry; easing & parallax cukup dipanggil seperti di bawah.
"""
from __future__ import annotations

from PIL import Image, ImageDraw, ImageFilter

# `render` = modul render.py yang sedang berjalan (alias disiapkan otomatis; registry-nya tunggal).
from render import (EASINGS, Sprite, blit, clamp01, col, ease_out, env, get_t, get_until, lerp,
                    register_element)

NOTE_YELLOW = (255, 224, 102)


@register_element(
    "stickyNote",
    z_index=75,                 # di atas docCard (70), di bawah number (80)
    sfx="paper",                # pemicu SFX bawaan (dipakai mesin audio pada Fase 3)
    doc="Catatan tempel (post-it) miring yang 'menempel' dengan pantulan spring.",
    schema={
        "text": "isi catatan; *kata* ditampilkan berwarna oranye",
        "pos": "[fx,fy] pecahan layar (0.5,0.5)",
        "w": "lebar px (360)",
        "tilt": "kemiringan derajat (-4)",
        "color": "warna kertas (#ffe066)",
        "size": "ukuran huruf px (34)",
    },
    example={"t": 0.8, "text": "Ingat: *cek sumbernya* dulu!", "pos": [0.5, 0.5], "tilt": -5, "easing": "snap"},
)
def draw_sticky(R, ctx, it):
    canvas, t = ctx.canvas, ctx.t
    t0, until = get_t(it), get_until(it, ctx.send)
    a = env(t, t0, until, 0.25, 0.35)            # alpha 0..1 (masuk lalu keluar)
    if a <= 0 or not it.get("text"):
        return

    k = R.k
    w = int(float(it.get("w", 360)) * k)
    size = int(float(it.get("size", 34)) * k)
    color = col(it.get("color"), NOTE_YELLOW)
    tilt = float(it.get("tilt", -4.0))

    def build():
        # teks dengan stabilo memakai pembangun bawaan Renderer (di-cache), lalu ditempel di atas kertas
        txt = R.marked_sprite(it["text"], "sans_bold", size, w - int(56 * k), (40, 36, 30), (255, 140, 26),
                              "left", 0, 1.25)
        h = int(txt.th + 64 * k)
        m = int(40 * k)
        sh = Image.new("L", (w + 2 * m, h + 2 * m), 0)
        ImageDraw.Draw(sh).rectangle([m + 6 * k, m + 12 * k, m + w + 6 * k, m + h + 12 * k], fill=120)
        sh = sh.filter(ImageFilter.GaussianBlur(10 * k))
        paper = Image.new("RGBA", (w + 2 * m, h + 2 * m), (0, 0, 0, 0))
        paper.putalpha(sh)
        body = Image.new("RGBA", (w, h), color + (255,))
        shade = Image.new("L", (w, h), 0)               # gradasi tipis: bagian bawah sedikit lebih gelap
        for y in range(h):
            shade.paste(int(34 * (y / h) ** 2), (0, y, w, y + 1))
        body.paste((0, 0, 0), None, shade)
        paper.alpha_composite(body, (m, m))
        tl = txt.rgb.convert("RGBA")
        tl.putalpha(txt.a)                                # sprite teks = rgb + alpha terpisah
        paper.alpha_composite(tl, (m + int(28 * k) - txt.m, m + int(32 * k) - txt.m))
        paper = paper.rotate(tilt, resample=Image.BICUBIC, expand=True)
        return Sprite(paper, 0)

    spr = R._cache_spr(("stickyNote", it["text"], w, size, color, tilt, R.W), build, 24)

    # animasi masuk: skala "menempel" memakai easing elemen (bawaan ease_back; "linear" = perilaku lama sederhana)
    ef = R.ent(it, legacy=ease_out, new=EASINGS["snap"])
    dur, _ = R.enter_params(it, 0.55, 0.0)
    sc = lerp(0.55, 1.0, ef(clamp01((t - t0) / dur)))

    fx, fy = it.get("pos", [0.5, 0.5])
    cx, cy = R.par_xy(it, fx * R.W, fy * R.H, t0, t)       # parallax 2.5D bila "z_depth" diisi
    blit(canvas, spr, cx - spr.w * sc / 2, cy - spr.h * sc / 2, a, sc)
