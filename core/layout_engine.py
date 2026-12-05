from __future__ import annotations

import copy
import math
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple


# ==============================================================================
# 1. ENAM COMPOSITION PRESETS DOKUMENTER
# ==============================================================================
COMPOSITION_PRESETS: Dict[str, Dict[str, Any]] = {
    "editorial_documentary": {
        "label": "Editorial Documentary (Vox Style)",
        "bg_default": "map",
        "palette": {
            "primary": "#ffd60a",
            "secondary": "#2dd4bf",
            "accent": "#e63946",
            "ink": "#141619",
            "paper": "#f5f1e6",
        },
        "font_pairing": "vox_editorial",
        "caption_style": "vox_box",
        "vignette": 0.72,
        "grain": 0.18,
        "safe_margin": {"x": 0.05, "y_top": 0.12, "y_bottom": 0.78},
    },
    "cinematic_minimalist": {
        "label": "Cinematic Minimalist",
        "bg_default": "map",
        "palette": {
            "primary": "#f8fafc",
            "secondary": "#94a3b8",
            "accent": "#eab308",
            "ink": "#0f172a",
            "paper": "#e2e8f0",
        },
        "font_pairing": "cinematic_serif",
        "caption_style": "cinematic_clean",
        "vignette": 0.85,
        "grain": 0.12,
        "safe_margin": {"x": 0.06, "y_top": 0.14, "y_bottom": 0.80},
    },
    "archival_investigation": {
        "label": "Archival Investigation (Johnny Harris Style)",
        "bg_default": "blueprint",
        "palette": {
            "primary": "#ffd60a",
            "secondary": "#f97316",
            "accent": "#dc2626",
            "ink": "#1c1917",
            "paper": "#efe6d5",
        },
        "font_pairing": "archival_dossier",
        "caption_style": "editorial_paper",
        "vignette": 0.80,
        "grain": 0.28,
        "safe_margin": {"x": 0.05, "y_top": 0.12, "y_bottom": 0.78},
    },
    "geopolitical_intelligence": {
        "label": "Geopolitical Intelligence",
        "bg_default": "map",
        "palette": {
            "primary": "#38bdf8",
            "secondary": "#ffd60a",
            "accent": "#ef4444",
            "ink": "#0b1120",
            "paper": "#e2e8f0",
        },
        "font_pairing": "johnny_harris_map",
        "caption_style": "vox_box",
        "vignette": 0.78,
        "grain": 0.15,
        "safe_margin": {"x": 0.05, "y_top": 0.12, "y_bottom": 0.78},
    },
    "data_journalism": {
        "label": "Data Journalism",
        "bg_default": "blueprint",
        "palette": {
            "primary": "#2dd4bf",
            "secondary": "#3b82f6",
            "accent": "#f43f5e",
            "ink": "#111827",
            "paper": "#f8fafc",
        },
        "font_pairing": "data_journalism",
        "caption_style": "vox_box",
        "vignette": 0.65,
        "grain": 0.10,
        "safe_margin": {"x": 0.05, "y_top": 0.11, "y_bottom": 0.79},
    },
    "historical_documentary": {
        "label": "Historical Documentary",
        "bg_default": "map",
        "palette": {
            "primary": "#d97706",
            "secondary": "#b45309",
            "accent": "#991b1b",
            "ink": "#292524",
            "paper": "#ebd9b4",
        },
        "font_pairing": "cinematic_serif",
        "caption_style": "editorial_paper",
        "vignette": 0.84,
        "grain": 0.30,
        "safe_margin": {"x": 0.05, "y_top": 0.12, "y_bottom": 0.78},
    },
}


def get_composition_preset(name: str) -> Dict[str, Any]:
    key = str(name or "editorial_documentary").strip().lower().replace(" ", "_")
    return copy.deepcopy(COMPOSITION_PRESETS.get(key, COMPOSITION_PRESETS["editorial_documentary"]))


def apply_composition_preset(scene_data: Dict[str, Any], preset_name: Optional[str] = None) -> Dict[str, Any]:
    """Terapkan preset komposisi ke meta & scene tanpa menimpa pengaturan eksplisit user."""
    out = copy.deepcopy(scene_data)
    meta = out.setdefault("meta", {})
    chosen = preset_name or meta.get("preset")
    if not chosen:
        return out

    preset = get_composition_preset(chosen)
    meta.setdefault("vignette", preset["vignette"])
    meta.setdefault("font_pairing", preset["font_pairing"])
    meta.setdefault("caption_style", preset["caption_style"])
    meta["_active_preset"] = preset

    for sc in out.get("scenes", []):
        if isinstance(sc, dict):
            sc.setdefault("bg", preset["bg_default"])
    return out


