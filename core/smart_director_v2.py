"""
smart_director_v2.py — Universal Narrative Brain V2
=====================================================
Mengonversi teks/SRT/script menjadi scene.json yang valid
untuk Chronicles DocuEngine. Mendukung multi-genre dengan
heuristik cerdas + opsional LLM (Gemini/OpenAI).

Arsitektur:
  1. TopicAnalyzer     → deteksi genre & style preset
  2. TranscriptParser  → parsing SRT / teks biasa
  3. SegmentClassifier → klasifikasi tiap segmen
  4. ScenePlanner      → pemetaan segmen → elemen
  5. CameraDirector    → koreografi kamera cinematic
  6. SchemaValidator   → validasi output JSON
  7. LLMEnhancer       → enhancement via Gemini API (opsional)
"""

from __future__ import annotations
import logging

import json
import os
import re
import math
import textwrap
from dataclasses import dataclass, field, asdict
from typing import Optional
from enum import Enum
logger = logging.getLogger(__name__)


# ─── KONSTANTA ────────────────────────────────────────────────────────────────

GENRE_KEYWORDS: dict[str, list[str]] = {
    "geopolitics": [
        "border", "territory", "nation", "country", "military", "diplomacy", "geopolitics",
        "government", "political", "sovereignty", "alliance", "treaty", "sanctions", "strait",
        "perbatasan", "negara", "militer", "diplomasi", "geopolitik", "pemerintah",
        "kedaulatan", "aliansi", "selat", "terusan", "wilayah", "maritim"
    ],
    "history": [
        "century", "empire", "ancient", "dynasty", "historical", "era", "civilization",
        "revolution", "founded", "colonial", "independence", "archive", "monument",
        "abad", "kekaisaran", "kuno", "dinasti", "sejarah", "peradaban", "revolusi",
        "kolonial", "kerajaan", "kemerdekaan", "proklamasi", "arsip", "zaman", "bersejarah"
    ],
    "science": [
        "research", "study", "experiment", "discovery", "theory", "scientist", "physics",
        "evolution", "quantum", "biology", "chemistry", "cell", "cancer", "dna", "protein",
        "neuron", "brain", "algorithm", "artificial intelligence", "vaccine", "virus",
        "penelitian", "eksperimen", "penemuan", "teori", "ilmuwan", "evolusi", "teknologi",
        "sains", "sel", "kanker", "metabolisme", "energi", "molekul", "atom", "genetika",
        "medis", "biologi", "fisika", "kimia", "otak", "algoritma", "komputer", "vaksin", "virus"
    ],
    "crime": [
        "murder", "suspect", "investigation", "crime", "prison", "criminal", "evidence",
        "detective", "trial", "conspiracy", "classified", "leaked", "corruption", "scandal",
        "pembunuhan", "tersangka", "investigasi", "kejahatan", "penjara", "kriminal",
        "bukti", "detektif", "persidangan", "korupsi", "skandal", "konspirasi", "rahasia", "bocor"
    ],
    "economics": [
        "economy", "market", "gdp", "trade", "inflation", "investment", "financial",
        "recession", "growth", "currency", "bank", "supply chain", "interest rate", "stock",
        "ekonomi", "pasar", "perdagangan", "inflasi", "investasi", "keuangan", "resesi",
        "pertumbuhan", "mata uang", "suku bunga", "bank sentral", "rantai pasok", "saham", "anggaran"
    ],
    "nature": [
        "ecosystem", "species", "habitat", "wildlife", "forest", "ocean", "climate",
        "biodiversity", "migration", "volcano", "earthquake", "glacier", "rainforest",
        "ekosistem", "spesies", "habitat", "satwa", "hutan", "lautan", "keanekaragaman",
        "migrasi", "gunung berapi", "gempa", "iklim", "samudra", "terumbu karang"
    ],
    "biography": [
        "born", "life", "career", "leader", "president", "founder", "childhood", "biography",
        "legacy", "inventor", "memoir", "visionary", "lahir", "kehidupan", "karier",
        "pemimpin", "presiden", "pendiri", "masa kecil", "warisan", "tokoh", "biografi",
        "beliau", "perjalanan hidup", "wafat", "penemu"
    ],
    "conflict": [
        "battle", "siege", "troops", "army", "casualties", "frontline", "offensive", "war",
        "pertempuran", "pengepungan", "pasukan", "tentara", "korban", "garis depan",
        "serangan", "perang", "invasi", "gencatan senjata"
    ],
}

STYLE_PRESETS: dict[str, dict] = {
    "johnny_harris_cinema": {
        "palette": "cinematic_warm",
        "map_style": "satellite_tilt",
        "text_style": "minimal_sans",
        "transitions": "push_in",
        "color_grade": "warm_golden",
        "default_fps": 30,
        "music_mood": "tense_orchestral",
        "accent": "#F59E0B",
    },
    "archival_investigation": {
        "palette": "noir_desaturated",
        "map_style": "paper_aged",
        "text_style": "typewriter",
        "transitions": "hard_cut",
        "color_grade": "sepia_noir",
        "default_fps": 24,
        "music_mood": "suspense_minimal",
        "accent": "#EF4444",
    },
    "historical_documentary": {
        "palette": "warm_aged",
        "map_style": "parchment_map",
        "text_style": "serif_elegant",
        "transitions": "dissolve",
        "color_grade": "warm_amber",
        "default_fps": 24,
        "music_mood": "epic_orchestral",
        "accent": "#D97706",
    },
    "science_explainer": {
        "palette": "clean_modern",
        "map_style": "data_overlay",
        "text_style": "clean_sans",
        "transitions": "zoom_in",
        "color_grade": "cool_neutral",
        "default_fps": 30,
        "music_mood": "curiosity_electronic",
        "accent": "#38BDF8",
    },
    "nature_cinematic": {
        "palette": "lush_natural",
        "map_style": "satellite_natural",
        "text_style": "organic_sans",
        "transitions": "pan_across",
        "color_grade": "vibrant_natural",
        "default_fps": 30,
        "music_mood": "ambient_nature",
        "accent": "#10B981",
    },
    "economics_news": {
        "palette": "professional_blue",
        "map_style": "clean_political",
        "text_style": "news_sans",
        "transitions": "slide",
        "color_grade": "broadcast_neutral",
        "default_fps": 30,
        "music_mood": "news_theme",
        "accent": "#22C55E",
    },
}

