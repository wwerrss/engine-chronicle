"""
smart_auto_director.py â€” Semantic Documentary Scene Director (Universal Engine)
================================================================================
Penyutradaraan otomatis berbasis klasifikasi semantik kalimat/segmen SRT.

Menggantikan pola mekanis ganjil/genap di auto_director.py dengan pemilihan
elemen visual berdasarkan konten kalimat:

  Angka/statistik      â†’ statCounter, barChart, donutChart, versus
  Kronologi/sejarah    â†’ timeline, dateStampBox, archiveFrame, newsClip
  Pergerakan/rute      â†’ route, shipRoute, flightRoute, flowArrow
  Investigasi/rahasia  â†’ redactionReveal, corkboard3D, polaroidCard, tornPaper
  Kutipan/wawancara    â†’ kineticQuote, interviewLowerThird, audioWaveform
  Geografis/peta       â†’ map3d, cityPin, globeTransition, markerCircle
  Default / narasi     â†’ stickyNote, docCard, maskedTitle
"""

from __future__ import annotations
import logging

import json
import math
import re
from typing import Any, Dict, List, Optional, Tuple

from maps.geo_resolver import GeoResult, resolve, resolve_script
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Konstanta Klasifikasi
# ---------------------------------------------------------------------------

# Pattern angka/statistik: mengandung angka, persen, unit, perbandingan
_RE_STAT = re.compile(
    r"""
    (?:\d[\d.,]+\s*(?:%|persen|percent|juta|miliar|billion|million|
       triliun|trillion|km|kg|ton|barrel|unit|mw|gwh|usd|\$|eur|gbp)) |
    (?:naik|turun|meningkat|menurun|grew|decline|rise|fall|up|down)
    \s+\d |
    (?:ratio|perbandingan|vs\.?|versus|dibanding|compared\s+to)
    """,
    re.IGNORECASE | re.VERBOSE,
)

# Pattern kronologi: tahun, era, tanggal
_RE_CHRONO = re.compile(
    r"""
    \b(?:tahun|year|abad|century|era|sejak|since|pada|on|in)\b.*?\b\d{4}\b |
    \b\d{4}\b.*?\b(?:tahun|year|abad|century)\b |
    \b\d{1,2}\s+(?:januari|februari|maret|april|mei|juni|juli|agustus|
       september|oktober|november|desember|
       january|february|march|april|may|june|july|august|
       september|october|november|december)\b |
    \b(?:sejarah|history|kronologi|timeline|masa|zaman|lalu|lama|lampau|
       dahulu|dulu|waktu itu|ketika itu|historical|archive)\b
    """,
    re.IGNORECASE | re.VERBOSE,
)

# Pattern pergerakan/rute
_RE_ROUTE = re.compile(
    r"""
    \b(?:berlayar|kapal|ship|vessel|cargo|freight|container|
       terbang|flight|pesawat|plane|aircraft|drone|
       mengalir|flow|arus|stream|pipeline|pipa|
       jalur|rute|route|koridor|corridor|lintas|crossing|
       ekspor|impor|export|import|kirim|transport|
       dari\s+\w+\s+ke|from\s+\w+\s+to|
       menghubungkan|connect|linking)\b
    """,
    re.IGNORECASE | re.VERBOSE,
)

# Pattern investigasi/rahasia/dokumen
_RE_INVESTIGATE = re.compile(
    r"""
    \b(?:rahasia|secret|classified|confidential|
       investigasi|investigation|bocor|leak|leaked|
       dokumen|document|file|dossier|evidence|bukti|
       korupsi|corruption|skandal|scandal|konspirasi|conspiracy|
       misterius|mysterious|tersembunyi|hidden|gelap|shadow|
       intel|intelligence|spy|agen)\b
    """,
    re.IGNORECASE | re.VERBOSE,
)

