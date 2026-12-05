from __future__ import annotations
import logging
logger = logging.getLogger(__name__)
# -*- coding: utf-8 -*-
"""
audio/voice_mastering.py — Broadcast Voice Mastering Chain
===========================================================
Chain pemrosesan sinyal suara narasi berkualitas siaran:
  HPF 80 Hz  →  De-mud EQ -2.5 dB @ 250 Hz  →  Presence +2.5 dB @ 3.5 kHz
  →  3:1 Compressor (thr=-18 dB, att=8ms, rel=120ms)  →  Soft-limiter tanh

Semua filter menggunakan biquad IIR (sama dengan LUFS K-weighting di broadcast_mixer.py)
sehingga tidak memerlukan scipy di production — fallback pure-NumPy tersedia.

Penggunaan:
    from audio.voice_mastering import process_voice_stem
    vo_clean = process_voice_stem(vo_array, sr=48000)
"""

import math
from typing import Optional

import numpy as np


SAMPLE_RATE = 48000


# ---------------------------------------------------------------------------
# Biquad IIR engine (copy ringan dari broadcast_mixer._biquad_filter)
# ---------------------------------------------------------------------------

def _biquad(x: np.ndarray, b_coef: tuple, a_coef: tuple) -> np.ndarray:
    """Terapkan biquad IIR orde-2 ke sinyal (N,) atau (N, ch)."""
    b0, b1, b2 = b_coef
    a0, a1, a2 = a_coef
    b0, b1, b2 = b0 / a0, b1 / a0, b2 / a0
    a1, a2 = a1 / a0, a2 / a0

    try:
        from scipy.signal import lfilter
        b_arr = np.array([b0, b1, b2], dtype=np.float64)
        a_arr = np.array([1.0, a1, a2], dtype=np.float64)
        return lfilter(b_arr, a_arr, x, axis=0).astype(np.float32)
    except Exception as _exc:
        logger.warning("[_biquad] gagal memuat modul opsional (scipy.signal): %s", _exc)
        pass

    arr = np.asarray(x, dtype=np.float64)
    out = np.empty_like(arr)
    if arr.ndim == 1:
        z1 = z2 = 0.0
        for i in range(len(arr)):
            xi = float(arr[i])
            yi = b0 * xi + z1
            z1 = b1 * xi - a1 * yi + z2
            z2 = b2 * xi - a2 * yi
            out[i] = yi
    else:
        for ch in range(arr.shape[1]):
            z1 = z2 = 0.0
            for i in range(arr.shape[0]):
                xi = float(arr[i, ch])
                yi = b0 * xi + z1
                z1 = b1 * xi - a1 * yi + z2
                z2 = b2 * xi - a2 * yi
                out[i, ch] = yi
    return out.astype(np.float32)


# ---------------------------------------------------------------------------
# Individual filter builders
# ---------------------------------------------------------------------------

def _hpf_80hz(sr: float) -> tuple:
    """2nd-order Butterworth HPF @ 80 Hz."""
    w0 = 2.0 * math.pi * 80.0 / sr
    cos_w = math.cos(w0)
    alpha = math.sin(w0) / math.sqrt(2.0)
    b = ((1.0 + cos_w) * 0.5, -(1.0 + cos_w), (1.0 + cos_w) * 0.5)
    a = (1.0 + alpha, -2.0 * cos_w, 1.0 - alpha)
    return b, a


def _peaking_eq(sr: float, fc: float, gain_db: float, Q: float = 1.4) -> tuple:
    """Peaking EQ biquad — Audio EQ Cookbook."""
    A = 10.0 ** (gain_db / 40.0)
    w0 = 2.0 * math.pi * fc / sr
    cos_w = math.cos(w0)
    alpha = math.sin(w0) / (2.0 * Q)
    b = (1.0 + alpha * A, -2.0 * cos_w, 1.0 - alpha * A)
    a = (1.0 + alpha / A, -2.0 * cos_w, 1.0 - alpha / A)
    return b, a


# ---------------------------------------------------------------------------
# Kompressor gain (envelope follower, ratio 3:1, biquad-free)
# ---------------------------------------------------------------------------

