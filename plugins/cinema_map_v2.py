# -*- coding: utf-8 -*-
"""
plugins/cinema_map_v2.py — CinemaMap V10 (True 3D Relief Documentary Map Plugin)
================================================================================
Powered by maps.relief_3d_engine.Relief3DMapEngine (GPU PyTorch CUDA):
  - Real AWS Terrarium 3D DEM + Esri Satellite Imagery + Esri Ocean Bathymetry
  - 44-step GPU raymarched mountain shadows + 3-scale cavity AO + ridge specular
  - True 3D pinhole camera with pitch/yaw + 6-step GPU Parallax Occlusion Mapping (POM)
  - Real NASA VIIRS golden-hour city lights with 2-scale optical bloom
  - Engraved serif country & rotated ocean typography + crisp Natural Earth borders
  - Animated electric-cyan glowing rivers & warm golden dashed routes along real rivers
  - 3D volumetric parallax clouds with cast terrain shadows + storm columns, rain & lightning
  - Dynamic ocean Fresnel horizon reflection + Z-depth Tilt-Shift DoF + ACES Filmic grade

100% backward-compatible with legacy ENGINE v2.x `cinemaMap` scene.json entries AND
supports full V10 parameters + `bg: "map_3d"` / `bg: "cinema_map"` directly in renderer.py.
"""
from __future__ import annotations

import logging
import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

try:
    from renderer import register_element
except Exception:
    from render import register_element
from maps.relief_3d_engine import get_relief_3d_engine

logger = logging.getLogger(__name__)

_STYLE_ALIAS = {
    "johnny_harris_cinema": "relief_3d_golden",
    "satellite_golden": "relief_3d_golden",
    "satellite_tilt": "relief_3d_golden",
    "parchment_map": "relief_3d_golden",
    "natgeo_relief": "relief_3d_golden",
    "relief_3d_golden": "relief_3d_golden",
    "arctic_investigative": "arctic_investigative",
    "dark_intel": "arctic_investigative",
}


def _zoom_to_span(z_val: float) -> float:
    return max(1.0, min(140.0, 360.0 / (2.0 ** max(0.2, float(z_val) - 1.0))))


def _bool_or_float(val: Any, default_true: float, default_val: float) -> float:
    if val is None:
        return default_val
    if isinstance(val, bool):
        return default_true if val else 0.0
    try:
        return float(val)
    except Exception:
        return default_val


def _parse_cam_spec(spec: Any, fallback: Tuple[float, float, float, float, float]) -> Tuple[float, float, float, float, float]:
    """Parse cam spec (list/tuple/dict) into (lon, lat, span_deg, pitch_deg, yaw_deg)."""
    lon, lat, span, pitch, yaw = fallback
    if spec is None:
        return (lon, lat, span, pitch, yaw)
    if isinstance(spec, dict):
        lon = float(spec.get("lon", spec.get("cx_lon", lon)))
        lat = float(spec.get("lat", spec.get("cy_lat", lat)))
        if "span" in spec or "span_deg" in spec:
            span = float(spec.get("span", spec.get("span_deg", span)))
        elif "zoom" in spec:
            span = _zoom_to_span(float(spec["zoom"]))
        pitch = float(spec.get("pitch", spec.get("tilt", pitch)))
        yaw = float(spec.get("yaw", spec.get("bearing", yaw)))
        return (lon, lat, max(1.0, span), pitch, yaw)
    if isinstance(spec, (list, tuple)) and len(spec) >= 2:
        lon = float(spec[0])
        lat = float(spec[1])
        if len(spec) >= 3:
            span = max(1.0, float(spec[2]))
        if len(spec) >= 4:
            pitch = float(spec[3])
        if len(spec) >= 5:
            yaw = float(spec[4])
        return (lon, lat, span, pitch, yaw)
    return (lon, lat, span, pitch, yaw)


def _extract_cam_from_ctx(ctx_cam: Any) -> Tuple[float, float, float]:
    try:
        cx_lon = float(ctx_cam.cx)
        cy_lat = math.degrees(2.0 * math.atan(math.exp(float(ctx_cam.cy))) - math.pi / 2.0)
        span_deg = max(1.0, float(ctx_cam.span))
        return (cx_lon, cy_lat, span_deg)
    except Exception:
        return (33.0, 26.5, 16.0)


