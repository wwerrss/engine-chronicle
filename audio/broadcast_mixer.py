from __future__ import annotations
import logging

import math
import os
import subprocess
import tempfile
import wave
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
logger = logging.getLogger(__name__)


SAMPLE_RATE = 48000


def db_to_linear(db: float) -> float:
    return float(10.0 ** (float(db) / 20.0))


def linear_to_db(lin: float, floor_db: float = -120.0) -> float:
    val = abs(float(lin))
    if val <= 1e-12:
        return floor_db
    return max(floor_db, 20.0 * math.log10(val))


# ==============================================================================
# 1. WAV & FFMPEG AUDIO I/O (48 KHZ STEREO FLOAT32)
# ==============================================================================
def ensure_stereo_f32(buf: np.ndarray) -> np.ndarray:
    arr = np.asarray(buf, dtype=np.float32)
    if arr.ndim == 1:
        return np.stack([arr, arr], axis=-1)
    if arr.shape[1] == 1:
        return np.repeat(arr, 2, axis=1)
    return arr[:, :2]


def load_audio_buffer(
    path: str,
    target_sr: int = SAMPLE_RATE,
    max_duration: Optional[float] = None,
) -> np.ndarray:
    """
    Muat file audio (WAV langsung atau MP3/AAC/M4A via ffmpeg) ke array float32 (N, 2) 48 kHz.
    """
    if not path or not os.path.isfile(path):
        n = int(round((max_duration or 1.0) * target_sr))
        return np.zeros((max(1, n), 2), dtype=np.float32)

    ext = os.path.splitext(path)[1].lower()
    if ext == ".wav":
        try:
            with wave.open(path, "rb") as wf:
                sr = wf.getframerate()
                n_ch = wf.getnchannels()
                sw = wf.getsampwidth()
                raw = wf.readframes(wf.getnframes())
            if sw == 2:
                data = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
            elif sw == 4:
                data = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
            else:
                data = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
            data = data.reshape(-1, n_ch)
            stereo = ensure_stereo_f32(data)
            if sr != target_sr and len(stereo) > 1:
                new_len = max(1, int(round(len(stereo) * (target_sr / float(sr)))))
                x_old = np.linspace(0.0, 1.0, len(stereo))
                x_new = np.linspace(0.0, 1.0, new_len)
                l_ch = np.interp(x_new, x_old, stereo[:, 0])
                r_ch = np.interp(x_new, x_old, stereo[:, 1])
                stereo = np.stack([l_ch, r_ch], axis=-1).astype(np.float32)
            if max_duration is not None:
                stereo = stereo[: int(round(max_duration * target_sr))]
            return stereo
        except Exception as _exc:
            logger.warning("[load_audio_buffer] gagal mengakses berkas/direktori: %s", _exc)
            pass

    # Fallback decoding via ffmpeg
    ffmpeg_bin = "ffmpeg"
    try:
        import shutil as _shutil
        ffmpeg_bin = _shutil.which("ffmpeg") or ""
        if not ffmpeg_bin:
            import imageio_ffmpeg as _iiff
            ffmpeg_bin = _iiff.get_ffmpeg_exe()
    except Exception:
        ffmpeg_bin = "ffmpeg"
    if not ffmpeg_bin:
        ffmpeg_bin = "ffmpeg"

    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        tmp_wav = tmp.name
    try:
        cmd = [ffmpeg_bin, "-y", "-v", "error", "-i", path]
        if max_duration is not None:
            cmd += ["-t", f"{float(max_duration):.3f}"]
        cmd += ["-ar", str(target_sr), "-ac", "2", "-f", "wav", tmp_wav]
        subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        return load_audio_buffer(tmp_wav, target_sr=target_sr, max_duration=max_duration)
    finally:
        if os.path.exists(tmp_wav):
            os.remove(tmp_wav)


