from __future__ import annotations
import logging

import hashlib
import math
import os
import wave
from typing import Any, Dict, Optional, Sequence

import numpy as np

from audio.broadcast_mixer import SAMPLE_RATE, ensure_stereo_f32
logger = logging.getLogger(__name__)

_ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SFX_ASSET_DIR = os.path.join(_ROOT_DIR, "assets", "sfx")
BGM_ASSET_DIR = os.path.join(_ROOT_DIR, "assets", "bgm")

SFX_ASSET_MAP: Dict[str, str] = {
    "whoosh": "whoosh.wav",
    "map_zoom_whoosh": "whoosh.wav",
    "paper": "paper_flip.wav",
    "paper_flip": "paper_flip.wav",
    "border_draw_tick": "paper_flip.wav",
    "typewriter": "typewriter.wav",
    "typewriter_key": "typewriter.wav",
    "shutter_click": "camera_shutter.wav",
    "camera_shutter": "camera_shutter.wav",
    "marker_scribble": "marker_highlight.wav",
    "marker_highlight": "marker_highlight.wav",
    "low_boom": "low_boom.wav",
    "cinematic_braam": "low_boom.wav",
    "riser_tension": "riser_tension.wav",
    "tension_riser": "riser_tension.wav",
    "data_pop": "data_pop.wav",
    "data_counter_blip": "data_pop.wav",
    "radar_pop": "data_pop.wav",
    "radio_static": "radio_static.wav",
    "glitch_static": "radio_static.wav",
    "stamp_thud": "stamp_thud.wav",
}

_SFX_CACHE: Dict[str, np.ndarray] = {}


def resolve_sfx_path(preset: str) -> Optional[str]:
    """Kembalikan path file WAV di assets/sfx/ untuk preset tertentu jika tersedia."""
    kind = str(preset or "").strip().lower()
    fname = SFX_ASSET_MAP.get(kind)
    if not fname:
        cand_direct = os.path.join(SFX_ASSET_DIR, f"{kind}.wav")
        return cand_direct if os.path.isfile(cand_direct) else None
    fpath = os.path.join(SFX_ASSET_DIR, fname)
    return fpath if os.path.isfile(fpath) else None


def load_sfx_asset(preset: str, sample_rate: int = SAMPLE_RATE) -> Optional[np.ndarray]:
    """Muat & resample (jika perlu) file SFX dari assets/sfx/ menjadi stereo float32."""
    fpath = resolve_sfx_path(preset)
    if not fpath:
        return None
    cache_key = f"{fpath}:{int(sample_rate)}"
    if cache_key in _SFX_CACHE:
        return _SFX_CACHE[cache_key]
    try:
        with wave.open(fpath, "rb") as wf:
            ch = wf.getnchannels()
            sw = wf.getsampwidth()
            sr = wf.getframerate()
            raw = wf.readframes(wf.getnframes())
        if sw == 2:
            data = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
        elif sw == 4:
            data = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
        else:
            data = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
        stereo = np.stack([data, data], axis=-1) if ch == 1 else data.reshape(-1, ch)[:, :2]
        if sr != int(sample_rate) and len(stereo) > 1:
            new_len = max(1, int(round(len(stereo) * (float(sample_rate) / float(sr)))))
            x_old = np.linspace(0.0, 1.0, len(stereo), endpoint=False)
            x_new = np.linspace(0.0, 1.0, new_len, endpoint=False)
            stereo = np.stack([
                np.interp(x_new, x_old, stereo[:, 0]).astype(np.float32),
                np.interp(x_new, x_old, stereo[:, 1]).astype(np.float32),
            ], axis=-1)
        stereo = stereo.astype(np.float32)
        if len(_SFX_CACHE) < 32:
            _SFX_CACHE[cache_key] = stereo
        return stereo
    except Exception as _exc:
        logger.warning("[load_sfx_asset] gagal mengakses berkas/direktori: %s", _exc)
        return None


def _seeded_rng(name: str, seed: int = 0) -> np.random.Generator:
    digest = hashlib.sha256(f"gp_foley_{name}_{int(seed)}".encode("utf-8")).digest()
    return np.random.default_rng(int.from_bytes(digest[:4], "little"))


def _envelope_ar(n: int, sr: int, attack_s: float, release_s: float) -> np.ndarray:
    t = np.arange(n, dtype=np.float32) / float(sr)
    att = np.clip(t / max(1e-4, float(attack_s)), 0.0, 1.0)
    rel_start = max(0.0, (n / float(sr)) - float(release_s))
    rel = np.clip(1.0 - (t - rel_start) / max(1e-4, float(release_s)), 0.0, 1.0)
    return (att * rel).astype(np.float32)


