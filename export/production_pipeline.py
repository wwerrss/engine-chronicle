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
    export_nle: Optional[str] = None,
    build_pack: bool = False,
    channel: str = "GarisPetaID",
    publish_pack_dir: str = "publish_pack",
) -> Dict[str, Any]:
    """
    Pipeline Produksi Master Chronicle V3:
      1. Export Visual Storyboard Contact Sheet (storyboard.png)
      2. Mix & Normalize Broadcast Audio Master (-14.0 LUFS stereo WAV)
      3. Adaptasi & Render Multi-Format (16:9, 9:16, 1:1, 4:5) + opsional NLE XML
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
    engine_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    render_script = os.path.join(engine_root, "render.py")
    if not os.path.isfile(render_script):
        render_script = os.path.join(base_dir, "render.py")
    geojson_cand = next((c for c in (
        os.path.join(engine_root, "assets", "earth", "ne_50m_admin_0_countries.geojson"),
        os.path.join(engine_root, "ne_50m_admin_0_countries.geojson"),
        os.path.join(engine_root, "assets", "earth", "ne_110m_countries.geojson"),
    ) if os.path.isfile(c)), "")
    deliverables: List[Dict[str, Any]] = []
    for fmt in formats:
        tag = fmt.replace(":", "x")
        adapted = adapt_scene_format(scene_data, aspect=fmt)
        scene_json_path = os.path.join(out_dir, f"scene_{tag}.json")
        with open(scene_json_path, "w", encoding="utf-8") as f:
            json.dump(adapted, f, indent=2, ensure_ascii=False)

        mp4_path = os.path.join(out_dir, f"chronicle_{tag}.mp4")
        rendered_ok = False
        if render_video and os.path.isfile(render_script):
            cmd = [
                sys.executable,
                render_script,
                "--scene",
                scene_json_path,
                "--audio",
                wav_path,
                "--out",
                mp4_path,
                "--skip-validate",
            ]
            if os.path.isfile(geojson_cand):
                cmd.extend(["--geojson", geojson_cand])
            if proxy:
                cmd.append("--proxy")
            proc = subprocess.run(cmd, cwd=base_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            rendered_ok = proc.returncode == 0 and os.path.isfile(mp4_path)

        nle_files: Dict[str, str] = {}
        if export_nle:
            from export.nle_exporter import export_fcpxml, export_premiere_xml
            if export_nle in ("fcpxml", "all"):
                fcpx = os.path.join(out_dir, f"chronicle_{tag}.fcpxml")
                export_fcpxml(adapted, stems_dir=out_dir, out_path=fcpx, scenes_dir=base_dir)
                nle_files["fcpxml"] = fcpx
            if export_nle in ("premiere", "all"):
                pxml = os.path.join(out_dir, f"chronicle_{tag}_premiere.xml")
                export_premiere_xml(adapted, stems_dir=out_dir, out_path=pxml, scenes_dir=base_dir)
                nle_files["premiere"] = pxml

        deliverables.append({
            "aspect": fmt,
            "width": adapted["meta"]["width"],
            "height": adapted["meta"]["height"],
            "scene_json": scene_json_path,
            "video_mp4": mp4_path if rendered_ok else None,
            "rendered": rendered_ok,
            "nle": nle_files or None,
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

    if build_pack:
        try:
            from export.publish_pack_builder import build_publish_pack

            main_vid = next((d.get("video_mp4") for d in deliverables if d.get("aspect") == "16:9" and d.get("video_mp4")), None)
            shorts_vid = next((d.get("video_mp4") for d in deliverables if d.get("aspect") == "9:16" and d.get("video_mp4")), None)
            manifest["publish_pack"] = build_publish_pack(
                scene_data=scene_data,
                main_mp4=main_vid,
                shorts_mp4=shorts_vid,
                storyboard_png=sb_path,
                channel=channel,
                out_root=publish_pack_dir,
            )
        except Exception as _exc:
            logger.warning("[run_production_pipeline] gagal membangun publish pack: %s", _exc)

    manifest_path = os.path.join(out_dir, "manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)
    manifest["manifest_json"] = manifest_path
    return manifest
