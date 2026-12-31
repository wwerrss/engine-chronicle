"""
maps/geo_resolver.py — Global Geographic Resolver (Universal Documentary Engine)
=================================================================================
Modul resolusi geografis terpusat yang menghubungkan nama tempat (dari naskah/SRT)
dengan koordinat (lon, lat, span_deg, iso_a3) secara global.

Fitur utama:
  - Indeks semua negara dunia dari Natural Earth GeoJSON
  - Gazetteer global: ibu kota, kota besar, selat, wilayah konflik, landmark
  - Cache geocoding lokal (LRU) agar tidak re-parse GeoJSON berulang kali
  - Fallback bertingkat: exact match → prefix match → fuzzy → default
  - API tunggal: resolve(query) → GeoResult(lon, lat, span_deg, iso_a3, label, kind)
"""

from __future__ import annotations
import logging

import json
import math
import os
import re
import time
import unicodedata
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Konstanta & Tipe
# ---------------------------------------------------------------------------
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)


@dataclass
class GeoResult:
    """Hasil resolusi geografis untuk satu nama tempat."""
    lon: float          # Longitude pusat (derajat)
    lat: float          # Latitude pusat (derajat)
    span_deg: float     # Lebar bounding box kamera (derajat; makin besar = zoom out)
    iso_a3: str         # Kode ISO 3166-1 alpha-3 negara (atau "" jika bukan negara)
    label: str          # Label tampilan (mis. "PARIS // FRANCE")
    kind: str           # Kategori: country | capital | city | strait | region | conflict | landmark | bloc
    source: str = ""    # Sumber data: "gazetteer" | "geojson" | "fuzzy" | "bloc" | "nominatim" | "default"
    confidence: float = 1.0  # 0.0–1.0
    highlight_isos: List[str] = field(default_factory=list)

    # Konversi ke format cam.from / cam.to yang kompatibel dengan scene.json
    def to_cam_from(self) -> List[float]:
        return [round(self.lon, 3), round(self.lat, 3), round(self.span_deg, 2)]

    def to_cam_to(self, zoom_ratio: float = 0.6) -> List[float]:
        """Zoom in sedikit saat cam.to dibandingkan cam.from."""
        return [round(self.lon, 3), round(self.lat, 3), round(self.span_deg * zoom_ratio, 2)]