# Pattern kutipan/wawancara
_RE_QUOTE = re.compile(
    r"""
    \b(?:kata|kata-kata|menurut|according|quote|kutipan|
       ujar|ucap|sebut|pernyataan|statement|
       wawancara|interview|narasumber|sumber|source|
       pemimpin|leader|pejabat|official|ahli|expert|
       presiden|president|menteri|minister|direktur|director|
       jenderal|general|senator|diplomat|ambassador)\b |
    (?:["'].*?["'])
    """,
    re.IGNORECASE | re.VERBOSE,
)

# Pattern geografis (selain yang sudah ditangkap resolver)
_RE_GEO = re.compile(
    r"""
    \b(?:peta|map|wilayah|territory|region|zona|zone|
       negara|country|nation|state|kota|city|
       selat|strait|terusan|canal|pelabuhan|port|
       koordinat|coordinate|batas|border|
       perbatasan|frontier|kedaulatan|sovereignty)\b
    """,
    re.IGNORECASE | re.VERBOSE,
)


# ---------------------------------------------------------------------------
# Semantic Classifier
# ---------------------------------------------------------------------------

class SemanticClass:
    STAT        = "stat"
    CHRONO      = "chrono"
    ROUTE       = "route"
    INVESTIGATE = "investigate"
    QUOTE       = "quote"
    GEO         = "geo"
    NARRATION   = "narration"


def classify_sentence(text: str) -> str:
    """
    Klasifikasikan kalimat ke satu dari 7 kategori visual.
    Urutan prioritas: stat > investigate > chrono > route > quote > geo > narration
    """
    # Stat: angka/persentase â€” prioritas tertinggi agar kartu data muncul
    if _RE_STAT.search(text):
        return SemanticClass.STAT
    # Investigasi â€” sebelum chrono agar "dokumen rahasia 1965" â†’ investigate
    if _RE_INVESTIGATE.search(text):
        return SemanticClass.INVESTIGATE
    # Kutipan/wawancara â€” sebelum kronologi agar "presiden menyatakan kemarin" â†’ quote
    if _RE_QUOTE.search(text):
        return SemanticClass.QUOTE
    # Kronologi (hanya jika tidak ada quote pattern)
    if _RE_CHRONO.search(text):
        return SemanticClass.CHRONO
    # Rute / pergerakan
    if _RE_ROUTE.search(text):
        return SemanticClass.ROUTE
    # Geografis
    if _RE_GEO.search(text):
        return SemanticClass.GEO
    return SemanticClass.NARRATION


# ---------------------------------------------------------------------------
# Element Builders (menghasilkan dict elemen scene.json)
# ---------------------------------------------------------------------------

def _build_stat_elements(
    text: str, t0: float, t1: float, idx: int,
    pos_base: Tuple[float, float] = (0.72, 0.72),
    accent: str = "#FFD600",
) -> Dict[str, Any]:
    """Bangun statCounter / barChart dari kalimat berisi angka."""
    # Coba ekstrak angka pertama dari teks
    nums = re.findall(r"[\d.,]+", text)
    val = 0.0
    for n in nums:
        try:
            val = float(n.replace(",", "."))
            break
        except ValueError as _exc:
            logger.warning("[_build_stat_elements] gagal mengakses berkas/direktori: %s", _exc)
            continue

    # Pilih elemen berdasarkan ada/tidaknya "%" atau perbandingan
    has_pct = bool(re.search(r"[%]|persen|percent", text, re.IGNORECASE))
    has_vs  = bool(re.search(r"\bvs\.?\b|\bversus\b|\bdibanding\b", text, re.IGNORECASE))

    if has_vs:
        return {
            "versus": [{
                "t": round(t0 + 0.5, 2),
                "until": round(t1 - 0.1, 2),
                "left_val": str(int(val)) if val else "A",
                "right_val": "B",
                "left_label": "PIHAK A",
                "right_label": "PIHAK B",
                "pos": list(pos_base),
                "accent": accent,
            }]
        }
    elif has_pct and val > 0:
        return {
            "donutChart": [{
                "t": round(t0 + 0.5, 2),
                "until": round(t1 - 0.1, 2),
                "value": min(val, 100.0),
                "label": "DATA",
                "pos": list(pos_base),
                "accent": accent,
            }]
        }
    else:
        suffix = ""
        for sfx in ["%", "juta", "miliar", "billion", "million", "km", "ton"]:
            if re.search(rf"\b{sfx}\b", text, re.IGNORECASE):
                suffix = sfx
                break
        return {
            "statCounter": [{
                "t": round(t0 + 0.5, 2),
                "until": round(t1 - 0.1, 2),
                "from": 0,
                "to": val if val > 0 else (idx * 11.3 + 42.0),
                "suffix": suffix or "",
                "label": "STATISTIK",
                "pos": list(pos_base),
                "accent": accent,
                "dur": 1.2,
            }]
        }


