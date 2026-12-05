from __future__ import annotations
# -*- coding: utf-8 -*-
"""
audio/audio_editor.py — J-Cut & L-Cut Audio Transition Engine
=============================================================
Menambahkan transisi audio sinematik profesional di batas antar-adegan:

  J-Cut : audio adegan berikutnya (BGM/SFX ambience) masuk SEBELUM
          gambar adegan itu muncul — penonton "mendengar" sebelum "melihat".
  L-Cut : audio narasi (VO) adegan sebelumnya berlanjut melewati titik
          potong gambar, lalu fade-out — memberikan kesinambungan naratif.

Penggunaan:
    from audio.audio_editor import apply_jl_cuts
    master_out = apply_jl_cuts(
        master_mix,       # np.ndarray (N,2) float32 — audio campuran penuh
        vo_stem,          # np.ndarray (N,2) float32 — stem narasi saja
        music_stem,       # np.ndarray (N,2) float32 — stem musik latar saja
        scene_boundaries, # list[float] — waktu mulai tiap adegan (detik)
        sr=48000,
        j_cut_sec=0.5,    # berapa detik sebelum batas adegan BGM N+1 masuk
        l_cut_sec=0.3,    # berapa detik VO N berlanjut ke adegan N+1
    )
"""

import math
from typing import List, Optional

import numpy as np


SAMPLE_RATE = 48000


def _fade_in(arr: np.ndarray, fade_samples: int) -> np.ndarray:
    """Linear fade-in pada awal array."""
    n = min(fade_samples, len(arr))
    if n <= 0:
        return arr
    out = arr.copy()
    ramp = np.linspace(0.0, 1.0, n, dtype=np.float32)
    out[:n] *= ramp[:, None] if arr.ndim == 2 else ramp
    return out


def _fade_out(arr: np.ndarray, fade_samples: int) -> np.ndarray:
    """Linear fade-out pada akhir array."""
    n = min(fade_samples, len(arr))
    if n <= 0:
        return arr
    out = arr.copy()
    ramp = np.linspace(1.0, 0.0, n, dtype=np.float32)
    out[-n:] *= ramp[:, None] if arr.ndim == 2 else ramp
    return out


def _crossfade(a: np.ndarray, b: np.ndarray, fade_samples: int) -> np.ndarray:
    """
    Crossfade tumpang-tindih *a* (akhir) dan *b* (awal) sepanjang fade_samples.
    Mengembalikan array berukuran len(a) + len(b) - fade_samples.
    """
    n_a, n_b = len(a), len(b)
    n_fade = min(fade_samples, n_a, n_b)
    if n_fade <= 0:
        return np.concatenate([a, b], axis=0)

    ramp_out = np.linspace(1.0, 0.0, n_fade, dtype=np.float32)
    ramp_in  = np.linspace(0.0, 1.0, n_fade, dtype=np.float32)

    total = n_a + n_b - n_fade
    ndim = a.ndim
    out = np.zeros((total, 2) if ndim == 2 else (total,), dtype=np.float32)

    if ndim == 2:
        out[:n_a - n_fade] = a[:n_a - n_fade]
        out[n_a - n_fade: n_a] = a[n_a - n_fade:] * ramp_out[:, None] \
                                 + b[:n_fade]       * ramp_in[:, None]
        out[n_a:] = b[n_fade:]
    else:
        out[:n_a - n_fade] = a[:n_a - n_fade]
        out[n_a - n_fade: n_a] = a[n_a - n_fade:] * ramp_out + b[:n_fade] * ramp_in
        out[n_a:] = b[n_fade:]

    return out