def save_wav_16bit(path: str, stereo_f32: np.ndarray, sample_rate: int = SAMPLE_RATE) -> str:
    """Simpan buffer stereo float32 [-1..1] menjadi file WAV PCM 16-bit standar broadcast."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    st = ensure_stereo_f32(stereo_f32)
    clipped = np.clip(st, -1.0, 1.0)
    pcm16 = (clipped * 32767.0).astype(np.int16)
    with wave.open(path, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(pcm16.tobytes())
    return path


# ==============================================================================
# 2. SIDECHAIN AUTO-DUCKING (VOICE PRIORITY -> DUCK MUSIC & AMBIENCE)
# ==============================================================================
def compute_sidechain_ducking_gain(
    voice_stereo: np.ndarray,
    sample_rate: int = SAMPLE_RATE,
    threshold_db: float = -34.0,
    duck_db: float = -11.0,
    attack_ms: float = 15.0,
    release_ms: float = 220.0,
) -> np.ndarray:
    """
    Hitung kurva gain (0..1) untuk menurunkan musik/ambience secara otomatis saat
    narator berbicara menggunakan envelope follower blok 5 ms.
    """
    v = ensure_stereo_f32(voice_stereo)
    n_samples = len(v)
    if n_samples == 0:
        return np.ones((0, 1), dtype=np.float32)

    mono = 0.5 * (np.abs(v[:, 0]) + np.abs(v[:, 1]))
    hop = max(1, int(round(sample_rate * 0.005)))  # 5 ms per blok
    n_blocks = int(math.ceil(n_samples / float(hop)))
    padded = np.pad(mono, (0, n_blocks * hop - n_samples))
    blocks = padded.reshape(n_blocks, hop)
    rms_blocks = np.sqrt(np.mean(blocks * blocks, axis=1) + 1e-12)

    thresh_lin = db_to_linear(threshold_db)
    target_duck_lin = db_to_linear(duck_db)

    att_coeff = math.exp(-5.0 / max(1.0, float(attack_ms)))
    rel_coeff = math.exp(-5.0 / max(5.0, float(release_ms)))

    gain_blocks = np.ones(n_blocks, dtype=np.float32)
    cur_g = 1.0
    for i in range(n_blocks):
        desired = target_duck_lin if rms_blocks[i] > thresh_lin else 1.0
        if desired < cur_g:
            cur_g = att_coeff * cur_g + (1.0 - att_coeff) * desired
        else:
            cur_g = rel_coeff * cur_g + (1.0 - rel_coeff) * desired
        gain_blocks[i] = cur_g

    # Interpolasi mulus kembali ke resolusi sample penuh
    x_blk = np.arange(n_blocks, dtype=np.float32) * hop
    x_smp = np.arange(n_samples, dtype=np.float32)
    gain_smp = np.interp(x_smp, x_blk, gain_blocks).astype(np.float32)
    return gain_smp[:, None]


# ==============================================================================
# 3. INTEGRATED LUFS MEASUREMENT & BROADCAST NORMALIZER (ITU-R BS.1770)
# ==============================================================================
def _biquad_filter(x: np.ndarray, b: Tuple[float, float, float], a: Tuple[float, float, float]) -> np.ndarray:
    """Terapkan filter IIR biquad orde-2 secara akurat pada sinyal stereo/mono."""
    b0, b1, b2 = b
    a0, a1, a2 = a
    b_norm = np.array([b0 / a0, b1 / a0, b2 / a0], dtype=np.float64)
    a_norm = np.array([1.0, a1 / a0, a2 / a0], dtype=np.float64)
    try:
        from scipy.signal import lfilter
        return lfilter(b_norm, a_norm, x, axis=0).astype(np.float32)
    except Exception as _exc:
        logger.warning("[_biquad_filter] gagal memuat modul opsional (scipy.signal): %s", _exc)
        pass
    # Fallback Direct Form II Transposed murni Python/NumPy
    arr = np.asarray(x, dtype=np.float64)
    out = np.empty_like(arr)
    nb0, nb1, nb2 = float(b_norm[0]), float(b_norm[1]), float(b_norm[2])
    na1, na2 = float(a_norm[1]), float(a_norm[2])
    if arr.ndim == 1:
        z1 = z2 = 0.0
        for i in range(len(arr)):
            xi = float(arr[i])
            yi = nb0 * xi + z1
            z1 = nb1 * xi - na1 * yi + z2
            z2 = nb2 * xi - na2 * yi
            out[i] = yi
    else:
        n_ch = arr.shape[1]
        for ch in range(n_ch):
            z1 = z2 = 0.0
            col_in = arr[:, ch]
            col_out = out[:, ch]
            for i in range(len(col_in)):
                xi = float(col_in[i])
                yi = nb0 * xi + z1
                z1 = nb1 * xi - na1 * yi + z2
                z2 = nb2 * xi - na2 * yi
                col_out[i] = yi
    return out.astype(np.float32)


def _apply_k_weighting_approx(stereo: np.ndarray, sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    """
    Filter K-weighting ITU-R BS.1770 menggunakan dua biquad IIR bertingkat:
    1. High-pass filter orde-2 ~60 Hz (menekan sub-bass berlebih)
    2. High-shelf filter +4 dB di atas 1.5 kHz (sensitivitas telinga manusia)
    """
    x = ensure_stereo_f32(stereo)
    if len(x) < 8:
        return x
    sr = max(8000.0, float(sample_rate))

    # Stage 1: 2nd-order Butterworth High-Pass @ 60 Hz
    w0_hp = 2.0 * math.pi * 60.0 / sr
    cos_hp = math.cos(w0_hp)
    alpha_hp = math.sin(w0_hp) / math.sqrt(2.0)
    b_hp = ((1.0 + cos_hp) * 0.5, -(1.0 + cos_hp), (1.0 + cos_hp) * 0.5)
    a_hp = (1.0 + alpha_hp, -2.0 * cos_hp, 1.0 - alpha_hp)
    hp = _biquad_filter(x, b_hp, a_hp)

    # Stage 2: 2nd-order High-Shelf +4 dB @ 1.5 kHz (Audio EQ Cookbook)
    a_lin = 10.0 ** (4.0 / 40.0)
    w0_hs = 2.0 * math.pi * 1500.0 / sr
    cos_hs = math.cos(w0_hs)
    sin_hs = math.sin(w0_hs)
    alpha_hs = sin_hs / math.sqrt(2.0)
    two_sqrt_a_alpha = 2.0 * math.sqrt(a_lin) * alpha_hs
    b_hs = (
        a_lin * ((a_lin + 1.0) + (a_lin - 1.0) * cos_hs + two_sqrt_a_alpha),
        -2.0 * a_lin * ((a_lin - 1.0) + (a_lin + 1.0) * cos_hs),
        a_lin * ((a_lin + 1.0) + (a_lin - 1.0) * cos_hs - two_sqrt_a_alpha),
    )
    a_hs = (
        (a_lin + 1.0) - (a_lin - 1.0) * cos_hs + two_sqrt_a_alpha,
        2.0 * ((a_lin - 1.0) - (a_lin + 1.0) * cos_hs),
        (a_lin + 1.0) - (a_lin - 1.0) * cos_hs - two_sqrt_a_alpha,
    )
    return _biquad_filter(hp, b_hs, a_hs)


def measure_integrated_lufs(stereo: np.ndarray, sample_rate: int = SAMPLE_RATE) -> float:
    """Ukur Integrated Loudness (LUFS) menggunakan blok gating 400 ms sesuai BS.1770."""
    kw = _apply_k_weighting_approx(stereo, sample_rate=sample_rate)
    if len(kw) == 0:
        return -70.0

    block_len = max(1, int(round(sample_rate * 0.40)))
    step = max(1, block_len // 4)
    powers: List[float] = []

    for start in range(0, max(1, len(kw) - block_len + 1), step):
        seg = kw[start : start + block_len]
        mean_sq = float(np.mean(seg[:, 0] ** 2 + seg[:, 1] ** 2))
        powers.append(mean_sq)

    if not powers:
        mean_sq = float(np.mean(kw[:, 0] ** 2 + kw[:, 1] ** 2))
        powers = [mean_sq]

    p_arr = np.array(powers, dtype=np.float64)
    lufs_blocks = -0.691 + 10.0 * np.log10(np.maximum(p_arr, 1e-12))

    # Absolute gate (-70 LUFS)
    abs_mask = lufs_blocks > -70.0
    if not np.any(abs_mask):
        return -70.0

    ungated_mean = float(np.mean(p_arr[abs_mask]))
    rel_gate_lufs = (-0.691 + 10.0 * math.log10(max(ungated_mean, 1e-12))) - 10.0

    # Relative gate (-10 LU di bawah rata-rata)
    rel_mask = abs_mask & (lufs_blocks >= rel_gate_lufs)
    final_mean = float(np.mean(p_arr[rel_mask])) if np.any(rel_mask) else ungated_mean
    return float(-0.691 + 10.0 * math.log10(max(final_mean, 1e-12)))


def apply_true_peak_limiter(stereo: np.ndarray, ceiling_db: float = -1.0) -> np.ndarray:
    """Brickwall soft-knee limiter agar puncak sinyal tidak pernah melebihi ceiling_db."""
    st = ensure_stereo_f32(stereo)
    ceiling = db_to_linear(ceiling_db)
    knee = ceiling * 0.85

    abs_val = np.abs(st)
    over = np.maximum(0.0, abs_val - knee)
    # Kompresi lembut di atas lutut (knee) menuju ceiling
    compressed = knee + (ceiling - knee) * np.tanh(over / max(1e-5, ceiling - knee))
    out = np.where(abs_val > knee, np.sign(st) * compressed, st)
    return np.clip(out, -ceiling, ceiling).astype(np.float32)


def normalize_to_lufs(
    stereo: np.ndarray,
    target_lufs: float = -14.0,
    ceiling_db: float = -1.0,
    sample_rate: int = SAMPLE_RATE,
) -> np.ndarray:
    """Normalisasi audio ke target LUFS (misal -14 LUFS YouTube, -23 LUFS Broadcast)."""
    st = ensure_stereo_f32(stereo)
    cur_lufs = measure_integrated_lufs(st, sample_rate=sample_rate)
    if cur_lufs <= -69.0:
        return apply_true_peak_limiter(st, ceiling_db=ceiling_db)

    gain_db = float(target_lufs) - cur_lufs
    # Batasi boost maksimal +24 dB agar noise floor hening tidak meledak
    gain_db = max(-24.0, min(24.0, gain_db))
    gained = st * db_to_linear(gain_db)
    return apply_true_peak_limiter(gained, ceiling_db=ceiling_db)


# ==============================================================================
# 4. MASTER BROADCAST MULTI-TRACK MIXER
# ==============================================================================
@dataclass
class BroadcastMixConfig:
    sample_rate: int = SAMPLE_RATE
    target_lufs: float = -14.0
    ceiling_db: float = -1.0
    voice_gain_db: float = 0.0
    music_gain_db: float = -14.0
    sfx_gain_db: float = -4.0
    ambience_gain_db: float = -22.0
    enable_ducking: bool = True
    duck_threshold_db: float = -34.0
    duck_amount_db: float = -11.0
    duck_attack_ms: float = 15.0
    duck_release_ms: float = 220.0


def mix_broadcast_stems(
    duration_sec: float,
    voice: Optional[np.ndarray] = None,
    music: Optional[np.ndarray] = None,
    sfx: Optional[np.ndarray] = None,
    ambience: Optional[np.ndarray] = None,
    config: Optional[BroadcastMixConfig] = None,
) -> Dict[str, Any]:
    """
    Gabungkan 4 stem audio dokumenter (Voice, Music, SFX, Ambience) dengan
    sidechain auto-ducking, bus compression, dan normalisasi LUFS broadcast.
    """
    cfg = config or BroadcastMixConfig()
    sr = int(cfg.sample_rate)
    total_samples = max(1, int(round(float(duration_sec) * sr)))

    def _fit_stem(arr: Optional[np.ndarray], loop: bool = False) -> np.ndarray:
        if arr is None or len(arr) == 0:
            return np.zeros((total_samples, 2), dtype=np.float32)
        st = ensure_stereo_f32(arr)
        if len(st) >= total_samples:
            return st[:total_samples].copy()
        if loop and len(st) > 0:
            reps = int(math.ceil(total_samples / float(len(st))))
            return np.tile(st, (reps, 1))[:total_samples].astype(np.float32)
        out = np.zeros((total_samples, 2), dtype=np.float32)
        out[: len(st)] = st
        return out

    v_stem = _fit_stem(voice, loop=False) * db_to_linear(cfg.voice_gain_db)
    m_stem = _fit_stem(music, loop=True) * db_to_linear(cfg.music_gain_db)
    s_stem = _fit_stem(sfx, loop=False) * db_to_linear(cfg.sfx_gain_db)
    a_stem = _fit_stem(ambience, loop=True) * db_to_linear(cfg.ambience_gain_db)

    # Terapkan sidechain auto-ducking pada music & ambience berdasarkan sinyal voice
    if cfg.enable_ducking and voice is not None and len(voice) > 0:
        duck_env = compute_sidechain_ducking_gain(
            v_stem,
            sample_rate=sr,
            threshold_db=cfg.duck_threshold_db,
            duck_db=cfg.duck_amount_db,
            attack_ms=cfg.duck_attack_ms,
            release_ms=cfg.duck_release_ms,
        )
        m_stem = m_stem * duck_env
        a_stem = a_stem * (0.45 + 0.55 * duck_env)
    else:
        duck_env = np.ones((total_samples, 1), dtype=np.float32)

    master_raw = v_stem + m_stem + s_stem + a_stem
    master_norm = normalize_to_lufs(
        master_raw,
        target_lufs=cfg.target_lufs,
        ceiling_db=cfg.ceiling_db,
        sample_rate=sr,
    )
    measured_lufs = measure_integrated_lufs(master_norm, sample_rate=sr)
    peak_db = linear_to_db(float(np.max(np.abs(master_norm))))

    return {
        "master": master_norm,
        "duck_envelope": duck_env,
        "integrated_lufs": measured_lufs,
        "true_peak_db": peak_db,
        "sample_rate": sr,
    }
