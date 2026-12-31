
# -*- coding: utf-8 -*-
"""
audio_engine.py - Fase 3: Universal Documentary Audio Engine
============================================================
Fitur:
  1. SFX Prosedural (numpy + wave): paper, marker, tick, whoosh, stamp.
  2. Ekstraksi event SFX otomatis dari scene.json + ELEMENT_REGISTRY.
  3. Spatial Panning otomatis (kiri/tengah/kanan) berdasarkan pos [x, y] via filter `pan` FFmpeg.
  4. BGM looping + dynamic ducking via `sidechaincompress` (mendukung lookahead).
  5. Integrasi FFmpeg akhir (adelay + pan + amix + alimiter).
"""
from __future__ import annotations
import logging
import hashlib

import math
import os
import subprocess
import tempfile
import wave
from dataclasses import dataclass
from typing import Any

import imageio_ffmpeg
import numpy as np
logger = logging.getLogger(__name__)


SR = 44100  # Sample rate standar (Hz)


# ============================================================================
# 1. SINTESIS SFX PROSEDURAL (NumPy + wave, tanpa SciPy)
# ============================================================================
def _fft_bandpass(x: np.ndarray, low_hz: float, high_hz: float, sr: int = SR) -> np.ndarray:
    """Filter bandpass bersih berbasis FFT (pure NumPy)."""
    n = len(x)
    freqs = np.fft.rfftfreq(n, d=1.0 / sr)
    spec = np.fft.rfft(x)
    # Transisi lembut (cosine roll-off) agar tidak ada ringing tajam
    mask = np.ones_like(freqs)
    if low_hz > 0:
        mask *= np.clip((freqs - low_hz * 0.7) / max(1.0, low_hz * 0.6), 0.0, 1.0)
    if high_hz < sr * 0.5:
        mask *= np.clip((high_hz * 1.3 - freqs) / max(1.0, high_hz * 0.6), 0.0, 1.0)
    return np.fft.irfft(spec * mask, n=n)


def _normalize_peak(x: np.ndarray, peak: float = 0.85) -> np.ndarray:
    mx = float(np.max(np.abs(x))) if len(x) else 0.0
    if mx > 1e-6:
        x = x * (peak / mx)
    return x


def _write_wav_mono(path: str, samples: np.ndarray, sr: int = SR) -> str:
    pcm = np.clip(samples, -1.0, 1.0)
    pcm16 = (pcm * 32767.0).astype(np.int16)
    with wave.open(path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm16.tobytes())
    return path


