"""
core/project_manager.py — Project Workspace Isolation & Asset Manager
======================================================================
Mengelola isolasi direktori per-proyek dokumenter sehingga aset, cache,
dan output antar-proyek tidak saling bercampur.

Arsitektur direktori proyek:
  projects/
    {project_id}/
      scene.json          ← file adegan kanonik proyek ini
      meta.json           ← metadata proyek (title, created, fps, aspect)
      media/              ← footage mentah, archiveFrame, gambar
      audio/              ← voiceover, BGM, master mix
      output/             ← hasil render (.mp4, .png frame)
      .cache/             ← per-scene hash cache (render incremental)
        scene_{hash}.pkl
      assets/             ← font & gambar khusus proyek (override global)

Fitur utama:
  - create_project(name) → membuat direktori isolasi baru
  - load_project(id)     → memuat scene.json dari direktori proyek
  - save_project(id, scene_data) → menulis scene.json ke direktori proyek
  - get_cache_path(id, hash) → path .cache/{hash}.pkl
  - prune_cache(id, max_mb) → hapus entry cache lama jika melebihi batas
  - list_projects()       → daftar semua proyek yang ada
  - delete_project(id)    → hapus seluruh direktori proyek
"""

from __future__ import annotations
import logging

import hashlib
import json
import os
import re
import shutil
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
logger = logging.getLogger(__name__)

# Direktori root untuk semua proyek (relatif terhadap root engine)
_ENGINE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJECTS_DIR = os.path.join(_ENGINE_ROOT, "projects")

# Subdirektori standar di dalam setiap proyek
_PROJECT_SUBDIRS = ["media", "audio", "output", ".cache", "assets"]

# Batas ukuran cache default: 512 MB
DEFAULT_CACHE_MAX_MB = 512


# ---------------------------------------------------------------------------
# Data Types
# ---------------------------------------------------------------------------

@dataclass
class ProjectMeta:
    """Metadata ringkas sebuah proyek dokumenter."""
    project_id: str
    title: str
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    fps: int = 30
    aspect: str = "16:9"
    width: int = 1920
    height: int = 1080
    locale: str = "auto"
    tags: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "project_id": self.project_id,
            "title": self.title,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "fps": self.fps,
            "aspect": self.aspect,
            "width": self.width,
            "height": self.height,
            "locale": self.locale,
            "tags": self.tags,
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "ProjectMeta":
        return cls(
            project_id=str(d.get("project_id", "")),
            title=str(d.get("title", "Dokumenter")),
            created_at=float(d.get("created_at", time.time())),
            updated_at=float(d.get("updated_at", time.time())),
            fps=int(d.get("fps", 30)),
            aspect=str(d.get("aspect", "16:9")),
            width=int(d.get("width", 1920)),
            height=int(d.get("height", 1080)),
            locale=str(d.get("locale", "auto")),
            tags=list(d.get("tags", [])),
        )


@dataclass
class ProjectPaths:
    """Kumpulan path penting untuk satu proyek."""
    root: str
    scene_json: str
    meta_json: str
    media_dir: str
    audio_dir: str
    output_dir: str
    cache_dir: str
    assets_dir: str

    def ensure_dirs(self) -> None:
        """Pastikan semua subdirektori proyek ada."""
        for d in [self.root, self.media_dir, self.audio_dir,
                  self.output_dir, self.cache_dir, self.assets_dir]:
            os.makedirs(d, exist_ok=True)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _slug(name: str) -> str:
    """Ubah nama proyek menjadi ID yang aman untuk direktori."""
    name = str(name or "").strip().lower()
    name = re.sub(r"[^\w\s-]", "", name)
    name = re.sub(r"[\s_-]+", "_", name)
    name = name.strip("_")
    return name[:64] or "proyek"


def _make_unique_id(base: str) -> str:
    """Pastikan ID unik dengan tambahan timestamp jika perlu."""
    slug = _slug(base)
    target = os.path.join(PROJECTS_DIR, slug)
    if not os.path.exists(target):
        return slug
    ts = str(int(time.time()))[-6:]
    return f"{slug}_{ts}"