def render_cinema_map_v10(
    W: int,
    H: int,
    it: Dict[str, Any],
    t: float = 0.0,
    t0: float = 0.0,
    until: float = 8.0,
    ctx_cam: Any = None,
    easing_fn: Any = None,
) -> Image.Image:
    """High-level CinemaMap V10 renderer usable by both `cinemaMap` plugin and `bg: map_3d`."""
    base_lon, base_lat, base_span = _extract_cam_from_ctx(ctx_cam) if ctx_cam is not None else (33.0, 26.5, 16.0)
    default_pitch = float(it.get("pitch", it.get("tilt", it.get("tilt_deg", 42.0))))
    default_yaw = float(it.get("yaw", it.get("bearing", 0.0)))
    fb = (base_lon, base_lat, base_span, default_pitch, default_yaw)

    cf_raw = it.get("cam_from") or it.get("cam")
    ct_raw = it.get("cam_to") or cf_raw

    if cf_raw is not None:
        cf = _parse_cam_spec(cf_raw, fb)
        ct = _parse_cam_spec(ct_raw, cf)
        # Allow explicit pitch_from/pitch_to & yaw_from/yaw_to overrides even with 3-item cam_from/cam_to
        cf = (
            cf[0], cf[1], cf[2],
            float(it.get("pitch_from", it.get("tilt_from", cf[3]))),
            float(it.get("yaw_from", it.get("bearing_from", cf[4]))),
        )
        ct = (
            ct[0], ct[1], ct[2],
            float(it.get("pitch_to", it.get("tilt_to", ct[3]))),
            float(it.get("yaw_to", it.get("bearing_to", ct[4]))),
        )
    elif any(k in it for k in ("lat_from", "lon_from", "lat", "lon", "cx_lon", "cy_lat", "pitch_from", "tilt_from")):
        lon_f = float(it.get("lon_from", it.get("lon", it.get("cx_lon", base_lon))))
        lat_f = float(it.get("lat_from", it.get("lat", it.get("cy_lat", base_lat))))
        if "span_from" in it or "span" in it or "span_deg" in it:
            span_f = float(it.get("span_from", it.get("span", it.get("span_deg", base_span))))
        elif "zoom_from" in it or "zoom" in it:
            span_f = _zoom_to_span(float(it.get("zoom_from", it.get("zoom", 4.0))))
        else:
            span_f = base_span
        pitch_f = float(it.get("pitch_from", it.get("tilt_from", default_pitch)))
        yaw_f = float(it.get("yaw_from", it.get("bearing_from", default_yaw)))

        lon_t = float(it.get("lon_to", lon_f))
        lat_t = float(it.get("lat_to", lat_f))
        if "span_to" in it:
            span_t = float(it["span_to"])
        elif "zoom_to" in it:
            span_t = _zoom_to_span(float(it["zoom_to"]))
        else:
            span_t = span_f
        pitch_t = float(it.get("pitch_to", it.get("tilt_to", pitch_f)))
        yaw_t = float(it.get("yaw_to", it.get("bearing_to", yaw_f)))

        cf = (lon_f, lat_f, max(1.0, span_f), pitch_f, yaw_f)
        ct = (lon_t, lat_t, max(1.0, span_t), pitch_t, yaw_t)
    else:
        # Track ctx.cam directly, optionally animating pitch/yaw
        pitch_f = float(it.get("pitch_from", it.get("tilt_from", default_pitch)))
        pitch_t = float(it.get("pitch_to", it.get("tilt_to", pitch_f)))
        yaw_f = float(it.get("yaw_from", it.get("bearing_from", default_yaw)))
        yaw_t = float(it.get("yaw_to", it.get("bearing_to", yaw_f)))
        cf = (base_lon, base_lat, base_span, pitch_f, yaw_f)
        ct = (base_lon, base_lat, base_span, pitch_t, yaw_t)

    raw_p = max(0.0, min(1.0, (t - t0) / max(0.001, until - t0)))
    p = float(easing_fn(raw_p)) if callable(easing_fn) else raw_p

    cx_lon = cf[0] + p * (ct[0] - cf[0])
    cy_lat = cf[1] + p * (ct[1] - cf[1])
    span_deg = max(1.0, cf[2] + p * (ct[2] - cf[2]))
    pitch_deg = cf[3] + p * (ct[3] - cf[3])
    yaw_deg = cf[4] + p * (ct[4] - cf[4])

    style_raw = str(it.get("style", "relief_3d_golden"))
    style = _STYLE_ALIAS.get(style_raw, "relief_3d_golden")

    clouds_on = bool(it.get("clouds", it.get("show_clouds", True)))
    cloud_op = float(it.get("cloud_opacity", max(0.25, float(it.get("cloud_density", 0.88)))))
    city_lights = _bool_or_float(it.get("city_lights", True), 1.15, 1.15)
    dof_raw = it.get("dof_strength", it.get("dof", it.get("tilt_shift", 0.72)))
    dof_strength = _bool_or_float(dof_raw, 0.72, 0.72)
    haze_strength = float(it.get("haze_strength", it.get("haze", 0.42)))
    vignette_strength = float(it.get("vignette_strength", it.get("vignette", 0.26)))

    eval_t = (t - t0) if bool(it.get("local_time", False)) else t

    engine = get_relief_3d_engine()
    return engine.render_frame(
        W=W,
        H=H,
        cx_lon=cx_lon,
        cy_lat=cy_lat,
        span_deg=span_deg,
        pitch_deg=pitch_deg,
        yaw_deg=yaw_deg,
        fov_deg=float(it.get("fov_deg", it.get("fov", 36.0))),
        sun_az=float(it.get("sun_az", 285.0)),
        sun_alt=float(it.get("sun_alt", 20.0)),
        relief_exag=float(it.get("relief_exag", 11.0)),
        city_lights=city_lights,
        style=style,
        clouds=clouds_on,
        cloud_opacity=cloud_op,
        storm_clouds=it.get("storm_clouds"),
        glow_rivers=it.get("glow_rivers"),
        glow_routes=it.get("glow_routes"),
        cities=it.get("cities"),
        show_labels=bool(it.get("show_labels", True)),
        show_borders=bool(it.get("show_borders", True)),
        dof_strength=dof_strength,
        haze_strength=haze_strength,
        vignette_strength=vignette_strength,
        t=eval_t,
        allow_online=bool(it.get("allow_online", True)),
        atlas_size=int(it.get("atlas_size", 2048)),
    )


