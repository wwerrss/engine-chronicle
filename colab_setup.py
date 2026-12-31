# -*- coding: utf-8 -*-
"""
colab_setup.py — Smart Google Colab & Local Runtime Configurator
==================================================================
Mengotomatisasi deteksi hardware (GPU/CPU/RAM), profil akselerasi render,
integrasi opsional Google Drive, dan health check dependensi/aset.
"""
from __future__ import annotations
import logging

import importlib
import json
import os
import shutil
import subprocess
import sys
from typing import Any, Dict, List, Optional
logger = logging.getLogger(__name__)

_ROOT = os.path.dirname(os.path.abspath(__file__))


def detect_hardware() -> Dict[str, Any]:
    """Deteksi GPU NVIDIA, jumlah core CPU, dan total RAM sistem."""
    cpu_cores = os.cpu_count() or 2
    ram_gb = 4.0
    if os.path.isfile("/proc/meminfo"):
        try:
            with open("/proc/meminfo", "r", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("MemTotal:"):
                        kb = int(line.split()[1])
                        ram_gb = round(kb / (1024.0 * 1024.0), 2)
                        break
        except Exception as _exc:
            logger.warning("[detect_hardware] gagal mengakses berkas/direktori: %s", _exc)
            pass
    else:
        try:
            import ctypes
            class _MEMSTAT(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]
            st = _MEMSTAT()
            st.dwLength = ctypes.sizeof(st)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
            ram_gb = round(st.ullTotalPhys / (1024.0 ** 3), 2)
        except Exception as _exc:
            logger.warning("[detect_hardware] gagal menjalankan _MEMSTAT(): %s", _exc)
            pass

    gpu_name: Optional[str] = None
    gpu_vram_mb = 0
    if shutil.which("nvidia-smi"):
        try:
            out = subprocess.check_output(
                ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                text=True, stderr=subprocess.DEVNULL, timeout=5,
            ).strip()
            if out:
                parts = [p.strip() for p in out.splitlines()[0].split(",")]
                gpu_name = parts[0]
                if len(parts) > 1 and parts[1].isdigit():
                    gpu_vram_mb = int(parts[1])
        except Exception as _exc:
            logger.warning("[detect_hardware] gagal menjalankan/menghentikan subproses: %s", _exc)
            pass

    gpu_available = bool(gpu_name)
    encoder = "h264_nvenc" if gpu_available else "libx264"
    workers = max(1, min(8, cpu_cores - 1 if cpu_cores > 2 else 1))
    ssaa_rec = 2 if ram_gb >= 8.0 else 1

    return {
        "platform": sys.platform,
        "python_version": sys.version.split()[0],
        "cpu_cores": cpu_cores,
        "ram_gb": ram_gb,
        "gpu_available": gpu_available,
        "gpu_name": gpu_name,
        "gpu_vram_mb": gpu_vram_mb,
        "recommended_encoder": encoder,
        "recommended_workers": workers,
        "recommended_ssaa": ssaa_rec,
    }


def _ensure_symlink_or_copy(local_path: str, drive_path: str, is_dir: bool = True) -> bool:
    try:
        os.makedirs(os.path.dirname(drive_path), exist_ok=True)
        if is_dir:
            os.makedirs(drive_path, exist_ok=True)
            if os.path.islink(local_path):
                return True
            if os.path.isdir(local_path):
                for item in os.listdir(local_path):
                    src = os.path.join(local_path, item)
                    dst = os.path.join(drive_path, item)
                    if not os.path.exists(dst):
                        if os.path.isdir(src):
                            shutil.copytree(src, dst)
                        else:
                            shutil.copy2(src, dst)
                shutil.rmtree(local_path, ignore_errors=True)
            os.symlink(drive_path, local_path)
            return True
        else:
            if not os.path.isfile(drive_path) and os.path.isfile(local_path):
                shutil.copy2(local_path, drive_path)
            elif not os.path.isfile(drive_path):
                with open(drive_path, "w", encoding="utf-8") as f:
                    f.write("{}")
            if os.path.islink(local_path):
                return True
            if os.path.isfile(local_path):
                os.remove(local_path)
            os.symlink(drive_path, local_path)
            return True
    except Exception as _exc:
        logger.warning("[_ensure_symlink_or_copy] gagal mengakses berkas/direktori: %s", _exc)
        return False


def health_check(install_missing: bool = False) -> Dict[str, Any]:
    """Periksa ffmpeg, modul inti, dan ketersediaan folder aset."""
    ffmpeg_ok = bool(shutil.which("ffmpeg"))
    if not ffmpeg_ok:
        try:
            import imageio_ffmpeg
            exe = imageio_ffmpeg.get_ffmpeg_exe()
            ffmpeg_ok = bool(exe and os.path.isfile(exe))
        except Exception:
            ffmpeg_ok = False
    req_path = os.path.join(_ROOT, "requirements.txt")
    if install_missing and os.path.isfile(req_path):
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-r", req_path], check=False)

    core_modules = [
        "render",
        "core.smart_director_v2",
        "audio_engine",
        "maps.geo_resolver",
        "core.project_manager",
    ]
    modules_status: Dict[str, bool] = {}
    if _ROOT not in sys.path:
        sys.path.insert(0, _ROOT)
    for mod in core_modules:
        try:
            importlib.import_module(mod)
            modules_status[mod] = True
        except Exception as _exc:
            logger.warning("[health_check] gagal memuat plugin/modul dinamis: %s", _exc)
            modules_status[mod] = False

    yt_tools = {}
    for _yt_mod in ("yt_dlp", "youtube_transcript_api"):
        try:
            importlib.import_module(_yt_mod)
            yt_tools[_yt_mod] = True
        except Exception:
            yt_tools[_yt_mod] = False
    yt_tools["yt_dlp_cli"] = bool(shutil.which("yt-dlp"))

    expected_dirs = ["assets/sfx", "assets/textures", "assets/bgm", "assets/fonts", "assets/youtube_cache"]
    os.makedirs(os.path.join(_ROOT, "assets", "youtube_cache"), exist_ok=True)
    assets_status = {d: os.path.isdir(os.path.join(_ROOT, d)) for d in expected_dirs}

    return {
        "ffmpeg_available": ffmpeg_ok,
        "modules": modules_status,
        "assets": assets_status,
        "youtube_tools": yt_tools,
        "all_modules_ok": all(modules_status.values()),
    }


def setup_colab_environment(
    use_drive: bool = False,
    drive_base: str = "/content/drive/MyDrive/DocuEngine",
    install_requirements: bool = False,
    write_config: bool = True,
) -> Dict[str, Any]:
    """
    Siapkan lingkungan Colab/lokal dalam satu panggilan:
      - Deteksi hardware & simpan `runtime_config.json`
      - Opsional sinkronisasi `projects/` & `assets/geo_cache.json` ke Google Drive
      - Jalankan quick health check
    """
    hw = detect_hardware()
    drive_synced = False
    if use_drive and os.path.isdir("/content"):
        try:
            from google.colab import drive  # type: ignore
            if not os.path.isdir("/content/drive/MyDrive"):
                drive.mount("/content/drive")
        except Exception as _exc:
            logger.warning("[setup_colab_environment] gagal memuat modul opsional (google.colab): %s", _exc)
            pass
        if os.path.isdir(os.path.dirname(drive_base)) or os.path.isdir("/content/drive/MyDrive"):
            os.makedirs(drive_base, exist_ok=True)
            ok_proj = _ensure_symlink_or_copy(os.path.join(_ROOT, "projects"), os.path.join(drive_base, "projects"), is_dir=True)
            ok_geo = _ensure_symlink_or_copy(os.path.join(_ROOT, "assets", "geo_cache.json"), os.path.join(drive_base, "geo_cache.json"), is_dir=False)
            drive_synced = ok_proj or ok_geo

    hc = health_check(install_missing=install_requirements)
    cfg = {
        "hardware": hw,
        "drive_synced": drive_synced,
        "drive_base": drive_base if drive_synced else None,
        "health": hc,
    }
    if write_config:
        cfg_path = os.path.join(_ROOT, "runtime_config.json")
        with open(cfg_path, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
    return cfg


if __name__ == "__main__":
    res = setup_colab_environment(use_drive=False, install_requirements=False)
    print(json.dumps(res, indent=2, ensure_ascii=False))