def synthesize_foley(
    preset: str,
    duration_sec: float = 0.8,
    sample_rate: int = SAMPLE_RATE,
    seed: int = 0,
) -> np.ndarray:
    """
    Sintesis efek suara dokumenter 48 kHz stereo:
    - jet_flyby          : deru turbin pesawat melintas dengan efek Doppler & stereo pan
    - ship_horn_wake     : klakson kapal kargo dalam + deburan ombak haluan
    - radar_pop          : ping halus untuk kemunculan pin kota/pelabuhan
    - map_zoom_whoosh    : sapuan angin + sub-bass untuk pergerakan kamera
    - border_draw_tick   : klik taktis untuk garis batas & klip arsip
    - chokepoint_alert   : denyut radar strategis
    - stamp_thud         : hentakan judul babak & dokumen
    - typewriter_key     : ketukan mesin tik
    - data_counter_blip  : blip telemetri angka statistik
    - ambient_intel_room : dengung ruang kendali (loop)
    - ambient_ocean_bed  : ombak samudra lembut (loop)
    """
    kind = str(preset or "border_draw_tick").strip().lower()
    sr = int(sample_rate)
    dur = max(0.04, float(duration_sec))
    n = int(round(dur * sr))
    t = np.arange(n, dtype=np.float32) / float(sr)
    u = np.clip(t / dur, 0.0, 1.0)
    rng = _seeded_rng(kind, seed)

    if kind == "jet_flyby":
        # Efek Doppler: frekuensi turun halus saat pesawat melintas + stereo pan kiri -> kanan
        noise = rng.normal(0.0, 1.0, size=n).astype(np.float32)
        kernel = np.ones(28, dtype=np.float32) / 28.0
        air_rush = np.convolve(noise, kernel, mode="same")
        doppler_f = 195.0 - 85.0 * (u ** 1.3)
        phase = 2.0 * math.pi * np.cumsum(doppler_f) / float(sr)
        turbine = 0.45 * np.sin(phase) + 0.22 * np.sin(phase * 2.02)
        env = np.sin(math.pi * u) ** 1.35
        mono = (0.75 * air_rush + 0.35 * turbine) * env
        pan = np.linspace(-0.42, 0.42, n, dtype=np.float32)
        left = mono * (1.0 - pan) * 0.65
        right = mono * (1.0 + pan) * 0.65
        return np.stack([left, right], axis=-1).astype(np.float32)

    if kind == "ship_horn_wake":
        # Klakson kapal laut dalam (chord D2 + A2) + riak ombak lembut
        horn_dur = min(dur, 1.85)
        h_env = _envelope_ar(n, sr, 0.18, max(0.35, dur - horn_dur * 0.55))
        f1, f2 = 73.42, 110.0  # D2 + A2
        raw_horn = (
            0.55 * np.sin(2.0 * math.pi * f1 * t)
            + 0.35 * np.sin(2.0 * math.pi * f2 * t)
            + 0.18 * np.sin(2.0 * math.pi * (f1 * 3.0) * t)
        )
        horn = np.tanh(raw_horn * 1.4) * h_env * 0.42
        noise = rng.normal(0.0, 1.0, size=n).astype(np.float32)
        wake = np.convolve(noise, np.ones(40, dtype=np.float32) / 40.0, mode="same") * _envelope_ar(n, sr, 0.25, 0.5) * 0.38
        left = horn + wake
        right = np.roll(horn, int(sr * 0.008)) * 0.96 + np.roll(wake, int(sr * 0.015))
        return np.stack([left, right], axis=-1).astype(np.float32)

    if kind == "radar_pop":
        ping = np.sin(2.0 * math.pi * 1046.5 * t) * np.exp(-t * 38.0)
        sub = 0.35 * np.sin(2.0 * math.pi * 190.0 * t) * np.exp(-t * 45.0)
        mono = (ping + sub).astype(np.float32) * 0.48
        return np.stack([mono, mono], axis=-1)

    if kind == "map_zoom_whoosh":
        noise = rng.normal(0.0, 1.0, size=n).astype(np.float32)
        sweep_freq = 160.0 + 520.0 * np.sin(math.pi * u)
        phase = 2.0 * math.pi * np.cumsum(sweep_freq) / float(sr)
        sub = 0.45 * np.sin(2.0 * math.pi * (55.0 + 35.0 * u) * t)
        kernel = np.ones(9, dtype=np.float32) / 9.0
        smooth_n = np.convolve(noise, kernel, mode="same")
        sig = (0.65 * smooth_n * np.cos(phase * 0.25) + sub) * _envelope_ar(n, sr, dur * 0.35, dur * 0.45)
        left = sig
        right = np.roll(sig, int(sr * 0.004)) * 0.96
        return np.stack([left, right], axis=-1).astype(np.float32) * 0.72

    if kind == "chokepoint_alert":
        ping1 = np.sin(2.0 * math.pi * 880.0 * t) * np.exp(-t * 9.0)
        t2 = np.maximum(0.0, t - 0.18)
        ping2 = np.sin(2.0 * math.pi * 1174.66 * t2) * np.exp(-t2 * 8.0) * (t >= 0.18)
        sub = 0.45 * np.sin(2.0 * math.pi * 68.0 * t) * _envelope_ar(n, sr, 0.03, dur * 0.6)
        mono = (0.45 * ping1 + 0.50 * ping2 + sub).astype(np.float32)
        return np.stack([mono, mono * 0.95], axis=-1) * 0.68

    if kind == "stamp_thud":
        freq = 145.0 * np.exp(-t * 28.0) + 42.0
        phase = 2.0 * math.pi * np.cumsum(freq) / float(sr)
        body = np.sin(phase) * np.exp(-t * 14.0)
        snap = rng.normal(0.0, 1.0, size=n).astype(np.float32) * np.exp(-t * 65.0)
        mono = (0.80 * body + 0.35 * snap).astype(np.float32)
        return np.stack([mono, mono], axis=-1) * 0.80

    if kind == "typewriter_key":
        burst = rng.normal(0.0, 1.0, size=n).astype(np.float32) * np.exp(-t * 140.0)
        ping = np.sin(2.0 * math.pi * 2400.0 * t) * np.exp(-t * 110.0)
        mono = (0.7 * burst + 0.4 * ping).astype(np.float32)
        return np.stack([mono, mono], axis=-1) * 0.60

    if kind == "data_counter_blip":
        tone = np.sin(2.0 * math.pi * 1320.0 * t) * np.exp(-t * 55.0)
        mono = tone.astype(np.float32)
        return np.stack([mono, mono], axis=-1) * 0.48

    if kind == "ambient_intel_room":
        cycles = max(1, int(round(55.0 * dur)))
        f0 = cycles / dur
        l_sig = (
            0.40 * np.sin(2.0 * math.pi * f0 * t)
            + 0.22 * np.sin(2.0 * math.pi * (f0 * 2.0) * t + 0.4)
            + 0.10 * np.sin(2.0 * math.pi * (f0 * 3.0) * t + 1.1)
        )
        r_sig = (
            0.40 * np.sin(2.0 * math.pi * f0 * t + 0.25)
            + 0.22 * np.sin(2.0 * math.pi * (f0 * 2.0) * t + 0.9)
            + 0.10 * np.sin(2.0 * math.pi * (f0 * 3.0) * t + 1.7)
        )
        return np.stack([l_sig, r_sig], axis=-1).astype(np.float32) * 0.35

    if kind == "ambient_ocean_bed":
        noise_l = rng.normal(0.0, 1.0, size=n).astype(np.float32)
        noise_r = rng.normal(0.0, 1.0, size=n).astype(np.float32)
        kernel = np.ones(45, dtype=np.float32) / 45.0
        swell = 0.65 + 0.35 * np.sin(2.0 * math.pi * (1.0 / max(2.0, dur)) * t)
        l_sig = np.convolve(noise_l, kernel, mode="same") * swell
        r_sig = np.convolve(noise_r, kernel, mode="same") * swell
        return np.stack([l_sig, r_sig], axis=-1).astype(np.float32) * 0.50

    if kind == "tension_riser":
        # Swell eksponensial ala Netflix/Vox sebelum judul atau pengungkapan fakta
        rise_env = np.power(u, 2.3) * np.clip((1.0 - u) * 18.0, 0.0, 1.0)
        freq = 55.0 + 380.0 * np.power(u, 2.2)
        phase = 2.0 * math.pi * np.cumsum(freq) / float(sr)
        sub_sweep = 0.65 * np.sin(phase) + 0.30 * np.sin(phase * 1.5)
        air = np.convolve(rng.normal(0.0, 1.0, size=n).astype(np.float32), np.ones(12, dtype=np.float32) / 12.0, mode="same")
        mono = (0.65 * sub_sweep + 0.45 * air) * rise_env
        return np.stack([mono, np.roll(mono, int(sr * 0.006)) * 0.96], axis=-1).astype(np.float32) * 0.72

    if kind == "cinematic_braam":
        # Hentakan sub-bass + harmoni brassy untuk netflixTitle / chapterCard
        braam_env = _envelope_ar(n, sr, 0.02, max(0.3, dur * 0.75))
        f_sub = 46.25  # F#1
        raw = (
            0.70 * np.sin(2.0 * math.pi * f_sub * t)
            + 0.45 * np.sin(2.0 * math.pi * (f_sub * 2.0) * t)
            + 0.25 * np.sin(2.0 * math.pi * (f_sub * 3.0) * t)
            + 0.15 * np.sin(2.0 * math.pi * (f_sub * 4.02) * t)
        )
        braam = np.tanh(raw * 1.8) * braam_env
        return np.stack([braam, np.roll(braam, int(sr * 0.005)) * 0.97], axis=-1).astype(np.float32) * 0.80

    if kind == "shutter_click":
        # Klik rana kamera arsip untuk polaroidCard / archiveFrame
        c1 = rng.normal(0.0, 1.0, size=n).astype(np.float32) * np.exp(-t * 160.0)
        t2 = np.maximum(0.0, t - 0.045)
        c2 = rng.normal(0.0, 1.0, size=n).astype(np.float32) * np.exp(-t2 * 190.0) * (t >= 0.045)
        ping = np.sin(2.0 * math.pi * 2800.0 * t) * np.exp(-t * 140.0)
        mono = (0.7 * c1 + 0.55 * c2 + 0.25 * ping).astype(np.float32)
        return np.stack([mono, mono], axis=-1) * 0.65

    if kind == "marker_scribble":
        # Sapuan stabilo/spidol di atas kertas
        noise = rng.normal(0.0, 1.0, size=n).astype(np.float32)
        band = np.convolve(noise, np.ones(16, dtype=np.float32) / 16.0, mode="same")
        mod = 0.6 + 0.4 * np.sin(2.0 * math.pi * 9.0 * t)
        mono = band * mod * _envelope_ar(n, sr, 0.05, 0.12)
        return np.stack([mono, mono], axis=-1).astype(np.float32) * 0.45

    if kind == "thunder_clap":
        # Sambaran petir + gemuruh guntur dalam
        crack = rng.normal(0.0, 1.0, size=n).astype(np.float32) * np.exp(-t * 18.0)
        rumble_n = np.convolve(rng.normal(0.0, 1.0, size=n).astype(np.float32), np.ones(90, dtype=np.float32) / 90.0, mode="same")
        sub = 0.65 * np.sin(2.0 * math.pi * 42.0 * t) * np.exp(-t * 1.4)
        mono = (0.55 * crack + 0.85 * rumble_n * np.exp(-t * 1.2) + sub) * _envelope_ar(n, sr, 0.02, max(0.4, dur * 0.5))
        return np.stack([mono, np.roll(mono, int(sr * 0.012)) * 0.94], axis=-1).astype(np.float32) * 0.85

    if kind == "glitch_static":
        # Statis digital / VHS burst
        noise = rng.normal(0.0, 1.0, size=n).astype(np.float32)
        gate = (np.sin(2.0 * math.pi * 24.0 * t) > 0.15).astype(np.float32)
        buzz = 0.4 * np.sin(2.0 * math.pi * 120.0 * t)
        mono = (noise * gate * 0.7 + buzz) * _envelope_ar(n, sr, 0.01, 0.06)
        return np.stack([mono, np.roll(mono, int(sr * 0.003))], axis=-1).astype(np.float32) * 0.50

    click = np.sin(2.0 * math.pi * 1650.0 * t) * np.exp(-t * 95.0)
    sub_tick = 0.4 * np.sin(2.0 * math.pi * 240.0 * t) * np.exp(-t * 60.0)
    mono = (click + sub_tick).astype(np.float32)
    return np.stack([mono, mono], axis=-1) * 0.50