def _build_chrono_elements(
    text: str, t0: float, t1: float, idx: int,
    accent: str = "#FFD600",
) -> Dict[str, Any]:
    """Bangun timeline / archiveFrame / newsClip dari kalimat kronologis."""
    years = re.findall(r"\b(1[0-9]{3}|20[0-9]{2})\b", text)
    year_str = years[0] if years else "ARSIP"
    # Rotasi antara archiveFrame dan newsClip untuk variasi
    if idx % 2 == 0:
        return {
            "archiveFrame": [{
                "t": round(t0 + 0.3, 2),
                "until": round(t1 - 0.1, 2),
                "year": year_str,
                "caption": text[:80] + ("â€¦" if len(text) > 80 else ""),
                "pos": [0.5, 0.5],
                "tilt": -1.5 if idx % 4 == 0 else 1.5,
                "accent": accent,
            }]
        }
    else:
        return {
            "newsClip": [{
                "t": round(t0 + 0.35, 2),
                "until": round(t1 - 0.1, 2),
                "source": "ARSIP DOKUMENTER",
                "date": year_str,
                "headline": text[:55] + ("â€¦" if len(text) > 55 else ""),
                "body": "",
                "pos": [0.25, 0.60],
                "w": 580,
                "tilt": -2.0,
                "hl_delay": 0.4,
                "hl_dur": 0.9,
            }]
        }


def _build_route_elements(
    text: str, t0: float, t1: float,
    geo: GeoResult,
) -> Dict[str, Any]:
    """Bangun shipRoute / flightRoute / route dari kalimat berisi pergerakan."""
    has_ship   = bool(re.search(r"\b(kapal|ship|vessel|cargo|maritime|laut|sea)\b", text, re.IGNORECASE))
    has_flight = bool(re.search(r"\b(terbang|flight|pesawat|plane|aircraft|udara|air)\b", text, re.IGNORECASE))

    # Titik asal dan tujuan: gunakan geo result + offset sederhana
    lon, lat = geo.lon, geo.lat
    span = max(10.0, geo.span_deg * 0.3)

    if has_ship:
        return {
            "shipRoute": [{
                "t": round(t0 + 0.2, 2),
                "until": round(t1 - 0.1, 2),
                "from": [round(lon - span * 0.5, 2), round(lat - span * 0.15, 2)],
                "to":   [round(lon + span * 0.5, 2), round(lat + span * 0.15, 2)],
                "color": "#38BDF8",
                "anim": "draw",
            }]
        }
    elif has_flight:
        return {
            "flightRoute": [{
                "t": round(t0 + 0.2, 2),
                "until": round(t1 - 0.1, 2),
                "from": [round(lon - span * 0.6, 2), round(lat - span * 0.1, 2)],
                "to":   [round(lon + span * 0.6, 2), round(lat + span * 0.1, 2)],
                "color": "#FB923C",
                "anim": "draw",
                "arc_height": 0.35,
            }]
        }
    else:
        return {
            "routes": [{
                "t": round(t0 + 0.2, 2),
                "until": round(t1 - 0.1, 2),
                "points": [
                    [round(lon - span * 0.4, 2), round(lat, 2)],
                    [round(lon, 2), round(lat + span * 0.1, 2)],
                    [round(lon + span * 0.4, 2), round(lat, 2)],
                ],
                "color": "#A78BFA",
                "anim": "draw",
            }]
        }


