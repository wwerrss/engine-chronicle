# -*- coding: utf-8 -*-
"""
media/youtube_intel.py — Mesin Riset & Pencari Timestamp YouTube
=================================================================
Mencari video via yt-dlp, menarik transkrip (youtube-transcript-api + fallback
subtitle otomatis yt-dlp), menemukan detik persis kemunculan kata kunci,
serta mengekspor research_dossier.md untuk penulisan naskah / NotebookLM.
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

logger = logging.getLogger(__name__)


def _parse_vtt_timestamp(ts: str) -> float:
    parts = ts.strip().replace(",", ".").split(":")
    try:
        if len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
        if len(parts) == 2:
            return int(parts[0]) * 60 + float(parts[1])
        return float(parts[0])
    except Exception:
        return 0.0


def _parse_vtt_file(vtt_path: str) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    if not os.path.isfile(vtt_path):
        return entries
    with open(vtt_path, "r", encoding="utf-8", errors="ignore") as f:
        lines = f.read().splitlines()

    time_re = re.compile(r"(\d{1,2}:?\d{2}:\d{2}[.,]\d+)\s*-->\s*(\d{1,2}:?\d{2}:\d{2}[.,]\d+)")
    i = 0
    while i < len(lines):
        m = time_re.search(lines[i])
        if m:
            start = _parse_vtt_timestamp(m.group(1))
            end = _parse_vtt_timestamp(m.group(2))
            i += 1
            text_lines: List[str] = []
            while i < len(lines) and lines[i].strip():
                clean = re.sub(r"<[^>]+>", "", lines[i]).strip()
                if clean:
                    text_lines.append(clean)
                i += 1
            txt = " ".join(text_lines).strip()
            if txt and (not entries or entries[-1]["text"] != txt):
                entries.append({
                    "text": txt,
                    "start": round(start, 3),
                    "duration": round(max(0.5, end - start), 3),
                })
        i += 1
    return entries


class YouTubeIntel:
    """Mesin riset YouTube berbasis yt-dlp dan youtube_transcript_api."""

    def __init__(self, timeout: int = 30) -> None:
        self.timeout = int(timeout)

    @staticmethod
    def extract_video_id(url_or_id: str) -> str:
        s = str(url_or_id or "").strip()
        if re.fullmatch(r"[A-Za-z0-9_-]{11}", s):
            return s
        m = re.search(r"(?:v=|youtu\.be/|shorts/|embed/)([A-Za-z0-9_-]{11})", s)
        return m.group(1) if m else s

    def search_videos(self, query: str, max_results: int = 5) -> List[Dict[str, Any]]:
        """Cari video YouTube menggunakan yt-dlp --dump-json --flat-playlist."""
        query = str(query or "").strip()
        if not query:
            return []
        max_results = max(1, int(max_results))
        yt_dlp_bin = shutil.which("yt-dlp")
        cmd = [
            yt_dlp_bin or "yt-dlp",
            "--dump-json",
            "--flat-playlist",
            "--no-warnings",
            "--quiet",
            f"ytsearch{max_results}:{query}",
        ]
        results: List[Dict[str, Any]] = []
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=self.timeout,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                for line in proc.stdout.splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        item = json.loads(line)
                    except Exception:
                        continue
                    vid = str(item.get("id") or "")
                    if not vid:
                        continue
                    url = item.get("webpage_url") or item.get("url") or f"https://www.youtube.com/watch?v={vid}"
                    if not str(url).startswith("http"):
                        url = f"https://www.youtube.com/watch?v={vid}"
                    results.append({
                        "video_id": vid,
                        "title": str(item.get("title") or "Untitled"),
                        "channel": str(item.get("channel") or item.get("uploader") or "YouTube"),
                        "url": url,
                        "duration": float(item.get("duration") or 0.0),
                        "view_count": int(item.get("view_count") or 0),
                    })
                return results[:max_results]
        except Exception as exc:
            logger.warning("[YouTubeIntel.search_videos] yt-dlp CLI gagal: %s", exc)

        # Fallback ke modul Python yt_dlp jika CLI tidak tersedia
        try:
            import yt_dlp  # type: ignore

            ydl_opts = {"quiet": True, "no_warnings": True, "extract_flat": True}
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(f"ytsearch{max_results}:{query}", download=False) or {}
                for item in (info.get("entries") or [])[:max_results]:
                    if not isinstance(item, dict):
                        continue
                    vid = str(item.get("id") or "")
                    if not vid:
                        continue
                    results.append({
                        "video_id": vid,
                        "title": str(item.get("title") or "Untitled"),
                        "channel": str(item.get("channel") or item.get("uploader") or "YouTube"),
                        "url": f"https://www.youtube.com/watch?v={vid}",
                        "duration": float(item.get("duration") or 0.0),
                        "view_count": int(item.get("view_count") or 0),
                    })
        except Exception as exc:
            logger.warning("[YouTubeIntel.search_videos] fallback yt_dlp gagal: %s", exc)
        return results

    def get_transcript(
        self,
        video_id: str,
        langs: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """Ambil transkrip via youtube_transcript_api dengan fallback yt-dlp --write-auto-sub."""
        vid = self.extract_video_id(video_id)
        if not vid:
            return []
        langs = langs or ["id", "en"]

        # 1. Coba youtube_transcript_api
        try:
            from youtube_transcript_api import YouTubeTranscriptApi  # type: ignore

            raw_items: Any = None
            if hasattr(YouTubeTranscriptApi, "get_transcript"):
                raw_items = YouTubeTranscriptApi.get_transcript(vid, languages=langs)
            else:
                api = YouTubeTranscriptApi()
                fetched = api.fetch(vid, languages=langs)
                raw_items = fetched.to_raw_data() if hasattr(fetched, "to_raw_data") else list(fetched)

            normalized: List[Dict[str, Any]] = []
            for seg in raw_items or []:
                if isinstance(seg, dict):
                    txt = str(seg.get("text") or "").strip()
                    st = float(seg.get("start") or 0.0)
                    dur = float(seg.get("duration") or 2.0)
                else:
                    txt = str(getattr(seg, "text", "") or "").strip()
                    st = float(getattr(seg, "start", 0.0) or 0.0)
                    dur = float(getattr(seg, "duration", 2.0) or 2.0)
                if txt:
                    normalized.append({"text": txt, "start": round(st, 3), "duration": round(dur, 3)})
            if normalized:
                return normalized
        except Exception as exc:
            logger.warning("[YouTubeIntel.get_transcript] youtube_transcript_api gagal (%s): %s", vid, exc)

        # 2. Fallback: yt-dlp --write-auto-sub
        yt_dlp_bin = shutil.which("yt-dlp")
        if not yt_dlp_bin:
            return []
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                out_tpl = os.path.join(tmpdir, "%(id)s.%(ext)s")
                cmd = [
                    yt_dlp_bin,
                    "--write-auto-sub",
                    "--write-sub",
                    "--sub-lang",
                    ",".join(langs),
                    "--sub-format",
                    "vtt",
                    "--skip-download",
                    "--no-warnings",
                    "--quiet",
                    "-o",
                    out_tpl,
                    f"https://www.youtube.com/watch?v={vid}",
                ]
                subprocess.run(cmd, capture_output=True, text=True, timeout=self.timeout, check=False)
                for fn in sorted(os.listdir(tmpdir)):
                    if fn.endswith(".vtt"):
                        parsed = _parse_vtt_file(os.path.join(tmpdir, fn))
                        if parsed:
                            return parsed
        except Exception as exc:
            logger.warning("[YouTubeIntel.get_transcript] fallback yt-dlp sub gagal (%s): %s", vid, exc)
        return []

    def find_keyword_timestamps(
        self,
        transcript: List[Dict[str, Any]],
        keywords: List[str],
        clip_dur: float = 6.0,
    ) -> List[Tuple[float, float]]:
        """
        Temukan rentang detik (start, end) tempat kata kunci muncul di transkrip.
        Jendela potong diarahkan ke [max(0, t_match - 1.5), start + clip_dur].
        """
        if not transcript:
            return []
        clip_dur = max(1.0, float(clip_dur))
        clean_kws = [str(k).strip().lower() for k in (keywords or []) if str(k).strip()]

        if not clean_kws:
            first_t = max(0.0, float(transcript[0].get("start", 0.0)))
            return [(round(first_t, 2), round(first_t + clip_dur, 2))]

        scored: List[Tuple[int, float]] = []
        for seg in transcript:
            txt = str(seg.get("text") or "").lower()
            if not txt:
                continue
            hits = sum(1 for kw in clean_kws if kw in txt)
            if hits > 0:
                scored.append((hits, float(seg.get("start") or 0.0)))

        if not scored:
            return []

        # Urutkan berdasarkan skor tertinggi, lalu waktu paling awal
        scored.sort(key=lambda x: (-x[0], x[1]))

        windows: List[Tuple[float, float]] = []
        for _, t_match in scored:
            w_start = round(max(0.0, t_match - 1.5), 2)
            w_end = round(w_start + clip_dur, 2)
            # Hindari tumpang tindih terlalu dekat (< 3 detik)
            if any(abs(w_start - es) < min(3.0, clip_dur * 0.5) for es, _ in windows):
                continue
            windows.append((w_start, w_end))
        return windows

    def export_research_dossier(
        self,
        topic: str,
        out_md_path: str,
        max_videos: int = 5,
        langs: Optional[List[str]] = None,
    ) -> str:
        """Kompilasi hasil riset YouTube + transkrip ke file Markdown untuk naskah/NotebookLM."""
        videos = self.search_videos(topic, max_results=max_videos)
        lines: List[str] = [
            f"# Research Dossier: {topic}",
            "",
            f"Total sumber ditemukan: {len(videos)}",
            "",
        ]
        for idx, v in enumerate(videos, start=1):
            vid = v["video_id"]
            lines.append(f"## {idx}. {v['title']}")
            lines.append(f"- **Channel:** {v['channel']}")
            lines.append(f"- **URL:** {v['url']}")
            lines.append(f"- **Durasi:** {int(v.get('duration') or 0)}s")
            lines.append("")
            tr = self.get_transcript(vid, langs=langs)
            if tr:
                lines.append("### Ringkasan Transkrip")
                for seg in tr[:40]:
                    mm = int(seg["start"] // 60)
                    ss = int(seg["start"] % 60)
                    lines.append(f"- `[{mm:02d}:{ss:02d}]` {seg['text']}")
            else:
                lines.append("_Transkrip tidak tersedia._")
            lines.append("")

        parent = os.path.dirname(os.path.abspath(out_md_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(out_md_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        return out_md_path