# ---------------------------------------------------------------------------
# Gazetteer Global Bawaan (Offline) — Negara, Ibu Kota, Selat, Konflik
# ---------------------------------------------------------------------------
# Format: (keyword_lowercase, lon, lat, span_deg, iso_a3, label, kind)
_GLOBAL_GAZETTEER: List[Tuple[str, float, float, float, str, str, str]] = [
    # ── ASIA TENGGARA ─────────────────────────────────────────────────────
    ("indonesia",       113.5,  -2.0,  80.0, "IDN", "INDONESIA // ARCHIPELAGO",        "country"),
    ("nusantara",       113.5,  -2.0,  70.0, "IDN", "NUSANTARA // IDN",                "region"),
    ("jakarta",         106.845,-6.208,  8.0, "IDN", "JAKARTA // INDONESIA",            "capital"),
    ("surabaya",        112.752,-7.257,  6.0, "IDN", "SURABAYA // IDN",                 "city"),
    ("papua",           138.0,  -4.5,  25.0, "IDN", "PAPUA // IDN",                    "region"),
    ("kalimantan",      114.0,  -1.0,  22.0, "IDN", "KALIMANTAN // IDN",               "region"),
    ("sulawesi",        121.5,  -2.0,  18.0, "IDN", "SULAWESI // IDN",                 "region"),
    ("sumatera",        102.0,   0.5,  18.0, "IDN", "SUMATERA // IDN",                 "region"),
    ("selat malaka",    101.2,   2.2,  10.0, "SGP", "SELAT MALAKA // CHOKEPOINT",      "strait"),
    ("malacca",         101.2,   2.2,  10.0, "SGP", "STRAIT OF MALACCA // CHOKEPOINT", "strait"),
    ("malaka",          101.2,   2.2,  10.0, "SGP", "SELAT MALAKA // CHOKEPOINT",      "strait"),
    ("singapura",       103.819, 1.352,  5.0, "SGP", "SINGAPURA // HUB LOGISTIK",      "capital"),
    ("singapore",       103.819, 1.352,  5.0, "SGP", "SINGAPORE // HUB LOGISTICS",     "capital"),
    ("malaysia",        109.7,   3.9,  22.0, "MYS", "MALAYSIA // ASIA TENGGARA",       "country"),
    ("kuala lumpur",    101.686, 3.139,  7.0, "MYS", "KUALA LUMPUR // MALAYSIA",       "capital"),
    ("vietnam",         108.0,  16.0,  22.0, "VNM", "VIETNAM // ASIA TENGGARA",        "country"),
    ("filipina",        122.0,  13.0,  22.0, "PHL", "FILIPINA // ASIA TENGGARA",       "country"),
    ("philippines",     122.0,  13.0,  22.0, "PHL", "PHILIPPINES // SOUTHEAST ASIA",   "country"),
    ("thailand",         99.0,  15.0,  22.0, "THA", "THAILAND // ASIA TENGGARA",       "country"),
    ("myanmar",          96.0,  19.0,  22.0, "MMR", "MYANMAR // ASIA TENGGARA",        "country"),
    ("laut china selatan", 114.0, 15.0, 25.0, "",  "LAUT CHINA SELATAN // SENGKETA",  "conflict"),
    ("south china sea",  114.0, 15.0,  25.0, "",   "SOUTH CHINA SEA // DISPUTED",     "conflict"),

    # ── ASIA TIMUR ────────────────────────────────────────────────────────
    ("china",           105.0,  35.0,  65.0, "CHN", "CHINA // ASIA TIMUR",             "country"),
    ("tiongkok",        105.0,  35.0,  65.0, "CHN", "TIONGKOK // ASIA TIMUR",          "country"),
    ("beijing",         116.407,39.904,  9.0, "CHN", "BEIJING // TIONGKOK",            "capital"),
    ("shanghai",        121.473,31.230,  7.0, "CHN", "SHANGHAI // TIONGKOK",           "city"),
    ("taiwan",          121.0,  23.7,  10.0, "TWN", "TAIWAN // ASIA TIMUR",            "country"),
    ("taipei",          121.597,25.106,  5.0, "TWN", "TAIPEI // TAIWAN",               "capital"),
    ("selat taiwan",    120.0,  24.0,   8.0, "",   "SELAT TAIWAN // CHOKEPOINT",       "strait"),
    ("taiwan strait",   120.0,  24.0,   8.0, "",   "TAIWAN STRAIT // CHOKEPOINT",     "strait"),
    ("semikonduktor",   121.0,  23.7,  10.0, "TWN", "TAIWAN // SEMIKONDUKTOR GLOBAL",  "landmark"),
    ("semiconductor",   121.0,  23.7,  10.0, "TWN", "TAIWAN // GLOBAL SEMICONDUCTOR",  "landmark"),
    ("tsmc",            120.9,  24.8,   8.0, "TWN", "HSINCHU // TSMC CAMPUS",          "landmark"),
    ("jepang",          138.0,  36.0,  25.0, "JPN", "JEPANG // ASIA TIMUR",            "country"),
    ("japan",           138.0,  36.0,  25.0, "JPN", "JAPAN // EAST ASIA",              "country"),
    ("tokyo",           139.69, 35.69,  7.0, "JPN", "TOKYO // JEPANG",                 "capital"),
    ("korea",           127.5,  37.0,  12.0, "KOR", "KOREA // ASIA TIMUR",             "country"),
    ("seoul",           126.978,37.566,  7.0, "KOR", "SEOUL // KOREA SELATAN",         "capital"),
    ("pyongyang",       125.738,39.019,  6.0, "PRK", "PYONGYANG // KOREA UTARA",       "capital"),

    # ── ASIA SELATAN ──────────────────────────────────────────────────────
    ("india",            80.0,  21.0,  60.0, "IND", "INDIA // ASIA SELATAN",           "country"),
    ("new delhi",        77.209,28.614,  8.0, "IND", "NEW DELHI // INDIA",             "capital"),
    ("mumbai",           72.878,19.076,  7.0, "IND", "MUMBAI // INDIA",                "city"),
    ("pakistan",         70.0,  30.0,  30.0, "PAK", "PAKISTAN // ASIA SELATAN",        "country"),
    ("afghanistan",      67.5,  34.0,  28.0, "AFG", "AFGHANISTAN // ASIA TENGAH",      "country"),
    ("bangladesh",       90.4,  23.7,  12.0, "BGD", "BANGLADESH // ASIA SELATAN",      "country"),

    # ── ASIA TENGAH & TIMUR TENGAH ────────────────────────────────────────
    ("selat hormuz",     56.25, 26.57,  8.0, "OMN", "SELAT HORMUZ // CHOKEPOINT",      "strait"),
    ("hormuz",           56.25, 26.57,  8.0, "OMN", "HORMUZ STRAIT // CHOKEPOINT",     "strait"),
    ("iran",             53.0,  33.0,  30.0, "IRN", "IRAN // TIMUR TENGAH",            "country"),
    ("teheran",          51.389,35.689,  7.0, "IRN", "TEHERAN // IRAN",                "capital"),
    ("arab saudi",       45.0,  24.0,  32.0, "SAU", "ARAB SAUDI // TIMUR TENGAH",      "country"),
    ("saudi arabia",     45.0,  24.0,  32.0, "SAU", "SAUDI ARABIA // MIDDLE EAST",     "country"),
    ("riyadh",           46.738,24.688,  7.0, "SAU", "RIYADH // ARAB SAUDI",           "capital"),
    ("irak",             43.5,  33.0,  18.0, "IRQ", "IRAK // TIMUR TENGAH",            "country"),
    ("iraq",             43.5,  33.0,  18.0, "IRQ", "IRAQ // MIDDLE EAST",             "country"),
    ("suriah",           38.0,  35.0,  15.0, "SYR", "SURIAH // TIMUR TENGAH",          "conflict"),
    ("israel",           34.9,  31.5,   7.0, "ISR", "ISRAEL // TIMUR TENGAH",          "country"),
    ("palestina",        35.3,  31.9,   5.0, "PSE", "PALESTINA // KONFLIK",            "conflict"),
    ("gaza",             34.44, 31.5,   2.5, "PSE", "GAZA // ZONA KONFLIK",            "conflict"),
    ("yaman",            48.5,  15.5,  18.0, "YEM", "YAMAN // TIMUR TENGAH",           "conflict"),
    ("bab el-mandeb",    43.33, 12.58,  8.0, "YEM", "BAB EL-MANDEB // CHOKEPOINT",     "strait"),
    ("bab al-mandab",    43.33, 12.58,  8.0, "YEM", "BAB AL-MANDAB // CHOKEPOINT",     "strait"),
    ("turki",            35.0,  39.0,  25.0, "TUR", "TURKI // EROPA-ASIA",             "country"),
    ("turkey",           35.0,  39.0,  25.0, "TUR", "TURKEY // EUROPE-ASIA",           "country"),
    ("ankara",           32.863,39.919,  7.0, "TUR", "ANKARA // TURKI",                "capital"),
    ("istanbul",         28.979,41.013,  6.0, "TUR", "ISTANBUL // TURKI",              "city"),
    ("oman",             57.0,  23.0,  18.0, "OMN", "OMAN // TIMUR TENGAH",            "country"),
    ("uni emirat arab",  54.0,  24.5,   9.0, "ARE", "UEA // TIMUR TENGAH",             "country"),
    ("dubai",            55.296,25.276,  5.0, "ARE", "DUBAI // UEA",                   "city"),
    ("qatar",            51.2,  25.3,   5.0, "QAT", "QATAR // TIMUR TENGAH",           "country"),

    # ── EROPA ─────────────────────────────────────────────────────────────
    ("eropa",             10.0,  51.0,  55.0, "",   "EROPA // KAWASAN BARAT",           "region"),
    ("europe",            10.0,  51.0,  55.0, "",   "EUROPE // WESTERN BLOC",           "region"),
    ("uni eropa",         10.0,  52.0,  50.0, "",   "UNI EROPA // NATO BLOC",           "region"),
    ("european union",    10.0,  52.0,  50.0, "",   "EUROPEAN UNION // NATO BLOC",      "region"),
    ("nato",              10.0,  52.0,  55.0, "",   "NATO // ALIANSI PERTAHANAN",        "region"),
    ("rusia",             95.0,  60.0,  90.0, "RUS", "RUSIA // EURASIA",                "country"),
    ("russia",            95.0,  60.0,  90.0, "RUS", "RUSSIA // EURASIA",               "country"),
    ("moskow",            37.618,55.751,  8.0, "RUS", "MOSKOW // RUSIA",                "capital"),
    ("moscow",            37.618,55.751,  8.0, "RUS", "MOSCOW // RUSSIA",               "capital"),
    ("ukraina",           32.0,  49.0,  18.0, "UKR", "UKRAINA // EROPA TIMUR",          "conflict"),
    ("ukraine",           32.0,  49.0,  18.0, "UKR", "UKRAINE // EASTERN EUROPE",       "conflict"),
    ("kyiv",              30.523,50.450,  7.0, "UKR", "KYIV // UKRAINA",                "capital"),
    ("inggris",           -2.0,  53.0,  12.0, "GBR", "INGGRIS // EROPA BARAT",         "country"),
    ("uk",                -2.0,  53.0,  12.0, "GBR", "UNITED KINGDOM // EUROPE",       "country"),
    ("london",            -0.128,51.507,  5.0, "GBR", "LONDON // INGGRIS",              "capital"),
    ("prancis",            2.5,  47.0,  15.0, "FRA", "PRANCIS // EROPA BARAT",          "country"),
    ("france",             2.5,  47.0,  15.0, "FRA", "FRANCE // WESTERN EUROPE",        "country"),
    ("paris",              2.349,48.864,  5.0, "FRA", "PARIS // PRANCIS",               "capital"),
    ("jerman",            10.0,  51.5,  15.0, "DEU", "JERMAN // EROPA BARAT",           "country"),
    ("germany",           10.0,  51.5,  15.0, "DEU", "GERMANY // WESTERN EUROPE",       "country"),
    ("berlin",            13.405,52.520,  6.0, "DEU", "BERLIN // JERMAN",               "capital"),
    ("italia",            12.5,  42.5,  15.0, "ITA", "ITALIA // EROPA SELATAN",         "country"),
    ("italy",             12.5,  42.5,  15.0, "ITA", "ITALY // SOUTHERN EUROPE",        "country"),
    ("roma",              12.496,41.902,  5.0, "ITA", "ROMA // ITALIA",                 "capital"),
    ("spanyol",           -3.5,  40.0,  18.0, "ESP", "SPANYOL // EROPA SELATAN",        "country"),
    ("spain",             -3.5,  40.0,  18.0, "ESP", "SPAIN // SOUTHERN EUROPE",        "country"),
    ("madrid",            -3.703,40.416,  5.0, "ESP", "MADRID // SPANYOL",              "capital"),
    ("polandia",          19.5,  52.0,  12.0, "POL", "POLANDIA // EROPA TIMUR",         "country"),
    ("poland",            19.5,  52.0,  12.0, "POL", "POLAND // EASTERN EUROPE",        "country"),
    ("swedia",            18.0,  63.0,  18.0, "SWE", "SWEDIA // SKANDINAVIA",           "country"),
    ("norway",             8.0,  64.0,  18.0, "NOR", "NORWAY // SCANDINAVIA",           "country"),
    ("swiss",              8.2,  46.8,   7.0, "CHE", "SWISS // EROPA TENGAH",           "country"),
    ("switzerland",        8.2,  46.8,   7.0, "CHE", "SWITZERLAND // CENTRAL EUROPE",   "country"),
    ("zurich",             8.541,47.376,  3.0, "CHE", "ZURICH // SWISS",                "city"),
    ("terusan suez",      32.34, 30.58,  8.0, "EGY", "TERUSAN SUEZ // CHOKEPOINT",      "strait"),
    ("suez",              32.34, 30.58,  8.0, "EGY", "SUEZ CANAL // CHOKEPOINT",        "strait"),

    # ── EROPA TENGAH (Perang Dingin) ──────────────────────────────────────
    ("perang dingin",      8.0,  52.0,  60.0, "",   "PERANG DINGIN // NATO vs WARSAWA",  "conflict"),
    ("cold war",           8.0,  52.0,  60.0, "",   "COLD WAR // NATO vs WARSAW PACT",   "conflict"),
    ("berlin wall",       13.38, 52.51,  4.0, "DEU", "BERLIN WALL // 1961-1989",         "landmark"),
    ("tembok berlin",     13.38, 52.51,  4.0, "DEU", "TEMBOK BERLIN // 1961-1989",       "landmark"),
    ("kuba",             -79.0,  22.0,   9.0, "CUB", "KUBA // KARIBIA",                  "country"),
    ("cuba",             -79.0,  22.0,   9.0, "CUB", "CUBA // CARIBBEAN",                "country"),

    # ── BENUA AMERIKA ─────────────────────────────────────────────────────
    ("amerika serikat",  -98.5,  39.5,  65.0, "USA", "AMERIKA SERIKAT // NATO",          "country"),
    ("usa",              -98.5,  39.5,  65.0, "USA", "USA // WESTERN BLOC",              "country"),
    ("united states",    -98.5,  39.5,  65.0, "USA", "UNITED STATES // NATO",            "country"),
    ("washington",       -77.036,38.907,  6.0, "USA", "WASHINGTON D.C. // USA",          "capital"),
    ("new york",         -74.006,40.712,  5.0, "USA", "NEW YORK // USA",                 "city"),
    ("silicon valley",  -122.0,  37.4,   5.0, "USA", "SILICON VALLEY // USA",            "landmark"),
    ("terusan panama",   -79.68,  9.08,   6.0, "PAN", "TERUSAN PANAMA // CHOKEPOINT",    "strait"),
    ("panama canal",     -79.68,  9.08,   6.0, "PAN", "PANAMA CANAL // CHOKEPOINT",      "strait"),
    ("brazil",           -52.0, -15.0,  60.0, "BRA", "BRAZIL // AMERICA SELATAN",        "country"),
    ("brasil",           -52.0, -15.0,  60.0, "BRA", "BRASIL // AMERICA SELATAN",        "country"),
    ("brasilia",         -47.93,-15.78,   7.0, "BRA", "BRASILIA // BRASIL",              "capital"),
    ("kanada",           -95.0,  60.0,  90.0, "CAN", "KANADA // AMERICA UTARA",          "country"),
    ("canada",           -95.0,  60.0,  90.0, "CAN", "CANADA // NORTH AMERICA",          "country"),
    ("meksiko",         -102.0,  24.0,  30.0, "MEX", "MEKSIKO // AMERICA UTARA",         "country"),
    ("mexico",          -102.0,  24.0,  30.0, "MEX", "MEXICO // NORTH AMERICA",          "country"),

    # ── AFRIKA ────────────────────────────────────────────────────────────
    ("afrika",            25.0,   5.0,  80.0, "",   "AFRIKA // BENUA HITAM",             "region"),
    ("africa",            25.0,   5.0,  80.0, "",   "AFRICA // GLOBAL SOUTH",            "region"),
    ("mesir",             30.0,  27.0,  25.0, "EGY", "MESIR // AFRIKA UTARA",            "country"),
    ("egypt",             30.0,  27.0,  25.0, "EGY", "EGYPT // NORTH AFRICA",            "country"),
    ("kairo",             31.235,30.045,  7.0, "EGY", "KAIRO // MESIR",                  "capital"),
    ("nigeria",            8.5,   9.0,  22.0, "NGA", "NIGERIA // AFRIKA BARAT",          "country"),
    ("africa selatan",    25.0, -29.0,  25.0, "ZAF", "AFRIKA SELATAN",                   "country"),
    ("south africa",      25.0, -29.0,  25.0, "ZAF", "SOUTH AFRICA",                     "country"),
    ("ethiopia",          40.0,   8.5,  22.0, "ETH", "ETHIOPIA // TANDUK AFRIKA",        "country"),
    ("somalia",           46.0,   6.5,  18.0, "SOM", "SOMALIA // KONFLIK",               "conflict"),
    ("tanduk afrika",     46.0,   8.0,  20.0, "",   "TANDUK AFRIKA // PIRACY ZONE",      "conflict"),
    ("horn of africa",    46.0,   8.0,  20.0, "",   "HORN OF AFRICA // PIRACY ZONE",     "conflict"),

    # ── GLOBAL / PERSPEKTIF LEBAR ─────────────────────────────────────────
    ("global",             0.0,   0.0, 180.0, "",   "PERSPEKTIF GLOBAL",                 "region"),
    ("dunia",              0.0,   0.0, 180.0, "",   "PERSPEKTIF GLOBAL",                 "region"),
    ("world",              0.0,   0.0, 180.0, "",   "GLOBAL PERSPECTIVE",                "region"),
    ("bumi",               0.0,   0.0, 180.0, "",   "BUMI // PERSPEKTIF GLOBAL",         "region"),
    ("earth",              0.0,   0.0, 180.0, "",   "EARTH // GLOBAL PERSPECTIVE",       "region"),
    ("arktik",             0.0,  85.0,  40.0, "",   "ARKTIK // ZONA MENCAIR",            "region"),
    ("arctic",             0.0,  85.0,  40.0, "",   "ARCTIC // MELTING ZONE",            "region"),
    ("antartika",          0.0, -90.0,  40.0, "",   "ANTARTIKA // KUTUB SELATAN",        "region"),
    ("antartica",          0.0, -90.0,  40.0, "",   "ANTARCTICA // SOUTH POLE",          "region"),
    ("jalur sutra",       80.0,  38.0,  70.0, "",   "JALUR SUTRA // BELT AND ROAD",      "landmark"),
    ("silk road",         80.0,  38.0,  70.0, "",   "SILK ROAD // BELT AND ROAD",        "landmark"),
    ("belt and road",     80.0,  38.0,  70.0, "",   "BELT AND ROAD // BRI INITIATIVE",   "landmark"),
    ("bri",               80.0,  38.0,  70.0, "",   "BELT AND ROAD INITIATIVE // CHN",   "landmark"),

    # ── JALUR PERDAGANGAN ─────────────────────────────────────────────────
    ("rotterdam",          4.477,51.924,  5.0, "NLD", "ROTTERDAM // PELABUHAN EROPA",    "city"),
    ("dubai port",        55.0,  25.2,   5.0, "ARE", "PORT OF DUBAI // HUB GLOBAL",     "landmark"),
    ("pelabuhan tanjung priok", 106.88,-6.10,  5.0, "IDN", "TANJUNG PRIOK // IDN",      "landmark"),
    ("tanjung priok",    106.88, -6.10,   5.0, "IDN", "TANJUNG PRIOK // JAKARTA",       "landmark"),
    ("port klang",       101.39,  3.00,   5.0, "MYS", "PORT KLANG // MALAYSIA",          "landmark"),
]