def _get_paths(project_id: str) -> ProjectPaths:
    root = os.path.join(PROJECTS_DIR, project_id)
    return ProjectPaths(
        root=root,
        scene_json=os.path.join(root, "scene.json"),
        meta_json=os.path.join(root, "meta.json"),
        media_dir=os.path.join(root, "media"),
        audio_dir=os.path.join(root, "audio"),
        output_dir=os.path.join(root, "output"),
        cache_dir=os.path.join(root, ".cache"),
        assets_dir=os.path.join(root, "assets"),
    )


def _scene_hash(scene_data: Dict[str, Any]) -> str:
    """Hash MD5 dari konten scene untuk cache key."""
    raw = json.dumps(scene_data, sort_keys=True, ensure_ascii=True)
    return hashlib.md5(raw.encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------------------
# API Publik
# ---------------------------------------------------------------------------

def create_project(
    name: str,
    fps: int = 30,
    aspect: str = "16:9",
    locale: str = "auto",
    tags: Optional[List[str]] = None,
    initial_scene: Optional[Dict[str, Any]] = None,
) -> ProjectMeta:
    """
    Buat proyek baru dengan direktori isolasi dan meta.json awal.

    Args:
        name:          Nama proyek (akan di-slug jadi ID direktori)
        fps:           Frame rate target
        aspect:        Rasio aspek ("16:9" | "9:16")
        locale:        Bahasa utama ("id" | "en" | "auto")
        tags:          Tag opsional untuk kategorisasi
        initial_scene: scene.json awal (opsional)

    Returns:
        ProjectMeta berisi project_id dan metadata proyek
    """
    project_id = _make_unique_id(name)
    paths = _get_paths(project_id)
    paths.ensure_dirs()

    is_portrait = aspect in ("9:16", "portrait")
    width  = 1080 if is_portrait else 1920
    height = 1920 if is_portrait else 1080

    meta = ProjectMeta(
        project_id=project_id,
        title=name,
        fps=fps,
        aspect=aspect,
        width=width,
        height=height,
        locale=locale,
        tags=list(tags or []),
    )

    # Tulis meta.json
    with open(paths.meta_json, "w", encoding="utf-8") as f:
        json.dump(meta.to_dict(), f, indent=2, ensure_ascii=False)

    # Tulis scene.json awal jika diberikan, atau buat template kosong
    if initial_scene is None:
        initial_scene = {
            "meta": {
                "title": name,
                "width": width,
                "height": height,
                "fps": fps,
                "locale": locale,
                "audio": os.path.join("audio", "voiceover.wav"),
            },
            "scenes": [],
        }
    with open(paths.scene_json, "w", encoding="utf-8") as f:
        json.dump(initial_scene, f, indent=2, ensure_ascii=False)

    return meta


def load_project(project_id: str) -> Dict[str, Any]:
    """
    Muat scene.json dari direktori proyek.

    Returns:
        Dict berisi scene.json + "_project_id" dan "_project_paths" untuk referensi
    Raises:
        FileNotFoundError jika direktori/scene.json tidak ditemukan
    """
    paths = _get_paths(project_id)
    if not os.path.isfile(paths.scene_json):
        raise FileNotFoundError(
            f"Proyek '{project_id}' tidak ditemukan di '{paths.scene_json}'. "
            f"Gunakan create_project() untuk membuat proyek baru."
        )
    with open(paths.scene_json, "r", encoding="utf-8") as f:
        data = json.load(f)
    # Inject referensi path ke dalam data untuk kemudahan akses
    data["_project_id"]    = project_id
    data["_project_root"]  = paths.root
    data["_media_dir"]     = paths.media_dir
    data["_audio_dir"]     = paths.audio_dir
    data["_output_dir"]    = paths.output_dir
    data["_cache_dir"]     = paths.cache_dir
    return data


def save_project(
    project_id: str,
    scene_data: Dict[str, Any],
    backup: bool = True,
) -> str:
    """
    Simpan scene.json ke direktori proyek.
    Jika backup=True, buat salinan scene.{timestamp}.json sebelum overwrite.

    Returns:
        Path absolut ke scene.json yang disimpan
    """
    # Hapus metadata injeksi sebelum menyimpan
    clean = {k: v for k, v in scene_data.items() if not k.startswith("_")}

    paths = _get_paths(project_id)
    paths.ensure_dirs()

    if backup and os.path.isfile(paths.scene_json):
        ts = str(int(time.time()))
        bak = os.path.join(paths.root, f"scene.{ts}.json")
        shutil.copy2(paths.scene_json, bak)

    with open(paths.scene_json, "w", encoding="utf-8") as f:
        json.dump(clean, f, indent=2, ensure_ascii=False)

    # Update updated_at di meta.json
    if os.path.isfile(paths.meta_json):
        try:
            with open(paths.meta_json, "r", encoding="utf-8") as f:
                meta_dict = json.load(f)
            meta_dict["updated_at"] = time.time()
            with open(paths.meta_json, "w", encoding="utf-8") as f:
                json.dump(meta_dict, f, indent=2, ensure_ascii=False)
        except Exception as _exc:
            logger.warning("[save_project] gagal memproses data JSON: %s", _exc)
            pass

    return paths.scene_json


def get_project_meta(project_id: str) -> Optional[ProjectMeta]:
    """Muat metadata proyek dari meta.json."""
    paths = _get_paths(project_id)
    if not os.path.isfile(paths.meta_json):
        return None
    try:
        with open(paths.meta_json, "r", encoding="utf-8") as f:
            return ProjectMeta.from_dict(json.load(f))
    except Exception as _exc:
        logger.warning("[get_project_meta] gagal memproses data JSON: %s", _exc)
        return None


def get_paths(project_id: str) -> ProjectPaths:
    """Dapatkan kumpulan path untuk proyek tanpa memvalidasi keberadaannya."""
    return _get_paths(project_id)


def list_projects() -> List[ProjectMeta]:
    """
    Daftar semua proyek yang ada di direktori PROJECTS_DIR.
    Diurutkan dari yang paling baru diperbarui.
    """
    if not os.path.isdir(PROJECTS_DIR):
        return []
    result: List[ProjectMeta] = []
    for entry in os.scandir(PROJECTS_DIR):
        if not entry.is_dir():
            continue
        meta = get_project_meta(entry.name)
        if meta is not None:
            result.append(meta)
    result.sort(key=lambda m: m.updated_at, reverse=True)
    return result


def delete_project(project_id: str, confirm: bool = False) -> bool:
    """
    Hapus seluruh direktori proyek.
    PERINGATAN: Tindakan ini tidak dapat dibatalkan.

    Args:
        project_id: ID proyek yang akan dihapus
        confirm:    Harus True untuk mencegah penghapusan tidak sengaja

    Returns:
        True jika berhasil dihapus, False jika direktori tidak ditemukan
    """
    if not confirm:
        raise ValueError(
            "Tambahkan confirm=True untuk menghapus proyek secara permanen. "
            "Tindakan ini tidak dapat dibatalkan."
        )
    paths = _get_paths(project_id)
    if not os.path.isdir(paths.root):
        return False
    shutil.rmtree(paths.root, ignore_errors=True)
    return True


# ---------------------------------------------------------------------------
# Per-Scene Cache Management
# ---------------------------------------------------------------------------

def get_cache_path(project_id: str, scene_data: Dict[str, Any]) -> str:
    """
    Dapatkan path cache untuk satu adegan berdasarkan hash kontennya.
    Caller dapat memeriksa os.path.exists() sebelum render.

    Returns:
        Path absolut ke file .cache/{hash}.pkl
    """
    paths = _get_paths(project_id)
    os.makedirs(paths.cache_dir, exist_ok=True)
    h = _scene_hash(scene_data)
    return os.path.join(paths.cache_dir, f"scene_{h}.pkl")


def prune_cache(
    project_id: str,
    max_mb: float = DEFAULT_CACHE_MAX_MB,
    max_age_days: Optional[float] = None,
) -> int:
    """
    Hapus entry cache lama jika total ukuran melebihi max_mb,
    atau jika lebih tua dari max_age_days (opsional).

    Strategi: LRU — hapus file yang paling lama tidak diakses terlebih dulu.

    Returns:
        Jumlah file cache yang dihapus
    """
    paths = _get_paths(project_id)
    cache_dir = paths.cache_dir
    if not os.path.isdir(cache_dir):
        return 0

    # Kumpulkan semua file cache dengan ukuran & waktu akses
    entries = []
    for fname in os.listdir(cache_dir):
        fpath = os.path.join(cache_dir, fname)
        if os.path.isfile(fpath):
            stat = os.stat(fpath)
            entries.append({
                "path": fpath,
                "size": stat.st_size,
                "atime": stat.st_atime,
                "mtime": stat.st_mtime,
            })

    if not entries:
        return 0

    # Hapus berdasarkan usia maksimum
    removed = 0
    if max_age_days is not None:
        cutoff = time.time() - max_age_days * 86400
        for e in entries[:]:
            if e["atime"] < cutoff and e["mtime"] < cutoff:
                try:
                    os.remove(e["path"])
                    removed += 1
                    entries.remove(e)
                except OSError as _exc:
                    logger.warning("[prune_cache] gagal mengakses berkas/direktori: %s", _exc)
                    pass

    # Hapus LRU jika total ukuran melebihi batas
    total_bytes = sum(e["size"] for e in entries)
    max_bytes = int(max_mb * 1024 * 1024)

    if total_bytes > max_bytes:
        # Urutkan dari paling lama diakses
        entries.sort(key=lambda e: e["atime"])
        for e in entries:
            if total_bytes <= max_bytes:
                break
            try:
                os.remove(e["path"])
                total_bytes -= e["size"]
                removed += 1
            except OSError as _exc:
                logger.warning("[prune_cache] gagal mengakses berkas/direktori: %s", _exc)
                pass

    return removed


def cache_stats(project_id: str) -> Dict[str, Any]:
    """Statistik cache proyek: jumlah entry, total ukuran MB, entry terlama."""
    paths = _get_paths(project_id)
    cache_dir = paths.cache_dir
    if not os.path.isdir(cache_dir):
        return {"count": 0, "size_mb": 0.0, "oldest_age_days": None}

    total_size = 0
    count = 0
    oldest_mtime = float("inf")
    for fname in os.listdir(cache_dir):
        fpath = os.path.join(cache_dir, fname)
        if os.path.isfile(fpath):
            stat = os.stat(fpath)
            total_size += stat.st_size
            count += 1
            if stat.st_mtime < oldest_mtime:
                oldest_mtime = stat.st_mtime

    age_days = (time.time() - oldest_mtime) / 86400.0 if count > 0 else None
    return {
        "count": count,
        "size_mb": round(total_size / (1024 * 1024), 2),
        "oldest_age_days": round(age_days, 1) if age_days is not None else None,
    }


# ---------------------------------------------------------------------------
# Global Cache Size Limiter (untuk maps/earth_assets.py & maps/maps_3d.py)
# ---------------------------------------------------------------------------

class BoundedLRUCache:
    """
    Cache dict dengan batas ukuran (item count).
    Saat batas tercapai, hapus entri terlama (LRU).
    Thread-safe tidak dijamin — cukup untuk penggunaan single-thread renderer.
    """

    def __init__(self, maxsize: int = 64):
        self._maxsize = max(1, maxsize)
        self._store: Dict[Any, Any] = {}
        self._order: List[Any] = []  # LRU: indeks 0 = terlama

    def get(self, key: Any, default: Any = None) -> Any:
        if key in self._store:
            # Update LRU order
            self._order.remove(key)
            self._order.append(key)
            return self._store[key]
        return default

    def set(self, key: Any, value: Any) -> None:
        if key in self._store:
            self._order.remove(key)
        elif len(self._store) >= self._maxsize:
            # Evict terlama
            evict_key = self._order.pop(0)
            del self._store[evict_key]
        self._store[key] = value
        self._order.append(key)

    def __contains__(self, key: Any) -> bool:
        return key in self._store

    def __len__(self) -> int:
        return len(self._store)

    def clear(self) -> None:
        self._store.clear()
        self._order.clear()

    def __getitem__(self, key: Any) -> Any:
        return self._store[key]

    def __setitem__(self, key: Any, value: Any) -> None:
        self.set(key, value)

    def keys(self):
        return self._store.keys()

    def values(self):
        return self._store.values()

    def items(self):
        return self._store.items()

    def pop(self, key: Any, *args) -> Any:
        if key in self._order:
            self._order.remove(key)
        return self._store.pop(key, *args)


# ---------------------------------------------------------------------------
# Episode Production Orchestrator (DocuProject)
# ---------------------------------------------------------------------------

@dataclass
class AuditReport:
    ok: bool
    project_id: str
    total_scenes: int
    duration_s: float
    missing_assets: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)


