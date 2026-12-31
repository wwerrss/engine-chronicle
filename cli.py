"""cli.py - CLI entrypoint, worker multiprocessing, dan orkestrasi render."""
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import bisect
import collections
import contextlib
import functools
import glob
import importlib.util
import json
import logging
import math
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
import wave
import zlib

import imageio_ffmpeg
import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps
logger = logging.getLogger(__name__)

_RESAMPLE = getattr(Image, "Resampling", Image)
RS = _RESAMPLE
BOX = _RESAMPLE.BOX
BILINEAR = _RESAMPLE.BILINEAR
BICUBIC = _RESAMPLE.BICUBIC
LANCZOS = _RESAMPLE.LANCZOS
from easing import *  # noqa: F401,F403
from assets import *  # noqa: F401,F403
from renderer import *  # noqa: F401,F403

def aspect_size(spec):
    """\"16:9\" -> (1920,1080); \"9:16\" -> (1080,1920); \"1:1\" -> (1080,1080); \"4:5\" -> (1080,1350)."""
    if not spec:
        return 1920, 1080
    m = re.match(r"^\s*(\d+(?:\.\d+)?)\s*[:/xX]\s*(\d+(?:\.\d+)?)\s*$", str(spec))
    if not m:
        raise SystemExit(f"format/aspect tidak valid: {spec!r} (contoh: 16:9, 9:16, 1:1, 4:5)")
    a, b = float(m.group(1)), float(m.group(2))
    if a == b:
        return 1080, 1080
    if a > b:
        return 1920, int(round(1920 * b / a))
    return 1080, int(round(1080 * b / a))


_R = None


def _worker_init(data, cfg):
    global _R
    ASSETS.set_budget(cfg.get("cache_bytes", ASSETS.max_bytes))
    if cfg.get("proxy"):
        from video.video_decoder import set_proxy_mode
        set_proxy_mode(True, scale=float(cfg.get("proxy_scale", 0.5)))
    load_plugins(cfg.get("plugin_dirs"), quiet=True)     # idempoten (fork: sudah dimuat; spawn: dimuat ulang)
    _R = Renderer(data, cfg)


def _worker_chunk(rng):
    a, b = rng
    return [_R.render_bytes(i) for i in range(a, b)]


def _fmt_eta(sec):
    sec = int(max(0, sec))
    return f"{sec // 3600:d}:{(sec % 3600) // 60:02d}:{sec % 60:02d}" if sec >= 3600 else f"{sec // 60:02d}:{sec % 60:02d}"



def prepare_scene_v3(data: dict, args=None) -> dict:
    """Orkestrator FASE 2: preset komposisi, SRT import, narration beats, & responsive layout."""
    if not isinstance(data, dict):
        return data
    meta = data.setdefault("meta", {})
    base_dir = os.path.dirname(os.path.abspath(getattr(args, "scene", "scene.json"))) if args else "."

    # 1. Terapkan style preset (v4_presets) & composition preset (layout_engine)
    preset_name = meta.get("preset") or meta.get("style")
    if preset_name:
        try:
            from v4_presets import STYLE_PRESETS, apply_style_preset
            if str(preset_name).lower().strip() in STYLE_PRESETS:
                data = apply_style_preset(data, str(preset_name))
                meta = data.setdefault("meta", {})
        except Exception as _exc:
            logger.warning("[prepare_scene_v3] gagal menerapkan style preset v4_presets: %s", _exc)
    try:
        from core.layout_engine import COMPOSITION_PRESETS, apply_composition_preset, adapt_scene_for_aspect
        if preset_name and str(preset_name).lower().strip() in COMPOSITION_PRESETS:
            data = apply_composition_preset(data, str(preset_name))
            meta = data.setdefault("meta", {})
    except Exception as _exc:
        logger.warning("[prepare_scene_v3] gagal memuat modul opsional (core.layout_engine): %s", _exc)
        adapt_scene_for_aspect = None

    # 2. Import file SRT otomatis jika meta.srt diberikan
    try:
        from graphics.caption_engine import build_synced_captions, detect_narration_beats
        srt_rel = meta.get("srt")
        if srt_rel:
            srt_path = srt_rel if os.path.isabs(srt_rel) else os.path.join(base_dir, srt_rel)
            if os.path.isfile(srt_path):
                is_port = int(meta.get("height", 1080)) > int(meta.get("width", 1920))
                all_caps = build_synced_captions(
                    srt_path,
                    is_portrait=is_port,
                    style=str(meta.get("caption_style", "vox_box")),
                )
                for sc in data.get("scenes", []):
                    if isinstance(sc, dict) and not sc.get("caption"):
                        s0, s1 = float(sc.get("start", 0.0)), float(sc.get("end", 0.0))
                        sc["caption"] = [c for c in all_caps if s0 <= float(c["t"]) < s1]

        # 3. Deteksi beat narasi dari audio VO jika meta.auto_beats aktif
        if meta.get("auto_beats") and meta.get("audio"):
            vo_rel = meta["audio"]
            vo_path = vo_rel if os.path.isabs(vo_rel) else os.path.join(base_dir, vo_rel)
            if os.path.isfile(vo_path):
                beats = detect_narration_beats(vo_path)
                for sc in data.get("scenes", []):
                    if isinstance(sc, dict):
                        s0, s1 = float(sc.get("start", 0.0)), float(sc.get("end", 0.0))
                        sc["visual_beats"] = [b for b in beats if s0 <= float(b["t"]) < s1]
    except Exception as _e_cap:
        logger.warning("[prepare_scene_v3] gagal memuat modul opsional (graphics.caption_engine): %s", _e_cap)
        print(f'[peringatan] prepare_scene_v3 error: {_e_cap}', file=sys.stderr)

    # 4. Adaptasi responsif 16:9 -> 9:16 jika diminta
    if adapt_scene_for_aspect is not None and meta.get("auto_responsive"):
        w = int(getattr(args, "width", None) or meta.get("width", 1920))
        h = int(getattr(args, "height", None) or meta.get("height", 1080))
        data = adapt_scene_for_aspect(data, w, h)

    return data


