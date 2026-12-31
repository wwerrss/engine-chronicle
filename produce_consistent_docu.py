import json
import os
import subprocess
import sys
from core.smart_director_v2 import SmartDirectorV2, DirectorConfig, build_smart_scene_from_srt


def enforce_single_map_style(doc: dict, map_mode: str = "paper_parchment") -> dict:
    """Kunci gaya peta seragam: Map 2 (paper_parchment/documentary) atau Map 5 (natgeo/non_documentary)."""
    mode = str(map_mode).strip().lower()
    if mode == "auto":
        return doc
    map_plugins = ("paperMap", "natgeoTerrain", "map3d", "globeTransition", "tactileDesk", "cinemaMap")

    for sc in doc.get("scenes", []):
        t0 = float(sc.get("start", 0.0))
        t1 = float(sc.get("end", t0 + 5.0))
        sc["bg"] = "map"
        cam = sc.get("cam")
        if isinstance(cam, dict):
            if isinstance(cam.get("from"), list) and len(cam["from"]) >= 3:
                cam["from"][2] = max(16.0, float(cam["from"][2]))
            if isinstance(cam.get("to"), list) and len(cam["to"]) >= 3:
                cam["to"][2] = max(12.5, float(cam["to"][2]))

        for mp in map_plugins:
            sc.pop(mp, None)

        if mode in ("natgeo", "non_documentary", "non_dokumenter", "explainer"):
            sc["bg"] = "black"
            sc["cinemaMap"] = [{"t": t0, "until": t1, "style": "relief_3d_golden", "pitch": 42.0, "clouds": True, "city_lights": True}]
        elif mode == "cinema_map":
            sc["bg"] = "black"
            sc["cinemaMap"] = [{"t": t0, "until": t1, "style": "relief_3d_golden", "pitch": 45.0, "clouds": True, "city_lights": True, "dof": True}]
        else:
            # Default Dokumenter: Map 2 (paperMap parchment)
            sc["paperMap"] = [{"t": t0, "until": t1, "style": "parchment", "relief": 1.35, "folds": True, "compass": True, "borders": True, "graticule": True, "fade_in": 0.0, "fade_out": 0.0}]

    return doc


def produce_video(
    script_or_srt: str,
    title: str = "DOKUMENTER UNIVERSAL",
    map_mode: str = "auto",
    genre: str = "auto",
    vo_wav: str = "vo.wav",
    out_mp4: str = "final_documentary.mp4",
    aspect: str = "16:9",
    fps: int = 30,
    ssaa: int = 1,
    channel: str = None,
    mode: str = "documentary",
    with_shorts: bool = False,
    publish_pack: bool = False,
    publish_pack_dir: str = "publish_pack",
):
    raw_text = script_or_srt
    if isinstance(script_or_srt, str) and "\n" not in script_or_srt and os.path.isfile(script_or_srt):
        with open(script_or_srt, "r", encoding="utf-8-sig") as f_sc:
            raw_text = f_sc.read()

    w, h = (1080, 1920) if aspect == "9:16" else ((1080, 1080) if aspect == "1:1" else (1920, 1080))
    if str(map_mode).strip().lower() == "auto" or str(mode).strip().lower() == "non_documentary":
        cfg = DirectorConfig(fps=fps, output_width=w, output_height=h, mode=mode, channel=channel)
        doc = SmartDirectorV2(cfg).direct(raw_text, genre=genre, style_preset="auto", mode=mode, channel=channel)
        doc.setdefault("meta", {})["title"] = title
    else:
        doc = build_smart_scene_from_srt(
            raw_text,
            title=title,
            aspect=aspect,
            fps=fps,
            words_per_seg=2.6,
            min_seg_dur=3.5,
        )
        doc = enforce_single_map_style(doc, map_mode=map_mode)

    out_abs = os.path.abspath(out_mp4)
    work_dir = os.path.dirname(out_abs) or "."
    os.makedirs(work_dir, exist_ok=True)
    scene_file = os.path.join(work_dir, "production_scene.json")
    with open(scene_file, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=2, ensure_ascii=False)

    root_dir = os.path.dirname(os.path.abspath(__file__))
    media_dir = os.path.join(work_dir, "media")
    subprocess.run([sys.executable, os.path.join(root_dir, "auto_media_fetcher.py"), "--scene", scene_file, "--media-dir", media_dir], check=False)

    cmd = [sys.executable, os.path.join(root_dir, "render.py"), "--scene", scene_file, "--out", out_abs, "--ssaa", str(ssaa), "--workers", "0"]
    geojson_cand = next((c for c in (
        os.path.join(root_dir, "assets", "earth", "ne_50m_admin_0_countries.geojson"),
        os.path.join(root_dir, "ne_50m_admin_0_countries.geojson"),
        os.path.join(root_dir, "assets", "earth", "ne_110m_countries.geojson"),
    ) if os.path.isfile(c)), None)
    if geojson_cand:
        cmd.extend(["--geojson", geojson_cand])
    if os.path.isfile(vo_wav):
        cmd.extend(["--audio", vo_wav])
    else:
        cmd.append("--no-audio")

    subprocess.run(cmd, check=True)
    print(f"[SELESAI] Video siap: {out_abs} (Mode: {map_mode})")
    shorts_mp4 = None
    if with_shorts:
        from export.shorts_extractor import extract_shorts_scene
        shorts_scene = os.path.join(work_dir, "scene_shorts_9x16.json")
        extract_shorts_scene(doc, out_json_path=shorts_scene)
        shorts_mp4 = os.path.splitext(out_abs)[0] + "_shorts_9x16.mp4"
        sh_cmd = [sys.executable, os.path.join(root_dir, "render.py"), "--scene", shorts_scene, "--out", shorts_mp4, "--ssaa", str(ssaa), "--workers", "0"]
        if os.path.isfile(vo_wav):
            sh_cmd.extend(["--audio", vo_wav])
        else:
            sh_cmd.append("--no-audio")
        subprocess.run(sh_cmd, check=False)

    pack_info = None
    if publish_pack:
        from export.publish_pack_builder import build_publish_pack
        pack_info = build_publish_pack(
            scene_data=doc,
            main_mp4=out_abs,
            shorts_mp4=shorts_mp4 if (shorts_mp4 and os.path.isfile(shorts_mp4)) else None,
            channel=channel or "GarisPetaID",
            out_root=publish_pack_dir,
            title=title,
        )

    return {"scene_json": scene_file, "out_mp4": out_abs, "shorts_mp4": shorts_mp4, "publish_pack": pack_info}
