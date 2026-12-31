from __future__ import annotations
import logging

import json
import os
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
logger = logging.getLogger(__name__)

ASSET_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "earth")

ASSET_URLS: Dict[str, List[str]] = {
    "earth_color.jpg": [
        "https://cdn.jsdelivr.net/npm/three-globe/example/img/earth-blue-marble.jpg",
        "https://unpkg.com/three-globe/example/img/earth-blue-marble.jpg",
    ],
    "earth_topology.png": [
        "https://cdn.jsdelivr.net/npm/three-globe/example/img/earth-topology.png",
        "https://unpkg.com/three-globe/example/img/earth-topology.png",
    ],
    "earth_water.png": [
        "https://cdn.jsdelivr.net/npm/three-globe/example/img/earth-water.png",
        "https://unpkg.com/three-globe/example/img/earth-water.png",
    ],
    "earth_night.jpg": [
        "https://cdn.jsdelivr.net/npm/three-globe/example/img/earth-night.jpg",
        "https://unpkg.com/three-globe/example/img/earth-night.jpg",
    ],
    "ne_110m_countries.geojson": [
        "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_110m_admin_0_countries.geojson",
        "https://raw.githubusercontent.com/martynafford/natural-earth-geojson/master/110m/cultural/ne_110m_admin_0_countries.json",
    ],
}

try:
    from core.project_manager import BoundedLRUCache as _BoundedLRUCache
    _CACHE: Any = _BoundedLRUCache(maxsize=32)  # maks 32 entri cache tekstur
except Exception as _exc:
    logger.warning("[module_init] gagal memuat modul opsional (core.project_manager): %s", _exc)
    _CACHE: Dict[str, Any] = {}


def ensure_earth_assets(asset_dir: str = ASSET_DIR, timeout: int = 20) -> Dict[str, Optional[str]]:
    os.makedirs(asset_dir, exist_ok=True)
    paths: Dict[str, Optional[str]] = {}
    headers = {"User-Agent": "ChronicleEngineV3/3.5"}
    for fname, urls in ASSET_URLS.items():
        fpath = os.path.join(asset_dir, fname)
        if os.path.isfile(fpath) and os.path.getsize(fpath) > 1024:
            paths[fname] = fpath
            continue
        ok = False
        for url in urls:
            try:
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    data = resp.read()
                if len(data) > 1024:
                    with open(fpath, "wb") as f:
                        f.write(data)
                    ok = True
                    break
            except Exception as _exc:
                logger.warning("[ensure_earth_assets] gagal mengunduh/mengambil data jaringan: %s", _exc)
                continue
        paths[fname] = fpath if ok else None
    return paths


def _extract_rings_from_geometry(geom: Dict[str, Any]) -> List[List[Tuple[float, float]]]:
    gtype = geom.get("type", "")
    coords = geom.get("coordinates", [])
    rings: List[List[Tuple[float, float]]] = []
    if gtype == "Polygon":
        for ring in coords:
            if len(ring) >= 3:
                rings.append([(float(p[0]), float(p[1])) for p in ring])
    elif gtype == "MultiPolygon":
        for poly in coords:
            for ring in poly:
                if len(ring) >= 3:
                    rings.append([(float(p[0]), float(p[1])) for p in ring])
    return rings


def resolve_geojson_path(preferred_path: str = "ne_50m_admin_0_countries.geojson") -> str:
    """Resolve GeoJSON path with automatic fallback to ne_110m_countries.geojson (or auto-download)."""
    candidates = [
        preferred_path,
        os.path.join(ASSET_DIR, "ne_50m_admin_0_countries.geojson"),
        os.path.join(os.path.dirname(ASSET_DIR), "earth", "ne_50m_admin_0_countries.geojson"),
        os.path.join(os.path.dirname(ASSET_DIR), "earth", "ne_110m_countries.geojson"),
        os.path.join(ASSET_DIR, "ne_110m_countries.geojson"),
        os.path.join(os.path.dirname(os.path.dirname(ASSET_DIR)), "ne_50m_admin_0_countries.geojson"),
    ]
    for cand in candidates:
        if cand and os.path.isfile(cand):
            return cand
    paths = ensure_earth_assets(ASSET_DIR)
    if paths.get("ne_110m_countries.geojson") and os.path.isfile(paths["ne_110m_countries.geojson"]):
        return paths["ne_110m_countries.geojson"]
    return preferred_path


