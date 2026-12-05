from __future__ import annotations
import logging

import copy
import inspect
import json
import os
import subprocess
import sys
from typing import Any, Dict, List, Sequence, Tuple

from audio_engine import render_broadcast_audio_track
from export.storyboard_generator import render_storyboard_sheet
logger = logging.getLogger(__name__)

FORMAT_DIMENSIONS: Dict[str, Tuple[int, int]] = {
    "16:9": (1920, 1080),
    "9:16": (1080, 1920),
    "1:1": (1080, 1080),
    "4:5": (1080, 1350),
}


def adapt_scene_format(scene_data: Dict[str, Any], aspect: str = "16:9") -> Dict[str, Any]:
    """
    Adaptasi scene.json ke target rasio aspek (16:9, 9:16, 1:1, 4:5) secara aman
    dengan mempertahankan posisi relatif dan safe zone broadcast.
    """
    cloned = copy.deepcopy(scene_data)
    w, h = FORMAT_DIMENSIONS.get(aspect, (1920, 1080))

    try:
        from core.layout_engine import adapt_scene_to_aspect
        sig = inspect.signature(adapt_scene_to_aspect)
        if len(sig.parameters) >= 2:
            res = adapt_scene_to_aspect(cloned, aspect)
            if isinstance(res, dict):
                cloned = res
    except Exception as _exc:
        logger.warning("[adapt_scene_format] gagal memuat modul opsional (core.layout_engine): %s", _exc)
        pass

    meta = cloned.setdefault("meta", {})
    meta["width"] = int(w)
    meta["height"] = int(h)
    meta["aspect"] = aspect
    return cloned


def run_production_pipeline(
    scene_data: Dict[str, Any],
    out_dir: str = "build_v3",
    formats: Sequence[str] = ("16:9",),
    render_video: bool = True,
    proxy: bool = False,
    base_dir: str = ".",
) -> Dict[str, Any]:
    """
    Pipeline Produksi Master Chronicle V3:
      1. Export Visual Storyboard Contact Sheet (storyboard.png)
      2. Mix & Normalize Broadcast Audio Master (-14.0 LUFS stereo WAV)
      3. Adaptasi & Render Multi-Format (16:9, 9:16, 1:1, 4:5)
      4. Tulis Production Manifest JSON (manifest.json)
    """
    os.makedirs(out_dir, exist_ok=True)
    meta = scene_data.get("meta", {})
    duration_sec = float(meta.get("duration", 6.0))

    # 1. Storyboard Contact Sheet
    sb_path = os.path.join(out_dir, "storyboard.png")
    render_storyboard_sheet(scene_data, out_png_path=sb_path)

    # 2. Broadcast Audio Master (-14 LUFS)
    wav_path = os.path.join(out_dir, "audio_master_lufs.wav")
    audio_info = render_broadcast_audio_track(
        scene_data=scene_data,
        duration_sec=duration_sec,
        out_wav_path=wav_path,
        base_dir=base_dir,
    )

    # 3. Multi-Format Scene & Video Render
    deliverables: List[Dict[str, Any]] = []
    for fmt in formats:
        tag = fmt.replace(":", "x")
        adapted = adapt_scene_format(scene_data, aspect=fmt)
        scene_json_path = os.path.join(out_dir, f"scene_{tag}.json")
        with open(scene_json_path, "w", encoding="utf-8") as f:
            json.dump(adapted, f, indent=2, ensure_ascii=False)

        mp4_path = os.path.join(out_dir, f"chronicle_{tag}.mp4")
        rendered_ok = False
        if render_video and os.path.isfile(os.path.join(base_dir, "render.py")):
            cmd = [
                sys.executable,
                os.path.join(base_dir, "render.py"),
                "--scene",
                scene_json_path,
                "--audio",
                wav_path,
                "--out",
                mp4_path,
                "--skip-validate",
            ]
            if proxy:
                cmd.append("--proxy")
            proc = subprocess.run(cmd, cwd=base_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            rendered_ok = proc.returncode == 0 and os.path.isfile(mp4_path)

        deliverables.append({
            "aspect": fmt,
            "width": adapted["meta"]["width"],
            "height": adapted["meta"]["height"],
            "scene_json": scene_json_path,
            "video_mp4": mp4_path if rendered_ok else None,
            "rendered": rendered_ok,
        })

    manifest = {
        "engine": "Chronicle Engine V3",
        "title": meta.get("title", "Untitled Documentary"),
        "duration_sec": duration_sec,
        "storyboard_png": sb_path,
        "audio_master": {
            "wav_path": wav_path,
            "integrated_lufs": round(float(audio_info.get("integrated_lufs", -14.0)), 2),
            "true_peak_db": round(float(audio_info.get("true_peak_db", -1.0)), 2),
            "sample_rate": int(audio_info.get("sample_rate", 48000)),
        },
        "deliverables": deliverables,
    }

    manifest_path = os.path.join(out_dir, "manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)
    manifest["manifest_json"] = manifest_path
    return manifest