def build_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Render video dokumenter gaya Vox/Johnny Harris dari scene.json")
    ap.add_argument("--scene", default="scene.json")
    ap.add_argument("--audio", default=None, help="default: meta.audio atau vo.wav")
    ap.add_argument("--out", default=None, help="default: meta.out atau output_dokumenter.mp4")
    ap.add_argument("--geojson", default=GEOJSON_NAME)
    ap.add_argument("--fps", type=float, default=None)
    ap.add_argument("--width", type=int, default=None)
    ap.add_argument("--height", type=int, default=None)
    ap.add_argument("--ssaa", type=int, default=2, help="supersampling anti-alias (1=cepat, 2=bagus)")
    ap.add_argument("--workers", type=int, default=0, help="jumlah proses paralel (0=otomatis)")
    ap.add_argument("--crf", type=int, default=18)
    ap.add_argument("--preset", default="veryfast")
    ap.add_argument("--encoder", default="auto", choices=["auto", "h264_nvenc", "libx264"],
                    help="encoder video (auto = pakai h264_nvenc jika GPU tersedia)")
    ap.add_argument("--start", type=float, default=0.0, help="mulai render dari detik ke-N")
    ap.add_argument("--limit", type=float, default=0.0, help="render hanya N detik (uji coba)")
    ap.add_argument("--preview", type=float, nargs="+", default=None, help="simpan PNG pada detik tertentu lalu keluar")
    ap.add_argument("--no-audio", action="store_true")
    ap.add_argument("--init", action="store_true",
                    help="tulis templat scene.json universal (atau --scene TARGET) mencakup elemen terdaftar lalu keluar")
    ap.add_argument("--schema", nargs="?", const="text", choices=["text", "md", "json"],
                    help="cetak dokumentasi skema semua elemen terdaftar (termasuk plugins/) lalu keluar")
    ap.add_argument("--extra-geojson", nargs="+", default=None, metavar="FILE",
                    help="GeoJSON tambahan (provinsi/kabupaten/zona) agar region/zones bisa memakai nama lokal")
    ap.add_argument("--proxy", action="store_true", help="Gunakan proxy resolusi rendah untuk B-roll (otomatis aktif saat --preview)")
    ap.add_argument("--proxy-scale", type=float, default=0.5, help="Skala resolusi proxy B-roll (default: 0.5)")
    ap.add_argument("--skip-validate", action="store_true", help="Lewati pemeriksaan pre-render scene_validator")
    ap.add_argument("--safe-zone", action="store_true",
                    help="dengan --preview: gambar batas area aman UI Shorts/Reels (9:16) atau title-safe (16:9)")
    ap.add_argument("--aspect", default=None, help="16:9 | 9:16 | 1:1 | 4:5 (bila width/height tidak diisi)")
    ap.add_argument("--plugins-dir", default=None, help="folder plugin tambahan (selain ./plugins)")
    ap.add_argument("--no-plugins", action="store_true", help="jangan muat plugins/")
    ap.add_argument("--cache-mb", type=int, default=512, help="anggaran cache aset total (MB), dibagi per worker")
    ap.add_argument("--auto-media", action="store_true", help="unduh/resolusi media otomatis via auto_media_fetcher")
    ap.add_argument("--use-cache", action="store_true", help="gunakan resumable act renderer (export/act_renderer.py)")
    ap.add_argument("--force-rebuild", action="store_true", help="paksa render ulang semua segmen saat --use-cache aktif")
    ap.add_argument("--export-nle", choices=["fcpxml", "premiere", "all"], default=None, help="ekspor timeline NLE (.fcpxml / .xml)")
    ap.add_argument("--storyboard", default=None, metavar="PNG", help="render contact-sheet storyboard PNG lalu keluar")
    ap.add_argument("--multi-format", nargs="+", default=None, metavar="ASPECT", help="produksi multi-rasio (mis. 16:9 9:16)")
    ap.add_argument("--broadcast-audio", action="store_true", help="aktifkan broadcast mixer auto-ducking & LUFS normalization")
    ap.add_argument("--export-stems", default=None, metavar="DIR", help="ekspor stem audio terpisah (VO, BGM_ducked, SFX, MASTER)")
    ap.add_argument("--from-script", default=None, metavar="TXT_OR_SRT", help="bangun scene & render otomatis dari naskah/SRT (produce_consistent_docu)")
    ap.add_argument("--map-mode", default="paper_parchment", help="gaya peta seragam untuk --from-script (paper_parchment|paper_dark|natgeo|satellite_3d)")
    ap.add_argument("--compile-chapters", default=None, metavar="JSON", help="(deprecated) gunakan export/production_pipeline.py")
    ap.add_argument("--project", default=None, metavar="ID", help="gunakan direktori proyek terisolasi di projects/<ID>/")
    ap.add_argument("--init-project", default=None, metavar="NAME", help="buat workspace proyek baru terisolasi lalu keluar")
    ap.add_argument("--health-check", action="store_true", help="periksa kesiapan FFmpeg, hardware GPU, modul inti, dan aset lalu keluar")
    ap.add_argument("--ensure-assets", action="store_true", help="bangun/perbaiki pustaka aset standar (SFX, BGM, tekstur, props) lalu keluar")
    ap.add_argument("--channel", default=None, help="profil channel (sociopia|GarisPetaID|MotivatebyM|SoundifyHQ)")
    ap.add_argument("--mode", default=None, choices=["documentary", "non_documentary"], help="mode konten (documentary|non_documentary)")
    ap.add_argument("--with-shorts", action="store_true", help="ekstrak dan render otomatis versi Shorts 9:16")
    ap.add_argument("--publish-pack", action="store_true", help="rakit folder Publish Pack manual (video, thumbnail, METADATA_YOUTUBE.txt)")
    ap.add_argument("--publish-pack-dir", default="publish_pack", help="direktori output Publish Pack")
    return ap