def _build_investigate_elements(
    text: str, t0: float, t1: float, idx: int,
    accent: str = "#EF4444",
) -> Dict[str, Any]:
    """Bangun elemen investigasi / dokumen rahasia."""
    choices = ["redactionReveal", "polaroidCard", "tornPaper"]
    choice = choices[idx % len(choices)]
    base = {
        "t": round(t0 + 0.3, 2),
        "until": round(t1 - 0.1, 2),
        "pos": [0.5, 0.5],
        "tilt": -3.0 if idx % 2 == 0 else 2.5,
        "accent": accent,
    }
    if choice == "redactionReveal":
        base["text"] = text[:60] + ("â€¦" if len(text) > 60 else "")
        base["reveal_at"] = round(t0 + (t1 - t0) * 0.5, 2)
    elif choice == "polaroidCard":
        base["caption"] = text[:45] + ("â€¦" if len(text) > 45 else "")
        base["label"] = "BUKTI #" + str(idx + 1)
    else:
        base["text"] = text[:70] + ("â€¦" if len(text) > 70 else "")
        base["stamp"] = "RAHASIA" if re.search(r"rahasia|secret|classified", text, re.IGNORECASE) else "ARSIP"
    return {choice: [base]}


def _build_quote_elements(
    text: str, t0: float, t1: float, idx: int,
    accent: str = "#FFD600",
) -> Dict[str, Any]:
    """Bangun kineticQuote / interviewLowerThird dari kalimat kutipan."""
    # Coba ekstrak nama dari pola "kata X" / "menurut X" / "X menyatakan"
    name_match = re.search(
        r"(?:menurut|kata|ujar|ucap|pernyataan|according to|said|stated by)\s+([A-Z][a-zA-Z\s]{2,25})",
        text, re.IGNORECASE,
    )
    speaker_name = name_match.group(1).strip().upper() if name_match else f"NARASUMBER {idx + 1}"

    return {
        "kineticQuote": [{
            "t": round(t0 + 0.2, 2),
            "until": round(t1 - 0.1, 2),
            "text": text[:120] + ("â€¦" if len(text) > 120 else ""),
            "speaker": speaker_name,
            "pos": [0.5, 0.45],
            "accent": accent,
        }],
        "interviewLowerThird": [{
            "t": round(t0 + 0.5, 2),
            "until": round(t0 + min(3.5, (t1 - t0) * 0.7), 2),
            "name": speaker_name,
            "title": "NARASUMBER",
            "style": ["vox", "dw", "netflix"][idx % 3],
        }],
    }


def _build_geo_elements(
    text: str, t0: float, t1: float,
    geo: GeoResult,
    accent: str = "#FFD600",
) -> Dict[str, Any]:
    """Bangun cityPin / markerCircle dari kalimat geografis."""
    return {
        "cityPin": [{
            "t": round(t0 + 0.3, 2),
            "until": round(t1 - 0.1, 2),
            "pos": [round(geo.lon, 3), round(geo.lat, 3)],
            "label": geo.label.split("//")[0].strip(),
            "kind": geo.kind,
            "accent": accent,
        }]
    }


