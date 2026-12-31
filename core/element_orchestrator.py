# -*- coding: utf-8 -*-
"""
core/element_orchestrator.py - Penghubung Otomatis Seluruh 103 Elemen Chronicle V5
Memastikan tidak ada plugin/elemen yang diam dan setiap parameter 100% valid dengan registry.
"""
from __future__ import annotations
import copy
import logging
import re
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# Pemetaan lengkap SEMUA elemen (termasuk 49 elemen yang sebelumnya diam) ke kategori semantik
SEMANTIC_ELEMENT_POOLS: Dict[str, List[str]] = {
    "opening": [
        "cinemaShotArchetype", "netflixTitle", "classicSerifTitle", "editorialReveal",
        "volumetricClouds", "lensFlare", "filmicGrade", "lumetriGrade",
    ],
    "geo": [
        "adminBorders", "riversLayer", "mapLegend", "mapPin3D", "sketchArrow",
        "inkCircle", "brassCompass", "antiqueTelescope", "markerCircle", "zones",
    ],
    "route": [
        "flow", "sketchArrow", "mapPin3D", "brassCompass", "motionBlur",
        "adminBorders", "riversLayer",
    ],
    "investigate": [
        "corkboard3D", "boardCanvas", "polaroidEvidence", "redString", "yarnConnection",
        "dateStampBox", "postmarkStamp", "deskSpotlight", "deskLighting", "deskProps",
        "quillInkwell", "boardPostFX", "filmstripOverlay", "archiveGlitch",
        "reconOverlay", "scanlineOverlay", "elbowCallout",
    ],
    "stat": [
        "barChart", "waffleGrid", "splitScreen", "number", "markerCircle",
        "zones", "elbowCallout", "lowerThird",
    ],
    "chrono": [
        "dateStampBox", "postmarkStamp", "filmstripOverlay", "editorialReveal",
        "inkReveal", "archiveGlitch", "lightLeak", "lowerThird",
    ],
    "quote": [
        "inkReveal", "classicSerifTitle", "quillInkwell", "deskLighting",
        "deskProps", "lightLeak", "filmicGrade",
    ],
    "atmosphere": [
        "atmosphereParticles", "rainStorm", "volumetricClouds", "cameraShake",
        "chromaticSplit", "matchCut", "audioWaveform", "lensFlare", "motionBlur",
    ],
}

# Daftar seluruh 49 elemen yang sebelumnya tidak pernah dipanggil otomatis
PREVIOUSLY_IDLE_ELEMENTS: List[str] = [
    "archiveGlitch", "cameraShake", "chromaticSplit", "lightLeak", "lumetriGrade",
    "matchCut", "elbowCallout", "filmicGrade", "lensFlare", "mapPin3D",
    "motionBlur", "scanlineOverlay", "boardCanvas", "boardPostFX", "corkboard3D",
    "dateStampBox", "deskSpotlight", "editorialReveal", "filmstripOverlay", "redString",
    "inkCircle", "sketchArrow", "inkReveal", "adminBorders", "mapLegend", "riversLayer",
    "antiqueTelescope", "brassCompass", "classicSerifTitle", "deskLighting", "deskProps",
    "polaroidEvidence", "postmarkStamp", "quillInkwell", "yarnConnection",
    "lowerThird", "waffleGrid", "audioWaveform", "netflixTitle", "reconOverlay",
    "splitScreen", "atmosphereParticles", "rainStorm", "volumetricClouds",
    "barChart", "flow", "markerCircle", "number", "zones",
]

def _get_registry_examples() -> Dict[str, Dict[str, Any]]:
    """Ambil kamus example valid langsung dari renderer.py setelah load_plugins()."""
    try:
        import renderer
        renderer.load_plugins(quiet=True)
        examples = {}
        for name, spec in getattr(renderer, "ELEMENT_REGISTRY", {}).items():
            ex = spec.get("example") if isinstance(spec, dict) else getattr(spec, "example", None)
            if isinstance(ex, dict):
                examples[name] = copy.deepcopy(ex)
            else:
                examples[name] = {"t": 0.0}
        return examples
    except Exception as exc:
        logger.warning("[element_orchestrator] gagal membaca ELEMENT_REGISTRY: %s", exc)
        return {}

def build_valid_element_item(
    el_name: str,
    t_start: float = 0.0,
    duration: float = 3.5,
    text: str = "",
    accent: str = "#F4B942",
    cam_center: Optional[List[float]] = None,
) -> Dict[str, Any]:
    """Bangun satu item elemen JSON yang 100% sesuai schema renderer.py."""
    examples = _get_registry_examples()
    item = copy.deepcopy(examples.get(el_name, {"t": 0.0}))
    item["t"] = round(float(t_start), 2)
    if "until" in item or duration > 0:
        item["until"] = round(float(t_start + max(0.8, duration)), 2)

    clean_txt = re.sub(r"\s+", " ", (text or "").strip())
    short_title = (clean_txt[:42] + "...") if len(clean_txt) > 45 else (clean_txt or "DOKUMENTER")

    # Suntikkan konteks dinamis tanpa merusak tipe data asli pada example
    for k in ("text", "title", "headline", "name", "label", "caption"):
        if k in item and isinstance(item[k], str) and clean_txt:
            item[k] = short_title if k in ("title", "headline", "name") else clean_txt[:80]

    if "accent" in item and isinstance(item["accent"], str):
        item["accent"] = accent

    if cam_center and len(cam_center) >= 2:
        if "pos" in item and isinstance(item["pos"], list) and len(item["pos"]) == 2:
            # Cek apakah pos berupa koordinat geo (lon/lat) atau layar (0..1)
            if abs(float(item["pos"][0])) > 1.5 or abs(float(item["pos"][1])) > 1.5:
                item["pos"] = [round(float(cam_center[0]), 4), round(float(cam_center[1]), 4)]

    # Ekstrak angka dari narasi jika elemen bertipe statistik
    nums = re.findall(r"\b\d+(?:[.,]\d+)?\b", clean_txt)
    if nums and "value" in item and isinstance(item["value"], (int, float)):
        try:
            item["value"] = float(nums[0].replace(",", "."))
        except ValueError:
            pass

    return item