def _export_stems_and_nle(args, data: dict, out: str, scene_dir: str) -> None:
    """Ekspor stem audio terpisah & timeline NLE (FCPXML/Premiere XML) bila diminta."""
    export_stems = getattr(args, "export_stems", None)
    export_nle = getattr(args, "export_nle", None)
    if not export_stems and not export_nle:
        return

    meta = data.get("meta", {}) if isinstance(data, dict) else {}
    stem_base = os.path.splitext(out)[0]
    vo_cand = getattr(args, "audio", None) or meta.get("audio")
    if vo_cand and not os.path.isabs(vo_cand):
        vo_cand = os.path.join(scene_dir, vo_cand)
    vo_path = vo_cand if (vo_cand and os.path.isfile(vo_cand)) else None

    bgm_cand = meta.get("music") or meta.get("bgm")
    if bgm_cand and not os.path.isabs(bgm_cand):
        rel_bgm = os.path.join(scene_dir, bgm_cand)
        bgm_cand = rel_bgm if os.path.isfile(rel_bgm) else bgm_cand

    stems_dir = export_stems or ""
    if not stems_dir and export_nle and (vo_path or bgm_cand or getattr(args, "broadcast_audio", False)):
        stems_dir = stem_base + "_stems"

    if stems_dir:
        try:
            from v4_sound_designer import build_master_audio_with_stems
            written = build_master_audio_with_stems(
                scene_doc=data,
                vo_path=vo_path,
                music_path=bgm_cand,
                stems_dir=stems_dir,
            )
            print(f"[stems] {len(written)} audio stem diekspor -> {stems_dir}")
        except Exception as _st_exc:
            logger.warning("[_export_stems_and_nle] gagal mengekspor stems: %s", _st_exc)

    if export_nle:
        from export.nle_exporter import export_fcpxml, export_premiere_xml
        if export_nle in ("fcpxml", "all"):
            export_fcpxml(data, stems_dir=stems_dir, out_path=stem_base + ".fcpxml", scenes_dir=scene_dir)
            print(f"[nle] FCPXML diekspor -> {stem_base}.fcpxml")
        if export_nle in ("premiere", "all"):
            export_premiere_xml(data, stems_dir=stems_dir, out_path=stem_base + "_premiere.xml", scenes_dir=scene_dir)
            print(f"[nle] Premiere XML diekspor -> {stem_base}_premiere.xml")