def _build_narration_elements(
    text: str, t0: float, t1: float, idx: int,
    is_portrait: bool = False,
    accent: str = "#FFD600",
) -> Dict[str, Any]:
    """Bangun stickyNote / docCard / maskedTitle untuk narasi umum."""
    choices = ["stickyNote", "docCard"]
    choice = choices[idx % len(choices)]
    if choice == "stickyNote":
        short_text = text[:55] + ("â€¦" if len(text) > 55 else "")
        return {
            "stickyNote": [{
                "t": round(t0 + 0.4, 2),
                "until": round(t1 - 0.1, 2),
                "text": short_text,
                "pos": [0.5, 0.28] if is_portrait else [0.26, 0.35],
                "tilt": -2.5 if idx % 4 == 1 else 2.5,
                "easing": "snap",
                "accent": accent,
            }]
        }
    else:
        lines = []
        # Pecah teks menjadi maksimal 2 baris
        words = text.split()
        mid = len(words) // 2
        lines.append(" ".join(words[:mid]))
        if mid < len(words):
            lines.append(" ".join(words[mid:]))
        return {
            "docCard": [{
                "t": round(t0 + 0.3, 2),
                "until": round(t1 - 0.1, 2),
                "pos": [0.5, 0.48] if is_portrait else [0.5, 0.50],
                "w": 780 if is_portrait else 860,
                "tilt": -1.5,
                "easing": "easeOutBack",
                "header": f"NARASI BAGIAN {idx + 1:02d}",
                "year": "DOKUMENTER",
                "title": f"Segmen *#{idx + 1}*",
                "lines": lines[:2],
                "source": "CATATAN RISET",
                "stamp": "Terverifikasi",
            }]
        }


# ---------------------------------------------------------------------------
# Main Director: Semantic Scene Builder
# ---------------------------------------------------------------------------