def _apply_compressor(
    stereo: np.ndarray,
    sr: int,
    threshold_db: float = -18.0,
    ratio: float = 3.0,
    attack_ms: float = 8.0,
    release_ms: float = 120.0,
) -> np.ndarray:
    """
    Self-sidechain gain compressor.  Blok 5 ms, envelope follower identik dengan
    compute_sidechain_ducking_gain di broadcast_mixer.py agar kodenya mudah diaudit.
    """
    n = len(stereo)
    if n == 0:
        return stereo

    mono = 0.5 * (np.abs(stereo[:, 0]) + np.abs(stereo[:, 1]))
    hop = max(1, int(round(sr * 0.005)))
    n_blk = math.ceil(n / hop)
    padded = np.pad(mono, (0, n_blk * hop - n))
    rms_blk = np.sqrt(np.mean(padded.reshape(n_blk, hop) ** 2, axis=1) + 1e-12)
    rms_db = 20.0 * np.log10(np.maximum(rms_blk, 1e-12))

    att = math.exp(-5.0 / max(1.0, float(attack_ms)))
    rel = math.exp(-5.0 / max(5.0, float(release_ms)))

    gain_blk = np.ones(n_blk, dtype=np.float32)
    cur_g = 0.0  # gain reduction in dB (0 = no reduction)
    for i in range(n_blk):
        over = max(0.0, rms_db[i] - threshold_db)
        target_gr = over * (1.0 - 1.0 / ratio)
        if target_gr > cur_g:
            cur_g = att * cur_g + (1.0 - att) * target_gr
        else:
            cur_g = rel * cur_g + (1.0 - rel) * target_gr
        gain_blk[i] = 10.0 ** (-cur_g / 20.0)

    x_blk = np.arange(n_blk, dtype=np.float32) * hop
    x_smp = np.arange(n, dtype=np.float32)
    gain = np.interp(x_smp, x_blk, gain_blk).astype(np.float32)[:, None]
    return (stereo * gain).astype(np.float32)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def process_voice_stem(
    signal: np.ndarray,
    sr: int = SAMPLE_RATE,
    enable_hpf: bool = True,
    enable_demud: bool = True,
    enable_presence: bool = True,
    enable_compress: bool = True,
    enable_limiter: bool = True,
) -> np.ndarray:
    """
    Terapkan seluruh rantai mastering suara dokumenter ke sinyal stereo float32.

    Tahapan (semua opsional, default aktif semua):
      1. HPF 80 Hz          — buang rumble mikrofon & getaran bawah
      2. De-mud -2.5 dB     — kurangi kekeruhan frekuensi 250 Hz
      3. Presence +2.5 dB   — angkat kejelasan vokal 3.5 kHz, Q=1.4
      4. 3:1 Compressor     — thr=-18 dB, att=8ms, rel=120ms
      5. Soft-limiter tanh  — batas puncak -1 dBFS

    Parameters
    ----------
    signal : np.ndarray  shape (N,) mono atau (N, 2) stereo, float32 [-1..1]
    sr     : sample rate (default 48000)

    Returns
    -------
    np.ndarray float32 stereo (N, 2)
    """
    # Pastikan stereo
    arr = np.asarray(signal, dtype=np.float32)
    if arr.ndim == 1:
        arr = np.stack([arr, arr], axis=-1)
    elif arr.shape[1] == 1:
        arr = np.repeat(arr, 2, axis=1)
    else:
        arr = arr[:, :2]

    sr_f = float(max(8000, int(sr)))

    # 1. High-Pass Filter 80 Hz
    if enable_hpf:
        b, a = _hpf_80hz(sr_f)
        arr = _biquad(arr, b, a)

    # 2. De-mud cut: -2.5 dB @ 250 Hz, Q=1.4
    if enable_demud:
        b, a = _peaking_eq(sr_f, 250.0, -2.5, Q=1.4)
        arr = _biquad(arr, b, a)

    # 3. Presence boost: +2.5 dB @ 3500 Hz, Q=1.4
    if enable_presence:
        b, a = _peaking_eq(sr_f, 3500.0, +2.5, Q=1.4)
        arr = _biquad(arr, b, a)

    # 4. 3:1 Compressor
    if enable_compress:
        arr = _apply_compressor(arr, int(sr), threshold_db=-18.0, ratio=3.0,
                                attack_ms=8.0, release_ms=120.0)

    # 5. Soft-limiter tanh @ -1 dBFS
    if enable_limiter:
        ceiling = 10.0 ** (-1.0 / 20.0)   # ~0.8913
        arr = np.tanh(arr / ceiling) * ceiling

    return arr.astype(np.float32)
