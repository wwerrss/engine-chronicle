# -*- coding: utf-8 -*-
"""
export/act_renderer.py — Pipeline Render Per-Babak Resumable & Alat Review (Tahap 0B / 7B / 8)
===============================================================================================
Menyediakan:
  - render_single_frame()        : render 1 frame PNG pada timestamp tertentu
  - render_single_scene()        : render 1 scene tunggal ke MP4
  - render_act_contact_sheet()   : grid keyframe dari frame render asli + label nomor scene & timestamp
  - render_animatic()            : render cepat seluruh video (640x360 @ 15fps + audio) untuk Tahap 7B
  - render_acts_resumable()      : render penuh per babak ke Drive + state JSON (aman resume jika Colab putus)
"""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw

from core.style_bible import resolve_style_font


def _engine_root() -> str:
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _default_geojson() -> str:
    root = _engine_root()
    for rel in ("assets/earth/ne_50m_admin_0_countries.geojson", "assets/earth/ne_110m_countries.geojson"):
        p = os.path.join(root, rel)
        if os.path.isfile(p):
            return p
    return "ne_50m_admin_0_countries.geojson"


def _fmt_mmss(sec: float) -> str:
    s = max(0, int(round(sec)))
    return f"{s // 60:02d}:{s % 60:02d}"