def build_smart_scene(
    segments: List[Dict[str, Any]],
    title: str = "DOKUMENTER",
    aspect: str = "16:9",
    fps: int = 30,
    style: str = "johnny_harris",
    default_locale: str = "auto",
    highlight_countries: Optional[List[str]] = None,
    project_id: Optional[str] = None,
    save_to_project: bool = False,
) -> Dict[str, Any]:
    """
    Ubah daftar segmen (dari SRT / Whisper) menjadi scene.json menggunakan
    penyutradaraan berbasis klasifikasi semantik.

    Format tiap segmen:
      {"start": float, "end": float, "text": str}
    atau format v4_director:
      {"start": float, "end": float, "center": [lon, lat], "region": str, ...}

    Returns:
        Dict berisi meta + scenes[] siap dirender
    """
    is_portrait = aspect in ("9:16", "portrait")
    width  = 1080 if is_portrait else 1920
    height = 1920 if is_portrait else 1080

    try:
        from v4_presets import STYLE_PRESETS, apply_style_preset
        preset = STYLE_PRESETS.get(style, STYLE_PRESETS.get("johnny_harris", {}))
        accent = preset.get("accent", "#FFD600")
        accent_alt = preset.get("accent_alt", "#EF4444")
    except Exception as _exc:
        logger.warning("[build_smart_scene] gagal memuat modul opsional (v4_presets): %s", _exc)
        accent = "#FFD600"
        accent_alt = "#EF4444"
        preset = {}

    scenes: List[Dict[str, Any]] = []

    # Kumpulkan seluruh teks untuk resolusi geo sekali jalan
    full_text = " ".join(str(seg.get("text", "")) for seg in segments)
    _ = resolve_script(full_text)  # pre-warm cache

    for idx, seg in enumerate(segments):
        t0 = float(seg.get("start", idx * 7.0))
        t1 = float(seg.get("end", t0 + 7.0))
        if t1 <= t0:
            t1 = t0 + 3.0

        text = str(seg.get("text", "")).strip()
        sem_class = classify_sentence(text)

        # Resolusi geografis dari teks segmen
        geo = resolve(text)
        # Override jika segmen sudah punya center eksplisit (kompatibilitas v4_director)
        if seg.get("center"):
            cen = seg["center"]
            zoom = float(seg.get("zoom", 4.0))
            # Konversi zoom â†’ span_deg (zoom 1 = seluruh dunia ~160Â°, zoom 8 = ~5Â°)
            span = 160.0 / (2.0 ** max(0.0, zoom - 1.0))
            geo = GeoResult(
                lon=float(cen[0]), lat=float(cen[1]), span_deg=round(span, 1),
                iso_a3=geo.iso_a3, label=geo.label, kind=geo.kind,
                source="explicit", confidence=1.0,
            )

        # Konfigurasi kamera dinamis (gerakan halus berbasis semantic class)
        tilt_map = {
            SemanticClass.GEO:         (36.0, 28.0),
            SemanticClass.ROUTE:       (40.0, 32.0),
            SemanticClass.STAT:        (20.0, 15.0),  # lebih flat untuk grafik
            SemanticClass.CHRONO:      (30.0, 24.0),
            SemanticClass.INVESTIGATE: (25.0, 20.0),
            SemanticClass.QUOTE:       (22.0, 18.0),
            SemanticClass.NARRATION:   (32.0, 26.0),
        }
        tilt_from, tilt_to = tilt_map.get(sem_class, (32.0, 26.0))

        cam = {
            "from": geo.to_cam_from(),
            "to":   geo.to_cam_to(zoom_ratio=0.75),
            "easing": "easeOutCubic",
        }
        # Tambahkan tilt ke cam jika menggunakan globe 3D
        cam["from"].append(tilt_from) if len(cam["from"]) == 3 else None

        sc: Dict[str, Any] = {
            "start": round(t0, 3),
            "end":   round(t1, 3),
            "bg":    "map",
            "cam":   cam,
        }

        # Tambahkan caption dari teks segmen
        sc["caption"] = [{
            "t": round(t0, 3),
            "until": round(t1, 3),
            "text": text,
            "style": "documentary_clean",
        }]

        # Pilih elemen visual berdasarkan semantic class
        if sem_class == SemanticClass.STAT:
            pos_base = (0.78, 0.74) if not is_portrait else (0.5, 0.75)
            sc.update(_build_stat_elements(text, t0, t1, idx, pos_base, accent))

        elif sem_class == SemanticClass.CHRONO:
            sc.update(_build_chrono_elements(text, t0, t1, idx, accent))

        elif sem_class == SemanticClass.ROUTE:
            sc.update(_build_route_elements(text, t0, t1, geo))

        elif sem_class == SemanticClass.INVESTIGATE:
            sc.update(_build_investigate_elements(text, t0, t1, idx, accent_alt))

        elif sem_class == SemanticClass.QUOTE:
            sc.update(_build_quote_elements(text, t0, t1, idx, accent))

        elif sem_class == SemanticClass.GEO:
            sc.update(_build_geo_elements(text, t0, t1, geo, accent))

        else:  # NARRATION
            sc.update(_build_narration_elements(text, t0, t1, idx, is_portrait, accent))

        # Tambahkan elemen dari dict segmen asli (kompatibilitas v4_director)
        for key in ("region", "maskedTitle", "newsClip", "leaderCallout",
                    "statCounter", "docCard", "stickyNote"):
            if key in seg and key not in sc:
                sc[key] = seg[key]

        # Transition default
        if idx < len(segments) - 1:
            sc.setdefault("transition_out", {"type": "crossfade", "dur": 0.4})

        scenes.append(sc)

    doc: Dict[str, Any] = {
        "meta": {
            "title": title,
            "width": width,
            "height": height,
            "fps": fps,
            "locale": default_locale,
            "fade_in": 0.6,
            "fade_out": 1.0,
        },
        "scenes": scenes,
    }

    # Aplikasikan preset style jika tersedia
    try:
        from v4_presets import apply_style_preset
        doc = apply_style_preset(doc, style=style)
    except Exception as _exc:
        logger.warning("[build_smart_scene] gagal memuat modul opsional (v4_presets): %s", _exc)
        pass

    if save_to_project or project_id:
        try:
            from core.project_manager import create_project, get_project_meta, save_project
            pid = project_id
            if not pid or get_project_meta(pid) is None:
                pm_meta = create_project(title, fps=fps, aspect=aspect, locale=default_locale, initial_scene=doc)
                pid = pm_meta.project_id
            else:
                save_project(pid, doc)
            doc.setdefault("meta", {})["project_id"] = pid
        except Exception as _exc:
            logger.warning("[build_smart_scene] gagal memuat modul opsional (core.project_manager): %s", _exc)
            pass

    return doc


