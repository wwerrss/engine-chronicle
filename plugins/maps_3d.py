from __future__ import annotations
import logging

import os
from typing import Any, Dict, List, Tuple

from PIL import Image

from render import env, get_t, get_until, make_easing, paste_masked, register_element
from maps.projection_engine import GlobeCamera
from maps.globe_engine import GlobeLighting, GlobeRenderer
from maps.geodata_manager import (
    DEFAULT_LOCATIONS,
    StrategicLocation,
    load_geojson_rings,
    render_borders,
    render_cities,
    render_ocean_currents,
)
from maps.route_engine import GeoRoute, render_routes
from maps.cinema_globe import render_3d_tilted_routes, render_3d_weather_clouds
logger = logging.getLogger(__name__)


try:
    from core.project_manager import BoundedLRUCache as _BoundedLRUCache
    _GLOBE_RENDERERS: Any = _BoundedLRUCache(maxsize=16)  # maks 16 tema globe
except Exception as _exc:
    logger.warning("[module_init] gagal memuat modul opsional (core.project_manager): %s", _exc)
    _GLOBE_RENDERERS: Dict[str, GlobeRenderer] = {}


def _get_renderer(theme: str) -> GlobeRenderer:
    key = str(theme or "geopolitical_dark").strip().lower()
    if key not in _GLOBE_RENDERERS:
        _GLOBE_RENDERERS[key] = GlobeRenderer(theme=key)
    return _GLOBE_RENDERERS[key]


def _parse_cam(spec: Dict[str, Any], flat_proj: str) -> GlobeCamera:
    if "view" in spec:
        return GlobeCamera.from_view_level(
            level=str(spec.get("view", "global")),
            lon=float(spec.get("lon", 108.0)),
            lat=float(spec.get("lat", -2.0)),
            orbit_deg=float(spec.get("orbit", 0.0)),
            morph_t=float(spec.get("morph", 0.0)),
            flat_projection=flat_proj,
        )
    return GlobeCamera(
        center_lon=float(spec.get("lon", 108.0)),
        center_lat=float(spec.get("lat", -2.0)),
        zoom=float(spec.get("zoom", 1.15)),
        orbit_deg=float(spec.get("orbit", 0.0)),
        tilt_deg=float(spec.get("tilt", 14.0)),
        morph_t=float(spec.get("morph", 0.0)),
        flat_projection=flat_proj,
    )


def _rgba_tuple(val: Any, default: Tuple[int, int, int, int]) -> Tuple[int, int, int, int]:
    if isinstance(val, (list, tuple)) and len(val) >= 3:
        a = int(val[3]) if len(val) >= 4 else default[3]
        return (int(val[0]), int(val[1]), int(val[2]), a)
    if isinstance(val, str) and val.startswith("#"):
        s = val.lstrip("#")
        if len(s) in (6, 8):
            r, g, b = int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
            a = int(s[6:8], 16) if len(s) == 8 else default[3]
            return (r, g, b, a)
    return default


