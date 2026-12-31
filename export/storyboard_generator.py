from __future__ import annotations

import math
import os
import re
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw

from graphics.typography_engine import load_paired_font
from maps.cinema_globe import (
    CinemaGlobeRenderer,
    DEFAULT_DOCUMENTARY_THEME,
    render_editorial_labels,
    resolve_style,
)
from maps.projection_engine import GlobeCamera
from maps.tactical_overlays import render_callout_cards, render_tactical_arrows

_GEO_KEYWORDS: List[Tuple[str, float, float, str, str, str]] = [
    ("malaka", 101.2, 2.2, "regional", "conflict", "CHOKEPOINT // 02°12'N 101°12'E"),
    ("singapura", 103.82, 1.35, "country", "economy", "HUB LOGISTIK // 01°21'N 103°49'E"),
    ("jakarta", 106.85, -6.21, "country", "maritime", "PELABUHAN UTAMA // 06°12'S 106°51'E"),
    ("indonesia", 113.5, -2.0, "regional", "conflict", "ZONA FOKUS // ARCHIPELAGO"),
    ("nusantara", 113.5, -2.0, "regional", "economy", "KORIDOR MARITIM // IDN"),
    ("papua", 136.5, -4.0, "country", "economy", "SEKTOR TIMUR // PAPUA"),
    ("sulawesi", 121.5, -2.0, "country", "maritime", "ALKI II // SULAWESI"),
    ("suez", 32.34, 30.58, "country", "conflict", "CHOKEPOINT // SUEZ"),
    ("hormuz", 56.25, 26.57, "country", "conflict", "CHOKEPOINT // HORMUZ"),
    ("global", 104.0, 2.0, "global", "maritime", "PERSPEKTIF GLOBAL"),
    ("dunia", 104.0, 2.0, "global", "maritime", "PERSPEKTIF GLOBAL"),
]


def _split_narration_beats(
    script: str,
    words_per_sec: float = 2.4,
    min_duration: float = 2.8,
) -> List[Dict[str, Any]]:
    raw_sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", str(script or "").strip()) if s.strip()]
    beats: List[Dict[str, Any]] = []
    cur_t = 0.0
    wps = max(0.5, float(words_per_sec))
    for idx, sent in enumerate(raw_sentences):
        words = max(1, len(sent.split()))
        dur = max(float(min_duration), round(words / wps, 2))
        beats.append({
            "index": idx,
            "text": sent,
            "t": round(cur_t, 3),
            "until": round(cur_t + dur, 3),
            "duration": dur,
        })
        cur_t += dur
    return beats


def _detect_geo_focus(text: str, fallback_lon: float = 20.0, fallback_lat: float = 15.0) -> Tuple[float, float, str, str, str, str]:
    low = text.lower()
    for kw, lon, lat, view, cat, kicker in _GEO_KEYWORDS:
        if kw in low:
            return lon, lat, view, cat, kicker, kw.upper()
    try:
        from maps.geo_resolver import resolve as _geo_resolve
        res = _geo_resolve(text)
        if res is not None and getattr(res, "source", "default") != "default":
            kind = getattr(res, "kind", "regional")
            view = "global" if res.span_deg >= 90.0 else ("regional" if res.span_deg >= 25.0 else "country")
            return float(res.lon), float(res.lat), view, "economy", f"SECTOR // {str(kind).upper()}", str(res.name).upper()
    except Exception:
        pass
    return fallback_lon, fallback_lat, "global", "economy", "PERSPEKTIF GLOBAL", "GLOBAL FOCUS"


