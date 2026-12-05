# -*- coding: utf-8 -*-
"""
export/scene_cache_renderer.py - Per-Scene Hash Caching & Fast Draft Mode
===========================================================================
- Menghitung hash unik per scene.
- Jika scene tidak berubah, klip video diambil instan dari cache proyek/.render_cache/.
- Mendukung mode --draft (720p, SSAA 1, preset cepat) vs --final (1080p, SSAA 2).
- Terintegrasi dengan core.project_manager untuk isolasi multi-proyek.
"""
from __future__ import annotations
import logging

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any, Dict, List, Optional
logger = logging.getLogger(__name__)

try:
    from core.project_manager import get_paths as _pm_get_paths
except Exception as _exc:
    logger.warning("[module_init] gagal memuat modul opsional (core.project_manager): %s", _exc)
    _pm_get_paths = None

try:
    from maps.earth_assets import resolve_geojson_path as _resolve_geojson_path
except Exception as _exc:
    logger.warning("[module_init] gagal memuat modul opsional (maps.earth_assets): %s", _exc)
    _resolve_geojson_path = None


def _file_sig(path: Optional[str], base_dir: str = ".") -> str:
    if not path:
        return "none"
    cand = path if os.path.isabs(path) else os.path.join(base_dir, path)
    if os.path.isfile(cand):
        st = os.stat(cand)
        return f"{os.path.abspath(cand)}:{st.st_mtime_ns}:{st.st_size}"
    return f"missing:{path}"