def synth_sfx(kind: str, out_path: str, sr: int = SR) -> str:
    """Sintesis foley dokumenter bersih ke file .wav."""
    kind = str(kind).strip().lower()
    rng = np.random.RandomState(int.from_bytes(hashlib.sha256(kind.encode("utf-8")).digest()[:4], "big"))

    if kind in ("paper", "card", "doc"):
        # Gesekan kertas taktil (slide & settle)
        dur = 0.28
        n = int(sr * dur)
        t = np.linspace(0.0, dur, n, endpoint=False)
        noise = rng.normal(0.0, 1.0, n)
        body = _fft_bandpass(noise, 900.0, 4800.0, sr)
        crisp = _fft_bandpass(noise, 4500.0, 9500.0, sr) * 0.35
        env = np.sin(np.pi * np.clip(t / dur, 0.0, 1.0)) ** 1.35
        # Sedikit aksen gesekan ganda
        mod = 0.78 + 0.22 * np.sin(2.0 * np.pi * 11.0 * t)
        sig = (body + crisp) * env * mod
        return _write_wav_mono(out_path, _normalize_peak(sig, 0.72), sr)

    if kind in ("marker", "highlight", "redact", "pen"):
        # Goresan spidol / stabilo di atas kertas
        dur = 0.32
        n = int(sr * dur)
        t = np.linspace(0.0, dur, n, endpoint=False)
        noise = rng.normal(0.0, 1.0, n)
        scratch = _fft_bandpass(noise, 1600.0, 5200.0, sr)
        squeak = np.sin(2.0 * np.pi * (2400.0 + 350.0 * np.sin(2.0 * np.pi * 18.0 * t)) * t) * 0.06
        env = np.clip(t / 0.03, 0.0, 1.0) * np.clip((dur - t) / 0.06, 0.0, 1.0)
        sig = (scratch + squeak) * env
        return _write_wav_mono(out_path, _normalize_peak(sig, 0.65), sr)

    if kind in ("tick", "click", "counter", "pop"):
        # Detak penghitung / tonggak timeline / data point
        dur = 0.075
        n = int(sr * dur)
        t = np.linspace(0.0, dur, n, endpoint=False)
        click = _fft_bandpass(rng.normal(0.0, 1.0, n), 1800.0, 7500.0, sr) * np.exp(-t * 140.0)
        ping = np.sin(2.0 * np.pi * 1320.0 * t) * np.exp(-t * 65.0) * 0.45
        sig = click + ping
        return _write_wav_mono(out_path, _normalize_peak(sig, 0.75), sr)

    if kind in ("stamp", "thud"):
        # Stempel merah / hentakan lembut
        dur = 0.18
        n = int(sr * dur)
        t = np.linspace(0.0, dur, n, endpoint=False)
        f_sweep = 150.0 * np.exp(-t * 22.0) + 48.0
        thud = np.sin(2.0 * np.pi * np.cumsum(f_sweep) / sr) * np.exp(-t * 28.0)
        slap = _fft_bandpass(rng.normal(0.0, 1.0, n), 600.0, 3200.0, sr) * np.exp(-t * 75.0) * 0.35
        sig = thud + slap
        return _write_wav_mono(out_path, _normalize_peak(sig, 0.82), sr)

    # Default: "whoosh" (transisi / lowerThird / chapterCard / panel meluncur)
    dur = 0.42
    n = int(sr * dur)
    t = np.linspace(0.0, dur, n, endpoint=False)
    noise = rng.normal(0.0, 1.0, n)
    low = _fft_bandpass(noise, 140.0, 900.0, sr)
    mid = _fft_bandpass(noise, 700.0, 2600.0, sr)
    # Envelope asimetris: naik cepat, melandai halus
    u = t / dur
    env = (u ** 0.7) * ((1.0 - u) ** 1.6)
    # Sapuan bobot frekuensi dari rendah -> tengah -> rendah
    sweep = np.sin(np.pi * u)
    sig = (low * (1.0 - 0.45 * sweep) + mid * (0.65 * sweep)) * env
    return _write_wav_mono(out_path, _normalize_peak(sig, 0.75), sr)


# ============================================================================
# 2. EKSTRAKSI EVENT SFX & SPATIAL PANNING
# ============================================================================
@dataclass
class SfxEvent:
    t: float          # timestamp detik (global video)
    kind: str         # nama foley / path file .wav
    x: float = 0.5    # posisi horizontal 0.0 (kiri) .. 1.0 (kanan)
    volume: float = 1.0


def _extract_x(it: dict) -> float:
    """Baca posisi X (0.0..1.0) dari properti pos atau side elemen."""
    pos = it.get("pos")
    if isinstance(pos, (list, tuple)) and len(pos) >= 1:
        try:
            return max(0.0, min(1.0, float(pos[0])))
        except (TypeError, ValueError) as _exc:
            logger.warning("[_extract_x] gagal menjalankan max(): %s", _exc)
            pass
    if isinstance(pos, str):
        p = pos.strip().lower()
        if p in ("left", "tl", "bl"):
            return 0.25
        if p in ("right", "tr", "br"):
            return 0.75
    side = str(it.get("side", "")).strip().lower()
    if side == "left":
        return 0.22
    if side == "right":
        return 0.78
    return 0.5