def render_single_frame(
    scene_path: str,
    t_sec: float,
    out_png: str,
    width: Optional[int] = None,
    height: Optional[int] = None,
    ssaa: int = 2,
    geojson: Optional[str] = None,
) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(out_png)), exist_ok=True)
    root = _engine_root()
    if root not in sys.path:
        sys.path.insert(0, root)
    from renderer import Renderer, load_plugins, default_plugin_dirs

    load_plugins(default_plugin_dirs(), quiet=True)
    with open(scene_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    meta = data.get("meta") or {}
    cfg = {
        "width": int(width or meta.get("width", 1920)),
        "height": int(height or meta.get("height", 1080)),
        "fps": float(meta.get("fps", 30)),
        "ssaa": int(ssaa),
        "geojson": geojson or _default_geojson(),
        "base_dir": os.path.dirname(os.path.abspath(scene_path)),
    }
    R = Renderer(data, cfg)
    img = R.render(float(t_sec))
    img.save(out_png)
    return out_png


def render_act_contact_sheet(
    scene_path: str,
    out_jpg: str,
    start_scene: int = 0,
    end_scene: Optional[int] = None,
    cols: int = 4,
    thumb_w: int = 480,
    thumb_h: int = 270,
    ssaa: int = 1,
    geojson: Optional[str] = None,
    save_fullres_indices: Optional[List[int]] = None,
    fullres_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """Render 1 keyframe asli per scene dan gabungkan menjadi contact sheet berlabel scene & timestamp."""
    root = _engine_root()
    if root not in sys.path:
        sys.path.insert(0, root)
    from renderer import Renderer, load_plugins, default_plugin_dirs

    load_plugins(default_plugin_dirs(), quiet=True)
    with open(scene_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    scenes = data.get("scenes") or []
    meta = data.get("meta") or {}
    cfg = {
        "width": int(meta.get("width", 1920)),
        "height": int(meta.get("height", 1080)),
        "fps": float(meta.get("fps", 30)),
        "ssaa": int(ssaa),
        "geojson": geojson or _default_geojson(),
        "base_dir": os.path.dirname(os.path.abspath(scene_path)),
    }
    R = Renderer(data, cfg)

    end_i = len(scenes) if end_scene is None else min(len(scenes), int(end_scene))
    subset = list(range(max(0, int(start_scene)), end_i))
    rows = max(1, math.ceil(len(subset) / float(cols)))
    sheet = Image.new("RGB", (cols * thumb_w, rows * thumb_h), (12, 18, 28))
    draw = ImageDraw.Draw(sheet)
    font = resolve_style_font("mono_bold", 16)

    saved_stills: List[str] = []
    if fullres_dir:
        os.makedirs(fullres_dir, exist_ok=True)
    full_set = set(save_fullres_indices or [])

    for slot, s_idx in enumerate(subset):
        sc = scenes[s_idx]
        s0, s1 = float(sc.get("start", 0.0)), float(sc.get("end", 0.0))
        sample_t = s0 + (s1 - s0) * 0.58
        img = R.render(sample_t)
        if s_idx in full_set and fullres_dir:
            sp = os.path.join(fullres_dir, f"still_scene_{s_idx+1:03d}_{sample_t:06.1f}s.png")
            img.save(sp)
            saved_stills.append(sp)
        thumb = img.resize((thumb_w, thumb_h), Image.Resampling.LANCZOS)
        cx, cy = (slot % cols) * thumb_w, (slot // cols) * thumb_h
        sheet.paste(thumb, (cx, cy))
        lbl = f"S{s_idx+1:02d} | {_fmt_mmss(s0)}-{_fmt_mmss(s1)} (@{sample_t:.1f}s)"
        draw.rectangle([cx, cy, cx + int(draw.textlength(lbl, font=font)) + 16, cy + 26], fill=(10, 15, 24))
        draw.text((cx + 8, cy + 4), lbl, font=font, fill=(229, 169, 60))

    os.makedirs(os.path.dirname(os.path.abspath(out_jpg)), exist_ok=True)
    sheet.save(out_jpg, "JPEG", quality=90)
    return {"contact_sheet": out_jpg, "scenes_rendered": len(subset), "fullres_stills": saved_stills}


def render_single_scene(
    scene_path: str,
    scene_index: int,
    out_mp4: str,
    audio_path: Optional[str] = None,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
    ssaa: int = 2,
    crf: int = 17,
    geojson: Optional[str] = None,
) -> str:
    with open(scene_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    sc = data["scenes"][scene_index]
    s0, s1 = float(sc["start"]), float(sc["end"])
    return render_segment(
        scene_path, s0, s1 - s0, out_mp4,
        audio_path=audio_path, width=width, height=height, fps=fps, ssaa=ssaa, crf=crf, geojson=geojson,
    )


def render_segment(
    scene_path: str,
    start_sec: float,
    dur_sec: float,
    out_mp4: str,
    audio_path: Optional[str] = None,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
    ssaa: int = 2,
    crf: int = 17,
    preset: str = "medium",
    geojson: Optional[str] = None,
) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(out_mp4)), exist_ok=True)
    root = _engine_root()
    cmd = [
        sys.executable, os.path.join(root, "render.py"),
        "--scene", scene_path,
        "--out", out_mp4,
        "--geojson", geojson or _default_geojson(),
        "--width", str(width),
        "--height", str(height),
        "--fps", str(fps),
        "--ssaa", str(ssaa),
        "--crf", str(crf),
        "--preset", preset,
        "--encoder", "auto",
        "--workers", "0",
        "--start", f"{start_sec:.3f}",
        "--limit", f"{dur_sec:.3f}",
        "--skip-validate",
    ]
    if audio_path and os.path.isfile(audio_path):
        cmd.extend(["--audio", audio_path])
    else:
        cmd.append("--no-audio")
    res = subprocess.run(cmd, cwd=root, capture_output=True, text=True)
    if res.returncode != 0 or not os.path.isfile(out_mp4):
        raise RuntimeError(f"Render segmen gagal ({start_sec}..{start_sec+dur_sec}): {res.stderr[-800:]}")
    return out_mp4


def render_animatic(
    scene_path: str,
    audio_path: Optional[str],
    out_mp4: str,
    width: int = 640,
    height: int = 360,
    fps: int = 15,
    geojson: Optional[str] = None,
) -> str:
    """Render cepat seluruh video beresolusi rendah + audio narasi untuk review ritme & sinkron (Tahap 7B)."""
    with open(scene_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    dur = float((data.get("meta") or {}).get("duration") or data["scenes"][-1]["end"])
    return render_segment(
        scene_path, 0.0, dur, out_mp4,
        audio_path=audio_path, width=width, height=height, fps=fps, ssaa=1, crf=24, preset="veryfast", geojson=geojson,
    )


def _probe_video_ok(mp4_path: str, min_dur: float = 0.1) -> Tuple[bool, float]:
    if not os.path.isfile(mp4_path) or os.path.getsize(mp4_path) < 10_000:
        return False, 0.0
    ffprobe = shutil.which("ffprobe") or "ffprobe"
    res = subprocess.run(
        [ffprobe, "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=width,height,codec_name:format=duration",
         "-of", "json", mp4_path],
        capture_output=True, text=True,
    )
    if res.returncode != 0:
        return False, 0.0
    try:
        info = json.loads(res.stdout)
        has_v = bool(info.get("streams"))
        dur = float((info.get("format") or {}).get("duration") or 0.0)
        return (has_v and dur >= min_dur), dur
    except Exception:
        return False, 0.0


def _atomic_copy(src_local: str, dst_path: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(dst_path)), exist_ok=True)
    tmp_dst = dst_path + ".tmp"
    shutil.copy2(src_local, tmp_dst)
    os.replace(tmp_dst, dst_path)


def render_acts_resumable(
    scene_path: str,
    audio_path: Optional[str],
    out_dir: str,
    act_ranges: List[Tuple[str, float, float]],
    final_mp4: str,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
    ssaa: int = 2,
    crf: int = 17,
    preset: str = "medium",
    geojson: Optional[str] = None,
    local_work_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Render penuh per babak (video-only) pada local SSD lalu atomic-checkpoint ke Drive,
    diakhiri concat + single-pass AAC 192k 48kHz +faststart mux pada local SSD agar bebas
    drift audio & error Google Drive FUSE. Aman dilanjutkan (resume) jika Colab putus.
    """
    acts_dir = os.path.join(out_dir, "acts")
    os.makedirs(acts_dir, exist_ok=True)
    if local_work_dir is None:
        local_work_dir = "/content/_act_render_work" if os.path.isdir("/content") else os.path.join(out_dir, "_work")
    os.makedirs(local_work_dir, exist_ok=True)

    state_path = os.path.join(out_dir, "render_state.json")
    state: Dict[str, Any] = {}
    if os.path.isfile(state_path):
        try:
            state = json.load(open(state_path, "r", encoding="utf-8"))
        except Exception:
            state = {}

    act_files_drive: List[str] = []
    act_files_local: List[str] = []
    timings: Dict[str, float] = {}

    for act_name, t_start, t_end in act_ranges:
        expected_dur = max(0.2, float(t_end) - float(t_start))
        act_drive = os.path.join(acts_dir, f"{act_name}.mp4")
        act_local = os.path.join(local_work_dir, f"{act_name}.mp4")

        ok_drive, dur_drive = _probe_video_ok(act_drive, min_dur=max(0.15, expected_dur - 1.0))
        if state.get(act_name, {}).get("done") and ok_drive:
            print(f"[RESUME] Melewati {act_name} (verified {dur_drive:.2f}s: {act_drive})", flush=True)
            if not _probe_video_ok(act_local, min_dur=max(0.15, expected_dur - 1.0))[0]:
                shutil.copy2(act_drive, act_local)
            act_files_drive.append(act_drive)
            act_files_local.append(act_local)
            continue

        t0 = time.time()
        print(f"[ACT] Merender {act_name} ({t_start:.2f}s .. {t_end:.2f}s, {expected_dur:.2f}s) di local SSD...", flush=True)
        render_segment(
            scene_path, t_start, expected_dur, act_local,
            audio_path=None, width=width, height=height, fps=fps, ssaa=ssaa, crf=crf, preset=preset, geojson=geojson,
        )
        ok_loc, dur_loc = _probe_video_ok(act_local, min_dur=max(0.15, expected_dur - 1.0))
        if not ok_loc:
            raise RuntimeError(f"Hasil render {act_name} korup/kosong (dur={dur_loc:.2f}s)")
        _atomic_copy(act_local, act_drive)
        dt = round(time.time() - t0, 2)
        timings[act_name] = dt
        state[act_name] = {
            "done": True, "path": act_drive, "start": t_start, "end": t_end,
            "duration_s": round(dur_loc, 3), "elapsed_s": dt, "size_bytes": os.path.getsize(act_drive),
        }
        tmp_st = state_path + ".tmp"
        with open(tmp_st, "w", encoding="utf-8") as sf:
            json.dump(state, sf, indent=2)
        os.replace(tmp_st, state_path)
        act_files_drive.append(act_drive)
        act_files_local.append(act_local)

    # Local concat + single-pass audio mux (AAC 192k 48kHz + faststart) -> atomic copy to Drive
    concat_txt = os.path.join(local_work_dir, "concat_list.txt")
    with open(concat_txt, "w", encoding="utf-8") as cf:
        for p in act_files_local:
            cf.write(f"file '{os.path.abspath(p)}'\n")

    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    local_final = os.path.join(local_work_dir, os.path.basename(final_mp4))
    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", concat_txt]
    if audio_path and os.path.isfile(audio_path):
        local_audio = os.path.join(local_work_dir, "_master_audio" + os.path.splitext(audio_path)[1])
        if not os.path.isfile(local_audio) or os.path.getsize(local_audio) != os.path.getsize(audio_path):
            shutil.copy2(audio_path, local_audio)
        cmd += ["-i", local_audio, "-map", "0:v:0", "-map", "1:a:0",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-shortest"]
    else:
        cmd += ["-c:v", "copy"]
    cmd += ["-movflags", "+faststart", local_final]
    subprocess.run(cmd, check=True)
    ok_fin, dur_fin = _probe_video_ok(local_final, min_dur=0.2)
    if not ok_fin:
        raise RuntimeError(f"Final mux gagal/korup: {local_final}")
    _atomic_copy(local_final, final_mp4)
    return {
        "final_mp4": final_mp4, "duration_s": round(dur_fin, 3),
        "acts": act_files_drive, "timings": timings, "state_json": state_path,
    }