def _handle_early_commands(args, plugin_dirs: list[str]) -> bool:
    if plugin_dirs:
        load_plugins(plugin_dirs)
    if getattr(args, "health_check", False):
        from colab_setup import detect_hardware, health_check
        hw = detect_hardware()
        hc = health_check()
        print(json.dumps({"hardware": hw, "health": hc}, indent=2, ensure_ascii=False))
        return True
    if getattr(args, "ensure_assets", False):
        from assets.generate_assets import generate_all
        created = generate_all()
        summary = {k: len(v) for k, v in created.items()}
        print(f"[assets] Pustaka aset siap: {summary}")
        return True
    if getattr(args, "init_project", None):
        from core.project_manager import create_project
        dw, dh = aspect_size(args.aspect)
        pm_meta = create_project(
            args.init_project,
            fps=int(args.fps or 30),
            aspect=args.aspect or "16:9",
            width=int(args.width or dw),
            height=int(args.height or dh),
            initial_scene=build_init_scene(),
        )
        print(f"[project] Proyek dibuat: {pm_meta.project_id} -> projects/{pm_meta.project_id}/scene.json")
        return True
    if getattr(args, "project", None):
        from core.project_manager import DocuProject
        proj = DocuProject(args.project)
        proj.paths.ensure_dirs()
        if args.scene == "scene.json":
            args.scene = proj.paths.scene_json
        if not args.out:
            args.out = os.path.join(proj.paths.output_dir, f"{proj.project_id}.mp4")
    if args.schema:
        print_schema(args.schema)
        return True
    if args.init:
        target_path = args.scene if args.scene else "scene.json"
        with open(target_path, "w", encoding="utf-8") as f:
            json.dump(build_init_scene(), f, ensure_ascii=False, indent=2)
        print(f"Ditulis: {target_path}  (elemen terdaftar: " + ", ".join(e.name for e in sorted_elements()) + ")")
        return True
    if getattr(args, "from_script", None):
        from produce_consistent_docu import produce_video
        produce_video(
            script_or_srt=args.from_script,
            map_mode=getattr(args, "map_mode", "paper_parchment"),
            vo_wav=args.audio or "vo.wav",
            out_mp4=args.out or "final_documentary.mp4",
            aspect=args.aspect or "16:9",
            fps=int(args.fps or 30),
            ssaa=int(args.ssaa or 1),
        )
        return True
    if getattr(args, "compile_chapters", None):
        raise SystemExit("--compile-chapters telah digantikan oleh export/act_renderer.py & export/production_pipeline.py")
    return False


