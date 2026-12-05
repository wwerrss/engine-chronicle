#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
render.py v2 - Universal Documentary Engine (gaya Vox / Johnny Harris)
===========================================================================
1920x1080 (16:9) atau 1080x1920 (9:16) @ 30 fps, siap jalan di Google Colab. Library: Pillow, numpy, imageio-ffmpeg.

CARA PAKAI (Colab)
------------------
    !pip -q install pillow numpy imageio-ffmpeg
    !python render.py --init                       # tulis scene_contoh.json (contoh semua elemen)
    !python render.py --scene scene_contoh.json --preview 3 12 20   # cek beberapa frame -> PNG
    !python render.py                              # render penuh: scene.json + vo.wav -> output_dokumenter.mp4

Opsi berguna: --limit 20 (render 20 detik pertama), --start 60, --ssaa 1 (draft cepat),
--width 1280 --height 720 (draft), --workers 2, --crf 18, --preset veryfast.

SKEMA scene.json  (SEMUA waktu = detik ABSOLUT dari awal video, supaya cocok dengan SRT)
---------------------------------------------------------------------------------------
{
  "meta": {"fps":30, "width":1920, "height":1080, "audio":"vo.wav",
           "out":"output_dokumenter.mp4", "duration":300 (opsional), "locale":"id",
           "fade_in":0.8, "fade_out":1.2, "vignette":0.78,
           "fonts": {"sans_bold":"/path.ttf","mono":"/path.ttf"}  (opsional)},
  "captions": [ {"t":0.3,"until":3.4,"text":"Perang *baterai* dimulai"} ],   (opsional, global)
  "scenes": [{
      "start":0, "end":8,                       # end opsional (default = start scene berikutnya)
      "bg": "map" | "blueprint" | "black",      # default "map"
      "basemap": {"graticule":true,"vignette":0.8} | false,
      "cam": {"from":[lon,lat,span], "to":[lon,lat,span], "ease":"cubic|linear|out",
              "t":..., "dur":...},               # span = lebar peta dalam derajat bujur
                                                 # "from" kosong => lanjut dari "to" scene sebelumnya
      "region":  [{"country":"China" | "CN" | "Tiongkok", "t":2, "until":8,
                   "style":"pop|tint|glow", "color":"#e63946", "label":"TIONGKOK",
                   "labelAt":[lon,lat]}],
      "zones":   [{"countries":["Chile","Argentina"] | "polygon":[[lon,lat],..] |
                   "circle":[lon,lat,radius_km] | "bbox":[lon0,lat0,lon1,lat1],
                   "t":.., "style":"tint", "color":"#2dd4bf", "label":".."}],
      "route":   [{"from":[lon1,lat1], "to":[lon2,lat2], "t":3, "dur":2.4, "color":"#ffd60a",
                   "curve":0.22, "width":7, "dash":[30,18], "arrow":true, "label":".."}],
      "markerCircle": [{"lonlat":[lon,lat], "t":4, "color":"yellow|red|#hex", "r":70 | "rkm":300,
                        "width":9, "dur":0.9, "label":".."}],
      "docCard": [{"t":5, "pos":"left|right|center|[fx,fy]", "w":640, "tilt":-2.5,
                   "header":"38.90N 77.04W", "year":"1975", "title":"..",
                   "lines":["teks dengan *stabilo kuning* di sini"], "source":"..",
                   "stamp":"RAHASIA", "hlAt":6.0}],
      "number":  [{"t":6, "from":0, "to":80, "decimals":0, "prefix":"", "suffix":"%",
                   "label":"dari *pemurnian* dunia", "pos":[0.5,0.45], "size":210}],
      "barChart":[{"t":7, "title":"..", "unit":"%", "max":100, "orient":"h|v",
                   "bars":[{"label":"China","value":68,"color":"#e63946"}], "pos":[0.5,0.5]}],
      "flow":    [{"t":1, "nodes":[{"id":"a","text":"Tambang\\nNikel","pos":[0.15,0.5],"hl":true}],
                   "edges":[["a","b"]], "stagger":0.55}],          # cocok untuk bg:"blueprint"
      "text":    [{"t":1, "text":"Judul *kuning*", "pos":[0.5,0.2], "size":72}],
      "caption": [{"t":0.3,"until":3.4,"text":"Kata kunci *kuning* diapit tanda bintang"}],
      "fade_in":0.0, "fade_out":0.0
  }]
}
Urutan gambar: basemap > region > zones > route > markerCircle > flow > text > docCard
> number > barChart > caption.

=====================================================================================
v2 - UNIVERSAL DOCUMENTARY ENGINE   (Fase 1: registry, plugin, AssetManager, easing,
                                      parallax 2.5D, blend mode, CLI)
=====================================================================================
Semua properti v2 bersifat OPSIONAL. scene.json lama tetap valid dan berjalan tanpa diubah.
Format 16:9 (1920x1080) maupun 9:16 (1080x1920): --aspect 9:16 atau "meta": {"format": "9:16"}.

CLI baru
    python render.py --schema [text|md|json]       dokumentasi skema SEMUA elemen terdaftar (termasuk plugins/)
    python render.py --init                        scene_contoh.json = demo lama + showcase v2 + contoh elemen plugin
    python render.py --preview 3 12 --safe-zone    PNG + overlay area aman (Shorts/Reels bila 9:16, title-safe bila 16:9)
    python render.py --extra-geojson prov.geojson  GeoJSON tambahan (provinsi/kabupaten/zona); atau meta.extra_geojson
    opsi lain: --aspect 9:16 | --plugins-dir DIR | --no-plugins | --cache-mb 512

Properti baru yang berlaku pada elemen mana pun (juga elemen buatan plugin)
    "easing"     animasi masuk: "easeOutExpo" (default baru) | "easeOutCubic" | "easeInOutCubic" | "easeOutBack" |
                 "spring" | "snap" | "settle" | ... | {"type":"spring","stiffness":170,"damping":14,"mass":1} |
                 [x1,y1,x2,y2] (cubic-bezier).  "linear" = KEMBALI KE PERILAKU LAMA (persis sebelum v2).
                 Bisa dipasang per elemen, per scene, atau di meta (berlaku untuk semuanya).
    "z_depth"    parallax 2.5D (kosong/0 = menempel ke layar). Makin besar = makin dekat ke kamera = bergeser
                 lebih jauh saat "cam" bergerak. Atur kekuatannya lewat "parallax" di meta/scene/elemen.
    "blend_mode" multiply | screen | overlay | softlight | hardlight | darken | lighten | add | difference
    "opacity"    0..1, pengali opasitas seluruh elemen
    "z_index"    menimpa urutan lapisan (default tiap jenis elemen: lihat --schema)