class DocuProject:
    """
    Orkestrator produksi episode dokumenter per-proyek:
      - Versioning otomatis di projects/<slug>/output/history/scene_v001.json
      - Rollback ke versi revisi sebelumnya
      - Audit aset & durasi pra-render
      - Generator varian multi-aspek (16:9 <-> 9:16)
    """

    def __init__(self, project_id: str) -> None:
        self.project_id = project_id
        self.paths = _get_paths(project_id)
        self.history_dir = os.path.join(self.paths.output_dir, "history")

    @classmethod
    def create(
        cls,
        name: str,
        fps: int = 30,
        aspect: str = "16:9",
        locale: str = "auto",
        tags: Optional[List[str]] = None,
        initial_scene: Optional[Dict[str, Any]] = None,
    ) -> "DocuProject":
        meta = create_project(name, fps=fps, aspect=aspect, locale=locale, tags=tags, initial_scene=initial_scene)
        return cls(meta.project_id)

    def ensure_dirs(self) -> None:
        self.paths.ensure_dirs()
        os.makedirs(self.history_dir, exist_ok=True)

    def load_scene(self) -> Dict[str, Any]:
        return load_project(self.project_id)

    def _next_version_num(self) -> int:
        os.makedirs(self.history_dir, exist_ok=True)
        nums = []
        for fn in os.listdir(self.history_dir):
            m = re.match(r"scene_v(\d+)\.json$", fn)
            if m:
                nums.append(int(m.group(1)))
        return (max(nums) + 1) if nums else 1

    def save_scene(self, scene_data: Dict[str, Any], note: str = "") -> str:
        """Simpan scene.json dan buat checkpoint bernomor di output/history/scene_vNNN.json."""
        self.ensure_dirs()
        ver = self._next_version_num()
        ver_path = os.path.join(self.history_dir, f"scene_v{ver:03d}.json")
        clean = {k: v for k, v in scene_data.items() if not k.startswith("_")}
        if note:
            clean = dict(clean)
            meta = dict(clean.get("meta") or {})
            meta["_revision_note"] = note
            clean["meta"] = meta
        with open(ver_path, "w", encoding="utf-8") as f:
            json.dump(clean, f, indent=2, ensure_ascii=False)
        return save_project(self.project_id, clean, backup=False)

    def list_history(self) -> List[Dict[str, Any]]:
        if not os.path.isdir(self.history_dir):
            return []
        out = []
        for fn in sorted(os.listdir(self.history_dir)):
            m = re.match(r"scene_v(\d+)\.json$", fn)
            if m:
                fp = os.path.join(self.history_dir, fn)
                out.append({"version": int(m.group(1)), "filename": fn, "path": fp, "size": os.path.getsize(fp)})
        return out

    def rollback_scene(self, version: int) -> Dict[str, Any]:
        """Kembalikan scene.json ke versi history tertentu."""
        target = os.path.join(self.history_dir, f"scene_v{int(version):03d}.json")
        if not os.path.isfile(target):
            raise FileNotFoundError(f"Versi checkpoint scene_v{int(version):03d}.json tidak ditemukan.")
        with open(target, "r", encoding="utf-8") as f:
            data = json.load(f)
        save_project(self.project_id, data, backup=True)
        return data

    def _resolve_candidate(self, path_str: str) -> bool:
        if not path_str:
            return False
        for cand in (
            path_str,
            os.path.join(self.paths.root, path_str),
            os.path.join(self.paths.media_dir, path_str),
            os.path.join(self.paths.audio_dir, path_str),
            os.path.join(self.paths.assets_dir, path_str),
            os.path.join(_ENGINE_ROOT, path_str),
        ):
            if os.path.isfile(cand):
                return True
        return False

    def audit_project(self) -> AuditReport:
        """Validasi keberadaan aset (media, audio, font) & hitung total durasi episode."""
        data = self.load_scene()
        meta = data.get("meta") or {}
        scenes = data.get("scenes") or []
        missing: List[str] = []
        warnings: List[str] = []
        errors: List[str] = []

        if not scenes:
            warnings.append("Daftar 'scenes' masih kosong.")

        total_dur = max([float(sc.get("end", 0.0)) for sc in scenes if isinstance(sc, dict)], default=0.0)

        for ak in ("audio", "vo", "bgm"):
            val = meta.get(ak)
            if isinstance(val, str) and val.strip() and not self._resolve_candidate(val):
                missing.append(f"{ak}: {val}")

        for fk in ("font", "font_heading", "font_body"):
            val = meta.get(fk)
            if isinstance(val, str) and (val.endswith(".ttf") or val.endswith(".otf")) and not self._resolve_candidate(val):
                missing.append(f"{fk}: {val}")

        for idx, sc in enumerate(scenes, start=1):
            if not isinstance(sc, dict):
                errors.append(f"Scene #{idx} bukan object.")
                continue
            for mk in ("image", "video", "polaroidEvidence", "polaroidCard", "archiveFrame"):
                for item in (sc.get(mk) or []):
                    if isinstance(item, dict) and item.get("src"):
                        if not self._resolve_candidate(str(item["src"])):
                            missing.append(f"scene[{idx}].{mk}: {item['src']}")
            for sfx_ev in (sc.get("sfx") or []):
                if isinstance(sfx_ev, dict) and sfx_ev.get("src"):
                    if not self._resolve_candidate(str(sfx_ev["src"])):
                        missing.append(f"scene[{idx}].sfx: {sfx_ev['src']}")

        ok = (len(errors) == 0) and (len(missing) == 0)
        return AuditReport(
            ok=ok,
            project_id=self.project_id,
            total_scenes=len(scenes),
            duration_s=round(total_dur, 2),
            missing_assets=missing,
            warnings=warnings,
            errors=errors,
        )

    def export_aspect_variant(self, target_aspect: str = "9:16") -> str:
        """
        Konversi scene.json utama menjadi varian aspek (mis. 9:16 Shorts/Reels)
        dengan penyesuaian resolusi, skala font caption, dan safe margin UI.
        """
        data = {k: v for k, v in self.load_scene().items() if not k.startswith("_")}
        is_portrait = str(target_aspect).strip() in ("9:16", "portrait")
        w, h = (1080, 1920) if is_portrait else (1920, 1080)
        meta = dict(data.get("meta") or {})
        meta["width"] = w
        meta["height"] = h
        meta["aspect"] = "9:16" if is_portrait else "16:9"
        meta["caption_scale"] = 1.18 if is_portrait else 1.0
        meta["safe_margin_y"] = [0.14, 0.80] if is_portrait else [0.05, 0.94]
        data["meta"] = meta

        out_scenes: List[Dict[str, Any]] = []
        for sc in data.get("scenes") or []:
            if not isinstance(sc, dict):
                out_scenes.append(sc)
                continue
            nsc = dict(sc)
            for cap in (nsc.get("caption") or []):
                if isinstance(cap, dict):
                    if is_portrait:
                        cap["style"] = cap.get("style") or "shorts_pop"
                        cap["font_size"] = int(round(float(cap.get("font_size", 42)) * 1.15))
                        cap["y"] = min(0.78, max(0.20, float(cap.get("y", 0.74))))
                    else:
                        cap["y"] = float(cap.get("y", 0.88))
            for key in ("stickyNote", "docCard", "statCounter", "newsClip", "maskedTitle"):
                for item in (nsc.get(key) or []):
                    if isinstance(item, dict) and isinstance(item.get("pos"), list) and len(item["pos"]) >= 2:
                        px, py = float(item["pos"][0]), float(item["pos"][1])
                        if is_portrait:
                            item["pos"] = [min(0.86, max(0.14, px)), min(0.76, max(0.16, py))]
            out_scenes.append(nsc)
        data["scenes"] = out_scenes

        tag = "9x16" if is_portrait else "16x9"
        out_path = os.path.join(self.paths.root, f"scene_{tag}.json")
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        return out_path