# ==============================================================================
# 2. SAFE ZONE, AUTO-SCALING TEKS & BOUNDING BOX COLLISION SOLVER
# ==============================================================================
@dataclass
class LayoutBox:
    box_id: str
    x: float          # titik tengah X (piksel)
    y: float          # titik tengah Y (piksel)
    w: float          # lebar (piksel)
    h: float          # tinggi (piksel)
    priority: int = 5 # 1..10 (semakin tinggi semakin dipertahankan posisinya)
    pinned: bool = False
    kind: str = "label"

    @property
    def left(self) -> float:
        return self.x - self.w * 0.5

    @property
    def right(self) -> float:
        return self.x + self.w * 0.5

    @property
    def top(self) -> float:
        return self.y - self.h * 0.5

    @property
    def bottom(self) -> float:
        return self.y + self.h * 0.5


def get_safe_zone_rect(width: int, height: int) -> Tuple[float, float, float, float]:
    """Kembalikan batas area aman (x0, y0, x1, y1) dalam piksel untuk 9:16 maupun 16:9."""
    w, h = float(width), float(height)
    if h > w:
        # 9:16 Shorts/Reels: hindari area header atas, tombol kanan, & caption/deskripsi bawah
        return (0.06 * w, 0.12 * h, 0.88 * w, 0.76 * h)
    # 16:9 Landscape: title-safe 90%
    return (0.05 * w, 0.06 * h, 0.95 * w, 0.92 * h)


def auto_scale_text_size(
    text: str,
    base_size: int,
    max_words: int = 8,
    max_chars: int = 48,
    min_scale: float = 0.62,
) -> int:
    """Kecilkan ukuran font secara proporsional jika teks terlalu panjang."""
    clean = str(text or "").strip()
    if not clean:
        return int(base_size)

    words = clean.split()
    n_words = len(words)
    n_chars = len(clean)

    scale = 1.0
    if n_words > max_words:
        scale = min(scale, max_words / float(n_words))
    if n_chars > max_chars:
        scale = min(scale, max_chars / float(n_chars))

    # Gunakan akar kuadrat agar penurunan ukuran terasa natural
    smooth_scale = max(float(min_scale), math.sqrt(scale))
    return max(16, int(round(base_size * smooth_scale)))


def _clamp_box_to_safe_zone(box: LayoutBox, safe_rect: Tuple[float, float, float, float]) -> None:
    if box.pinned:
        return
    sx0, sy0, sx1, sy1 = safe_rect
    half_w = box.w * 0.5
    half_h = box.h * 0.5

    min_x = sx0 + half_w
    max_x = max(min_x, sx1 - half_w)
    min_y = sy0 + half_h
    max_y = max(min_y, sy1 - half_h)

    box.x = max(min_x, min(max_x, box.x))
    box.y = max(min_y, min(max_y, box.y))


def resolve_label_collisions(
    boxes: Sequence[LayoutBox],
    canvas_w: int,
    canvas_h: int,
    poi_circles: Optional[Sequence[Tuple[float, float, float]]] = None,
    min_gap: float = 10.0,
    max_iters: int = 45,
) -> List[LayoutBox]:
    """
    Selesaikan tabrakan antar-label peta/grafik, hindari menutupi titik POI penting
    (mis. ibu kota/selat/pelabuhan), dan jaga seluruh objek tetap di dalam safe zone.
    """
    items = [copy.copy(b) for b in boxes]
    if not items:
        return items

    safe_rect = get_safe_zone_rect(canvas_w, canvas_h)
    pois = list(poi_circles) if poi_circles else []

    for b in items:
        _clamp_box_to_safe_zone(b, safe_rect)

    for _ in range(max_iters):
        moved = False

        # 1. Dorong label menjauh dari lingkaran POI penting pada peta
        for b in items:
            if b.pinned:
                continue
            for px, py, pr in pois:
                # Titik terdekat pada kotak ke pusat lingkaran POI
                closest_x = max(b.left, min(px, b.right))
                closest_y = max(b.top, min(py, b.bottom))
                dx = b.x - px
                dy = b.y - py
                dist_edge = math.hypot(closest_x - px, closest_y - py)
                req_dist = float(pr) + float(min_gap)

                if dist_edge < req_dist:
                    norm = math.hypot(dx, dy)
                    if norm < 1e-4:
                        dx, dy, norm = 0.0, -1.0, 1.0
                    push = (req_dist - dist_edge) + 2.0
                    b.x += (dx / norm) * push
                    b.y += (dy / norm) * push
                    _clamp_box_to_safe_zone(b, safe_rect)
                    moved = True

        # 2. Pisahkan pasangan kotak yang saling bertumpuk berdasarkan prioritas visual
        n = len(items)
        for i in range(n):
            for j in range(i + 1, n):
                a, b = items[i], items[j]
                if a.pinned and b.pinned:
                    continue

                overlap_x = (a.w + b.w) * 0.5 + min_gap - abs(a.x - b.x)
                overlap_y = (a.h + b.h) * 0.5 + min_gap - abs(a.y - b.y)

                if overlap_x > 0.0 and overlap_y > 0.0:
                    # Tentukan bobot perpindahan berdasarkan prioritas
                    if a.pinned:
                        wa, wb = 0.0, 1.0
                    elif b.pinned:
                        wa, wb = 1.0, 0.0
                    elif a.priority > b.priority:
                        wa, wb = 0.15, 0.85
                    elif b.priority > a.priority:
                        wa, wb = 0.85, 0.15
                    else:
                        wa, wb = 0.5, 0.5

                    # Geser sepanjang sumbu dengan penetrasi terkecil agar pergeseran minimal
                    if overlap_x < overlap_y:
                        sign = -1.0 if a.x <= b.x else 1.0
                        shift = overlap_x + 1.0
                        a.x += sign * shift * wa
                        b.x -= sign * shift * wb
                    else:
                        sign = -1.0 if a.y <= b.y else 1.0
                        shift = overlap_y + 1.0
                        a.y += sign * shift * wa
                        b.y -= sign * shift * wb

                    _clamp_box_to_safe_zone(a, safe_rect)
                    _clamp_box_to_safe_zone(b, safe_rect)
                    moved = True

        if not moved:
            break

    return items