def build_smart_scene_from_srt(
    srt_text: str,
    title: str = "DOKUMENTER",
    aspect: str = "16:9",
    fps: int = 30,
    style: str = "johnny_harris",
    words_per_seg: float = 2.4,
    min_seg_dur: float = 3.0,
    project_id: Optional[str] = None,
    save_to_project: bool = False,
) -> Dict[str, Any]:
    """
    Bangun scene.json langsung dari teks SRT atau narasi biasa.
    Mendukung format SRT standar dan teks naratif mentah.
    """
    segments = _parse_srt_or_narration(srt_text, words_per_seg, min_seg_dur)
    return build_smart_scene(
        segments,
        title=title,
        aspect=aspect,
        fps=fps,
        style=style,
        project_id=project_id,
        save_to_project=save_to_project,
    )


# ---------------------------------------------------------------------------
# SRT / Narasi Parser
# ---------------------------------------------------------------------------

def _parse_srt_or_narration(
    text: str,
    words_per_sec: float = 2.4,
    min_duration: float = 3.0,
) -> List[Dict[str, Any]]:
    """
    Parse teks SRT (standar) atau narasi mentah menjadi segmen waktu.
    Format SRT: {nomor}\\n{HH:MM:SS,mmm --> HH:MM:SS,mmm}\\n{teks}\\n\\n
    Format narasi: satu kalimat per baris atau paragraf bebas.
    """
    # Coba parse SRT
    srt_blocks = re.split(r"\n\s*\n", text.strip())
    parsed: List[Dict[str, Any]] = []

    for block in srt_blocks:
        lines = block.strip().splitlines()
        if len(lines) >= 3:
            # Cari baris timecode
            tc_line = None
            tc_idx = -1
            for i, line in enumerate(lines):
                m = re.match(
                    r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})\s+-->\s+"
                    r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})",
                    line.strip(),
                )
                if m:
                    tc_line = m
                    tc_idx = i
                    break
            if tc_line and tc_idx >= 0:
                g = tc_line.groups()
                t0 = int(g[0])*3600 + int(g[1])*60 + int(g[2]) + int(g[3])/1000
                t1 = int(g[4])*3600 + int(g[5])*60 + int(g[6]) + int(g[7])/1000
                body = " ".join(lines[tc_idx + 1:]).strip()
                if body:
                    parsed.append({"start": round(t0, 3), "end": round(t1, 3), "text": body})
                continue

    if parsed:
        return parsed

    # Fallback: narasi biasa â†’ split kalimat â†’ estimasi durasi
    raw_sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text.strip()) if s.strip()]
    cur_t = 0.0
    for sent in raw_sentences:
        words = max(1, len(sent.split()))
        dur = max(float(min_duration), words / max(0.5, float(words_per_sec)))
        parsed.append({"start": round(cur_t, 3), "end": round(cur_t + dur, 3), "text": sent})
        cur_t += dur

    return parsed


# ---------------------------------------------------------------------------
# CLI Entry Point
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import sys

    demo_script = """
    Pada tahun 1869, Terusan Suez resmi dibuka dan mengubah peta perdagangan global.
    Setiap tahun, lebih dari 20.000 kapal membawa kargo senilai 1 triliun dolar AS melewati selat sempit ini.
    Rahasia yang tersembunyi di balik jalur ini adalah kekuatan geopolitik yang menentukan nasib bangsa-bangsa.
    Menurut para ahli geopolitik, siapa yang menguasai Selat Malaka menguasai perdagangan Asia.
    Volume perdagangan meningkat 15% per tahun, dengan Indonesia sebagai pemain kunci.
    Kapal-kapal tanker mengalir dari Teluk Persia ke pelabuhan Shanghai setiap 48 jam sekali.
    """

    result = build_smart_scene_from_srt(demo_script, title="DEMO SEMANTIC DIRECTOR", fps=30)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    print(f"\nâœ“ {len(result['scenes'])} adegan dihasilkan")
    classes = [classify_sentence(s["caption"][0]["text"]) for s in result["scenes"]]
    print(f"âœ“ Klasifikasi: {classes}")


