import json
import os
import subprocess
from smart_auto_director import build_smart_scene_from_srt


def enforce_single_map_style(doc: dict, map_mode: str = "paper_parchment") -> dict:
    """Kunci 1 gaya peta yang seragam di seluruh adegan."""
    map_plugins = ("paperMap", "natgeoTerrain", "map3d", "tactileDesk")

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

        if map_mode == "paper_parchment":
            sc["paperMap"] = [{"t": t0, "until": t1, "style": "parchment", "relief": 1.35, "folds": False, "compass": True, "fade_in": 0.0, "fade_out": 0.0}]
        elif map_mode == "paper_dark":
            sc["paperMap"] = [{"t": t0, "until": t1, "style": "dark_atlas", "relief": 1.35, "folds": False, "compass": True, "fade_in": 0.0, "fade_out": 0.0}]
        elif map_mode == "paper_blueprint":
            sc["paperMap"] = [{"t": t0, "until": t1, "style": "blueprint_paper", "relief": 1.35, "folds": False, "compass": True, "fade_in": 0.0, "fade_out": 0.0}]
        elif map_mode == "natgeo":
            sc["natgeoTerrain"] = [{"t": t0, "until": t1}]
        elif map_mode == "satellite_3d":
            sc["map3d"] = [{"t": t0, "until": t1}]

    return doc


def produce_video(
    script_or_srt: str,
    title: str = "DOKUMENTER INVESTIGASI",
    map_mode: str = "paper_parchment",
    vo_wav: str = "vo.wav",
    out_mp4: str = "final_documentary.mp4",
    aspect: str = "16:9",
    fps: int = 30,
    ssaa: int = 1,
):
    doc = build_smart_scene_from_srt(
        script_or_srt,
        title=title,
        aspect=aspect,
        fps=fps,
        words_per_seg=2.6,
        min_seg_dur=3.5,
    )
    doc = enforce_single_map_style(doc, map_mode=map_mode)

    scene_file = "production_scene.json"
    with open(scene_file, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=2, ensure_ascii=False)

    subprocess.run(["python", "auto_media_fetcher.py", "--scene", scene_file, "--media-dir", "media"], check=False)

    cmd = ["python", "render.py", "--scene", scene_file, "--out", out_mp4, "--ssaa", str(ssaa), "--workers", "0"]
    if os.path.isfile(vo_wav):
        cmd.extend(["--audio", vo_wav])
    else:
        cmd.append("--no-audio")

    subprocess.run(cmd, check=True)
    print(f"[SELESAI] Video siap: {out_mp4} (Mode peta: {map_mode})")
