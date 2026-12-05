from __future__ import annotations
import logging

import os
import re
import wave
from typing import Any, Dict, List, Optional, Union

import numpy as np

from graphics.typography_engine import compute_word_timings
logger = logging.getLogger(__name__)


# ==============================================================================
# 1. GAYA SUBTITLE & SAFE ZONE DOKUMENTER
# ==============================================================================
CAPTION_STYLES: Dict[str, Dict[str, Any]] = {
    "vox_box": {
        "bg_color": (16, 18, 22, 215),
        "text_color": (245, 245, 245, 255),
        "highlight_color": "#ffd60a",
        "font_size_16_9": 40,
        "font_size_9_16": 46,
        "pos_16_9": [0.5, 0.88],
        "pos_9_16": [0.5, 0.73],
    },
    "shorts_pop": {
        "bg_color": (0, 0, 0, 0),
        "text_color": (255, 255, 255, 255),
        "highlight_color": "#ffd60a",
        "font_size_16_9": 46,
        "font_size_9_16": 54,
        "pos_16_9": [0.5, 0.86],
        "pos_9_16": [0.5, 0.72],
    },
    "cinematic_clean": {
        "bg_color": (0, 0, 0, 140),
        "text_color": (235, 238, 242, 255),
        "highlight_color": "#38bdf8",
        "font_size_16_9": 36,
        "font_size_9_16": 42,
        "pos_16_9": [0.5, 0.90],
        "pos_9_16": [0.5, 0.75],
    },
    "documentary_clean": {
        "bg_color": (0, 0, 0, 140),
        "text_color": (235, 238, 242, 255),
        "highlight_color": "#38bdf8",
        "font_size_16_9": 36,
        "font_size_9_16": 42,
        "pos_16_9": [0.5, 0.90],
        "pos_9_16": [0.5, 0.75],
    },
    "editorial_paper": {
        "bg_color": (245, 241, 230, 235),
        "text_color": (20, 22, 25, 255),
        "highlight_color": "#e63946",
        "font_size_16_9": 38,
        "font_size_9_16": 44,
        "pos_16_9": [0.5, 0.88],
        "pos_9_16": [0.5, 0.73],
    },
}


# ==============================================================================
# 2. PARSER FILE SRT & PEMECAH SUBTITLE OTOMATIS
# ==============================================================================
_SRT_TIME_RE = re.compile(
    r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})"
)


def _srt_ts_to_sec(h: str, m: str, s: str, ms: str) -> float:
    ms_val = int(ms.ljust(3, "0")[:3])
    return int(h) * 3600.0 + int(m) * 60.0 + int(s) + ms_val / 1000.0


def parse_srt(source: str) -> List[Dict[str, Any]]:
    """
    Baca file .srt (dari path file maupun string mentah) menjadi list dict:
      [{"t": 0.4, "until": 3.2, "text": "..."}]
    """
    if os.path.isfile(source):
        with open(source, "r", encoding="utf-8-sig") as f:
            raw = f.read()
    else:
        raw = str(source or "")

    blocks = re.split(r"\r?\n\s*\r?\n", raw.strip())
    entries: List[Dict[str, Any]] = []

    for blk in blocks:
        lines = [ln.strip() for ln in blk.splitlines() if ln.strip()]
        if not lines:
            continue

        time_line_idx = -1
        match = None
        for idx, ln in enumerate(lines[:2]):
            m = _SRT_TIME_RE.search(ln)
            if m:
                time_line_idx = idx
                match = m
                break

        if match is None:
            continue

        t0 = _srt_ts_to_sec(*match.groups()[:4])
        t1 = _srt_ts_to_sec(*match.groups()[4:])
        text_lines = lines[time_line_idx + 1:]
        clean_text = re.sub(r"<[^>]+>", "", " ".join(text_lines)).strip()
        if clean_text and t1 > t0:
            entries.append({"t": round(t0, 3), "until": round(t1, 3), "text": clean_text})

    return entries


def split_long_subtitles(
    entries: List[Dict[str, Any]],
    max_chars: int = 44,
    max_words: int = 8,
) -> List[Dict[str, Any]]:
    """
    Pecah subtitle yang terlalu panjang menjadi beberapa segmen berurutan
    dengan pembagian durasi proporsional terhadap jumlah karakter.
    """
    result: List[Dict[str, Any]] = []

    for item in entries:
        t0 = float(item.get("t", 0.0))
        t1 = float(item.get("until", t0 + 1.0))
        text = str(item.get("text", "")).strip()
        words = text.split()

        if len(text) <= max_chars and len(words) <= max_words:
            result.append(dict(item))
            continue

        # Kelompokkan kata menjadi potongan sesuai batas max_chars & max_words
        chunks: List[str] = []
        curr: List[str] = []
        curr_len = 0

        for w in words:
            add_len = len(w) + (1 if curr else 0)
            if curr and (curr_len + add_len > max_chars or len(curr) >= max_words):
                chunks.append(" ".join(curr))
                curr = [w]
                curr_len = len(w)
            else:
                curr.append(w)
                curr_len += add_len

        if curr:
            chunks.append(" ".join(curr))

        total_chars = max(1, sum(len(c) for c in chunks))
        span = max(0.2, t1 - t0)
        cursor = t0

        for ch in chunks:
            dur = span * (len(ch) / total_chars)
            sub_item = dict(item)
            sub_item["t"] = round(cursor, 3)
            sub_item["until"] = round(cursor + dur, 3)
            sub_item["text"] = ch
            result.append(sub_item)
            cursor += dur

    return result