# ==============================================================================
# 3. ADAPTASI TATA LETAK RESPONSIF (16:9 <-> 9:16)
# ==============================================================================
def adapt_scene_for_aspect(scene_data: Dict[str, Any], target_width: int, target_height: int) -> Dict[str, Any]:
    """
    Sesuaikan posisi & lebar elemen saat merender proyek 16:9 ke format vertikal 9:16
    (jika item belum memiliki konfigurasi 'portrait' eksplisit).
    """
    out = copy.deepcopy(scene_data)
    meta = out.setdefault("meta", {})
    orig_w = int(meta.get("width", 1920))
    orig_h = int(meta.get("height", 1080))
    meta["width"] = int(target_width)
    meta["height"] = int(target_height)

    # Hanya lakukan transformasi vertikal jika sumber lanskap -> target potret
    if not (orig_w > orig_h and target_height > target_width):
        return out

    visual_keys = ("docCard", "barChart", "lineChart", "waffleGrid", "stickyNote", "text", "image", "video")

    for sc in out.get("scenes", []):
        if not isinstance(sc, dict):
            continue

        # Kumpulkan elemen aktif di scene ini untuk disusun vertikal jika berdampingan kiri-kanan
        active_items: List[Tuple[str, Dict[str, Any]]] = []
        for k in visual_keys:
            raw = sc.get(k)
            if isinstance(raw, list):
                for it in raw:
                    if isinstance(it, dict) and "portrait" not in it:
                        active_items.append((k, it))

        for k, it in active_items:
            # Batasi lebar kartu/grafik agar muat di layar 9:16
            if "w" in it:
                it["w"] = min(int(it["w"]), int(target_width * 0.84))
            if "size" in it and k == "text":
                it["size"] = auto_scale_text_size(it.get("text", ""), int(it["size"]), max_words=6, max_chars=34)

            pos = it.get("pos")
            if isinstance(pos, str):
                p_low = pos.lower()
                if p_low == "left":
                    it["pos"] = [0.5, 0.34]
                elif p_low == "right":
                    it["pos"] = [0.5, 0.60]
            elif isinstance(pos, (list, tuple)) and len(pos) >= 2:
                px, py = float(pos[0]), float(pos[1])
                # Elemen kiri-kanan pada 16:9 ditumpuk atas-bawah pada 9:16
                if px < 0.38:
                    it["pos"] = [0.5, max(0.24, min(0.42, py * 0.72))]
                elif px > 0.62:
                    it["pos"] = [0.5, max(0.54, min(0.68, 0.32 + py * 0.62))]
                else:
                    it["pos"] = [0.5, max(0.20, min(0.68, py))]

        # Sesuaikan posisi caption ke zona aman bawah 9:16 (di atas deskripsi Shorts)
        caps = sc.get("caption")
        if isinstance(caps, list):
            for c in caps:
                if isinstance(c, dict) and "portrait" not in c:
                    c.setdefault("pos", [0.5, 0.74])

    return out


def adapt_scene_to_aspect(scene_data: Dict[str, Any], aspect: str = "16:9") -> Dict[str, Any]:
    """Wrapper berbasis string rasio aspek ('16:9', '9:16', '1:1', '4:5') untuk adapt_scene_for_aspect."""
    dims = {
        "16:9": (1920, 1080),
        "9:16": (1080, 1920),
        "1:1": (1080, 1080),
        "4:5": (1080, 1350),
    }
    w, h = dims.get(str(aspect).strip(), (1920, 1080))
    return adapt_scene_for_aspect(scene_data, target_width=w, target_height=h)