def collect_sfx_events(data: dict, element_registry: dict[str, Any] | None = None) -> list[SfxEvent]:
    """Pindai semua scene & elemen untuk mengumpulkan timestamp SFX + posisi spasial."""
    events: list[SfxEvent] = []
    reg = element_registry or {}

    for sc in data.get("scenes", []):
        s_start = float(sc.get("start", 0.0))
        s_end = float(sc.get("end", s_start))

        # Transisi keluar scene -> whoosh lembut
        tr = sc.get("transition_out")
        if isinstance(tr, dict) and tr.get("type"):
            tr_dur = float(tr.get("dur", 0.4))
            events.append(SfxEvent(t=max(0.0, s_end - tr_dur * 0.8), kind="whoosh", x=0.5, volume=0.75))

        for el_name, raw_items in sc.items():
            if el_name in ("start", "end", "bg", "cam", "transition_out", "mapHud"):
                continue
            items = raw_items if isinstance(raw_items, list) else ([raw_items] if isinstance(raw_items, dict) else [])
            spec = reg.get(el_name)
            default_sfx = getattr(spec, "sfx", None) if spec is not None else None

            for it in items:
                if not isinstance(it, dict):
                    continue
                # Per-elemen override: "sfx": false untuk mematikan, atau "sfx": "whoosh"/"custom.wav"
                el_sfx = it.get("sfx", default_sfx)
                if el_sfx is False or el_sfx == "" or el_sfx is None:
                    pass
                else:
                    t0 = float(it.get("t", s_start))
                    x = _extract_x(it)
                    vol = float(it.get("sfxVolume", 1.0))
                    events.append(SfxEvent(t=max(0.0, t0), kind=str(el_sfx), x=x, volume=vol))

                # Pemicu otomatis tambahan khusus docCard (stabilo & redaction)
                if el_name == "docCard" and it.get("sfx") is not False:
                    x = _extract_x(it)
                    t0 = float(it.get("t", s_start))
                    body = str(it.get("lines", it.get("text", ""))) + str(it.get("title", ""))
                    if any(ch in body for ch in ("*", "==", "~")):
                        hl_t = float(it.get("hlAt", t0 + 0.9))
                        events.append(SfxEvent(t=max(0.0, hl_t), kind="marker", x=x, volume=0.85))
                    reds = it.get("redaction")
                    if isinstance(reds, dict):
                        reds = [reds]
                    if isinstance(reds, list):
                        for r in reds:
                            if isinstance(r, dict):
                                rt = float(r.get("t", t0 + 1.5))
                                events.append(SfxEvent(t=max(0.0, rt), kind="marker", x=x, volume=0.9))
                    if it.get("stamp"):
                        events.append(SfxEvent(t=max(0.0, t0 + 0.55), kind="stamp", x=x, volume=0.85))

    events.sort(key=lambda e: e.t)
    return events


def spatial_pan_filter(x: float, enabled: bool = True) -> str:
    """Bangun filter `pan` FFmpeg (constant-power panning) dari koordinat x (0..1).
    x < 0.45 -> kiri, x > 0.55 -> kanan, 0.45..0.55 -> tengah."""
    if not enabled or (0.45 <= x <= 0.55):
        return "pan=stereo|c0=0.707*c0|c1=0.707*c0"
    # Batasi agar tidak 100% mati di satu telinga (lebih natural untuk dokumenter)
    p = max(0.12, min(0.88, float(x)))
    angle = p * (math.pi * 0.5)
    g_left = math.cos(angle)
    g_right = math.sin(angle)
    return f"pan=stereo|c0={g_left:.4f}*c0|c1={g_right:.4f}*c0"


