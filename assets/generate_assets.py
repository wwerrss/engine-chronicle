# -*- coding: utf-8 -*-
"""
assets/generate_assets.py — Universal Documentary Asset Library Generator
=========================================================================
Menghasilkan aset standar siap pakai untuk setiap produksi dokumenter:
  1. assets/sfx/      (44.1 kHz mono WAV):
       whoosh.wav, paper_flip.wav, typewriter.wav, camera_shutter.wav,
       marker_highlight.wav, low_boom.wav
  2. assets/textures/ (1920x1080 PNG):
       paper_crumpled.png, film_grain.png, halftone_dots.png, vignette.png
  3. assets/bgm/      (seamless loop 24 detik, 44.1 kHz stereo WAV):
       investigative_tension.wav, geopolitics_ambient.wav,
       historical_piano.wav, tech_minimal.wav
"""
from __future__ import annotations

import json
import math
import os
import wave
from typing import Any, Dict, List

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

_ASSETS_DIR = os.path.dirname(os.path.abspath(__file__))
SFX_DIR = os.path.join(_ASSETS_DIR, "sfx")
TEX_DIR = os.path.join(_ASSETS_DIR, "textures")
BGM_DIR = os.path.join(_ASSETS_DIR, "bgm")
PROPS_DIR = os.path.join(_ASSETS_DIR, "props")
MANIFEST_PATH = os.path.join(_ASSETS_DIR, "asset_manifest.json")

SR_ASSET = 44100

ASSET_MANIFEST: Dict[str, Dict[str, Any]] = {
    "vox": {
        "bgm": "assets/bgm/tech_minimal.wav",
        "sfx": {"title": "data_pop", "card": "paper_flip", "transition": "whoosh", "highlight": "marker_highlight"},
        "textures": ["paper_crumpled.png", "halftone_dots.png", "vignette.png"],
    },
    "johnny_harris": {
        "bgm": "assets/bgm/geopolitics_ambient.wav",
        "sfx": {"title": "stamp_thud", "card": "paper_flip", "transition": "whoosh", "highlight": "marker_highlight"},
        "textures": ["paper_crumpled.png", "film_grain.png", "vignette.png"],
    },
    "netflix": {
        "bgm": "assets/bgm/investigative_tension.wav",
        "sfx": {"title": "low_boom", "riser": "riser_tension", "card": "camera_shutter", "archive": "radio_static"},
        "textures": ["film_grain.png", "dust_scratches.png", "vignette.png"],
    },
    "natgeo": {
        "bgm": "assets/bgm/geopolitics_ambient.wav",
        "sfx": {"title": "data_pop", "transition": "whoosh", "highlight": "marker_highlight"},
        "textures": ["paper_crumpled.png", "grid_blueprint.png", "vignette.png"],
    },
    "historical_explorer": {
        "bgm": "assets/bgm/historical_piano.wav",
        "sfx": {"title": "stamp_thud", "card": "paper_flip", "transition": "whoosh", "quote": "typewriter"},
        "textures": ["paper_crumpled.png", "film_grain.png", "dust_scratches.png", "vignette.png"],
    },
    "noir_investigation": {
        "bgm": "assets/bgm/investigative_tension.wav",
        "sfx": {"title": "low_boom", "riser": "riser_tension", "card": "camera_shutter", "archive": "radio_static", "stamp": "stamp_thud"},
        "textures": ["film_grain.png", "dust_scratches.png", "vignette.png"],
    },
    "corkboard_case": {
        "bgm": "assets/bgm/investigative_tension.wav",
        "sfx": {"title": "stamp_thud", "pin": "data_pop", "photo": "camera_shutter", "note": "paper_flip"},
        "textures": ["paper_crumpled.png", "film_grain.png", "vignette.png"],
    },
}


def _save_wav_mono(path: str, mono: np.ndarray, sr: int = SR_ASSET) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    peak = float(np.max(np.abs(mono))) if len(mono) else 0.0
    if peak > 0.95:
        mono = mono * (0.92 / peak)
    pcm = np.clip(mono * 32767.0, -32767, 32767).astype(np.int16)
    with wave.open(path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sr))
        wf.writeframes(pcm.tobytes())