# ---------------------------------------------------------------------------
# SmartDirector V2 Bridge & CLI Entry Point (Universal Narrative Brain)
# ---------------------------------------------------------------------------
import argparse as _argparse
import os as _os
import sys as _sys

_SYS_ROOT = _os.path.dirname(_os.path.abspath(__file__))
if _SYS_ROOT not in _sys.path:
    _sys.path.insert(0, _SYS_ROOT)

from core.smart_director_v2 import SmartDirectorV2, DirectorConfig  # noqa: E402


def direct_universal(
    transcript: str,
    genre: str = "auto",
    style: str = "auto",
    lat: float = 0.0,
    lon: float = 20.0,
    zoom: float = 3.0,
    fps: int = 30,
    width: int = 1920,
    height: int = 1080,
) -> Dict[str, Any]:
    """Jalankan SmartDirectorV2 lintas-genre secara terprogram."""
    cfg = DirectorConfig(
        fps=fps,
        output_width=width,
        output_height=height,
        base_lat=lat,
        base_lon=lon,
        base_zoom=zoom,
    )
    director = SmartDirectorV2(cfg)
    return director.direct(
        transcript,
        genre=genre,
        style_preset=style,
        base_lat=lat,
        base_lon=lon,
        base_zoom=zoom,
    )


def build_parser() -> _argparse.ArgumentParser:
    p = _argparse.ArgumentParser(
        description="SmartDirector V2 — Universal Documentary Narrative Brain",
        formatter_class=_argparse.ArgumentDefaultsHelpFormatter,
    )
    p.add_argument("input", help="File transcript (.txt / .srt) atau '-' untuk stdin")
    p.add_argument(
        "--genre",
        default="auto",
        choices=[
            "auto", "geopolitics", "history", "science", "crime",
            "economics", "nature", "biography", "conflict", "general",
        ],
    )
    p.add_argument("--style", default="auto", help="Style preset ('auto' = deteksi otomatis)")
    p.add_argument("--lat", type=float, default=0.0, help="Latitude awal kamera")
    p.add_argument("--lon", type=float, default=20.0, help="Longitude awal kamera")
    p.add_argument("--zoom", type=float, default=3.0, help="Zoom awal (1=global, 10=city)")
    p.add_argument("--out", default="output_scene.json", help="Output scene.json path")
    p.add_argument("--preview", action="store_true", help="Print preview setelah generate")
    p.add_argument("--preview-only", action="store_true", help="Hanya preview, tidak simpan")
    p.add_argument("--fps", type=int, default=30)
    p.add_argument("--width", type=int, default=1920)
    p.add_argument("--height", type=int, default=1080)
    return p


def main() -> None:
    args = build_parser().parse_args()
    config = DirectorConfig(
        fps=args.fps,
        output_width=args.width,
        output_height=args.height,
        base_lat=args.lat,
        base_lon=args.lon,
        base_zoom=args.zoom,
    )
    director = SmartDirectorV2(config)

    if args.input == "-":
        transcript = _sys.stdin.read()
    else:
        with open(args.input, "r", encoding="utf-8") as f:
            transcript = f.read()

    result = director.direct(
        transcript,
        genre=args.genre,
        style_preset=args.style,
        base_lat=args.lat,
        base_lon=args.lon,
        base_zoom=args.zoom,
    )

    if args.preview or args.preview_only:
        director.preview(result, max_scenes=5)

    if not args.preview_only:
        director.save(result, args.out)
        print(f"\n✅ Selesai → {args.out}")


if __name__ == "__main__":
    main()