# ============================================================================
# 3. RESOLUSI FILE SFX & KONVERSI PARAMETER DUCKING
# ============================================================================
def _resolve_sfx_file(kind: str, base_dir: str, sfx_cfg: dict, tmp_dir: str, cache: dict[str, str]) -> str | None:
    if kind in cache:
        return cache[kind]

    # 1. Cek apakah kind adalah path file .wav/.mp3 eksternal langsung atau nama preset di assets/sfx/
    kind_key = str(kind or "").strip()
    _sfx_preset_map = {
        "whoosh": "whoosh.wav",
        "paper": "paper_flip.wav",
        "shutter": "camera_shutter.wav",
        "camera": "camera_shutter.wav",
        "marker": "marker_highlight.wav",
        "highlight": "marker_highlight.wav",
        "stamp": "stamp_thud.wav",
        "thud": "stamp_thud.wav",
        "typewriter": "typewriter.wav",
        "tick": "typewriter.wav",
        "boom": "low_boom.wav",
        "pop": "data_pop.wav",
        "glitch": "radio_static.wav",
    }
    engine_sfx_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "sfx")
    cand_paths = [
        kind_key,
        os.path.join(base_dir, kind_key),
    ]
    mapped_wav = _sfx_preset_map.get(kind_key.lower())
    if mapped_wav:
        cand_paths.append(os.path.join(engine_sfx_dir, mapped_wav))
    sfx_dir = sfx_cfg.get("dir", "sfx")
    if sfx_dir:
        cand_paths.append(os.path.join(base_dir, sfx_dir, kind_key))
        if not kind_key.lower().endswith((".wav", ".mp3", ".ogg", ".flac")):
            cand_paths.append(os.path.join(base_dir, sfx_dir, f"{kind_key}.wav"))
    cand_paths.append(os.path.join(engine_sfx_dir, f"{kind_key}.wav"))

    for p in cand_paths:
        if os.path.isfile(p):
            cache[kind] = os.path.abspath(p)
            return cache[kind]

    # 2. Jika tidak ada file eksternal dan procedural_fallback aktif -> sintesis otomatis
    if sfx_cfg.get("procedural_fallback", True):
        safe_name = "".join(c if c.isalnum() else "_" for c in kind.lower()) or "whoosh"
        wav_path = os.path.join(tmp_dir, f"proc_{safe_name}.wav")
        synth_sfx(kind, wav_path)
        cache[kind] = wav_path
        return wav_path

    return None


def _db_to_linear(db: float) -> float:
    """Konversi dB ke linear untuk parameter threshold `sidechaincompress` FFmpeg."""
    lin = 10.0 ** (float(db) / 20.0)
    # Rentang valid FFmpeg sidechaincompress threshold: 0.000976563 .. 1.0
    return max(0.000976563, min(1.0, lin))


def _parse_ducking(bgm_cfg: dict) -> dict:
    """Normalisasi parameter ducking (mendukung bool lama maupun objek parameter v2)."""
    raw = bgm_cfg.get("ducking", True)
    if isinstance(raw, bool):
        return {
            "enabled": raw,
            "attack": 20.0,
            "release": 250.0,
            "ratio": 4.0,
            "threshold": -15.0,
            "lookahead": 25.0,
        }
    if isinstance(raw, dict):
        return {
            "enabled": bool(raw.get("enabled", True)),
            "attack": float(raw.get("attack", 20.0)),
            "release": float(raw.get("release", 250.0)),
            "ratio": float(raw.get("ratio", 4.0)),
            "threshold": float(raw.get("threshold", -15.0)),
            "lookahead": float(raw.get("lookahead", 25.0)),
        }
    return {"enabled": False}