@register_element(
    "cinemaMap",
    z_index=10,
    replace=True,
    schema={
        "cam_from": "[lon, lat, span_deg, pitch_deg, yaw_deg] atau dict/kunci lat_from/lon_from/zoom_from/pitch_from",
        "cam_to": "[lon, lat, span_deg, pitch_deg, yaw_deg] atau dict/kunci lat_to/lon_to/zoom_to/pitch_to",
        "pitch_from / pitch_to": "sudut kemiringan kamera 3D (0..62 derajat, default 42)",
        "yaw_from / yaw_to": "rotasi azimuth kamera 3D derajat (default 0)",
        "style": "relief_3d_golden | arctic_investigative | johnny_harris_cinema | satellite_golden",
        "sun_az / sun_alt": "azimuth (285) & elevasi (20) cahaya matahari untuk bayangan gunung ray-marched",
        "relief_exag": "faktor ekstrusi relief 3D & POM (default 11.0)",
        "city_lights": "bool atau float intensitas cahaya kota NASA VIIRS (default 1.15)",
        "clouds / cloud_opacity": "awan volumetrik 3D parallax + bayangan jatuh ke medan",
        "storm_clouds": "dict atau list[{lon, lat, size_deg, slices, rain, lightning, lightning_times}]",
        "glow_rivers": "list[{names: ['Nile', ...], t, dur, width, color}] sungai bercahaya progresif",
        "glow_routes": "list[{follow_river, lat_min, lat_max, points, t, dur, origin_glow}] jalur emas putus-putus",
        "dof / haze / vignette": "kekuatan Tilt-Shift DoF (0.72), haze atmosfer (0.42), vignette (0.26)",
        "atlas_size / allow_online": "resolusi GPU atlas (default 2048) & izin fetch tile online (default True)",
    },
)
def _handle_cinema_map(R, ctx, it):
    try:
        from render import get_t, get_until, env, make_easing
    except Exception:
        get_t = lambda i, d: float(i.get("t", d))
        get_until = lambda i, d: float(i.get("until", d))
        def env(t, t0, u, fin=0.5, fout=0.4):
            if t < t0 or t > u:
                return 0.0
            a = 1.0
            if fin > 0 and t < t0 + fin:
                a = min(a, (t - t0) / fin)
            if fout > 0 and t > u - fout:
                a = min(a, (u - t) / fout)
            return max(0.0, min(1.0, a))
        def make_easing(name):
            if name in ("easeInOutSine", "easeInOutCubic", "easeInOut"):
                return lambda p: 0.5 - 0.5 * math.cos(math.pi * p)
            if name == "linear":
                return lambda p: p
            return lambda p: 1.0 - (2.0 ** (-10.0 * p)) if p < 1.0 else 1.0

    t0 = get_t(it, ctx.scene.get("start", 0.0) if isinstance(getattr(ctx, "scene", None), dict) else 0.0)
    default_until = ctx.scene.get("end", t0 + 8.0) if isinstance(getattr(ctx, "scene", None), dict) else (t0 + 8.0)
    until = get_until(it, default_until)
    alpha = env(ctx.t, t0, until, fin=float(it.get("fade_in", 0.5)), fout=float(it.get("fade_out", 0.4)))
    if alpha <= 0.0:
        return

    ep = make_easing(it.get("easing", "easeInOutSine"))
    map_img = render_cinema_map_v10(
        W=R.W,
        H=R.H,
        it=it,
        t=ctx.t,
        t0=t0,
        until=until,
        ctx_cam=getattr(ctx, "cam", None),
        easing_fn=ep,
    )

    if map_img.mode != ctx.canvas.mode:
        map_img = map_img.convert(ctx.canvas.mode)

    if alpha >= 0.999:
        ctx.canvas.paste(map_img, (0, 0))
    else:
        blended = Image.blend(ctx.canvas, map_img, float(alpha))
        ctx.canvas.paste(blended, (0, 0))