def infer_scene_categories(text: str, scene_idx: int = 0) -> List[str]:
    """Tentukan kategori visual terbaik untuk satu scene berdasarkan isi narasi."""
    low = (text or "").lower()
    cats: List[str] = []
    if scene_idx == 0:
        cats.append("opening")
    if any(w in low for w in ["persen", "%", "juta", "miliar", "triliun", "data", "grafik", "naik", "turun", "banding", "rasio", "1 dari"]):
        cats.append("stat")
    if any(w in low for w in ["kasus", "bukti", "rahasia", "investigasi", "detektif", "dokumen", "arsip", "jejak", "dossier", "foto", "catatan"]):
        cats.append("investigate")
    if any(w in low for w in ["rute", "jalur", "pelayaran", "serangan", "ekspedisi", "migrasi", "perdagangan", "dari", "menuju"]):
        cats.append("route")
    if any(w in low for w in ["tahun", "abad", "19", "20", "sejarah", "kronologi", "tanggal", "era", "zaman"]):
        cats.append("chrono")
    if any(w in low for w in ["kata", "ujar", "kutipan", "berkata", "menulis", "pernyataan", "\""]):
        cats.append("quote")
    if any(w in low for w in ["hujan", "badai", "awan", "kabut", "malam", "suara", "gempa", "atmosfer", "ketegangan"]):
        cats.append("atmosphere")
    if not cats:
        cats.append("geo")
    return cats

def enrich_scene_dict(
    scene: Dict[str, Any],
    scene_idx: int = 0,
    style: str = "vox",
    narration: str = "",
) -> Dict[str, Any]:
    """Perkaya dictionary scene dengan elemen-elemen aktif yang relevan dan valid."""
    if not isinstance(scene, dict):
        return scene

    dur = float(scene.get("duration", 4.0) or 4.0)
    if not narration:
        caps = scene.get("caption") or []
        if isinstance(caps, list):
            narration = " ".join(
                (c.get("text", "") if isinstance(c, dict) else str(c)) for c in caps
            )

    cam_center = None
    cam = scene.get("cam") or {}
    if isinstance(cam, dict):
        cam_center = cam.get("to") or cam.get("from")

    style_accents = {
        "vox": "#F4B942",
        "johnny_harris": "#FFE047",
        "netflix": "#E63946",
        "natgeo": "#FFCC00",
        "cinema_4k": "#55D6C2",
    }
    accent = style_accents.get(style, "#F4B942")

    cats = infer_scene_categories(narration, scene_idx=scene_idx)

    # Tambahkan layer arketipe sinematik pada scene pembuka & klimaks
    try:
        from plugins.cinema_archetypes_v5 import classify_cinema_archetype
        arch = classify_cinema_archetype(narration)
        if "cinemaShotArchetype" not in scene:
            scene["cinemaShotArchetype"] = [{
                "t": 0.0,
                "until": round(dur, 2),
                "archetype": arch,
                "intensity": 0.75,
            }]
    except Exception:
        pass

    # Pilih 2-3 elemen pelengkap dari pool yang sebelumnya diam agar scene kaya namun tetap bersih
    chosen: List[str] = []
    for c in cats:
        pool = SEMANTIC_ELEMENT_POOLS.get(c, [])
        if pool:
            pick = pool[(scene_idx + len(chosen)) % len(pool)]
            if pick not in chosen:
                chosen.append(pick)

    # Pastikan grade & atmosfer sesuai preset
    if style == "johnny_harris" and "lumetriGrade" not in scene:
        chosen.append("lumetriGrade")
    elif style in ("netflix", "cinema_4k") and "filmicGrade" not in scene:
        chosen.append("filmicGrade")

    for el_name in chosen[:3]:
        if el_name not in scene:
            scene[el_name] = [
                build_valid_element_item(
                    el_name=el_name,
                    t_start=0.15,
                    duration=max(1.5, dur - 0.3),
                    text=narration,
                    accent=accent,
                    cam_center=cam_center,
                )
            ]

    return scene

def enrich_project_scenes(project: Dict[str, Any], style: str = "vox") -> Dict[str, Any]:
    """Perkaya seluruh array scenes dalam project JSON."""
    if not isinstance(project, dict):
        return project
    scenes = project.get("scenes")
    if isinstance(scenes, list):
        for idx, sc in enumerate(scenes):
            enrich_scene_dict(sc, scene_idx=idx, style=style)
    return project