def load_world_countries(asset_dir: str = ASSET_DIR) -> List[Dict[str, Any]]:
    if "countries" in _CACHE:
        return _CACHE["countries"]
    gj_path = None
    local_110 = os.path.join(asset_dir, "ne_110m_countries.geojson")
    root_50 = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ne_50m_admin_0_countries.geojson")
    if os.path.isfile(local_110):
        gj_path = local_110
    elif os.path.isfile(root_50):
        gj_path = root_50
    else:
        paths = ensure_earth_assets(asset_dir)
        gj_path = paths.get("ne_110m_countries.geojson")
    countries: List[Dict[str, Any]] = []
    if gj_path and os.path.isfile(gj_path):
        try:
            with open(gj_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            for feat in data.get("features", []):
                props = feat.get("properties") or {}
                name = str(props.get("ADMIN") or props.get("NAME") or props.get("name") or "").strip()
                iso = str(props.get("ISO_A3") or props.get("ADM0_A3") or "").strip().upper()
                rings = _extract_rings_from_geometry(feat.get("geometry") or {})
                if rings:
                    countries.append({"name": name, "iso": iso, "rings": rings})
        except Exception as _exc:
            logger.warning("[load_world_countries] gagal memproses data JSON: %s", _exc)
            pass
    _CACHE["countries"] = countries
    return countries


def load_earth_textures(asset_dir: str = ASSET_DIR) -> Dict[str, np.ndarray]:
    """
    Memuat & men-cache tekstur equirectangular Bumi asli:
      - color: (H, W, 3) float32 [0..1] NASA Blue Marble
      - topo: (H, W) float32 [0..1] Global Elevation
      - gx, gy: (H, W) float32 gradien elevasi untuk 3D normal-mapped hillshade
      - land_mask: (H, W) float32 [0..1] (1 = daratan, 0 = lautan)
      - coast_shelf: (H, W) float32 [0..1] gradasi bathymetry di dekat pantai
      - coast_edge: (H, W) float32 [0..1] garis tepi pantai presisi
      - night: (H, W, 3) float32 [0..1] NASA Black Marble city lights
    """
    if "textures" in _CACHE:
        return _CACHE["textures"]

    paths = ensure_earth_assets(asset_dir)
    W, H = 2048, 1024

    # 1. Color (NASA Blue Marble)
    if paths.get("earth_color.jpg"):
        color_img = Image.open(paths["earth_color.jpg"]).convert("RGB").resize((W, H), Image.Resampling.BILINEAR)
        color = np.asarray(color_img, dtype=np.float32) / 255.0
    else:
        color = np.full((H, W, 3), [0.16, 0.24, 0.30], dtype=np.float32)

    # 2. Elevation / Topography
    if paths.get("earth_topology.png"):
        topo_img = Image.open(paths["earth_topology.png"]).convert("L").resize((W, H), Image.Resampling.BILINEAR)
        topo_smooth = topo_img.filter(ImageFilter.GaussianBlur(radius=0.8))
        topo = np.asarray(topo_smooth, dtype=np.float32) / 255.0
    else:
        topo = np.zeros((H, W), dtype=np.float32)

    # 3. Land / Water Mask (deteksi otomatis polaritas via Samudra Pasifik vs Sahara)
    if paths.get("earth_water.png"):
        w_img = Image.open(paths["earth_water.png"]).convert("L").resize((W, H), Image.Resampling.BILINEAR)
        w_arr = np.asarray(w_img, dtype=np.float32) / 255.0
        pac_val = float(w_arr[H // 2, int(W * 0.11)])      # Pasifik (lon=-140, lat=0)
        sah_val = float(w_arr[int(H * 0.36), int(W * 0.56)])  # Sahara (lon=+20, lat=+25)
        if pac_val > sah_val:
            water_mask = w_arr
        else:
            water_mask = 1.0 - w_arr
        land_mask = np.clip(1.0 - water_mask, 0.0, 1.0)
    else:
        land_mask = (topo > 0.08).astype(np.float32)

    # 4. Bathymetry Coastal Shelf & Crisp Coastline Edge
    land_pil = Image.fromarray((land_mask * 255.0).astype(np.uint8))
    blur_near = np.asarray(land_pil.filter(ImageFilter.GaussianBlur(radius=4.0)), dtype=np.float32) / 255.0
    blur_far = np.asarray(land_pil.filter(ImageFilter.GaussianBlur(radius=16.0)), dtype=np.float32) / 255.0
    ocean_only = 1.0 - land_mask
    coast_shelf = np.clip((0.65 * blur_near + 0.55 * blur_far) * ocean_only * 1.9, 0.0, 1.0)
    coast_shadow = np.clip(blur_near * ocean_only * 2.2, 0.0, 1.0)

    # Edge detector halus pada batas pantai
    gx_l = np.roll(land_mask, -1, axis=1) - np.roll(land_mask, 1, axis=1)
    gy_l = np.roll(land_mask, -1, axis=0) - np.roll(land_mask, 1, axis=0)
    coast_edge = np.clip(np.sqrt(gx_l * gx_l + gy_l * gy_l) * 1.35, 0.0, 1.0)

    # 5. Gradien Topografi untuk 3D Bump-Mapped Hillshade
    # Masking agar relief hanya tajam di daratan dan lembut di dasar laut
    topo_land = topo * (0.25 + 0.75 * land_mask)
    gx = (np.roll(topo_land, -1, axis=1) - np.roll(topo_land, 1, axis=1)) * 0.5
    gy = (np.roll(topo_land, -1, axis=0) - np.roll(topo_land, 1, axis=0)) * 0.5

    # 6. Night City Lights (NASA Black Marble)
    if paths.get("earth_night.jpg"):
        n_img = Image.open(paths["earth_night.jpg"]).convert("RGB").resize((W, H), Image.Resampling.BILINEAR)
        night = np.asarray(n_img, dtype=np.float32) / 255.0
    else:
        night = np.zeros((H, W, 3), dtype=np.float32)

    # 7. Subtle Archival Paper Grain (untuk gaya Johnny Harris)
    rng = np.random.default_rng(42)
    grain = rng.normal(0.0, 1.0, size=(H // 2, W // 2)).astype(np.float32)
    grain_pil = Image.fromarray(np.clip((grain * 0.18 + 0.5) * 255.0, 0, 255).astype(np.uint8))
    paper_grain = np.asarray(grain_pil.resize((W, H), Image.Resampling.BILINEAR), dtype=np.float32) / 255.0 - 0.5

    tex = {
        "color": color,
        "topo": topo,
        "gx": gx,
        "gy": gy,
        "land_mask": land_mask,
        "coast_shelf": coast_shelf,
        "coast_shadow": coast_shadow,
        "coast_edge": coast_edge,
        "night": night,
        "paper_grain": paper_grain,
    }
    _CACHE["textures"] = tex
    return tex


def build_country_highlight_mask(country_names: List[str], width: int = 2048, height: int = 1024) -> np.ndarray:
    """Merasterisasi daftar nama/ISO negara dari Natural Earth menjadi masker equirectangular."""
    if not country_names:
        return np.zeros((height, width), dtype=np.float32)

    key = ("hl", tuple(sorted(c.strip().lower() for c in country_names)))
    if key in _CACHE:
        return _CACHE[key]

    targets = {c.strip().lower() for c in country_names if c and c.strip()}
    countries = load_world_countries()
    mask_img = Image.new("L", (width, height), 0)
    draw = ImageDraw.Draw(mask_img)

    for c in countries:
        cname = c["name"].lower()
        ciso = c["iso"].lower()
        if cname in targets or ciso in targets or any(t in cname for t in targets):
            for ring in c["rings"]:
                pts = [((lon + 180.0) / 360.0 * width, (90.0 - lat) / 180.0 * height) for lon, lat in ring]
                if len(pts) >= 3:
                    draw.polygon(pts, fill=255)

    arr = np.asarray(mask_img.filter(ImageFilter.GaussianBlur(radius=0.6)), dtype=np.float32) / 255.0
    tex = load_earth_textures()
    arr = arr * tex["land_mask"]
    _CACHE[key] = arr
    return arr