GENRE_TO_PRESET: dict[str, str] = {
    "geopolitics": "johnny_harris_cinema",
    "conflict":    "johnny_harris_cinema",
    "history":     "historical_documentary",
    "science":     "science_explainer",
    "crime":       "archival_investigation",
    "economics":   "economics_news",
    "nature":      "nature_cinematic",
    "biography":   "historical_documentary",
    "general":     "johnny_harris_cinema",
}

# Kata kunci untuk klasifikasi segmen (tuple: (pattern, case_sensitive))
SEGMENT_SIGNALS: dict[str, list[tuple[str, bool]]] = {
    "statistic": [
        (r"\d+[\.,]?\d*\s*(?:%|persen|percent)", False),
        (r"\d+\s*(?:million|billion|trillion|juta|miliar|triliun|ribu)", False),
        (r"(?:increased|decreased|grew|shrunk|naik|turun|meningkat|menurun|melonjak|anjlok)\b", False),
        (r"(?:approximately|sekitar|lebih dari|kurang dari|hampir)\s+\d+", False),
    ],
    "timeline": [
        (r"\bin\s+\d{4}\b", False),
        (r"\bpada\s+(?:tahun\s+)?\d{4}\b", False),
        (r"\btahun\s+\d{4}\b", False),
        (r"\b(?:january|february|march|april|may|june|july|august|september|october|november|december)\b", False),
        (r"\b(?:januari|februari|maret|april|mei|juni|juli|agustus|september|oktober|november|desember)\b", False),
        (r"\d+\s+(?:years?|months?|days?|tahun|bulan|hari)\s+(?:ago|later|lalu|kemudian)\b", False),
    ],
    "quote": [
        (r'["\u201c\u201d\u2018\u2019].*["\u201c\u201d\u2018\u2019]', False),
        (r"\b(?:said|stated|declared|announced|mengatakan|menyatakan|mengumumkan|menurut)\b", False),
    ],
    "location": [
        (r"\b(?:in|di|ke|dari)\s+[A-Z][a-z]{2,}", True),
        (r"\b(?:selat|terusan|samudra|laut|perbatasan|pulau|gunung|sungai)\s+[A-Z][a-z]{2,}", True),
    ],
    "transition": [
        (r"^(?:but|however|meanwhile|then|next|so|therefore|tetapi|namun|sementara|kemudian|lalu|jadi|oleh karena itu)\b", False),
        (r"\b(?:this is why|this means|inilah mengapa|ini berarti)\b", False),
    ],
    "conclusion": [
        (r"\b(?:ultimately|finally|in conclusion|in the end|pada akhirnya|akhirnya|kesimpulannya|intinya)\b", False),
    ],
}


# ─── DATACLASSES ──────────────────────────────────────────────────────────────

@dataclass
class Segment:
    """Satu segmen naratif dari transcript."""
    index:      int
    text:       str
    start_sec:  float = 0.0
    end_sec:    float = 5.0
    type:       str   = "narration"  # narration|statistic|location|quote|timeline|transition|conclusion
    importance: float = 0.5          # 0.0–1.0
    keywords:   list  = field(default_factory=list)


@dataclass
class CameraState:
    """State kamera antara dua scene."""
    lat:    float
    lon:    float
    zoom:   float
    tilt:   float
    bearing: float


@dataclass
class DirectorConfig:
    """Konfigurasi lengkap untuk SmartDirector."""
    genre:         str = "general"
    style_preset:  str = "johnny_harris_cinema"
    base_lat:      float = 0.0
    base_lon:      float = 20.0
    base_zoom:     float = 3.0
    fps:           int   = 30
    output_width:  int   = 1920
    output_height: int   = 1080
    llm_enabled:   bool  = False
    llm_model:     str   = "gemini-2.0-flash"


# ─── 1. TOPIC ANALYZER ────────────────────────────────────────────────────────

class TopicAnalyzer:
    """Mendeteksi genre dan merekomendasikan style preset dari teks."""

    def analyze(self, text: str) -> tuple[str, str, float]:
        """
        Returns:
            (genre, style_preset, confidence)
        """
        text_lower = text.lower()
        scores: dict[str, int] = {g: 0 for g in GENRE_KEYWORDS}

        for genre, keywords in GENRE_KEYWORDS.items():
            for kw in keywords:
                matches = re.findall(r"\b" + re.escape(kw) + r"\b", text_lower)
                scores[genre] += len(matches)

        best_genre = max(scores, key=scores.get)
        best_score = scores[best_genre]
        total      = sum(scores.values()) or 1
        confidence = min(best_score / total * len(GENRE_KEYWORDS), 1.0)

        if best_score == 0:
            best_genre = "general"
            confidence = 0.0

        preset = GENRE_TO_PRESET.get(best_genre, "johnny_harris_cinema")
        return best_genre, preset, confidence

    def extract_locations(self, text: str) -> list[str]:
        """Ekstrak nama lokasi dari teks (heuristik sederhana)."""
        # Kata yang sering salah terdeteksi sebagai proper noun
        SKIP = {"the", "a", "an", "in", "on", "at", "is", "was", "it", "this",
                 "that", "and", "but", "or", "for", "of", "to", "from", "by",
                 "di", "dan", "atau", "yang", "ini", "itu", "pada", "ke", "dari"}
        locations = []
        for match in re.finditer(r'\b([A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,})*)\b', text):
            word = match.group(1)
            if word.lower() not in SKIP and len(word) > 3:
                locations.append(word)
        # Deduplicate dengan mempertahankan urutan
        seen = set()
        return [x for x in locations if not (x in seen or seen.add(x))]


# ─── 2. TRANSCRIPT PARSER ─────────────────────────────────────────────────────