def apply_jl_cuts(
    master_mix: np.ndarray,
    vo_stem: Optional[np.ndarray],
    music_stem: Optional[np.ndarray],
    scene_boundaries: List[float],
    sr: int = SAMPLE_RATE,
    j_cut_sec: float = 0.5,
    l_cut_sec: float = 0.3,
    music_j_gain: float = 0.35,
) -> np.ndarray:
    """
    Terapkan J-Cut & L-Cut pada campuran audio master.

    Proses (per batas adegan):
    ─────────────────────────
    J-Cut  Ambil slice musik adegan berikutnya, fade-in, dan campurkan
           ke dalam master mulai j_cut_sec SEBELUM batas adegan.
    L-Cut  Ambil slice VO adegan sebelumnya, fade-out, dan campurkan
           ke dalam master mulai dari batas adegan selama l_cut_sec.

    Parameters
    ----------
    master_mix       : audio campuran penuh float32 (N, 2) atau (N,)
    vo_stem          : stem narasi saja (boleh None → J/L-cut tetap berjalan untuk BGM)
    music_stem       : stem musik latar (boleh None → L-cut tetap berjalan untuk VO)
    scene_boundaries : list timestamp (detik) awal setiap adegan
    sr               : sample rate
    j_cut_sec        : berapa detik sebelum batas adegan BGM berikutnya masuk
    l_cut_sec        : berapa detik VO lama berlanjut melewati batas adegan
    music_j_gain     : gain faktor musik yang di-blend saat J-cut (0.0–1.0)

    Returns
    -------
    np.ndarray float32 stereo yang telah diperbaiki transisinya
    """
    out = np.asarray(master_mix, dtype=np.float32).copy()
    total = len(out)

    if total == 0 or not scene_boundaries:
        return out

    is_stereo = (out.ndim == 2)

    def _idx(sec: float) -> int:
        return max(0, min(total - 1, int(round(float(sec) * sr))))

    j_samp = max(1, int(round(j_cut_sec * sr)))
    l_samp = max(1, int(round(l_cut_sec * sr)))

    for boundary_sec in scene_boundaries:
        b_idx = _idx(boundary_sec)
        if b_idx <= 0 or b_idx >= total - 1:
            continue

        # --- J-Cut: bleeds music from scene N+1 into N (j_cut_sec before cut) ---
        if music_stem is not None and len(music_stem) > 0:
            m = np.asarray(music_stem, dtype=np.float32)
            # Ambil segmen musik mulai dari titik batas
            m_start = min(b_idx, len(m) - 1)
            m_seg = m[m_start: m_start + j_samp] if m_start < len(m) else np.zeros((j_samp, 2) if is_stereo else (j_samp,), dtype=np.float32)
            # Pad jika terlalu pendek
            if len(m_seg) < j_samp:
                pad_shape = (j_samp - len(m_seg), 2) if is_stereo else (j_samp - len(m_seg),)
                m_seg = np.concatenate([m_seg, np.zeros(pad_shape, dtype=np.float32)], axis=0)

            # Fade-in dari nol ke gain penuh selama j_cut_sec
            ramp = np.linspace(0.0, 1.0, j_samp, dtype=np.float32)
            j_start = max(0, b_idx - j_samp)
            actual_len = min(j_samp, total - j_start)
            if actual_len > 0:
                if is_stereo:
                    out[j_start: j_start + actual_len] += \
                        (m_seg[:actual_len] * ramp[:actual_len, None] * music_j_gain)
                else:
                    out[j_start: j_start + actual_len] += \
                        (m_seg[:actual_len, 0] * ramp[:actual_len] * music_j_gain)

        # --- L-Cut: extends VO from scene N into N+1 (l_cut_sec after cut) ---
        if vo_stem is not None and len(vo_stem) > 0:
            v = np.asarray(vo_stem, dtype=np.float32)
            # Ambil ekor VO sebelum batas
            v_end = min(b_idx, len(v))
            v_seg = v[max(0, v_end - l_samp): v_end]
            if len(v_seg) == 0:
                continue

            # Fade-out dari penuh ke nol
            n_seg = len(v_seg)
            ramp_out = np.linspace(1.0, 0.0, n_seg, dtype=np.float32)
            # Campurkan ke audio setelah batas adegan
            actual_len = min(n_seg, total - b_idx)
            if actual_len > 0:
                if is_stereo and v_seg.ndim == 2:
                    out[b_idx: b_idx + actual_len] += \
                        v_seg[-actual_len:] * ramp_out[-actual_len:, None]
                elif is_stereo:
                    tail = v_seg[-actual_len:]
                    out[b_idx: b_idx + actual_len] += \
                        np.stack([tail * ramp_out[-actual_len:]] * 2, axis=-1)
                else:
                    tail = (v_seg[-actual_len:, 0] if v_seg.ndim == 2 else v_seg[-actual_len:])
                    out[b_idx: b_idx + actual_len] += tail * ramp_out[-actual_len:]

    # Soft clip akhir agar tidak terpotong keras
    return np.tanh(out * 0.95).astype(np.float32)


def get_scene_boundaries(scene_doc: dict, sr: int = SAMPLE_RATE) -> List[float]:
    """Ekstrak daftar timestamp awal adegan dari scene.json (detik)."""
    scenes = scene_doc.get("scenes", [])
    bounds = []
    for i, sc in enumerate(scenes):
        if i == 0:
            continue  # awal scene 0 bukan "batas"
        t = float(sc.get("start", 0.0))
        bounds.append(t)
    return sorted(bounds)