# ---------------------------------------------------------------------------
# Normalisasi Teks
# ---------------------------------------------------------------------------

def _normalize_query(text: str) -> str:
    """Lowercase, strip diakritik opsional, hapus tanda baca berlebih."""
    text = str(text or "").strip().lower()
    # Hapus diakritik Unicode (mis. é→e, ü→u)
    nfkd = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in nfkd if not unicodedata.combining(c))
    # Normalisasi spasi
    text = re.sub(r"\s+", " ", text)
    return text


# ---------------------------------------------------------------------------
# Memuat Negara dari GeoJSON (Natural Earth)
# ---------------------------------------------------------------------------

def _find_geojson_path() -> Optional[str]:
    """Cari file GeoJSON Natural Earth di kandidat lokasi."""
    candidates = [
        os.path.join(_ROOT, "assets", "earth", "ne_50m_admin_0_countries.geojson"),
        os.path.join(_ROOT, "ne_50m_admin_0_countries.geojson"),
        os.path.join(_ROOT, "assets", "earth", "ne_110m_countries.geojson"),
        os.path.join(_ROOT, "assets", "earth", "ne_110m_admin_0_countries.geojson"),
    ]
    for c in candidates:
        if os.path.isfile(c):
            return c
    # Gunakan resolve_geojson_path dari earth_assets jika tersedia
    try:
        from maps.earth_assets import resolve_geojson_path
        p = resolve_geojson_path()
        if os.path.isfile(p):
            return p
    except Exception as _exc:
        logger.warning("[_find_geojson_path] gagal memuat modul opsional (maps.earth_assets): %s", _exc)
        pass
    return None