def generate_documentary_scene(
    narration_script: str,
    title: str = "DOKUMENTER UNIVERSAL",
    aspect: str = "16:9",
    fps: int = 30,
    words_per_sec: float = 2.4,
    grade_preset: str = "geopolitical_intel",
    map_theme: str = DEFAULT_DOCUMENTARY_THEME,
    highlight_countries: Optional[List[str]] = None,
    default_tilt_deg: float = 36.0,
) -> Dict[str, Any]:
    beats = _split_narration_beats(narration_script, words_per_sec=words_per_sec, min_duration=2.8)
    if not beats:
        beats = [{"index": 0, "text": title, "t": 0.0, "until": 5.0, "duration": 5.0}]

    total_dur = max(4.0, float(beats[-1]["until"]))
    w, h = (1080, 1920) if aspect == "9:16" else ((1080, 1080) if aspect == "1:1" else (1920, 1080))
    if highlight_countries is not None:
        hl = list(highlight_countries)
    else:
        hl = []
        try:
            from maps.geo_resolver import resolve_script as _geo_resolve_script
            for loc in _geo_resolve_script(narration_script):
                if getattr(loc, "iso_a3", "") and getattr(loc, "kind", "") == "country":
                    hl.append(loc.name)
                elif getattr(loc, "iso_a3", ""):
                    hl.append(loc.iso_a3)
        except Exception:
            pass
        hl = list(dict.fromkeys(hl))

    map_shots: List[Dict[str, Any]] = []
    captions: List[Dict[str, Any]] = []
    sfx_events: List[Dict[str, Any]] = []

    prev_lon, prev_lat, prev_view = 20.0, 15.0, "global"
    route_waypoints: List[List[float]] = []

    for idx, b in enumerate(beats):
        t0 = float(b["t"])
        t1 = float(b["until"])
        txt = str(b["text"]).strip()

        lon, lat, view, cat, kicker, focus_name = _detect_geo_focus(txt, fallback_lon=prev_lon, fallback_lat=prev_lat)
        if idx == 0:
            cam_from = {"view": "global", "lon": lon - 12.0, "lat": lat + 5.0, "morph": 0.0, "tilt_deg": 0.0}
            cam_to = {"view": view, "lon": lon, "lat": lat, "morph": 1.0, "tilt_deg": default_tilt_deg}
        else:
            cam_from = {"view": prev_view, "lon": prev_lon, "lat": prev_lat, "morph": 1.0, "tilt_deg": default_tilt_deg * 0.8}
            cam_to = {"view": view, "lon": lon, "lat": lat, "morph": 1.0, "tilt_deg": default_tilt_deg}

        if not route_waypoints or (abs(route_waypoints[-1][0] - lon) > 0.5 or abs(route_waypoints[-1][1] - lat) > 0.5):
            route_waypoints.append([lon, lat])

        shot_routes = []
        if len(route_waypoints) >= 2:
            shot_routes.append({
                "name": f"Koridor_{idx+1}",
                "waypoints": list(route_waypoints[-4:]),
                "category": cat,
                "dashed": (cat == "maritime"),
                "arc_height": 0.055,
                "t_start": t0,
                "t_end": t1,
            })

        short_note = txt[:44] + ("..." if len(txt) > 44 else "")
        shot_cards = [{
            "lon": lon,
            "lat": lat,
            "category": cat,
            "kicker": kicker,
            "title": focus_name,
            "body": [short_note],
            "offset": (85 if idx % 2 == 0 else -85, -85),
        }]

        map_shots.append({
            "t": round(t0, 3),
            "until": round(t1, 3),
            "theme": map_theme,
            "projection": "equal_earth",
            "highlight_countries": hl,
            "cam_from": cam_from,
            "cam_to": cam_to,
            "routes": shot_routes,
            "callouts": shot_cards,
            "cities": True,
        })

        captions.append({
            "t": round(t0 + 0.1, 3),
            "until": round(max(t0 + 0.5, t1 - 0.1), 3),
            "text": txt,
            "style": "documentary_clean",
        })

        sfx_events.append({
            "t": round(t0, 3),
            "preset": "map_zoom_whoosh" if idx % 2 == 0 else "chokepoint_alert",
            "duration": 0.85,
            "gain": 0.72,
        })

        prev_lon, prev_lat, prev_view = lon, lat, view

    scenes_list: List[Dict[str, Any]] = []
    for sh, cap in zip(map_shots, captions):
        c_from = sh.get("cam_from") or {}
        c_to = sh.get("cam_to") or c_from
        scenes_list.append({
            "start": float(sh["t"]),
            "end": float(sh["until"]),
            "bg": "map",
            "cam": {
                "from": [float(c_from.get("lon", 105.0)), float(c_from.get("lat", -1.5)), 48.0],
                "to": [float(c_to.get("lon", 105.0)), float(c_to.get("lat", -1.5)), 24.0],
            },
            "map3d": [sh],
            "caption": [cap],
        })

    return {
        "meta": {
            "title": title,
            "width": w,
            "height": h,
            "fps": int(fps),
            "duration": round(total_dur, 3),
            "aspect": aspect,
            "grade": {"preset": grade_preset},
            "broadcast_audio": {
                "target_lufs": -14.0,
                "ambience_preset": "ambient_intel_room",
                "sfx_events": sfx_events,
            },
        },
        "scenes": scenes_list,
        "map3d": map_shots,
        "caption": captions,
    }