@register_element(
    "map3d",
    z_index=15,
    sfx=None,
    doc="3D Geopolitical Globe & Terrain Engine dengan orbit, tilt, morph 3D->2D, batas GeoJSON, arus laut, kota, & rute perdagangan.",
    schema={
        "theme": "geopolitical_dark | satellite_natural",
        "projection": "equal_earth | robinson | mercator (target peta datar saat morph=1)",
        "cam_from": "{lon, lat, zoom, tilt, orbit, morph} atau {view:'global', lon, lat}",
        "cam_to": "{lon, lat, zoom, tilt, orbit, morph} atau {view:'country', lon, lat}",
        "sun_lon": "bujur arah matahari (default 70)",
        "sun_lat": "lintang arah matahari (default 18)",
        "relief": "kekuatan 3D terrain relief (default 2.4)",
        "borders": "daftar nama preset ('indonesia_core','malacca_corridor') atau path .geojson",
        "ocean_currents": "true/false tampilkan aliran arus laut animasi",
        "cities": "true/false atau list lokasi kustom [{name, lon, lat, kind, importance}]",
        "routes": "list jalur [{name, waypoints:[[lon,lat],...], mode:'ship|plane|trade', t_start, t_end}]",
    },
    example={
        "t": 0.0,
        "until": 8.0,
        "theme": "geopolitical_dark",
        "projection": "equal_earth",
        "cam_from": {"view": "global", "lon": 95.0, "lat": 5.0, "morph": 0.0},
        "cam_to": {"view": "regional", "lon": 104.0, "lat": 1.2, "morph": 0.0},
        "borders": ["indonesia_core", "malacca_corridor"],
        "ocean_currents": True,
        "cities": True,
        "routes": [
            {
                "name": "Jalur Rempah & Kontainer",
                "waypoints": [[95.3, 5.8], [100.5, 2.6], [103.8, 1.3], [106.8, -6.2]],
                "mode": "ship",
                "t_start": 1.0,
                "t_end": 6.5,
            }
        ],
    },
)
def draw_map3d(R, ctx, it):
    canvas, t = ctx.canvas, ctx.t
    t0, until = get_t(it), get_until(it, ctx.send)
    alpha = env(t, t0, until, 0.35, 0.35)
    if alpha <= 0.0:
        return

    w, h = R.W, R.H
    flat_proj = str(it.get("projection", "equal_earth"))
    cam_from = _parse_cam(it.get("cam_from") or it, flat_proj)
    cam_to = _parse_cam(it.get("cam_to") or it.get("cam_from") or it, flat_proj)

    span = max(1e-4, until - t0)
    raw_u = max(0.0, min(1.0, (t - t0) / span))
    ease_fn = make_easing(it.get("easing", "easeInOutCubic"))
    cam = cam_from.interpolate_to(cam_to, ease_fn(raw_u))

    lighting = GlobeLighting(
        sun_lon=float(it.get("sun_lon", 70.0)),
        sun_lat=float(it.get("sun_lat", 18.0)),
        ambient=float(it.get("ambient", 0.30)),
        diffuse=float(it.get("diffuse", 0.95)),
        specular=float(it.get("specular", 0.25)),
        relief_strength=float(it.get("relief", 2.4)),
        show_graticule=bool(it.get("graticule", True)),
    )

    renderer = _get_renderer(str(it.get("theme", "geopolitical_dark")))
    frame_rgb = renderer.render_frame(w, h, cam=cam, lighting=lighting)

    # 1. Ocean Engine (Arus Laut)
    if it.get("ocean_currents", False):
        frame_rgb = render_ocean_currents(frame_rgb, cam=cam, t=t)

    # 2. Border Engine (Batas Negara / Wilayah)
    borders_cfg = it.get("borders")
    if borders_cfg:
        base_dir = getattr(R, "base_dir", ".")
        b_list = [borders_cfg] if isinstance(borders_cfg, str) else list(borders_cfg)
        all_rings = []
        for src in b_list:
            if isinstance(src, str):
                all_rings.extend(load_geojson_rings(src, base_dir=base_dir, stride=int(it.get("border_stride", 1))))
        if all_rings:
            frame_rgb = render_borders(
                frame_rgb,
                all_rings,
                cam=cam,
                stroke_color=_rgba_tuple(it.get("border_color"), (255, 214, 10, 235)),
                fill_color=_rgba_tuple(it.get("border_fill"), (255, 214, 10, 36)),
                stroke_width=max(1, int(round(2 * R.k))),
            )

    # 3. Route & Glowing River Engine (Selaras 1:1 dengan 3D Camera Tilt)
    routes_raw = it.get("routes")
    if isinstance(routes_raw, list) and routes_raw:
        if any(bool(r.get("glow", False)) or str(r.get("mode", "")) == "river" for r in routes_raw if isinstance(r, dict)):
            frame_rgb = render_3d_tilted_routes(frame_rgb, routes_raw, cam=cam, t=t, tilt_deg=cam.tilt_deg)
        else:
            geo_routes: List[GeoRoute] = []
            for r_item in routes_raw:
                if isinstance(r_item, dict) and r_item.get("waypoints"):
                    geo_routes.append(
                        GeoRoute(
                            name=str(r_item.get("name", "Route")),
                            waypoints=[(float(p[0]), float(p[1])) for p in r_item["waypoints"]],
                            mode=str(r_item.get("mode", "ship")),
                            color=_rgba_tuple(r_item.get("color"), (255, 214, 10, 245)),
                            t_start=float(r_item.get("t_start", t0)),
                            t_end=float(r_item.get("t_end", until)),
                            easing=str(r_item.get("easing", "easeInOutCubic")),
                            width=max(2, int(round(float(r_item.get("width", 4)) * R.k))),
                        )
                    )
            if geo_routes:
                frame_rgb = render_routes(frame_rgb, geo_routes, cam=cam, t=t)

    # 3B. 3D Volumetric Cumulus Towers, Cast Shadows, & Vertical Rain
    clouds_cfg = it.get("clouds", it.get("global_clouds"))
    if clouds_cfg:
        frame_rgb = render_3d_weather_clouds(
            frame_rgb,
            clouds_cfg=clouds_cfg,
            cam=cam,
            t=t,
            lighting=lighting,
            tilt_deg=cam.tilt_deg,
        )

    # 4. City Engine (Kota, Pelabuhan, Pusat Industri, Chokepoint)
    cities_cfg = it.get("cities")
    if cities_cfg:
        if isinstance(cities_cfg, list):
            locs = [
                StrategicLocation(
                    name=str(c.get("name", "")),
                    lon=float(c.get("lon", 0.0)),
                    lat=float(c.get("lat", 0.0)),
                    kind=str(c.get("kind", "city")),
                    importance=int(c.get("importance", 4)),
                )
                for c in cities_cfg
                if isinstance(c, dict)
            ]
        else:
            locs = DEFAULT_LOCATIONS
        frame_rgb = render_cities(frame_rgb, cam=cam, locations=locs, t=t, font_size=max(14, int(round(18 * R.k))))

    mask = Image.new("L", (w, h), int(round(255 * alpha)))
    paste_masked(canvas, frame_rgb, 0, 0, mask)