def _bbox_of_rings(rings: List[List[Tuple[float, float]]]) -> Tuple[float, float, float, float]:
    """Hitung bounding box (lon_min, lat_min, lon_max, lat_max) dari ring poligon."""
    all_lons = [pt[0] for ring in rings for pt in ring]
    all_lats = [pt[1] for ring in rings for pt in ring]
    if not all_lons:
        return (0.0, 0.0, 0.0, 0.0)
    return min(all_lons), min(all_lats), max(all_lons), max(all_lats)


@lru_cache(maxsize=1)
def _load_geojson_index() -> List[Dict[str, Any]]:
    """
    Muat dan cache indeks negara dari GeoJSON Natural Earth.
    Setiap entri: {name, iso, lon, lat, span_deg, keywords}
    """
    gj_path = _find_geojson_path()
    if not gj_path:
        return []
    index: List[Dict[str, Any]] = []
    try:
        with open(gj_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        for feat in data.get("features", []):
            props = feat.get("properties") or {}
            name = str(props.get("ADMIN") or props.get("NAME") or props.get("name") or "").strip()
            iso = str(props.get("ISO_A3") or props.get("ADM0_A3") or "").strip().upper()
            if not name:
                continue
            geom = feat.get("geometry") or {}
            rings: List[List[Tuple[float, float]]] = []
            if geom.get("type") == "Polygon":
                for ring in geom.get("coordinates", []):
                    rings.append([(float(p[0]), float(p[1])) for p in ring if len(p) >= 2])
            elif geom.get("type") == "MultiPolygon":
                for poly in geom.get("coordinates", []):
                    for ring in poly:
                        rings.append([(float(p[0]), float(p[1])) for p in ring if len(p) >= 2])
            if not rings:
                continue
            lon_min, lat_min, lon_max, lat_max = _bbox_of_rings(rings)
            clon = (lon_min + lon_max) / 2.0
            clat = (lat_min + lat_max) / 2.0
            # Span berdasarkan diagonal bounding box, min 4°
            span = max(4.0, math.hypot(lon_max - lon_min, lat_max - lat_min) * 1.3)
            # Build keyword set: nama lengkap + tiap kata >= 3 karakter
            kws = {_normalize_query(name), iso.lower()}
            for word in _normalize_query(name).split():
                if len(word) >= 3:
                    kws.add(word)
            index.append({
                "name": name,
                "iso": iso,
                "lon": round(clon, 3),
                "lat": round(clat, 3),
                "span_deg": round(span, 1),
                "keywords": kws,
                "label": f"{name.upper()} // {iso}",
            })
    except Exception as _exc:
        logger.warning("[_load_geojson_index] gagal memproses data JSON: %s", _exc)
        pass
    return index


# ---------------------------------------------------------------------------
# Cache Resolusi (LRU + Dict untuk keperluan serialisasi)
# ---------------------------------------------------------------------------
_RESOLVE_CACHE: Dict[str, GeoResult] = {}


def _search_gazetteer(query_norm: str) -> Optional[GeoResult]:
    """
    Cari query di gazetteer bawaan.
    - Exact match atau query sebagai substring keyword → langsung cocok
    - Keyword sebagai substring query: wajib match pada batas kata (whole-word)
      untuk keyword pendek (<= 4 karakter) agar 'usa' tidak salah cocok di 'terusan'
    """
    best: Optional[GeoResult] = None
    best_len = 0
    for kw, lon, lat, span, iso, label, kind in _GLOBAL_GAZETTEER:
        if kw == query_norm:
            return GeoResult(lon=lon, lat=lat, span_deg=span, iso_a3=iso,
                             label=label, kind=kind, source="gazetteer", confidence=1.0)
        if query_norm in kw:
            # Query lebih pendek dari keyword — exact match sudah ditangani atas
            if len(kw) > best_len:
                best_len = len(kw)
                best = GeoResult(lon=lon, lat=lat, span_deg=span, iso_a3=iso,
                                 label=label, kind=kind, source="gazetteer", confidence=0.9)
        elif kw in query_norm:
            # Keyword lebih pendek dari query
            if len(kw) <= 4:
                # Keyword pendek wajib whole-word match
                if re.search(r"\b" + re.escape(kw) + r"\b", query_norm):
                    if len(kw) > best_len:
                        best_len = len(kw)
                        best = GeoResult(lon=lon, lat=lat, span_deg=span, iso_a3=iso,
                                         label=label, kind=kind, source="gazetteer", confidence=1.0)
            else:
                if len(kw) > best_len:
                    best_len = len(kw)
                    best = GeoResult(lon=lon, lat=lat, span_deg=span, iso_a3=iso,
                                     label=label, kind=kind, source="gazetteer", confidence=1.0)
    return best


def _search_geojson(query_norm: str) -> Optional[GeoResult]:
    """Cari query di indeks GeoJSON Natural Earth."""
    idx = _load_geojson_index()
    # Exact name match dulu
    for entry in idx:
        if _normalize_query(entry["name"]) == query_norm:
            return GeoResult(
                lon=entry["lon"], lat=entry["lat"], span_deg=entry["span_deg"],
                iso_a3=entry["iso"], label=entry["label"], kind="country",
                source="geojson", confidence=1.0,
            )
    # Substring / keyword match
    best: Optional[Dict[str, Any]] = None
    best_score = 0.0
    words = set(query_norm.split())
    for entry in idx:
        common = len(words & entry["keywords"])
        if common > 0:
            score = common / max(len(words), 1)
            if score > best_score:
                best_score = score
                best = entry
    if best and best_score >= 0.5:
        return GeoResult(
            lon=best["lon"], lat=best["lat"], span_deg=best["span_deg"],
            iso_a3=best["iso"], label=best["label"], kind="country",
            source="geojson", confidence=best_score,
        )
    return None


def _fuzzy_search(query_norm: str) -> Optional[GeoResult]:
    """
    Fuzzy fallback: cari substring di gazetteer yang paling panjang kecocokannya.
    Berguna untuk input seperti "di perairan selat malaka" atau "krisis semikonduktor taiwan".
    """
    best_match: Optional[GeoResult] = None
    best_len = 0
    for kw, lon, lat, span, iso, label, kind in _GLOBAL_GAZETTEER:
        if kw in query_norm and len(kw) > best_len:
            best_len = len(kw)
            best_match = GeoResult(lon=lon, lat=lat, span_deg=span, iso_a3=iso,
                                   label=label, kind=kind, source="fuzzy",
                                   confidence=0.7)
    if best_match:
        return best_match
    # Coba word-level fuzzy pada GeoJSON index
    return _search_geojson(query_norm)


# ---------------------------------------------------------------------------
# API Publik
# ---------------------------------------------------------------------------

DEFAULT_GEO = GeoResult(
    lon=0.0, lat=20.0, span_deg=120.0, iso_a3="",
    label="GLOBAL // PERSPEKTIF DUNIA", kind="region",
    source="default", confidence=0.0,
)


def resolve(
    query: str,
    fallback: Optional[GeoResult] = None,
) -> GeoResult:
    """
    Resolusi nama tempat → GeoResult dengan koordinat kamera.

    Urutan pencarian:
      1. Cache lokal (O(1) lookup)
      2. Gazetteer bawaan (exact & substring)
      3. Indeks GeoJSON Natural Earth (keyword match)
      4. Fuzzy match (substring terpanjang)
      5. Fallback yang diberikan pemanggil / DEFAULT_GEO

    Args:
        query:    Nama tempat / frasa naskah (mis. "krisis di Taiwan")
        fallback: GeoResult alternatif jika tidak ditemukan (opsional)

    Returns:
        GeoResult dengan koordinat, label, dan metadata resolusi
    """
    if not query or not str(query).strip():
        return fallback or DEFAULT_GEO

    q = _normalize_query(query)

    # 1. Cache
    if q in _RESOLVE_CACHE:
        return _RESOLVE_CACHE[q]

    # 2. Gazetteer exact
    result = _search_gazetteer(q)

    # 3. GeoJSON (jika tidak ketemu di gazetteer)
    if result is None:
        result = _search_geojson(q)

    # 4. Fuzzy
    if result is None:
        result = _fuzzy_search(q)

    # 5. Fallback
    if result is None:
        result = fallback or DEFAULT_GEO

    # Simpan ke cache (maks 2048 entri agar tidak unbounded)
    if len(_RESOLVE_CACHE) < 2048:
        _RESOLVE_CACHE[q] = result

    return result


def resolve_many(queries: List[str]) -> List[GeoResult]:
    """Resolusi daftar nama tempat sekaligus. Urutan output sama dengan input."""
    return [resolve(q) for q in queries]


def resolve_script(text: str) -> List[GeoResult]:
    """
    Scan teks naskah/SRT dan ekstrak semua nama tempat yang dikenali.
    Mengembalikan daftar GeoResult unik berdasarkan label (deduplicated).
    """
    # Tokenisasi menjadi n-gram (1–4 kata) lalu coba resolve masing-masing
    words = text.lower().split()
    seen_labels: set = set()
    results: List[GeoResult] = []
    for n in (4, 3, 2, 1):  # coba frasa panjang dulu
        for i in range(len(words) - n + 1):
            phrase = " ".join(words[i:i + n])
            r = _search_gazetteer(_normalize_query(phrase))
            if r and r.label not in seen_labels and r.source != "default":
                seen_labels.add(r.label)
                results.append(r)
    return results


def clear_cache() -> None:
    """Kosongkan resolve cache (berguna saat testing atau proyek berganti)."""
    _RESOLVE_CACHE.clear()
    _load_geojson_index.cache_clear()


# ---------------------------------------------------------------------------
# 2. BLOK GEOPOLITIK & KAWASAN HISTORIS MULTI-NEGARA
# ---------------------------------------------------------------------------
_GEOPOLITICAL_BLOCS: Dict[str, Dict[str, Any]] = {
    "nato": {
        "lon": -15.0, "lat": 48.0, "span_deg": 95.0,
        "label": "NATO // ALIANSI ATLANTIK UTARA",
        "isos": [
            "USA", "CAN", "GBR", "FRA", "DEU", "ITA", "ESP", "PRT", "POL",
            "NLD", "BEL", "NOR", "DNK", "TUR", "GRC", "CZE", "HUN", "ROU",
            "BGR", "SWE", "FIN", "EST", "LVA", "LTU", "SVK", "SVN", "HRV",
        ],
    },
    "asean": {
        "lon": 110.0, "lat": 5.0, "span_deg": 45.0,
        "label": "ASEAN // ASIA TENGGARA",
        "isos": ["IDN", "MYS", "SGP", "THA", "VNM", "PHL", "BRN", "KHM", "LAO", "MMR"],
    },
    "uni eropa": {
        "lon": 12.0, "lat": 50.0, "span_deg": 45.0,
        "label": "UNI EROPA // EUROPEAN UNION",
        "isos": [
            "FRA", "DEU", "ITA", "ESP", "PRT", "POL", "NLD", "BEL", "AUT",
            "SWE", "FIN", "DNK", "IRL", "GRC", "CZE", "ROU", "HUN", "BGR",
            "SVK", "HRV", "LTU", "SVN", "LVA", "EST", "CYP", "LUX", "MLT",
        ],
    },
    "eu": {
        "lon": 12.0, "lat": 50.0, "span_deg": 45.0,
        "label": "EUROPEAN UNION // EU BLOC",
        "isos": [
            "FRA", "DEU", "ITA", "ESP", "PRT", "POL", "NLD", "BEL", "AUT",
            "SWE", "FIN", "DNK", "IRL", "GRC", "CZE", "ROU", "HUN", "BGR",
            "SVK", "HRV", "LTU", "SVN", "LVA", "EST", "CYP", "LUX", "MLT",
        ],
    },
    "brics": {
        "lon": 55.0, "lat": 18.0, "span_deg": 140.0,
        "label": "BRICS // GLOBAL SOUTH BLOC",
        "isos": ["BRA", "RUS", "IND", "CHN", "ZAF", "EGY", "ETH", "IRN", "ARE"],
    },
    "jalur sutra": {
        "lon": 75.0, "lat": 36.0, "span_deg": 85.0,
        "label": "JALUR SUTRA // BELT AND ROAD",
        "isos": ["CHN", "KAZ", "UZB", "PAK", "IRN", "TUR", "IDN", "EGY", "GRC", "ITA"],
    },
    "belt and road": {
        "lon": 75.0, "lat": 36.0, "span_deg": 85.0,
        "label": "BELT AND ROAD INITIATIVE // BRI",
        "isos": ["CHN", "KAZ", "UZB", "PAK", "IRN", "TUR", "IDN", "EGY", "GRC", "ITA"],
    },
    "cincin api pasifik": {
        "lon": 145.0, "lat": 10.0, "span_deg": 125.0,
        "label": "CINCIN API PASIFIK // RING OF FIRE",
        "isos": ["IDN", "PHL", "JPN", "PNG", "NZL", "CHL", "PER", "MEX", "USA", "RUS"],
    },
    "ring of fire": {
        "lon": 145.0, "lat": 10.0, "span_deg": 125.0,
        "label": "PACIFIC RING OF FIRE",
        "isos": ["IDN", "PHL", "JPN", "PNG", "NZL", "CHL", "PER", "MEX", "USA", "RUS"],
    },
}

_COUNTRY_CAPITALS: Dict[str, str] = {
    "IDN": "jakarta", "SGP": "singapura", "MYS": "kuala lumpur", "CHN": "beijing",
    "TWN": "taipei", "JPN": "tokyo", "KOR": "seoul", "PRK": "pyongyang",
    "IND": "new delhi", "IRN": "teheran", "SAU": "riyadh", "TUR": "ankara",
    "RUS": "moskow", "UKR": "kyiv", "GBR": "london", "FRA": "paris",
    "DEU": "berlin", "ITA": "roma", "ESP": "madrid", "USA": "washington",
    "BRA": "brasilia", "EGY": "kairo",
}

_PRONOUN_CAPITAL_RE = re.compile(
    r"\b(?:ibu\s*kotanya|ibu\s*kota\s+tersebut|the\s+capital|its\s+capital)\b", re.IGNORECASE
)
_PRONOUN_REGION_RE = re.compile(
    r"\b(?:wilayah\s+itu|wilayah\s+tersebut|perbatasan\s+tersebut|negara\s+itu|negara\s+tersebut|"
    r"kawasan\s+itu|daerah\s+itu|that\s+region|that\s+border|the\s+country|there)\b",
    re.IGNORECASE,
)


def resolve_bloc(query: str) -> Optional[GeoResult]:
    """Resolusi blok geopolitik / kawasan historis multi-negara."""
    qn = _normalize_query(query)
    for key, info in _GEOPOLITICAL_BLOCS.items():
        if len(key) <= 4:
            hit = bool(re.search(r"\b" + re.escape(key) + r"\b", qn))
        else:
            hit = key in qn
        if hit:
            return GeoResult(
                lon=float(info["lon"]),
                lat=float(info["lat"]),
                span_deg=float(info["span_deg"]),
                iso_a3=info["isos"][0] if info["isos"] else "",
                label=str(info["label"]),
                kind="bloc",
                source="bloc",
                confidence=0.95,
                highlight_isos=list(info["isos"]),
            )
    return None


# ---------------------------------------------------------------------------
# 3. PERSISTENT GEOCODING CACHE (Nominatim OSM + assets/geo_cache.json)
# ---------------------------------------------------------------------------
_GEO_CACHE_FILE = os.path.join(_ROOT, "assets", "geo_cache.json")
_LAST_NOMINATIM_CALL = 0.0


def _load_persistent_geo_cache() -> Dict[str, Dict[str, Any]]:
    if not os.path.isfile(_GEO_CACHE_FILE):
        return {}
    try:
        with open(_GEO_CACHE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception as _exc:
        logger.warning("[_load_persistent_geo_cache] gagal memproses data JSON: %s", _exc)
        return {}


def _save_persistent_geo_cache(cache_data: Dict[str, Dict[str, Any]]) -> None:
    try:
        os.makedirs(os.path.dirname(_GEO_CACHE_FILE), exist_ok=True)
        with open(_GEO_CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(cache_data, f, indent=2, ensure_ascii=False)
    except Exception as _exc:
        logger.warning("[_save_persistent_geo_cache] gagal memproses data JSON: %s", _exc)
        pass


def geocode_with_cache(query: str, allow_network: bool = True, timeout: float = 4.0) -> Optional[GeoResult]:
    """
    Fallback geocoding via Nominatim OpenStreetMap dengan rate-limit 1 detik
    dan penyimpanan permanen ke assets/geo_cache.json. Aman saat offline.
    """
    global _LAST_NOMINATIM_CALL
    qn = _normalize_query(query)
    if not qn:
        return None

    disk_cache = _load_persistent_geo_cache()
    if qn in disk_cache:
        d = disk_cache[qn]
        return GeoResult(
            lon=float(d["lon"]), lat=float(d["lat"]), span_deg=float(d.get("span_deg", 14.0)),
            iso_a3=str(d.get("iso_a3", "")), label=str(d.get("label", query.upper())),
            kind=str(d.get("kind", "city")), source="nominatim_cache", confidence=0.85,
        )

    if not allow_network:
        return None

    elapsed = time.time() - _LAST_NOMINATIM_CALL
    if elapsed < 1.0:
        time.sleep(1.0 - elapsed)

    try:
        url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode({
            "q": query, "format": "json", "limit": 1, "addressdetails": 1,
        })
        req = urllib.request.Request(url, headers={"User-Agent": "ChronicleDocuEngine/6.0"})
        _LAST_NOMINATIM_CALL = time.time()
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            items = json.loads(resp.read().decode("utf-8"))
        if not items:
            return None
        it = items[0]
        lon = round(float(it["lon"]), 4)
        lat = round(float(it["lat"]), 4)
        bb = it.get("boundingbox") or []
        span = 12.0
        if len(bb) == 4:
            lat_span = abs(float(bb[1]) - float(bb[0]))
            lon_span = abs(float(bb[3]) - float(bb[2]))
            span = max(3.5, round(max(lat_span, lon_span) * 1.4, 1))
        label = str(it.get("display_name", query)).split(",")[0].strip().upper()
        entry = {"lon": lon, "lat": lat, "span_deg": span, "iso_a3": "", "label": label, "kind": "landmark"}
        disk_cache[qn] = entry
        _save_persistent_geo_cache(disk_cache)
        return GeoResult(lon=lon, lat=lat, span_deg=span, iso_a3="", label=label, kind="landmark", source="nominatim", confidence=0.85)
    except Exception as _exc:
        logger.warning("[geocode_with_cache] gagal mengunduh/mengambil data jaringan: %s", _exc)
        return None


# ---------------------------------------------------------------------------
# 4. MULTI-LOCATION FRAMING & AUTO-ROUTE BUILDER
# ---------------------------------------------------------------------------

def resolve_ordered_locations(text: str) -> List[GeoResult]:
    """Ekstrak lokasi-lokasi dalam naskah sesuai urutan kemunculannya (bebas overlap span)."""
    qn = _normalize_query(text)
    if not qn:
        return []
    hits: List[Tuple[int, int, int, GeoResult]] = []
    for kw, lon, lat, span, iso, label, kind in _GLOBAL_GAZETTEER:
        if len(kw) <= 4:
            m = re.search(r"\b" + re.escape(kw) + r"\b", qn)
        else:
            m = re.search(re.escape(kw), qn)
        if m:
            res = GeoResult(lon=lon, lat=lat, span_deg=span, iso_a3=iso,
                            label=label, kind=kind, source="gazetteer", confidence=1.0)
            hits.append((m.start(), m.end(), -len(kw), res))
    hits.sort(key=lambda x: (x[0], x[2]))
    ordered: List[GeoResult] = []
    seen_labels: set = set()
    occupied_spans: List[Tuple[int, int]] = []
    for st, en, _, res in hits:
        if any(st >= os0 and en <= os1 for os0, os1 in occupied_spans):
            continue
        if res.label not in seen_labels:
            seen_labels.add(res.label)
            occupied_spans.append((st, en))
            ordered.append(res)
    return ordered


def resolve_scene_geography(text: str, memory_geo: Optional[GeoResult] = None) -> Dict[str, Any]:
    """
    Analisis geografis tingkat lanjut untuk satu segmen adegan:
      - Mendeteksi blok geopolitik multi-negara (NATO, ASEAN, BRICS, dll.)
      - Jika >= 2 lokasi disebut, hitung bounding box gabungan, centroid, span_deg optimal,
        serta daftar `routes` (from->to) dan `waypoints` berurutan.
      - Jika ada kata ganti lokasi + memory_geo, pertahankan konteks adegan sebelumnya.
    """
    bloc = resolve_bloc(text)
    locs = resolve_ordered_locations(text)

    if len(locs) >= 2:
        lons = [r.lon for r in locs]
        lats = [r.lat for r in locs]
        lon_min, lon_max = min(lons), max(lons)
        lat_min, lat_max = min(lats), max(lats)
        clon = round((lon_min + lon_max) * 0.5, 3)
        clat = round((lat_min + lat_max) * 0.5, 3)
        span_deg = round(max(14.0, math.hypot(lon_max - lon_min, lat_max - lat_min) * 1.45), 1)
        span_deg = min(175.0, span_deg)
        routes = [
            {
                "from": [locs[i].lon, locs[i].lat],
                "to": [locs[i + 1].lon, locs[i + 1].lat],
                "from_label": locs[i].label.split("//")[0].strip(),
                "to_label": locs[i + 1].label.split("//")[0].strip(),
            }
            for i in range(len(locs) - 1)
        ]
        waypoints = [[r.lon, r.lat] for r in locs]
        isos = [r.iso_a3 for r in locs if r.iso_a3]
        primary = GeoResult(
            lon=clon, lat=clat, span_deg=span_deg,
            iso_a3=isos[0] if isos else "",
            label=" -> ".join(r.label.split("//")[0].strip() for r in locs[:3]),
            kind="route", source="multi_location", confidence=1.0,
            highlight_isos=list(dict.fromkeys(isos)),
        )
        return {
            "primary": primary,
            "locations": locs,
            "routes": routes,
            "waypoints": waypoints,
            "highlight_isos": primary.highlight_isos,
            "cam_from": primary.to_cam_from(),
            "cam_to": primary.to_cam_to(zoom_ratio=0.82),
        }

    if bloc is not None:
        return {
            "primary": bloc,
            "locations": [bloc],
            "routes": [],
            "waypoints": [[bloc.lon, bloc.lat]],
            "highlight_isos": bloc.highlight_isos,
            "cam_from": bloc.to_cam_from(),
            "cam_to": bloc.to_cam_to(zoom_ratio=0.85),
        }

    if len(locs) == 1:
        r = locs[0]
        isos = [r.iso_a3] if r.iso_a3 else []
        return {
            "primary": r,
            "locations": [r],
            "routes": [],
            "waypoints": [[r.lon, r.lat]],
            "highlight_isos": isos,
            "cam_from": r.to_cam_from(),
            "cam_to": r.to_cam_to(zoom_ratio=0.75),
        }

    # Cek kata ganti lokasi dengan stateful memory
    if memory_geo is not None and memory_geo.source != "default":
        if _PRONOUN_CAPITAL_RE.search(text) and memory_geo.iso_a3 in _COUNTRY_CAPITALS:
            cap_res = resolve(_COUNTRY_CAPITALS[memory_geo.iso_a3])
            return {
                "primary": cap_res,
                "locations": [cap_res],
                "routes": [],
                "waypoints": [[cap_res.lon, cap_res.lat]],
                "highlight_isos": [cap_res.iso_a3] if cap_res.iso_a3 else [],
                "cam_from": cap_res.to_cam_from(),
                "cam_to": cap_res.to_cam_to(zoom_ratio=0.75),
            }
        if _PRONOUN_REGION_RE.search(text) or _PRONOUN_CAPITAL_RE.search(text):
            return {
                "primary": memory_geo,
                "locations": [memory_geo],
                "routes": [],
                "waypoints": [[memory_geo.lon, memory_geo.lat]],
                "highlight_isos": memory_geo.highlight_isos or ([memory_geo.iso_a3] if memory_geo.iso_a3 else []),
                "cam_from": memory_geo.to_cam_from(),
                "cam_to": memory_geo.to_cam_to(zoom_ratio=0.78),
            }

    r = resolve(text)
    isos = r.highlight_isos or ([r.iso_a3] if r.iso_a3 else [])
    return {
        "primary": r,
        "locations": [r],
        "routes": [],
        "waypoints": [[r.lon, r.lat]],
        "highlight_isos": isos,
        "cam_from": r.to_cam_from(),
        "cam_to": r.to_cam_to(zoom_ratio=0.75),
    }


class GlobalGeoResolver:
    """
    Stateful Spatio-Temporal & Route Framing Engine.
    Menyimpan memori konteks geografis lintas adegan agar kata ganti lokasi
    ("wilayah itu", "ibu kotanya", "perbatasan tersebut") tetap fokus.
    """

    def __init__(self, allow_nominatim: bool = False) -> None:
        self.last_geo: Optional[GeoResult] = None
        self.history: List[GeoResult] = []
        self.allow_nominatim = allow_nominatim

    def reset_memory(self) -> None:
        self.last_geo = None
        self.history.clear()

    def resolve(self, query: str, fallback: Optional[GeoResult] = None) -> GeoResult:
        # 1. Cek blok geopolitik
        bloc = resolve_bloc(query)
        if bloc is not None:
            self.last_geo = bloc
            self.history.append(bloc)
            return bloc

        # 2. Cek kata ganti lokasi dengan stateful memory
        if self.last_geo is not None and self.last_geo.source != "default":
            if _PRONOUN_CAPITAL_RE.search(query) and self.last_geo.iso_a3 in _COUNTRY_CAPITALS:
                cap = resolve(_COUNTRY_CAPITALS[self.last_geo.iso_a3])
                self.last_geo = cap
                self.history.append(cap)
                return cap
            if _PRONOUN_REGION_RE.search(query) or _PRONOUN_CAPITAL_RE.search(query):
                return self.last_geo

        # 3. Resolusi lokal standar
        res = resolve(query)
        if res.source == "default" and self.allow_nominatim:
            nom = geocode_with_cache(query, allow_network=True)
            if nom is not None:
                res = nom

        if res.source != "default":
            self.last_geo = res
            self.history.append(res)
            return res
        return fallback or res

    def resolve_scene_geography(self, text: str) -> Dict[str, Any]:
        info = resolve_scene_geography(text, memory_geo=self.last_geo)
        prim = info["primary"]
        if prim.source != "default":
            self.last_geo = prim
            self.history.append(prim)
        return info


# ---------------------------------------------------------------------------
# CLI Debug Helper
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import sys
    q = " ".join(sys.argv[1:]) if len(sys.argv) > 1 else "selat malaka"
    r = resolve(q)
    print(f"Query   : {q!r}")
    print(f"Label   : {r.label}")
    print(f"Kind    : {r.kind}")
    print(f"ISO     : {r.iso_a3}")
    print(f"Lon/Lat : {r.lon}, {r.lat}")
    print(f"Span    : {r.span_deg}°")
    print(f"Source  : {r.source} (confidence={r.confidence:.2f})")
    print(f"cam.from: {r.to_cam_from()}")
    print(f"cam.to  : {r.to_cam_to()}")
