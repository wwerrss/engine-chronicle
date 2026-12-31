# -*- coding: utf-8 -*-
"""
core/qa_inspector.py — Pemeriksa QA Otomatis & Anti-Caption Guard
==================================================================
Memeriksa scene.json dan video hasil render terhadap standar Bagian 7 & 8:
  1. Anti-caption guard (dilarang ada caption/subtitle atau teks menyalin narasi)
  2. Kontinuitas waktu 0.00..akhir tanpa celah & tanpa tumpang tindih
  3. Deteksi visual statis terlalu lama (>8 detik tanpa gerakan bermakna)
  4. Keberadaan file aset & resolusi minimum (cegah upscale paksa >1.25x)
  5. Safe-zone margin teks/elemen (6% semua sisi)
  6. QC video MP4 (resolusi, fps, durasi, deteksi frame hitam tak disengaja, audio)
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from PIL import Image

FORBIDDEN_CAPTION_KEYS = {"caption", "captions", "kineticSubtitle", "subtitle", "subtitles"}
DYNAMIC_ELEMENT_KEYS = {
    "route", "shipRoute", "flightRoute", "barChart", "lineChart", "donutChart",
    "statCounter", "timeline", "actorGraph", "dataTable", "video", "youtubeBroll",
    "videoOverlay", "docScan", "docCard", "redactionReveal", "versus", "systemDiagram",
}


@dataclass
class QAReport:
    critical: List[str] = field(default_factory=list)
    major: List[str] = field(default_factory=list)
    minor: List[str] = field(default_factory=list)
    stats: Dict[str, Any] = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        return len(self.critical) == 0 and len(self.major) == 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "passed": self.passed,
            "critical": self.critical,
            "major": self.major,
            "minor": self.minor,
            "stats": self.stats,
        }


def _tokens(text: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]+", str(text or "").lower()) if len(w) >= 3}


def _has_scene_motion(sc: Dict[str, Any]) -> bool:
    cam = sc.get("cam")
    if isinstance(cam, dict):
        cf, ct = cam.get("from"), cam.get("to")
        if isinstance(cf, list) and isinstance(ct, list) and cf != ct:
            return True
    for k in DYNAMIC_ELEMENT_KEYS:
        if sc.get(k):
            return True
    for k in ("image", "archiveFrame"):
        for it in sc.get(k) or []:
            if isinstance(it, dict) and (it.get("kenBurns") or it.get("zoom_to") or it.get("animation")):
                return True
    return False


def inspect_scene_qa(
    scene_data: Dict[str, Any],
    base_dir: str = ".",
    script_text: Optional[str] = None,
    expected_audio_dur: Optional[float] = None,
    max_static_sec: float = 8.0,
) -> QAReport:
    rep = QAReport()
    meta = scene_data.get("meta") or {}
    scenes = scene_data.get("scenes") or []
    W = int(meta.get("width", 1920))
    H = int(meta.get("height", 1080))

    if not scenes:
        rep.critical.append("Daftar scenes kosong.")
        return rep

    script_sents = []
    if script_text:
        for s in re.split(r"(?<=[.!?])\s+|\n+", script_text):
            tok = _tokens(s)
            if len(tok) >= 5:
                script_sents.append(tok)

    prev_end = 0.0
    if float(scenes[0].get("start", 0.0)) > 0.05:
        rep.major.append(f"Scene #1 mulai di {scenes[0].get('start')}s (harus 0.00s tanpa celah awal).")

    checked_assets = 0
    for idx, sc in enumerate(scenes, start=1):
        s0 = float(sc.get("start", 0.0))
        s1 = float(sc.get("end", s0))
        dur = s1 - s0
        if dur <= 0.05:
            rep.critical.append(f"Scene #{idx}: durasi tidak valid ({s0}..{s1}).")
        if idx > 1:
            gap = s0 - prev_end
            if gap > 0.05:
                rep.major.append(f"Scene #{idx}: celah waktu {gap:.2f}s setelah scene #{idx-1} ({prev_end:.2f}s -> {s0:.2f}s).")
            elif gap < -0.05:
                rep.major.append(f"Scene #{idx}: tumpang tindih {-gap:.2f}s dengan scene #{idx-1}.")
        prev_end = max(prev_end, s1)

        # 1. Anti-caption guard
        for fk in FORBIDDEN_CAPTION_KEYS:
            val = sc.get(fk)
            if val:
                rep.critical.append(f"Scene #{idx}: DILARANG mengandung kunci caption/subtitle '{fk}'.")

        # 2. Static visual duration check
        if dur > max_static_sec and not _has_scene_motion(sc):
            rep.major.append(f"Scene #{idx}: visual statis selama {dur:.1f}s (> {max_static_sec}s) tanpa gerakan kamera/animasi.")

        # 3. Inspect elements (assets, upscaling, safe zone, narration-copy detection)
        for k, v in sc.items():
            if not isinstance(v, list):
                continue
            for it in v:
                if not isinstance(it, dict):
                    continue
                # Safe zone check for screen-space pos (0..1)
                pos = it.get("pos")
                if isinstance(pos, (list, tuple)) and len(pos) >= 2 and k not in ("cityPin", "markerCircle", "mapPin3D"):
                    px, py = float(pos[0]), float(pos[1])
                    if 0.0 <= px <= 1.0 and 0.0 <= py <= 1.0:
                        if not (0.06 <= px <= 0.94 and 0.06 <= py <= 0.94):
                            rep.minor.append(f"Scene #{idx} ({k}): posisi {pos} dekat/di luar margin aman 6%.")

                # Narration copy check on text fields
                if script_sents and k in ("text", "quoteCard", "editorialReveal", "docCard"):
                    txt_blob = " ".join(str(it.get(tf) or "") for tf in ("text", "quote", "body"))
                    ttok = _tokens(txt_blob)
                    if len(ttok) >= 7:
                        for st in script_sents:
                            ov = len(ttok & st) / float(max(1, len(ttok)))
                            if ov >= 0.65:
                                rep.critical.append(f"Scene #{idx} ({k}): teks '{txt_blob[:60]}...' menyerupai transkrip narasi (overlap {ov:.0%}).")
                                break

                # docScan zoom bounds check (prevent left/top text clipping)
                if k == "docScan":
                    for fk in ("focus_from", "focus_to"):
                        fv = it.get(fk)
                        if isinstance(fv, (list, tuple)) and len(fv) >= 3:
                            mz = 1.12 if it.get("is_reconstruction") else 1.24
                            if float(fv[2]) > mz:
                                rep.major.append(f"Scene #{idx} (docScan): {fk} zoom {fv[2]} > batas aman {mz} (berisiko memotong teks).")
                # Asset existence & resolution guard
                src = str(it.get("src") or it.get("path") or "").strip()
                if src:
                    p_abs = src if os.path.isabs(src) else os.path.join(base_dir, src)
                    checked_assets += 1
                    if not os.path.isfile(p_abs):
                        rep.critical.append(f"Scene #{idx} ({k}): file aset tidak ditemukan -> '{src}'")
                    elif p_abs.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
                        try:
                            with Image.open(p_abs) as im:
                                iw, ih = im.size
                            req_w = int(float(it.get("w", W * float(it.get("w_frac", 0.80)))))
                            if req_w > iw * 1.25:
                                rep.major.append(
                                    f"Scene #{idx} ({k}): aset '{os.path.basename(p_abs)}' ({iw}x{ih}) diperbesar >1.25x ke lebar {req_w}px."
                                )
                        except Exception as exc:
                            rep.major.append(f"Scene #{idx} ({k}): gagal membaca gambar '{src}': {exc}")

    if expected_audio_dur is not None:
        diff = abs(prev_end - float(expected_audio_dur))
        if diff > 1.5:
            rep.major.append(f"Durasi total scene ({prev_end:.2f}s) berbeda {diff:.2f}s dari durasi audio ({expected_audio_dur:.2f}s).")

    rep.stats = {
        "resolution": f"{W}x{H}",
        "total_scenes": len(scenes),
        "total_duration_s": round(prev_end, 2),
        "checked_assets": checked_assets,
        "critical_count": len(rep.critical),
        "major_count": len(rep.major),
        "minor_count": len(rep.minor),
    }
    return rep


def inspect_rendered_video(
    mp4_path: str,
    expected_w: int = 1920,
    expected_h: int = 1080,
    expected_fps: float = 30.0,
    sample_every_sec: float = 2.0,
) -> Dict[str, Any]:
    """QC otomatis file MP4 akhir: metadata ffprobe + deteksi frame hitam tak disengaja via PyAV."""
    res: Dict[str, Any] = {"file": mp4_path, "exists": os.path.isfile(mp4_path), "issues": []}
    if not res["exists"]:
        res["issues"].append("File MP4 tidak ditemukan.")
        return res

    res["size_mb"] = round(os.path.getsize(mp4_path) / (1024.0 * 1024.0), 2)
    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        out = subprocess.check_output(
            [ffprobe, "-v", "error", "-show_format", "-show_streams", "-of", "json", mp4_path],
            text=True,
        )
        info = json.loads(out)
        vstreams = [s for s in info.get("streams", []) if s.get("codec_type") == "video"]
        astreams = [s for s in info.get("streams", []) if s.get("codec_type") == "audio"]
        if vstreams:
            vs = vstreams[0]
            w, h = int(vs.get("width", 0)), int(vs.get("height", 0))
            fr = str(vs.get("r_frame_rate", "0/1")).split("/")
            fps = float(fr[0]) / max(1.0, float(fr[1])) if len(fr) == 2 else 0.0
            res.update({"width": w, "height": h, "fps": round(fps, 2), "codec": vs.get("codec_name"), "pix_fmt": vs.get("pix_fmt")})
            if (w, h) != (expected_w, expected_h):
                res["issues"].append(f"Resolusi {w}x{h} != target {expected_w}x{expected_h}.")
            if abs(fps - expected_fps) > 0.5:
                res["issues"].append(f"FPS {fps:.2f} != target {expected_fps}.")
            if vs.get("pix_fmt") != "yuv420p":
                res["issues"].append(f"pix_fmt={vs.get('pix_fmt')} (harus yuv420p).")
        res["has_audio"] = len(astreams) > 0
        res["duration_s"] = round(float((info.get("format") or {}).get("duration", 0.0)), 2)

    # Sample frames via PyAV to detect accidental pure-black frames (ignoring first/last 1.2s fade)
    black_timestamps: List[float] = []
    try:
        import av  # type: ignore
        import numpy as np

        container = av.open(mp4_path)
        stream = container.streams.video[0]
        dur = float(res.get("duration_s") or 0.0)
        next_t = max(1.5, sample_every_sec)
        for frame in container.decode(stream):
            ft = float(frame.time) if frame.time is not None else 0.0
            if ft < next_t:
                continue
            if dur > 3.0 and ft > dur - 1.5:
                break
            arr = frame.to_ndarray(format="rgb24")
            luma = float(arr[::8, ::8].mean())
            if luma < 4.0:
                black_timestamps.append(round(ft, 2))
            next_t = ft + sample_every_sec
        container.close()
    except Exception as exc:
        res["frame_scan_warning"] = str(exc)

    res["black_frames_at"] = black_timestamps
    if black_timestamps:
        res["issues"].append(f"Ditemukan frame terlalu gelap/hitam pada detik: {black_timestamps[:10]}")
    res["passed"] = len(res["issues"]) == 0
    return res