def _prepare_and_validate_scene(args) -> dict | None:
    if not os.path.exists(args.scene):
        raise SystemExit(f"File '{args.scene}' tidak ditemukan. Jalankan: python render.py --init")
    with open(args.scene, "r", encoding="utf-8") as f:
        data = json.load(f)

    if getattr(args, "auto_media", False) or data.get("meta", {}).get("auto_media"):
        from auto_media_fetcher import resolve_scene_media
        m_dir = os.path.join(os.path.dirname(os.path.abspath(args.scene)), "fetched_media")
        resolve_scene_media(args.scene, media_dir=m_dir, allow_offline_fallback=True, doc=data)

    data = prepare_scene_v3(data, args)

    if getattr(args, "storyboard", None):
        from export.storyboard_generator import render_storyboard_sheet
        render_storyboard_sheet(data, args.storyboard)
        print(f"[storyboard] Tersimpan: {args.storyboard}")
        return None

    if getattr(args, "multi_format", None):
        from export.production_pipeline import run_production_pipeline
        out_dir = os.path.dirname(os.path.abspath(args.out or "output_dokumenter.mp4"))
        run_production_pipeline(
            data,
            out_dir=out_dir,
            formats=list(args.multi_format),
            render_video=True,
            proxy=bool(args.proxy),
            base_dir=os.path.dirname(os.path.abspath(args.scene)),
            export_nle=getattr(args, "export_nle", None),
        )
        return None

    if getattr(args, "use_cache", False) and args.preview is None:
        from export.act_renderer import render_acts_resumable
        c_out = args.out or data.get("meta", {}).get("out") or "output_dokumenter.mp4"
        c_aud = None if args.no_audio else (args.audio or data.get("meta", {}).get("audio") or "vo.wav")
        if c_aud and not os.path.exists(c_aud):
            c_aud = None
        meta = data.get("meta", {})
        c_w = int(meta.get("width", 1920))
        c_h = int(meta.get("height", 1080))
        c_fps = int(meta.get("fps", 30))
        if args.proxy:
            c_w, c_h = max(320, c_w // 2), max(180, c_h // 2)
        c_dir = os.path.join(os.path.dirname(os.path.abspath(c_out)), ".act_cache")
        if args.force_rebuild and os.path.isdir(os.path.join(c_dir, "acts")):
            import shutil
            shutil.rmtree(os.path.join(c_dir, "acts"), ignore_errors=True)
            st_p = os.path.join(c_dir, "render_state.json")
            if os.path.isfile(st_p):
                os.remove(st_p)
        scenes = data.get("scenes") or []
        act_ranges = [
            (f"scene_{i + 1:03d}", float(sc.get("start", 0.0)), float(sc.get("end", float(sc.get("start", 0.0)) + 5.0)))
            for i, sc in enumerate(scenes)
        ]
        if act_ranges:
            render_acts_resumable(
                scene_path=args.scene,
                audio_path=c_aud,
                out_dir=c_dir,
                act_ranges=act_ranges,
                final_mp4=c_out,
                width=c_w,
                height=c_h,
                fps=c_fps,
                ssaa=int(args.ssaa or 2),
                crf=int(args.crf or 17),
                geojson=args.geojson,
            )
            _export_stems_and_nle(args, data, c_out, os.path.dirname(os.path.abspath(args.scene)))
            return None

    if not getattr(args, "skip_validate", False):
        try:
            from core.scene_validator import validate_scene
            val_base = os.path.dirname(os.path.abspath(getattr(args, "scene", "scene.json")))
            _mx = data.get("meta", {}).get("extra_geojson")
            _all_extra = ([_mx] if isinstance(_mx, str) else list(_mx or [])) + list(getattr(args, "extra_geojson", None) or [])
            val_rep = validate_scene(
                data,
                base_dir=val_base,
                registered_elements=set(ELEMENT_REGISTRY.keys()),
                extra_geojson_paths=_all_extra or None,
            )
            for w in val_rep.warnings[:8]:
                print(f"[validasi-warn] {w}")
            if not val_rep.is_valid:
                print(val_rep.summary())
                raise SystemExit("[GAGAL VALIDASI PRA-RENDER] Perbaiki error di atas atau jalankan dengan --skip-validate.")
        except ImportError as _exc:
            logging.warning("[cli.py:validate] ImportError tertangkap: %s", _exc)

    return data


def _resolve_render_config(args, data: dict, plugin_dirs: list[str]) -> tuple:
    meta = data.get("meta", {})
    dw, dh = aspect_size(args.aspect or meta.get("format") or meta.get("aspect"))
    W = int(args.width or meta.get("width", dw))
    H = int(args.height or meta.get("height", dh))
    W, H = W - W % 2, H - H % 2
    fps = float(args.fps or meta.get("fps", 30))
    audio = None if args.no_audio else (args.audio or meta.get("audio") or "vo.wav")
    if audio and not os.path.exists(audio):
        print(f"[peringatan] audio '{audio}' tidak ditemukan -> video dirender TANPA suara.", flush=True)
        audio = None
    out = args.out or meta.get("out") or "output_dokumenter.mp4"
    adur = wav_duration(audio) if audio else 0.0
    geojson_resolved = ensure_geojson(args.geojson)
    use_proxy = bool(getattr(args, "proxy", False) or (getattr(args, "preview", None) is not None))
    proxy_scale = float(getattr(args, "proxy_scale", 0.5))
    try:
        from video.video_decoder import set_proxy_mode
        set_proxy_mode(use_proxy, scale=proxy_scale)
    except Exception as _exc:
        logger.warning("[_resolve_render_config] gagal mengatur proxy mode decoder: %s", _exc)
    scene_dir = os.path.dirname(os.path.abspath(args.scene))
    if not args.no_plugins:
        sp = os.path.join(scene_dir, "plugins")
        if sp not in plugin_dirs:
            plugin_dirs.append(sp)
            load_plugins([sp])
    extras = []
    mx = meta.get("extra_geojson")
    for p in ([mx] if isinstance(mx, str) else list(mx or [])) + list(args.extra_geojson or []):
        hit = next((c for c in (p, os.path.join(scene_dir, p)) if os.path.exists(c)), None)
        if hit is None:
            print(f"[peringatan] GeoJSON tambahan tidak ditemukan: {p}", flush=True)
        elif hit not in extras:
            extras.append(hit)
    cfg = dict(
        width=W, height=H, fps=fps, ssaa=args.ssaa, geojson=geojson_resolved,
        audio_dur=adur, extra_geojson=extras, plugin_dirs=plugin_dirs, base_dir=scene_dir,
        proxy=use_proxy, proxy_scale=proxy_scale,
    )
    _, _, total = normalize_scenes(data, adur)
    t_start = max(0.0, args.start)
    t_end = total if not args.limit else min(total, t_start + args.limit)
    f0, f1 = int(round(t_start * fps)), int(math.ceil(t_end * fps))
    return W, H, fps, audio, out, scene_dir, cfg, t_start, f0, f1, max(0, f1 - f0)


def _run_preview(args, data: dict, cfg: dict) -> None:
    R = Renderer(data, cfg)
    out_dir = os.path.dirname(os.path.abspath(args.out)) if getattr(args, "out", None) else "."
    os.makedirs(out_dir, exist_ok=True)
    for tp in args.preview:
        t0 = time.time()
        img = R.render(float(tp))
        if args.safe_zone:
            img = draw_safe_zone(img)
        name = os.path.join(out_dir, f"preview_{tp:07.2f}.png")
        img.save(name)
        print(f"[preview] {name}  ({time.time() - t0:.2f}s)", flush=True)


def _build_ffmpeg_command(args, W: int, H: int, fps: float, audio: str | None, t_start: float, n_frames: int, out: str) -> tuple[list[str], bool]:
    try:
        from core.gpu_accel import resolve_ffmpeg_and_encoder, gpu_info, get_device
        ffmpeg, v_encoder = resolve_ffmpeg_and_encoder(args.encoder)
        ginfo = gpu_info()
        is_cuda = get_device() == "cuda"
    except Exception as _exc:
        logger.warning("[_build_ffmpeg_command] gagal memuat modul opsional (core.gpu_accel): %s", _exc)
        ffmpeg, v_encoder = imageio_ffmpeg.get_ffmpeg_exe(), "libx264"
        ginfo = {"device": "cpu"}
        is_cuda = False
    print(f"[encoder] {v_encoder} | device={ginfo.get('device')} ({ginfo.get('gpu_name') or 'CPU'})", flush=True)

    cmd = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", f"{fps:g}", "-i", "-",
    ]
    if audio:
        if t_start > 0:
            cmd += ["-ss", f"{t_start:.3f}"]
        cmd += ["-i", audio, "-map", "0:v:0", "-map", "1:a:0"]
    if v_encoder == "h264_nvenc":
        nv_preset = "p4" if args.preset in ("veryfast", "fast", "medium") else "p6"
        cmd += ["-c:v", "h264_nvenc", "-preset", nv_preset, "-rc", "vbr", "-cq", str(args.crf), "-b:v", "0", "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-r", f"{fps:g}"]
    else:
        cmd += ["-c:v", "libx264", "-preset", args.preset, "-crf", str(args.crf), "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-r", f"{fps:g}"]
    if audio:
        cmd += ["-c:a", "aac", "-b:a", "192k"]
    cmd += ["-movflags", "+faststart", "-t", f"{n_frames / fps:.3f}", out]
    return cmd, is_cuda