def _scene_hash(
    scene_obj: Dict[str, Any],
    prev_scene_end_cam: Any,
    width: int,
    height: int,
    fps: int,
    ssaa: int,
    draft: bool,
    geojson_path: str,
    base_dir: str,
) -> str:
    asset_sigs = [_file_sig(geojson_path, base_dir)]
    for key in ("image", "video"):
        for item in scene_obj.get(key, []) or []:
            if isinstance(item, dict) and item.get("src"):
                asset_sigs.append(_file_sig(item["src"], base_dir))

    payload = {
        "scene": scene_obj,
        "prev_cam": prev_scene_end_cam,
        "width": width,
        "height": height,
        "fps": fps,
        "ssaa": ssaa,
        "draft": draft,
        "assets": asset_sigs,
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def render_with_scene_cache(
    scene_path: str,
    out_path: str = "output_cached.mp4",
    audio_path: Optional[str] = None,
    draft: bool = False,
    ssaa: Optional[int] = None,
    crf: Optional[int] = None,
    cache_dir: str = ".render_cache",
    geojson_path: str = "ne_50m_admin_0_countries.geojson",
    force_rebuild: bool = False,
    project_id: Optional[str] = None,
) -> Dict[str, Any]:
    t_all = time.time()
    if project_id and _pm_get_paths is not None:
        pp = _pm_get_paths(project_id)
        pp.ensure_dirs()
        if scene_path == "scene.json" or not os.path.isfile(scene_path):
            scene_path = pp.scene_json
        if cache_dir == ".render_cache":
            cache_dir = pp.cache_dir
        if out_path == "output_cached.mp4":
            out_path = os.path.join(pp.output_dir, "output_cached.mp4")

    if _resolve_geojson_path is not None and not os.path.isfile(geojson_path):
        geojson_path = _resolve_geojson_path(geojson_path)

    os.makedirs(cache_dir, exist_ok=True)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    base_dir = os.path.dirname(os.path.abspath(scene_path))

    with open(scene_path, "r", encoding="utf-8") as f:
        doc = json.load(f)

    meta = dict(doc.get("meta") or {})
    scenes: List[Dict[str, Any]] = sorted(doc.get("scenes") or [], key=lambda s: float(s.get("start", 0.0)))
    if not scenes:
        raise ValueError("scene.json tidak memiliki daftar 'scenes'.")

    if draft:
        width = int(meta.get("draft_width", 1280))
        height = int(meta.get("draft_height", 720))
        eff_ssaa = int(ssaa if ssaa is not None else 1)
        eff_crf = int(crf if crf is not None else 25)
    else:
        width = int(meta.get("width", 1920))
        height = int(meta.get("height", 1080))
        eff_ssaa = int(ssaa if ssaa is not None else 2)
        eff_crf = int(crf if crf is not None else 16)

    fps = int(meta.get("fps", 30))
    meta["width"] = width
    meta["height"] = height
    if draft:
        for k_fx in ("dof", "film_grain", "halation", "chromatic_aberration"):
            meta.pop(k_fx, None)

    work_doc = dict(doc, meta=meta, scenes=scenes)
    tmp_dir = tempfile.mkdtemp(prefix="gp_cache_")
    tmp_scene_path = os.path.join(tmp_dir, "work_scene.json")
    with open(tmp_scene_path, "w", encoding="utf-8") as f:
        json.dump(work_doc, f, ensure_ascii=False)

    clip_paths: List[str] = []
    hits = 0
    misses = 0
    render_py = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "render.py")

    try:
        for idx, sc in enumerate(scenes):
            s_start = float(sc.get("start", 0.0))
            s_end = float(sc.get("end", s_start + 5.0))
            dur = max(0.1, round(s_end - s_start, 4))
            prev_cam = scenes[idx - 1].get("cam") if idx > 0 else None

            h = _scene_hash(sc, prev_cam, width, height, fps, eff_ssaa, draft, geojson_path, base_dir)
            cached_clip = os.path.abspath(os.path.join(cache_dir, f"sc_{idx:03d}_{h}.mp4"))

            if not force_rebuild and os.path.isfile(cached_clip) and os.path.getsize(cached_clip) > 1024:
                hits += 1
                print(f"[CACHE HIT]  Scene #{idx+1}/{len(scenes)} ({s_start:.1f}s-{s_end:.1f}s) -> {os.path.basename(cached_clip)}")
            else:
                misses += 1
                print(f"[RENDERING]  Scene #{idx+1}/{len(scenes)} ({s_start:.1f}s-{s_end:.1f}s) | {width}x{height} SSAA={eff_ssaa}...")
                cmd = [
                    sys.executable, render_py,
                    "--scene", tmp_scene_path,
                    "--start", str(s_start),
                    "--limit", str(dur),
                    "--ssaa", str(eff_ssaa),
                    "--crf", str(eff_crf),
                    "--geojson", geojson_path,
                    "--no-audio",
                    "--out", cached_clip,
                ]
                if idx > 0:
                    cmd.append("--skip-validate")
                subprocess.run(cmd, check=True)

            clip_paths.append(cached_clip)

        concat_txt = os.path.join(tmp_dir, "concat.txt")
        with open(concat_txt, "w", encoding="utf-8") as cf:
            for cp in clip_paths:
                cf.write(f"file '{cp}'\n")

        concat_video = os.path.join(tmp_dir, "merged_video.mp4")
        subprocess.run(
            ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", concat_txt, "-c", "copy", concat_video],
            check=True,
        )

        final_audio = audio_path or meta.get("audio")
        if final_audio:
            aud_abs = final_audio if os.path.isabs(final_audio) else os.path.join(base_dir, final_audio)
            if os.path.isfile(aud_abs):
                subprocess.run(
                    [
                        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                        "-i", concat_video, "-i", aud_abs,
                        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest",
                        out_path,
                    ],
                    check=True,
                )
            else:
                shutil.move(concat_video, out_path)
        else:
            shutil.move(concat_video, out_path)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    elapsed = round(time.time() - t_all, 2)
    stats = {
        "out": out_path,
        "mode": "DRAFT" if draft else "FINAL",
        "resolution": f"{width}x{height}",
        "ssaa": eff_ssaa,
        "scenes_total": len(scenes),
        "cache_hits": hits,
        "cache_rendered": misses,
        "elapsed_s": elapsed,
    }
    print(f"[SELESAI] {out_path} | Hit={hits}, Render={misses} | Total waktu={elapsed}s")
    return stats


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Chronicle V6 Cached & Fast-Draft Renderer")
    ap.add_argument("--scene", default="scene.json")
    ap.add_argument("--project", default=None, help="ID proyek di projects/ (isolasi multi-proyek)")
    ap.add_argument("--out", default="output_cached.mp4")
    ap.add_argument("--audio", default=None)
    ap.add_argument("--draft", action="store_true", help="Mode draf cepat (720p, SSAA 1)")
    ap.add_argument("--ssaa", type=int, default=None)
    ap.add_argument("--crf", type=int, default=None)
    ap.add_argument("--cache-dir", default=".render_cache")
    ap.add_argument("--force", action="store_true", help="Abaikan cache dan render ulang semua scene")
    ap.add_argument("--auto-sfx", action="store_true", help="Otomatis racik SFX + auto-ducking BGM bersama VO")
    ap.add_argument("--auto-media", action="store_true", help="Otomatis cari & unduh foto tokoh/arsip dari field query")
    ap.add_argument("--bgm", default="assets/bgm/geopolitics_ambient.wav", help="Musik latar untuk auto-ducking")
    args = ap.parse_args()

    if args.auto_media:
        from auto_media_fetcher import resolve_scene_media
        media_dir = _pm_get_paths(args.project).media_dir if (args.project and _pm_get_paths) else "media"
        resolve_scene_media(args.scene, media_dir=media_dir)

    render_with_scene_cache(
        scene_path=args.scene,
        out_path=args.out,
        audio_path=args.audio,
        draft=args.draft,
        ssaa=args.ssaa,
        crf=args.crf,
        cache_dir=args.cache_dir,
        force_rebuild=args.force,
        project_id=args.project,
    )
    if args.auto_sfx:
        from v4_sound_designer import build_master_audio
        with open(args.scene, "r", encoding="utf-8") as _f:
            _doc = json.load(_f)
        _bgm = args.bgm if (args.bgm and os.path.isfile(args.bgm)) else None
        _mixed = build_master_audio(scene_doc=_doc, vo_path=args.audio, music_path=_bgm, out_wav="mixed_master_48khz.wav")
        _tmp_vid = args.out + ".tmp_nosfx.mp4"
        os.replace(args.out, _tmp_vid)
        subprocess.run(
            ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", _tmp_vid, "-i", _mixed,
             "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", args.out],
            check=True,
        )
        os.remove(_tmp_vid)
        print(f"[SFX MIX] Audio master (VO + SFX + BGM ducking) digabung ke {args.out}")
