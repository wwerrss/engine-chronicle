# -*- coding: utf-8 -*-
"""
plugins/cinema_archetypes_v5.py - 45 Arketipe Sinematik (Adaptasi Cinema Skill Library untuk Colab)
Mengorkestrasi seluruh elemen native Chronicle V4 tanpa ketergantungan Blender atau aset demo.
"""
from __future__ import annotations
import logging
from typing import Any, Dict, List

from render import register_element, get_t, get_until, env

logger = logging.getLogger(__name__)

CINEMA_LIBRARY_SHOTS: List[str] = [
    "Station Nine: The Sky",
    "Prompt",
    "Station Nine: The Chronometer",
    "Prompt",
    "Station Nine: The Valve",
    "Prompt",
    "Station Nine: The Fragment",
    "Prompt",
    "Station Nine: The Chair",
    "Prompt",
    "Shark X-Ray",
    "Prompt",
    "Globe, North America",
    "Prompt",
    "Case File",
    "Prompt",
    "Detective HUD",
    "Prompt",
    "Maze Searchers",
    "Prompt",
    "Statue Price Band",
    "Prompt",
    "Pulp Magazines",
    "Prompt",
    "Light Table",
    "Prompt",
    "Astronaut, Game Over",
    "Prompt",
    "Astronaut Card",
    "Prompt",
    "Shattered Glass Title Card",
    "Prompt",
    "Fingerprint Scan Widget",
    "Prompt",
    "Map Scan Widget",
    "Prompt",
    "Six-Digit Code Widget",
    "Prompt",
    "Rendering the Three Widgets",
    "Prompt",
    "Puppet Master",
    "Prompt",
    "Map Route Trace",
    "Prompt",
    "Bar Chart Rise",
    "Prompt",
    "Line Graph Draw",
    "Prompt",
    "Timeline Rail",
    "Prompt",
    "Crowd Statistic",
    "Prompt",
    "Versus Comparison",
    "Prompt",
    "Product Turntable",
    "Prompt",
    "Exploded View",
    "Prompt",
    "Logo Reveal",
    "Prompt",
    "Kinetic Quote",
    "Prompt",
    "Lower Third Overlay",
    "Prompt",
    "Phone Screen Mockup",
    "Prompt",
    "Photo Parallax",
    "Prompt",
    "Newspaper Headline",
    "Prompt",
    "Retro TV with Footage",
    "Prompt",
    "War Room Table",
    "Prompt",
    "Terrain Flyover",
    "Prompt",
    "City at Night",
    "Prompt",
    "Neural Network",
    "Prompt",
    "DNA Helix",
    "Prompt",
    "Domino Chain",
    "Prompt",
    "Money Stacks",
    "Prompt",
    "Miniature Room",
    "Prompt",
    "Abstract Loop Background",
    "Prompt"
]