Kamera:  "cam": {"easing": "easeOutCubic", ...}   (kunci lama "ease": "cubic|linear|out" tetap berfungsi)
Plugin:  taruh file .py di folder plugins/ -> dimuat otomatis; contoh: plugins/example_stickynote.py
"""
from __future__ import annotations
import logging
import os as _os
import sys as _sys

_BASE_DIR = _os.path.dirname(_os.path.abspath(__file__))
if _BASE_DIR not in _sys.path:
    _sys.path.insert(0, _BASE_DIR)

# Pastikan plugin yang melakukan 'import render' merujuk ke instance yang sama dengan __main__
if __name__ == "__main__":
    _sys.modules["render"] = _sys.modules[__name__]

import argparse
import bisect
import collections
import contextlib
import functools
import glob
import importlib.util
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
import wave
import zlib
# [PATCHED_PIL_RESAMPLING]
from PIL import Image as _PILImage_Compat
_RESAMPLE = getattr(_PILImage_Compat, 'Resampling', _PILImage_Compat)
BICUBIC = _RESAMPLE.BICUBIC
BILINEAR = _RESAMPLE.BILINEAR
BOX = _RESAMPLE.BOX
LANCZOS = _RESAMPLE.LANCZOS


def _bootstrap():
    need = []
    try:
        import numpy  # noqa: F401
    except ImportError as _exc:
        logging.warning("[render.py:131] Exception tertangkap: %s", _exc)
        need.append("numpy")
    try:
        import PIL  # noqa: F401
    except ImportError as _exc:
        logging.warning("[render.py:135] Exception tertangkap: %s", _exc)
        need.append("pillow")
    try:
        import imageio_ffmpeg  # noqa: F401
    except ImportError as _exc:
        logging.warning("[render.py:139] Exception tertangkap: %s", _exc)
        need.append("imageio-ffmpeg")
    if need:
        print("[setup] memasang:", ", ".join(need), flush=True)
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", *need])


_bootstrap()

import numpy as np  # noqa: E402
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageChops, ImageOps  # noqa: E402
import imageio_ffmpeg  # noqa: E402

RS = getattr(Image, "Resampling", Image)
BOX, BILINEAR, BICUBIC, LANCZOS = RS.BOX, RS.BILINEAR, RS.BICUBIC, RS.LANCZOS

# Plugin melakukan `from render import register_element`. Saat dijalankan sebagai skrip, modul ini bernama
# __main__; alias ini membuat `import render` memakai SALINAN YANG SAMA (registry tunggal, bukan dobel).
if __name__ in ("__main__", "__mp_main__"):
    sys.modules.setdefault("render", sys.modules[__name__])

GEOJSON_NAME = "ne_50m_admin_0_countries.geojson"
GEOJSON_URLS = [
    "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_50m_admin_0_countries.geojson",
    "https://github.com/nvkelso/natural-earth-vector/raw/master/geojson/ne_50m_admin_0_countries.geojson",
    "https://raw.githubusercontent.com/martynafford/natural-earth-geojson/master/50m/cultural/ne_50m_admin_0_countries.json",
]

# ============================================================================
# WARNA, EASING, UTIL
# ============================================================================
YELLOW = (255, 214, 10)
RED = (230, 57, 70)
WHITE = (255, 255, 255)
PAPER = (0xF4, 0xF1, 0xEA)
INK = (27, 26, 23)
NAMED = {
    "red": RED, "yellow": YELLOW, "white": WHITE, "black": (0, 0, 0),
    "blue": (59, 130, 246), "cyan": (34, 211, 238), "green": (52, 199, 120),
    "orange": (255, 140, 26), "gray": (150, 160, 170), "grey": (150, 160, 170),
    "purple": (168, 85, 247), "pink": (244, 114, 182), "teal": (45, 212, 191),
}


def col(c, default=WHITE):
    if c is None:
        return default
    if isinstance(c, (list, tuple)):
        return tuple(int(v) for v in c[:3])
    s = str(c).strip().lower()
    if s in NAMED:
        return NAMED[s]
    if s.startswith("#"):
        s = s[1:]
        if len(s) == 3:
            s = "".join(ch * 2 for ch in s)
        if len(s) == 6:
            try:
                return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))
            except ValueError as _exc:
                logging.warning("[render.py:198] Exception tertangkap: %s", _exc)
                pass
    return default


def lighten(c, f):
    return tuple(int(v + (255 - v) * f) for v in c)


def luminance(c):
    return 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]


def clamp01(x):
    return 0.0 if x <= 0.0 else (1.0 if x >= 1.0 else x)


def lerp(a, b, t):
    return a + (b - a) * t


def ease_io(x):  # cubic ease-in-out
    x = clamp01(x)
    return 4 * x * x * x if x < 0.5 else 1 - ((-2 * x + 2) ** 3) / 2


def ease_out(x):
    x = clamp01(x)
    return 1 - (1 - x) ** 3


def ease_back(x):
    x = clamp01(x)
    c1 = 1.70158
    c3 = c1 + 1
    return 1 + c3 * (x - 1) ** 3 + c1 * (x - 1) ** 2


# ----------------------------------------------------------------------------
# EASING & PHYSICS ENGINE (v2)
# Semua fungsi: u (0..1) -> e. Boleh >1 sesaat (overshoot) untuk back/elastic/spring.
# Plugin bisa menambah easing sendiri:  @register_easing("namaku")  def f(u): ...
# ----------------------------------------------------------------------------
EASINGS = {}
EASING_NAMES = {}   # kunci ternormalisasi -> nama tampilan (untuk --schema)


def _ease_key(name):
    return re.sub(r"[\s_\-]", "", str(name)).lower()


def register_easing(*names):
    def deco(fn):
        for n in names:
            EASINGS[_ease_key(n)] = fn
            EASING_NAMES.setdefault(_ease_key(n), str(n))
        return fn
    return deco


@register_easing("linear")
def _e_linear(u):
    return clamp01(u)


@register_easing("none", "instant")
def _e_instant(u):
    return 1.0 if u > 0.0 else 0.0


@register_easing("easeInQuad")
def _e_in_quad(u):
    u = clamp01(u)
    return u * u


@register_easing("easeOutQuad")
def _e_out_quad(u):
    u = clamp01(u)
    return 1 - (1 - u) * (1 - u)


@register_easing("easeInOutQuad")
def _e_io_quad(u):
    u = clamp01(u)
    return 2 * u * u if u < 0.5 else 1 - ((-2 * u + 2) ** 2) / 2


@register_easing("easeInCubic")
def _e_in_cubic(u):
    u = clamp01(u)
    return u * u * u


@register_easing("easeOutCubic")
def _e_out_cubic(u):
    return ease_out(u)


@register_easing("easeInOutCubic")
def _e_io_cubic(u):
    return ease_io(u)


@register_easing("easeOutQuart")
def _e_out_quart(u):
    u = clamp01(u)
    return 1 - (1 - u) ** 4


@register_easing("easeInExpo")
def _e_in_expo(u):
    u = clamp01(u)
    return 0.0 if u <= 0.0 else 2.0 ** (10.0 * u - 10.0)


@register_easing("easeOutExpo")
def _e_out_expo(u):
    u = clamp01(u)
    return 1.0 if u >= 1.0 else 1.0 - 2.0 ** (-10.0 * u)


@register_easing("easeInOutExpo")
def _e_io_expo(u):
    u = clamp01(u)
    if u <= 0.0 or u >= 1.0:
        return u
    return 2.0 ** (20.0 * u - 10.0) / 2.0 if u < 0.5 else (2.0 - 2.0 ** (-20.0 * u + 10.0)) / 2.0


@register_easing("easeOutBack")
def _e_out_back(u):
    return ease_back(u)


@register_easing("easeInBack")
def _e_in_back(u):
    u = clamp01(u)
    c1 = 1.70158
    return (c1 + 1) * u * u * u - c1 * u * u


@register_easing("easeInOutBack")
def _e_io_back(u):
    u = clamp01(u)
    c2 = 1.70158 * 1.525
    if u < 0.5:
        return ((2 * u) ** 2 * ((c2 + 1) * 2 * u - c2)) / 2
    return ((2 * u - 2) ** 2 * ((c2 + 1) * (u * 2 - 2) + c2) + 2) / 2


@register_easing("easeOutElastic")
def _e_out_elastic(u):
    u = clamp01(u)
    if u <= 0.0 or u >= 1.0:
        return u
    return 2.0 ** (-10.0 * u) * math.sin((u * 10.0 - 0.75) * (2 * math.pi / 3)) + 1.0


@register_easing("easeOutBounce")
def _e_out_bounce(u):
    u = clamp01(u)
    n1, d1 = 7.5625, 2.75
    if u < 1 / d1:
        return n1 * u * u
    if u < 2 / d1:
        u -= 1.5 / d1
        return n1 * u * u + 0.75
    if u < 2.5 / d1:
        u -= 2.25 / d1
        return n1 * u * u + 0.9375
    u -= 2.625 / d1
    return n1 * u * u + 0.984375


def make_spring(stiffness=170.0, damping=14.0, mass=1.0, zeta=None):
    """Spring dasar (osilator harmonik teredam, respons langkah 0->1).
    Waktu dinormalkan: u=1 setara waktu 'settle' (~99,5% mendekati 1) jadi durasi tetap diatur oleh elemen.
    Bentuk kurva ditentukan rasio redaman zeta = damping / (2*sqrt(stiffness*mass)); zeta<1 = memantul."""
    stiffness, mass = max(1e-3, float(stiffness)), max(1e-3, float(mass))
    w0 = math.sqrt(stiffness / mass)
    z = float(zeta) if zeta is not None else float(damping) / (2.0 * math.sqrt(stiffness * mass))
    z = max(0.05, z)
    wd = r1 = r2 = 0.0
    if z < 1.0:
        wd = w0 * math.sqrt(1.0 - z * z)
        rate = z * w0
    elif z > 1.0:
        sq = math.sqrt(z * z - 1.0)
        r1, r2 = w0 * (z - sq), w0 * (z + sq)
        rate = r1
    else:
        rate = w0
    span = 5.3 / rate

    def f(u):
        if u <= 0.0:
            return 0.0
        if u >= 1.0:
            return 1.0
        t = u * span
        if z < 1.0:
            return 1.0 - math.exp(-rate * t) * (math.cos(wd * t) + (rate / wd) * math.sin(wd * t))
        if z > 1.0:
            return 1.0 - (r2 * math.exp(-r1 * t) - r1 * math.exp(-r2 * t)) / (r2 - r1)
        return 1.0 - math.exp(-w0 * t) * (1.0 + w0 * t)
    return f


def make_bezier(x1, y1, x2, y2):
    """cubic-bezier(x1,y1,x2,y2) ala CSS."""
    cx = 3.0 * x1
    bx = 3.0 * (x2 - x1) - cx
    ax = 1.0 - cx - bx
    cy = 3.0 * y1
    by = 3.0 * (y2 - y1) - cy
    ay = 1.0 - cy - by

    def sx(t):
        return ((ax * t + bx) * t + cx) * t

    def sy(t):
        return ((ay * t + by) * t + cy) * t

    def dx(t):
        return (3.0 * ax * t + 2.0 * bx) * t + cx

    def f(u):
        u = clamp01(u)
        t = u
        for _ in range(8):  # Newton-Raphson
            xe = sx(t) - u
            if abs(xe) < 1e-6:
                return sy(t)
            d = dx(t)
            if abs(d) < 1e-6:
                break
            t -= xe / d
        lo, hi, t = 0.0, 1.0, u  # cadangan: bisection
        for _ in range(24):
            xe = sx(t)
            if abs(xe - u) < 1e-6:
                break
            if xe < u:
                lo = t
            else:
                hi = t
            t = (lo + hi) / 2.0
        return sy(t)
    return f


register_easing("spring")(make_spring())                      # zeta ~0.54: pantulan halus (~13%)
register_easing("snap")(make_spring(zeta=0.5))                # snap-and-settle: pantulan jelas lalu mengendap
register_easing("settle")(make_spring(zeta=0.75))             # hampir tanpa pantulan, mengendap lembut

LEGACY_EASE_NAMES = {"linear", "legacy", "old", "lama"}      # untuk animasi MASUK: kembali ke perilaku lama
EASE_DEFAULT_NAME = "easeOutExpo"
EASE_DEFAULT_FN = EASINGS[_ease_key(EASE_DEFAULT_NAME)]


def is_legacy_ease(spec):
    return isinstance(spec, str) and _ease_key(spec) in LEGACY_EASE_NAMES


def make_easing(spec):
    """str | dict | [x1,y1,x2,y2] | callable -> fungsi easing. None bila tidak dikenal."""
    if callable(spec):
        return spec
    try:
        if isinstance(spec, (list, tuple)) and len(spec) == 4:
            return make_bezier(*[float(v) for v in spec])
        if isinstance(spec, dict):
            typ = _ease_key(spec.get("type", "spring"))
            if typ == "spring":
                return make_spring(spec.get("stiffness", 170.0), spec.get("damping", 14.0), spec.get("mass", 1.0),
                                   spec.get("zeta", spec.get("damping_ratio")))
            if typ in ("bezier", "cubicbezier"):
                return make_bezier(*[float(v) for v in spec.get("p", spec.get("points"))[:4]])
            return EASINGS.get(typ)
        if isinstance(spec, str):
            if spec.strip().lower().startswith("cubic-bezier"):
                nums = [float(v) for v in re.findall(r"-?\d*\.?\d+", spec)]
                return make_bezier(*nums[:4]) if len(nums) >= 4 else None
            return EASINGS.get(_ease_key(spec))
    except (TypeError, ValueError) as _exc:
        logging.warning("[render.py:483] Exception tertangkap: %s", _exc)
        return None
    return None


def listify(v):
    if v is None:
        return []
    if isinstance(v, dict):
        return [v]
    return list(v)


def get_t(it, default=0.0):
    for k in ("t", "t0", "start"):
        if k in it:
            return float(it[k])
    return default


def get_until(it, default):
    for k in ("until", "t1", "end"):
        if k in it:
            return float(it[k])
    return default


def env(t, t0, until, fin=0.3, fout=0.3):
    """Alpha 0..1 untuk elemen yang muncul di t0 dan hilang setelah 'until'."""
    if t < t0:
        return 0.0
    a = ease_out((t - t0) / fin) if fin > 0 else 1.0
    if t > until:
        a *= 1.0 - clamp01((t - until) / fout)
    return a


def merc(lat):
    lat = max(-85.0511, min(85.0511, float(lat)))
    return math.degrees(math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)))


def merc_arr(lat):
    lat = np.clip(np.asarray(lat, dtype=np.float64), -85.0511, 85.0511)
    return np.degrees(np.log(np.tan(np.pi / 4 + np.radians(lat) / 2)))


def unmerc(y):
    return math.degrees(math.atan(math.sinh(math.radians(y))))


def fmt_num(v, dec=0, locale="id"):
    s = f"{v:,.{dec}f}"
    if locale == "id":
        s = s.replace(",", "\0").replace(".", ",").replace("\0", ".")
    return s


# ============================================================================
# FONT (di-cache)
# ============================================================================
FONT_OVERRIDE = {}
FONT_CANDIDATES = {
    "sans_bold": [
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
        "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
        "/Library/Fonts/Arial Bold.ttf", "C:/Windows/Fonts/arialbd.ttf", "DejaVuSans-Bold.ttf",
    ],
    "sans": [
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
        "/Library/Fonts/Arial.ttf", "C:/Windows/Fonts/arial.ttf", "DejaVuSans.ttf",
    ],
    "mono": [
        "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "/usr/share/fonts/truetype/freefont/FreeMono.ttf",
        "/Library/Fonts/Courier New.ttf", "C:/Windows/Fonts/cour.ttf", "DejaVuSansMono.ttf",
    ],
    "mono_bold": [
        "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
        "/usr/share/fonts/truetype/freefont/FreeMonoBold.ttf",
        "/Library/Fonts/Courier New Bold.ttf", "C:/Windows/Fonts/courbd.ttf", "DejaVuSansMono-Bold.ttf",
    ],
    "serif_bold": [
        "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSerifBold.ttf",
        "C:/Windows/Fonts/timesbd.ttf", "DejaVuSerif-Bold.ttf",
    ],
}


@functools.lru_cache(maxsize=None)
def font_path(kind):
    cands = []
    if kind in FONT_OVERRIDE:
        cands.append(FONT_OVERRIDE[kind])
    cands += FONT_CANDIDATES.get(kind, FONT_CANDIDATES["sans_bold"])
    for p in cands:
        try:
            ImageFont.truetype(p, 12)
            return p
        except Exception as _exc:
            logging.warning("[render.py:590] Exception tertangkap: %s", _exc)
            continue
    return None


# ============================================================================
# ASSET MANAGER (cache LRU terpusat) - font, gambar resolusi tinggi, tekstur kertas
# ============================================================================
class AssetManager:
    """Cache LRU terpusat berbasis ANGGARAN MEMORI untuk font, gambar resolusi tinggi, dan tekstur kertas.

    - Satu pintu: font(), image(), paper(), cached(key, builder) untuk objek Pillow/NumPy apa pun.
    - Item yang paling lama tak dipakai dibuang saat total ukuran melewati max_bytes (item 'pin' tidak dibuang).
    - Pada multiprocessing (fork), main() memanaskan (preload) aset SEBELUM pool dibuat sehingga semua worker
      berbagi memori yang sama (copy-on-write), dan anggaran tiap worker = total / jumlah worker.
    - Objek yang dikembalikan DIBAGIKAN; jangan dimodifikasi langsung (pakai .copy() dulu)."""

    def __init__(self, max_bytes=512 * 1024 * 1024, max_fonts=512):
        self.max_bytes = int(max_bytes)
        self.max_fonts = int(max_fonts)
        self._items = collections.OrderedDict()   # key -> [nilai, ukuran_byte, pinned]
        self._fonts = collections.OrderedDict()   # (jenis, ukuran) -> ImageFont
        self._bytes = 0
        self.hits = self.misses = self.evictions = 0

    # ---- inti LRU
    @staticmethod
    def sizeof(v):
        if isinstance(v, Image.Image):
            return v.width * v.height * max(1, len(v.getbands()))
        if isinstance(v, np.ndarray):
            return int(v.nbytes)
        if isinstance(v, Sprite):
            return v.w * v.h * 4
        if isinstance(v, (tuple, list)):
            return sum(AssetManager.sizeof(x) for x in v) + 64
        if isinstance(v, dict):
            return sum(AssetManager.sizeof(x) for x in v.values()) + 64
        return sys.getsizeof(v)

    def set_budget(self, max_bytes):
        self.max_bytes = int(max_bytes)
        self._evict()

    def _evict(self):
        if self._bytes <= self.max_bytes:
            return
        for key in list(self._items.keys())[:-1]:          # item terbaru tidak ikut dibuang
            if self._bytes <= self.max_bytes:
                break
            _val, nb, pinned = self._items[key]
            if pinned:
                continue
            del self._items[key]
            self._bytes -= nb
            self.evictions += 1

    def get(self, key, default=None):
        it = self._items.get(key)
        if it is None:
            self.misses += 1
            return default
        self._items.move_to_end(key)
        self.hits += 1
        return it[0]

    def put(self, key, value, nbytes=None, pin=False):
        nb = int(nbytes if nbytes is not None else self.sizeof(value))
        old = self._items.pop(key, None)
        if old is not None:
            self._bytes -= old[1]
        self._items[key] = [value, nb, bool(pin)]
        self._bytes += nb
        self._evict()
        return value

    def cached(self, key, builder, nbytes=None, pin=False):
        it = self._items.get(key)
        if it is not None:
            self._items.move_to_end(key)
            self.hits += 1
            return it[0]
        self.misses += 1
        return self.put(key, builder(), nbytes, pin)

    def clear(self, keep_pinned=True):
        for key in list(self._items.keys()):
            if keep_pinned and self._items[key][2]:
                continue
            self._bytes -= self._items[key][1]
            del self._items[key]

    # ---- font
    def font(self, kind, size):
        size = max(6, int(round(size)))
        key = (kind, size)
        f = self._fonts.get(key)
        if f is not None:
            self._fonts.move_to_end(key)
            return f
        p = font_path(kind)
        if p:
            f = ImageFont.truetype(p, size)
        else:
            try:
                f = ImageFont.load_default(size)
            except TypeError as _exc:
                logging.warning("[render.py:696] Exception tertangkap: %s", _exc)
                f = ImageFont.load_default()
        self._fonts[key] = f
        while len(self._fonts) > self.max_fonts:
            self._fonts.popitem(last=False)
        return f

    def clear_fonts(self):
        self._fonts.clear()

    # ---- gambar resolusi tinggi (.jpg/.png/...) - dibaca SEKALI, dipakai ulang tiap frame
    def image(self, path, mode="RGBA", max_side=None):
        ap = os.path.abspath(str(path))
        try:
            mt = os.path.getmtime(ap)
        except OSError as _exc:
            logging.warning("[render.py:711] Exception tertangkap: %s", _exc)
            raise FileNotFoundError(f"gambar tidak ditemukan: {path}")

        def build():
            with Image.open(ap) as im:
                im = ImageOps.exif_transpose(im) or im
                im.load()
                if max_side and max(im.size) > int(max_side):
                    im.thumbnail((int(max_side), int(max_side)), LANCZOS)
                return im.convert(mode)
        return self.cached(("img", ap, mt, mode, max_side), build)

    def preload(self, paths, mode="RGBA"):
        n = 0
        for p in paths:
            try:
                self.image(p, mode)
                n += 1
            except Exception as ex:  # noqa: BLE001
                logging.warning("[render.py:729] Exception tertangkap: %s", ex)
                print(f"[peringatan] preload gagal: {p} ({ex})", flush=True)
        return n

    # ---- tekstur kertas (noise serat + tepi menggelap). Dipakai docCard; elemen baru boleh memakainya juga.
    def paper(self, w, h, edge=20.0, seed=7, sigma=2.6, color=None):
        w, h = max(1, int(w)), max(1, int(h))
        color = tuple(color) if color is not None else PAPER

        def build():
            rng = np.random.RandomState(int(seed))
            yy, xx = np.indices((h, w))
            dmin = np.minimum.reduce([xx, w - 1 - xx, yy, h - 1 - yy]).astype(np.float32)
            arr = np.array(color, dtype=np.float32)[None, None, :] + rng.normal(0, sigma, (h, w, 1)).astype(np.float32)
            arr -= (np.clip(1 - dmin / max(1.0, float(edge)), 0, 1) ** 2 * 16)[..., None]
            return Image.fromarray(arr.clip(0, 255).astype(np.uint8))
        return self.cached(("paper", w, h, round(float(edge), 2), int(seed), float(sigma), color), build)

    def stats(self):
        return (f"{len(self._items)} item + {len(self._fonts)} font, {self._bytes / 1e6:.1f}/{self.max_bytes / 1e6:.0f} MB, "
                f"hit {self.hits}, miss {self.misses}, dibuang {self.evictions}")


ASSETS = AssetManager()


def get_font(kind, size):
    """Kompatibel dengan versi lama; kini dilayani AssetManager."""
    return ASSETS.font(kind, size)



try:
    from postfx_transitions import (
        apply_postfx,
        blend_transition,
        get_active_transition,
        draw_safe_zone_overlay,
    )
except Exception as _e_postfx:
    logging.warning("[render.py:768] Exception tertangkap: %s", _e_postfx)
    print(f"[peringatan] postfx_transitions tidak aktif: {_e_postfx}")
    apply_postfx = None
    blend_transition = None
    get_active_transition = None
    draw_safe_zone_overlay = None


get_font.cache_clear = lambda: ASSETS.clear_fonts()


def layout_marked(text, font, max_w):
    """Bungkus teks; kata di antara *...* ditandai hl. Return [(tokens, lebar, awal_paragraf)],
    tokens = (kata, hl, x, lebar)."""
    lines = []
    space = font.getlength(" ")
    for para in str(text).split("\n"):
        # token = (kata, hl, glue); glue=True berarti menempel ke token sebelumnya tanpa spasi
        # (mis. tanda baca langsung setelah *kata*: "*baterai*." -> "baterai." bukan "baterai .")
        toks = []
        space_pending = False
        for i, part in enumerate(para.split("*")):
            prev_end = 0
            for m in re.finditer(r"\S+", part):
                if m.start() > prev_end:
                    space_pending = True
                toks.append((m.group(0), i % 2 == 1, bool(toks) and not space_pending))
                space_pending = False
                prev_end = m.end()
            if prev_end < len(part):
                space_pending = True
        if not toks:
            lines.append(([], 0.0, True))
            continue
        # kelompokkan token yang menempel menjadi satu unit supaya tidak terpisah saat bungkus baris
        units = []
        for w, hl, glue in toks:
            if glue and units:
                units[-1].append((w, hl))
            else:
                units.append([(w, hl)])
        cur, cur_w, first = [], 0.0, True
        for unit in units:
            ws = [font.getlength(w) for w, _ in unit]
            uw = sum(ws)
            x = cur_w + (space if cur else 0.0)
            if cur and x + uw > max_w:
                lines.append((cur, cur_w, first))
                first = False
                cur, cur_w, x = [], 0.0, 0.0
            xx = x
            for (w, hl), ww in zip(unit, ws):
                cur.append((w, hl, xx, ww))
                xx += ww
            cur_w = x + uw
        if cur:
            lines.append((cur, cur_w, first))
    return lines


# ============================================================================
# SPRITE, MASK, BLIT
# ============================================================================
class Sprite:
    __slots__ = ("rgb", "a", "w", "h", "m", "tw", "th")

    def __init__(self, rgba, m=0):
        self.rgb = rgba.convert("RGB")
        self.a = rgba.getchannel("A")
        self.w, self.h = rgba.size
        self.m = m
        self.tw = self.th = 0


@functools.lru_cache(maxsize=256)
def _lut(q):
    return [int(i * q / 64.0 + 0.5) for i in range(256)]


def scale_mask(m, alpha):
    if alpha >= 0.995:
        return m
    if alpha <= 0.004:
        return None
    return m.point(_lut(int(alpha * 64 + 0.5)))


def blit(canvas, spr, x, y, alpha=1.0, scale=1.0, center=False):
    rgb, a = spr.rgb, spr.a
    if scale != 1.0:
        nw, nh = max(1, int(spr.w * scale)), max(1, int(spr.h * scale))
        rgb = rgb.resize((nw, nh), BILINEAR)
        a = a.resize((nw, nh), BILINEAR)
        if center:
            x += (spr.w - nw) / 2
            y += (spr.h - nh) / 2
    m = scale_mask(a, alpha)
    if m is None:
        return
    paste_masked(canvas, rgb, int(round(x)), int(round(y)), m)


def blit_col(canvas, color, mask, x, y, alpha=1.0):
    m = scale_mask(mask, alpha)
    if m is None:
        return
    x, y = int(x), int(y)
    if _BLEND.fn is not None:
        blend_paste(canvas, tuple(color), m, x, y)
        return
    canvas.paste(color, (x, y, x + m.width, y + m.height), m)


# ----------------------------------------------------------------------------
# BLEND MODE (NumPy, v2) - menggantikan alpha_composite biasa bila "blend_mode" diisi.
# Fungsi menerima base & src float32 (0..255), mengembalikan hasil campuran. Plugin bisa menambah:
#   @register_blend("namaku")  def f(base, src): ...
# ----------------------------------------------------------------------------
BLEND_MODES = {}
BLEND_NAMES = {}    # kunci ternormalisasi -> nama tampilan (untuk --schema)


def register_blend(*names):
    def deco(fn):
        for n in names:
            BLEND_MODES[_ease_key(n)] = fn
            BLEND_NAMES.setdefault(_ease_key(n), str(n))
        return fn
    return deco


@register_blend("normal")
def _bl_normal(b, s):
    return s


@register_blend("multiply", "mul")
def _bl_multiply(b, s):
    return b * s / 255.0


@register_blend("screen")
def _bl_screen(b, s):
    return 255.0 - (255.0 - b) * (255.0 - s) / 255.0


@register_blend("overlay")
def _bl_overlay(b, s):
    return np.where(b < 127.5, 2.0 * b * s / 255.0, 255.0 - 2.0 * (255.0 - b) * (255.0 - s) / 255.0)


@register_blend("hardlight")
def _bl_hardlight(b, s):
    return _bl_overlay(s, b)


@register_blend("softlight")
def _bl_softlight(b, s):
    bn, sn = b / 255.0, s / 255.0
    d = np.where(bn <= 0.25, ((16.0 * bn - 12.0) * bn + 4.0) * bn, np.sqrt(bn))
    r = np.where(sn <= 0.5, bn - (1.0 - 2.0 * sn) * bn * (1.0 - bn), bn + (2.0 * sn - 1.0) * (d - bn))
    return r * 255.0


@register_blend("darken")
def _bl_darken(b, s):
    return np.minimum(b, s)


@register_blend("lighten")
def _bl_lighten(b, s):
    return np.maximum(b, s)


@register_blend("add", "lineardodge")
def _bl_add(b, s):
    return np.minimum(255.0, b + s)


try:
    from compositing.blend_modes import (
        blend_exclusion as _ext_exclusion,
        blend_color_dodge as _ext_colordodge,
        blend_color_burn as _ext_colorburn,
    )
    _BM_SCALE = 1.0 if float(np.max(_ext_exclusion(np.array([128.0], dtype=np.float32), np.array([128.0], dtype=np.float32)))) <= 1.0 else 255.0

    def _wrap_ext_blend(fn):
        if _BM_SCALE == 1.0:
            return lambda b, s: np.clip(fn(b / 255.0, s / 255.0) * 255.0, 0.0, 255.0)
        return lambda b, s: np.clip(fn(b, s), 0.0, 255.0)

    register_blend("exclusion")(_wrap_ext_blend(_ext_exclusion))
    register_blend("colordodge", "color_dodge")(_wrap_ext_blend(_ext_colordodge))
    register_blend("colorburn", "color_burn")(_wrap_ext_blend(_ext_colorburn))
except Exception as _exc:
    logging.warning("[render.py:963] Exception tertangkap: %s", _exc)
    pass


@register_blend("difference")
def _bl_difference(b, s):
    return np.abs(b - s)


class _BlendState:
    __slots__ = ("fn", "opacity")

    def __init__(self):
        self.fn = None       # None = jalur lama (canvas.paste biasa, identik dengan versi sebelum v2)
        self.opacity = 1.0


_BLEND = _BlendState()


@contextlib.contextmanager
def blend_scope(mode=None, opacity=1.0):
    """Semua blit()/blit_col()/paste_masked() di dalam blok ini memakai blend mode & opasitas ini."""
    fn = BLEND_MODES.get(_ease_key(mode)) if mode else None
    op = clamp01(opacity)
    prev = (_BLEND.fn, _BLEND.opacity)
    if fn is not None or op < 0.999:
        _BLEND.fn = fn or BLEND_MODES["normal"]
        _BLEND.opacity = op
    try:
        yield
    finally:
        _BLEND.fn, _BLEND.opacity = prev


def blend_paste(canvas, src, mask, x, y):
    """Tempel 'src' (gambar RGB seukuran mask, atau tuple warna) lewat 'mask' dengan blend mode aktif."""
    fn, op = _BLEND.fn, _BLEND.opacity
    w, h = mask.size
    x0, y0 = max(x, 0), max(y, 0)
    x1, y1 = min(x + w, canvas.width), min(y + h, canvas.height)
    if x1 <= x0 or y1 <= y0:
        return
    box = (x0 - x, y0 - y, x1 - x, y1 - y)
    base = np.asarray(canvas.crop((x0, y0, x1, y1)), dtype=np.float32)
    m = np.asarray(mask.crop(box), dtype=np.float32) * (op / 255.0)
    if isinstance(src, tuple):
        s = np.array(src[:3], dtype=np.float32)[None, None, :]
    else:
        s = np.asarray(src.crop(box), dtype=np.float32)
    out = base + (fn(base, s) - base) * m[..., None]
    canvas.paste(Image.fromarray(np.clip(out + 0.5, 0, 255).astype(np.uint8)), (x0, y0))


def paste_masked(canvas, img, x, y, mask):
    """canvas.paste(img, (x, y), mask) yang menghormati blend_scope()."""
    if _BLEND.fn is not None:
        blend_paste(canvas, img, mask, int(x), int(y))
    else:
        canvas.paste(img, (int(x), int(y)), mask)


class MaskCanvas:
    """Gambar vektor ke mask 'L' bersupersampling di dalam bbox layar, lalu perkecil (anti-alias)."""

    def __init__(self, box, ss=2):
        x0, y0, x1, y1 = box
        self.x0 = int(math.floor(x0))
        self.y0 = int(math.floor(y0))
        self.w = max(1, int(math.ceil(x1)) - self.x0)
        self.h = max(1, int(math.ceil(y1)) - self.y0)
        self.ss = max(1, int(ss))
        self.img = Image.new("L", (self.w * self.ss, self.h * self.ss), 0)
        self.d = ImageDraw.Draw(self.img)

    def tr(self, arr):
        return (np.asarray(arr, dtype=np.float64) - np.array([self.x0, self.y0], dtype=np.float64)) * self.ss

    def poly(self, arr, fill=255):
        a = self.tr(arr)
        if len(a) >= 3:
            self.d.polygon(a.ravel().tolist(), fill=fill)

    def line(self, arr, width, fill=255, closed=False, round_caps=False):
        a = self.tr(arr)
        if len(a) < 2:
            return
        pts = a.ravel().tolist()
        if closed:
            pts += pts[:2]
        w = max(1, int(round(width * self.ss)))
        self.d.line(pts, fill=fill, width=w, joint="curve")
        if round_caps and w > 2:
            r = w / 2.0
            for x, y in (a[0], a[-1]):
                self.d.ellipse([x - r, y - r, x + r, y + r], fill=fill)

    def circle(self, cx, cy, r, fill=255):
        a = self.tr(np.array([cx, cy]))
        r *= self.ss
        self.d.ellipse([a[0] - r, a[1] - r, a[0] + r, a[1] + r], fill=fill)

    def rrect(self, x0, y0, x1, y1, r, fill=255, outline=None, width=0):
        a = self.tr(np.array([[x0, y0], [x1, y1]]))
        xa, ya, xb, yb = a[0][0], a[0][1], max(a[1][0], a[0][0]), max(a[1][1], a[0][1])
        r = max(0.0, min(r * self.ss, (xb - xa) / 2, (yb - ya) / 2))
        kw = {}
        if outline is not None:
            kw = dict(outline=outline, width=max(1, int(round(width * self.ss))))
        self.d.rounded_rectangle([xa, ya, xb, yb], radius=r, fill=fill, **kw)

    def done(self):
        if self.ss == 1:
            return self.img
        return self.img.resize((self.w, self.h), BOX)


def clip_box(x0, y0, x1, y1, W, H, slack=24):
    x0, y0 = max(x0, -slack), max(y0, -slack)
    x1, y1 = min(x1, W + slack), min(y1, H + slack)
    if x1 - x0 < 2 or y1 - y0 < 2:
        return None
    return (x0, y0, x1, y1)


def draw_text(canvas, xy, text, font, fill, alpha=1.0, anchor="ls", shadow=0, stroke=0):
    """Teks anti-alias dengan alpha & bayangan lembut (tanpa fringe)."""
    if not text or alpha <= 0.01:
        return
    x0, y0, x1, y1 = font.getbbox(text, anchor=anchor, stroke_width=stroke)
    m = 4 + int(shadow * 2) + stroke
    w, h = int(x1 - x0 + 2 * m) + 1, int(y1 - y0 + 2 * m) + 1
    ox, oy = m - x0, m - y0
    tm = Image.new("L", (w, h), 0)
    ImageDraw.Draw(tm).text((ox, oy), text, font=font, fill=255, anchor=anchor, stroke_width=stroke)
    px, py = int(round(xy[0] + x0 - m)), int(round(xy[1] + y0 - m))
    if shadow:
        sm = Image.new("L", (w, h), 0)
        ImageDraw.Draw(sm).text((ox + shadow * 0.5, oy + shadow), text, font=font, fill=255,
                                anchor=anchor, stroke_width=stroke)
        sm = sm.filter(ImageFilter.GaussianBlur(max(1.0, shadow * 0.9)))
        blit_col(canvas, (0, 0, 0), sm, px, py, alpha * 0.7)
    blit_col(canvas, fill, tm, px, py, alpha)


# ============================================================================
# DATA DUNIA (GeoJSON)
# ============================================================================
NAME_KEYS = ("admin", "name", "name_long", "sovereignt", "iso_a2", "iso_a3", "adm0_a3", "iso_a3_eh",
             "iso_a2_eh", "name_en", "abbrev", "formal_en", "brk_a3", "gu_a3")
ALIASES = {
    "usa": "united states of america", "us": "united states of america", "as": "united states of america",
    "united states": "united states of america", "amerika serikat": "united states of america",
    "uk": "united kingdom", "inggris": "united kingdom", "britania raya": "united kingdom",
    "tiongkok": "china", "cina": "china", "rrc": "china", "rusia": "russia", "jepang": "japan",
    "korea selatan": "south korea", "korea utara": "north korea", "kongo": "democratic republic of the congo",
    "drc": "democratic republic of the congo", "dr congo": "democratic republic of the congo",
    "chili": "chile", "jerman": "germany", "prancis": "france", "kanada": "canada", "meksiko": "mexico",
    "brasil": "brazil", "filipina": "philippines", "selandia baru": "new zealand",
    "afrika selatan": "south africa", "arab saudi": "saudi arabia", "uae": "united arab emirates",
    "uni emirat arab": "united arab emirates", "turki": "turkey", "mesir": "egypt", "spanyol": "spain",
    "italia": "italy", "belanda": "netherlands", "swedia": "sweden", "norwegia": "norway",
    "finlandia": "finland", "polandia": "poland", "ukraina": "ukraine", "irak": "iraq",
    "singapura": "singapore", "kuba": "cuba", "hungaria": "hungary", "myanmar (burma)": "myanmar",
    "burma": "myanmar", "ceko": "czechia", "czech republic": "czechia", "swiss": "switzerland",
    "kongo kinshasa": "democratic republic of the congo", "ivory coast": "ivory coast",
    "korea": "south korea", "vietnam": "vietnam", "taiwan": "taiwan",
}


def poly_centroid(ext):
    x, y = ext[:, 0], ext[:, 1]
    x1, y1 = np.roll(x, -1), np.roll(y, -1)
    cr = x * y1 - x1 * y
    A = cr.sum() / 2.0
    if abs(A) < 1e-12:
        return float(x.mean()), float(y.mean()), 0.0
    return float(((x + x1) * cr).sum() / (6 * A)), float(((y + y1) * cr).sum() / (6 * A)), abs(float(A))


def _norm_name(s):
    return re.sub(r"\s+", " ", str(s).strip().lower())


class World:
    """Batas negara (peta dasar) + opsional GeoJSON tambahan (provinsi/kabupaten/zona khusus).
    Fitur tambahan hanya bisa DICARI lewat nama (region/zones); tidak ikut digambar sebagai peta dasar."""

    def __init__(self, path, extras=()):
        if not os.path.isfile(path):
            try:
                from maps.earth_assets import resolve_geojson_path
                path = resolve_geojson_path(path)
            except Exception as _exc:
                logging.warning("[render.py:1156] Exception tertangkap: %s", _exc)
                pass
        self.path = path
        self.ext, self.holes = [], []
        self.feat_polys = collections.defaultdict(list)
        self.index = collections.defaultdict(list)          # nama negara -> fitur
        self.index_extra = collections.defaultdict(list)    # nama wilayah lokal -> fitur
        self._bbs = []
        self._nfeat = 0
        with open(path, "r", encoding="utf-8") as f:
            self._load(json.load(f), extra=False)
        self.n_base = len(self.ext)
        self.extra_info = []
        for ep in extras or ():
            self.add_geojson(ep)
        self._finish()

    def _finish(self):
        self.bb = np.array(self._bbs, dtype=np.float64)

    def add_geojson(self, path):
        """Muat GeoJSON tambahan. Nama diambil dari SEMUA properti bertipe string (mis. name, NAME_1, shapeName,
        WADMPR, nama, provinsi, kabupaten ...) sehingga cukup tulis nama wilayahnya di region/zones."""
        try:
            with open(path, "r", encoding="utf-8") as f:
                gj = json.load(f)
        except Exception as ex:  # noqa: BLE001
            logging.warning("[render.py:1182] Exception tertangkap: %s", ex)
            print(f"[peringatan] GeoJSON tambahan gagal dibaca: {path} ({ex})", flush=True)
            return 0
        n0 = self._nfeat
        self._load(gj, extra=True)
        self._finish()
        n = self._nfeat - n0
        self.extra_info.append((path, n))
        print(f"[data] GeoJSON tambahan: {path} ({n} fitur)", flush=True)
        return n

    def _load(self, gj, extra=False):
        if isinstance(gj, dict) and gj.get("type") == "Feature":
            gj = {"features": [gj]}
        elif isinstance(gj, dict) and gj.get("type") in ("Polygon", "MultiPolygon"):
            gj = {"features": [{"type": "Feature", "properties": {}, "geometry": gj}]}
        target = self.index_extra if extra else self.index
        for feat in gj.get("features", []):
            fi = self._nfeat
            self._nfeat += 1
            props = {str(k).lower(): v for k, v in (feat.get("properties") or {}).items()}
            if extra:
                keys = [k for k, v in props.items() if isinstance(v, str)]
            else:
                keys = NAME_KEYS
            for key in keys:
                v = props.get(key)
                if isinstance(v, str) and v.strip() and v not in ("-99", "-1") and len(v) <= 80:
                    lst = target[_norm_name(v)]
                    if fi not in lst:
                        lst.append(fi)
            geom = feat.get("geometry") or {}
            typ, coords = geom.get("type"), geom.get("coordinates")
            if typ == "Polygon":
                polys = [coords]
            elif typ == "MultiPolygon":
                polys = coords
            else:
                continue
            for poly in polys:
                if not poly or len(poly[0]) < 3:
                    continue
                ext = self._proj(poly[0])
                holes = [self._proj(h) for h in poly[1:] if len(h) >= 3]
                pi = len(self.ext)
                self.ext.append(ext)
                self.holes.append(holes)
                self.feat_polys[fi].append(pi)
                self._bbs.append((ext[:, 0].min(), ext[:, 1].min(), ext[:, 0].max(), ext[:, 1].max()))

    @staticmethod
    def _proj(ring):
        a = np.asarray(ring, dtype=np.float64)[:, :2]
        return np.column_stack([a[:, 0], merc_arr(a[:, 1])])

    def lookup(self, name, layer=None):
        """Cari fitur menurut nama. Negara (peta dasar) didahulukan agar scene lama tidak berubah makna;
        layer="extra" hanya mencari di GeoJSON tambahan, layer="world" hanya negara."""
        n = _norm_name(name)
        n = ALIASES.get(n, n)
        if layer == "extra":
            return self.index_extra.get(n, [])
        r = self.index.get(n, [])
        if not r and layer != "world":
            r = self.index_extra.get(_norm_name(name), [])
        return r

    def visible(self, cam):
        """Viewport culling: indeks poligon yang bbox-nya beririsan dengan kamera (+ salinan antimeridian)."""
        x0, x1 = cam.cx - cam.hw, cam.cx + cam.hw
        y0, y1 = cam.cy - cam.hh, cam.cy + cam.hh
        bb = self.bb[:self.n_base]
        minw = 0.8 / cam.s
        big = ((bb[:, 2] - bb[:, 0]) > minw) | ((bb[:, 3] - bb[:, 1]) > minw)
        vy = (bb[:, 3] >= y0) & (bb[:, 1] <= y1) & big
        out = []
        for off in (-360.0, 0.0, 360.0):
            m = vy & (bb[:, 2] + off >= x0) & (bb[:, 0] + off <= x1)
            out.extend((int(i), off) for i in np.nonzero(m)[0])
        return out


class Cam:
    __slots__ = ("cx", "cy", "span", "s", "W", "H", "hw", "hh")

    def __init__(self, cx, cy, span, W, H):
        self.cx, self.cy, self.span, self.W, self.H = cx, cy, span, W, H
        self.s = W / span
        self.hw = span / 2.0
        self.hh = self.hw * H / W

    def key(self):
        return (round(self.cx, 5), round(self.cy, 5), round(self.span, 5))

    def wxy(self, wx, wy):
        return (wx - self.cx) * self.s + self.W * 0.5, self.H * 0.5 - (wy - self.cy) * self.s

    def wrap(self, lon):
        """Geser bujur ke salinan dunia terdekat dengan pusat kamera (antimeridian)."""
        return lon + 360.0 * round((self.cx - lon) / 360.0)

    def xy(self, lon, lat):
        return self.wxy(self.wrap(lon), merc(lat))

    def ll2px(self, lon, lat):
        return self.xy(lon, lat)

    def arr(self, a, off=0.0):
        o = np.empty((len(a), 2), dtype=np.float64)
        o[:, 0] = (a[:, 0] + off - self.cx) * self.s + self.W * 0.5
        o[:, 1] = self.H * 0.5 - (a[:, 1] - self.cy) * self.s
        return o

    def km_per_px(self, lat):
        return 111.32 * max(0.05, math.cos(math.radians(lat))) / self.s


# ============================================================================
# NORMALISASI SCENE
# ============================================================================
def normalize_scenes(data, audio_dur=0.0):
    try:
        from core.scene_validator import normalize_scene_schema
        data = normalize_scene_schema(data)
    except Exception as _exc:
        logging.warning("[render.py:1306] Exception tertangkap: %s", _exc)
        pass
    meta = data.get("meta", {})
    scenes = sorted(data.get("scenes", []), key=lambda s: float(s.get("start", 0)))
    if not scenes:
        raise SystemExit("scene.json tidak berisi 'scenes'.")
    declared = meta.get("duration")
    last_start = float(scenes[-1].get("start", 0))
    total = float(declared) if declared else max(audio_dur, float(scenes[-1].get("end", 0) or 0), last_start + 8.0)
    prev_to = (0.0, 20.0, 360.0)
    caps = []
    for i, s in enumerate(scenes):
        s["start"] = float(s.get("start", 0))
        if "end" in s and s["end"] is not None:
            s["end"] = float(s["end"])
        else:
            s["end"] = float(scenes[i + 1]["start"]) if i + 1 < len(scenes) else total
        def _parse_cam_pt(val, default_pt):
            if isinstance(val, dict):
                cen = val.get("center") or val.get("pos") or [default_pt[0], default_pt[1]]
                if "span" in val and val["span"] is not None:
                    sp = float(val["span"])
                elif "zoom" in val and val["zoom"] is not None:
                    zv = float(val["zoom"])
                    sp = 360.0 / (2.0 ** max(0.0, zv - 1.0))
                else:
                    sp = float(default_pt[2])
                return [float(cen[0]), float(cen[1]), sp]
            if isinstance(val, (list, tuple)) and len(val) >= 3:
                return [float(v) for v in val[:3]]
            if isinstance(val, (list, tuple)) and len(val) == 2:
                return [float(val[0]), float(val[1]), float(default_pt[2])]
            return list(default_pt)

        cam = s.get("cam") or {}
        if "from" in cam:
            frm_raw = cam["from"]
        elif "center" in cam or "zoom" in cam or "span" in cam:
            frm_raw = cam
        else:
            frm_raw = prev_to
        to_raw = cam.get("to") if cam.get("to") is not None else frm_raw
        f_ = _parse_cam_pt(frm_raw, prev_to)
        t_ = _parse_cam_pt(to_raw, f_)
        while t_[0] - f_[0] > 180.0:  # ambil jalur terpendek melintasi garis tanggal internasional
            t_[0] -= 360.0
        while t_[0] - f_[0] < -180.0:
            t_[0] += 360.0
        s["_from"] = tuple(f_)
        s["_to"] = tuple(t_)
        prev_to = s["_to"]
        for c in listify(s.get("caption")):
            caps.append(c)
    caps += listify(data.get("captions"))
    caps = sorted(caps, key=lambda c: get_t(c))
    for c in caps:
        c.setdefault("until", get_until(c, get_t(c) + 3.0))
    return scenes, caps, total


def wav_duration(path):
    try:
        with wave.open(path, "rb") as w:
            return w.getnframes() / float(w.getframerate())
    except Exception as _exc:
        logging.warning("[render.py:1370] Exception tertangkap: %s", _exc)
        return 0.0


# ============================================================================
# ELEMENT REGISTRY & PLUGIN AUTO-DISCOVERY (v2)
# ============================================================================
class Element:
    """Satu entri registry: nama kunci di scene.json, urutan lapisan (z_index), pemicu SFX bawaan, dokumentasi."""
    __slots__ = ("name", "handler", "z_index", "sfx", "doc", "schema", "example", "plugin", "order")

    def __init__(self, name, handler, z_index, sfx, doc, schema, example, plugin, order):
        self.name, self.handler, self.z_index, self.sfx = name, handler, float(z_index), sfx
        self.doc, self.schema, self.example, self.plugin, self.order = doc, schema or {}, example, plugin, order


class FrameCtx:
    """Konteks satu frame yang diberikan ke handler elemen: fn(R, ctx, it)."""
    __slots__ = ("R", "canvas", "cam", "camkey", "t", "send", "scene")

    def __init__(self, R, canvas, cam, camkey, t, send, scene):
        self.R, self.canvas, self.cam, self.camkey = R, canvas, cam, camkey
        self.t, self.send, self.scene = t, send, scene


ELEMENT_REGISTRY = collections.OrderedDict()   # nama -> Element
_CURRENT_PLUGIN = None                         # nama file plugin yang sedang dimuat (menandai elemen miliknya)


def register_element(name, z_index=50, sfx=None, doc="", schema=None, example=None, replace=False):
    """Daftarkan elemen baru tanpa mengedit file inti.

        @register_element("stickyNote", z_index=75, sfx="paper", doc="...", schema={"text": "isi catatan"},
                          example={"t": 1.0, "text": "Halo", "pos": [0.5, 0.5]})
        def draw_sticky(R, ctx, it):          # R = Renderer, ctx = FrameCtx (canvas, cam, t, send, scene)
            ...

    z_index : urutan lapisan (kecil = digambar lebih dulu / di bawah). Bawaan: region 10, zones 20, route 30,
              markerCircle 40, flow 50, text 60, docCard 70, number 80, barChart 90; caption selalu paling atas.
    sfx     : nama SFX bawaan saat elemen muncul (mis. "paper", "whoosh", "tick", "marker", "pop") atau None.
    example : contoh item (waktu 't' relatif terhadap awal scene) - dipakai oleh --init.
    Item mana pun juga boleh menimpa lapisannya sendiri lewat "z_index" di scene.json."""
    def deco(fn):
        if name in ELEMENT_REGISTRY and not replace:
            print(f"[peringatan] elemen '{name}' sudah terdaftar; abaikan (pakai replace=True untuk menimpa).", file=sys.stderr, flush=True)
            return fn
        ELEMENT_REGISTRY[name] = Element(name, fn, z_index, sfx, doc, schema, example, _CURRENT_PLUGIN,
                                         len(ELEMENT_REGISTRY))
        return fn
    return deco


def _normalize_element_registry():
    for idx, (k, e) in enumerate(list(ELEMENT_REGISTRY.items())):
        if not isinstance(e, Element):
            ELEMENT_REGISTRY[k] = Element(
                getattr(e, "name", k),
                getattr(e, "handler", getattr(e, "fn", None)),
                getattr(e, "z_index", 50),
                getattr(e, "sfx", None),
                getattr(e, "doc", ""),
                getattr(e, "schema", None),
                getattr(e, "example", None),
                getattr(e, "plugin", None),
                getattr(e, "order", idx),
            )


def sorted_elements():
    _normalize_element_registry()
    return sorted(ELEMENT_REGISTRY.values(), key=lambda e: (e.z_index, e.order))


_PLUGINS = {}   # path absolut -> modul (atau None bila gagal)


def default_plugin_dirs(extra=None):
    dirs = []
    if extra:
        dirs.append(os.path.abspath(str(extra)))
    try:
        here = os.path.dirname(os.path.abspath(__file__))
    except NameError as _exc:
        logging.warning("[render.py:1452] Exception tertangkap: %s", _exc)
        here = os.getcwd()
    for base in (os.getcwd(), here):
        d = os.path.join(base, "plugins")
        if d not in dirs:
            dirs.append(d)
    return dirs


def load_plugins(dirs=None, quiet=False):
    """Pindai & muat semua plugins/*.py (abaikan yang berawalan '_'). Aman dipanggil berulang (idempoten).
    Plugin yang error dilewati dengan peringatan; elemen yang sempat didaftarkannya dibatalkan."""
    global _CURRENT_PLUGIN
    loaded = []
    seen_dirs = set()
    for d in (dirs if dirs is not None else default_plugin_dirs()):
        rd = os.path.realpath(d)
        if rd in seen_dirs or not os.path.isdir(rd):
            continue
        seen_dirs.add(rd)
        for path in sorted(glob.glob(os.path.join(rd, "*.py"))):
            base = os.path.basename(path)
            if base.startswith("_") or path in _PLUGINS:
                continue
            if any(os.path.basename(q) == base for q in _PLUGINS):
                continue            # nama file sama di folder lain: yang dimuat lebih dulu (cwd) menang
            before = set(ELEMENT_REGISTRY)
            modname = "render_plugin_" + re.sub(r"\W", "_", os.path.splitext(base)[0])
            try:
                spec = importlib.util.spec_from_file_location(modname, path)
                mod = importlib.util.module_from_spec(spec)
                sys.modules[modname] = mod
                _CURRENT_PLUGIN = base
                spec.loader.exec_module(mod)
                _PLUGINS[path] = mod
                new = [n for n in ELEMENT_REGISTRY if n not in before]
                loaded.append((base, new))
                if not quiet:
                    print(f"[plugin] {base}: {', '.join(new) if new else '(tanpa elemen baru)'}", file=sys.stderr, flush=True)
            except Exception as ex:  # noqa: BLE001
                logging.warning("[render.py:1491] Exception tertangkap: %s", ex)
                _PLUGINS[path] = None
                for n in [n for n in ELEMENT_REGISTRY if n not in before]:
                    del ELEMENT_REGISTRY[n]
                print(f"[peringatan] plugin '{base}' gagal dimuat: {ex!r}", file=sys.stderr, flush=True)
            finally:
                _CURRENT_PLUGIN = None
    return loaded


# ============================================================================
# RENDERER
# ============================================================================
class Renderer:
    def __init__(self, data, cfg):
        self.data = data
        self.meta = data.get("meta", {})
        self.W, self.H = int(cfg["width"]), int(cfg["height"])
        self.fps = float(cfg["fps"])
        self.portrait = self.H > self.W
        # skala UI: acuan 1920 px (lanskap 16:9) atau 1080 px (potret 9:16); meta.ui_scale = pengali bebas
        self.k = (self.W / (1080.0 if self.portrait else 1920.0)) * float(self.meta.get("ui_scale", 1.0))
        self.ss = max(1, int(cfg.get("ssaa", 2)))
        self.locale = self.meta.get("locale", "id")
        for kind, p in (self.meta.get("fonts") or {}).items():
            FONT_OVERRIDE[kind] = p
        font_path.cache_clear()
        get_font.cache_clear()
        orient = "portrait" if self.portrait else "landscape"   # override scene per format: {"portrait": {...}}
        scenes_in = [({**sc, **sc[orient]} if isinstance(sc.get(orient), dict) else sc) for sc in data.get("scenes", [])]
        self.scenes, self.captions, self.total = normalize_scenes(dict(data, scenes=scenes_in),
                                                                  float(cfg.get("audio_dur", 0.0)))
        self.starts = [s["start"] for s in self.scenes]
        self.world = World(cfg["geojson"], cfg.get("extra_geojson") or ())
        self.base_dir = cfg.get("base_dir", ".")
        self._make_textures()
        self._vig = {}
        self._grid_cache = collections.OrderedDict()
        self._base_key, self._base_img = None, None
        self._area_geo, self._area_cache, self._area_cache_key = {}, {}, None
        self._spr = collections.OrderedDict()
        self._card_cache = {}
        self._blueprint = None
        self._shade = None
        self.black = Image.new("RGB", (self.W, self.H), (0, 0, 0))
        self._warned = set()
        self._occupied_boxes = []
        self.ctx = None                      # FrameCtx frame yang sedang digambar (dipakai ent() & par_xy())
        self._plans, self._ease_cache, self._par_ref = {}, {}, {}
        self.assets = ASSETS                 # AssetManager (font, gambar, tekstur kertas) - juga untuk plugin

    # ------------------------------------------------------------ texture / cache
    def _make_textures(self):
        W, H = self.W, self.H
        rng = np.random.RandomState(7)

        def noise(scale):
            h, w = max(2, H // scale), max(2, W // scale)
            n = rng.normal(0, 1, (h, w)).astype(np.float32)
            im = Image.fromarray((n * 40 + 128).clip(0, 255).astype(np.uint8))
            im = im.resize((W, H), BICUBIC) if scale > 1 else im
            return (np.asarray(im, dtype=np.float32) - 128.0) / 40.0

        lo, mid, hi = noise(80), noise(18), noise(1)
        # Clean Editorial Look: tekstur halus tanpa bercak gelap & warna lebih terang
        ocean_n = (lo * 0.4 + mid * 0.3 + hi * 0.35)[..., None] * np.array([0.6, 0.85, 1.0], dtype=np.float32)
        land_n = (lo * 0.8 + mid * 0.5 + hi * 0.45)[..., None] * np.array([1.0, 1.0, 0.9], dtype=np.float32)
        ocean = np.array([15, 34, 56], dtype=np.float32) + ocean_n
        land = np.array([46, 66, 56], dtype=np.float32) + land_n
        self.ocean_tex = Image.fromarray(ocean.clip(0, 255).astype(np.uint8))
        self.land_tex = Image.fromarray(land.clip(0, 255).astype(np.uint8))
        self.border_rgb = (128, 168, 152)
        self.grid_rgb = (175, 212, 235)

    def vignette(self, strength):
        key = round(strength, 2)
        v = self._vig.get(key)
        if v is None:
            W, H = self.W, self.H
            yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
            nx, ny = (xx - W / 2) / (W / 2), (yy - H / 2) / (H / 2)
            r = np.sqrt(nx * nx * 0.85 + ny * ny * 1.15)
            a = np.clip((r - 0.50) / (1.28 - 0.50), 0, 1) ** 1.7 * strength * 255
            v = Image.fromarray(a.astype(np.uint8))
            self._vig[key] = v
        return v

    def blueprint(self):
        if self._blueprint is not None:
            return self._blueprint
        W, H, k = self.W, self.H, self.k
        yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
        r = np.sqrt(((xx - W / 2) / (W / 2)) ** 2 + ((yy - H / 2) / (H / 2)) ** 2)
        base = np.array([17, 68, 152], dtype=np.float32)[None, None, :] * (1.10 - 0.24 * r ** 1.4)[..., None]
        g = np.zeros((H, W), dtype=np.float32)
        minor, major = max(8, int(round(40 * k))), max(40, int(round(200 * k)))
        for step, a in ((minor, 0.10), (major, 0.24)):
            g[(H // 2) % step::step, :] = np.maximum(g[(H // 2) % step::step, :], a)
            g[:, (W // 2) % step::step] = np.maximum(g[:, (W // 2) % step::step], a)
        img = base * (1 - g[..., None]) + 255.0 * g[..., None]
        im = Image.fromarray(img.clip(0, 255).astype(np.uint8))
        d = ImageDraw.Draw(im, "RGBA")
        m = int(38 * k)
        d.rectangle([m, m, W - m, H - m], outline=(255, 255, 255, 80), width=max(1, int(2 * k)))
        for cx, cy in ((m, m), (W - m, m), (m, H - m), (W - m, H - m)):
            d.line([cx - 18 * k, cy, cx + 18 * k, cy], fill=(255, 255, 255, 150), width=max(1, int(2 * k)))
            d.line([cx, cy - 18 * k, cx, cy + 18 * k], fill=(255, 255, 255, 150), width=max(1, int(2 * k)))
        im.paste((0, 0, 0), None, self.vignette(0.45))
        self._blueprint = im
        return im

    def bottom_shade(self):
        if self._shade is None:
            h = int(300 * self.k)
            ramp = (np.linspace(0, 1, h, dtype=np.float32) ** 1.7 * 55).astype(np.uint8)
            self._shade = Image.fromarray(np.repeat(ramp[:, None], self.W, axis=1))
        return self._shade

    def _cache_spr(self, key, builder, cap=64):
        s = self._spr.get(key)
        if s is not None:
            self._spr.move_to_end(key)
            return s
        s = builder()
        self._spr[key] = s
        while len(self._spr) > cap:
            self._spr.popitem(last=False)
        return s

    # ------------------------------------------------------------ kamera & scene
    def scene_at(self, t):
        i = bisect.bisect_right(self.starts, t) - 1
        return self.scenes[max(0, min(i, len(self.scenes) - 1))]

    def cam_at(self, s, t):
        c = s.get("cam") or {}
        t0 = float(c.get("t", s["start"]))
        dur = float(c.get("dur", max(0.001, s["end"] - t0)))
        u = clamp01((t - t0) / max(dur, 1e-6))
        e = self.cam_ease(c)(u)
        f, to = s["_from"], s["_to"]
        cx = lerp(f[0], to[0], e)
        cy = lerp(merc(f[1]), merc(to[1]), e)
        span = math.exp(lerp(math.log(max(f[2], 1e-3)), math.log(max(to[2], 1e-3)), e))
        return Cam(cx, cy, span, self.W, self.H)

    # ------------------------------------------------------------ basemap
    # [ENGINE_CHRONICLE_STUDIO_BG]
    def studio_bg(self, bg_name, opts=None):
        opts = opts or {}
        key = ("studio_bg", bg_name, self.W, self.H, round(float(opts.get("vignette", 0.55)), 2))
        if not hasattr(self, "_studio_bg_cache"):
            self._studio_bg_cache = {}
        if key in self._studio_bg_cache:
            return self._studio_bg_cache[key].copy()

        W, H = self.W, self.H
        yy = np.linspace(0.0, 1.0, H, dtype=np.float32)[:, None]
        xx = np.linspace(0.0, 1.0, W, dtype=np.float32)[None, :]
        dist = np.sqrt(((xx - 0.5) * 1.15) ** 2 + ((yy - 0.48) * 1.15) ** 2)

        if bg_name.startswith("#") and len(bg_name) in (4, 7):
            c = col(bg_name)
            img = Image.new("RGB", (W, H), c)
        elif bg_name == "studio_paper":
            # Warm editorial parchment studio canvas
            r = 243.0 - 16.0 * (dist ** 1.4)
            g = 236.0 - 18.0 * (dist ** 1.4)
            b = 221.0 - 22.0 * (dist ** 1.4)
            arr = np.stack([np.broadcast_to(r, (H, W)), np.broadcast_to(g, (H, W)), np.broadcast_to(b, (H, W))], axis=2)
            rng = np.random.default_rng(42)
            grain = rng.normal(0.0, 3.2, size=(H, W, 1)).astype(np.float32)
            arr = np.clip(arr + grain, 0, 255).astype(np.uint8)
            img = Image.fromarray(arr, "RGB")
            d = ImageDraw.Draw(img)
            pad = max(24, int(min(W, H) * 0.032))
            d.rectangle([pad, pad, W - pad, H - pad], outline=(196, 184, 162), width=max(1, int(self.k)))
        elif bg_name == "dark_grid":
            # Deep obsidian technical studio grid (science, tech, finance)
            spot = np.clip(1.0 - dist * 0.95, 0.0, 1.0)
            r = 13.0 + 18.0 * spot
            g = 18.0 + 26.0 * spot
            b = 28.0 + 38.0 * spot
            arr = np.stack([np.broadcast_to(r, (H, W)), np.broadcast_to(g, (H, W)), np.broadcast_to(b, (H, W))], axis=2)
            img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")
            d = ImageDraw.Draw(img)
            step = max(40, int(round(64 * self.k)))
            for gx in range(0, W, step):
                c_line = (34, 48, 68) if (gx // step) % 4 == 0 else (22, 31, 45)
                d.line([(gx, 0), (gx, H)], fill=c_line, width=1)
            for gy in range(0, H, step):
                c_line = (34, 48, 68) if (gy // step) % 4 == 0 else (22, 31, 45)
                d.line([(0, gy), (W, gy)], fill=c_line, width=1)
        elif bg_name == "archival_bokeh":
            # Warm sepia darkroom backdrop with soft bokeh orbs (biography & history)
            spot = np.clip(1.0 - dist * 1.1, 0.0, 1.0)
            r = 24.0 + 38.0 * spot
            g = 18.0 + 26.0 * spot
            b = 14.0 + 18.0 * spot
            arr = np.stack([np.broadcast_to(r, (H, W)), np.broadcast_to(g, (H, W)), np.broadcast_to(b, (H, W))], axis=2)
            img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")
            orb_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            od = ImageDraw.Draw(orb_layer)
            rng = np.random.default_rng(108)
            for _ in range(18):
                ox = int(rng.integers(0, W))
                oy = int(rng.integers(0, H))
                rad = int(rng.integers(int(35 * self.k), int(140 * self.k)))
                alpha = int(rng.integers(10, 26))
                od.ellipse([ox - rad, oy - rad, ox + rad, oy + rad], fill=(235, 185, 115, alpha))
            orb_layer = orb_layer.filter(ImageFilter.GaussianBlur(radius=max(8.0, 18.0 * self.k)))
            img = Image.alpha_composite(img.convert("RGBA"), orb_layer).convert("RGB")
        elif bg_name == "light_clean":
            # Crisp modern off-white Vox/editorial canvas
            r = 247.0 - 8.0 * dist
            g = 246.0 - 8.0 * dist
            b = 242.0 - 10.0 * dist
            arr = np.stack([np.broadcast_to(r, (H, W)), np.broadcast_to(g, (H, W)), np.broadcast_to(b, (H, W))], axis=2)
            img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")
        else:
            # Default non-map: "editorial_gradient" (cinematic charcoal-slate gradient)
            spot = np.clip(1.0 - dist * 0.9, 0.0, 1.0)
            r = 16.0 + 22.0 * spot
            g = 19.0 + 25.0 * spot
            b = 25.0 + 32.0 * spot
            arr = np.stack([np.broadcast_to(r, (H, W)), np.broadcast_to(g, (H, W)), np.broadcast_to(b, (H, W))], axis=2)
            rng = np.random.default_rng(7)
            grain = rng.normal(0.0, 2.0, size=(H, W, 1)).astype(np.float32)
            img = Image.fromarray(np.clip(arr + grain, 0, 255).astype(np.uint8), "RGB")

        vstr = float(opts.get("vignette", 0.35 if bg_name in ("studio_paper", "light_clean") else 0.62))
        if vstr > 0:
            img.paste((0, 0, 0), None, self.vignette(vstr))
        self._studio_bg_cache[key] = img
        return img.copy()

    def base_canvas(self, cam, bg, opts):
        if bg == "blueprint":
            return self.blueprint().copy()
        if bg == "black":
            return self.black.copy()
        if bg in ("studio_paper", "dark_grid", "editorial_gradient", "archival_bokeh", "light_clean") or (
            isinstance(bg, str) and bg.startswith("#")
        ):
            return self.studio_bg(bg, opts)
        grid_on = bool(opts.get("graticule", True))
        vstr = float(opts.get("vignette", self.meta.get("vignette", 0.78)))
        key = cam.key() + (grid_on, round(vstr, 2))
        if key == self._base_key:
            return self._base_img.copy()
        img = self.draw_map(cam, grid_on, vstr)
        self._base_key, self._base_img = key, img
        return img.copy()

    def simplify(self, ring, bb, cam, off):
        n = len(ring)
        if bb is None:
            size = max(float(np.ptp(ring[:, 0])), float(np.ptp(ring[:, 1])))
        else:
            size = max(bb[2] - bb[0], bb[3] - bb[1])
        target = max(32, int(size * cam.s * 1.2))
        stride = max(1, min(n // target, max(1, n // 3)))
        return cam.arr(ring[::stride], off)

    def draw_map(self, cam, grid_on, vstr):
        W, H, ss = self.W, self.H, self.ss
        land = Image.new("L", (W * ss, H * ss), 0)
        bord = Image.new("L", (W * ss, H * ss), 0)
        dl, db = ImageDraw.Draw(land), ImageDraw.Draw(bord)
        w = self.world
        drawn = []
        for pi, off in w.visible(cam):
            scr = self.simplify(w.ext[pi], w.bb[pi], cam, off) * ss
            pts = scr.ravel().tolist()
            dl.polygon(pts, fill=255)
            drawn.append(pts)
        bw = max(1, int(round(ss * 1.0)))
        for pts in drawn:
            db.line(pts + pts[:2], fill=150, width=bw)
        if ss > 1:
            land = land.resize((W, H), BOX)
            bord = bord.resize((W, H), BOX)
        img = self.ocean_tex.copy()
        img.paste(self.land_tex, (0, 0), land)
        img.paste(self.border_rgb, None, bord)
        if grid_on:
            img.paste(self.grid_rgb, None, self.grid_mask(cam))
        if vstr > 0:
            img.paste((0, 0, 0), None, self.vignette(vstr))
        return img

    def grid_mask(self, cam):
        key = cam.key()
        g = self._grid_cache.get(key)
        if g is not None:
            self._grid_cache.move_to_end(key)
            return g
        W, H = self.W, self.H
        step = 60.0
        for cand in (0.1, 0.25, 0.5, 1, 2, 5, 10, 15, 30, 45, 60):
            if cand >= cam.span / 12.0:
                step = float(cand)
                break
        gm = np.zeros((H, W), dtype=np.uint8)
        major = step * (6 if step < 10 else 2)

        def put_v(x, a):
            xi = int(math.floor(x))
            f = x - xi
            if 0 <= xi < W:
                gm[:, xi] = np.maximum(gm[:, xi], int(a * (1 - f)))
            if 0 <= xi + 1 < W:
                gm[:, xi + 1] = np.maximum(gm[:, xi + 1], int(a * f))

        def put_h(y, a):
            yi = int(math.floor(y))
            f = y - yi
            if 0 <= yi < H:
                gm[yi, :] = np.maximum(gm[yi, :], int(a * (1 - f)))
            if 0 <= yi + 1 < H:
                gm[yi + 1, :] = np.maximum(gm[yi + 1, :], int(a * f))

        lon0 = math.ceil((cam.cx - cam.hw) / step)
        lon1 = math.floor((cam.cx + cam.hw) / step)
        for i in range(lon0, lon1 + 1):
            lon = i * step
            if -180.0001 <= lon <= 180.0001 or True:
                a = 62 if abs(lon % major) < 1e-6 or abs(lon % major - major) < 1e-6 else 34
                put_v((lon - cam.cx) * cam.s + W / 2, a)
        lat_lo = unmerc(cam.cy - cam.hh)
        lat_hi = unmerc(cam.cy + cam.hh)
        l0 = math.ceil(max(lat_lo, -85) / step)
        l1 = math.floor(min(lat_hi, 85) / step)
        for i in range(l0, l1 + 1):
            lat = i * step
            a = 62 if abs(lat % major) < 1e-6 or abs(lat % major - major) < 1e-6 else 34
            put_h(H / 2 - (merc(lat) - cam.cy) * cam.s, a)
        g = Image.fromarray(gm)
        self._grid_cache[key] = g
        while len(self._grid_cache) > 6:
            self._grid_cache.popitem(last=False)
        return g

    # ------------------------------------------------------------ sprite builder
    def pill(self, text, color, size=30):
        def build():
            k, SS = self.k, 3
            font = get_font("sans_bold", int(size * k) * SS)
            txt = str(text).upper()
            tw = font.getlength(txt)
            px, py = int(22 * k * SS), int(11 * k * SS)
            asc, desc = font.getmetrics()
            w, h = int(tw + 2 * px), int(asc + desc + 2 * py)
            m = int(16 * k * SS)
            Wp, Hp = w + 2 * m, h + 2 * m
            off = int(5 * k * SS)
            sh = Image.new("L", (Wp, Hp), 0)
            ImageDraw.Draw(sh).rounded_rectangle([m, m + off, m + w, m + h + off], radius=h // 2, fill=140)
            sh = sh.filter(ImageFilter.GaussianBlur(7 * k * SS))
            body = Image.new("L", (Wp, Hp), 0)
            ImageDraw.Draw(body).rounded_rectangle([m, m, m + w, m + h], radius=h // 2, fill=255)
            fg = (10, 10, 12) if luminance(color) > 150 else (255, 255, 255)
            tm = Image.new("L", (Wp, Hp), 0)
            ImageDraw.Draw(tm).text((m + px, m + py + asc), txt, font=font, fill=255, anchor="ls")
            rgb = Image.new("RGB", (Wp, Hp), color)
            rgb.paste(fg, None, tm)
            layer = rgb.convert("RGBA")
            layer.putalpha(body)
            base = Image.new("RGBA", (Wp, Hp), (0, 0, 0, 0))
            base.putalpha(sh)
            out = Image.alpha_composite(base, layer).resize((Wp // SS, Hp // SS), LANCZOS)
            return Sprite(out, m // SS)
        return self._cache_spr(("pill", str(text), tuple(color), size, self.W), build, 96)

    def panel(self, w, h, r=24, alpha=0.76, color=(6, 11, 18)):
        def build():
            k, SS = self.k, 2
            m = int(34 * k)
            Wp, Hp = (w + 2 * m) * SS, (h + 2 * m) * SS
            rr = int(r * k * SS)
            sh = Image.new("L", (Wp, Hp), 0)
            off = int(8 * k * SS)
            ImageDraw.Draw(sh).rounded_rectangle([m * SS, m * SS + off, (m + w) * SS, (m + h) * SS + off],
                                                 radius=rr, fill=150)
            sh = sh.filter(ImageFilter.GaussianBlur(12 * k * SS))
            body = Image.new("L", (Wp, Hp), 0)
            ImageDraw.Draw(body).rounded_rectangle([m * SS, m * SS, (m + w) * SS, (m + h) * SS], radius=rr,
                                                   fill=int(255 * alpha))
            border = Image.new("L", (Wp, Hp), 0)
            ImageDraw.Draw(border).rounded_rectangle([m * SS, m * SS, (m + w) * SS, (m + h) * SS], radius=rr,
                                                     outline=46, width=2 * SS)
            base = Image.new("RGBA", (Wp, Hp), (0, 0, 0, 0))
            base.putalpha(sh)
            layer = Image.new("RGBA", (Wp, Hp), color + (0,))
            layer.putalpha(body)
            bl = Image.new("RGBA", (Wp, Hp), (255, 255, 255, 0))
            bl.putalpha(border)
            out = Image.alpha_composite(Image.alpha_composite(base, layer), bl)
            out = out.resize((Wp // SS, Hp // SS), LANCZOS)
            return Sprite(out, m)
        spr = self._cache_spr(("panel", w, h, r, alpha, color, self.W), build, 48)
        return spr, spr.m

    def marked_sprite(self, text, kind, size, max_w, fill, hl, align="center", shadow=3, lh=1.25):
        def build():
            font = get_font(kind, int(size))
            lines = layout_marked(text, font, max_w) or [([], 0.0, True)]
            wmax = max(l[1] for l in lines)
            lhp = size * lh
            asc, desc = font.getmetrics()
            m = int(shadow * 3 + 8)
            Wp, Hp = int(math.ceil(wmax)) + 2 * m, int(math.ceil(len(lines) * lhp)) + 2 * m
            mn, mh = Image.new("L", (Wp, Hp), 0), Image.new("L", (Wp, Hp), 0)
            dn, dh = ImageDraw.Draw(mn), ImageDraw.Draw(mh)
            for i, (toks, lw, _) in enumerate(lines):
                by = m + i * lhp + (lhp - (asc + desc)) / 2 + asc
                xo = {"center": (wmax - lw) / 2, "left": 0.0, "right": wmax - lw}.get(align, 0.0)
                for w_, hflag, x, _ww in toks:
                    (dh if hflag else dn).text((m + xo + x, by), w_, font=font, fill=255, anchor="ls")
            sm = ImageChops.lighter(mn, mh)
            sm = ImageChops.offset(sm, int(shadow * 0.5), int(shadow)).filter(
                ImageFilter.GaussianBlur(max(1.0, shadow * 0.9)))
            sm = sm.point(_lut(48))
            base = Image.new("RGBA", (Wp, Hp), (0, 0, 0, 0))
            base.putalpha(sm)
            l1 = Image.new("RGBA", (Wp, Hp), tuple(fill) + (0,))
            l1.putalpha(mn)
            l2 = Image.new("RGBA", (Wp, Hp), tuple(hl) + (0,))
            l2.putalpha(mh)
            out = Image.alpha_composite(Image.alpha_composite(base, l1), l2)
            spr = Sprite(out, m)
            spr.tw, spr.th = wmax, len(lines) * lhp
            return spr
        key = ("mk", str(text), kind, int(size), int(max_w), tuple(fill), tuple(hl), align, shadow, lh)
        return self._cache_spr(key, build, 40)

    # ------------------------------------------------------------ region / zones
    def area_geo(self, it):
        g = self._area_geo.get(id(it))
        if g is not None:
            return g
        polys = []
        names = []
        for kk in ("country", "countries", "name", "names", "area", "areas"):
            v = it.get(kk)
            if isinstance(v, str):
                names.append(v)
            elif isinstance(v, (list, tuple)):
                names += [str(x) for x in v]
        for nm in names:
            fis = self.world.lookup(nm, it.get("layer"))
            if not fis:
                self._warn(f"negara/wilayah tidak ditemukan: {nm!r}")
                continue
            for fi in fis:
                for pi in self.world.feat_polys[fi]:
                    polys.append((self.world.ext[pi], self.world.holes[pi], self.world.bb[pi], fi))
        fid = -1

        def add_ring(lonlat):
            nonlocal fid
            r = np.asarray(lonlat, dtype=np.float64)
            ext = np.column_stack([r[:, 0], merc_arr(r[:, 1])])
            bb = np.array([ext[:, 0].min(), ext[:, 1].min(), ext[:, 0].max(), ext[:, 1].max()])
            polys.append((ext, [], bb, fid))
            fid -= 1

        if it.get("polygon"):
            add_ring(it["polygon"])
        if it.get("circle"):
            lon, lat, rkm = (float(v) for v in it["circle"][:3])
            th = np.linspace(0, 2 * math.pi, 73)[:-1]
            dlat = rkm / 111.32
            dlon = rkm / (111.32 * max(0.05, math.cos(math.radians(lat))))
            add_ring(np.column_stack([lon + dlon * np.cos(th), lat + dlat * np.sin(th)]))
        if it.get("bbox"):
            a, b, c, d = (float(v) for v in it["bbox"][:4])
            add_ring([[a, b], [c, b], [c, d], [a, d]])
        cen = None
        if polys:
            best = {}
            for ext, _h, _bb, fi in polys:
                c = poly_centroid(ext)
                if fi not in best or c[2] > best[fi][2]:
                    best[fi] = c
            wsum = sum(c[2] for c in best.values()) or 1.0
            cen = (sum(c[0] * c[2] for c in best.values()) / wsum, sum(c[1] * c[2] for c in best.values()) / wsum)
        if it.get("labelAt"):
            la = it["labelAt"]
            cen = (float(la[0]), merc(la[1]))
        g = {"polys": polys, "cen": cen}
        self._area_geo[id(it)] = g
        return g

    def resolve_path(self, p):
        """Cari file aset: apa adanya (cwd), lalu relatif terhadap folder scene.json."""
        p = str(p)
        for cand in (p, os.path.join(self.base_dir, p)):
            if os.path.exists(cand):
                return cand
        return p

    def _warn(self, msg):
        if msg not in self._warned:
            self._warned.add(msg)
            print(f"[peringatan] {msg}", flush=True)

    def area_masks(self, cam, g, style, k, lift):
        W, H, kk = self.W, self.H, self.k
        c = np.array(cam.wxy(cam.wrap(g["cen"][0]), g["cen"][1]))
        items = []
        for ext, holes, bb, _fi in g["polys"]:
            for off in (-360.0, 0.0, 360.0):
                if (bb[2] + off < cam.cx - cam.hw or bb[0] + off > cam.cx + cam.hw
                        or bb[3] < cam.cy - cam.hh or bb[1] > cam.cy + cam.hh):
                    continue
                e = self.simplify(ext, bb, cam, off)
                hs = [self.simplify(h, None, cam, off) for h in holes]
                if style == "pop":
                    e = (e - c) * k + c
                    e[:, 1] -= lift
                    hs = [((h - c) * k + c) for h in hs]
                    for h in hs:
                        h[:, 1] -= lift
                items.append((e, hs))
        if not items:
            return None
        allp = np.vstack([e for e, _ in items])
        pad = (90 if style == "glow" else 14) * kk + (24 * kk if style == "pop" else 0)
        box = clip_box(allp[:, 0].min() - pad, allp[:, 1].min() - pad, allp[:, 0].max() + pad,
                       allp[:, 1].max() + pad, W, H)
        if box is None:
            return None
        fill, edge = MaskCanvas(box, self.ss), MaskCanvas(box, self.ss)
        ew = 2.6 * kk
        for e, hs in items:
            fill.poly(e, 255)
            edge.line(e, ew, closed=True)
            for h in hs:
                fill.poly(h, 0)
                edge.line(h, ew, closed=True)
        out = {"x0": fill.x0, "y0": fill.y0, "fill": fill.done(), "edge": edge.done()}
        w_, h_ = fill.w, fill.h
        if style == "pop":
            sh = MaskCanvas(box, 1)
            for e, _hs in items:
                sh.poly(e + np.array([0.0, 11.0 * kk + lift * 0.4]), 255)
            im = sh.done()
            out["shadow"] = im.resize((max(1, w_ // 2), max(1, h_ // 2)), BOX).filter(
                ImageFilter.GaussianBlur(max(1.0, 6 * kk))).resize((w_, h_), BILINEAR)
        elif style == "glow":
            gl = MaskCanvas(box, 1)
            for e, _hs in items:
                gl.poly(e, 255)
            im = gl.done()
            small = im.resize((max(1, w_ // 4), max(1, h_ // 4)), BOX).filter(
                ImageFilter.GaussianBlur(max(1.0, 16 * kk / 4)))
            out["glow"] = small.resize((w_, h_), BILINEAR).point([min(255, int(i * 2.4)) for i in range(256)])
        return out

    def draw_area(self, canvas, cam, camkey, it, t, send, default_style):
        t0, until = get_t(it), get_until(it, send)
        a = env(t, t0, until, 0.35, 0.35)
        if a <= 0:
            return
        g = self.area_geo(it)
        if not g["polys"] or g["cen"] is None:
            return
        style = it.get("style", default_style)
        color = col(it.get("color") or it.get("fill"), RED)
        outline_col = col(it.get("outline"), None)
        user_alpha = float(it["alpha"]) if it.get("alpha") is not None else None
        u = clamp01((t - t0) / float(it.get("dur", 0.8)))
        k = lerp(0.9, 1.0, self.ent(it, legacy=ease_back, new=ease_back)(u)) if style == "pop" else 1.0
        lift = 12 * self.k * self.ent(it, legacy=ease_out)(u) if style == "pop" else 0.0
        if self._area_cache_key != camkey:
            self._area_cache.clear()
            self._area_cache_key = camkey
        ck = (id(it), style)
        m = self._area_cache.get(ck, 0) if u >= 1.0 else 0
        if m == 0:
            m = self.area_masks(cam, g, style, k, lift)
            if u >= 1.0:
                self._area_cache[ck] = m
        if m is not None:
            x0, y0 = m["x0"], m["y0"]
            if style == "pop":
                fa = user_alpha if user_alpha is not None else 0.93
                ec = outline_col if outline_col is not None else WHITE
                blit_col(canvas, (0, 0, 0), m["shadow"], x0, y0, 0.50 * a)
                blit_col(canvas, color, m["fill"], x0, y0, fa * a)
                blit_col(canvas, ec, m["edge"], x0, y0, 0.95 * a)
            elif style == "glow":
                fa = user_alpha if user_alpha is not None else 0.30
                ec = outline_col if outline_col is not None else lighten(color, 0.45)
                pulse = 0.78 + 0.22 * math.sin(t * 2 * math.pi * 0.9)
                blit_col(canvas, color, m["glow"], x0, y0, 0.9 * a * pulse)
                blit_col(canvas, color, m["fill"], x0, y0, fa * a)
                blit_col(canvas, ec, m["edge"], x0, y0, a)
            else:
                fa = user_alpha if user_alpha is not None else 0.40
                ec = outline_col if outline_col is not None else lighten(color, 0.35)
                blit_col(canvas, color, m["fill"], x0, y0, fa * a)
                blit_col(canvas, ec, m["edge"], x0, y0, 0.95 * a)
        label = it.get("label")
        if label:
            lu = clamp01((t - t0 - float(it.get("labelDelay", 0.25))) / 0.45)
            if lu > 0:
                cx, cy = cam.wxy(cam.wrap(g["cen"][0]), g["cen"][1])
                if -0.1 * self.W < cx < 1.1 * self.W and -0.1 * self.H < cy < 1.1 * self.H:
                    spr = self.pill(label, color, int(it.get("labelSize", 30)))
                    x = min(max(cx - spr.w / 2, 16), self.W - 16 - spr.w)
                    y = min(max(cy - spr.h / 2 - lift - (1 - ease_out(lu)) * 14 * self.k, 16), self.H - 16 - spr.h)
                    blit(canvas, spr, x, y, a * clamp01(lu * 1.5), lerp(0.7, 1.0, ease_back(lu)), True)

    # ------------------------------------------------------------ route
    def draw_route(self, canvas, cam, it, t, send):
        t0, until = get_t(it), get_until(it, send)
        a = env(t, t0, until, 0.2, 0.4)
        if a <= 0 or "from" not in it or "to" not in it:
            return
        k = self.k
        u = clamp01((t - t0) / float(it.get("dur", 2.2)))
        e = ease_io(u)
        color = col(it.get("color"), RED)
        w = float(it.get("width", 7)) * k
        f, to = it["from"], it["to"]
        lon1, lon2 = float(f[0]), float(to[0])
        while lon2 - lon1 > 180.0:
            lon2 -= 360.0
        while lon2 - lon1 < -180.0:
            lon2 += 360.0
        shift = 360.0 * round((cam.cx - (lon1 + lon2) / 2.0) / 360.0)
        P0 = np.array([lon1 + shift, merc(f[1])])
        P2 = np.array([lon2 + shift, merc(to[1])])
        d = P2 - P0
        L = float(np.hypot(*d))
        if L < 1e-9:
            return
        nrm = np.array([-d[1], d[0]]) / L
        P1 = (P0 + P2) / 2 + nrm * float(it.get("curve", 0.22)) * L
        S = cam.arr(np.array([P0, P1, P2]))
        approx = (np.hypot(*(S[2] - S[0])) + np.hypot(*(S[1] - S[0])) + np.hypot(*(S[2] - S[1]))) / 2
        n = int(min(400, max(16, approx / 5)))
        tt = np.linspace(0, max(e, 1e-4), n)
        pts = ((1 - tt) ** 2)[:, None] * S[0] + (2 * (1 - tt) * tt)[:, None] * S[1] + (tt ** 2)[:, None] * S[2]
        seg = np.hypot(np.diff(pts[:, 0]), np.diff(pts[:, 1]))
        cum = np.concatenate([[0.0], np.cumsum(seg)])
        total = float(cum[-1])
        pad = w * 3 + 60 * k
        box = clip_box(pts[:, 0].min() - pad, pts[:, 1].min() - pad, pts[:, 0].max() + pad, pts[:, 1].max() + pad,
                       self.W, self.H)
        if box is None:
            return
        mc, ms = MaskCanvas(box, self.ss), MaskCanvas(box, self.ss)
        dash = it.get("dash", [30, 18])
        on, off = float(dash[0]) * k, float(dash[1]) * k
        period = on + off
        phase = (t * float(it.get("march", 28)) * k) % period
        s0 = -phase
        while s0 < total:
            lo, hi = max(s0, 0.0), min(s0 + on, total)
            if hi - lo > 0.5:
                ia = int(np.searchsorted(cum, lo, "right"))
                ib = int(np.searchsorted(cum, hi, "left"))
                xs = np.concatenate([[np.interp(lo, cum, pts[:, 0])], pts[ia:ib, 0], [np.interp(hi, cum, pts[:, 0])]])
                ys = np.concatenate([[np.interp(lo, cum, pts[:, 1])], pts[ia:ib, 1], [np.interp(hi, cum, pts[:, 1])]])
                poly = np.column_stack([xs, ys])
                mc.line(poly, w, round_caps=True)
                ms.line(poly, w + 6 * k, round_caps=True)
            s0 += period
        if total > 2:
            mc.circle(pts[0, 0], pts[0, 1], w * 1.5)
            ms.circle(pts[0, 0], pts[0, 1], w * 1.5 + 3 * k)
            if it.get("arrow", True) and e > 0.03:
                idx = int(np.searchsorted(cum, max(0.0, total - 24 * k)))
                tip = pts[-1]
                dv = tip - pts[min(idx, len(pts) - 2)]
                ln = float(np.hypot(*dv)) or 1.0
                uv = dv / ln
                nv = np.array([-uv[1], uv[0]])
                for mk, grow in ((mc, 0.0), (ms, 4 * k)):
                    La, Wa = 38 * k + grow, 22 * k + grow
                    base = tip - uv * La
                    mk.poly(np.array([tip + uv * grow * 0.5, base + nv * Wa, base - nv * Wa]))
        blit_col(canvas, (0, 0, 0), ms.done(), ms.x0, ms.y0, 0.45 * a)
        blit_col(canvas, color, mc.done(), mc.x0, mc.y0, a)
        label = it.get("label")
        if label and u >= 0.85:
            lu = clamp01((u - 0.85) / 0.15)
            tm = 0.5
            mid = (1 - tm) ** 2 * S[0] + 2 * (1 - tm) * tm * S[1] + tm ** 2 * S[2]
            spr = self.pill(label, color, int(it.get("labelSize", 26)))
            blit(canvas, spr, mid[0] - spr.w / 2, mid[1] - spr.h / 2 - 34 * k, a * lu, lerp(0.8, 1, lu), True)

    # ------------------------------------------------------------ markerCircle
    def draw_marker(self, canvas, cam, it, t, send):
        t0, until = get_t(it), get_until(it, send)
        a = env(t, t0, until, 0.15, 0.4)
        if a <= 0:
            return
        ll = it.get("lonlat") or it.get("pos")
        if not ll:
            return
        k = self.k
        x, y = cam.xy(ll[0], ll[1])
        if "rkm" in it:
            r = float(it["rkm"]) / cam.km_per_px(float(ll[1]))
        else:
            r = float(it.get("r", 64)) * k
        r = max(r, 14 * k)
        if x < -r * 3 or x > self.W + r * 3 or y < -r * 3 or y > self.H + r * 3:
            return
        u = clamp01((t - t0) / float(it.get("dur", 0.9)))
        e = ease_io(u)
        color = col(it.get("color"), YELLOW)
        w = float(it.get("width", 9)) * k
        th_tot = 2 * math.pi * 1.12
        m_ = max(4, int(170 * e))
        th = np.linspace(0, max(e, 1e-3) * th_tot, m_)
        ang = -math.pi * 0.65 + th
        rr = r * (0.95 + 0.08 * th / th_tot) * (1 + 0.014 * np.sin(5 * ang + 1.3) + 0.01 * np.sin(9 * ang))
        px, py = rr * 1.15 * np.cos(ang), rr * 0.92 * np.sin(ang)
        rot = math.radians(-9)
        X = px * math.cos(rot) - py * math.sin(rot)
        Y = px * math.sin(rot) + py * math.cos(rot)
        pts = np.column_stack([x + X, y + Y])
        pad = w * 2 + 6 * k
        box = clip_box(pts[:, 0].min() - pad, pts[:, 1].min() - pad, pts[:, 0].max() + pad, pts[:, 1].max() + pad,
                       self.W, self.H)
        if box is None:
            return
        mc = MaskCanvas(box, self.ss)
        mc.line(pts, w, round_caps=True)
        blit_col(canvas, color, mc.done(), mc.x0, mc.y0, 0.9 * a)
        label = it.get("label")
        if label and u >= 0.8:
            lu = clamp01((u - 0.8) / 0.2)
            spr = self.pill(label, color, int(it.get("labelSize", 26)))
            blit(canvas, spr, x - spr.w / 2, y - r * 1.05 - spr.h - 10 * k, a * lu, lerp(0.8, 1, lu), True)

    # ------------------------------------------------------------ docCard
    def card_sprite(self, it):
        c = self._card_cache.get(id(it))
        if c is not None:
            return c
        k = self.k
        cw = int(float(it.get("w", 640)) * k)
        pad = int(40 * k)
        inner = cw - 2 * pad
        f_head = get_font("mono_bold", 20 * k)
        f_title = get_font("serif_bold", 40 * k)
        f_body = get_font("mono", 27 * k)
        f_foot = get_font("mono", 18 * k)
        ops, rects = [], []
        y = float(pad)
        header, year = str(it.get("header", "")), str(it.get("year", ""))
        if header or year:
            ops.append(("text", pad, y, header.upper(), f_head, (90, 86, 78)))
            if year:
                ops.append(("text_r", cw - pad, y, year, f_head, (90, 86, 78)))
            y += 32 * k
            ops.append(("rule", y, 2))
            y += 22 * k
        if it.get("title"):
            lh = 40 * k * 1.2
            for toks, lw, first in layout_marked(it["title"], f_title, inner):
                for w_, hl, x, ww in toks:
                    ops.append(("text", pad + x, y, w_, f_title, INK))
                y_hl = y
                run = [tk for tk in toks if tk[1]]
                if run:
                    rects.append((pad + run[0][2] - 4 * k, y_hl + lh * 0.12, pad + run[-1][2] + run[-1][3] + 4 * k,
                                  y_hl + lh * 0.98))
                y += lh
            y += 14 * k
        body = it.get("lines", it.get("text", ""))
        if isinstance(body, (list, tuple)):
            body = "\n".join(str(b) for b in body)
        lh = 27 * k * 1.48
        for idx, (toks, lw, first) in enumerate(layout_marked(body, f_body, inner)):
            if first and idx > 0:
                y += lh * 0.45
            for w_, hl, x, ww in toks:
                ops.append(("text", pad + x, y, w_, f_body, INK))
            # kelompokkan token hl berurutan jadi satu bar stabilo
            run = []
            for tk in toks + [(None, False, 0, 0)]:
                if tk[1]:
                    run.append(tk)
                elif run:
                    rects.append((pad + run[0][2] - 5 * k, y + lh * 0.06, pad + run[-1][2] + run[-1][3] + 5 * k,
                                  y + lh * 0.96))
                    run = []
            y += lh
        if it.get("source"):
            y += 8 * k
            ops.append(("rule", y, 1))
            y += 14 * k
            ops.append(("text", pad, y, str(it["source"]), f_foot, (110, 105, 96)))
            y += 26 * k
        if it.get("stamp") and not it.get("source"):
            y += 56 * k  # ruang untuk stempel supaya tidak menimpa teks
        ch = int(y + pad * 0.9)
        # seed stabil (crc32) agar serat kertas sama di semua worker; tekstur di-cache oleh AssetManager
        seed = zlib.crc32((str(it.get("header", "")) + str(it.get("title", ""))).encode("utf-8")) % 10000
        paper = ASSETS.paper(cw, ch, 20 * k, seed)

        def paint(img, with_hl):
            d = ImageDraw.Draw(img)
            if with_hl:
                for j, (x0, y0, x1, y1) in enumerate(rects):
                    jit = ((j * 37) % 5 - 2) * 0.6 * k
                    d.rounded_rectangle([x0, y0 + jit, x1, y1 + jit * 0.5], radius=3 * k, fill=(255, 226, 52))
            for op in ops:
                if op[0] == "text":
                    d.text((op[1], op[2]), op[3], font=op[4], fill=op[5], anchor="la")
                elif op[0] == "text_r":
                    d.text((op[1], op[2]), op[3], font=op[4], fill=op[5], anchor="ra")
                elif op[0] == "rule":
                    d.line([pad, op[1], cw - pad, op[1]], fill=(120, 114, 104), width=max(1, int(op[2] * k)))
            if it.get("stamp"):
                sf = get_font("sans_bold", 56 * k)
                tw = sf.getlength(str(it["stamp"]).upper())
                sw, sh_ = int(tw + 44 * k), int(96 * k)
                st = Image.new("L", (sw, sh_), 0)
                sd = ImageDraw.Draw(st)
                sd.rounded_rectangle([2, 2, sw - 3, sh_ - 3], radius=8 * k, outline=255, width=max(3, int(5 * k)))
                sd.text((sw / 2, sh_ / 2 + 2 * k), str(it["stamp"]).upper(), font=sf, fill=255, anchor="mm")
                st = st.rotate(14, resample=BICUBIC, expand=True).point(_lut(50))
                img.paste((190, 30, 40), (int(cw - st.width - pad * 0.4), int(ch - st.height - pad * 0.6)), st)

        plain, hl_img = paper.copy(), paper.copy()
        paint(plain, False)
        paint(hl_img, True)
        cmask = Image.new("L", (cw, ch), 0)
        ImageDraw.Draw(cmask).rounded_rectangle([0, 0, cw - 1, ch - 1], radius=int(3 * k), fill=255)
        angle = float(it.get("tilt", -2.5))

        def rot(img):
            rg = img.convert("RGBA")
            rg.putalpha(cmask)
            return rg.rotate(angle, resample=BICUBIC, expand=True)

        rp, rh = rot(plain), rot(hl_img)
        alpha_rot = rp.getchannel("A")
        rw, rhh = rp.size
        sm = int(46 * k)
        sh_img = Image.new("L", (rw + 2 * sm, rhh + 2 * sm), 0)
        sh_img.paste(alpha_rot, (sm + int(10 * k), sm + int(18 * k)))
        sh_img = sh_img.filter(ImageFilter.GaussianBlur(15 * k)).point(_lut(40))
        c = {"plain": rp.convert("RGB"), "hl": rh.convert("RGB"), "alpha": alpha_rot, "shadow": sh_img, "sm": sm,
             "size": (rw, rhh), "card": (cw, ch), "rects": rects, "angle": angle}
        self._card_cache[id(it)] = c
        return c

    def draw_card(self, canvas, it, t, send):
        t0, until = get_t(it), get_until(it, send)
        a = env(t, t0, until, 0.45, 0.35)
        if a <= 0:
            return
        k = self.k
        c = self.card_sprite(it)
        pos = it.get("pos", "center")
        if self.portrait:   # 9:16: kiri/kanan tidak muat berdampingan -> disusun atas/bawah
            named = {"left": (0.5, 0.32), "right": (0.5, 0.62), "center": (0.5, 0.45),
                     "tl": (0.5, 0.3), "tr": (0.5, 0.3), "bl": (0.5, 0.6), "br": (0.5, 0.6)}
        else:
            named = {"left": (0.27, 0.45), "right": (0.73, 0.45), "center": (0.5, 0.45),
                     "tl": (0.27, 0.3), "tr": (0.73, 0.3), "bl": (0.27, 0.6), "br": (0.73, 0.6)}
        fx, fy = named.get(pos, (0.5, 0.45)) if isinstance(pos, str) else (float(pos[0]), float(pos[1]))
        rw, rh = c["size"]
        sdur, sdist = self.enter_params(it, 0.6, 80.0)
        slide = (1 - self.ent(it)(clamp01((t - t0) / sdur))) * sdist * k
        dx = -slide if fx < 0.5 else slide
        pcx, pcy = self.par_xy(it, fx * self.W, fy * self.H, t0, t)
        x = pcx - rw / 2 + dx
        y = pcy - rh / 2 + slide * 0.35
        blit_col(canvas, (0, 0, 0), c["shadow"], x - c["sm"], y - c["sm"], a)
        hp = clamp01((t - float(it.get("hlAt", t0 + 0.9))) / float(it.get("hlDur", 0.9)))
        if hp <= 0 or not c["rects"]:
            img = c["plain"]
        elif hp >= 1:
            img = c["hl"]
        else:
            cw, ch = c["card"]
            mk = Image.new("L", (cw, ch), 0)
            md = ImageDraw.Draw(mk)
            n = len(c["rects"])
            for i, (x0, y0, x1, y1) in enumerate(c["rects"]):
                p = ease_out(clamp01(hp * min(n, 4) - i * (min(n, 4) / max(n, 1))))
                if p > 0:
                    md.rectangle([x0, y0 - 2, x0 + (x1 - x0) * p, y1 + 2], fill=255)
            mk = mk.rotate(c["angle"], resample=BILINEAR, expand=True)
            img = Image.composite(c["hl"], c["plain"], mk)
        m = scale_mask(c["alpha"], a)
        if m is not None:
            paste_masked(canvas, img, int(round(x)), int(round(y)), m)

    # ------------------------------------------------------------ number / bar / text / flow
    def draw_number(self, canvas, it, t, send):
        t0, until = get_t(it), get_until(it, send)
        a = env(t, t0, until, 0.3, 0.4)
        if a <= 0:
            return
        k, W, H = self.k, self.W, self.H
        fx, fy = it.get("pos", [0.5, 0.45])
        cx, cy = fx * W, fy * H
        cx, cy = self.par_xy(it, cx, cy, t0, t)
        size = int(float(it.get("size", 210)) * k)
        f = get_font("sans_bold", size)
        fs = get_font("sans_bold", int(size * 0.55))
        v0, v1, dec = float(it.get("from", 0)), float(it.get("to", 100)), int(it.get("decimals", 0))
        u = min(1.0, self.ent(it, legacy=ease_out)(clamp01((t - t0 - 0.1) / float(it.get("dur", 1.8)))))
        cur = fmt_num(lerp(v0, v1, u), dec, self.locale)
        fin = fmt_num(v1, dec, self.locale)
        pre, suf = str(it.get("prefix", "")), str(it.get("suffix", ""))
        wp = f.getlength(pre) if pre else 0.0
        wn = f.getlength(fin)
        ws = fs.getlength(suf) if suf else 0.0
        gap = 10 * k if suf else 0.0
        total = wp + wn + gap + ws
        lab = None
        if it.get("label"):
            lab = self.marked_sprite(it["label"], "sans_bold", int(44 * k), 0.7 * W, WHITE, YELLOW, "center", 3)
        block_h = size * 0.78 + ((lab.th + 20 * k) if lab else 0)
        top = cy - block_h / 2
        sdur, sdist = self.enter_params(it, 0.5, 24.0)
        slide = (1 - self.ent(it)(clamp01((t - t0) / sdur))) * sdist * k
        if it.get("panel", True):
            pw = int(max(total, lab.tw if lab else 0) + 150 * k)
            ph = int(block_h + 96 * k)
            spr, m = self.panel(pw, ph)
            blit(canvas, spr, cx - pw / 2 - m, cy - ph / 2 - m + slide, a)
        base = top + size * 0.78 + slide
        xl = cx - total / 2
        cmain = col(it.get("color"), WHITE)
        csuf = col(it.get("suffixColor", it.get("hl")), YELLOW)
        sh = max(2, int(4 * k))
        if pre:
            draw_text(canvas, (xl, base), pre, f, cmain, a, "ls", sh)
        draw_text(canvas, (xl + wp + wn, base), cur, f, cmain, a, "rs", sh)
        if suf:
            draw_text(canvas, (xl + wp + wn + gap, base), suf, fs, csuf, a, "ls", sh)
        if lab:
            blit(canvas, lab, cx - lab.w / 2, base + 12 * k - lab.m, a)

    def draw_bars(self, canvas, it, t, send):
        t0, until = get_t(it), get_until(it, send)
        a = env(t, t0, until, 0.3, 0.4)
        bars = it.get("bars", [])
        if a <= 0 or not bars:
            return
        k, W, H = self.k, self.W, self.H
        unit = str(it.get("unit", "%"))
        vals = [float(b.get("value", 0)) for b in bars]
        vmax = float(it.get("max", 100.0 if unit == "%" else max(vals) * 1.15))
        title = str(it.get("title", ""))
        dur = float(it.get("dur", 1.3))
        ef = self.ent(it, legacy=ease_out)
        fx, fy = it.get("pos", [0.5, 0.48])
        cx, cy = fx * W, fy * H
        cx, cy = self.par_xy(it, cx, cy, t0, t)
        dec = int(it.get("decimals", 0))
        pal = [RED, (96, 165, 250), (148, 163, 184), (52, 211, 153), (251, 191, 36), (192, 132, 252)]
        ft = get_font("sans_bold", int(34 * k))
        fl = get_font("sans_bold", int(29 * k))
        fv = get_font("mono_bold", int(34 * k))
        w = int(float(it.get("w", 1000)) * k)
        sh = 2

        def bar_col(i, b):
            return col(b.get("color"), pal[min(i, len(pal) - 1)])

        if it.get("orient", "h") == "h":
            rowh, gap = int(52 * k), int(26 * k)
            head = int(86 * k) if title else int(34 * k)
            h = head + len(bars) * (rowh + gap) + int(12 * k)
            spr, m = self.panel(w, h)
            x0, y0 = cx - w / 2, cy - h / 2
            blit(canvas, spr, x0 - m, y0 - m, a)
            if title:
                draw_text(canvas, (x0 + 40 * k, y0 + 58 * k), title, ft, WHITE, a, "ls", sh)
            lab_w = max(fl.getlength(str(b.get("label", ""))) for b in bars) + 28 * k
            bx = x0 + 40 * k + lab_w
            bwm = w - 80 * k - lab_w - 150 * k
            for i, b in enumerate(bars):
                p = min(1.0, ef(clamp01((t - t0 - 0.3 - i * 0.15) / dur)))
                vcur = vals[i] * p
                yy = y0 + head + i * (rowh + gap)
                tr = MaskCanvas((bx, yy, bx + bwm, yy + rowh), self.ss)
                tr.rrect(bx, yy, bx + bwm, yy + rowh, rowh / 2)
                blit_col(canvas, WHITE, tr.done(), tr.x0, tr.y0, 0.10 * a)
                bw_ = max(0.0, bwm * vcur / vmax)
                if bw_ > 2:
                    mb = MaskCanvas((bx, yy, bx + bw_, yy + rowh), self.ss)
                    mb.rrect(bx, yy, bx + bw_, yy + rowh, rowh / 2)
                    blit_col(canvas, bar_col(i, b), mb.done(), mb.x0, mb.y0, a)
                draw_text(canvas, (x0 + 40 * k, yy + rowh * 0.70), str(b.get("label", "")), fl, WHITE, a, "ls", sh)
                vs = fmt_num(vcur, dec, self.locale) + unit
                draw_text(canvas, (bx + bw_ + 16 * k, yy + rowh * 0.72), vs, fv,
                          YELLOW if (i == 0 or b.get("hl")) else WHITE, a, "ls", sh)
        else:
            h = int(float(it.get("h", 640)) * k)
            spr, m = self.panel(w, h)
            x0, y0 = cx - w / 2, cy - h / 2
            blit(canvas, spr, x0 - m, y0 - m, a)
            head = int(86 * k) if title else int(30 * k)
            foot = int(70 * k)
            if title:
                draw_text(canvas, (x0 + 40 * k, y0 + 58 * k), title, ft, WHITE, a, "ls", sh)
            n = len(bars)
            slot = (w - 80 * k) / n
            bw_ = slot * 0.56
            base_y = y0 + h - foot
            plot_h = h - head - foot - 60 * k
            for i, b in enumerate(bars):
                p = min(1.0, ef(clamp01((t - t0 - 0.3 - i * 0.15) / dur)))
                vcur = vals[i] * p
                xc = x0 + 40 * k + slot * (i + 0.5)
                bh = plot_h * vcur / vmax
                if bh > 2:
                    mb = MaskCanvas((xc - bw_ / 2, base_y - bh, xc + bw_ / 2, base_y), self.ss)
                    mb.rrect(xc - bw_ / 2, base_y - bh, xc + bw_ / 2, base_y + 12 * k, 10 * k)
                    blit_col(canvas, bar_col(i, b), mb.done(), mb.x0, mb.y0, a)
                vs = fmt_num(vcur, dec, self.locale) + unit
                draw_text(canvas, (xc, base_y - bh - 14 * k), vs, fv, YELLOW if (i == 0 or b.get("hl")) else WHITE,
                          a, "ms", sh)
                draw_text(canvas, (xc, base_y + 44 * k), str(b.get("label", "")), fl, WHITE, a, "ms", sh)

    def draw_text_el(self, canvas, it, t, send):
        t0, until = get_t(it), get_until(it, send)
        a = env(t, t0, until, 0.4, 0.4)
        if a <= 0 or not it.get("text"):
            return
        k, W, H = self.k, self.W, self.H
        fx, fy = it.get("pos", [0.5, 0.5])
        size = int(float(it.get("size", 72)) * k)
        maxw = float(it.get("w", 0.8)) * W
        spr = self.marked_sprite(it["text"], it.get("font", "sans_bold"), size, maxw, col(it.get("color"), WHITE),
                                 col(it.get("hl"), YELLOW), it.get("align", "center"), 4)
        sdur, sdist = self.enter_params(it, 0.5, 22.0)
        slide = (1 - self.ent(it)(clamp01((t - t0) / sdur))) * sdist * k
        px, py = self.par_xy(it, fx * W, fy * H, t0, t)
        x, y = px - spr.w / 2, py - spr.h / 2 + slide
        if it.get("panel"):
            pw, ph = int(spr.tw + 120 * k), int(spr.th + 70 * k)
            ps, m = self.panel(pw, ph)
            blit(canvas, ps, px - pw / 2 - m, py - ph / 2 - m + slide, a)
        blit(canvas, spr, x, y, a)

    def draw_flow(self, canvas, it, t, send):
        t0, until = get_t(it), get_until(it, send)
        a = env(t, t0, until, 0.2, 0.4)
        if a <= 0:
            return
        k, W, H = self.k, self.W, self.H
        stg = float(it.get("stagger", 0.55))
        ef = self.ent(it, legacy=ease_out)
        geo = {}
        for i, n in enumerate(it.get("nodes", [])):
            nid = str(n.get("id", i))
            fx, fy = n.get("pos", [0.5, 0.5])
            pcx, pcy = self.par_xy(it, fx * W, fy * H, t0, t)
            geo[nid] = dict(cx=pcx, cy=pcy, w=float(n.get("w", 300)) * k, h=float(n.get("h", 116)) * k,
                            t=t0 + 0.2 + i * stg, n=n)

        def edge_pt(g, dx, dy):
            tx = (g["w"] / 2) / abs(dx) if abs(dx) > 1e-9 else 1e9
            ty = (g["h"] / 2) / abs(dy) if abs(dy) > 1e-9 else 1e9
            tt = min(tx, ty)
            return np.array([g["cx"] + dx * tt, g["cy"] + dy * tt])

        for e in it.get("edges", []):
            if isinstance(e, (list, tuple)):
                fr, to, lbl, ecol = str(e[0]), str(e[1]), None, None
            else:
                fr, to, lbl, ecol = str(e["from"]), str(e["to"]), e.get("label"), e.get("color")
            A, B = geo.get(fr), geo.get(to)
            if not A or not B:
                self._warn(f"flow: node tidak ditemukan pada edge {fr}->{to}")
                continue
            te = A["t"] + 0.3
            p = ease_io(clamp01((t - te) / 0.45))
            if p <= 0:
                continue
            dv = np.array([B["cx"] - A["cx"], B["cy"] - A["cy"]])
            ln = float(np.hypot(*dv)) or 1.0
            uv = dv / ln
            p0 = edge_pt(A, uv[0], uv[1]) + uv * 8 * k
            p1 = np.array([B["cx"], B["cy"]]) - edge_pt(B, uv[0], uv[1]) + np.array([B["cx"], B["cy"]])
            p1 = np.array([B["cx"], B["cy"]]) - (edge_pt(B, uv[0], uv[1]) - np.array([B["cx"], B["cy"]])) * -1
            # titik ujung = batas kotak B di sisi A
            p1 = np.array([B["cx"], B["cy"]]) - uv * (np.hypot(*(edge_pt(B, uv[0], uv[1]) - np.array([B["cx"], B["cy"]]))) + 8 * k)
            cur = p0 + (p1 - p0) * p
            wl = 4 * k
            box = clip_box(min(p0[0], cur[0]) - 40 * k, min(p0[1], cur[1]) - 40 * k,
                           max(p0[0], cur[0]) + 40 * k, max(p0[1], cur[1]) + 40 * k, W, H)
            if box is None:
                continue
            mc = MaskCanvas(box, self.ss)
            tail = cur - uv * 20 * k if p > 0.12 else cur
            mc.line(np.array([p0, tail]), wl, round_caps=True)
            if p > 0.1:
                nv = np.array([-uv[1], uv[0]])
                base = cur - uv * 26 * k
                mc.poly(np.array([cur, base + nv * 13 * k, base - nv * 13 * k]))
            blit_col(canvas, col(ecol, (170, 215, 255)), mc.done(), mc.x0, mc.y0, a)
            if lbl and p >= 1.0:
                mid = (p0 + p1) / 2
                ls = self.marked_sprite(lbl, "mono", int(22 * k), 400 * k, (210, 230, 255), YELLOW, "center", 2)
                blit(canvas, ls, mid[0] - ls.w / 2, mid[1] - ls.h - 8 * k, a)
        for nid, g in geo.items():
            nr = ef((t - g["t"]) / 0.35)
            na = clamp01(nr)   # alpha tidak boleh overshoot; posisi boleh
            if na <= 0:
                continue
            n = g["n"]
            dy = (1 - nr) * 16 * k
            x0, y0 = g["cx"] - g["w"] / 2, g["cy"] - g["h"] / 2 + dy
            x1, y1 = x0 + g["w"], y0 + g["h"]
            box = clip_box(x0 - 6, y0 - 6, x1 + 6, y1 + 6, W, H)
            if box is None:
                continue
            hlc = bool(n.get("hl"))
            ccol = col(n.get("color"), YELLOW if hlc else WHITE)
            mf, mb = MaskCanvas(box, self.ss), MaskCanvas(box, self.ss)
            mf.rrect(x0, y0, x1, y1, 14 * k)
            mb.rrect(x0, y0, x1, y1, 14 * k, fill=0, outline=255, width=3 * k)
            blit_col(canvas, (8, 30, 80), mf.done(), mf.x0, mf.y0, 0.55 * a * na)
            blit_col(canvas, ccol, mf.done(), mf.x0, mf.y0, (0.14 if hlc else 0.07) * a * na)
            blit_col(canvas, ccol, mb.done(), mb.x0, mb.y0, a * na)
            ts = self.marked_sprite(n.get("text", ""), "mono_bold", int(float(n.get("size", 25)) * k),
                                    g["w"] - 28 * k, WHITE, YELLOW, "center", 2)
            blit(canvas, ts, g["cx"] - ts.w / 2, g["cy"] - ts.h / 2 + dy, a * na)

    # ------------------------------------------------------------ caption
    def reset_layout_boxes(self, t=None, scene=None):
        self._occupied_boxes = []
        # Reservasi zona judul kiri atas
        self._occupied_boxes.append((0.0, 0.0, self.W * 0.46, self.H * 0.22))
        # Reservasi zona maskedTitle aktif di scene agar cityPin (z=44) tidak menumpuk
        if t is not None and isinstance(scene, dict):
            for mt in listify(scene.get("maskedTitle")):
                if isinstance(mt, dict) and get_t(mt, scene.get("start", 0.0)) <= t < get_until(mt, scene.get("end", t + 1.0)):
                    pos = mt.get("pos") or [0.05, 0.06]
                    px = float(pos[0]) * self.W
                    py = float(pos[1]) * self.H
                    self._occupied_boxes.append((max(0.0, px - 12 * self.k), max(0.0, py - 8 * self.k),
                                                 min(self.W, px + self.W * 0.52), min(self.H, py + 120 * self.k)))
        # Reservasi zona subtitle bawah jika caption aktif pada detik t
        if t is not None:
            for c in self.captions:
                if get_t(c) <= t < float(c["until"]) and c.get("text"):
                    cb = self.meta.get("caption_bottom")
                    bottom = float(cb) * self.H if cb is not None else (0.235 * self.H if self.portrait else 52 * self.k)
                    box_h = 135 * self.k
                    self._occupied_boxes.append((self.W * 0.05, self.H - bottom - box_h, self.W * 0.95, self.H - max(4.0, bottom - 24 * self.k)))
                    break

    def reserve_layout_box(self, box):
        self._occupied_boxes.append(tuple(float(v) for v in box))

    def box_overlaps(self, box, pad=6.0):
        x0, y0, x1, y1 = box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad
        for ox0, oy0, ox1, oy1 in self._occupied_boxes:
            if x0 < ox1 and x1 > ox0 and y0 < oy1 and y1 > oy0:
                return True
        return False

    def draw_caption(self, canvas, t):
        cap = None
        for c in self.captions:
            if get_t(c) <= t < float(c["until"]):
                cap = c
            elif get_t(c) > t:
                break
        if cap is None or not cap.get("text"):
            return
        k = self.k
        t0, t1 = get_t(cap), float(cap["until"])
        a = clamp01((t - t0) / 0.12) * clamp01((t1 - t) / 0.12)
        if a <= 0:
            return
        spr = self.marked_sprite(cap["text"], "sans_bold", int(50 * k), 0.76 * self.W, WHITE, YELLOW, "center", 3,
                                 1.22)
        shade = self.bottom_shade()
        blit_col(canvas, (0, 0, 0), shade, 0, self.H - shade.height, a * 0.75)
        rise = (1 - ease_out((t - t0) / 0.2)) * 10 * k
        cb = self.meta.get("caption_bottom")   # pecahan tinggi layar; potret: di atas zona UI Shorts/Reels
        bottom = float(cb) * self.H if cb is not None else (0.235 * self.H if self.portrait else 52 * k)
        blit(canvas, spr, (self.W - spr.w) / 2, self.H - bottom - spr.h + spr.m * 0.5 + rise, a)

    # ------------------------------------------------------------ easing masuk (v2)
    def _ease_spec(self, spec):
        """Spec easing -> fungsi (di-cache). None bila tidak dikenal (diberi peringatan sekali)."""
        try:
            key = json.dumps(spec, sort_keys=True, default=str)
        except (TypeError, ValueError) as _exc:
            logging.warning("[render.py:2689] Exception tertangkap: %s", _exc)
            key = repr(spec)
        if key in self._ease_cache:
            return self._ease_cache[key]
        f = make_easing(spec)
        if f is None:
            self._warn(f"easing tidak dikenal: {spec!r} (dipakai bawaan {EASE_DEFAULT_NAME})")
        self._ease_cache[key] = f
        return f

    def ent(self, it, legacy=ease_out, new=None):
        """Fungsi easing untuk animasi MASUK elemen 'it'.
        Urutan: it['easing'] > scene['easing'] > meta['easing'] > bawaan baru (easeOutExpo).
        "linear" (atau "legacy") = perilaku lama persis: mengembalikan fungsi 'legacy' milik pemanggil."""
        spec = it.get("easing")
        if spec is None and self.ctx is not None:
            spec = self.ctx.scene.get("easing")
        if spec is None:
            spec = self.meta.get("easing")
        dflt = new or EASE_DEFAULT_FN
        if spec is None:
            return dflt
        if is_legacy_ease(spec):
            return legacy
        return self._ease_spec(spec) or dflt

    @staticmethod
    def enter_params(it, dur, dist):
        """Durasi & jarak luncur animasi masuk; bisa ditimpa lewat 'enterDur' / 'enterDist'."""
        try:
            d = float(it.get("enterDur", dur))
        except (TypeError, ValueError) as _exc:
            logging.warning("[render.py:2720] Exception tertangkap: %s", _exc)
            d = dur
        try:
            s = float(it.get("enterDist", dist))
        except (TypeError, ValueError) as _exc:
            logging.warning("[render.py:2724] Exception tertangkap: %s", _exc)
            s = dist
        return max(1e-3, d), s

    def cam_ease(self, c):
        """Easing kamera. 'easing' (pustaka baru) mengalahkan 'ease' lama (cubic|linear|out). Default tetap cubic in-out."""
        spec = c.get("easing")
        if spec is not None:
            f = self._ease_spec(spec)
            if f is not None:
                return f
        ease = c.get("ease", "cubic")
        if ease == "linear":
            return clamp01
        if ease == "out":
            return ease_out
        return ease_io

    # ------------------------------------------------------------ parallax 2.5D (v2)
    def _par_cfg(self, it):
        cfg = {"strength": 0.10, "zoom": 0.05, "limit": 0.22, "ref": "appear"}
        for src in (self.meta.get("parallax"), self.ctx.scene.get("parallax") if self.ctx else None, it.get("parallax")):
            if src is False:
                return None
            if isinstance(src, dict):
                cfg.update(src)
            elif isinstance(src, (int, float)) and not isinstance(src, bool):
                cfg["strength"] = float(src)
        return cfg

    def par_xy(self, it, x, y, t0, t):
        """Geser titik layar (x, y) menurut gerak kamera bila elemen punya 'z_depth'.
        Tanpa z_depth (atau 0) -> (x, y) tidak berubah, jadi scene lama identik dengan versi sebelumnya.
        Model: peta bergeser sebesar D px akibat pan kamera sejak titik acuan; elemen ber-z_depth z bergeser
        D * strength * z (dibatasi lembut oleh 'limit' x lebar layar), dan melebar/menyempit dari pusat layar
        mengikuti zoom (exp(ln(zoom_kamera) * zoom * z)). Acuan = saat elemen muncul ("ref":"appear")
        atau awal scene ("ref":"scene"), jadi elemen tidak melompat ketika muncul."""
        zd = it.get("z_depth")
        ctx = self.ctx
        if zd is None or ctx is None:
            return x, y
        try:
            zd = float(zd)
        except (TypeError, ValueError) as _exc:
            logging.warning("[render.py:2767] Exception tertangkap: %s", _exc)
            return x, y
        if zd == 0.0:
            return x, y
        pc = self._par_cfg(it)
        if pc is None:
            return x, y
        s = ctx.scene
        t_ref = s["start"] if str(pc.get("ref", "appear")).lower() == "scene" else min(max(t0, s["start"]), ctx.t)
        rk = (id(s), round(t_ref, 4))
        c0 = self._par_ref.get(rk)
        if c0 is None:
            if len(self._par_ref) > 64:
                self._par_ref.clear()
            c0 = self._par_ref[rk] = self.cam_at(s, t_ref)
        cam = ctx.cam
        st = float(pc.get("strength", 0.10)) * zd
        lim = max(1.0, float(pc.get("limit", 0.22)) * self.W)
        dx = lim * math.tanh((c0.cx - cam.cx) * cam.s * st / lim)
        dy = lim * math.tanh(-(c0.cy - cam.cy) * cam.s * st / lim)
        lam = math.log(max(cam.s, 1e-9) / max(c0.s, 1e-9))
        zs = min(1.6, max(0.6, math.exp(max(-3.0, min(3.0, lam)) * float(pc.get("zoom", 0.05)) * zd)))
        cx, cy = self.W / 2.0, self.H / 2.0
        return cx + (x - cx) * zs + dx, cy + (y - cy) * zs + dy

    # ------------------------------------------------------------ rencana gambar dari registry (v2)
    def plan_for(self, s):
        """Daftar (z, urutan, Element, item) milik scene 's', terurut menurut lapisan; dihitung sekali per scene."""
        plan = self._plans.get(id(s))
        if plan is not None:
            return plan
        plan, seq = [], 0
        orient = "portrait" if self.portrait else "landscape"
        for entry in ELEMENT_REGISTRY.values():
            for it in listify(s.get(entry.name)):
                if not isinstance(it, dict):
                    continue
                ov = it.get(orient)
                if isinstance(ov, dict):          # override per orientasi: {"portrait": {"pos": [..], "w": 520}}
                    it = {**it, **ov}             # dict gabungan dibuat SEKALI per scene (cache berbasis id tetap stabil)
                try:
                    z = float(it.get("z_index", entry.z_index))
                except (TypeError, ValueError) as _exc:
                    logging.warning("[render.py:2809] Exception tertangkap: %s", _exc)
                    z = entry.z_index
                plan.append((z, seq, entry, it))
                seq += 1
        plan.sort(key=lambda e: (e[0], e[1]))
        for key, val in s.items():
            if (key not in ELEMENT_REGISTRY and key not in SCENE_KEYS and not key.startswith("_")
                    and (isinstance(val, dict) or (isinstance(val, list) and val and isinstance(val[0], dict)))):
                self._warn(f"kunci scene '{key}' bukan elemen terdaftar -> diabaikan (salah eja, atau belum tersedia di versi ini; "
                           f"lihat --schema).")
        self._plans[id(s)] = plan
        return plan

    def run_element(self, entry, ctx, it):
        mode = it.get("blend_mode")
        if mode and _ease_key(mode) not in BLEND_MODES:
            self._warn(f"blend_mode tidak dikenal: {mode!r} (tersedia: {', '.join(sorted(BLEND_MODES))})")
            mode = None
        try:
            op = clamp01(float(it.get("opacity", 1.0)))
        except (TypeError, ValueError) as _exc:
            logging.warning("[render.py:2829] Exception tertangkap: %s", _exc)
            op = 1.0
        try:
            if mode is None and op >= 0.999:
                entry.handler(self, ctx, it)
            else:
                with blend_scope(mode, op):
                    entry.handler(self, ctx, it)
        except Exception as ex:  # noqa: BLE001
            logging.warning("[render.py:2837] Exception tertangkap: %s", ex)
            if not getattr(entry, "plugin", getattr(entry, "is_plugin", False)):
                raise                      # elemen bawaan: biarkan error tampil apa adanya (perilaku lama)
            self._warn(f"plugin '{entry.plugin}' / elemen '{entry.name}' gagal: {ex!r}")

    # ------------------------------------------------------------ frame
    def render(self, t: float):
        _scenes = getattr(self, 'scenes', None) or getattr(self, 'data', {}).get('scenes', [])
        _meta = getattr(self, 'meta', None) or getattr(self, 'data', {}).get('meta', {})
        _fps = float(getattr(self, 'fps', _meta.get('fps', 30)))
        tr_hit = get_active_transition(_scenes, t) if get_active_transition else None
        if tr_hit is not None:
            idx_a, idx_b, p_tr, tr_cfg = tr_hit
            fa = self._render_single_scene_t(min(t, float(_scenes[idx_a].get('end', t)) - 1e-4))
            fb = self._render_single_scene_t(max(t, float(_scenes[idx_b].get('start', t))))
            canvas = blend_transition(fa, fb, p_tr, tr_cfg)
        else:
            canvas = self._render_single_scene_t(t)
        if apply_postfx is not None:
            canvas = apply_postfx(canvas, _meta.get('postfx'), t, int(round(t * _fps)))
        canvas = _apply_v3_postfx(locals())
        return canvas

    def _render_single_scene_t(self, t):
        s = self.scene_at(t)
        self.reset_layout_boxes(t, s)
        cam = self.cam_at(s, t)
        bg = s.get("bg", "map")
        bm = s.get("basemap", True)
        if bm is False and bg == "map":
            bg = "black"
        canvas = self.base_canvas(cam, bg, bm if isinstance(bm, dict) else {})
        send = s["end"]
        ctx = FrameCtx(self, canvas, cam, cam.key(), t, send, s)
        self.ctx = ctx
        for _z, _seq, entry, it in self.plan_for(s):
            self.run_element(entry, ctx, it)
        self.draw_caption(canvas, t)
        first, last = s is self.scenes[0], s is self.scenes[-1]
        fi = float(s.get("fade_in", self.meta.get("fade_in", 0.8) if first else 0.0))
        fo = float(s.get("fade_out", self.meta.get("fade_out", 1.2) if last else 0.0))
        fa = 1.0
        if fi > 0:
            fa = min(fa, clamp01((t - s["start"]) / fi))
        if fo > 0:
            fa = min(fa, clamp01((send - t) / fo))
        if fa < 0.999:
            canvas = Image.blend(self.black, canvas, fa)
        return canvas

    def render_bytes(self, i):
        return self.render(i / self.fps).tobytes()


# ============================================================================
# ELEMEN BAWAAN -> didaftarkan ke ELEMENT_REGISTRY (kode gambarnya tetap metode Renderer di atas)
# ============================================================================
SCENE_KEYS = {"start", "end", "bg", "basemap", "cam", "caption", "fade_in", "fade_out", "easing", "parallax",
              "portrait", "landscape"}

SCHEMA_COMMON = {
    "t | t0 | start": "detik ABSOLUT elemen muncul (dihitung dari awal video, bukan awal scene)",
    "until | t1 | end": "detik elemen menghilang (default: akhir scene)",
    "easing": "easing animasi masuk: nama / {type:spring,...} / [x1,y1,x2,y2]; \"linear\" = perilaku lama persis",
    "z_depth": "parallax 2.5D: 0/kosong = menempel layar; makin besar = makin dekat kamera = bergeser lebih jauh saat cam bergerak",
    "parallax": "{strength:0.10, zoom:0.05, limit:0.22, ref:\"appear\"|\"scene\"} atau false (override kekuatan parallax)",
    "blend_mode": "multiply | screen | overlay | softlight | hardlight | darken | lighten | add | difference",
    "opacity": "0..1 pengali opasitas seluruh elemen",
    "z_index": "menimpa urutan lapisan elemen ini (angka kecil = di bawah)",
    "portrait | landscape": "override properti khusus format: {\"portrait\": {\"pos\": [0.5,0.3], \"w\": 520}} (juga berlaku di level scene)",
}

_AREA_COMMON = {
    "country | countries": "nama negara (Inggris/Indonesia/kode ISO) atau daftar nama",
    "area | areas": "nama wilayah lokal dari GeoJSON tambahan (--extra-geojson / meta.extra_geojson)",
    "layer": "\"extra\" = cari hanya di GeoJSON tambahan; \"world\" = hanya negara (default: negara dulu, lalu tambahan)",
    "color": "warna (#hex atau nama: red, yellow, teal, ...)",
    "label": "teks pil di tengah area", "labelAt": "[lon,lat] posisi label", "labelDelay": "jeda label (0.25)",
    "labelSize": "ukuran huruf label (30)", "dur": "durasi animasi masuk (0.8)",
}


@register_element(
    "region", z_index=10, sfx="pop",
    doc="Menyorot negara/wilayah di peta (bg map).",
    schema=dict(_AREA_COMMON, style="pop (bawaan; terangkat + bayangan) | tint | glow"))
def _el_region(R, ctx, it):
    R.draw_area(ctx.canvas, ctx.cam, ctx.camkey, it, ctx.t, ctx.send, "pop")


@register_element(
    "zones", z_index=20, sfx="pop",
    doc="Zona di peta: gabungan negara/wilayah, poligon bebas, lingkaran (km), atau bbox.",
    schema=dict(_AREA_COMMON, polygon="[[lon,lat],...]", circle="[lon,lat,radius_km]", bbox="[lon0,lat0,lon1,lat1]",
                style="tint (bawaan) | pop | glow"))
def _el_zones(R, ctx, it):
    R.draw_area(ctx.canvas, ctx.cam, ctx.camkey, it, ctx.t, ctx.send, "tint")


@register_element(
    "route", z_index=30, sfx="whoosh",
    doc="Garis rute melengkung berputus-putus dengan panah (semut berbaris).",
    schema={"from": "[lon,lat] asal", "to": "[lon,lat] tujuan", "dur": "durasi menggambar (2.2)",
            "color": "warna garis", "curve": "kelengkungan (0.22)", "width": "tebal garis px (7)",
            "dash": "[panjang, jeda] px (30,18)", "march": "kecepatan semut berbaris px/detik (28)",
            "arrow": "true/false kepala panah", "label": "teks pil di tengah rute", "labelSize": "26"})
def _el_route(R, ctx, it):
    R.draw_route(ctx.canvas, ctx.cam, it, ctx.t, ctx.send)


@register_element(
    "markerCircle", z_index=40, sfx="marker",
    doc="Lingkaran spidol digambar tangan di sebuah titik peta.",
    schema={"lonlat": "[lon,lat] pusat", "r": "radius px (64)", "rkm": "radius dalam km (menimpa r)",
            "color": "yellow | red | #hex", "width": "tebal garis px (9)", "dur": "durasi menggambar (0.9)",
            "label": "teks pil di atas lingkaran", "labelSize": "26"})
def _el_marker(R, ctx, it):
    R.draw_marker(ctx.canvas, ctx.cam, it, ctx.t, ctx.send)


@register_element(
    "flow", z_index=50, sfx="pop",
    doc="Diagram alur: kotak (node) dan panah bermunculan berurutan; cocok untuk bg blueprint.",
    schema={"nodes": "[{id, text (\\n = baris baru), pos:[fx,fy], w, h, size, hl, color}]",
            "edges": "[[dari,ke]] atau [{from,to,label,color}]", "stagger": "jeda antar node detik (0.55)",
            "z_depth": "parallax berlaku untuk seluruh diagram"})
def _el_flow(R, ctx, it):
    R.draw_flow(ctx.canvas, it, ctx.t, ctx.send)


@register_element(
    "text", z_index=60, sfx=None,
    doc="Teks judul/keterangan; kata di antara *...* disorot kuning.",
    schema={"text": "isi teks, *kata* = stabilo kuning", "pos": "[fx,fy] pecahan layar (0.5,0.5)", "size": "px (72)",
            "w": "lebar maksimum pecahan layar (0.8)", "font": "sans_bold|sans|mono|mono_bold|serif_bold",
            "color": "warna teks", "hl": "warna sorotan", "align": "center|left|right", "panel": "true = alas panel gelap",
            "enterDur": "durasi luncur masuk detik (0.5)", "enterDist": "jarak luncur px (22)"})
def _el_text(R, ctx, it):
    R.draw_text_el(ctx.canvas, it, ctx.t, ctx.send)


@register_element(
    "docCard", z_index=70, sfx="paper",
    doc="Kartu dokumen kertas bertekstur: bayangan, kemiringan, stabilo kuning *kata*, stempel.",
    schema={"pos": "left|right|center|tl|tr|bl|br atau [fx,fy]", "w": "lebar px (640)", "tilt": "derajat (-2.5)",
            "header": "baris kepala (mis. koordinat)", "year": "tahun di kanan kepala", "title": "judul serif",
            "lines": "daftar paragraf; *kata* = stabilo kuning", "source": "keterangan sumber di bawah kartu",
            "stamp": "teks stempel merah", "hlAt": "detik stabilo mulai menyapu", "hlDur": "durasi sapuan (0.9)",
            "enterDur": "durasi luncur masuk detik (0.6)", "enterDist": "jarak luncur px (80)"})
def _el_doccard(R, ctx, it):
    R.draw_card(ctx.canvas, it, ctx.t, ctx.send)


@register_element(
    "number", z_index=80, sfx="tick",
    doc="Angka besar yang berhitung naik, dengan label dan panel.",
    schema={"from": "nilai awal (0)", "to": "nilai akhir (100)", "decimals": "0", "prefix": "", "suffix": "mis. %",
            "label": "keterangan; *kata* = sorotan", "pos": "[fx,fy] (0.5,0.45)", "size": "px (210)",
            "dur": "durasi hitung (1.8)", "color": "warna angka", "suffixColor": "warna akhiran", "panel": "true",
            "enterDur": "0.5", "enterDist": "24"})
def _el_number(R, ctx, it):
    R.draw_number(ctx.canvas, it, ctx.t, ctx.send)


@register_element(
    "barChart", z_index=90, sfx="tick",
    doc="Diagram batang horizontal/vertikal yang tumbuh berurutan.",
    schema={"title": "judul", "unit": "% (bawaan) atau satuan lain", "max": "nilai maksimum sumbu",
            "orient": "h | v", "bars": "[{label,value,color,hl}]", "pos": "[fx,fy] (0.5,0.48)", "w": "px (1000)",
            "h": "px (640, orient v)", "decimals": "0", "dur": "durasi tumbuh (1.3)"})
def _el_bars(R, ctx, it):
    R.draw_bars(ctx.canvas, it, ctx.t, ctx.send)


# ============================================================================
# DOKUMENTASI SKEMA (--schema)
# ============================================================================
SCHEMA_GLOBAL = [
    ("meta", {
        "width / height / fps": "1920x1080 @ 30 (bisa ditimpa --width/--height/--fps)",
        "format": "\"16:9\" | \"9:16\" | \"1:1\" | \"4:5\" (dipakai bila width/height tidak diisi; juga --aspect)",
        "audio / out / duration / locale": "vo.wav / nama keluaran / durasi paksa / \"id\" atau \"en\"",
        "fade_in / fade_out / vignette": "0.8 / 1.2 / 0.78",
        "fonts": "{sans_bold, sans, mono, mono_bold, serif_bold: path.ttf}",
        "ui_scale": "pengali ukuran seluruh UI (1.0). Acuan skala: 1920 px (lanskap) / 1080 px (potret)",
        "caption_bottom": "jarak caption dari bawah, pecahan tinggi layar (bawaan: 52px lanskap / 0.235 potret = di atas UI Shorts/Reels)",
        "easing": "easing masuk global; \"linear\" = seluruh video memakai perilaku animasi lama",
        "parallax": "{strength, zoom, limit, ref} bawaan untuk semua elemen ber-z_depth",
        "extra_geojson": "daftar file GeoJSON tambahan (provinsi/kabupaten/zona), setara --extra-geojson",
    }),
    ("scene", {
        "start / end": "detik ABSOLUT; end bawaan = start scene berikutnya",
        "bg": "map | blueprint | black", "basemap": "{graticule, vignette} atau false",
        "cam": "{from:[lon,lat,span], to:[...], t, dur, easing, ease}",
        "easing / parallax": "bawaan untuk seluruh elemen di scene ini",
        "portrait / landscape": "override properti scene (mis. cam) khusus format 9:16 / 16:9",
        "caption": "[{t, until, text}] teks bawah layar; *kata* = sorotan",
        "fade_in / fade_out": "detik",
    }),
    ("cam", {
        "easing": "pustaka easing baru (mis. easeOutCubic, easeInOutCubic, spring). Bawaan tetap cubic in-out",
        "ease": "kunci LAMA: cubic | linear | out (tetap berfungsi; 'easing' menang bila keduanya ada)",
        "from / to": "[lon, lat, span]; span = lebar peta dalam derajat bujur. 'from' kosong = lanjut dari scene sebelumnya",
    }),
]


def schema_data():
    return {
        "versi": "v2 (Fase 1)",
        "global": [{"bagian": t, "properti": d} for t, d in SCHEMA_GLOBAL],
        "properti_umum_elemen": SCHEMA_COMMON,
        "elemen": [{"nama": e.name, "z_index": e.z_index, "sfx": e.sfx, "plugin": e.plugin, "doc": e.doc,
                    "properti": e.schema, "contoh": e.example} for e in sorted_elements()],
        "easing": sorted(set(EASING_NAMES.values()), key=str.lower),
        "blend_mode": sorted(set(BLEND_NAMES.values()), key=str.lower),
    }


def print_schema(fmt="text"):
    d = schema_data()
    if fmt == "json":
        print(json.dumps(d, ensure_ascii=False, indent=2, default=str))
        return
    md = fmt == "md"
    H1, H2 = ("# ", "## ") if md else ("", "")
    bul = "- " if md else "  "

    def kv(dct, indent=""):
        w = min(34, max([len(k) for k in dct] + [8]))
        for k, v in dct.items():
            print(f"{indent}{bul}`{k}`: {v}" if md else f"{indent}  {k:<{w}}  {v}")

    print(f"{H1}render.py {d['versi']} - SKEMA ELEMEN ({len(d['elemen'])} terdaftar)")
    print()
    for sec in d["global"]:
        print(f"{H2}[{sec['bagian']}]" if not md else f"{H2}{sec['bagian']}")
        kv(sec["properti"])
        print()
    print(f"{H2}Properti umum (berlaku untuk elemen mana pun)")
    kv(d["properti_umum_elemen"])
    print()
    print(f"{H2}Elemen terdaftar (urut lapisan, bawah -> atas)")
    for e in d["elemen"]:
        z = int(e["z_index"]) if float(e["z_index"]).is_integer() else e["z_index"]
        tag = f"  [plugin: {e['plugin']}]" if e["plugin"] else ""
        sfx = f"  sfx: {e['sfx']}" if e["sfx"] else ""
        print(("### " if md else "") + f"{e['nama']}   (z={z}{sfx}){tag}")
        if e["doc"]:
            print(("" if md else "  ") + e["doc"])
        kv(e["properti"])
        print()
    print(f"{H2}Easing tersedia")
    print(("" if md else "  ") + ", ".join(d["easing"]) + "  | + {type:spring,stiffness,damping,mass} | [x1,y1,x2,y2]")
    print()
    print(f"{H2}Blend mode tersedia")
    print(("" if md else "  ") + ", ".join(d["blend_mode"]))


# ============================================================================
# SCENE CONTOH v2 (--init) & SAFE-ZONE
# ============================================================================
def v2_showcase_scenes(t0=0.0):
    """Dua scene yang memperagakan fitur v2 Fase 1: easing/spring, parallax z_depth, blend_mode, cam easing."""
    a0, a1, b1 = t0, t0 + 10.0, t0 + 20.0
    scene_a = {
        "start": a0, "end": a1, "bg": "map",
        "cam": {"from": [100.0, 0.0, 60.0], "to": [106.8, -6.2, 18.0], "easing": "easeOutCubic"},
        "region": [{"country": "Indonesia", "t": a0 + 1.0, "style": "pop", "color": "#e63946", "label": "Indonesia"}],
        # overprint: kuning di-MULTIPLY di atas merah -> tinta menyatu (lebih gelap), bukan menimpa
        "zones": [{"bbox": [106.2, -7.8, 108.6, -6.6], "t": a0 + 3.0, "style": "tint", "color": "#ffd60a",
                   "blend_mode": "multiply"}],
        "text": [{"t": a0 + 0.6, "text": "Easing *snap-and-settle*", "pos": [0.5, 0.12], "size": 62,
                  "easing": "snap", "enterDist": 60}],
        "docCard": [{"t": a0 + 2.0, "pos": [0.24, 0.56], "w": 600, "z_depth": 2.0, "easing": "spring",
                     "portrait": {"pos": [0.5, 0.58], "w": 560},
                     "header": "PARALLAX 2.5D", "year": "z=2.0", "title": "Kartu *depan*",
                     "lines": ["Saat kamera bergeser, kartu ber-*z_depth* tinggi bergerak lebih jauh daripada peta."],
                     "source": "CONTOH v2", "stamp": "Arsip"}],
        "number": [{"t": a0 + 4.0, "from": 0, "to": 87, "suffix": "%", "pos": [0.78, 0.66], "size": 120,
                    "z_depth": 1.0, "label": "angka dengan *easeOutExpo*",
                    "portrait": {"pos": [0.5, 0.36], "size": 110}}],
        "caption": [{"t": a0 + 0.5, "until": a1 - 0.3, "text": "Kamera, kartu, dan angka memakai *easing* baru"}],
    }
    scene_b = {
        "start": a1, "end": b1, "bg": "blueprint",
        "text": [{"t": a1 + 0.4, "text": "Spring, bezier & blend *screen*", "pos": [0.5, 0.10], "size": 58,
                  "portrait": {"pos": [0.5, 0.12], "size": 50}},
                 {"t": a1 + 1.0, "text": "SCREEN 70%", "pos": [0.5, 0.235], "size": 90, "color": "#ffd60a",
                  "blend_mode": "screen", "opacity": 0.7, "easing": [0.2, 0.9, 0.2, 1.0],
                  "portrait": {"pos": [0.5, 0.20], "size": 80}}],
        "docCard": [{"t": a1 + 1.4, "pos": [0.5, 0.52], "w": 700, "easing": "easeOutBack",
                     "portrait": {"pos": [0.5, 0.37], "w": 560},
                     "header": "EASING easeOutBack", "year": "cetak biru", "title": "Meluncur lalu *mengendap*",
                     "lines": ["Kartu masuk cepat, melewati titik akhir sedikit, lalu mengendap halus."],
                     "source": "CONTOH v2", "stamp": "Cetak"}],
        "flow": [{"t": a1 + 3.0, "easing": "snap", "stagger": 0.5,
                  "portrait": {"nodes": [{"id": "a", "text": "Easing", "pos": [0.5, 0.50], "w": 300, "h": 70},
                                         {"id": "b", "text": "Parallax", "pos": [0.5, 0.57], "w": 300, "h": 70, "hl": True},
                                         {"id": "c", "text": "Blend", "pos": [0.5, 0.64], "w": 300, "h": 70},
                                         {"id": "d", "text": "Plugin", "pos": [0.5, 0.71], "w": 300, "h": 70}]},
                  "nodes": [{"id": "a", "text": "Easing", "pos": [0.16, 0.80]},
                            {"id": "b", "text": "Parallax", "pos": [0.38, 0.80], "hl": True},
                            {"id": "c", "text": "Blend", "pos": [0.60, 0.80]},
                            {"id": "d", "text": "Plugin", "pos": [0.82, 0.80]}],
                  "edges": [["a", "b"], ["b", "c"], ["c", "d"]]}],
        "caption": [{"t": a1 + 0.5, "until": b1 - 0.3, "text": "Elemen baru bisa datang dari *plugins/* tanpa mengedit inti"}],
    }
    return [scene_a, scene_b]


def build_init_scene():
    """Demo lama (utuh) + showcase v2 + satu scene contoh untuk SETIAP elemen terdaftar yang punya 'example'
    dan belum dipakai demo (otomatis mencakup elemen dari plugins/)."""
    import copy
    data = demo_scene()
    end = max(float(s.get("end", 0)) for s in data["scenes"])
    data["scenes"] += v2_showcase_scenes(end)
    end += 20.0
    used = set()
    for s in data["scenes"]:
        used.update(s.keys())
    for e in sorted_elements():
        if e.example is None or e.name in used:
            continue
        ex = copy.deepcopy(e.example)
        for key in ("t", "t0", "start", "until", "t1", "end"):
            if key in ex:
                ex[key] = float(ex[key]) + end
        data["scenes"].append({"start": end, "end": end + 8.0, "bg": "blueprint", e.name: [ex],
                               "caption": [{"t": end + 0.4, "until": end + 7.6, "text": f"Plugin: *{e.name}*"}]})
        end += 8.0
    return data


def draw_safe_zone(img):
    """Overlay perkiraan area aman UI. 9:16 -> YouTube Shorts / Instagram Reels; 16:9 -> action/title safe.
    Angka perkiraan (UI aplikasi berubah-ubah); selalu cek di aplikasi aslinya."""
    img = img.convert("RGBA")
    W, H = img.size
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    fk = max(0.5, min(W, H) / 1080.0)
    font = get_font("mono_bold", 22 * fk)
    bad, good = (230, 57, 70, 70), (52, 211, 120, 255)
    if H > W:
        top, bot, left, right = 0.135 * H, 0.21 * H, 0.045 * W, 0.12 * W
        d.rectangle([0, 0, W, top], fill=bad)
        d.rectangle([0, H - bot, W, H], fill=bad)
        d.rectangle([W - right, top, W, H - bot], fill=bad)
        d.rectangle([0, top, left, H - bot], fill=bad)
        d.text((14 * fk, top / 2), "UI ATAS (cari/judul)", font=font, fill=(255, 255, 255, 230), anchor="lm")
        d.text((14 * fk, H - bot / 2), "UI BAWAH (judul, kanal, caption)", font=font, fill=(255, 255, 255, 230), anchor="lm")
        d.text((W - right / 2, H / 2), "TOMBOL", font=font, fill=(255, 255, 255, 230), anchor="mm")
        box = [left, top, W - right, H - bot]
        note = "AREA AMAN Shorts/Reels (perkiraan)"
    else:
        for frac, nm in ((0.05, "TITLE-SAFE 90%"), (0.035, "ACTION-SAFE 93%")):
            bx = [W * frac, H * frac, W * (1 - frac), H * (1 - frac)]
            d.rectangle(bx, outline=good if frac == 0.05 else (255, 214, 10, 255), width=max(2, int(3 * fk)))
            d.text((bx[0] + 8 * fk, bx[1] + 6 * fk), nm, font=font, fill=(255, 255, 255, 230), anchor="la")
        box, note = None, None
    if box:
        d.rectangle(box, outline=good, width=max(3, int(4 * fk)))
        d.text((box[0] + 10 * fk, box[1] + 8 * fk), note, font=font, fill=good, anchor="la")
    return Image.alpha_composite(img, ov).convert("RGB")


# ============================================================================
# SCENE CONTOH (--init)
# ============================================================================
def demo_scene():
    return {
        "meta": {"title": "Perang Dingin Baterai (contoh)", "fps": 30, "width": 1920, "height": 1080,
                 "audio": "assets/demo/bed_8s.wav", "out": "output_dokumenter.mp4", "locale": "id",
                 "fade_in": 0.8, "fade_out": 1.2, "vignette": 0.78},
        "scenes": [
            {"start": 0, "end": 9, "bg": "map",
             "cam": {"from": [20, 25, 330], "to": [105, 30, 110]},
             "region": [{"country": "China", "t": 2.2, "style": "pop", "color": "#e63946", "label": "Tiongkok"}],
             "caption": [{"t": 0.4, "until": 4.2, "text": "Perang berikutnya tidak diperebutkan dengan *minyak*..."},
                         {"t": 4.4, "until": 8.8, "text": "...melainkan dengan *baterai*."}]},
            {"start": 9, "end": 19, "bg": "map",
             "cam": {"to": [114, 12, 80]},
             "region": [{"country": "Indonesia", "t": 10, "style": "glow", "color": "#ffd60a", "label": "Indonesia"}],
             "markerCircle": [{"lonlat": [121.9, -2.8], "t": 12, "color": "yellow", "r": 62, "label": "Morowali"}],
             "route": [{"from": [121.9, -2.8], "to": [121.5, 31.2], "t": 13.5, "dur": 2.6, "color": "#ffd60a",
                        "curve": 0.2, "label": "Nikel olahan"}],
             "caption": [{"t": 10, "until": 14, "text": "Nikel Indonesia mengalir ke *pabrik-pabrik* Tiongkok"},
                         {"t": 14.2, "until": 18.8, "text": "dan kembali sebagai *baterai* mobil listrik."}]},
            {"start": 19, "end": 28, "bg": "map",
             "cam": {"to": [-85, 38, 70]},
             "region": [{"country": "USA", "t": 20, "style": "tint", "color": "#3b82f6", "label": "Amerika Serikat"}],
             "docCard": [{"t": 21, "pos": "right", "w": 600, "tilt": -2.5, "header": "38.90N 77.04W",
                          "year": "2022", "title": "Kebijakan *baterai*",
                          "lines": ["Insentif pajak hanya untuk mobil dengan *mineral dari negara mitra*.",
                                    "Rantai pasok harus pindah ke *Amerika Utara*."],
                          "source": "ARSIP CONTOH", "stamp": "Arsip"}],
             "caption": [{"t": 21, "until": 27.5, "text": "Washington menjawab dengan *aturan* baru"}]},
            {"start": 28, "end": 38, "bg": "blueprint",
             "text": [{"t": 28.4, "text": "Rantai *pasok* baterai", "pos": [0.5, 0.14], "size": 66}],
             "flow": [{"t": 29, "stagger": 0.6,
                       "nodes": [{"id": "a", "text": "Tambang\nNikel", "pos": [0.12, 0.45]},
                                 {"id": "b", "text": "Smelter\nHPAL", "pos": [0.31, 0.45], "hl": True},
                                 {"id": "c", "text": "Prekursor\nKatoda", "pos": [0.50, 0.45]},
                                 {"id": "d", "text": "Sel\nBaterai", "pos": [0.69, 0.45]},
                                 {"id": "e", "text": "Mobil\nListrik", "pos": [0.88, 0.45]}],
                       "edges": [["a", "b"], ["b", "c"], ["c", "d"], ["d", "e"]]}],
             "number": [{"t": 33, "from": 0, "to": 80, "suffix": "%", "label": "kapasitas *sel baterai* (data contoh)",
                         "pos": [0.5, 0.74], "size": 130}],
             "caption": [{"t": 29, "until": 37.5, "text": "Setiap mata rantai adalah *titik tekan* geopolitik"}]},
            {"start": 38, "end": 48, "bg": "map",
             "cam": {"from": [-65, -22, 40], "to": [-67, -23, 26]},
             "zones": [{"countries": ["Chile", "Argentina", "Bolivia"], "t": 39, "style": "tint", "color": "#2dd4bf",
                        "label": "Segitiga Litium"}],
             "barChart": [{"t": 41, "title": "Pangsa pemurnian (data contoh)", "unit": "%", "max": 100,
                           "pos": [0.78, 0.46], "w": 760,
                           "bars": [{"label": "Tiongkok", "value": 68}, {"label": "Chili", "value": 14},
                                    {"label": "Argentina", "value": 8}, {"label": "Lainnya", "value": 10}]}],
             "caption": [{"t": 39, "until": 47.5, "text": "Dan *litium* menentukan siapa yang unggul"}]},
        ],
    }


# ============================================================================
# GEOJSON, ENCODE, MAIN
# ============================================================================
def ensure_geojson(path):
    if os.path.exists(path) and os.path.getsize(path) > 100_000:
        return path
    last = None
    for url in GEOJSON_URLS:
        try:
            print(f"[data] mengunduh batas negara: {url}", flush=True)
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (render.py)"})
            with urllib.request.urlopen(req, timeout=90) as r:
                blob = r.read()
            if b"FeatureCollection" not in blob[:2000]:
                raise ValueError("bukan GeoJSON FeatureCollection")
            tmp = path + ".part"
            with open(tmp, "wb") as f:
                f.write(blob)
            os.replace(tmp, path)
            print(f"[data] tersimpan: {path} ({len(blob) / 1e6:.1f} MB)", flush=True)
            return path
        except Exception as ex:  # noqa: BLE001
            logging.warning("[render.py:3282] Exception tertangkap: %s", ex)
            last = ex
            print(f"[data] gagal ({ex}); mencoba sumber lain...", flush=True)
    raise SystemExit(f"Tidak bisa mengunduh {GEOJSON_NAME}: {last}\n"
                     f"Unduh manual lalu taruh di folder kerja sebagai '{path}'.")


IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff")


def collect_image_paths(data, base_dir="."):
    """Semua file gambar yang dirujuk lewat \"src\" pada elemen mana pun (untuk preload sebelum fork)."""
    out = []
    for s in data.get("scenes", []):
        for val in s.values():
            for it in (val if isinstance(val, list) else [val]):
                p = it.get("src") if isinstance(it, dict) else None
                if isinstance(p, str) and p.lower().endswith(IMAGE_EXTS):
                    for cand in (p, os.path.join(base_dir, p)):
                        if os.path.exists(cand):
                            out.append(cand)
                            break
    return list(dict.fromkeys(out))


def aspect_size(spec):
    """\"16:9\" -> (1920,1080); \"9:16\" -> (1080,1920); \"1:1\" -> (1080,1080); \"4:5\" -> (1080,1350)."""
    if not spec:
        return 1920, 1080
    m = re.match(r"^\s*(\d+(?:\.\d+)?)\s*[:/xX]\s*(\d+(?:\.\d+)?)\s*$", str(spec))
    if not m:
        raise SystemExit(f"format/aspect tidak valid: {spec!r} (contoh: 16:9, 9:16, 1:1, 4:5)")
    a, b = float(m.group(1)), float(m.group(2))
    if a == b:
        return 1080, 1080
    if a > b:
        return 1920, int(round(1920 * b / a))
    return 1080, int(round(1080 * b / a))


_R = None


def _worker_init(data, cfg):
    global _R
    ASSETS.set_budget(cfg.get("cache_bytes", ASSETS.max_bytes))
    load_plugins(cfg.get("plugin_dirs"), quiet=True)     # idempoten (fork: sudah dimuat; spawn: dimuat ulang)
    _R = Renderer(data, cfg)


def _worker_chunk(rng):
    a, b = rng
    return [_R.render_bytes(i) for i in range(a, b)]


def _fmt_eta(sec):
    sec = int(max(0, sec))
    return f"{sec // 3600:d}:{(sec % 3600) // 60:02d}:{sec % 60:02d}" if sec >= 3600 else f"{sec // 60:02d}:{sec % 60:02d}"



def prepare_scene_v3(data: dict, args=None) -> dict:
    """Orkestrator FASE 2: preset komposisi, SRT import, narration beats, & responsive layout."""
    if not isinstance(data, dict):
        return data
    meta = data.setdefault("meta", {})
    base_dir = os.path.dirname(os.path.abspath(getattr(args, "scene", "scene.json"))) if args else "."

    # 1. Terapkan composition preset jika didefinisikan di meta.preset
    try:
        from core.layout_engine import apply_composition_preset, adapt_scene_for_aspect
        if meta.get("preset"):
            data = apply_composition_preset(data, meta.get("preset"))
            meta = data.setdefault("meta", {})
    except Exception as _exc:
        logging.warning("[render.py:3356] Exception tertangkap: %s", _exc)
        adapt_scene_for_aspect = None

    # 2. Import file SRT otomatis jika meta.srt diberikan
    try:
        from graphics.caption_engine import build_synced_captions, detect_narration_beats
        srt_rel = meta.get("srt")
        if srt_rel:
            srt_path = srt_rel if os.path.isabs(srt_rel) else os.path.join(base_dir, srt_rel)
            if os.path.isfile(srt_path):
                is_port = int(meta.get("height", 1080)) > int(meta.get("width", 1920))
                all_caps = build_synced_captions(
                    srt_path,
                    is_portrait=is_port,
                    style=str(meta.get("caption_style", "vox_box")),
                )
                for sc in data.get("scenes", []):
                    if isinstance(sc, dict) and not sc.get("caption"):
                        s0, s1 = float(sc.get("start", 0.0)), float(sc.get("end", 0.0))
                        sc["caption"] = [c for c in all_caps if s0 <= float(c["t"]) < s1]

        # 3. Deteksi beat narasi dari audio VO jika meta.auto_beats aktif
        if meta.get("auto_beats") and meta.get("audio"):
            vo_rel = meta["audio"]
            vo_path = vo_rel if os.path.isabs(vo_rel) else os.path.join(base_dir, vo_rel)
            if os.path.isfile(vo_path):
                beats = detect_narration_beats(vo_path)
                for sc in data.get("scenes", []):
                    if isinstance(sc, dict):
                        s0, s1 = float(sc.get("start", 0.0)), float(sc.get("end", 0.0))
                        sc["visual_beats"] = [b for b in beats if s0 <= float(b["t"]) < s1]
    except Exception as _e_cap:
        logging.warning("[render.py:3387] Exception tertangkap: %s", _e_cap)
        print(f'[peringatan] prepare_scene_v3 error: {_e_cap}', file=sys.stderr)

    # 4. Adaptasi responsif 16:9 -> 9:16 jika diminta
    if adapt_scene_for_aspect is not None and meta.get("auto_responsive"):
        w = int(getattr(args, "width", None) or meta.get("width", 1920))
        h = int(getattr(args, "height", None) or meta.get("height", 1080))
        data = adapt_scene_for_aspect(data, w, h)

    return data



def _apply_v3_postfx(local_vars):
    try:
        ctx = local_vars.get("ctx")
        canvas = local_vars.get("canvas") or (getattr(ctx, "canvas", None) if ctx is not None else None)
        R = local_vars.get("R") or local_vars.get("self")
        t = float(local_vars.get("t", getattr(ctx, "t", local_vars.get("ts", 0.0))))
        if canvas is None or R is None:
            return canvas
        meta = getattr(R, "meta", None) or (R.data.get("meta", {}) if hasattr(R, "data") else {})
        if not meta:
            return canvas
        if any(meta.get(k) for k in ("dof", "bloom", "halation", "grade", "lut", "lut_style", "film_grain", "v5_grain", "chromatic_aberration")):
            from compositing.postfx_engine import run_cinematic_postfx
            fps = int(getattr(R, "fps", meta.get("fps", 30)))
            base_dir = getattr(R, "base_dir", ".")
            meta_v3 = dict(meta)
            meta_v3["_postfx_transitions_applied"] = apply_postfx is not None
            graded = run_cinematic_postfx(canvas, meta=meta_v3, t=t, fps=fps, base_dir=base_dir)
            if ctx is not None and hasattr(ctx, "canvas"):
                ctx.canvas = graded
            return graded
    except Exception as _exc:
        logging.warning("[render.py:3421] Exception tertangkap: %s", _exc)
        pass
    return local_vars.get("canvas")


def main():
    ap = argparse.ArgumentParser(description="Render video dokumenter gaya Vox/Johnny Harris dari scene.json")
    ap.add_argument("--scene", default="scene.json")
    ap.add_argument("--audio", default=None, help="default: meta.audio atau vo.wav")
    ap.add_argument("--out", default=None, help="default: meta.out atau output_dokumenter.mp4")
    ap.add_argument("--geojson", default=GEOJSON_NAME)
    ap.add_argument("--fps", type=float, default=None)
    ap.add_argument("--width", type=int, default=None)
    ap.add_argument("--height", type=int, default=None)
    ap.add_argument("--ssaa", type=int, default=2, help="supersampling anti-alias (1=cepat, 2=bagus)")
    ap.add_argument("--workers", type=int, default=0, help="jumlah proses paralel (0=otomatis)")
    ap.add_argument("--crf", type=int, default=18)
    ap.add_argument("--preset", default="veryfast")
    ap.add_argument("--encoder", default="auto", choices=["auto", "h264_nvenc", "libx264"],
                    help="encoder video (auto = pakai h264_nvenc jika GPU tersedia)")
    ap.add_argument("--start", type=float, default=0.0, help="mulai render dari detik ke-N")
    ap.add_argument("--limit", type=float, default=0.0, help="render hanya N detik (uji coba)")
    ap.add_argument("--preview", type=float, nargs="+", default=None, help="simpan PNG pada detik tertentu lalu keluar")
    ap.add_argument("--no-audio", action="store_true")
    ap.add_argument("--init", action="store_true",
                    help="tulis scene_contoh.json (demo + showcase v2 + contoh tiap elemen terdaftar/plugin) lalu keluar")
    # ---- v2
    ap.add_argument("--schema", nargs="?", const="text", choices=["text", "md", "json"],
                    help="cetak dokumentasi skema semua elemen terdaftar (termasuk plugins/) lalu keluar")
    ap.add_argument("--extra-geojson", nargs="+", default=None, metavar="FILE",
                    help="GeoJSON tambahan (provinsi/kabupaten/zona) agar region/zones bisa memakai nama lokal")
    ap.add_argument("--proxy", action="store_true", help="Gunakan proxy resolusi rendah untuk B-roll (otomatis aktif saat --preview)")
    ap.add_argument("--proxy-scale", type=float, default=0.5, help="Skala resolusi proxy B-roll (default: 0.5)")
    ap.add_argument("--skip-validate", action="store_true", help="Lewati pemeriksaan pre-render scene_validator")
    ap.add_argument("--safe-zone", action="store_true",
                    help="dengan --preview: gambar batas area aman UI Shorts/Reels (9:16) atau title-safe (16:9)")
    ap.add_argument("--aspect", default=None, help="16:9 | 9:16 | 1:1 | 4:5 (bila width/height tidak diisi)")
    ap.add_argument("--plugins-dir", default=None, help="folder plugin tambahan (selain ./plugins)")
    ap.add_argument("--no-plugins", action="store_true", help="jangan muat plugins/")
    ap.add_argument("--cache-mb", type=int, default=512, help="anggaran cache aset total (MB), dibagi per worker")
    ap.add_argument("--auto-media", action="store_true", help="unduh/resolusi media otomatis via auto_media_fetcher")
    ap.add_argument("--use-cache", action="store_true", help="gunakan scene hash caching (export/scene_cache_renderer.py)")
    ap.add_argument("--force-rebuild", action="store_true", help="paksa render ulang semua segmen saat --use-cache aktif")
    ap.add_argument("--export-nle", choices=["fcpxml", "premiere", "all"], default=None, help="ekspor timeline NLE (.fcpxml / .xml)")
    ap.add_argument("--storyboard", default=None, metavar="PNG", help="render contact-sheet storyboard PNG lalu keluar")
    ap.add_argument("--multi-format", nargs="+", default=None, metavar="ASPECT", help="produksi multi-rasio (mis. 16:9 9:16)")
    args, _unknown = ap.parse_known_args()

    plugin_dirs = [] if args.no_plugins else default_plugin_dirs(args.plugins_dir)
    if plugin_dirs:
        load_plugins(plugin_dirs)
    if args.schema:
        print_schema(args.schema)
        return
    if args.init:
        with open("scene_contoh.json", "w", encoding="utf-8") as f:
            json.dump(build_init_scene(), f, ensure_ascii=False, indent=2)
        print("Ditulis: scene_contoh.json  (elemen terdaftar: " + ", ".join(e.name for e in sorted_elements()) + ")")
        return

    if not os.path.exists(args.scene):
        raise SystemExit(f"File '{args.scene}' tidak ditemukan. Jalankan: python render.py --init")
    with open(args.scene, "r", encoding="utf-8") as f:
        data = json.load(f)
    data = prepare_scene_v3(data, args)

    if getattr(args, "auto_media", False) or data.get("meta", {}).get("auto_media"):
        from auto_media_fetcher import resolve_scene_media
        _m_dir = os.path.join(os.path.dirname(os.path.abspath(args.scene)), "fetched_media")
        _res = resolve_scene_media(args.scene, media_dir=_m_dir, allow_offline_fallback=True)
        if isinstance(_res, dict):
            data = _res
        elif isinstance(_res, str) and os.path.exists(_res):
            with open(_res, "r", encoding="utf-8") as _f:
                data = json.load(_f)

    if getattr(args, "storyboard", None):
        from export.storyboard_generator import render_storyboard_sheet
        render_storyboard_sheet(data, args.storyboard)
        print(f"[storyboard] Tersimpan: {args.storyboard}")
        return

    if getattr(args, "multi_format", None):
        from export.production_pipeline import run_production_pipeline
        _out_dir = os.path.dirname(os.path.abspath(args.out or "output_dokumenter.mp4"))
        run_production_pipeline(
            data,
            out_dir=_out_dir,
            formats=list(args.multi_format),
            render_video=True,
            proxy=bool(args.proxy),
            base_dir=os.path.dirname(os.path.abspath(args.scene)),
        )
        return

    if getattr(args, "use_cache", False) and args.preview is None:
        from export.scene_cache_renderer import render_with_scene_cache
        _c_out = args.out or data.get("meta", {}).get("out") or "output_dokumenter.mp4"
        _c_aud = None if args.no_audio else (args.audio or data.get("meta", {}).get("audio") or "vo.wav")
        if _c_aud and not os.path.exists(_c_aud):
            _c_aud = None
        render_with_scene_cache(
            scene_path=args.scene,
            out_path=_c_out,
            audio_path=_c_aud,
            draft=bool(args.proxy),
            ssaa=args.ssaa,
            crf=args.crf,
            geojson_path=args.geojson,
            force_rebuild=bool(args.force_rebuild),
        )
        return

    if not getattr(args, "skip_validate", False):
        try:
            from core.scene_validator import validate_scene
            _val_base = os.path.dirname(os.path.abspath(getattr(args, "scene", "scene.json")))
            _val_rep = validate_scene(
                data,
                base_dir=_val_base,
                registered_elements=set(ELEMENT_REGISTRY.keys()),
                extra_geojson_paths=getattr(args, "extra_geojson", None),
            )
            if _val_rep.warnings:
                for _w in _val_rep.warnings[:8]:
                    print(f"[validasi-warn] {_w}")
            if not _val_rep.is_valid:
                print(_val_rep.summary())
                raise SystemExit("[GAGAL VALIDASI PRA-RENDER] Perbaiki error di atas atau jalankan dengan --skip-validate.")
        except ImportError as _exc:
            logging.warning("[render.py:3550] Exception tertangkap: %s", _exc)
            pass

    meta = data.get("meta", {})
    dw, dh = aspect_size(args.aspect or meta.get("format") or meta.get("aspect"))
    W = int(args.width or meta.get("width", dw))
    H = int(args.height or meta.get("height", dh))
    W, H = W - W % 2, H - H % 2
    fps = float(args.fps or meta.get("fps", 30))
    audio = None if args.no_audio else (args.audio or meta.get("audio") or "vo.wav")
    if audio and not os.path.exists(audio):
        print(f"[peringatan] audio '{audio}' tidak ditemukan -> video dirender TANPA suara.", flush=True)
        audio = None
    out = args.out or meta.get("out") or "output_dokumenter.mp4"
    adur = wav_duration(audio) if audio else 0.0
    ensure_geojson(args.geojson)
    scene_dir = os.path.dirname(os.path.abspath(args.scene))
    if not args.no_plugins:
        sp = os.path.join(scene_dir, "plugins")
        if sp not in plugin_dirs:
            plugin_dirs.append(sp)
            load_plugins([sp])
    extras = []
    mx = meta.get("extra_geojson")
    for p in ([mx] if isinstance(mx, str) else list(mx or [])) + list(args.extra_geojson or []):
        hit = next((c for c in (p, os.path.join(scene_dir, p)) if os.path.exists(c)), None)
        if hit is None:
            print(f"[peringatan] GeoJSON tambahan tidak ditemukan: {p}", flush=True)
        elif hit not in extras:
            extras.append(hit)
    cfg = dict(width=W, height=H, fps=fps, ssaa=args.ssaa, geojson=args.geojson, audio_dur=adur,
               extra_geojson=extras, plugin_dirs=plugin_dirs, base_dir=scene_dir)

    _scenes, _caps, total = normalize_scenes(data, adur)
    t_start = max(0.0, args.start)
    t_end = total if not args.limit else min(total, t_start + args.limit)
    f0, f1 = int(round(t_start * fps)), int(math.ceil(t_end * fps))
    n_frames = max(0, f1 - f0)

    if args.preview is not None:
        R = Renderer(data, cfg)
        for tp in args.preview:
            t0 = time.time()
            img = R.render(float(tp))
            if args.safe_zone:
                img = draw_safe_zone(img)
            name = f"preview_{tp:07.2f}.png"
            img.save(name)
            print(f"[preview] {name}  ({time.time() - t0:.2f}s)", flush=True)
        return

    print(f"[info] {W}x{H} @ {fps:g} fps | {n_frames} frame ({n_frames / fps:.1f}s) | audio: {audio or '-'} | "
          f"keluaran: {out}", flush=True)
    try:
        from core.gpu_accel import resolve_ffmpeg_and_encoder, gpu_info
        ffmpeg, v_encoder = resolve_ffmpeg_and_encoder(args.encoder)
        _ginfo = gpu_info()
    except Exception as _exc:
        logging.warning("[render.py:3607] Exception tertangkap: %s", _exc)
        ffmpeg, v_encoder = imageio_ffmpeg.get_ffmpeg_exe(), "libx264"
        _ginfo = {"device": "cpu"}
    print(f"[encoder] {v_encoder} | device={_ginfo.get('device')} ({_ginfo.get('gpu_name') or 'CPU'})", flush=True)
    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{W}x{H}", "-r", f"{fps:g}", "-i", "-"]
    if audio:
        if t_start > 0:
            cmd += ["-ss", f"{t_start:.3f}"]
        cmd += ["-i", audio, "-map", "0:v:0", "-map", "1:a:0"]
    if v_encoder == "h264_nvenc":
        nv_preset = "p4" if args.preset in ("veryfast", "fast", "medium") else "p6"
        cmd += ["-c:v", "h264_nvenc", "-preset", nv_preset, "-rc", "vbr", "-cq", str(args.crf), "-b:v", "0", "-pix_fmt", "yuv420p", "-r", f"{fps:g}"]
    else:
        cmd += ["-c:v", "libx264", "-preset", args.preset, "-crf", str(args.crf), "-pix_fmt", "yuv420p", "-r", f"{fps:g}"]
    if audio:
        cmd += ["-c:a", "aac", "-b:a", "192k"]
    cmd += ["-movflags", "+faststart", "-t", f"{n_frames / fps:.3f}", out]
    try:
        from core.gpu_accel import get_device as _get_dev
        _is_cuda = (_get_dev() == "cuda")
    except Exception as _exc:
        logging.warning("[render.py:3628] Exception tertangkap: %s", _exc)
        _is_cuda = False
    if _is_cuda and args.workers <= 0:
        workers = 1
    else:
        workers = args.workers if args.workers > 0 else max(1, min(os.cpu_count() or 1, 4))
    workers = min(workers, max(1, n_frames // 30)) if n_frames else 1

    # PENTING: pool dibuat SEBELUM ffmpeg dijalankan. Proses hasil fork mewarisi semua file descriptor;
    # jika pool dibuat setelah Popen, tiap worker ikut memegang ujung tulis pipa ffmpeg sehingga ffmpeg
    # tidak pernah menerima EOF dan proc.wait() menggantung selamanya.
    # anggaran cache dibagi per worker; aset gambar dipanaskan SEBELUM fork agar dibagi (copy-on-write) antar worker
    ASSETS.set_budget(args.cache_mb * 1024 * 1024)           # preload memakai anggaran penuh (hasilnya dibagi via fork)
    n_pre = ASSETS.preload(collect_image_paths(data, scene_dir))
    if n_pre:
        print(f"[aset] {n_pre} gambar dimuat ke cache ({ASSETS.stats()})", flush=True)
    per_worker = max(args.cache_mb * 1024 * 1024 // max(1, workers), ASSETS._bytes)   # aset bersama tidak dibuang
    ASSETS.set_budget(per_worker)
    cfg["cache_bytes"] = per_worker
    pool = None
    if workers > 1:
        import multiprocessing as mp
        ctx = mp.get_context("spawn") if _is_cuda else (mp.get_context("fork") if "fork" in mp.get_all_start_methods() else mp.get_context())
        pool = ctx.Pool(workers, initializer=_worker_init, initargs=(data, cfg))

    errlog = tempfile.TemporaryFile()
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=errlog)
    t_begin = time.time()
    done = 0
    last_print = 0.0

    def write(b):
        try:
            proc.stdin.write(b)
        except (BrokenPipeError, OSError) as _exc:
            logging.warning("[render.py:3662] Exception tertangkap: %s", _exc)
            errlog.seek(0)
            raise SystemExit("ffmpeg berhenti:\n" + errlog.read().decode("utf-8", "ignore")[-1500:])

    def progress(force=False):
        nonlocal last_print
        now = time.time()
        if force or now - last_print > 2.0:
            last_print = now
            el = now - t_begin
            fps_r = done / el if el > 0 else 0
            eta = (n_frames - done) / fps_r if fps_r > 0 else 0
            print(f"\r[render] {done:>6}/{n_frames} {100 * done / max(1, n_frames):5.1f}% | {fps_r:5.1f} fps | "
                  f"ETA {_fmt_eta(eta)}   ", end="", flush=True)

    try:
        if pool is None:
            R = Renderer(data, cfg)
            for i in range(f0, f1):
                write(R.render_bytes(i))
                done += 1
                progress()
        else:
            chunk = 10
            ranges = [(a, min(a + chunk, f1)) for a in range(f0, f1, chunk)]
            window = collections.deque()
            nxt = 0
            while nxt < len(ranges) or window:
                while nxt < len(ranges) and len(window) < workers * 3:
                    window.append(pool.apply_async(_worker_chunk, (ranges[nxt],)))
                    nxt += 1
                for b in window.popleft().get(timeout=900):
                    write(b)
                    done += 1
                progress()
        progress(True)
        print()
        proc.stdin.close()
        rc = proc.wait()
        if rc != 0:
            errlog.seek(0)
            raise SystemExit("ffmpeg gagal:\n" + errlog.read().decode("utf-8", "ignore")[-1500:])
        _meta_a = data.get('meta', {})
        if _meta_a.get('bgm') or (_meta_a.get('sfx') or {}).get('enabled'):
            from audio_engine import mux_audio_v2
            _tmp_vid = out + '.pre_audio.mp4'
            os.replace(out, _tmp_vid)
            try:
                _fps_a = float(cfg.get('fps', _meta_a.get('fps', 30)) if isinstance(cfg, dict) else getattr(cfg, 'fps', 30))
                _bdir_a = (cfg.get('base_dir') if isinstance(cfg, dict) else getattr(cfg, 'base_dir', None)) or os.path.dirname(os.path.abspath(getattr(args, 'scene', 'scene.json')))
                if not mux_audio_v2(_tmp_vid, out, data, (f1 - f0) / max(1.0, _fps_a), base_dir=_bdir_a, element_registry=ELEMENT_REGISTRY, start_sec=f0 / max(1.0, _fps_a)):
                    os.replace(_tmp_vid, out)
                    raise SystemExit('ffmpeg audio v2 gagal.')
            finally:
                if os.path.exists(_tmp_vid):
                    os.remove(_tmp_vid)
    except KeyboardInterrupt as _exc:
        logging.warning("[render.py:3718] Exception tertangkap: %s", _exc)
        print("\n[dibatalkan]")
        try:
            proc.kill()
        except Exception as _exc:  # noqa: BLE001
            logging.warning("[render.py:3722] Exception tertangkap: %s", _exc)
            pass
        raise SystemExit(130)
    finally:
        if pool is not None:
            pool.terminate()
    print(f"[selesai] {out}  ({os.path.getsize(out) / 1e6:.1f} MB, {time.time() - t_begin:.0f}s)")
    if getattr(args, "export_nle", None):
        from export.nle_exporter import export_fcpxml, export_premiere_xml
        _stem_base = os.path.splitext(out)[0]
        if args.export_nle in ("fcpxml", "all"):
            export_fcpxml(data, stems_dir="", out_path=_stem_base + ".fcpxml", scenes_dir=scene_dir)
            print(f"[nle] FCPXML diekspor -> {_stem_base}.fcpxml")
        if args.export_nle in ("premiere", "all"):
            export_premiere_xml(data, stems_dir="", out_path=_stem_base + "_premiere.xml", scenes_dir=scene_dir)
            print(f"[nle] Premiere XML diekspor -> {_stem_base}_premiere.xml")


if __name__ == "__main__":
    main()


try:
    from video.video_decoder import shutdown_decoders as _sd_cleanup
    import atexit as _atexit_r
    _atexit_r.register(_sd_cleanup)
except Exception as _exc:
    logging.warning("[render.py:3748] Exception tertangkap: %s", _exc)
    pass
