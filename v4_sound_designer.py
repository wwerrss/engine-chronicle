# -*- coding: utf-8 -*-
"""
v4_sound_designer.py - Auto-Foley Event Sync & Sidechain Auto-Ducking Broadcast
"""
from __future__ import annotations
import logging

import os
import wave
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from audio.audio_editor import apply_jl_cuts, get_scene_boundaries
logger = logging.getLogger(__name__)
try:
    from audio.voice_mastering import process_voice_stem
    _VOICE_MASTERING_OK = True
except Exception as _exc:
    logger.warning("[module_init] gagal memuat modul opsional (audio.voice_mastering): %s", _exc)
    _VOICE_MASTERING_OK = False

try:
    from audio.foley_library import BGM_ASSET_DIR, load_sfx_asset, synthesize_foley
    from audio.broadcast_mixer import (
        SAMPLE_RATE,
        compute_sidechain_ducking_gain,
        normalize_to_lufs,
    )
except Exception as _exc:
    logger.warning("[module_init] gagal memuat modul opsional (audio.foley_library, audio.broadcast_mixer): %s", _exc)
    SAMPLE_RATE = 48000
    BGM_ASSET_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "bgm")
    load_sfx_asset = None
    synthesize_foley = None
    compute_sidechain_ducking_gain = None
    normalize_to_lufs = None


def _read_wav_stereo(path: str, target_sr: int = SAMPLE_RATE) -> Tuple[np.ndarray, int]:
    """Baca file WAV ke float32 stereo (N, 2) pada target_sr."""
    if not path or not os.path.isfile(path):
        return np.zeros((0, 2), dtype=np.float32), target_sr
    with wave.open(path, "rb") as wf:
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

    if ch == 1:
        stereo = np.stack([data, data], axis=-1)
    else:
        reshaped = data.reshape(-1, ch)
        stereo = reshaped[:, :2]

    if sr != target_sr and len(stereo) > 1:
        new_len = int(round(len(stereo) * (target_sr / float(sr))))
        x_old = np.linspace(0.0, 1.0, len(stereo), endpoint=False)
        x_new = np.linspace(0.0, 1.0, new_len, endpoint=False)
        left = np.interp(x_new, x_old, stereo[:, 0]).astype(np.float32)
        right = np.interp(x_new, x_old, stereo[:, 1]).astype(np.float32)
        stereo = np.stack([left, right], axis=-1)

    return stereo.astype(np.float32), target_sr


def _fallback_foley(preset: str, dur: float, sr: int = SAMPLE_RATE) -> np.ndarray:
    n = max(1, int(round(dur * sr)))
    t = np.arange(n, dtype=np.float32) / float(sr)
    env = np.exp(-t * 9.0)
    tone = np.sin(2.0 * np.pi * 180.0 * t) * env * 0.25
    return np.stack([tone, tone], axis=-1).astype(np.float32)


def _make_foley(preset: str, dur: float, sr: int, seed: int) -> np.ndarray:
    if load_sfx_asset is not None:
        try:
            asset_buf = load_sfx_asset(preset, sample_rate=sr)
            if asset_buf is not None and len(asset_buf) > 0:
                return asset_buf[:, :2].astype(np.float32)
        except Exception as _exc:
            logger.warning("[_make_foley] gagal memproses data JSON: %s", _exc)
            pass
    if synthesize_foley is not None:
        try:
            buf = synthesize_foley(preset=preset, duration_sec=dur, sample_rate=sr, seed=seed)
            if buf.ndim == 1:
                buf = np.stack([buf, buf], axis=-1)
            return buf[:, :2].astype(np.float32)
        except Exception as _exc:
            logger.warning("[_make_foley] gagal memproses audio: %s", _exc)
            pass
    return _fallback_foley(preset, dur, sr)


