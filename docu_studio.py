# -*- coding: utf-8 -*-
"""
docu_studio.py - Studio Produksi Dokumenter Panjang Chronicle V4
Menyusun daftar babak cerita menjadi scene.json + master_audio.wav siap render.
"""
from __future__ import annotations
import logging

import json
import os
import subprocess
import sys
from typing import Any, Dict, List, Optional

from v4_sound_designer import build_master_audio
logger = logging.getLogger(__name__)

try:
    from maps.geo_resolver import resolve as _geo_resolve
except Exception as _exc:
    logger.warning("[module_init] gagal memuat modul opsional (maps.geo_resolver): %s", _exc)
    _geo_resolve = None

try:
    from core.project_manager import create_project, get_paths, get_project_meta, save_project
except Exception as _exc:
    logger.warning("[module_init] gagal memuat modul opsional (core.project_manager): %s", _exc)
    create_project = get_paths = get_project_meta = save_project = None


def compile_documentary(
    chapters: List[Dict[str, Any]],
    title: str = "Dokumenter Geopolitik Chronicle V6",
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
    out_json: str = "longform_scene.json",
    out_wav: str = "longform_master.wav",
    vo_path: Optional[str] = None,
    music_path: str = "assets/bgm/geopolitics_ambient.wav",
    project_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Kompilasi daftar babak (`chapters`) menjadi file JSON skenario + master audio 48 kHz.
    Setiap item di `chapters` dapat berisi:
      - dur / duration : durasi babak dalam detik (mis. 8.0)
      - cam_from       : [lon, lat, span_deg] awal
      - cam_to         : [lon, lat, span_deg] akhir (opsional, otomatis drift halus jika kosong)
      - regions        : [{"name": "Indonesia", "fill": "#2B6777", "outline": "#8CE0EC"}, ...]
      - pins           : [{"pos": [lon, lat], "name": "KOTA", "sub": "KET"}, ...]
      - flights        : [{"from": [...], "to": [...], "aircraft": "airliner", "label": "..."}, ...]
      - ships          : [{"waypoints": [[...], ...], "vessel": "cargo", "label": "..."}, ...]
      - eyebrow, title, subtitle : judul babak
      - news           : {"source": "...", "headline": "...", "body": "teks *sorotan*"}
      - callout        : {"target": [0.5, 0.5], "box": [0.72, 0.3], "label": "...", "value": "...", "note": "..."}
      - stat           : {"to": 85.4, "suffix": "%", "label": "..."}
      - captions       : [{"offset": 0.3, "dur": 3.5, "text": "Narasi layar..."}, ...]
    """
    if project_id is not None or (out_json == "longform_scene.json" and create_project is not None):
        if create_project is not None and get_paths is not None:
            if project_id and get_project_meta is not None and get_project_meta(project_id) is not None:
                _pm_paths = get_paths(project_id)
            else:
                aspect_str = "9:16" if height > width else "16:9"
                _pm_meta = create_project(title, fps=fps, aspect=aspect_str)
                project_id = _pm_meta.project_id
                _pm_paths = get_paths(project_id)
            if out_json == "longform_scene.json":
                out_json = _pm_paths.scene_json
            if out_wav == "longform_master.wav":
                out_wav = os.path.join(_pm_paths.audio_dir, "longform_master.wav")

    doc: Dict[str, Any] = {
        "meta": {
            "title": title,
            "width": width,
            "height": height,
            "fps": fps,
            "vignette": 0.20,
            **({"project_id": project_id} if project_id else {}),
        },
        "scenes": [],
    }

    cursor = 0.0
    for idx, ch in enumerate(chapters):
        dur = float(ch.get("dur", ch.get("duration", 7.0)))
        t0 = round(cursor, 3)
        t1 = round(cursor + dur, 3)
        cursor = t1

        if "cam_from" in ch:
            cf = list(ch["cam_from"])
        elif _geo_resolve is not None:
            ch_text = " ".join(
                [str(ch.get("title", "")), str(ch.get("subtitle", ""))]
                + [str(cp.get("text", "")) for cp in (ch.get("captions") or []) if isinstance(cp, dict)]
            ).strip()
            g_res = _geo_resolve(ch_text) if ch_text else None
            cf = g_res.to_cam_from() if (g_res and g_res.source != "default") else [0.0, 20.0, 120.0]
        else:
            cf = [0.0, 20.0, 120.0]
        ct = list(ch.get("cam_to", [cf[0] + (2.5 if idx % 2 == 0 else -2.5), cf[1] - 0.8, cf[2] * 0.86]))

        sc: Dict[str, Any] = {
            "start": t0,
            "end": t1,
            "basemap": {"style": ch.get("basemap", "dark"), "vignette": 0.20},
            "cam": {"from": cf, "to": ct},
            "cloudLayer": [{"t": t0, "opacity": 0.11, "speed": 13.0, "parallax": 1.35}],
            "cinemaLens": [{"t": t0, "tiltShift": 0.22, "focusY": 0.50, "grain": 0.0}],
        }

        if ch.get("regions"):
            sc["region"] = [
                {
                    "name": r["name"],
                    "fill": r.get("fill", "#2B6777"),
                    "alpha": float(r.get("alpha", 0.34)),
                    "outline": r.get("outline", "#8CE0EC"),
                }
                for r in ch["regions"]
            ]

        if ch.get("pins"):
            sc["cityPin"] = [
                {
                    "t": round(t0 + 0.2 + i * 0.22, 2),
                    "pos": p["pos"],
                    "name": p.get("name", ""),
                    "sub": p.get("sub", ""),
                    "accent": p.get("accent", "#F4B942"),
                }
                for i, p in enumerate(ch["pins"])
            ]

        if ch.get("ships"):
            sc["shipRoute"] = []
            for i, sh in enumerate(ch["ships"]):
                item = {
                    "t": round(t0 + 0.3 + i * 0.35, 2),
                    "dur": round(max(2.0, dur - 1.1), 2),
                    "vessel": sh.get("vessel", "cargo"),
                    "color": sh.get("color", "#335C81"),
                    "accent": sh.get("accent", "#55D6C2"),
                    "size": sh.get("size", 38),
                    "wake": sh.get("wake", True),
                    "sonar": sh.get("sonar", True),
                    "hudPos": sh.get("hudPos", "below"),
                    "label": sh.get("label", "VESSEL TRACK"),
                }
                if "waypoints" in sh:
                    item["waypoints"] = sh["waypoints"]
                else:
                    item["from"] = sh["from"]
                    item["to"] = sh["to"]
                sc["shipRoute"].append(item)

        if ch.get("flights"):
            sc["flightRoute"] = []
            for i, fl in enumerate(ch["flights"]):
                item = {
                    "t": round(t0 + 0.35 + i * 0.35, 2),
                    "dur": round(max(2.0, dur - 1.1), 2),
                    "aircraft": fl.get("aircraft", "airliner"),
                    "color": fl.get("color", "#F8FAFC"),
                    "accent": fl.get("accent", "#F4B942"),
                    "size": fl.get("size", 42),
                    "altitude": fl.get("altitude", 1.15),
                    "contrail": fl.get("contrail", True),
                    "hudPos": fl.get("hudPos", "above"),
                    "label": fl.get("label", "FLIGHT TRACK"),
                }
                if "waypoints" in fl:
                    item["waypoints"] = fl["waypoints"]
                else:
                    item["from"] = fl["from"]
                    item["to"] = fl["to"]
                sc["flightRoute"].append(item)

        if ch.get("title"):
            sc["maskedTitle"] = [{
                "t": round(t0 + 0.15, 2),
                "eyebrow": ch.get("eyebrow", f"BABAK {idx + 1:02d}"),
                "title": ch["title"],
                "subtitle": ch.get("subtitle", ""),
                "pos": ch.get("title_pos", [0.04, 0.05]),
                "accent": ch.get("accent", "#F4B942"),
                "size": int(ch.get("title_size", 42)),
            }]

        if ch.get("news"):
            nw = ch["news"]
            sc["newsClip"] = [{
                "t": round(t0 + min(1.2, dur * 0.18), 2),
                "source": nw.get("source", "ARSIP DOKUMENTER"),
                "date": nw.get("date", "2026"),
                "headline": nw.get("headline", ""),
                "body": nw.get("body", ""),
                "pos": nw.get("pos", [0.22, 0.76]),
                "w": int(nw.get("w", 450)),
                "tilt": float(nw.get("tilt", -1.8)),
                "hl_delay": 0.3,
                "hl_dur": 0.8,
            }]

        if ch.get("callout"):
            co = ch["callout"]
            sc["leaderCallout"] = [{
                "t": round(t0 + min(1.5, dur * 0.22), 2),
                "target": co.get("target", [0.50, 0.50]),
                "box": co.get("box", [0.70, 0.30]),
                "label": co.get("label", "DATA LOKASI"),
                "value": co.get("value", ""),
                "note": co.get("note", ""),
                "accent": co.get("accent", "#55D6C2"),
            }]

        if ch.get("stat"):
            st = ch["stat"]
            sc["statCounter"] = [{
                "t": round(t0 + min(0.8, dur * 0.12), 2),
                "from": float(st.get("from", 0)),
                "to": float(st.get("to", 100)),
                "decimals": int(st.get("decimals", 0)),
                "prefix": st.get("prefix", ""),
                "suffix": st.get("suffix", ""),
                "label": st.get("label", "STATISTIK"),
                "pos": st.get("pos", [0.22, 0.82]),
                "accent": st.get("accent", "#F4B942"),
                "size": int(st.get("size", 42)),
                "dur": round(min(2.4, dur * 0.45), 2),
            }]

        if ch.get("captions"):
            sc["caption"] = [
                {
                    "t": round(t0 + float(cp.get("offset", 0.2)), 2),
                    "until": round(min(t1 - 0.15, t0 + float(cp.get("offset", 0.2)) + float(cp.get("dur", 3.0))), 2),
                    "text": cp["text"],
                }
                for cp in ch["captions"]
            ]

        doc["scenes"].append(sc)

    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=2, ensure_ascii=False)

    build_master_audio(
        scene_doc=doc,
        vo_path=vo_path,
        music_path=music_path if os.path.isfile(music_path) else None,
        out_wav=out_wav,
    )
    print(f"[Studio] Skenario '{out_json}' ({len(chapters)} babak, {cursor:.1f}s) & audio '{out_wav}' siap.")
    return doc


def render_documentary(
    scene_json: str = "longform_scene.json",
    audio_wav: str = "longform_master.wav",
    out_mp4: str = "dokumenter_final.mp4",
    ssaa: int = 2,
    crf: int = 16,
):
    cmd = [
        sys.executable, "render.py",
        "--scene", scene_json,
        "--audio", audio_wav,
        "--out", out_mp4,
        "--ssaa", str(ssaa),
        "--crf", str(crf),
    ]
    subprocess.run(cmd, check=True)
    return out_mp4
