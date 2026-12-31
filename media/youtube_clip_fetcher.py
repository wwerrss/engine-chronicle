# -*- coding: utf-8 -*-
"""
media/youtube_clip_fetcher.py — Surgical B-Roll & Audio Extractor
====================================================================
Mengunduh hanya segmen detik tertentu via yt-dlp (--download-sections)
dan menstandarkan encoding via ffmpeg ke H.264 yuv420p 30fps (video)
atau WAV 48kHz stereo (audio), dengan deduplikasi cache_index.json.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
from typing import Any, Dict, List, Optional, Tuple

from media.youtube_intel import YouTubeIntel

logger = logging.getLogger(__name__)


def _find_ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg  # type: ignore

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


def _cache_key(video_id: str, start: float, end: float, kind: str = "video") -> str:
    base_key = f"{video_id}:{int(start)}:{int(end)}"
    return base_key if kind == "video" else f"{base_key}:{kind}"


class YouTubeClipFetcher:
    """Pemotong klip B-roll dan audio YouTube presisi berbasis cache_index.json."""

    def __init__(
        self,
        cache_dir: str = "assets/youtube_cache",
        intel: Optional[YouTubeIntel] = None,
        timeout: int = 90,
    ) -> None:
        self.cache_dir = cache_dir
        self.intel = intel or YouTubeIntel()
        self.timeout = int(timeout)

    def _index_path(self, cache_dir: Optional[str] = None) -> str:
        cdir = cache_dir or self.cache_dir
        os.makedirs(cdir, exist_ok=True)
        return os.path.join(cdir, "cache_index.json")

    def load_cache_index(self, cache_dir: Optional[str] = None) -> Dict[str, Any]:
        idx_path = self._index_path(cache_dir)
        if os.path.isfile(idx_path):
            try:
                with open(idx_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    return data
            except Exception as exc:
                logger.warning("[YouTubeClipFetcher] gagal membaca cache_index.json: %s", exc)
        return {}

    def save_cache_index(self, index: Dict[str, Any], cache_dir: Optional[str] = None) -> None:
        idx_path = self._index_path(cache_dir)
        tmp_path = idx_path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(index, f, indent=2, ensure_ascii=False)
        os.replace(tmp_path, idx_path)

    def lookup_cached_by_query(
        self,
        query: str,
        cache_dir: Optional[str] = None,
        kind: str = "video",
    ) -> Optional[Dict[str, Any]]:
        """Cek apakah cache sudah memiliki klip yang relevan dengan query/tag."""
        q_low = str(query or "").strip().lower()
        if not q_low:
            return None
        index = self.load_cache_index(cache_dir)
        for entry in index.values():
            if not isinstance(entry, dict):
                continue
            if entry.get("kind", "video") != kind:
                continue
            p = entry.get("path", "")
            if not p or not os.path.isfile(p):
                continue
            stored_q = str(entry.get("query") or "").lower()
            stored_title = str(entry.get("source_title") or "").lower()
            if stored_q == q_low or q_low in stored_title or q_low in stored_q:
                return entry
        return None

    def _resolve_video_meta(self, query_or_url: str) -> Optional[Dict[str, Any]]:
        s = str(query_or_url or "").strip()
        if not s:
            return None
        if s.startswith("http://") or s.startswith("https://") or re.fullmatch(r"[A-Za-z0-9_-]{11}", s):
            vid = self.intel.extract_video_id(s)
            url = s if s.startswith("http") else f"https://www.youtube.com/watch?v={vid}"
            yt_dlp_bin = shutil.which("yt-dlp") or "yt-dlp"
            try:
                proc = subprocess.run(
                    [yt_dlp_bin, "--dump-json", "--no-playlist", "--no-warnings", "--quiet", url],
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    info = json.loads(proc.stdout.splitlines()[0])
                    return {
                        "video_id": str(info.get("id") or vid),
                        "title": str(info.get("title") or "YouTube Video"),
                        "channel": str(info.get("channel") or info.get("uploader") or "YouTube"),
                        "url": str(info.get("webpage_url") or url),
                        "duration": float(info.get("duration") or 0.0),
                    }
            except Exception as exc:
                logger.warning("[YouTubeClipFetcher] gagal ambil metadata URL (%s): %s", url, exc)
            return {
                "video_id": vid,
                "title": f"YouTube ({vid})",
                "channel": "YouTube",
                "url": url,
                "duration": 0.0,
            }

        results = self.intel.search_videos(s, max_results=3)
        return results[0] if results else None

    def _select_window(
        self,
        video_id: str,
        keywords: Optional[List[str]],
        duration: float,
        total_duration: float = 0.0,
    ) -> Tuple[float, float]:
        duration = max(1.0, float(duration))
        kws = [str(k).strip() for k in (keywords or []) if str(k).strip()]
        try:
            transcript = self.intel.get_transcript(video_id)
            if transcript:
                windows = self.intel.find_keyword_timestamps(transcript, kws, clip_dur=duration)
                if windows:
                    return windows[0]
        except Exception as exc:
            logger.warning("[YouTubeClipFetcher._select_window] gagal seek transkrip: %s", exc)

        fallback_start = 15.0 if (total_duration <= 0.0 or total_duration > 20.0 + duration) else 0.0
        return (round(fallback_start, 2), round(fallback_start + duration, 2))

    def _download_section(
        self,
        url: str,
        start: float,
        end: float,
        tmp_dir: str,
        audio_only: bool = False,
    ) -> Optional[str]:
        yt_dlp_bin = shutil.which("yt-dlp")
        if not yt_dlp_bin:
            logger.warning("[YouTubeClipFetcher] yt-dlp tidak ditemukan di PATH.")
            return None

        out_tpl = os.path.join(tmp_dir, "raw_section.%(ext)s")
        fmt = "bestaudio/best" if audio_only else "bestvideo[height<=1080]+bestaudio/best[height<=1080]/best"
        cmd = [
            yt_dlp_bin,
            "--download-sections",
            f"*{start:.2f}-{end:.2f}",
            "--force-keyframes-at-cuts",
            "-f",
            fmt,
            "--no-playlist",
            "--no-warnings",
            "--quiet",
            "-o",
            out_tpl,
            url,
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=self.timeout, check=False)
            if proc.returncode != 0:
                logger.warning("[YouTubeClipFetcher] yt-dlp section error: %s", proc.stderr.strip()[:240])
                return None
            for fn in sorted(os.listdir(tmp_dir)):
                p = os.path.join(tmp_dir, fn)
                if os.path.isfile(p) and os.path.getsize(p) > 256:
                    return p
        except Exception as exc:
            logger.warning("[YouTubeClipFetcher._download_section] gagal: %s", exc)
        return None

    def fetch_video_segment(
        self,
        query_or_url: str,
        keywords: Optional[List[str]] = None,
        duration: float = 6.0,
        cache_dir: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Ambil segmen video B-roll dari YouTube dan transcode ke H.264 yuv420p 30fps.
        Mengembalikan dict {"path", "source_channel", "source_title", "url", "start", "end"}.
        """
        target_cache = cache_dir or self.cache_dir
        os.makedirs(target_cache, exist_ok=True)
        kws = keywords or [w for w in str(query_or_url or "").split() if len(w) > 2]

        meta = self._resolve_video_meta(query_or_url)
        if not meta or not meta.get("video_id"):
            return {}

        vid = meta["video_id"]
        start, end = self._select_window(vid, kws, duration, float(meta.get("duration") or 0.0))
        key = _cache_key(vid, start, end, kind="video")

        index = self.load_cache_index(target_cache)
        cached = index.get(key)
        if isinstance(cached, dict) and cached.get("path") and os.path.isfile(cached["path"]):
            return dict(cached)

        out_path = os.path.join(target_cache, f"{vid}_{int(start)}_{int(end)}.mp4").replace("\\", "/")
        ffmpeg_exe = _find_ffmpeg()
        with tempfile.TemporaryDirectory() as tmpdir:
            raw_path = self._download_section(meta["url"], start, end, tmpdir, audio_only=False)
            if not raw_path:
                return {}
            ff_cmd = [
                ffmpeg_exe,
                "-y",
                "-i",
                raw_path,
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-r",
                "30",
                "-vf",
                "scale='min(1920,iw)':'min(1080,ih)':force_original_aspect_ratio=decrease,pad=ceil(iw/2)*2:ceil(ih/2)*2",
                "-preset",
                "veryfast",
                "-crf",
                "21",
                "-an",
                out_path,
            ]
            try:
                proc = subprocess.run(ff_cmd, capture_output=True, text=True, timeout=self.timeout, check=False)
                if proc.returncode != 0 or not os.path.isfile(out_path):
                    logger.warning("[YouTubeClipFetcher] ffmpeg transcode gagal: %s", proc.stderr.strip()[:240])
                    return {}
            except Exception as exc:
                logger.warning("[YouTubeClipFetcher] ffmpeg exception: %s", exc)
                return {}

        result = {
            "path": out_path,
            "video_id": vid,
            "source_channel": meta["channel"],
            "source_title": meta["title"],
            "url": meta["url"],
            "start": float(start),
            "end": float(end),
            "query": str(query_or_url),
            "kind": "video",
        }
        index[key] = result
        self.save_cache_index(index, target_cache)
        return dict(result)

    def fetch_audio_segment(
        self,
        query_or_url: str,
        keywords: Optional[List[str]] = None,
        duration: float = 8.0,
        cache_dir: Optional[str] = None,
    ) -> str:
        """
        Ekstrak segmen audio (pidato sejarah / SFX) ke format WAV 48kHz stereo
        yang kompatibel dengan audio/voice_mastering.py.
        """
        target_cache = cache_dir or self.cache_dir
        os.makedirs(target_cache, exist_ok=True)
        kws = keywords or [w for w in str(query_or_url or "").split() if len(w) > 2]

        meta = self._resolve_video_meta(query_or_url)
        if not meta or not meta.get("video_id"):
            return ""

        vid = meta["video_id"]
        start, end = self._select_window(vid, kws, duration, float(meta.get("duration") or 0.0))
        key = _cache_key(vid, start, end, kind="audio")

        index = self.load_cache_index(target_cache)
        cached = index.get(key)
        if isinstance(cached, dict) and cached.get("path") and os.path.isfile(cached["path"]):
            return str(cached["path"])

        out_wav = os.path.join(target_cache, f"{vid}_{int(start)}_{int(end)}.wav").replace("\\", "/")
        ffmpeg_exe = _find_ffmpeg()
        with tempfile.TemporaryDirectory() as tmpdir:
            raw_path = self._download_section(meta["url"], start, end, tmpdir, audio_only=True)
            if not raw_path:
                return ""
            ff_cmd = [
                ffmpeg_exe,
                "-y",
                "-i",
                raw_path,
                "-vn",
                "-acodec",
                "pcm_s16le",
                "-ar",
                "48000",
                "-ac",
                "2",
                out_wav,
            ]
            try:
                proc = subprocess.run(ff_cmd, capture_output=True, text=True, timeout=self.timeout, check=False)
                if proc.returncode != 0 or not os.path.isfile(out_wav):
                    logger.warning("[YouTubeClipFetcher] ffmpeg audio WAV gagal: %s", proc.stderr.strip()[:240])
                    return ""
            except Exception as exc:
                logger.warning("[YouTubeClipFetcher] ffmpeg audio exception: %s", exc)
                return ""

        index[key] = {
            "path": out_wav,
            "video_id": vid,
            "source_channel": meta["channel"],
            "source_title": meta["title"],
            "url": meta["url"],
            "start": float(start),
            "end": float(end),
            "query": str(query_or_url),
            "kind": "audio",
        }
        self.save_cache_index(index, target_cache)
        return out_wav