class TranscriptParser:
    """Parsing SRT atau teks biasa menjadi list Segment."""

    def parse(self, text: str) -> list[Segment]:
        """Auto-detect format dan parse."""
        text = text.strip()
        if re.search(r'^\d+\s*\n\d{2}:\d{2}:\d{2}', text, re.MULTILINE):
            return self._parse_srt(text)
        return self._parse_plain(text)

    def _parse_srt(self, text: str) -> list[Segment]:
        """Parse format SRT standar."""
        segments = []
        blocks = re.split(r'\n\n+', text.strip())
        for i, block in enumerate(blocks):
            lines = block.strip().splitlines()
            if len(lines) < 3:
                continue
            # Baris 1: indeks, Baris 2: timestamp, Baris 3+: teks
            timestamp_line = lines[1]
            match = re.match(
                r'(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s+-->\s+(\d{2}):(\d{2}):(\d{2})[,.](\d{3})',
                timestamp_line
            )
            if not match:
                continue
            h1,m1,s1,ms1, h2,m2,s2,ms2 = (int(x) for x in match.groups())
            start = h1*3600 + m1*60 + s1 + ms1/1000
            end   = h2*3600 + m2*60 + s2 + ms2/1000
            content = " ".join(lines[2:]).strip()
            segments.append(Segment(
                index=i, text=content,
                start_sec=start, end_sec=end
            ))
        return segments

    def _parse_plain(self, text: str) -> list[Segment]:
        """Parse teks biasa — split per kalimat, estimasi timing."""
        # Split per kalimat
        sentences = re.split(r'(?<=[.!?])\s+', text.strip())
        sentences = [s.strip() for s in sentences if s.strip()]
        segments  = []
        # Estimasi durasi: ~150 kata/menit = 2.5 kata/detik
        current_time = 0.0
        for i, sent in enumerate(sentences):
            word_count = len(sent.split())
            duration   = max(word_count / 2.5, 2.0)  # min 2 detik
            segments.append(Segment(
                index=i, text=sent,
                start_sec=current_time,
                end_sec=current_time + duration
            ))
            current_time += duration + 0.3  # jeda antar kalimat
        return segments


# ─── 3. SEGMENT CLASSIFIER ────────────────────────────────────────────────────

class SegmentClassifier:
    """Klasifikasi tipe tiap segmen & importance score."""

    def classify(self, segments: list[Segment]) -> list[Segment]:
        for seg in segments:
            seg.type, seg.importance = self._classify_one(seg.text)
        return segments

    def _classify_one(self, text: str) -> tuple[str, float]:
        for seg_type, patterns in SEGMENT_SIGNALS.items():
            for item in patterns:
                pattern, case_sensitive = item if isinstance(item, tuple) else (item, False)
                flags = 0 if case_sensitive else re.IGNORECASE
                if re.search(pattern, text, flags):
                    importance = self._calc_importance(text, seg_type)
                    return seg_type, importance

        return "narration", self._calc_importance(text, "narration")

    def _calc_importance(self, text: str, seg_type: str) -> float:
        """Score 0.0–1.0 berdasarkan tipe dan panjang teks."""
        base = {
            "statistic":  0.9,
            "quote":      0.85,
            "conclusion": 0.8,
            "timeline":   0.75,
            "location":   0.7,
            "transition": 0.4,
            "narration":  0.5,
        }.get(seg_type, 0.5)

        # Bonus untuk teks yang lebih panjang (lebih informatif)
        word_count = len(text.split())
        length_bonus = min((word_count - 10) / 100, 0.2) if word_count > 10 else 0.0
        return min(base + length_bonus, 1.0)


# ─── 4. CAMERA DIRECTOR ───────────────────────────────────────────────────────

