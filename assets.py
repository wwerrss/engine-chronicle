"""assets.py - Manajemen cache aset LRU, resolusi font, dan GeoJSON."""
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
from easing import *  # noqa: F401,F403

GEOJSON_NAME = "ne_50m_admin_0_countries.geojson"
GEOJSON_URLS = [
    "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_50m_admin_0_countries.geojson",
    "https://github.com/nvkelso/natural-earth-vector/raw/master/geojson/ne_50m_admin_0_countries.geojson",
    "https://raw.githubusercontent.com/martynafford/natural-earth-geojson/master/50m/cultural/ne_50m_admin_0_countries.json",
]



# ============================================================================
# FONT (di-cache)
# ============================================================================
_ASSETS_FONTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "fonts")
FONT_OVERRIDE = {}
FONT_CANDIDATES = {
    "sans_bold": [
        os.path.join(_ASSETS_FONTS_DIR, "Inter-Bold.ttf"),
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
        "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
        "/Library/Fonts/Arial Bold.ttf", "C:/Windows/Fonts/arialbd.ttf", "DejaVuSans-Bold.ttf",
    ],
    "sans": [
        os.path.join(_ASSETS_FONTS_DIR, "Inter-Regular.ttf"),
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
        "/Library/Fonts/Arial.ttf", "C:/Windows/Fonts/arial.ttf", "DejaVuSans.ttf",
    ],
    "mono": [
        os.path.join(_ASSETS_FONTS_DIR, "JetBrainsMono-Bold.ttf"),
        "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "/usr/share/fonts/truetype/freefont/FreeMono.ttf",
        "/Library/Fonts/Courier New.ttf", "C:/Windows/Fonts/cour.ttf", "DejaVuSansMono.ttf",
    ],
    "mono_bold": [
        os.path.join(_ASSETS_FONTS_DIR, "JetBrainsMono-Bold.ttf"),
        "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
        "/usr/share/fonts/truetype/freefont/FreeMonoBold.ttf",
        "/Library/Fonts/Courier New Bold.ttf", "C:/Windows/Fonts/courbd.ttf", "DejaVuSansMono-Bold.ttf",
    ],
    "serif_bold": [
        os.path.join(_ASSETS_FONTS_DIR, "PlayfairDisplay-Bold.ttf"),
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
            logger.warning("[font_path] gagal memuat font: %s", _exc)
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
                logger.warning("[AssetManager.font] gagal memproses data JSON: %s", _exc)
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
            logger.warning("[AssetManager.image] gagal menjalankan getmtime(): %s", _exc)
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
                logger.warning("[AssetManager.preload] gagal menjalankan image(): %s", ex)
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


def ensure_geojson(path):
    if os.path.exists(path) and os.path.getsize(path) > 100_000:
        return path
    _base = os.path.dirname(os.path.abspath(__file__))
    for _cand in (
        os.path.join(_base, "assets", "earth", os.path.basename(path)),
        os.path.join(_base, "assets", os.path.basename(path)),
    ):
        if os.path.exists(_cand) and os.path.getsize(_cand) > 100_000:
            return _cand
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
            logger.warning("[ensure_geojson] gagal mengunduh/mengambil data jaringan: %s", ex)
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

__path__ = [os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")]

__all__ = [
    "_RESAMPLE",
    "RS",
    "BOX",
    "BILINEAR",
    "BICUBIC",
    "LANCZOS",
    "GEOJSON_NAME",
    "GEOJSON_URLS",
    "FONT_OVERRIDE",
    "FONT_CANDIDATES",
    "font_path",
    "AssetManager",
    "ASSETS",
    "get_font",
    "layout_marked",
    "ensure_geojson",
    "IMAGE_EXTS",
    "collect_image_paths",
]
