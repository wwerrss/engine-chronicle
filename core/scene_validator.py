from __future__ import annotations
import logging

import os
import json
import wave
import shutil
import subprocess
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set
logger = logging.getLogger(__name__)


BUILTIN_SCENE_KEYS = {
    "start", "end", "bg", "basemap", "cam", "region", "zones", "markerCircle",
    "route", "routes", "docCard", "flow", "number", "barChart", "caption", "captions",
    "text", "transition_out", "sfx", "visual_beats", "postfx", "easing", "parallax",
    "fade_in", "fade_out", "portrait", "landscape",
    "cityPin", "cloudLayer", "cinemaLens", "flightRoute", "shipRoute",
    "newsClip", "maskedTitle", "leaderCallout", "statCounter", "paperMap", "cinemaMap",
    "stickyNote", "image", "video", "quoteCard", "lowerThird", "chapterCard",
    "timeline", "lineChart", "waffleGrid", "versus", "systemDiagram", "anatomyCallout",
    "processSteps", "profileDossier", "eraScrubber", "archivalHeadline",
    "milestoneChart", "metricDelta", "proportionalTreemap", "mapHud",
    "kineticSubtitle", "inkReveal",
    "tactileDesk", "brassCompass", "antiqueTelescope", "quillInkwell", "postmarkStamp",
    "classicSerifTitle", "polaroidEvidence", "yarnConnection", "deskProps", "deskLighting",
    "mapPin3D", "elbowCallout", "motionBlur", "lensFlare", "scanlineOverlay", "filmicGrade",
    "donutChart", "kineticQuote", "redactionReveal", "splitScreen", "reconOverlay",
    "netflixTitle", "audioWaveform",
    "paperMap", "sketchArrow", "inkCircle",
    "sourceCard", "archiveFrame", "interviewLowerThird",
    "natgeoTerrain", "mapLabels", "choropleth", "flowArrow", "dotMap", "scaleBar",
    "mapLegend", "insetLocator", "riversLayer", "adminBorders",
    "volumetricClouds", "rainStorm", "atmosphereParticles",
    "cameraShake", "lumetriGrade", "lightLeak", "chromaticSplit", "archiveGlitch",
    "natgeoTerrain", "matchCut", "disputeZone",
    "boardCanvas", "filmstripOverlay", "tornPaper", "polaroidCard", "redString",
    "dateStampBox", "editorialReveal", "deskSpotlight", "boardPostFX", "corkboard3D",
    "mbWhipZoom", "mbShapeWipe", "mbSplitReveal", "mbTitleBox", "mbLowerThird",
    "mbCalloutPointer", "mbHighlightSweep", "mbIconBadge", "mbProgressHud", "mbNotifyCard",
    "vdDeskWorld", "vdMapTactical", "vdArchivalPrint", "vdWarUnit", "vdPinString",
    "vdRedPen", "vdYearRoll", "vdTypeLabel", "vdRubberStamp", "vdFilmGate",
    "youtubeBroll", "videoOverlay", "docScan", "actorGraph", "dataTable", "map3d_cfg",
}