def export_clean_engine_zip(out_zip: str = "proyek_dokumenter_clean.zip", include_projects: bool = False) -> str:
    """Kemas seluruh engine menjadi arsip ZIP bersih tanpa __pycache__ atau file sementara."""
    import zipfile
    abs_out = os.path.abspath(out_zip)
    skip_dirs = {"__pycache__", ".git", ".pytest_cache", ".render_cache"}
    if not include_projects:
        skip_dirs.add("projects")
    with zipfile.ZipFile(abs_out, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, dirs, files in os.walk(_ENGINE_ROOT):
            dirs[:] = [d for d in dirs if d not in skip_dirs]
            for fn in files:
                if fn.endswith((".pyc", ".pyo")) or fn == "_dryrun_verify.py":
                    continue
                fp = os.path.join(root, fn)
                if os.path.abspath(fp) == abs_out:
                    continue
                rel = os.path.relpath(fp, _ENGINE_ROOT)
                zf.write(fp, rel)
    return abs_out


# ---------------------------------------------------------------------------
# CLI Debug Helper
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import sys
    cmd = sys.argv[1] if len(sys.argv) > 1 else "list"

    if cmd == "list":
        projs = list_projects()
        if not projs:
            print("Belum ada proyek. Gunakan 'create <nama>' untuk membuat proyek baru.")
        for p in projs:
            print(f"  [{p.project_id}] {p.title}  ({p.aspect}, {p.fps}fps, locale={p.locale})")

    elif cmd == "create" and len(sys.argv) > 2:
        name = " ".join(sys.argv[2:])
        meta = create_project(name)
        print(f"✓ Proyek dibuat: {meta.project_id}")
        print(f"  Direktori: {os.path.join(PROJECTS_DIR, meta.project_id)}")

    elif cmd == "audit" and len(sys.argv) > 2:
        pid = sys.argv[2]
        rep = DocuProject(pid).audit_project()
        print(f"Audit [{rep.project_id}]: ok={rep.ok} | scenes={rep.total_scenes} | dur={rep.duration_s}s")
        for m in rep.missing_assets:
            print(f"  [MISSING] {m}")
        for w in rep.warnings:
            print(f"  [WARN]    {w}")

    elif cmd == "package":
        out_zip = sys.argv[2] if len(sys.argv) > 2 else "proyek_dokumenter_clean.zip"
        res_zip = export_clean_engine_zip(out_zip)
        print(f"✓ Paket bersih dibuat: {res_zip}")

    elif cmd == "cache" and len(sys.argv) > 2:
        pid = sys.argv[2]
        stats = cache_stats(pid)
        print(f"Cache stats untuk '{pid}':")
        print(f"  Entri  : {stats['count']}")
        print(f"  Ukuran : {stats['size_mb']} MB")
        print(f"  Terlama: {stats['oldest_age_days']} hari")

    elif cmd == "prune" and len(sys.argv) > 2:
        pid = sys.argv[2]
        max_mb = float(sys.argv[3]) if len(sys.argv) > 3 else DEFAULT_CACHE_MAX_MB
        n = prune_cache(pid, max_mb=max_mb)
        print(f"✓ {n} file cache dihapus dari proyek '{pid}'")

    else:
        print("Penggunaan: python -m core.project_manager [list|create <nama>|audit <id>|package [out.zip]|cache <id>|prune <id> [max_mb]]")