def extract_foley_events(scene_doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Pindai scene.json dan petakan setiap elemen visual ke preset foley."""
    events: List[Dict[str, Any]] = []
    element_map = {
        "maskedTitle": ("stamp_thud", 0.45, 0.32),
        "chapterCard": ("stamp_thud", 0.55, 0.36),
        "netflixTitle": ("cinematic_braam", 1.35, 0.42),
        "newsClip": ("marker_scribble", 0.45, 0.28),
        "redactionReveal": ("marker_scribble", 0.50, 0.30),
        "polaroidCard": ("shutter_click", 0.22, 0.28),
        "archiveFrame": ("shutter_click", 0.22, 0.26),
        "stickyNote": ("border_draw_tick", 0.30, 0.25),
        "leaderCallout": ("data_counter_blip", 0.25, 0.22),
        "statCounter": ("data_counter_blip", 0.30, 0.22),
        "donutChart": ("data_counter_blip", 0.35, 0.24),
        "kineticQuote": ("typewriter_key", 0.16, 0.20),
        "splitScreen": ("map_zoom_whoosh", 0.55, 0.28),
        "reconOverlay": ("chokepoint_alert", 0.45, 0.22),
        "audioWaveform": ("data_counter_blip", 0.20, 0.18),
        "rainStorm": ("thunder_clap", 2.20, 0.34),
        "archiveGlitch": ("glitch_static", 0.35, 0.24),
        "sketchArrow": ("marker_scribble", 0.45, 0.26),
        "inkCircle": ("marker_scribble", 0.40, 0.25),
        "lightLeak": ("map_zoom_whoosh", 0.75, 0.24),
        "routes": ("chokepoint_alert", 0.50, 0.26),
        "map3d": ("map_zoom_whoosh", 0.85, 0.30),
        "flightRoute": ("jet_flyby", 2.40, 0.30),
        "shipRoute": ("ship_horn_wake", 2.60, 0.28),
        "cityPin": ("radar_pop", 0.22, 0.18),
    }

    for idx, sc in enumerate(scene_doc.get("scenes", [])):
        s_start = float(sc.get("start", 0.0))
        if idx > 0:
            events.append({"t": s_start, "preset": "map_zoom_whoosh", "dur": 0.65, "gain": 0.26})

        if isinstance(sc.get("cam"), dict):
            ct = float(sc["cam"].get("t", s_start))
            events.append({"t": ct, "preset": "map_zoom_whoosh", "dur": 0.70, "gain": 0.24})

        for key, (preset, dur, gain) in element_map.items():
            items = sc.get(key)
            if isinstance(items, list):
                for it in items:
                    if isinstance(it, dict):
                        et = float(it.get("t", it.get("t_start", s_start)))
                        events.append({"t": et, "preset": preset, "dur": dur, "gain": gain})
                        if key in ("netflixTitle", "chapterCard") and et >= 1.1:
                            events.append({"t": max(0.0, et - 1.1), "preset": "tension_riser", "dur": 1.1, "gain": 0.30})
                        if key == "redactionReveal":
                            rev_t = float(it.get("reveal_at", et + 1.1))
                            events.append({"t": rev_t, "preset": "marker_scribble", "dur": 0.45, "gain": 0.28})

    events.sort(key=lambda x: x["t"])
    return events


def _resolve_music_path(music_path: Optional[str]) -> str:
    if music_path:
        if os.path.isfile(music_path):
            return music_path
        # Izinkan nama tema BGM langsung (mis. "investigative_tension")
        cand_bgm = os.path.join(BGM_ASSET_DIR, f"{os.path.splitext(os.path.basename(music_path))[0]}.wav")
        if os.path.isfile(cand_bgm):
            return cand_bgm
    for fallback in (
        os.path.join(BGM_ASSET_DIR, "geopolitics_ambient.wav"),
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "docu_bed.wav"),
    ):
        if os.path.isfile(fallback):
            return fallback
    return music_path or ""


def build_master_audio(
    scene_doc: Dict[str, Any],
    vo_path: Optional[str] = "vo.wav",
    music_path: Optional[str] = "assets/docu_bed.wav",
    out_wav: str = "master_audio_v4.wav",
    duck_db: float = -10.5,
    voice_mastering: bool = True,
    j_cut_sec: float = 0.5,
    l_cut_sec: float = 0.3,
) -> str:
    """Gabungkan Narasi (VO) + Musik Latar (Auto-Ducked) + Auto-Foley ke WAV 48kHz.

    Baru (P1D/P1E):
      voice_mastering : aktifkan rantai mastering suara (HPF→EQ→Comp→Limiter)
      j_cut_sec       : J-Cut: BGM scene berikutnya masuk N detik sebelum cut
      l_cut_sec       : L-Cut: VO berlanjut N detik melewati batas scene
    """
    sr = SAMPLE_RATE
    scenes = scene_doc.get("scenes", [])
    scene_end = max([float(s.get("end", 0.0)) for s in scenes] + [5.0])

    resolved_music = _resolve_music_path(music_path) if music_path is not None else ""
    vo, _ = _read_wav_stereo(vo_path or "", sr)
    mus, _ = _read_wav_stereo(resolved_music, sr)

    total_len = max(int(round(scene_end * sr)), len(vo))
    mix_vo = np.zeros((total_len, 2), dtype=np.float32)
    if len(vo) > 0:
        mix_vo[: len(vo)] = vo

    # P1D — Voice Mastering Chain (HPF → EQ → Compressor → Limiter)
    if voice_mastering and _VOICE_MASTERING_OK and np.max(np.abs(mix_vo)) > 1e-4:
        try:
            mix_vo_m = process_voice_stem(mix_vo, sr=sr)
            mix_vo = mix_vo_m
        except Exception as _exc:
            logger.warning("[build_master_audio] gagal menjalankan process_voice_stem(): %s", _exc)
            pass

    # Loop musik latar jika lebih pendek dari total durasi
    mix_mus = np.zeros((total_len, 2), dtype=np.float32)
    if len(mus) > 0:
        pos = 0
        while pos < total_len:
            take = min(len(mus), total_len - pos)
            mix_mus[pos : pos + take] = mus[:take]
            pos += take

    # Sidechain Auto-Ducking dengan envelope attack/release halus
    if len(vo) > 0 and np.max(np.abs(mix_vo)) > 1e-4:
        if compute_sidechain_ducking_gain is not None:
            gain_curve = compute_sidechain_ducking_gain(
                mix_vo,
                sample_rate=sr,
                threshold_db=-34.0,
                duck_db=duck_db,
                attack_ms=15.0,
                release_ms=220.0,
            )
            mix_mus *= gain_curve
        else:
            vo_mono = np.max(np.abs(mix_vo), axis=1)
            win = int(0.18 * sr)
            kernel = np.ones(win, dtype=np.float32) / float(win)
            env = np.convolve(vo_mono, kernel, mode="same")
            speech_mask = np.clip((env - 0.015) / 0.035, 0.0, 1.0)
            duck_lin = 10.0 ** (duck_db / 20.0)
            gain_curve = (1.0 - speech_mask * (1.0 - duck_lin))[:, None]
            mix_mus *= gain_curve

    # Campur Auto-Foley
    mix_sfx = np.zeros((total_len, 2), dtype=np.float32)
    events = extract_foley_events(scene_doc)
    for i, ev in enumerate(events):
        s_idx = int(round(max(0.0, ev["t"]) * sr))
        if s_idx >= total_len:
            continue
        clip = _make_foley(ev["preset"], ev["dur"], sr, seed=100 + i) * float(ev["gain"])
        take = min(len(clip), total_len - s_idx)
        mix_sfx[s_idx : s_idx + take] += clip[:take]

    master = mix_vo + mix_mus * 0.75 + mix_sfx

    # P1E — J-Cut & L-Cut transisi audio antar scene
    try:
        boundaries = get_scene_boundaries(scene_doc, sr=sr)
        if boundaries:
            master = apply_jl_cuts(
                master, mix_vo, mix_mus,
                scene_boundaries=boundaries,
                sr=sr,
                j_cut_sec=j_cut_sec,
                l_cut_sec=l_cut_sec,
            )
    except Exception as _exc:
        logger.warning("[build_master_audio] gagal menjalankan get_scene_boundaries(): %s", _exc)
        pass

    if normalize_to_lufs is not None:
        master = normalize_to_lufs(master, target_lufs=-14.0, ceiling_db=-1.0, sample_rate=sr)
    else:
        master = np.tanh(master * 1.05) * 0.89
    pcm16 = np.clip(master * 32767.0, -32767, 32767).astype(np.int16)

    with wave.open(out_wav, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm16.tobytes())

    return out_wav


def build_master_audio_with_stems(
    scene_doc: Dict[str, Any],
    vo_path: Optional[str] = "vo.wav",
    music_path: Optional[str] = "assets/docu_bed.wav",
    stems_dir: str = "stems",
    duck_db: float = -10.5,
    voice_mastering: bool = True,
) -> List[str]:
    """
    Ekspor audio stems terpisah (P3A):
      VO.wav         — narasi saja (setelah voice mastering)
      BGM_ducked.wav — musik setelah sidechain ducking
      SFX.wav        — foley effects saja
      MASTER.wav     — campuran akhir -14 LUFS

    Returns list path file yang ditulis.
    """
    sr = SAMPLE_RATE
    os.makedirs(stems_dir, exist_ok=True)
    scenes = scene_doc.get("scenes", [])
    scene_end = max([float(s.get("end", 0.0)) for s in scenes] + [5.0])
    total_len = int(round(scene_end * sr))

    resolved_music = _resolve_music_path(music_path) if music_path is not None else ""
    vo_raw, _ = _read_wav_stereo(vo_path or "", sr)
    mus_raw, _ = _read_wav_stereo(resolved_music, sr)

    # VO stem
    mix_vo = np.zeros((total_len, 2), dtype=np.float32)
    if len(vo_raw) > 0:
        mix_vo[:len(vo_raw)] = vo_raw
    if voice_mastering and _VOICE_MASTERING_OK and np.max(np.abs(mix_vo)) > 1e-4:
        try:
            mix_vo = process_voice_stem(mix_vo, sr=sr)
        except Exception as _exc:
            logger.warning("[build_master_audio_with_stems] gagal menjalankan process_voice_stem(): %s", _exc)
            pass

    # BGM stem (looped)
    mix_mus = np.zeros((total_len, 2), dtype=np.float32)
    if len(mus_raw) > 0:
        pos = 0
        while pos < total_len:
            take = min(len(mus_raw), total_len - pos)
            mix_mus[pos:pos + take] = mus_raw[:take]
            pos += take
    # Apply ducking
    if np.max(np.abs(mix_vo)) > 1e-4 and compute_sidechain_ducking_gain is not None:
        gc = compute_sidechain_ducking_gain(mix_vo, sample_rate=sr, threshold_db=-34.0,
                                            duck_db=duck_db, attack_ms=15.0, release_ms=220.0)
        mix_mus = mix_mus * gc

    # SFX stem
    mix_sfx = np.zeros((total_len, 2), dtype=np.float32)
    for i, ev in enumerate(extract_foley_events(scene_doc)):
        s_idx = int(round(max(0.0, ev["t"]) * sr))
        if s_idx >= total_len:
            continue
        clip = _make_foley(ev["preset"], ev["dur"], sr, seed=100 + i) * float(ev["gain"])
        take = min(len(clip), total_len - s_idx)
        mix_sfx[s_idx:s_idx + take] += clip[:take]

    master = mix_vo + mix_mus * 0.75 + mix_sfx
    if normalize_to_lufs is not None:
        master = normalize_to_lufs(master, target_lufs=-14.0, ceiling_db=-1.0, sample_rate=sr)

    written = []
    stem_map = {
        "VO.wav": mix_vo,
        "BGM_ducked.wav": mix_mus,
        "SFX.wav": mix_sfx,
        "MASTER.wav": master,
    }
    for fname, arr in stem_map.items():
        out_path = os.path.join(stems_dir, fname)
        pcm16 = np.clip(arr * 32767.0, -32767, 32767).astype(np.int16)
        with wave.open(out_path, "wb") as wf:
            wf.setnchannels(2)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(pcm16.tobytes())
        written.append(out_path)

    return written


# --- Chronicle V5 Audio Extension Hook ---
try:
    from audio.viral_doc_audio import (
        VIRAL_SFX_CATALOG as _VIRAL_SFX_CATALOG,
        get_viral_sfx_stereo as _get_viral_sfx_stereo,
        get_speech_pause_timestamps as _get_speech_pause_timestamps,
        build_orchestral_score as _build_orchestral_score,
    )
    if callable(synthesize_foley):
        _orig_synthesize_foley = synthesize_foley
        def synthesize_foley(event_name: str, *args, **kwargs):
            res = _orig_synthesize_foley(event_name, *args, **kwargs)
            if res is None or (hasattr(res, "__len__") and len(res) == 0):
                alt = _get_viral_sfx_stereo(event_name, target_sr=SAMPLE_RATE)
                if alt is not None:
                    return alt
            return res
except Exception as _v5_audio_exc:
    logger.warning("[v5_audio_hook] opsional dilewati: %s", _v5_audio_exc)