def _encode_video_frames(args, data: dict, cfg: dict, cmd: list[str], f0: int, f1: int, n_frames: int, fps: float, out: str, scene_dir: str, is_cuda: bool, audio: str | None = None) -> None:
    if is_cuda and args.workers <= 0:
        workers = 1
    else:
        workers = args.workers if args.workers > 0 else max(1, min(os.cpu_count() or 1, 4))
    workers = min(workers, max(1, n_frames // 30)) if n_frames else 1

    ASSETS.set_budget(args.cache_mb * 1024 * 1024)
    n_pre = ASSETS.preload(collect_image_paths(data, scene_dir))
    if n_pre:
        print(f"[aset] {n_pre} gambar dimuat ke cache ({ASSETS.stats()})", flush=True)
    per_worker = max(args.cache_mb * 1024 * 1024 // max(1, workers), ASSETS._bytes)
    ASSETS.set_budget(per_worker)
    cfg["cache_bytes"] = per_worker

    pool = None
    if workers > 1:
        import multiprocessing as mp
        ctx = mp.get_context("spawn") if is_cuda else (mp.get_context("fork") if "fork" in mp.get_all_start_methods() else mp.get_context())
        pool = ctx.Pool(workers, initializer=_worker_init, initargs=(data, cfg))

    errlog = tempfile.TemporaryFile()
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=errlog)
    t_begin = time.time()
    done = 0
    last_print = 0.0

    def write(b: bytes) -> None:
        try:
            proc.stdin.write(b)
        except (BrokenPipeError, OSError) as _exc:
            logger.warning("[_encode_video_frames.write] gagal menjalankan write(): %s", _exc)
            errlog.seek(0)
            raise SystemExit("ffmpeg berhenti:\n" + errlog.read().decode("utf-8", "ignore")[-1500:])

    def progress(force: bool = False) -> None:
        nonlocal last_print
        now = time.time()
        if force or now - last_print > 2.0:
            last_print = now
            el = now - t_begin
            fps_r = done / el if el > 0 else 0
            eta = (n_frames - done) / fps_r if fps_r > 0 else 0
            print(f"\r[render] {done:>6}/{n_frames} {100 * done / max(1, n_frames):5.1f}% | {fps_r:5.1f} fps | ETA {_fmt_eta(eta)}   ", end="", flush=True)

    try:
        if pool is None:
            R = Renderer(data, cfg)
            for i in range(f0, f1):
                write(R.render_bytes(i))
                done += 1
                progress()
        else:
            chunk = 10
            ranges = [(a, min(a + chunk, f1)) for a in range(f0, f1, chunk)]
            window = collections.deque()
            nxt = 0
            while nxt < len(ranges) or window:
                while nxt < len(ranges) and len(window) < workers * 3:
                    window.append(pool.apply_async(_worker_chunk, (ranges[nxt],)))
                    nxt += 1
                for b in window.popleft().get(timeout=900):
                    write(b)
                    done += 1
                progress()
        progress(True)
        print()
        proc.stdin.close()
        if proc.wait() != 0:
            errlog.seek(0)
            raise SystemExit("ffmpeg gagal:\n" + errlog.read().decode("utf-8", "ignore")[-1500:])
        meta_a = data.get("meta", {})
        _skip_a = bool(getattr(args, "no_audio", False))
        use_bcast = (not _skip_a) and bool(meta_a.get("broadcast_audio") or getattr(args, "broadcast_audio", False))
        if use_bcast:
            from audio_engine import render_broadcast_audio_track
            tmp_vid = out + ".pre_audio.mp4"
            tmp_wav = out + ".broadcast_master.wav"
            os.replace(out, tmp_vid)
            try:
                fps_a = float(cfg.get("fps", meta_a.get("fps", 30)))
                bdir_a = cfg.get("base_dir") or scene_dir
                dur_a = (f1 - f0) / max(1.0, fps_a)
                render_broadcast_audio_track(data, dur_a, tmp_wav, voice_path=audio, base_dir=bdir_a)
                ffmpeg_bin = imageio_ffmpeg.get_ffmpeg_exe()
                mux_res = subprocess.run(
                    [ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error", "-i", tmp_vid, "-i", tmp_wav, "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", out],
                    capture_output=True, text=True,
                )
                if mux_res.returncode != 0:
                    os.replace(tmp_vid, out)
                    raise SystemExit(f"ffmpeg broadcast audio gagal: {mux_res.stderr}")
            finally:
                for _tmp_f in (tmp_vid, tmp_wav):
                    if os.path.exists(_tmp_f):
                        os.remove(_tmp_f)
        elif (not _skip_a) and (meta_a.get("bgm") or (meta_a.get("sfx") or {}).get("enabled")):
            from audio_engine import mux_audio_v2
            tmp_vid = out + ".pre_audio.mp4"
            os.replace(out, tmp_vid)
            try:
                fps_a = float(cfg.get("fps", meta_a.get("fps", 30)))
                bdir_a = cfg.get("base_dir") or scene_dir
                if not mux_audio_v2(tmp_vid, out, data, (f1 - f0) / max(1.0, fps_a), base_dir=bdir_a, element_registry=ELEMENT_REGISTRY, start_sec=f0 / max(1.0, fps_a)):
                    os.replace(tmp_vid, out)
                    raise SystemExit("ffmpeg audio v2 gagal.")
            finally:
                if os.path.exists(tmp_vid):
                    os.remove(tmp_vid)
    except KeyboardInterrupt as _exc:
        logging.warning("[cli.py:interrupt] KeyboardInterrupt tertangkap: %s", _exc)
        print("\n[dibatalkan]")
        try:
            proc.kill()
        except Exception as _kill_exc:
            logger.warning("[_encode_video_frames] gagal menjalankan/menghentikan subproses: %s", _kill_exc)
        raise SystemExit(130)
    finally:
        if pool is not None:
            pool.terminate()

    print(f"[selesai] {out}  ({os.path.getsize(out) / 1e6:.1f} MB, {time.time() - t_begin:.0f}s)")
    _export_stems_and_nle(args, data, out, scene_dir)


def main() -> None:
    args, _ = build_arg_parser().parse_known_args()
    plugin_dirs = [] if args.no_plugins else default_plugin_dirs(args.plugins_dir)
    if _handle_early_commands(args, plugin_dirs):
        return
    data = _prepare_and_validate_scene(args)
    if data is None:
        return
    W, H, fps, audio, out, scene_dir, cfg, t_start, f0, f1, n_frames = _resolve_render_config(args, data, plugin_dirs)
    if args.preview is not None:
        _run_preview(args, data, cfg)
        return
    print(f"[info] {W}x{H} @ {fps:g} fps | {n_frames} frame ({n_frames / fps:.1f}s) | audio: {audio or '-'} | keluaran: {out}", flush=True)
    cmd, is_cuda = _build_ffmpeg_command(args, W, H, fps, audio, t_start, n_frames, out)
    _encode_video_frames(args, data, cfg, cmd, f0, f1, n_frames, fps, out, scene_dir, is_cuda, audio=audio)
    shorts_mp4 = None
    if getattr(args, "with_shorts", False):
        try:
            from export.shorts_extractor import extract_shorts_scene
            shorts_json_path = os.path.join(os.path.dirname(os.path.abspath(out)), "scene_shorts_9x16.json")
            extract_shorts_scene(data, out_json_path=shorts_json_path)
            shorts_mp4 = os.path.splitext(out)[0] + "_shorts_9x16.mp4"
            sh_cmd = [sys.executable, os.path.abspath(__file__), "--scene", shorts_json_path, "--out", shorts_mp4, "--skip-validate"]
            if getattr(args, "no_audio", False):
                sh_cmd.append("--no-audio")
            elif audio:
                sh_cmd.extend(["--audio", audio])
            subprocess.run(sh_cmd, check=False)
        except Exception as _exc:
            logger.warning("[cli.main] gagal ekstrak/render shorts: %s", _exc)
    if getattr(args, "publish_pack", False):
        try:
            from export.publish_pack_builder import build_publish_pack
            ch = getattr(args, "channel", None) or (data.get("meta") or {}).get("channel") or "GarisPetaID"
            build_publish_pack(
                scene_data=data,
                main_mp4=out,
                shorts_mp4=shorts_mp4 if (shorts_mp4 and os.path.isfile(shorts_mp4)) else None,
                channel=ch,
                out_root=getattr(args, "publish_pack_dir", "publish_pack"),
            )
        except Exception as _exc:
            logger.warning("[cli.main] gagal membangun publish pack: %s", _exc)

__all__ = [
    "_RESAMPLE",
    "RS",
    "BOX",
    "BILINEAR",
    "BICUBIC",
    "LANCZOS",
    "aspect_size",
    "_R",
    "_worker_init",
    "_worker_chunk",
    "_fmt_eta",
    "prepare_scene_v3",
    "build_arg_parser",
    "_handle_early_commands",
    "_prepare_and_validate_scene",
    "_resolve_render_config",
    "_run_preview",
    "_build_ffmpeg_command",
    "_encode_video_frames",
    "main",
]