def detect_caption_issues(
    captions: List[Dict[str, Any]],
    max_chars: int = 48,
    max_cps: float = 22.0,
) -> List[str]:
    """Deteksi subtitle yang terlalu panjang atau kecepatan bacanya terlalu tinggi (CPS)."""
    warnings: List[str] = []
    for i, cap in enumerate(captions, start=1):
        txt = str(cap.get("text", "")).strip()
        clean = txt.replace("*", "").replace("==", "").replace("~", "")
        t0 = float(cap.get("t", 0.0))
        t1 = float(cap.get("until", t0 + 0.5))
        dur = max(0.1, t1 - t0)
        cps = len(clean) / dur

        if len(clean) > max_chars:
            warnings.append(f"Caption #{i} terlalu panjang ({len(clean)} karakter > {max_chars}): '{clean[:35]}...'")
        if cps > max_cps:
            warnings.append(f"Caption #{i} terlalu cepat ({cps:.1f} karakter/detik > {max_cps}).")
    return warnings


def build_synced_captions(
    source: Union[str, List[Dict[str, Any]]],
    is_portrait: bool = False,
    style: str = "vox_box",
    auto_split: bool = True,
) -> List[Dict[str, Any]]:
    """
    Siapkan daftar caption siap pakai untuk render.py lengkap dengan safe zone,
    gaya visual, dan jadwal word-level highlighting.
    """
    raw_list = parse_srt(source) if isinstance(source, str) else [dict(c) for c in source]
    max_c = 34 if is_portrait else 48
    max_w = 6 if is_portrait else 9

    items = split_long_subtitles(raw_list, max_chars=max_c, max_words=max_w) if auto_split else raw_list
    st_cfg = CAPTION_STYLES.get(style, CAPTION_STYLES["vox_box"])
    safe_pos = st_cfg["pos_9_16"] if is_portrait else st_cfg["pos_16_9"]
    font_sz = st_cfg["font_size_9_16"] if is_portrait else st_cfg["font_size_16_9"]

    synced: List[Dict[str, Any]] = []
    for it in items:
        t0 = float(it.get("t", 0.0))
        t1 = float(it.get("until", t0 + 1.5))
        txt = str(it.get("text", "")).strip()
        it.setdefault("pos", list(safe_pos))
        it.setdefault("size", font_sz)
        it["caption_style"] = style
        it["words"] = compute_word_timings(txt, start_t=t0, end_t=t1)
        synced.append(it)

    return synced


# ==============================================================================
# 3. NARRATION BEAT DETECTOR (ANALISIS JEDA & INTENSITAS VOICEOVER)
# ==============================================================================
def detect_narration_beats(
    wav_path: str,
    window_ms: float = 50.0,
    min_pause_sec: float = 0.35,
    emphasis_ratio: float = 2.1,
    min_beat_gap: float = 1.4,
) -> List[Dict[str, Any]]:
    """
    Analisis gelombang audio narasi (.wav) untuk menemukan titik perubahan visual alami:
      - 'pause_end'     : narator mulai berbicara kembali setelah jeda napas/kalimat
      - 'emphasis_peak' : lonjakan energi suara saat penekanan fakta/angka penting
    """
    if not os.path.isfile(wav_path):
        return []

    try:
        with wave.open(wav_path, "rb") as wf:
            n_channels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            sr = wf.getframerate()
            n_frames = wf.getnframes()
            raw_bytes = wf.readframes(n_frames)
    except Exception as _exc:
        logger.warning("[detect_narration_beats] gagal mengakses berkas/direktori: %s", _exc)
        return []

    if sampwidth == 2:
        samples = np.frombuffer(raw_bytes, dtype=np.int16).astype(np.float32) / 32768.0
    elif sampwidth == 4:
        samples = np.frombuffer(raw_bytes, dtype=np.int32).astype(np.float32) / 2147483648.0
    else:
        return []

    if n_channels > 1:
        samples = samples.reshape(-1, n_channels).mean(axis=1)

    win_samples = max(1, int(round(sr * (window_ms / 1000.0))))
    n_wins = len(samples) // win_samples
    if n_wins < 4:
        return []

    trimmed = samples[: n_wins * win_samples].reshape(n_wins, win_samples)
    rms = np.sqrt(np.mean(trimmed * trimmed, axis=1) + 1e-12)

    active_vals = rms[rms > np.percentile(rms, 15)]
    median_speech = float(np.median(active_vals)) if len(active_vals) > 0 else float(np.median(rms))
    silence_thresh = max(1e-4, median_speech * 0.22)
    win_sec = window_ms / 1000.0

    beats: List[Dict[str, Any]] = []
    last_beat_t = -min_beat_gap
    silent_run = 0.0

    for i, energy in enumerate(rms):
        t_now = i * win_sec
        if energy < silence_thresh:
            silent_run += win_sec
            continue

        # 1. Deteksi akhir jeda kalimat (speech onset setelah jeda >= min_pause_sec)
        if silent_run >= min_pause_sec and (t_now - last_beat_t) >= min_beat_gap:
            beats.append({
                "t": round(t_now, 2),
                "type": "pause_end",
                "strength": round(min(1.0, silent_run / 1.0), 2),
            })
            last_beat_t = t_now
        # 2. Deteksi lonjakan penekanan vokal (emphasis peak)
        elif energy >= (median_speech * emphasis_ratio) and (t_now - last_beat_t) >= min_beat_gap:
            beats.append({
                "t": round(t_now, 2),
                "type": "emphasis_peak",
                "strength": round(min(1.0, float(energy / (median_speech * emphasis_ratio))), 2),
            })
            last_beat_t = t_now

        silent_run = 0.0

    return beats