class CameraDirector:
    """
    Mengatur koreografi kamera cinematic.
    Rule utama: cam_to scene N = cam_from scene N+1 (kontinuitas).
    """

    # Pola kamera berdasarkan genre
    GENRE_CAMERA_PATTERNS = {
        "geopolitics": ["establishing_global", "push_in_regional", "tracking_pan", "close_focus"],
        "history":     ["establishing_global", "push_in_regional", "slow_pan", "close_focus"],
        "science":     ["establishing_overhead", "push_in_detail", "orbit_slow", "close_focus"],
        "crime":       ["establishing_overhead", "push_in_fast", "close_focus", "pull_back"],
        "economics":   ["establishing_global", "push_in_regional", "steady_pan", "close_focus"],
        "nature":      ["establishing_global", "push_in_landscape", "tracking_low", "close_focus"],
        "biography":   ["establishing_regional", "push_in_city", "slow_orbit", "close_focus"],
        "conflict":    ["establishing_global", "push_in_fast", "sweeping_pan", "close_focus"],
        "general":     ["establishing_global", "push_in_regional", "tracking_pan", "close_focus"],
    }

    def __init__(self, base_lat: float, base_lon: float, base_zoom: float):
        self.base_lat  = base_lat
        self.base_lon  = base_lon
        self.base_zoom = base_zoom

    def build_camera_sequence(
        self,
        segments: list[Segment],
        genre: str
    ) -> list[dict]:
        """Bangun urutan kamera untuk semua segmen."""
        pattern  = self.GENRE_CAMERA_PATTERNS.get(genre, self.GENRE_CAMERA_PATTERNS["general"])
        moves    = []
        prev_cam = CameraState(
            lat=self.base_lat, lon=self.base_lon,
            zoom=self.base_zoom, tilt=0.0, bearing=0.0
        )

        for i, seg in enumerate(segments):
            # Pilih pola kamera berdasarkan posisi dalam narasi
            progress     = i / max(len(segments) - 1, 1)
            pattern_idx  = min(int(progress * len(pattern)), len(pattern) - 1)
            cam_type     = pattern[pattern_idx]

            cam_from = prev_cam
            cam_to   = self._calc_cam_to(cam_from, cam_type, seg, i)

            moves.append({
                "seg_index": i,
                "cam_type":  cam_type,
                "cam_from":  asdict(cam_from),
                "cam_to":    asdict(cam_to),
                "easing":    self._get_easing(cam_type),
                "duration":  seg.end_sec - seg.start_sec,
            })
            prev_cam = cam_to  # kontinuitas kamera

        return moves

    def _calc_cam_to(
        self,
        cam_from: CameraState,
        cam_type: str,
        seg: Segment,
        idx: int
    ) -> CameraState:
        """Hitung state kamera tujuan berdasarkan tipe gerakan."""
        lat, lon  = cam_from.lat, cam_from.lon
        zoom      = cam_from.zoom
        tilt      = cam_from.tilt
        bearing   = cam_from.bearing

        if cam_type == "establishing_global":
            return CameraState(lat=lat, lon=lon, zoom=2.0, tilt=0.0, bearing=0.0)

        elif cam_type == "establishing_overhead":
            return CameraState(lat=lat, lon=lon, zoom=2.5, tilt=5.0, bearing=0.0)

        elif cam_type == "establishing_regional":
            return CameraState(lat=lat, lon=lon, zoom=4.0, tilt=15.0, bearing=0.0)

        elif cam_type in ("push_in_regional", "push_in_fast"):
            speed = 1.5 if "fast" in cam_type else 1.2
            return CameraState(
                lat=lat + 1.0, lon=lon + 0.5,
                zoom=min(zoom * speed, 8.0),
                tilt=min(tilt + 20.0, 45.0),
                bearing=bearing + 5.0
            )

        elif cam_type == "push_in_detail":
            return CameraState(
                lat=lat, lon=lon,
                zoom=min(zoom * 1.4, 10.0),
                tilt=min(tilt + 10.0, 30.0),
                bearing=bearing
            )

        elif cam_type == "push_in_landscape":
            return CameraState(
                lat=lat, lon=lon,
                zoom=min(zoom * 1.3, 7.0),
                tilt=min(tilt + 25.0, 50.0),
                bearing=bearing + 8.0
            )

        elif cam_type == "push_in_city":
            return CameraState(
                lat=lat, lon=lon,
                zoom=min(zoom * 1.6, 12.0),
                tilt=min(tilt + 15.0, 40.0),
                bearing=bearing + 3.0
            )

        elif cam_type in ("tracking_pan", "steady_pan"):
            speed = 15.0 if cam_type == "tracking_pan" else 10.0
            return CameraState(
                lat=lat, lon=lon + speed,
                zoom=zoom,
                tilt=tilt,
                bearing=bearing + (10.0 if cam_type == "tracking_pan" else 5.0)
            )

        elif cam_type == "sweeping_pan":
            return CameraState(
                lat=lat, lon=lon + 20.0,
                zoom=zoom, tilt=tilt,
                bearing=bearing + 15.0
            )

        elif cam_type == "slow_pan":
            return CameraState(
                lat=lat, lon=lon + 8.0,
                zoom=zoom, tilt=tilt,
                bearing=bearing + 3.0
            )

        elif cam_type in ("orbit_slow", "slow_orbit"):
            angle = idx * 15.0
            return CameraState(
                lat=lat, lon=lon,
                zoom=zoom,
                tilt=tilt + 5.0,
                bearing=angle % 360
            )

        elif cam_type == "tracking_low":
            return CameraState(
                lat=lat + 2.0, lon=lon + 10.0,
                zoom=zoom,
                tilt=min(tilt + 30.0, 60.0),
                bearing=bearing + 12.0
            )

        elif cam_type == "close_focus":
            return CameraState(
                lat=lat, lon=lon,
                zoom=min(zoom * 1.1, 12.0),
                tilt=tilt, bearing=bearing
            )

        elif cam_type == "pull_back":
            return CameraState(
                lat=lat, lon=lon,
                zoom=max(zoom * 0.6, 1.5),
                tilt=max(tilt - 15.0, 0.0),
                bearing=bearing
            )

        return CameraState(lat=lat, lon=lon, zoom=zoom, tilt=tilt, bearing=bearing)

    def _get_easing(self, cam_type: str) -> str:
        EASING_MAP = {
            "push_in_regional": "easeOutCubic",
            "push_in_fast":     "easeInCubic",
            "push_in_detail":   "easeOutCubic",
            "push_in_landscape":"easeOutCubic",
            "push_in_city":     "easeOutCubic",
            "tracking_pan":     "easeInOutSine",
            "steady_pan":       "linear",
            "sweeping_pan":     "easeInOutQuad",
            "slow_pan":         "easeInOutSine",
            "orbit_slow":       "easeInOutSine",
            "slow_orbit":       "easeInOutSine",
            "tracking_low":     "easeInOutSine",
            "pull_back":        "easeInQuad",
            "establishing_global":   "easeOutCubic",
            "establishing_overhead": "easeOutCubic",
            "establishing_regional": "easeOutCubic",
            "close_focus":      "easeOutCubic",
        }
        return EASING_MAP.get(cam_type, "easeInOutSine")


# ─── 5. SCENE PLANNER ─────────────────────────────────────────────────────────