def render_storyboard_sheet(
    scene_data: Dict[str, Any],
    out_png_path: Optional[str] = None,
    thumb_w: int = 560,
    thumb_h: int = 315,
    cols: int = 2,
) -> Image.Image:
    shots = list(scene_data.get("map3d") or [])
    captions = list(scene_data.get("caption") or [])
    if not shots and isinstance(scene_data.get("scenes"), list):
        for sc in scene_data["scenes"]:
            if isinstance(sc, dict):
                shots.extend(sc.get("map3d") or [])
                captions.extend(sc.get("caption") or [])
    meta = scene_data.get("meta", {})
    title = str(meta.get("title", "CHRONICLE V3.6 NETFLIX STORYBOARD"))

    if not shots:
        shots = [{"t": 0.0, "until": 4.0, "cam_from": {"view": "global", "lon": 108.0, "lat": -2.0}}]

    n_shots = len(shots)
    n_cols = max(1, min(int(cols), n_shots))
    n_rows = int(math.ceil(n_shots / float(n_cols)))

    header_h = 58
    card_pad = 16
    caption_bar_h = 58
    cell_w = thumb_w + card_pad * 2
    cell_h = thumb_h + caption_bar_h + card_pad * 2

    sheet_w = n_cols * cell_w + card_pad
    sheet_h = header_h + n_rows * cell_h + card_pad
    sheet = Image.new("RGB", (sheet_w, sheet_h), (8, 12, 20))
    draw = ImageDraw.Draw(sheet)

    f_title = load_paired_font("display_bold", size=20, pairing_name="johnny_harris_map")
    f_mono = load_paired_font("mono_bold", size=12, pairing_name="johnny_harris_map")
    f_body = load_paired_font("body_regular", size=14, pairing_name="johnny_harris_map")

    draw.rectangle([0, 0, sheet_w, header_h], fill=(15, 23, 42))
    draw.rectangle([0, 0, 6, header_h], fill=(229, 9, 20))
    draw.text((22, 17), f"{title}  |  {n_shots} SHOTS  |  TOTAL {meta.get('duration', 0)}s", font=f_title, fill=(248, 250, 252))

    for idx, sh in enumerate(shots):
        r = idx // n_cols
        c = idx % n_cols
        x0 = card_pad + c * cell_w
        y0 = header_h + card_pad + r * cell_h

        t_start = float(sh.get("t", 0.0))
        t_end = float(sh.get("until", t_start + 3.0))
        t_mid = 0.5 * (t_start + t_end)

        theme = str(sh.get("theme", DEFAULT_DOCUMENTARY_THEME))
        hl = sh.get("highlight_countries") or []
        c_to = sh.get("cam_to") or sh.get("cam_from") or {}
        tilt_deg = float(c_to.get("tilt_deg", 36.0))
        if "view" in c_to:
            cam = GlobeCamera.from_view_level(
                level=str(c_to.get("view", "regional")),
                lon=float(c_to.get("lon", 108.0)),
                lat=float(c_to.get("lat", -2.0)),
                morph_t=float(c_to.get("morph", 1.0)),
                flat_projection=str(sh.get("projection", "equal_earth")),
            )
        else:
            cam = GlobeCamera(
                center_lon=float(c_to.get("lon", 108.0)),
                center_lat=float(c_to.get("lat", -2.0)),
                zoom=float(c_to.get("zoom", 2.2)),
                morph_t=float(c_to.get("morph", 1.0)),
            )

        renderer = CinemaGlobeRenderer(theme=theme, highlight_countries=hl)
        thumb = renderer.render_frame(thumb_w, thumb_h, cam=cam, tilt_deg=tilt_deg)

        if sh.get("routes"):
            thumb = render_tactical_arrows(thumb, sh["routes"], cam=cam, progress=1.0, tilt_deg=tilt_deg)
        if sh.get("cities", True):
            thumb = render_editorial_labels(thumb, cam=cam, theme=theme, tilt_deg=tilt_deg)
        if sh.get("callouts"):
            thumb = render_callout_cards(thumb, sh["callouts"], cam=cam, anim_t=1.0, tilt_deg=tilt_deg)

        draw.rounded_rectangle([x0, y0, x0 + cell_w - card_pad, y0 + cell_h - card_pad], radius=6, fill=(15, 23, 42), outline=(51, 65, 85), width=1)
        sheet.paste(thumb, (x0 + 8, y0 + 8))

        cap_txt = ""
        for cp in captions:
            if float(cp.get("t", 0.0)) <= t_mid <= float(cp.get("until", 0.0)) + 0.2:
                cap_txt = str(cp.get("text", ""))
                break
        if not cap_txt and idx < len(captions):
            cap_txt = str(captions[idx].get("text", ""))

        sname, _ = resolve_style(theme)
        badge = f"SHOT {idx+1:02d}  [{t_start:.1f}s-{t_end:.1f}s]  {sname.upper()}  TILT {tilt_deg:.0f}°"
        draw.text((x0 + 12, y0 + thumb_h + 15), badge, font=f_mono, fill=(245, 158, 11))
        short_cap = (cap_txt[:74] + "...") if len(cap_txt) > 77 else cap_txt
        draw.text((x0 + 12, y0 + thumb_h + 36), short_cap, font=f_body, fill=(226, 232, 240))

    if out_png_path:
        os.makedirs(os.path.dirname(os.path.abspath(out_png_path)), exist_ok=True)
        sheet.save(out_png_path, format="PNG")
    return sheet