# ============================================================================
# 4. INTEGRASI FFMPEG AKHIR (VO + BGM DUCKING + SPATIAL SFX)
# ============================================================================
def mux_audio_v2(
    video_in: str,
    video_out: str,
    data: dict,
    duration: float,
    base_dir: str = ".",
    element_registry: dict[str, Any] | None = None,
    verbose: bool = True,
    start_sec: float = 0.0,
) -> bool:
    """Gabungkan video hasil render dengan VO, BGM (loop + sidechain ducking), dan SFX spasial.
    Return True jika berhasil."""
    meta = data.get("meta", {})
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()

    # Resolusi VO
    vo_rel = meta.get("audio")
    vo_path = None
    if vo_rel:
        cand = vo_rel if os.path.isabs(vo_rel) else os.path.join(base_dir, vo_rel)
        if os.path.isfile(cand):
            vo_path = os.path.abspath(cand)

    # Resolusi BGM
    bgm_cfg = meta.get("bgm") or {}
    if isinstance(bgm_cfg, str):
        bgm_cfg = {"file": bgm_cfg}
    bgm_path = None
    if bgm_cfg.get("file"):
        cand = bgm_cfg["file"] if os.path.isabs(bgm_cfg["file"]) else os.path.join(base_dir, bgm_cfg["file"])
        if os.path.isfile(cand):
            bgm_path = os.path.abspath(cand)

    # Resolusi SFX
    sfx_cfg = meta.get("sfx") or {}
    if isinstance(sfx_cfg, bool):
        sfx_cfg = {"enabled": sfx_cfg}
    sfx_enabled = bool(sfx_cfg.get("enabled", False))
    sfx_vol = float(sfx_cfg.get("volume", 0.35))
    spatial = bool(sfx_cfg.get("spatial_panning", True))

    # Jika tidak ada audio sama sekali -> salin video saja
    if not vo_path and not bgm_path and not sfx_enabled:
        if os.path.abspath(video_in) != os.path.abspath(video_out):
            os.replace(video_in, video_out)
        return True

    with tempfile.TemporaryDirectory(prefix="render_v2_sfx_") as tmp_dir:
        sfx_events: list[tuple[SfxEvent, str]] = []
        if sfx_enabled:
            raw_events = collect_sfx_events(data, element_registry)
            cache: dict[str, str] = {}
            end_sec = start_sec + duration
            for ev in raw_events:
                if start_sec <= ev.t <= end_sec:
                    fpath = _resolve_sfx_file(ev.kind, base_dir, sfx_cfg, tmp_dir, cache)
                    if fpath:
                        sfx_events.append((ev, fpath))

        # Bangun perintah FFmpeg
        cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "warning", "-i", video_in]
        idx_next = 1
        vo_idx = None
        bgm_idx = None

        if vo_path:
            if start_sec > 0.0:
                cmd += ["-ss", f"{start_sec:.4f}", "-i", vo_path]
            else:
                cmd += ["-i", vo_path]
            vo_idx = idx_next
            idx_next += 1

        if bgm_path:
            cmd += ["-stream_loop", "-1", "-i", bgm_path]
            bgm_idx = idx_next
            idx_next += 1

        # Input file SFX unik agar jumlah input FFmpeg hemat
        unique_sfx_files: dict[str, int] = {}
        for _ev, fpath in sfx_events:
            if fpath not in unique_sfx_files:
                cmd += ["-i", fpath]
                unique_sfx_files[fpath] = idx_next
                idx_next += 1

        # Bangun filter_complex
        fc: list[str] = []
        master_buses: list[str] = []

        # --- VO & BGM ---
        if vo_idx is not None:
            duck = _parse_ducking(bgm_cfg) if bgm_idx is not None else {"enabled": False}
            if bgm_idx is not None and duck.get("enabled", False):
                la_ms = max(0, int(round(duck.get("lookahead", 25.0))))
                # Split VO: [vo_sc] untuk pemicu sidechain (tanpa delay), [vo_play] ditunda tipis untuk lookahead
                fc.append(f"[{vo_idx}:a]aformat=sample_rates={SR}:channel_layouts=stereo,asplit=2[vo_sc][vo_raw]")
                if la_ms > 0:
                    fc.append(f"[vo_raw]adelay={la_ms}:all=1[vo_out]")
                else:
                    fc.append("[vo_raw]anull[vo_out]")
                master_buses.append("[vo_out]")

                # BGM + sidechaincompress
                bgm_vol = float(bgm_cfg.get("volume", 0.18))
                thr_lin = _db_to_linear(duck["threshold"])
                atk = max(0.01, float(duck["attack"]))
                rel = max(1.0, float(duck["release"]))
                rat = max(1.0, min(20.0, float(duck["ratio"])))
                fc.append(
                    f"[{bgm_idx}:a]aformat=sample_rates={SR}:channel_layouts=stereo,"
                    f"atrim={start_sec:.3f}:{start_sec + duration:.3f},asetpts=PTS-STARTPTS,volume={bgm_vol:.4f}[bgm_pre]"
                )
                fc.append(
                    f"[bgm_pre][vo_sc]sidechaincompress="
                    f"threshold={thr_lin:.6f}:ratio={rat:.2f}:attack={atk:.2f}:release={rel:.2f}:knee=2.8284[bgm_out]"
                )
                master_buses.append("[bgm_out]")
            else:
                fc.append(f"[{vo_idx}:a]aformat=sample_rates={SR}:channel_layouts=stereo[vo_out]")
                master_buses.append("[vo_out]")
                if bgm_idx is not None:
                    bgm_vol = float(bgm_cfg.get("volume", 0.18))
                    fc.append(
                        f"[{bgm_idx}:a]aformat=sample_rates={SR}:channel_layouts=stereo,"
                        f"atrim={start_sec:.3f}:{start_sec + duration:.3f},asetpts=PTS-STARTPTS,volume={bgm_vol:.4f}[bgm_out]"
                    )
                    master_buses.append("[bgm_out]")
        elif bgm_idx is not None:
            bgm_vol = float(bgm_cfg.get("volume", 0.18))
            fc.append(
                f"[{bgm_idx}:a]aformat=sample_rates={SR}:channel_layouts=stereo,"
                f"atrim={start_sec:.3f}:{start_sec + duration:.3f},asetpts=PTS-STARTPTS,volume={bgm_vol:.4f}[bgm_out]"
            )
            master_buses.append("[bgm_out]")

        # --- SFX BUS (adelay + spatial pan + amix) ---
        if sfx_events:
            sfx_labels: list[str] = []
            for i, (ev, fpath) in enumerate(sfx_events):
                in_i = unique_sfx_files[fpath]
                delay_ms = max(0, int(round(max(0.0, ev.t - start_sec) * 1000.0)))
                pan_f = spatial_pan_filter(ev.x, enabled=spatial)
                lbl = f"[sfx_{i}]"
                fc.append(
                    f"[{in_i}:a]aformat=sample_rates={SR}:channel_layouts=mono,"
                    f"volume={ev.volume:.4f},{pan_f},adelay={delay_ms}:all=1{lbl}"
                )
                sfx_labels.append(lbl)

            if len(sfx_labels) == 1:
                fc.append(f"{sfx_labels[0]}volume={sfx_vol:.4f}[sfx_bus]")
            else:
                fc.append(
                    f"{''.join(sfx_labels)}amix=inputs={len(sfx_labels)}:"
                    f"duration=longest:dropout_transition=0:normalize=0,"
                    f"volume={sfx_vol:.4f}[sfx_bus]"
                )
            master_buses.append("[sfx_bus]")

        # --- MASTER MIX ---
        if len(master_buses) == 1:
            fc.append(f"{master_buses[0]}atrim={start_sec:.3f}:{start_sec + duration:.3f},asetpts=PTS-STARTPTS,alimiter=limit=0.95[a_final]")
        else:
            fc.append(
                f"{''.join(master_buses)}amix=inputs={len(master_buses)}:"
                f"duration=first:dropout_transition=0:normalize=0,"
                f"atrim={start_sec:.3f}:{start_sec + duration:.3f},asetpts=PTS-STARTPTS,alimiter=limit=0.95[a_final]"
            )

        cmd += [
            "-filter_complex", ";".join(fc),
            "-map", "0:v:0",
            "-map", "[a_final]",
            "-c:v", "copy",
            "-c:a", "aac", "-b:a", "192k", "-ar", str(SR),
            "-shortest",
            video_out,
        ]

        if verbose:
            print(f"[Audio v2] VO={'ya' if vo_path else 'tidak'} | BGM={'ya' if bgm_path else 'tidak'} | "
                  f"SFX={len(sfx_events)} event (spatial={'on' if spatial else 'off'})")
        res = subprocess.run(cmd)
        return res.returncode == 0