class ScenePlanner:
    """Memetakan segmen naratif -> latar studio/peta & elemen spesialis universal."""

    ELEMENT_MAP: dict[str, list[str]] = {
        "statistic":  ["metricDelta", "milestoneChart", "statCounter", "proportionalTreemap"],
        "quote":      ["quoteCard", "profileDossier", "kineticSubtitle"],
        "timeline":   ["eraScrubber", "archivalHeadline", "chapterCard"],
        "location":   ["cinemaMap", "cityPin", "mapHud"],
        "conclusion": ["maskedTitle", "metricDelta", "quoteCard"],
        "transition": ["chapterCard", "eraScrubber", "kineticSubtitle"],
        "narration":  ["systemDiagram", "profileDossier", "archivalHeadline", "processSteps", "cinemaMap"],
    }

    GENRE_ELEMENT_PRIORITY: dict[str, str] = {
        "geopolitics": "cinemaMap",
        "conflict":    "cinemaMap",
        "nature":      "cinemaMap",
        "history":     "archivalHeadline",
        "science":     "systemDiagram",
        "crime":       "redactionReveal",
        "economics":   "milestoneChart",
        "biography":   "profileDossier",
        "general":     "processSteps",
    }

    GENRE_STUDIO_BG: dict[str, str] = {
        "geopolitics": "map",
        "conflict":    "map",
        "nature":      "map",
        "history":     "studio_paper",
        "science":     "dark_grid",
        "crime":       "editorial_gradient",
        "economics":   "dark_grid",
        "biography":   "archival_bokeh",
        "general":     "editorial_gradient",
    }

    def _segment_has_geo(self, text: str) -> bool:
        try:
            from maps.geo_resolver import resolve as _geo_resolve
            res = _geo_resolve(text)
            if (
                res
                and getattr(res, "source", "default") != "default"
                and getattr(res, "kind", "") not in ("global", "world", "default", "")
                and float(getattr(res, "span_deg", 180.0)) < 140.0
            ):
                return True
        except Exception as _exc:
            logger.warning("[ScenePlanner._segment_has_geo] gagal memuat modul opsional (maps.geo_resolver): %s", _exc)
            pass
        return bool(re.search(
            r"\b(?:selat|terusan|laut|samudra|perbatasan|pulau|gunung|sungai)\s+[A-Z][a-z]{2,}",
            text
        ))

    def _extract_year(self, text: str, default: int = 1995) -> int:
        m = re.search(r"\b(1[5-9]\d{2}|20[0-2]\d)\b", text)
        return int(m.group(1)) if m else default

    def _extract_person_name(self, text: str) -> str:
        # Cari rangkaian 2-4 kata berawalan huruf kapital (nama tokoh/ilmuwan/pemimpin)
        matches = re.findall(r"\b([A-Z][a-zA-Z\.]+(?:\s+[A-Z][a-zA-Z\.]+){1,3})\b", text)
        stop_prefixes = ("Pada ", "Dalam ", "Menurut ", "Tahun ", "Ketika ", "Setelah ", "Sebelum ", "Namun ", "Karena ")
        for cand in matches:
            if not cand.startswith(stop_prefixes) and len(cand) >= 5:
                return cand[:30]
        words = [w.strip(".,;:!?") for w in text.split() if w.strip(".,;:!?")]
        return " ".join(words[:3])[:30] if words else "Tokoh Utama"

    def _extract_numbers(self, text: str) -> list[float]:
        raw = re.findall(r"\d+(?:[.,]\d+)?", text)
        vals = []
        for r in raw:
            try:
                v = float(r.replace(",", "."))
                if 0 < v < 1e9:
                    vals.append(v)
            except Exception as _exc:
                logger.warning("[ScenePlanner._extract_numbers] gagal mengakses berkas/direktori: %s", _exc)
                pass
        return vals

    def plan(
        self,
        segments:   list[Segment],
        cam_moves:  list[dict],
        genre:      str,
        style:      dict,
        config:     DirectorConfig
    ) -> list[dict]:
        """Bangun list scene yang valid untuk semua topik dokumenter universal."""
        scenes = []
        priority = self.GENRE_ELEMENT_PRIORITY.get(genre, "processSteps")

        for i, (seg, cam) in enumerate(zip(segments, cam_moves)):
            element_choices = self.ELEMENT_MAP.get(seg.type, ["processSteps", "kineticSubtitle"])
            primary_elem = priority if priority in element_choices else element_choices[0]

            scene = self._build_scene(
                seg=seg, cam=cam,
                primary_elem=primary_elem,
                genre=genre, style=style,
                config=config, scene_idx=i,
                total=len(segments)
            )
            scenes.append(scene)

        return scenes

    def _build_scene(
        self,
        seg:          Segment,
        cam:          dict,
        primary_elem: str,
        genre:        str,
        style:        dict,
        config:       DirectorConfig,
        scene_idx:    int,
        total:        int
    ) -> dict:
        start = round(seg.start_sec, 3)
        end   = round(seg.end_sec, 3)
        accent = style.get("accent", "#38BDF8")

        has_geo = self._segment_has_geo(seg.text)
        use_map = (genre in ("geopolitics", "conflict", "nature")) or (seg.type == "location") or has_geo

        if use_map:
            scene: dict = {
                "start": start,
                "end":   end,
                "bg":    "black",
                "cinemaMap": self._make_cinema_map(cam, style, genre, start, end),
            }
        else:
            studio_bg = self.GENRE_STUDIO_BG.get(genre, "editorial_gradient")
            if genre == "economics" and seg.type == "statistic" and (scene_idx % 2 == 1):
                studio_bg = "editorial_gradient"
            scene = {
                "start": start,
                "end":   end,
                "bg":    studio_bg,
            }

        # Subtitle naratif sinkron
        scene["kineticSubtitle"] = self._make_subtitle(seg, start, end, style)

        # Pilih elemen spesialis sesuai genre & tipe segmen
        if seg.type == "statistic":
            nums = self._extract_numbers(seg.text)
            if len(nums) >= 2 and (scene_idx % 2 == 0):
                before_v = nums[0]
                after_v = nums[1]
                pct = ((after_v - before_v) / max(1e-6, abs(before_v))) * 100.0
                sign = "+" if pct >= 0 else ""
                scene["metricDelta"] = [{
                    "t": start + 0.35, "until": end - 0.25,
                    "title": seg.text[:44].upper(),
                    "before_label": "AWAL",
                    "before_value": f"{before_v:g}",
                    "after_label": "TERKINI",
                    "after_value": f"{after_v:g}",
                    "delta": f"{sign}{pct:.0f}%",
                    "pos": [0.5, 0.48],
                    "accent": accent,
                }]
            elif genre in ("economics", "science", "general"):
                base_val = nums[0] if nums else 45.0
                series = [round(base_val * f, 1) for f in (0.55, 0.68, 0.82, 0.91, 1.0, 1.18)]
                scene["milestoneChart"] = [{
                    "t": start + 0.35, "until": end - 0.25,
                    "title": seg.text[:46],
                    "unit": "%" if "%" in seg.text else "INDEKS",
                    "labels": ["T-5", "T-4", "T-3", "T-2", "T-1", "KINI"],
                    "values": series,
                    "milestones": [{"index": 4, "label": "Titik Kunci"}],
                    "pos": [0.5, 0.48],
                    "accent": accent,
                }]
            else:
                scene["statCounter"] = self._make_stat_element("statCounter", seg, start, end, style)

        elif seg.type == "quote":
            if genre == "biography":
                scene["profileDossier"] = [{
                    "t": start + 0.3, "until": end - 0.25,
                    "name": self._extract_person_name(seg.text),
                    "years": str(self._extract_year(seg.text, 1950)),
                    "role": "Kutipan & Perspektif Tokoh",
                    "quote": seg.text[:140],
                    "pos": [0.5, 0.46],
                    "accent": accent,
                }]
            else:
                scene["quoteCard"] = self._make_quote_card(seg, start, end, style)

        elif seg.type == "timeline":
            yr = self._extract_year(seg.text, 1980)
            scene["eraScrubber"] = [{
                "t": start + 0.25, "until": end - 0.2,
                "start_year": max(1500, yr - 40),
                "end_year": min(2030, yr + 30),
                "focus_year": yr,
                "label": seg.text[:36],
                "pos": [0.5, 0.76],
                "accent": accent,
            }]
            scene["archivalHeadline"] = [{
                "t": start + 0.35, "until": end - 0.25,
                "publication": "CHRONICLE ARCHIVE",
                "date": f"TAHUN {yr}",
                "headline": seg.text[:64],
                "subheadline": seg.text[64:150] if len(seg.text) > 64 else "Catatan kronologi peristiwa penting.",
                "pos": [0.5, 0.38],
            }]

        elif seg.type == "conclusion":
            scene["maskedTitle"] = self._make_masked_title(seg, start, end, style)

        else:
            # Narration / general: sesuaikan dengan genre spesialis
            if genre == "science":
                mode = scene_idx % 3
                words = [w.strip(".,;:!?") for w in seg.text.split() if len(w.strip(".,;:!?")) > 3]
                w1 = words[0].upper() if len(words) > 0 else "FASE AWAL"
                w2 = words[len(words)//2].upper() if len(words) > 1 else "MEKANISME"
                w3 = words[-1].upper() if len(words) > 2 else "HASIL"
                if mode == 0:
                    scene["systemDiagram"] = [{
                        "t": start + 0.3, "until": end - 0.25,
                        "title": "ANALISIS SISTEM & MEKANISME",
                        "nodes": [
                            {"id": "n1", "label": w1[:18], "sub": "Komponen Pemicu", "x": 0.22, "y": 0.48},
                            {"id": "n2", "label": w2[:18], "sub": "Proses Inti", "x": 0.50, "y": 0.48},
                            {"id": "n3", "label": w3[:18], "sub": "Keluaran Sistem", "x": 0.78, "y": 0.48},
                        ],
                        "accent": accent,
                    }]
                elif mode == 1:
                    scene["anatomyCallout"] = [{
                        "t": start + 0.3, "until": end - 0.25,
                        "target": [0.38, 0.48],
                        "pos": [0.68, 0.42],
                        "badge": "BEDAH KONSEP",
                        "title": w2[:24],
                        "body": seg.text[:110],
                        "accent": accent,
                    }]
                else:
                    scene["processSteps"] = [{
                        "t": start + 0.3, "until": end - 0.25,
                        "steps": [
                            {"title": w1[:18], "detail": "Tahap inisiasi proses"},
                            {"title": w2[:18], "detail": "Transformasi utama"},
                            {"title": w3[:18], "detail": "Dampak teramati"},
                        ],
                        "pos": [0.5, 0.46],
                        "accent": accent,
                    }]
            elif genre == "biography":
                person = self._extract_person_name(seg.text)
                yr = self._extract_year(seg.text, 0)
                scene["profileDossier"] = [{
                    "t": start + 0.3, "until": end - 0.25,
                    "name": person,
                    "years": f"ERA {yr}" if yr else "PROFIL BIOGRAFI",
                    "role": "Rekam Jejak & Kontribusi",
                    "quote": seg.text[:135],
                    "pos": [0.5, 0.46],
                    "accent": accent,
                }]
            elif genre == "history":
                yr = self._extract_year(seg.text, 1945)
                scene["archivalHeadline"] = [{
                    "t": start + 0.3, "until": end - 0.25,
                    "publication": "ARSIP SEJARAH",
                    "date": f"CATATAN {yr}",
                    "headline": seg.text[:62],
                    "subheadline": seg.text[62:145] if len(seg.text) > 62 else "Dokumentasi peristiwa sejarah.",
                    "pos": [0.5, 0.46],
                }]
            elif genre == "economics":
                scene["proportionalTreemap"] = [{
                    "t": start + 0.3, "until": end - 0.25,
                    "title": seg.text[:48],
                    "items": [
                        {"label": "Faktor Utama", "value": 54},
                        {"label": "Dampak Pasar", "value": 29},
                        {"label": "Variabel Lain", "value": 17},
                    ],
                    "pos": [0.5, 0.48],
                }]
            elif genre == "crime":
                scene["redactionReveal"] = [{
                    "t": start + 0.3, "until": end - 0.25,
                    "text": seg.text[:120],
                    "pos": [0.5, 0.46],
                }]
            elif not use_map:
                if scene_idx == 0:
                    scene["chapterCard"] = self._make_chapter_card(seg, start, end, 1, style)
                else:
                    scene["maskedTitle"] = self._make_masked_title(seg, start, end, style)

        return scene

    # ── Elemen builders ───────────────────────────────────────────────────────

    def _make_cinema_map(
        self, cam: dict, style: dict, genre: str, start: float, end: float
    ) -> list[dict]:
        cf = cam["cam_from"]
        ct = cam["cam_to"]
        return [{
            "t":        start,
            "until":    end,
            "lat_from": cf["lat"],
            "lon_from": cf["lon"],
            "zoom_from": cf["zoom"],
            "tilt_from": cf["tilt"],
            "bearing_from": cf["bearing"],
            "lat_to":   ct["lat"],
            "lon_to":   ct["lon"],
            "zoom_to":  ct["zoom"],
            "tilt_to":  ct["tilt"],
            "bearing_to": ct["bearing"],
            "easing":   cam.get("easing", "easeInOutSine"),
            "style":    style.get("map_style", "satellite_tilt"),
            "show_rivers": genre in ("geopolitics", "nature", "history", "general"),
            "show_labels": True,
            "show_borders": True,
            "show_clouds": True,
            "cloud_density": 0.4 if genre == "nature" else 0.2,
            "tilt_shift": genre in ("geopolitics", "conflict", "history"),
        }]

    def _make_subtitle(
        self, seg: Segment, start: float, end: float, style: dict
    ) -> list[dict]:
        return [{
            "t":     start + 0.3,
            "until": end - 0.2,
            "text":  seg.text,
            "style": style.get("text_style", "minimal_sans"),
            "size":  "medium",
            "pos":   "lower_third",
            "anim":  "fade_up",
        }]

    def _make_stat_element(
        self, elem: str, seg: Segment, start: float, end: float, style: dict
    ) -> list[dict]:
        numbers = re.findall(r'[\d,\.]+(?:\s*%)?', seg.text)
        if elem == "statCounter":
            target = re.sub(r'[^\d.]', '', numbers[0]) if numbers else "0"
            return [{"t": start + 0.5, "until": end - 0.3,
                     "value": float(target) if target else 0,
                     "label": seg.text[:40], "format": "auto"}]
        elif elem == "lineChart":
            return [{"t": start + 0.5, "until": end - 0.3,
                     "data": [], "title": seg.text[:40], "auto_gen": True}]
        return []

    def _make_quote_card(
        self, seg: Segment, start: float, end: float, style: dict
    ) -> list[dict]:
        return [{
            "t":     start + 0.4,
            "until": end - 0.3,
            "text":  seg.text,
            "style": style.get("text_style", "minimal_sans"),
            "anim":  "fade_in",
        }]

    def _make_chapter_card(
        self, seg: Segment, start: float, end: float, num: int, style: dict
    ) -> list[dict]:
        return [{
            "t":     start,
            "until": start + min(3.0, end - start),
            "title": f"Chapter {num}",
            "style": style.get("text_style", "serif_elegant"),
        }]

    def _make_masked_title(
        self, seg: Segment, start: float, end: float, style: dict
    ) -> list[dict]:
        words    = seg.text.split()
        headline = " ".join(words[:6]) if len(words) > 6 else seg.text
        return [{
            "t":     start + 0.5,
            "until": end - 0.3,
            "text":  headline,
            "style": style.get("text_style", "minimal_sans"),
            "size":  "large",
            "anim":  "mask_wipe",
        }]


# ─── 6. LLM ENHANCER (OPSIONAL) ───────────────────────────────────────────────

class LLMEnhancer:
    """
    Enhancement opsional via Gemini API.
    Hanya aktif jika GEMINI_API_KEY tersedia.
    Digunakan untuk: perbaikan teks subtitle, ekstraksi koordinat akurat,
    dan saran elemen tambahan.
    """

    def __init__(self, model: str = "gemini-2.0-flash"):
        self.model   = model
        self.enabled = False
        self.client  = None
        self._init_client()

    def _init_client(self):
        api_key = os.getenv("GEMINI_API_KEY", "")
        if not api_key:
            print("[SmartDirector] LLM: GEMINI_API_KEY tidak ditemukan — mode heuristik aktif")
            return
        try:
            import google.generativeai as genai
            genai.configure(api_key=api_key)
            self.client  = genai.GenerativeModel(self.model)
            self.enabled = True
            print(f"[SmartDirector] LLM: Gemini {self.model} aktif ✓")
        except ImportError as _exc:
            logger.warning("[LLMEnhancer._init_client] gagal menjalankan configure(): %s", _exc)
            print("[SmartDirector] LLM: google-generativeai tidak terinstall — mode heuristik")

    def enhance_scene_json(self, scenes: list[dict], transcript: str, genre: str) -> list[dict]:
        """Gunakan LLM untuk memperbaiki scene.json (opsional)."""
        if not self.enabled or not self.client:
            return scenes

        prompt = textwrap.dedent(f"""
            Kamu adalah sutradara dokumenter profesional.
            Genre: {genre}
            Transcript singkat: {transcript[:800]}

            Berikut adalah scene.json awal yang dihasilkan secara heuristik:
            {json.dumps(scenes[:3], indent=2)}

            Tugasmu:
            1. Perbaiki teks subtitle agar lebih cinematik dan natural
            2. Jika ada nama lokasi yang disebutkan, estimasi koordinat lat/lon-nya
            3. Saran elemen tambahan jika relevan (statCounter, quoteCard, dsb)
            4. JANGAN ubah struktur JSON — hanya update nilai value

            Output: JSON array scenes yang sudah diperbaiki saja, tanpa penjelasan.
        """)

        try:
            resp   = self.client.generate_content(prompt)
            raw    = resp.text.strip()
            # Ekstrak JSON dari response
            match  = re.search(r'\[.*\]', raw, re.DOTALL)
            if match:
                enhanced = json.loads(match.group(0))
                # Merge enhanced scenes dengan yang asli (jaga struktur)
                for i, s in enumerate(enhanced[:len(scenes)]):
                    scenes[i].update({k: v for k, v in s.items() if k in scenes[i]})
        except Exception as e:
            logger.warning("[LLMEnhancer.enhance_scene_json] gagal memproses data JSON: %s", e)
            print(f"[SmartDirector] LLM enhance gagal: {e} — menggunakan heuristik")

        return scenes


# ─── 7. SCHEMA VALIDATOR ──────────────────────────────────────────────────────

class SchemaValidator:
    """Validasi output scene.json sebelum dikirim ke engine."""

    REQUIRED_SCENE_KEYS = {"start", "end"}

    def validate(self, scene_json: dict) -> tuple[bool, list[str]]:
        errors = []
        if "meta" not in scene_json:
            errors.append("Missing 'meta' key")
        if "scenes" not in scene_json:
            errors.append("Missing 'scenes' key")
            return False, errors

        scenes = scene_json["scenes"]
        if not isinstance(scenes, list) or len(scenes) == 0:
            errors.append("'scenes' harus berupa list non-kosong")
            return False, errors

        for i, scene in enumerate(scenes):
            missing = self.REQUIRED_SCENE_KEYS - set(scene.keys())
            if missing:
                errors.append(f"Scene[{i}] missing keys: {missing}")
            if scene.get("end", 0) <= scene.get("start", 0):
                errors.append(f"Scene[{i}] end <= start ({scene.get('start')} → {scene.get('end')})")

        # Cek timing overlap antar scene
        for i in range(len(scenes) - 1):
            if scenes[i]["end"] > scenes[i+1]["start"] + 0.1:
                errors.append(f"Scene[{i}] overlap dengan scene[{i+1}]")

        return len(errors) == 0, errors

    def fix_timing(self, scenes: list[dict]) -> list[dict]:
        """Auto-fix timing jika ada overlap atau gap."""
        for i in range(1, len(scenes)):
            if scenes[i]["start"] < scenes[i-1]["end"]:
                scenes[i]["start"] = scenes[i-1]["end"] + 0.1
                # Update juga child elements
                for key in list(scenes[i].keys()):
                    if isinstance(scenes[i][key], list):
                        for elem in scenes[i][key]:
                            if isinstance(elem, dict) and "t" in elem:
                                elem["t"] = max(elem["t"], scenes[i]["start"])
        return scenes


# ─── MAIN: SmartDirectorV2 ────────────────────────────────────────────────────

class SmartDirectorV2:
    """
    Universal Narrative Brain — mengonversi transcript → scene.json.

    Penggunaan:
        director = SmartDirectorV2()
        result   = director.direct("script.txt", genre="auto")
        director.save(result, "output_scene.json")
    """

    def __init__(self, config: Optional[DirectorConfig] = None):
        self.config     = config or DirectorConfig()
        self.analyzer   = TopicAnalyzer()
        self.parser     = TranscriptParser()
        self.classifier = SegmentClassifier()
        self.validator  = SchemaValidator()
        self.llm        = LLMEnhancer(self.config.llm_model)

    def direct(
        self,
        transcript:   str,
        genre:        str  = "auto",
        base_lat:     float = None,
        base_lon:     float = None,
        base_zoom:    float = None,
        style_preset: str  = "auto",
    ) -> dict:
        """
        Pipeline utama: transcript → scene.json.

        Args:
            transcript:   Teks narasi / SRT transcript
            genre:        Genre ('auto' untuk auto-detect)
            base_lat/lon: Koordinat awal kamera
            base_zoom:    Zoom awal (1=global, 10=jalan)
            style_preset: Preset gaya ('auto' untuk otomatis)

        Returns:
            dict — scene.json valid untuk engine
        """
        print(f"\n{'='*60}")
        print("🎬 SmartDirector V2 — Universal Narrative Brain")
        print(f"{'='*60}")

        # 1. Analisis topik
        detected_genre, detected_preset, confidence = self.analyzer.analyze(transcript)
        if genre == "auto":
            genre = detected_genre
        if style_preset == "auto":
            style_preset = detected_preset
        print(f"📌 Genre   : {genre} (confidence: {confidence:.1%})")
        print(f"🎨 Preset  : {style_preset}")

        style = STYLE_PRESETS.get(style_preset, STYLE_PRESETS["johnny_harris_cinema"])

        # 2. Update config
        cfg = self.config
        if base_lat  is not None: cfg.base_lat  = base_lat
        if base_lon  is not None: cfg.base_lon  = base_lon
        if base_zoom is not None: cfg.base_zoom = base_zoom

        # 3. Parse transcript
        segments = self.parser.parse(transcript)
        print(f"📝 Segmen  : {len(segments)} parsed")

        # 4. Klasifikasi segmen
        segments = self.classifier.classify(segments)
        type_counts = {}
        for s in segments:
            type_counts[s.type] = type_counts.get(s.type, 0) + 1
        print(f"🏷️  Tipe    : {type_counts}")

        # 5. Koreografi kamera
        cam = CameraDirector(cfg.base_lat, cfg.base_lon, cfg.base_zoom)
        cam_moves = cam.build_camera_sequence(segments, genre)
        print(f"🎥 Kamera  : {len(cam_moves)} gerakan")

        # 6. Rencana scene
        planner = ScenePlanner()
        scenes  = planner.plan(segments, cam_moves, genre, style, cfg)

        # 7. LLM enhancement (opsional)
        if self.llm.enabled:
            print("🤖 LLM enhancement aktif...")
            scenes = self.llm.enhance_scene_json(scenes, transcript, genre)

        # 8. Bangun schema final
        locations = self.analyzer.extract_locations(transcript)
        total_dur = segments[-1].end_sec if segments else 10.0
        scene_json = {
            "meta": {
                "title":        "Generated by SmartDirector V2",
                "genre":        genre,
                "style_preset": style_preset,
                "fps":          cfg.fps,
                "width":        cfg.output_width,
                "height":       cfg.output_height,
                "duration":     round(total_dur, 2),
                "locations_detected": locations[:10],
                "director_version": "2.0",
            },
            "scenes": scenes,
        }

        # 9. Validasi & auto-fix
        valid, errors = self.validator.validate(scene_json)
        if not valid:
            print(f"⚠️  Validasi menemukan {len(errors)} masalah — auto-fix...")
            scene_json["scenes"] = self.validator.fix_timing(scenes)
            valid, errors = self.validator.validate(scene_json)

        if valid:
            print(f"✅ Scene JSON valid — {len(scenes)} scenes, {total_dur:.1f}s total")
        else:
            print(f"❌ Masih ada error setelah fix: {errors}")

        return scene_json

    def direct_file(self, path: str, **kwargs) -> dict:
        """Baca file transcript lalu direct()."""
        with open(path, "r", encoding="utf-8") as f:
            transcript = f.read()
        return self.direct(transcript, **kwargs)

    def save(self, scene_json: dict, output_path: str):
        """Simpan scene.json ke file."""
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(scene_json, f, indent=2, ensure_ascii=False)
        print(f"💾 Disimpan ke: {output_path}")

    def preview(self, scene_json: dict, max_scenes: int = 3):
        """Print preview scene pertama untuk debugging."""
        print(f"\n{'─'*60}")
        print(f"📋 PREVIEW SCENE JSON (menampilkan {max_scenes} scene pertama)")
        print(f"{'─'*60}")
        preview = {
            "meta":   scene_json.get("meta", {}),
            "scenes": scene_json.get("scenes", [])[:max_scenes],
        }
        print(json.dumps(preview, indent=2, ensure_ascii=False))


# ─── QUICK TEST ───────────────────────────────────────────────────────────────
if __name__ == "__main__":
    sample = """
    In 1956, Sudan gained independence from Anglo-Egyptian rule.
    The country sits at the crossroads of Arab North Africa and sub-Saharan Africa.
    By 2011, South Sudan seceded after decades of civil war.
    Over 2 million people have been displaced in the conflict.
    Today, Sudan remains one of the most strategically important countries in the region.
    """
    director = SmartDirectorV2(DirectorConfig(base_lat=15.5, base_lon=32.5, base_zoom=4.0))
    result   = director.direct(sample, genre="auto")
    director.preview(result)
    director.save(result, "test_director_v2.json")
# print("✅ smart_director_v2.py berhasil ditulis!")