def build_sfx_timeline_stem(
    duration_sec: float,
    events: Sequence[Dict[str, Any]],
    sample_rate: int = SAMPLE_RATE,
) -> np.ndarray:
    sr = int(sample_rate)
    total_samples = max(1, int(round(float(duration_sec) * sr)))
    stem = np.zeros((total_samples, 2), dtype=np.float32)

    for idx, ev in enumerate(events):
        if not isinstance(ev, dict):
            continue
        t_pos = max(0.0, float(ev.get("t", 0.0)))
        start_idx = int(round(t_pos * sr))
        if start_idx >= total_samples:
            continue
        preset = str(ev.get("preset", ev.get("kind", "border_draw_tick")))
        dur = float(ev.get("duration", 0.6))
        gain = float(ev.get("gain", 1.0))

        clip_asset = load_sfx_asset(preset, sample_rate=sr)
        if clip_asset is not None:
            clip = ensure_stereo_f32(clip_asset) * gain
        else:
            clip = ensure_stereo_f32(synthesize_foley(preset, duration_sec=dur, sample_rate=sr, seed=idx)) * gain
        end_idx = min(total_samples, start_idx + len(clip))
        copy_len = end_idx - start_idx
        if copy_len > 0:
            stem[start_idx:end_idx] += clip[:copy_len]

    return stem
