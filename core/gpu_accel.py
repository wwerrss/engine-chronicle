# -*- coding: utf-8 -*-
"""
core/gpu_accel.py - Fondasi Akselerasi GPU (PyTorch CUDA) & Deteksi NVENC
=========================================================================
Menyediakan utilitas device CUDA/CPU, deteksi encoder FFmpeg (h264_nvenc vs libx264),
serta primitif tensor GPU (bilinear sampling, gaussian blur, tilt-shift, bloom)
dengan fallback CPU yang identik dan aman.
"""
from __future__ import annotations
import logging

import shutil
import subprocess
from functools import lru_cache
from typing import Optional, Tuple

import numpy as np
from PIL import Image
logger = logging.getLogger(__name__)

try:
    import torch
    import torch.nn.functional as F
    _TORCH_OK = True
except Exception as _exc:
    logger.warning("[module_init] gagal memuat modul opsional (torch, torch.nn.functional): %s", _exc)
    torch = None  # type: ignore
    F = None      # type: ignore
    _TORCH_OK = False


@lru_cache(maxsize=1)
def get_device(prefer_gpu: bool = True) -> str:
    """Kembalikan 'cuda' jika PyTorch + GPU tersedia, selain itu 'cpu'."""
    if prefer_gpu and _TORCH_OK and torch.cuda.is_available():
        return "cuda"
    return "cpu"


def gpu_info() -> dict:
    dev = get_device()
    info = {"torch_available": _TORCH_OK, "device": dev, "gpu_name": None, "vram_gb": 0.0}
    if dev == "cuda" and _TORCH_OK:
        props = torch.cuda.get_device_properties(0)
        info["gpu_name"] = props.name
        info["vram_gb"] = round(props.total_memory / (1024 ** 3), 2)
    return info


@lru_cache(maxsize=4)
def _ffmpeg_has_encoder(ffmpeg_bin: str, encoder: str) -> bool:
    try:
        out = subprocess.check_output(
            [ffmpeg_bin, "-hide_banner", "-encoders"],
            text=True,
            stderr=subprocess.STDOUT,
            timeout=5,
        )
        return encoder in out
    except Exception as _exc:
        logger.warning("[_ffmpeg_has_encoder] gagal menjalankan/menghentikan subproses: %s", _exc)
        return False


def resolve_ffmpeg_and_encoder(requested: str = "auto") -> Tuple[str, str]:
    """
    Pilih binary ffmpeg terbaik dan encoder ('h264_nvenc' atau 'libx264').
    Di Colab, /usr/bin/ffmpeg biasanya punya h264_nvenc, sedangkan imageio-ffmpeg kadang tidak.
    """
    sys_ffmpeg = shutil.which("ffmpeg")
    img_ffmpeg = None
    try:
        import imageio_ffmpeg
        img_ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as _exc:
        logger.warning("[resolve_ffmpeg_and_encoder] gagal memuat modul opsional (imageio_ffmpeg): %s", _exc)
        pass

    candidates = [c for c in (sys_ffmpeg, img_ffmpeg) if c]
    if not candidates:
        raise RuntimeError("FFmpeg tidak ditemukan di sistem maupun imageio-ffmpeg.")

    req = (requested or "auto").strip().lower()
    has_gpu = get_device() == "cuda"

    if req in ("auto", "h264_nvenc", "nvenc"):
        if has_gpu or req in ("h264_nvenc", "nvenc"):
            for bin_path in candidates:
                if _ffmpeg_has_encoder(bin_path, "h264_nvenc"):
                    return bin_path, "h264_nvenc"
        if req in ("h264_nvenc", "nvenc"):
            print("[gpu_accel] Peringatan: h264_nvenc tidak tersedia, fallback ke libx264.")

    return candidates[0], "libx264"


def numpy_to_tensor(arr: np.ndarray, device: Optional[str] = None):
    """Konversi array HxWxC float32/uint8 -> tensor (1, C, H, W) float32 di GPU/CPU."""
    if not _TORCH_OK:
        raise RuntimeError("PyTorch tidak terpasang.")
    dev = device or get_device()
    t = torch.from_numpy(np.ascontiguousarray(arr))
    if t.dtype == torch.uint8:
        t = t.float() / 255.0
    else:
        t = t.float()
    if t.ndim == 2:
        t = t.unsqueeze(-1)
    return t.permute(2, 0, 1).unsqueeze(0).to(dev, non_blocking=True)


def tensor_to_numpy_u8(t) -> np.ndarray:
    """Konversi tensor (1, C, H, W) [0..1] -> numpy HxWxC uint8."""
    arr = t.squeeze(0).permute(1, 2, 0).clamp(0.0, 1.0).mul(255.0).byte().cpu().numpy()
    return arr


def gpu_gaussian_blur(img: Image.Image, radius: float) -> Image.Image:
    """Gaussian blur cepat di GPU (fallback ke PIL jika CPU)."""
    if radius <= 0.2:
        return img
    if get_device() != "cuda" or not _TORCH_OK:
        from PIL import ImageFilter
        return img.filter(ImageFilter.GaussianBlur(radius=radius))

    arr = np.asarray(img, dtype=np.uint8)
    t = numpy_to_tensor(arr, "cuda")
    k = max(3, int(round(radius * 3.0)) | 1)
    sigma = max(0.3, float(radius) * 0.5)
    coords = torch.arange(k, device="cuda", dtype=torch.float32) - (k - 1) * 0.5
    g1d = torch.exp(-(coords ** 2) / (2.0 * sigma * sigma))
    g1d = g1d / g1d.sum()

    c = t.shape[1]
    kx = g1d.view(1, 1, 1, k).expand(c, 1, 1, k)
    ky = g1d.view(1, 1, k, 1).expand(c, 1, k, 1)
    pad = k // 2
    t = F.pad(t, (pad, pad, pad, pad), mode="reflect")
    t = F.conv2d(t, kx, groups=c)
    t = F.conv2d(t, ky, groups=c)
    out = tensor_to_numpy_u8(t)
    return Image.fromarray(out, mode=img.mode)