ARCHETYPE_RECIPES: Dict[str, Dict[str, Any]] = {
    "evidence_hero": {
        "desc": "Hero object / bukti tunggal di ruang gelap dengan leader line, vignette, dan spotlight.",
        "elements": [
            "deskSpotlight",
            "elbowCallout",
            "classicSerifTitle",
            "filmicGrade",
            "atmosphereParticles"
        ],
        "keywords": [
            "chronometer",
            "valve",
            "fragment",
            "chair",
            "statue",
            "exploded",
            "turntable",
            "object",
            "bukti",
            "artefak"
        ]
    },
    "detective_board": {
        "desc": "Meja investigasi top-down dengan papan bukti, foto polaroid, benang merah, dan stempel tanggal.",
        "elements": [
            "corkboard3D",
            "boardCanvas",
            "polaroidEvidence",
            "redString",
            "yarnConnection",
            "dateStampBox",
            "postmarkStamp",
            "boardPostFX"
        ],
        "keywords": [
            "case",
            "file",
            "detective",
            "desk",
            "investigation",
            "dossier",
            "kasus",
            "investigasi",
            "dokumen",
            "jejak"
        ]
    },
    "tactical_hud": {
        "desc": "Antarmuka pemindaian futuristik, scanline, radar recon, dan verifikasi identitas.",
        "elements": [
            "reconOverlay",
            "scanlineOverlay",
            "chromaticSplit",
            "elbowCallout",
            "lowerThird",
            "audioWaveform"
        ],
        "keywords": [
            "hud",
            "fingerprint",
            "scan",
            "code",
            "network",
            "widget",
            "cyber",
            "sidik jari",
            "verifikasi",
            "sistem"
        ]
    },
    "archive_print": {
        "desc": "Arsip koran, majalah, meja cahaya (light table), dan efek proyektor/filmstrip.",
        "elements": [
            "filmstripOverlay",
            "editorialReveal",
            "archiveGlitch",
            "inkCircle",
            "inkReveal",
            "lightLeak",
            "lumetriGrade"
        ],
        "keywords": [
            "newspaper",
            "magazine",
            "pulp",
            "light table",
            "retro tv",
            "photo",
            "parallax",
            "koran",
            "arsip",
            "sejarah"
        ]
    },
    "geo_voyage": {
        "desc": "Peta pelayaran/kampanye militer/medan 3D dengan panah sketsa, kompas kuningan, dan pin 3D.",
        "elements": [
            "mapPin3D",
            "sketchArrow",
            "brassCompass",
            "antiqueTelescope",
            "adminBorders",
            "riversLayer",
            "mapLegend",
            "flow"
        ],
        "keywords": [
            "globe",
            "map",
            "route",
            "war room",
            "terrain",
            "city",
            "peta",
            "rute",
            "perang",
            "wilayah",
            "ekspedisi"
        ]
    },
    "data_cinema": {
        "desc": "Visualisasi statistik sinematik: bar chart, waffle grid 1-dari-10, perbandingan versus, dan counter.",
        "elements": [
            "barChart",
            "waffleGrid",
            "splitScreen",
            "number",
            "markerCircle",
            "zones",
            "lensFlare"
        ],
        "keywords": [
            "chart",
            "graph",
            "timeline",
            "crowd",
            "statistic",
            "versus",
            "money",
            "domino",
            "data",
            "statistik",
            "ekonomi",
            "persen"
        ]
    },
    "cinematic_motion": {
        "desc": "Tipografi kinetik, kutipan dramatis, match-cut, shake, motion blur, dan atmosfer cuaca.",
        "elements": [
            "kinetic_quote",
            "matchCut",
            "cameraShake",
            "motionBlur",
            "volumetricClouds",
            "rainStorm",
            "netflixTitle",
            "quillInkwell",
            "deskProps"
        ],
        "keywords": [
            "quote",
            "title",
            "logo",
            "reveal",
            "loop",
            "astronaut",
            "puppet",
            "maze",
            "neural",
            "dna",
            "kutipan",
            "bab"
        ]
    }
}

def classify_cinema_archetype(text: str) -> str:
    """Pilih arketipe sinematik paling cocok berdasarkan teks narasi/prompt."""
    low = (text or "").lower()
    best_arch = "geo_voyage"
    best_score = 0
    for arch_name, cfg in ARCHETYPE_RECIPES.items():
        score = sum(1 for kw in cfg.get("keywords", []) if kw in low)
        if score > best_score:
            best_score = score
            best_arch = arch_name
    return best_arch

def get_archetype_elements(archetype: str) -> List[str]:
    """Kembalikan daftar nama elemen native Chronicle V4 untuk arketipe tertentu."""
    cfg = ARCHETYPE_RECIPES.get(archetype) or ARCHETYPE_RECIPES["geo_voyage"]
    return list(cfg["elements"])

@register_element(
    "cinemaShotArchetype",
    z_index=12,
    sfx="whoosh",
    doc="Meta-elemen arketipe sinematik V5 (otomatis mengaktifkan atmosfer & framing ala 4K Cinema Library di Colab).",
    schema={
        "archetype": "evidence_hero | detective_board | tactical_hud | archive_print | geo_voyage | data_cinema | cinematic_motion",
        "intensity": "intensitas efek sinematik 0.0 - 1.0 (default 0.75)",
    },
    replace=True,
    example={"t": 0.0, "until": 4.0, "archetype": "geo_voyage", "intensity": 0.75},
)
def draw_cinema_shot_archetype(R, ctx, it):
    # Meta-controller ringan: lapisan visual utama diekspansi oleh ElementOrchestrator
    t0, until = get_t(it), get_until(it, ctx.send)
    if env(ctx.t, t0, until, 0.2, 0.2) <= 0.0:
        return