def normalize_scene_schema(scene_data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Normalizer skema kanonik V4/V6:
      - Mengonversi format lama tingkat atas (`map3d` / `caption` tanpa `scenes`) ke `scenes[]`.
      - Mengonversi `cam.center`/`cam.zoom` menjadi `cam.from`/`cam.to`.
      - Menjaga kompatibilitas mundur tanpa membuang kunci bawaan.
    """
    if not isinstance(scene_data, dict):
        return scene_data
    out = dict(scene_data)
    meta = out.get("meta")
    if not isinstance(meta, dict):
        meta = {}
        out["meta"] = meta


    # [V9E/ENGINE_CHRONICLE] Pindahkan properti meta level-atas & konversi format flat 'elements'
    top_meta_keys = (
        "fps", "width", "height", "audio", "out", "duration",
        "locale", "format", "aspect", "fade_in", "fade_out", "vignette", "fonts",
    )
    for _mk in top_meta_keys:
        if _mk in out and _mk not in meta:
            meta[_mk] = out.pop(_mk)

    if (not isinstance(out.get("scenes"), list) or len(out.get("scenes")) == 0) and isinstance(out.get("elements"), list):
        raw_elements = out.pop("elements")
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        max_end = 0.0
        for raw_el in raw_elements:
            if not isinstance(raw_el, dict):
                continue
            el = dict(raw_el)
            el_type = str(el.pop("type", "") or el.pop("element", "")).strip()
            if not el_type:
                continue
            t_start = float(el.get("t", el.get("start", 0.0)) or 0.0)
            t_end = float(el.get("until", el.get("end", t_start + 5.0)) or (t_start + 5.0))
            el.setdefault("t", t_start)
            el.setdefault("until", t_end)
            max_end = max(max_end, t_end)
            grouped.setdefault(el_type, []).append(el)
        total_dur = float(meta.get("duration") or max_end or 8.0)
        scene_obj: Dict[str, Any] = {
            "start": 0.0,
            "end": total_dur,
            "bg": out.pop("bg", "black"),
        }
        scene_obj.update(grouped)
        out["scenes"] = [scene_obj]

    scenes = out.get("scenes")
    if not isinstance(scenes, list) or len(scenes) == 0:
        top_map3d = out.get("paperMap")
        top_caps = out.get("caption") or out.get("captions") or []
        if isinstance(top_map3d, list) and top_map3d:
            synthesized: List[Dict[str, Any]] = []
            for idx, sh in enumerate(top_map3d):
                if not isinstance(sh, dict):
                    continue
                t0 = float(sh.get("t", idx * 4.0))
                t1 = float(sh.get("until", t0 + 4.0))
                c_from = sh.get("cam_from") or {}
                c_to = sh.get("cam_to") or c_from
                sc_caps = [
                    c for c in top_caps
                    if isinstance(c, dict) and float(c.get("t", 0.0)) >= t0 - 0.05 and float(c.get("t", 0.0)) < t1
                ]
                synthesized.append({
                    "start": t0,
                    "end": t1,
                    "bg": "map",
                    "cam": {
                        "from": [float(c_from.get("lon", 105.0)), float(c_from.get("lat", -1.5)), 48.0],
                        "to": [float(c_to.get("lon", 105.0)), float(c_to.get("lat", -1.5)), 24.0],
                    },
                    "paperMap": [sh],
                    "caption": sc_caps,
                })
            if synthesized:
                out["scenes"] = synthesized
        elif isinstance(top_caps, list) and top_caps:
            t_start = min(float(c.get("t", 0.0)) for c in top_caps if isinstance(c, dict))
            t_end = max(float(c.get("until", 4.0)) for c in top_caps if isinstance(c, dict))
            out["scenes"] = [{
                "start": t_start,
                "end": max(t_start + 1.0, t_end),
                "bg": "map",
                "caption": list(top_caps),
            }]

    norm_scenes: List[Dict[str, Any]] = []
    for sc in out.get("scenes") or []:
        if not isinstance(sc, dict):
            norm_scenes.append(sc)
            continue
        nsc = dict(sc)
        cam = nsc.get("cam")
        if isinstance(cam, dict) and "from" not in cam and ("center" in cam or "zoom" in cam or "span" in cam):
            cen = cam.get("center") or cam.get("pos") or [0.0, 20.0]
            if "span" in cam and cam["span"] is not None:
                sp = float(cam["span"])
            elif "zoom" in cam and cam["zoom"] is not None:
                sp = 360.0 / (2.0 ** max(0.0, float(cam["zoom"]) - 1.0))
            else:
                sp = 45.0
            pt = [float(cen[0]), float(cen[1]), sp]
            ncam = dict(cam)
            ncam["from"] = pt
            ncam.setdefault("to", list(pt))
            nsc["cam"] = ncam
        norm_scenes.append(nsc)
    if norm_scenes:
        out["scenes"] = norm_scenes
    return out

GEO_POS_ELEMENTS = {"cityPin", "markerCircle", "pin", "pins"}


@dataclass
class ValidationReport:
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    stats: Dict[str, Any] = field(default_factory=dict)

    @property
    def is_valid(self) -> bool:
        return len(self.errors) == 0

    def summary(self) -> str:
        lines = [
            "=== LAPORAN VALIDASI PRA-RENDER (Chronicle V4) ===",
            f"Status   : {'LOLOS' if self.is_valid else 'GAGAL'}",
            f"Errors   : {len(self.errors)}",
            f"Warnings : {len(self.warnings)}",
        ]
        if self.stats:
            lines.append(f"Statistik: {self.stats}")
        for err in self.errors:
            lines.append(f"  [ERROR] {err}")
        for warn in self.warnings:
            lines.append(f"  [WARN]  {warn}")
        return "\n".join(lines)


def _probe_audio_duration(audio_path: str) -> Optional[float]:
    if not os.path.exists(audio_path):
        return None
    if audio_path.lower().endswith(".wav"):
        try:
            with wave.open(audio_path, "rb") as wf:
                frames = wf.getnframes()
                rate = wf.getframerate()
                if rate > 0:
                    return frames / float(rate)
        except Exception as _exc:
            logger.warning("[_probe_audio_duration] gagal mengakses berkas/direktori: %s", _exc)
            pass
    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        try:
            out = subprocess.check_output(
                [ffprobe, "-v", "error", "-show_entries", "format=duration",
                 "-of", "default=noprint_wrappers=1:nokey=1", audio_path],
                text=True, stderr=subprocess.DEVNULL
            ).strip()
            if out and out != "N/A":
                return float(out)
        except Exception as _exc:
            logger.warning("[_probe_audio_duration] gagal menjalankan/menghentikan subproses: %s", _exc)
            pass
    return None


def _resolve_asset(path: str, base_dir: str) -> str:
    if os.path.isabs(path) or os.path.exists(path):
        return path
    return os.path.join(base_dir, path)


def validate_scene(
    scene_data: Dict[str, Any],
    base_dir: str = ".",
    registered_elements: Optional[Set[str]] = None,
    extra_geojson_paths: Optional[List[str]] = None,
    strict_unknown_elements: bool = False,
) -> ValidationReport:
    report = ValidationReport()

    if not isinstance(scene_data, dict):
        report.errors.append("Root scene.json harus berupa JSON object.")
        return report

    _norm = normalize_scene_schema(scene_data)
    if isinstance(scene_data, dict) and isinstance(_norm, dict):
        scene_data.clear()
        scene_data.update(_norm)

    meta = scene_data.get("meta")
    if not isinstance(meta, dict):
        report.errors.append("Blok 'meta' tidak ditemukan atau bukan object.")
        meta = {}

    scenes = scene_data.get("scenes")
    if not isinstance(scenes, list) or len(scenes) == 0:
        report.errors.append("Daftar 'scenes' kosong atau tidak valid.")
        return report

    width = int(meta.get("width", 1920))
    height = int(meta.get("height", 1080))
    is_portrait = height > width

    safe_x = (0.04, 0.96) if is_portrait else (0.03, 0.97)
    safe_y = (0.12, 0.80) if is_portrait else (0.04, 0.96)

    audio_rel = meta.get("audio")
    audio_dur = None
    if audio_rel:
        audio_abs = _resolve_asset(audio_rel, base_dir)
        if not os.path.exists(audio_abs):
            report.errors.append(f"File audio tidak ditemukan: '{audio_rel}'")
        else:
            audio_dur = _probe_audio_duration(audio_abs)

    for font_key in ("font", "font_heading", "font_body"):
        f_val = meta.get(font_key)
        if isinstance(f_val, str) and (f_val.endswith(".ttf") or f_val.endswith(".otf")):
            if not os.path.exists(_resolve_asset(f_val, base_dir)):
                report.errors.append(f"File font tidak ditemukan ({font_key}): '{f_val}'")

    if extra_geojson_paths:
        for gj_path in extra_geojson_paths:
            gj_abs = _resolve_asset(gj_path, base_dir)
            if not os.path.exists(gj_abs):
                report.errors.append(f"File GeoJSON tidak ditemukan: '{gj_path}'")
                continue
            try:
                with open(gj_abs, "r", encoding="utf-8") as gf:
                    gj_obj = json.load(gf)
                if not isinstance(gj_obj, dict) or ("features" not in gj_obj and "geometries" not in gj_obj):
                    report.errors.append(f"Struktur GeoJSON tidak valid: '{gj_path}'")
            except Exception as e:
                logger.warning("[validate_scene] gagal memproses data JSON: %s", e)
                report.errors.append(f"Gagal membaca GeoJSON '{gj_path}': {e}")

    allowed_keys = set(BUILTIN_SCENE_KEYS)
    if registered_elements:
        allowed_keys.update(registered_elements)
    else:
        try:
            import render as _rnd
            if hasattr(_rnd, "ELEMENT_REGISTRY"):
                allowed_keys.update(_rnd.ELEMENT_REGISTRY.keys())
        except Exception as _exc:
            logger.warning("[validate_scene] gagal memuat modul opsional (render): %s", _exc)
            pass

    prev_end = -1.0
    max_scene_end = 0.0
    total_video_clips = 0
    total_images = 0

    for idx, sc in enumerate(scenes, start=1):
        if not isinstance(sc, dict):
            report.errors.append(f"Scene #{idx} bukan JSON object.")
            continue

        s_start = sc.get("start")
        s_end = sc.get("end")
        if s_start is None or s_end is None:
            report.errors.append(f"Scene #{idx} tidak memiliki 'start' atau 'end'.")
            continue

        s_start = float(s_start)
        s_end = float(s_end)
        if s_start < 0 or s_end <= s_start:
            report.errors.append(f"Scene #{idx} rentang waktu tidak valid: start={s_start}, end={s_end}.")

        if prev_end > 0 and s_start < prev_end - 0.05:
            report.warnings.append(
                f"Scene #{idx} (start={s_start}s) bertumpuk dengan scene sebelumnya (end={prev_end}s)."
            )
        prev_end = max(prev_end, s_end)
        max_scene_end = max(max_scene_end, s_end)

        for k, v in sc.items():
            if k not in allowed_keys:
                msg = f"Scene #{idx}: elemen '{k}' tidak terdaftar."
                if strict_unknown_elements:
                    report.errors.append(msg)
                else:
                    report.warnings.append(msg)

            if k in ("youtubeBroll", "videoOverlay") and isinstance(v, list):
                for item in v:
                    if not isinstance(item, dict):
                        continue
                    b_mode = str(item.get("mode") or "archival_pip").strip()
                    if b_mode not in ("archival_pip", "crt_monitor", "full_bleed_dim"):
                        report.warnings.append(
                            f"Scene #{idx} ({k}): mode '{b_mode}' tidak standar (gunakan archival_pip | crt_monitor | full_bleed_dim)."
                        )
                    b_path = str(item.get("path") or item.get("src") or "").strip()
                    b_query = str(item.get("query") or item.get("search") or "").strip()
                    if b_path:
                        if not os.path.exists(_resolve_asset(b_path, base_dir)):
                            report.errors.append(f"Scene #{idx} ({k}): file video tidak ditemukan -> '{b_path}'")
                    elif not b_query:
                        report.errors.append(f"Scene #{idx} ({k}): wajib memiliki 'path' atau 'query'.")
                    total_video_clips += 1

            if k == "video" and isinstance(v, list):
                for item in v:
                    total_video_clips += 1
                    src = item.get("src", "")
                    if not src or not os.path.exists(_resolve_asset(src, base_dir)):
                        report.errors.append(f"Scene #{idx}: footage video tidak ditemukan -> '{src}'")

            if k == "image" and isinstance(v, list):
                for item in v:
                    total_images += 1
                    src = item.get("src", "")
                    if not src or not os.path.exists(_resolve_asset(src, base_dir)):
                        report.errors.append(f"Scene #{idx}: file gambar tidak ditemukan -> '{src}'")

            if k == "caption" and isinstance(v, list):
                for cap in v:
                    ct = float(cap.get("t", s_start))
                    cu = float(cap.get("until", s_end))
                    if cu <= ct:
                        report.errors.append(f"Scene #{idx}: caption memiliki until ({cu}) <= t ({ct}).")
                try:
                    from graphics.caption_engine import detect_caption_issues
                    for cw in detect_caption_issues(v):
                        report.warnings.append(f"Scene #{idx}: {cw}")
                except Exception as _exc:
                    logger.warning("[validate_scene] gagal memeriksa caption_engine: %s", _exc)

            if isinstance(v, list):
                for item in v:
                    if isinstance(item, dict) and "pos" in item and isinstance(item["pos"], (list, tuple)) and len(item["pos"]) >= 2:
                        px, py = float(item["pos"][0]), float(item["pos"][1])
                        if k in GEO_POS_ELEMENTS:
                            if not (-180.0 <= px <= 180.0 and -90.0 <= py <= 90.0):
                                report.errors.append(
                                    f"Scene #{idx} ({k}): koordinat geografis pos={[px, py]} di luar batas [-180..180, -90..90]."
                                )
                        else:
                            if not (safe_x[0] <= px <= safe_x[1] and safe_y[0] <= py <= safe_y[1]):
                                report.warnings.append(
                                    f"Scene #{idx} ({k}): posisi layar pos={[px, py]} di luar safe zone ({'9:16' if is_portrait else '16:9'})."
                                )

    if audio_dur is not None:
        diff = abs(max_scene_end - audio_dur)
        if diff > 3.0:
            report.warnings.append(
                f"Selisih durasi scene ({max_scene_end:.2f}s) dan audio ({audio_dur:.2f}s) sebesar {diff:.2f}s."
            )

    report.stats = {
        "resolution": f"{width}x{height}",
        "total_scenes": len(scenes),
        "timeline_duration_s": round(max_scene_end, 2),
        "audio_duration_s": round(audio_dur, 2) if audio_dur else None,
        "video_clips": total_video_clips,
        "images": total_images,
    }
    return report