# ==============================================================================
# FASE 5: BROADCAST AUDIO ENGINE BRIDGE (MULTI-TRACK + AUTO-DUCKING + LUFS)
# ==============================================================================
def render_broadcast_audio_track(
    scene_data: dict,
    duration_sec: float,
    out_wav_path: str,
    voice_path: str = None,
    music_path: str = None,
    base_dir: str = ".",
) -> dict:
    from audio.broadcast_mixer import (
        BroadcastMixConfig,
        SAMPLE_RATE,
        load_audio_buffer,
        mix_broadcast_stems,
        save_wav_16bit,
    )
    from audio.foley_library import build_sfx_timeline_stem, synthesize_foley

    meta = scene_data.get("meta", {}) if isinstance(scene_data, dict) else {}
    b_cfg = meta.get("broadcast_audio", {}) if isinstance(meta.get("broadcast_audio"), dict) else {}

    v_file = voice_path or b_cfg.get("voice") or meta.get("audio")
    m_file = music_path or b_cfg.get("music") or meta.get("music")

    def _resolve(p):
        if not p:
            return None
        return p if os.path.isabs(p) else os.path.join(base_dir, p)

    v_buf = load_audio_buffer(_resolve(v_file), target_sr=SAMPLE_RATE, max_duration=duration_sec) if v_file else None
    m_buf = load_audio_buffer(_resolve(m_file), target_sr=SAMPLE_RATE) if m_file else None

    # P1D: Terapkan Broadcast Voice Mastering (HPF -> EQ -> Compressor -> Limiter) jika voice aktif
    if v_buf is not None and bool(b_cfg.get("voice_mastering", True)) and float(np.max(np.abs(v_buf))) > 1e-4:
        try:
            from audio.voice_mastering import process_voice_stem
            v_buf = process_voice_stem(v_buf, sr=SAMPLE_RATE)
        except Exception as _exc:
            logger.warning("[render_broadcast_audio_track] gagal menjalankan process_voice_stem(): %s", _exc)

    sfx_events = list(b_cfg.get("sfx_events", []))
    # Otomatis tambahkan foley untuk transisi map3d & stamp jika belum didefinisikan
    for idx, m_item in enumerate(scene_data.get("map3d", []) if isinstance(scene_data, dict) else []):
        if isinstance(m_item, dict):
            sfx_events.append({"t": float(m_item.get("t", 0.0)), "preset": "map_zoom_whoosh", "duration": 0.9, "gain": 0.7})

    sfx_buf = build_sfx_timeline_stem(duration_sec, sfx_events, sample_rate=SAMPLE_RATE) if sfx_events else None

    amb_preset = b_cfg.get("ambience_preset")
    amb_buf = synthesize_foley(str(amb_preset), duration_sec=max(4.0, duration_sec), sample_rate=SAMPLE_RATE) if amb_preset else None

    cfg = BroadcastMixConfig(
        target_lufs=float(b_cfg.get("target_lufs", -14.0)),
        music_gain_db=float(b_cfg.get("music_gain_db", -14.0)),
        sfx_gain_db=float(b_cfg.get("sfx_gain_db", -4.0)),
        ambience_gain_db=float(b_cfg.get("ambience_gain_db", -22.0)),
        enable_ducking=bool(b_cfg.get("enable_ducking", True)),
        duck_amount_db=float(b_cfg.get("duck_amount_db", -11.0)),
    )
    res = mix_broadcast_stems(
        duration_sec=duration_sec,
        voice=v_buf,
        music=m_buf,
        sfx=sfx_buf,
        ambience=amb_buf,
        config=cfg,
    )

    # P1E: J-Cut & L-Cut transisi audio antar adegan jika ada >= 2 scene
    if bool(b_cfg.get("jl_cuts", True)) and isinstance(scene_data, dict) and len(scene_data.get("scenes", []) or []) >= 2:
        try:
            from audio.audio_editor import apply_jl_cuts, get_scene_boundaries
            boundaries = get_scene_boundaries(scene_data, sr=SAMPLE_RATE)
            if boundaries:
                res["master"] = apply_jl_cuts(
                    res["master"],
                    res.get("voice"),
                    res.get("music"),
                    scene_boundaries=boundaries,
                    sr=SAMPLE_RATE,
                    j_cut_sec=float(b_cfg.get("j_cut_sec", 0.5)),
                    l_cut_sec=float(b_cfg.get("l_cut_sec", 0.3)),
                )
        except Exception as _exc:
            logger.warning("[render_broadcast_audio_track] gagal menjalankan apply_jl_cuts(): %s", _exc)

    save_wav_16bit(out_wav_path, res["master"], sample_rate=SAMPLE_RATE)
    res["wav_path"] = out_wav_path
    return res
