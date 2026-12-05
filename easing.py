"""easing.py - Kurva easing, spring physics, warna, dan utilitas timeline/proyeksi."""
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import bisect
import collections
import contextlib
import functools
import glob
import importlib.util
import json
import logging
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

import imageio_ffmpeg
import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps
logger = logging.getLogger(__name__)

_RESAMPLE = getattr(Image, "Resampling", Image)
RS = _RESAMPLE
BOX = _RESAMPLE.BOX
BILINEAR = _RESAMPLE.BILINEAR
BICUBIC = _RESAMPLE.BICUBIC
LANCZOS = _RESAMPLE.LANCZOS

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
                logger.warning("[col] gagal menjalankan tuple(): %s", _exc)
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
        logger.warning("[make_easing] gagal menjalankan isinstance(): %s", _exc)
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

__all__ = [
    "_RESAMPLE",
    "RS",
    "BOX",
    "BILINEAR",
    "BICUBIC",
    "LANCZOS",
    "YELLOW",
    "RED",
    "WHITE",
    "PAPER",
    "INK",
    "NAMED",
    "col",
    "lighten",
    "luminance",
    "clamp01",
    "lerp",
    "ease_io",
    "ease_out",
    "ease_back",
    "EASINGS",
    "EASING_NAMES",
    "_ease_key",
    "register_easing",
    "_e_linear",
    "_e_instant",
    "_e_in_quad",
    "_e_out_quad",
    "_e_io_quad",
    "_e_in_cubic",
    "_e_out_cubic",
    "_e_io_cubic",
    "_e_out_quart",
    "_e_in_expo",
    "_e_out_expo",
    "_e_io_expo",
    "_e_out_back",
    "_e_in_back",
    "_e_io_back",
    "_e_out_elastic",
    "_e_out_bounce",
    "make_spring",
    "make_bezier",
    "LEGACY_EASE_NAMES",
    "EASE_DEFAULT_NAME",
    "EASE_DEFAULT_FN",
    "is_legacy_ease",
    "make_easing",
    "listify",
    "get_t",
    "get_until",
    "env",
    "merc",
    "merc_arr",
    "unmerc",
    "fmt_num",
]