def _save_wav_stereo(path: str, stereo: np.ndarray, sr: int = SR_ASSET) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    peak = float(np.max(np.abs(stereo))) if len(stereo) else 0.0
    if peak > 0.95:
        stereo = stereo * (0.90 / peak)
    pcm = np.clip(stereo * 32767.0, -32767, 32767).astype(np.int16)
    with wave.open(path, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(int(sr))
        wf.writeframes(pcm.tobytes())


def _ar_env(n: int, sr: int, att: float, rel: float) -> np.ndarray:
    t = np.arange(n, dtype=np.float32) / float(sr)
    dur = n / float(sr)
    a = np.clip(t / max(1e-4, att), 0.0, 1.0)
    r = np.clip(1.0 - (t - max(0.0, dur - rel)) / max(1e-4, rel), 0.0, 1.0)
    return (a * r).astype(np.float32)


def generate_sfx(out_dir: str = SFX_DIR, sr: int = SR_ASSET) -> List[str]:
    """Hasilkan 6 file SFX standar 44.1 kHz mono WAV."""
    os.makedirs(out_dir, exist_ok=True)
    rng = np.random.default_rng(2026)
    created: List[str] = []

    # 1. whoosh.wav (0.72s)
    dur = 0.72
    n = int(dur * sr)
    t = np.arange(n, dtype=np.float32) / sr
    u = t / dur
    noise = rng.normal(0.0, 1.0, size=n).astype(np.float32)
    smooth = np.convolve(noise, np.ones(11, dtype=np.float32) / 11.0, mode="same")
    sweep_f = 130.0 + 620.0 * np.sin(math.pi * u)
    phase = 2.0 * math.pi * np.cumsum(sweep_f) / sr
    sub = 0.40 * np.sin(2.0 * math.pi * (52.0 + 38.0 * u) * t)
    whoosh = (0.70 * smooth * (0.45 + 0.55 * np.cos(phase * 0.25)) + sub) * _ar_env(n, sr, 0.22, 0.34)
    p = os.path.join(out_dir, "whoosh.wav")
    _save_wav_mono(p, whoosh, sr)
    created.append(p)

    # 2. paper_flip.wav (0.45s)
    dur = 0.45
    n = int(dur * sr)
    t = np.arange(n, dtype=np.float32) / sr
    n1 = rng.normal(0.0, 1.0, size=n).astype(np.float32)
    # High-passed crisp paper friction + two quick transients
    hp = np.diff(n1, prepend=0.0)
    env1 = np.exp(-np.maximum(0.0, t - 0.03) * 28.0) * (t >= 0.03)
    env2 = np.exp(-np.maximum(0.0, t - 0.14) * 18.0) * (t >= 0.14)
    paper = (0.55 * hp * env1 + 0.70 * hp * env2) * _ar_env(n, sr, 0.01, 0.10)
    p = os.path.join(out_dir, "paper_flip.wav")
    _save_wav_mono(p, paper, sr)
    created.append(p)

    # 3. typewriter.wav (0.18s)
    dur = 0.18
    n = int(dur * sr)
    t = np.arange(n, dtype=np.float32) / sr
    strike = rng.normal(0.0, 1.0, size=n).astype(np.float32) * np.exp(-t * 145.0)
    mech = 0.45 * np.sin(2.0 * math.pi * 2350.0 * t) * np.exp(-t * 110.0)
    thud = 0.35 * np.sin(2.0 * math.pi * 190.0 * t) * np.exp(-t * 70.0)
    tw = (0.75 * strike + mech + thud) * _ar_env(n, sr, 0.002, 0.04)
    p = os.path.join(out_dir, "typewriter.wav")
    _save_wav_mono(p, tw, sr)
    created.append(p)

    # 4. camera_shutter.wav (0.25s)
    dur = 0.25
    n = int(dur * sr)
    t = np.arange(n, dtype=np.float32) / sr
    c1 = rng.normal(0.0, 1.0, size=n).astype(np.float32) * np.exp(-t * 170.0)
    t2 = np.maximum(0.0, t - 0.048)
    c2 = rng.normal(0.0, 1.0, size=n).astype(np.float32) * np.exp(-t2 * 195.0) * (t >= 0.048)
    metal = 0.30 * np.sin(2.0 * math.pi * 2900.0 * t) * np.exp(-t * 135.0)
    shutter = (0.75 * c1 + 0.60 * c2 + metal) * _ar_env(n, sr, 0.001, 0.04)
    p = os.path.join(out_dir, "camera_shutter.wav")
    _save_wav_mono(p, shutter, sr)
    created.append(p)

    # 5. marker_highlight.wav (0.50s)
    dur = 0.50
    n = int(dur * sr)
    t = np.arange(n, dtype=np.float32) / sr
    raw = rng.normal(0.0, 1.0, size=n).astype(np.float32)
    band = np.convolve(raw, np.ones(15, dtype=np.float32) / 15.0, mode="same")
    stroke = 0.65 + 0.35 * np.sin(2.0 * math.pi * 8.5 * t)
    marker = band * stroke * _ar_env(n, sr, 0.04, 0.12) * 0.85
    p = os.path.join(out_dir, "marker_highlight.wav")
    _save_wav_mono(p, marker, sr)
    created.append(p)

    # 6. low_boom.wav (1.40s)
    dur = 1.40
    n = int(dur * sr)
    t = np.arange(n, dtype=np.float32) / sr
    f_sweep = 115.0 * np.exp(-t * 14.0) + 41.2
    phase = 2.0 * math.pi * np.cumsum(f_sweep) / sr
    sub = 0.85 * np.sin(phase) * np.exp(-t * 2.6)
    harm = 0.32 * np.sin(phase * 2.0) * np.exp(-t * 4.2)
    impact = rng.normal(0.0, 1.0, size=n).astype(np.float32) * np.exp(-t * 42.0) * 0.45
    boom = np.tanh((sub + harm + impact) * 1.35) * _ar_env(n, sr, 0.006, 0.45)
    p = os.path.join(out_dir, "low_boom.wav")
    _save_wav_mono(p, boom, sr)
    created.append(p)

    # 7. riser_tension.wav (1.60s rising swell)
    dur = 1.60
    n = int(dur * sr)
    t = np.arange(n, dtype=np.float32) / sr
    u = t / dur
    rise_f = 60.0 + 440.0 * (u ** 2.2)
    phase_r = 2.0 * math.pi * np.cumsum(rise_f) / sr
    air = np.convolve(rng.normal(0.0, 1.0, size=n).astype(np.float32), np.ones(14, dtype=np.float32) / 14.0, mode="same")
    riser = (0.62 * np.sin(phase_r) + 0.28 * np.sin(phase_r * 1.5) + 0.45 * air) * (u ** 2.1) * _ar_env(n, sr, 0.05, 0.08)
    p = os.path.join(out_dir, "riser_tension.wav")
    _save_wav_mono(p, riser, sr)
    created.append(p)

    # 8. data_pop.wav (0.14s clean UI/stat pop)
    dur = 0.14
    n = int(dur * sr)
    t = np.arange(n, dtype=np.float32) / sr
    pop_f = 540.0 + 420.0 * np.exp(-t * 55.0)
    phase_p = 2.0 * math.pi * np.cumsum(pop_f) / sr
    pop = (0.78 * np.sin(phase_p) * np.exp(-t * 42.0) + 0.22 * np.sin(2.0 * math.pi * 1480.0 * t) * np.exp(-t * 75.0)) * _ar_env(n, sr, 0.002, 0.03)
    p = os.path.join(out_dir, "data_pop.wav")
    _save_wav_mono(p, pop, sr)
    created.append(p)

    # 9. radio_static.wav (0.85s archival radio static & 60Hz hum)
    dur = 0.85
    n = int(dur * sr)
    t = np.arange(n, dtype=np.float32) / sr
    raw_st = rng.normal(0.0, 1.0, size=n).astype(np.float32)
    bp = np.convolve(raw_st, np.ones(5, dtype=np.float32) / 5.0, mode="same") - np.convolve(raw_st, np.ones(35, dtype=np.float32) / 35.0, mode="same")
    crackle = (rng.random(n) > 0.992).astype(np.float32) * rng.normal(0.0, 1.2, size=n).astype(np.float32)
    hum = 0.12 * np.sin(2.0 * math.pi * 60.0 * t) + 0.08 * np.sin(2.0 * math.pi * 120.0 * t)
    static = (0.72 * bp + 0.45 * crackle + hum) * _ar_env(n, sr, 0.02, 0.10)
    p = os.path.join(out_dir, "radio_static.wav")
    _save_wav_mono(p, static, sr)
    created.append(p)

    # 10. stamp_thud.wav (0.35s heavy classified stamp impact)
    dur = 0.35
    n = int(dur * sr)
    t = np.arange(n, dtype=np.float32) / sr
    st_f = 165.0 * np.exp(-t * 32.0) + 48.0
    st_body = np.sin(2.0 * math.pi * np.cumsum(st_f) / sr) * np.exp(-t * 16.0)
    st_slap = rng.normal(0.0, 1.0, size=n).astype(np.float32) * np.exp(-t * 85.0)
    stamp = np.tanh((0.85 * st_body + 0.45 * st_slap) * 1.3) * _ar_env(n, sr, 0.002, 0.08)
    p = os.path.join(out_dir, "stamp_thud.wav")
    _save_wav_mono(p, stamp, sr)
    created.append(p)

    return created


def generate_textures(out_dir: str = TEX_DIR, width: int = 1920, height: int = 1080) -> List[str]:
    """Hasilkan 4 tekstur overlay 1920x1080 PNG."""
    os.makedirs(out_dir, exist_ok=True)
    rng = np.random.default_rng(4242)
    created: List[str] = []

    # 1. paper_crumpled.png (1920x1080 RGB warm paper + organic creases)
    low_h, low_w = 135, 240
    coarse = rng.normal(0.0, 1.0, size=(low_h, low_w)).astype(np.float32)
    coarse_img = Image.fromarray(np.clip((coarse * 0.25 + 0.5) * 255.0, 0, 255).astype(np.uint8), mode="L")
    coarse_up = coarse_img.resize((width, height), Image.Resampling.BICUBIC).filter(ImageFilter.GaussianBlur(radius=4.0))
    c_arr = np.asarray(coarse_up, dtype=np.float32) / 255.0 - 0.5
    # Tambahkan lipatan tajam (ridge) dari absolut gradien
    gx = np.abs(np.diff(c_arr, axis=1, prepend=c_arr[:, :1]))
    gy = np.abs(np.diff(c_arr, axis=0, prepend=c_arr[:1, :]))
    crease = np.clip((gx + gy) * 18.0, 0.0, 0.22)
    fine = rng.normal(0.0, 0.035, size=(height, width)).astype(np.float32)
    base_val = np.clip(0.92 + c_arr * 0.18 - crease + fine, 0.55, 1.0)
    paper_rgb = np.stack([
        np.clip(base_val * 246.0, 0, 255),
        np.clip(base_val * 240.0, 0, 255),
        np.clip(base_val * 224.0, 0, 255),
    ], axis=-1).astype(np.uint8)
    p = os.path.join(out_dir, "paper_crumpled.png")
    Image.fromarray(paper_rgb, mode="RGB").save(p, optimize=True)
    created.append(p)

    # 2. film_grain.png (1920x1080 L mid-gray centered grain)
    grain_small = rng.normal(0.0, 1.0, size=(height // 2, width // 2)).astype(np.float32)
    grain_mid = np.asarray(
        Image.fromarray(np.clip((grain_small * 0.16 + 0.5) * 255.0, 0, 255).astype(np.uint8), mode="L")
        .resize((width, height), Image.Resampling.BILINEAR),
        dtype=np.float32,
    )
    grain_fine = rng.normal(0.0, 16.0, size=(height, width)).astype(np.float32)
    grain_u8 = np.clip(grain_mid * 0.65 + 128.0 * 0.35 + grain_fine, 0, 255).astype(np.uint8)
    p = os.path.join(out_dir, "film_grain.png")
    Image.fromarray(grain_u8, mode="L").save(p, optimize=True)
    created.append(p)

    # 3. halftone_dots.png (1920x1080 L editorial halftone grid)
    y_idx, x_idx = np.mgrid[0:height, 0:width].astype(np.float32)
    # Rotated 22.5 deg dot grid (period ~ 10px)
    ang = math.radians(22.5)
    ca, sa = math.cos(ang), math.sin(ang)
    u = (x_idx * ca - y_idx * sa) / 10.0
    v = (x_idx * sa + y_idx * ca) / 10.0
    du = u - np.round(u)
    dv = v - np.round(v)
    dist = np.sqrt(du * du + dv * dv)
    dots = np.clip((0.30 - dist) * 5.5, 0.0, 1.0)
    dots_u8 = np.clip(dots * 255.0, 0, 255).astype(np.uint8)
    p = os.path.join(out_dir, "halftone_dots.png")
    Image.fromarray(dots_u8, mode="L").save(p, optimize=True)
    created.append(p)

    # 4. vignette.png (1920x1080 RGBA black with radial alpha edge darkening)
    nx = np.linspace(-1.0, 1.0, width, dtype=np.float32)[None, :]
    ny = np.linspace(-1.0, 1.0, height, dtype=np.float32)[:, None]
    r = np.sqrt(nx * nx * 0.85 + ny * ny)
    vig_alpha = np.clip((r - 0.52) / 0.85, 0.0, 1.0) ** 1.75
    vig_rgba = np.zeros((height, width, 4), dtype=np.uint8)
    vig_rgba[..., 3] = np.clip(vig_alpha * 220.0, 0, 255).astype(np.uint8)
    p = os.path.join(out_dir, "vignette.png")
    Image.fromarray(vig_rgba, mode="RGBA").save(p, optimize=True)
    created.append(p)

    # 5. dust_scratches.png (1920x1080 RGBA film dust & fine vertical scratches)
    ds = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    dr_ds = ImageDraw.Draw(ds, "RGBA")
    for _ in range(420):
        dx = int(rng.integers(0, width))
        dy = int(rng.integers(0, height))
        rad = int(rng.integers(1, 4))
        al = int(rng.integers(45, 130))
        dr_ds.ellipse([dx - rad, dy - rad, dx + rad, dy + rad], fill=(235, 228, 210, al))
    for _ in range(36):
        sx = int(rng.integers(0, width))
        sy0 = int(rng.integers(0, height - 120))
        slen = int(rng.integers(80, 480))
        al = int(rng.integers(35, 95))
        dr_ds.line([(sx, sy0), (sx + int(rng.integers(-6, 7)), min(height - 1, sy0 + slen))],
                   fill=(245, 240, 228, al), width=1)
    p = os.path.join(out_dir, "dust_scratches.png")
    ds.save(p, optimize=True)
    created.append(p)

    # 6. grid_blueprint.png (1920x1080 RGBA technical blueprint grid)
    gb = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    dr_gb = ImageDraw.Draw(gb, "RGBA")
    minor = 40
    major = 200
    for x in range(0, width, minor):
        is_maj = (x % major == 0)
        dr_gb.line([(x, 0), (x, height)], fill=(120, 195, 255, 72 if is_maj else 26), width=2 if is_maj else 1)
    for y in range(0, height, minor):
        is_maj = (y % major == 0)
        dr_gb.line([(0, y), (width, y)], fill=(120, 195, 255, 72 if is_maj else 26), width=2 if is_maj else 1)
    p = os.path.join(out_dir, "grid_blueprint.png")
    gb.save(p, optimize=True)
    created.append(p)

    return created


def _apply_stereo_widening_and_calibrate(stereo: np.ndarray, sr: int = SR_ASSET, width_amt: float = 0.28) -> np.ndarray:
    """Efek ruang stereo ringan (micro-delay + mid/side widening) & kalibrasi puncak."""
    l = stereo[:, 0]
    r = stereo[:, 1]
    mid = 0.5 * (l + r)
    side = 0.5 * (l - r)
    d_samples = max(1, int(0.011 * sr))
    chorus = np.roll(mid, d_samples) * 0.14
    l_out = mid + side * (1.0 + width_amt) + chorus
    r_out = mid - side * (1.0 + width_amt) - chorus
    out = np.stack([l_out, r_out], axis=-1).astype(np.float32)
    rms = float(np.sqrt(np.mean(out * out))) if len(out) else 0.0
    if rms > 1e-5:
        out = out * (0.14 / rms)  # kalibrasi level konsisten untuk broadcast_mixer (-14 LUFS)
    peak = float(np.max(np.abs(out))) if len(out) else 0.0
    if peak > 0.85:
        out = out * (0.85 / peak)
    return out


def _make_seamless_loop(stereo: np.ndarray, sr: int = SR_ASSET, xfade_sec: float = 0.08) -> np.ndarray:
    """Pastikan akhir dan awal klip menyambung mulus tanpa bunyi klik."""
    stereo = _apply_stereo_widening_and_calibrate(stereo, sr=sr)
    xf = max(1, int(xfade_sec * sr))
    if len(stereo) <= xf * 2:
        return stereo
    fade_out = np.linspace(1.0, 0.0, xf, dtype=np.float32)[:, None]
    fade_in = np.linspace(0.0, 1.0, xf, dtype=np.float32)[:, None]
    out = stereo.copy()
    out[:xf] = out[:xf] * fade_in + stereo[-xf:] * fade_out
    out[-xf:] = stereo[-xf:] * fade_in + stereo[:xf] * fade_out
    return out


def generate_bgm(out_dir: str = BGM_DIR, sr: int = SR_ASSET, dur: float = 24.0) -> List[str]:
    """Hasilkan 4 file BGM seamless loop 24 detik, 44.1 kHz stereo WAV."""
    os.makedirs(out_dir, exist_ok=True)
    n = int(round(dur * sr))
    t = np.arange(n, dtype=np.float32) / float(sr)
    rng = np.random.default_rng(777)
    created: List[str] = []

    def _q_freq(f: float) -> float:
        # Kuantisasi frekuensi ke kelipatan 1/dur agar fasa tepat 0 pada t=0 & t=dur
        cycles = max(1, int(round(f * dur)))
        return cycles / dur

    # 1. investigative_tension.wav (120 BPM pulse = 2 Hz = 48 cycles / 24s)
    f_root = _q_freq(55.0)  # A1
    f_min3 = _q_freq(65.41) # C2
    f_fifth = _q_freq(82.41) # E2
    pulse_lfo = 0.55 + 0.45 * np.sin(2.0 * math.pi * _q_freq(2.0) * t) ** 4
    pad_l = (
        0.35 * np.sin(2.0 * math.pi * f_root * t)
        + 0.22 * np.sin(2.0 * math.pi * (f_root * 2.0) * t + 0.3)
        + 0.14 * np.sin(2.0 * math.pi * f_min3 * 2.0 * t)
    ) * (0.75 + 0.25 * np.sin(2.0 * math.pi * _q_freq(0.125) * t))
    pad_r = (
        0.35 * np.sin(2.0 * math.pi * f_root * t + 0.2)
        + 0.22 * np.sin(2.0 * math.pi * f_fifth * 2.0 * t + 0.5)
        + 0.14 * np.sin(2.0 * math.pi * f_min3 * 2.0 * t + 0.4)
    ) * (0.75 + 0.25 * np.cos(2.0 * math.pi * _q_freq(0.125) * t))
    tick_env = np.exp(-((t * 2.0) % 1.0) * 24.0)
    tick = rng.normal(0.0, 0.08, size=n).astype(np.float32) * tick_env
    bass = 0.26 * np.sin(2.0 * math.pi * f_root * t) * pulse_lfo
    inv = np.stack([pad_l + bass + tick, pad_r + bass + tick * 0.8], axis=-1).astype(np.float32) * 0.55
    p = os.path.join(out_dir, "investigative_tension.wav")
    _save_wav_stereo(p, _make_seamless_loop(inv, sr), sr)
    created.append(p)

    # 2. geopolitics_ambient.wav (deep warm cinematic pad + slow harmonic swell)
    g1 = _q_freq(73.42)  # D2
    g2 = _q_freq(110.0)  # A2
    g3 = _q_freq(146.83) # D3
    g4 = _q_freq(174.61) # F3
    sw1 = 0.65 + 0.35 * np.sin(2.0 * math.pi * _q_freq(1.0 / 12.0) * t)
    sw2 = 0.65 + 0.35 * np.cos(2.0 * math.pi * _q_freq(1.0 / 8.0) * t)
    gl = 0.38 * np.sin(2.0 * math.pi * g1 * t) + 0.25 * np.sin(2.0 * math.pi * g2 * t) * sw1 + 0.15 * np.sin(2.0 * math.pi * g4 * t) * sw2
    gr = 0.38 * np.sin(2.0 * math.pi * g1 * t + 0.25) + 0.25 * np.sin(2.0 * math.pi * g3 * t) * sw2 + 0.15 * np.sin(2.0 * math.pi * g2 * t + 0.6) * sw1
    geo = np.stack([gl, gr], axis=-1).astype(np.float32) * 0.50
    p = os.path.join(out_dir, "geopolitics_ambient.wav")
    _save_wav_stereo(p, _make_seamless_loop(geo, sr), sr)
    created.append(p)

    # 3. historical_piano.wav (4-chord gentle arpeggio Am - F - C - G over 24s = 6s/chord)
    chords = [
        [220.0, 261.63, 329.63, 440.0],  # Am
        [174.61, 220.0, 261.63, 349.23], # F
        [130.81, 196.0, 261.63, 329.63], # C
        [196.0, 246.94, 293.66, 392.0],  # G
    ]
    pl = np.zeros(n, dtype=np.float32)
    pr = np.zeros(n, dtype=np.float32)
    note_dur = 1.5  # 16 notes across 24s
    for step_idx in range(16):
        chord = chords[step_idx // 4]
        freq = chord[step_idx % 4]
        s0 = int(step_idx * note_dur * sr)
        s1 = min(n, s0 + int(3.2 * sr))
        lt = np.arange(s1 - s0, dtype=np.float32) / sr
        env = np.clip(lt / 0.02, 0.0, 1.0) * np.exp(-lt * 1.45)
        tone = (0.65 * np.sin(2.0 * math.pi * freq * lt) + 0.25 * np.sin(2.0 * math.pi * freq * 2.0 * lt) * np.exp(-lt * 2.2)) * env
        pan = 0.5 + 0.25 * math.sin(step_idx * 0.9)
        pl[s0:s1] += tone * (1.0 - pan * 0.35)
        pr[s0:s1] += tone * (0.65 + pan * 0.35)
    piano = np.stack([pl, pr], axis=-1).astype(np.float32) * 0.48
    p = os.path.join(out_dir, "historical_piano.wav")
    _save_wav_stereo(p, _make_seamless_loop(piano, sr), sr)
    created.append(p)

    # 4. tech_minimal.wav (clean minimal synth plucks + steady sub pulse)
    notes_tech = [261.63, 329.63, 392.0, 523.25, 392.0, 329.63, 293.66, 392.0]
    tl = np.zeros(n, dtype=np.float32)
    tr = np.zeros(n, dtype=np.float32)
    step_s = 0.5  # 48 steps across 24s
    for idx_step in range(48):
        f_n = notes_tech[idx_step % len(notes_tech)]
        s0 = int(idx_step * step_s * sr)
        s1 = min(n, s0 + int(0.45 * sr))
        lt = np.arange(s1 - s0, dtype=np.float32) / sr
        env = np.clip(lt / 0.006, 0.0, 1.0) * np.exp(-lt * 9.5)
        pluck = (0.70 * np.sin(2.0 * math.pi * f_n * lt) + 0.22 * np.sin(2.0 * math.pi * f_n * 2.0 * lt)) * env * 0.35
        if idx_step % 2 == 0:
            tl[s0:s1] += pluck * 0.85
            tr[s0:s1] += pluck * 0.55
        else:
            tl[s0:s1] += pluck * 0.55
            tr[s0:s1] += pluck * 0.85
    sub_tech = 0.24 * np.sin(2.0 * math.pi * _q_freq(65.41) * t) * (0.6 + 0.4 * np.sin(2.0 * math.pi * _q_freq(1.0) * t))
    tech = np.stack([tl + sub_tech, tr + sub_tech], axis=-1).astype(np.float32) * 0.55
    p = os.path.join(out_dir, "tech_minimal.wav")
    _save_wav_stereo(p, _make_seamless_loop(tech, sr), sr)
    created.append(p)

    return created


def build_tactile_props_library(out_dir: str = PROPS_DIR) -> List[str]:
    """
    Generate dan simpan cache properti fisik resolusi tinggi di assets/props/
    untuk rendering cepat 30/60 FPS pada plugin tactile_desk_fx.
    """
    os.makedirs(out_dir, exist_ok=True)
    rng = np.random.default_rng(9001)
    created: List[str] = []

    # 1. brass_compass_body.png (512x512 RGBA) & brass_compass_needle.png
    S = 512
    c_body = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    dc = ImageDraw.Draw(c_body, "RGBA")
    cx = cy = S // 2
    # Ring kuningan luar dengan specular highlight
    dc.ellipse([cx - 230, cy - 230, cx + 230, cy + 230], fill=(168, 128, 52, 255), outline=(85, 60, 22, 255), width=6)
    dc.ellipse([cx - 216, cy - 216, cx + 216, cy + 216], fill=(214, 174, 82, 255))
    dc.ellipse([cx - 196, cy - 196, cx + 196, cy + 196], fill=(142, 104, 42, 255))
    # Wajah kompas perkamen
    dc.ellipse([cx - 182, cy - 182, cx + 182, cy + 182], fill=(240, 228, 198, 255), outline=(92, 70, 38, 255), width=3)
    # Skala derajat melingkar (72 tick)
    for deg in range(0, 360, 5):
        rad = math.radians(deg)
        r0 = 152 if deg % 30 == 0 else (162 if deg % 15 == 0 else 168)
        r1 = 178
        w_line = 3 if deg % 30 == 0 else 1
        dc.line([(cx + r0 * math.cos(rad), cy + r0 * math.sin(rad)),
                 (cx + r1 * math.cos(rad), cy + r1 * math.sin(rad))], fill=(58, 44, 28, 230), width=w_line)
    # Mawar angin (8-point star)
    for k_ang in range(8):
        ang = math.radians(k_ang * 45)
        r_tip = 132 if k_ang % 2 == 0 else 92
        p_tip = (cx + r_tip * math.sin(ang), cy - r_tip * math.cos(ang))
        p_l = (cx + 22 * math.sin(ang - 0.5), cy - 22 * math.cos(ang - 0.5))
        p_r = (cx + 22 * math.sin(ang + 0.5), cy - 22 * math.cos(ang + 0.5))
        dc.polygon([p_tip, p_l, (cx, cy)], fill=(120, 88, 44, 180))
        dc.polygon([p_tip, p_r, (cx, cy)], fill=(185, 148, 86, 150))
    # Specular highlight kaca
    dc.arc([cx - 175, cy - 175, cx + 175, cy + 175], start=200, end=295, fill=(255, 250, 235, 130), width=10)
    p = os.path.join(out_dir, "brass_compass_body.png")
    c_body.save(p, optimize=True)
    created.append(p)

    c_needle = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    dn = ImageDraw.Draw(c_needle, "RGBA")
    dn.polygon([(cx, cy - 146), (cx - 14, cy), (cx + 14, cy)], fill=(190, 42, 36, 255))
    dn.polygon([(cx, cy + 146), (cx - 14, cy), (cx + 14, cy)], fill=(45, 48, 55, 255))
    dn.ellipse([cx - 16, cy - 16, cx + 16, cy + 16], fill=(215, 178, 88, 255), outline=(70, 50, 20, 255), width=2)
    p = os.path.join(out_dir, "brass_compass_needle.png")
    c_needle.save(p, optimize=True)
    created.append(p)

    # 2. magnifying_glass.png (512x512 RGBA)
    mg = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    dm = ImageDraw.Draw(mg, "RGBA")
    # Gagang kayu gelap + ferrule kuningan
    dm.line([(cx + 108, cy + 108), (cx + 228, cy + 228)], fill=(54, 34, 20, 255), width=30)
    dm.line([(cx + 105, cy + 105), (cx + 132, cy + 132)], fill=(198, 162, 76, 255), width=32)
    # Bingkai lensa logam
    dm.ellipse([cx - 148, cy - 148, cx + 148, cy + 148], fill=(140, 146, 154, 255), outline=(55, 58, 64, 255), width=4)
    dm.ellipse([cx - 130, cy - 130, cx + 130, cy + 130], fill=(210, 232, 245, 48), outline=(220, 224, 230, 210), width=3)
    dm.arc([cx - 118, cy - 118, cx + 118, cy + 118], start=205, end=275, fill=(255, 255, 255, 165), width=8)
    p = os.path.join(out_dir, "magnifying_glass.png")
    mg.save(p, optimize=True)
    created.append(p)

    # 3. coffee_cup.png & coffee_stain.png (384x384 RGBA)
    CS = 384
    cc = Image.new("RGBA", (CS, CS), (0, 0, 0, 0))
    dcup = ImageDraw.Draw(cc, "RGBA")
    uc = CS // 2
    # Gagang cangkir
    dcup.arc([uc + 86, uc - 38, uc + 158, uc + 38], start=270, end=90, fill=(232, 226, 214, 255), width=22)
    # Piringan tatakan & cangkir keramik
    dcup.ellipse([uc - 138, uc - 138, uc + 138, uc + 138], fill=(224, 218, 204, 255), outline=(165, 158, 146, 255), width=3)
    dcup.ellipse([uc - 102, uc - 102, uc + 102, uc + 102], fill=(242, 238, 228, 255), outline=(182, 174, 160, 255), width=3)
    # Isi kopi hitam pekat + kilau
    dcup.ellipse([uc - 86, uc - 86, uc + 86, uc + 86], fill=(32, 18, 10, 255))
    dcup.arc([uc - 74, uc - 74, uc + 74, uc + 74], start=210, end=285, fill=(175, 130, 92, 120), width=5)
    p = os.path.join(out_dir, "coffee_cup.png")
    cc.save(p, optimize=True)
    created.append(p)

    cst = Image.new("RGBA", (CS, CS), (0, 0, 0, 0))
    dcst = ImageDraw.Draw(cst, "RGBA")
    dcst.ellipse([uc - 92, uc - 92, uc + 92, uc + 92], outline=(98, 56, 24, 95), width=9)
    dcst.ellipse([uc - 84, uc - 84, uc + 84, uc + 84], outline=(112, 66, 30, 55), width=4)
    cst = cst.filter(ImageFilter.GaussianBlur(radius=1.6))
    p = os.path.join(out_dir, "coffee_stain.png")
    cst.save(p, optimize=True)
    created.append(p)

    # 4. pushpins (96x96 RGBA) & paperclip_metal.png
    pin_colors = {
        "pushpin_red.png": ((198, 38, 38, 255), (242, 100, 95, 255)),
        "pushpin_brass.png": ((196, 154, 62, 255), (245, 212, 128, 255)),
        "pushpin_silver.png": ((165, 172, 180, 255), (235, 240, 245, 255)),
    }
    for fname, (c_dark, c_hi) in pin_colors.items():
        pin = Image.new("RGBA", (96, 96), (0, 0, 0, 0))
        dp = ImageDraw.Draw(pin, "RGBA")
        dp.ellipse([26, 28, 76, 78], fill=(0, 0, 0, 95))
        dp.ellipse([20, 20, 72, 72], fill=c_dark, outline=(40, 35, 32, 210), width=2)
        dp.ellipse([28, 28, 60, 60], fill=c_hi)
        dp.ellipse([34, 32, 46, 44], fill=(255, 255, 255, 190))
        p = os.path.join(out_dir, fname)
        pin.save(p, optimize=True)
        created.append(p)

    pc = Image.new("RGBA", (96, 160), (0, 0, 0, 0))
    dpc = ImageDraw.Draw(pc, "RGBA")
    dpc.rounded_rectangle([24, 16, 72, 144], radius=22, outline=(185, 192, 200, 255), width=6)
    dpc.rounded_rectangle([34, 34, 62, 126], radius=14, outline=(225, 230, 236, 255), width=5)
    p = os.path.join(out_dir, "paperclip_metal.png")
    pc.save(p, optimize=True)
    created.append(p)

    # 5. postmark_stamp.png (320x320 RGBA)
    pm = Image.new("RGBA", (320, 320), (0, 0, 0, 0))
    dpm = ImageDraw.Draw(pm, "RGBA")
    ink = (128, 38, 34, 175)
    dpm.ellipse([24, 24, 296, 296], outline=ink, width=5)
    dpm.ellipse([38, 38, 282, 282], outline=ink, width=2)
    dpm.line([(40, 140), (280, 140)], fill=ink, width=2)
    dpm.line([(40, 180), (280, 180)], fill=ink, width=2)
    for wy in (148, 160, 172):
        pts = [(x, wy + int(4 * math.sin(x * 0.12))) for x in range(210, 312, 8)]
        dpm.line(pts, fill=ink, width=2)
    p = os.path.join(out_dir, "postmark_stamp.png")
    pm.save(p, optimize=True)
    created.append(p)

    # 6. quill_inkwell.png & antique_telescope.png
    qi = Image.new("RGBA", (320, 384), (0, 0, 0, 0))
    dqi = ImageDraw.Draw(qi, "RGBA")
    # Bulu pena (diagonal)
    dqi.polygon([(140, 265), (275, 28), (292, 48), (195, 195), (156, 265)], fill=(238, 232, 218, 255), outline=(140, 128, 110, 210))
    dqi.line([(142, 272), (282, 36)], fill=(195, 178, 142, 255), width=5)
    # Wadah tinta kuningan + kaca gelap
    dqi.rounded_rectangle([78, 242, 198, 352], radius=18, fill=(32, 28, 26, 255), outline=(182, 142, 62, 255), width=5)
    dqi.ellipse([104, 224, 172, 258], fill=(198, 158, 72, 255), outline=(92, 68, 28, 255), width=3)
    dqi.ellipse([120, 232, 156, 248], fill=(16, 14, 18, 255))
    p = os.path.join(out_dir, "quill_inkwell.png")
    qi.save(p, optimize=True)
    created.append(p)

    tel = Image.new("RGBA", (512, 180), (0, 0, 0, 0))
    dt = ImageDraw.Draw(tel, "RGBA")
    dt.rounded_rectangle([24, 38, 220, 142], radius=12, fill=(102, 58, 30, 255), outline=(188, 148, 68, 255), width=5)
    dt.rounded_rectangle([216, 48, 358, 132], radius=8, fill=(196, 156, 72, 255), outline=(92, 68, 26, 255), width=4)
    dt.rounded_rectangle([354, 58, 482, 122], radius=6, fill=(218, 178, 92, 255), outline=(92, 68, 26, 255), width=3)
    dt.ellipse([18, 40, 44, 140], fill=(140, 185, 210, 180), outline=(210, 170, 82, 255), width=4)
    p = os.path.join(out_dir, "antique_telescope.png")
    tel.save(p, optimize=True)
    created.append(p)

    # 7. corkboard_bg.png & dark_wood_desk.png (960x540 tileable/upscalable)
    bw, bh = 960, 540
    cork_n = rng.normal(0.0, 18.0, size=(bh, bw)).astype(np.float32)
    cork_c = rng.normal(0.0, 12.0, size=(bh // 6, bw // 6)).astype(np.float32)
    cork_up = np.asarray(Image.fromarray(np.clip(cork_c + 128, 0, 255).astype(np.uint8), "L").resize((bw, bh), Image.Resampling.BILINEAR), dtype=np.float32) - 128.0
    cork_rgb = np.stack([
        np.clip(164.0 + cork_n * 0.7 + cork_up * 0.8, 70, 220),
        np.clip(122.0 + cork_n * 0.6 + cork_up * 0.7, 50, 185),
        np.clip(78.0 + cork_n * 0.4 + cork_up * 0.5, 30, 140),
    ], axis=-1).astype(np.uint8)
    p = os.path.join(out_dir, "corkboard_bg.png")
    Image.fromarray(cork_rgb, mode="RGB").save(p, optimize=True)
    created.append(p)

    y_g, x_g = np.mgrid[0:bh, 0:bw].astype(np.float32)
    grain_w = np.sin(y_g * 0.14 + np.sin(x_g * 0.015) * 4.5) * 8.0 + rng.normal(0.0, 4.0, size=(bh, bw))
    wood_rgb = np.stack([
        np.clip(46.0 + grain_w * 0.9, 14, 95),
        np.clip(31.0 + grain_w * 0.65, 10, 72),
        np.clip(22.0 + grain_w * 0.45, 8, 55),
    ], axis=-1).astype(np.uint8)
    p = os.path.join(out_dir, "dark_wood_desk.png")
    Image.fromarray(wood_rgb, mode="RGB").save(p, optimize=True)
    created.append(p)

    return created


def write_asset_manifest(path: str = MANIFEST_PATH) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(ASSET_MANIFEST, f, indent=2, ensure_ascii=False)
    return path


def generate_all() -> Dict[str, List[str]]:
    """Bangun seluruh pustaka aset SFX, Textures, BGM, Props, dan Manifest."""
    sfx = generate_sfx()
    tex = generate_textures()
    bgm = generate_bgm()
    props = build_tactile_props_library()
    man = write_asset_manifest()
    return {"sfx": sfx, "textures": tex, "bgm": bgm, "props": props, "manifest": [man]}


if __name__ == "__main__":
    res = generate_all()
    for cat, files in res.items():
        print(f"[{cat.upper()}] {len(files)} file dibuat:")
        for f in files:
            sz_kb = os.path.getsize(f) / 1024.0
            print(f"  - {os.path.relpath(f)} ({sz_kb:.1f} KB)")
