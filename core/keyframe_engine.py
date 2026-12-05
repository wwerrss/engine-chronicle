from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import numpy as np
from PIL import Image


Number = Union[int, float]
VectorValue = Union[Number, List[Number], Tuple[Number, ...], str]


# ==============================================================================
# 1. CUBIC BEZIER, SPRING PHYSICS, ANTICIPATION & OVERSHOOT EASINGS
# ==============================================================================
def clamp01(x: float) -> float:
    return 0.0 if x <= 0.0 else (1.0 if x >= 1.0 else float(x))


def _cubic_bezier_1d(p1: float, p2: float, u: float) -> float:
    inv = 1.0 - u
    return 3.0 * inv * inv * u * p1 + 3.0 * inv * u * u * p2 + u * u * u


def eval_cubic_bezier(x1: float, y1: float, x2: float, y2: float, t: float) -> float:
    """Evaluasi kurva cubic-bezier CSS/AfterEffects dengan Newton-Raphson + bisection."""
    t = clamp01(t)
    if t <= 0.0:
        return 0.0
    if t >= 1.0:
        return 1.0

    # Cari parameter u sehingga Bx(u) == t
    u = t
    for _ in range(6):
        bx = _cubic_bezier_1d(x1, x2, u) - t
        if abs(bx) < 1e-6:
            break
        inv = 1.0 - u
        dbx = 3.0 * inv * inv * x1 + 6.0 * inv * u * (x2 - x1) + 3.0 * u * u * (1.0 - x2)
        if abs(dbx) < 1e-6:
            break
        u = clamp01(u - bx / dbx)

    # Bisection fallback untuk presisi tinggi
    lo, hi = 0.0, 1.0
    for _ in range(10):
        bx = _cubic_bezier_1d(x1, x2, u)
        if abs(bx - t) < 1e-6:
            break
        if bx < t:
            lo = u
        else:
            hi = u
        u = 0.5 * (lo + hi)

    return _cubic_bezier_1d(y1, y2, u)


def eval_spring(
    t: float,
    stiffness: float = 180.0,
    damping: float = 18.0,
    mass: float = 1.0,
    initial_velocity: float = 0.0,
) -> float:
    """
    Solusi analitis damped harmonic oscillator (0.0 -> 1.0).
    Deterministik di setiap timestamp t tanpa simulasi frame-by-frame.
    """
    t = max(0.0, float(t))
    if t == 0.0:
        return 0.0

    k = max(1e-3, float(stiffness))
    c = max(0.0, float(damping))
    m = max(1e-3, float(mass))
    v0 = float(initial_velocity)

    w0 = math.sqrt(k / m)
    zeta = c / (2.0 * math.sqrt(k * m))

    if zeta < 1.0 - 1e-5:
        # Underdamped (memantul halus / overshoot natural)
        wd = w0 * math.sqrt(1.0 - zeta * zeta)
        envelope = math.exp(-zeta * w0 * t)
        a = 1.0
        b = (zeta * w0 * a - v0) / wd
        disp = envelope * (a * math.cos(wd * t) + b * math.sin(wd * t))
    elif abs(zeta - 1.0) <= 1e-5:
        # Critically damped (cepat tanpa pantulan)
        envelope = math.exp(-w0 * t)
        disp = envelope * (1.0 + (w0 - v0) * t)
    else:
        # Overdamped
        s = math.sqrt(zeta * zeta - 1.0)
        r1 = -w0 * (zeta - s)
        r2 = -w0 * (zeta + s)
        c2 = (r1 - v0) / (r1 - r2)
        c1 = 1.0 - c2
        disp = c1 * math.exp(r1 * t) + c2 * math.exp(r2 * t)

    val = 1.0 - disp
    return 1.0 if (t > 2.5 and abs(1.0 - val) < 1e-4) else val


NAMED_EASINGS: Dict[str, Tuple[float, float, float, float]] = {
    "linear": (0.0, 0.0, 1.0, 1.0),
    "ease": (0.25, 0.1, 0.25, 1.0),
    "easein": (0.42, 0.0, 1.0, 1.0),
    "easeout": (0.0, 0.0, 0.58, 1.0),
    "easeinout": (0.42, 0.0, 0.58, 1.0),
    "easeinquad": (0.55, 0.085, 0.68, 0.53),
    "easeoutquad": (0.25, 0.46, 0.45, 0.94),
    "easeinoutquad": (0.455, 0.03, 0.515, 0.955),
    "easeincubic": (0.55, 0.055, 0.675, 0.19),
    "easeoutcubic": (0.215, 0.61, 0.355, 1.0),
    "easeinoutcubic": (0.645, 0.045, 0.355, 1.0),
    "easeoutexpo": (0.16, 1.0, 0.3, 1.0),
    "easeoutback": (0.175, 0.885, 0.32, 1.275),
    "easeinback": (0.6, -0.28, 0.735, 0.045),
    "snap": (0.12, 0.95, 0.2, 1.0),
    "overshoot": (0.22, 1.35, 0.36, 1.0),
    "anticipate": (0.45, -0.35, 0.25, 1.0),
}


def apply_easing(
    u: float,
    easing: Union[str, Sequence[float], Dict[str, Any], None] = "easeOutCubic",
    seg_duration: float = 1.0,
) -> float:
    """Evaluasi progress u (0..1) berdasarkan nama easing, bezier [x1,y1,x2,y2], atau spring dict."""
    u = clamp01(u)
    if u <= 0.0:
        return 0.0
    if u >= 1.0 and not isinstance(easing, dict):
        return 1.0

    if easing is None:
        return eval_cubic_bezier(*NAMED_EASINGS["easeoutcubic"], u)

    if isinstance(easing, (list, tuple)) and len(easing) == 4:
        return eval_cubic_bezier(float(easing[0]), float(easing[1]), float(easing[2]), float(easing[3]), u)

    if isinstance(easing, dict):
        kind = str(easing.get("type", "spring")).lower()
        if kind == "spring":
            elapsed = u * max(0.05, float(seg_duration))
            return eval_spring(
                elapsed,
                stiffness=float(easing.get("stiffness", 180.0)),
                damping=float(easing.get("damping", 18.0)),
                mass=float(easing.get("mass", 1.0)),
                initial_velocity=float(easing.get("velocity", 0.0)),
            )
        if "bezier" in easing and len(easing["bezier"]) == 4:
            bx = easing["bezier"]
            return eval_cubic_bezier(float(bx[0]), float(bx[1]), float(bx[2]), float(bx[3]), u)

    name = str(easing).strip().lower()
    if name == "spring":
        elapsed = u * max(0.05, float(seg_duration))
        return eval_spring(elapsed, stiffness=190.0, damping=17.0, mass=1.0)
    if name == "spring_bouncy":
        elapsed = u * max(0.05, float(seg_duration))
        return eval_spring(elapsed, stiffness=210.0, damping=11.0, mass=1.0)
    if name == "spring_gentle":
        elapsed = u * max(0.05, float(seg_duration))
        return eval_spring(elapsed, stiffness=120.0, damping=18.0, mass=1.0)
    if name == "hold" or name == "step":
        return 0.0 if u < 1.0 else 1.0

    pts = NAMED_EASINGS.get(name, NAMED_EASINGS["easeoutcubic"])
    return eval_cubic_bezier(*pts, u)


# ==============================================================================
# 2. INTERPOLASI NILAI (SKALAR, VEKTOR 2D/3D, & WARNA HEX/RGBA)
# ==============================================================================
def parse_color(val: Any) -> Tuple[float, float, float, float]:
    """Konversi '#RRGGBB', '#RRGGBBAA', atau tuple RGB/RGBA ke (r, g, b, a) float 0..255."""
    if isinstance(val, str):
        s = val.strip().lstrip("#")
        if len(s) == 3:
            s = "".join(c * 2 for c in s) + "ff"
        elif len(s) == 6:
            s = s + "ff"
        elif len(s) != 8:
            return (255.0, 255.0, 255.0, 255.0)
        return (
            float(int(s[0:2], 16)),
            float(int(s[2:4], 16)),
            float(int(s[4:6], 16)),
            float(int(s[6:8], 16)),
        )
    if isinstance(val, (list, tuple)):
        if len(val) == 3:
            return (float(val[0]), float(val[1]), float(val[2]), 255.0)
        if len(val) >= 4:
            return (float(val[0]), float(val[1]), float(val[2]), float(val[3]))
    return (255.0, 255.0, 255.0, 255.0)


def format_hex_color(rgba: Sequence[float], include_alpha: bool = False) -> str:
    r = max(0, min(255, int(round(rgba[0]))))
    g = max(0, min(255, int(round(rgba[1]))))
    b = max(0, min(255, int(round(rgba[2]))))
    if include_alpha and len(rgba) >= 4:
        a = max(0, min(255, int(round(rgba[3]))))
        return f"#{r:02x}{g:02x}{b:02x}{a:02x}"
    return f"#{r:02x}{g:02x}{b:02x}"


def interpolate_value(v0: Any, v1: Any, factor: float, is_color: bool = False) -> Any:
    """Interpolasi linear terfaktor antara dua nilai skalar, vektor, atau warna."""
    if is_color or (isinstance(v0, str) and v0.startswith("#")) or (isinstance(v1, str) and v1.startswith("#")):
        c0 = parse_color(v0)
        c1 = parse_color(v1)
        out = tuple(c0[i] + (c1[i] - c0[i]) * factor for i in range(4))
        if isinstance(v0, str) and v0.startswith("#"):
            return format_hex_color(out, include_alpha=(len(v0.lstrip("#")) == 8))
        return out

    if isinstance(v0, (list, tuple)) and isinstance(v1, (list, tuple)):
        n = min(len(v0), len(v1))
        res = [float(v0[i]) + (float(v1[i]) - float(v0[i])) * factor for i in range(n)]
        return tuple(res) if isinstance(v0, tuple) else res

    return float(v0) + (float(v1) - float(v0)) * factor


# ==============================================================================
# 3. EVALUATOR KEYFRAME UNIVERSAL
# ==============================================================================
SUPPORTED_PROPERTIES = {
    "position",
    "scale",
    "rotation",
    "opacity",
    "color",
    "blur",
    "mask",
    "stroke",
    "camera",
    "depth",
}


def evaluate_track(
    keyframes: List[Dict[str, Any]],
    t: float,
    base_t: float = 0.0,
    default_value: Any = None,
    is_color: bool = False,
) -> Any:
    """
    Evaluasi satu jalur keyframe:
      [{"t": 0.0, "value": [0.5, 0.7], "easing": "easeOutCubic"}, {"t": 1.5, "value": [0.5, 0.5]}]
    """
    if not keyframes:
        return default_value

    rel_t = float(t) - float(base_t)
    sorted_kfs = sorted(keyframes, key=lambda k: float(k.get("t", 0.0)))

    if len(sorted_kfs) == 1:
        return sorted_kfs[0].get("value", default_value)

    t_first = float(sorted_kfs[0].get("t", 0.0))
    if rel_t <= t_first:
        return sorted_kfs[0].get("value", default_value)

    t_last = float(sorted_kfs[-1].get("t", 0.0))
    if rel_t >= t_last:
        return sorted_kfs[-1].get("value", default_value)

    for i in range(len(sorted_kfs) - 1):
        kf0 = sorted_kfs[i]
        kf1 = sorted_kfs[i + 1]
        t0 = float(kf0.get("t", 0.0))
        t1 = float(kf1.get("t", 0.0))

        if t0 <= rel_t <= t1:
            span = t1 - t0
            if span <= 1e-8:
                return kf1.get("value", default_value)
            raw_u = (rel_t - t0) / span
            # Easing bisa didefinisikan di keyframe tujuan (kf1) atau asal (kf0)
            easing = kf1.get("easing", kf0.get("easing", "easeOutCubic"))
            eased_u = apply_easing(raw_u, easing=easing, seg_duration=span)
            return interpolate_value(kf0.get("value"), kf1.get("value"), eased_u, is_color=is_color)

    return sorted_kfs[-1].get("value", default_value)


def evaluate_animation(
    animation_spec: Dict[str, Any],
    t: float,
    base_t: float = 0.0,
    defaults: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Evaluasi seluruh properti animasi pada timestamp `t`."""
    result: Dict[str, Any] = dict(defaults) if defaults else {}
    if not isinstance(animation_spec, dict):
        return result

    # Jika keyframe memakai waktu absolut scene alih-alih relatif terhadap kemunculan elemen
    effective_base = 0.0 if bool(animation_spec.get("absolute", False)) else float(base_t)

    for prop, track in animation_spec.items():
        if prop in ("absolute", "stagger", "path", "motion_blur", "parent"):
            continue
        if isinstance(track, list) and len(track) > 0:
            result[prop] = evaluate_track(
                track,
                t=t,
                base_t=effective_base,
                default_value=result.get(prop),
                is_color=(prop == "color"),
            )
        elif not isinstance(track, list):
            result[prop] = track

    # Evaluasi path animation jika didefinisikan di dalam animation_spec
    path_cfg = animation_spec.get("path")
    if isinstance(path_cfg, dict) and path_cfg.get("points"):
        p_start = float(path_cfg.get("t", 0.0)) + effective_base
        p_dur = max(1e-4, float(path_cfg.get("dur", 1.5)))
        raw_u = clamp01((float(t) - p_start) / p_dur)
        eased_u = apply_easing(raw_u, easing=path_cfg.get("easing", "easeInOutCubic"), seg_duration=p_dur)
        pos, angle = evaluate_path(
            path_cfg["points"],
            progress=eased_u,
            closed=bool(path_cfg.get("closed", False)),
            auto_orient=bool(path_cfg.get("auto_orient", False)),
        )
        result["position"] = list(pos)
        if angle is not None:
            result["rotation"] = float(result.get("rotation", 0.0)) + angle

    return result


# ==============================================================================
# 4. STAGGER ANIMATION & PATH ANIMATION (CATMULL-ROM SPLINE)
# ==============================================================================
def compute_stagger_offsets(
    count: int,
    step: float = 0.08,
    pattern: str = "forward",
) -> List[float]:
    """Hitung delay stagger untuk kelompok elemen (kata, bar grafik, node peta)."""
    if count <= 0:
        return []
    if count == 1:
        return [0.0]

    pat = pattern.strip().lower()
    if pat == "reverse":
        return [(count - 1 - i) * step for i in range(count)]
    if pat == "center":
        mid = 0.5 * (count - 1)
        return [abs(i - mid) * step for i in range(count)]
    return [i * step for i in range(count)]


def _catmull_rom_point(p0: Sequence[float], p1: Sequence[float], p2: Sequence[float], p3: Sequence[float], u: float) -> Tuple[float, float]:
    u2 = u * u
    u3 = u2 * u
    x = 0.5 * (
        (2.0 * p1[0])
        + (-p0[0] + p2[0]) * u
        + (2.0 * p0[0] - 5.0 * p1[0] + 4.0 * p2[0] - p3[0]) * u2
        + (-p0[0] + 3.0 * p1[0] - 3.0 * p2[0] + p3[0]) * u3
    )
    y = 0.5 * (
        (2.0 * p1[1])
        + (-p0[1] + p2[1]) * u
        + (2.0 * p0[1] - 5.0 * p1[1] + 4.0 * p2[1] - p3[1]) * u2
        + (-p0[1] + 3.0 * p1[1] - 3.0 * p2[1] + p3[1]) * u3
    )
    return (x, y)


def evaluate_path(
    points: Sequence[Sequence[float]],
    progress: float,
    closed: bool = False,
    auto_orient: bool = False,
) -> Tuple[Tuple[float, float], Optional[float]]:
    """
    Evaluasi posisi (x, y) dan sudut arah opsional di sepanjang jalur Catmull-Rom spline.
    Cocok untuk pergerakan kapal, pesawat, rute perdagangan, dan fokus kamera.
    """
    pts = [(float(p[0]), float(p[1])) for p in points]
    n = len(pts)
    if n == 0:
        return (0.0, 0.0), None
    if n == 1:
        return pts[0], 0.0 if auto_orient else None

    u_total = clamp01(progress)
    if n == 2:
        x = pts[0][0] + (pts[1][0] - pts[0][0]) * u_total
        y = pts[0][1] + (pts[1][1] - pts[0][1]) * u_total
        ang = math.degrees(math.atan2(pts[1][1] - pts[0][1], pts[1][0] - pts[0][0])) if auto_orient else None
        return (x, y), ang

    num_segs = n if closed else (n - 1)

    def _get_pt(idx: int) -> Tuple[float, float]:
        if closed:
            return pts[idx % n]
        return pts[max(0, min(n - 1, idx))]

    def _sample_spline(u_val: float) -> Tuple[float, float]:
        u_c = clamp01(u_val)
        scaled = u_c * num_segs
        seg_idx = min(num_segs - 1, int(math.floor(scaled)))
        local_u = scaled - seg_idx
        return _catmull_rom_point(
            _get_pt(seg_idx - 1),
            _get_pt(seg_idx),
            _get_pt(seg_idx + 1),
            _get_pt(seg_idx + 2),
            local_u,
        )

    pos = _sample_spline(u_total)
    ang = None
    if auto_orient:
        eps = 1e-3
        pa = _sample_spline(min(1.0, u_total + eps))
        pb = _sample_spline(max(0.0, u_total - eps))
        ang = math.degrees(math.atan2(pa[1] - pb[1], pa[0] - pb[0]))

    return pos, ang


# ==============================================================================
# 5. PARENT-CHILD HIERARCHICAL TRANSFORMS
# ==============================================================================
@dataclass
class TransformNode:
    node_id: str
    parent_id: Optional[str] = None
    position: Tuple[float, float] = (0.0, 0.0)
    scale: Tuple[float, float] = (1.0, 1.0)
    rotation: float = 0.0  # derajat
    opacity: float = 1.0
    extra: Dict[str, Any] = field(default_factory=dict)


def _normalize_scale(s: Any) -> Tuple[float, float]:
    if isinstance(s, (list, tuple)) and len(s) >= 2:
        return (float(s[0]), float(s[1]))
    val = float(s) if s is not None else 1.0
    return (val, val)


def resolve_hierarchy(nodes: Dict[str, TransformNode]) -> Dict[str, TransformNode]:
    """
    Hitung transformasi dunia (world transform) untuk seluruh hierarki parent -> child.
    Child mewarisi posisi, rotasi, skala, dan opasitas dari parent-nya.
    """
    resolved: Dict[str, TransformNode] = {}
    visiting: set[str] = set()

    def _compute(nid: str) -> TransformNode:
        if nid in resolved:
            return resolved[nid]
        node = nodes[nid]
        if not node.parent_id or node.parent_id not in nodes or nid in visiting:
            out = TransformNode(
                node_id=node.node_id,
                parent_id=node.parent_id,
                position=(float(node.position[0]), float(node.position[1])),
                scale=_normalize_scale(node.scale),
                rotation=float(node.rotation),
                opacity=clamp01(node.opacity),
                extra=dict(node.extra),
            )
            resolved[nid] = out
            return out

        visiting.add(nid)
        parent = _compute(node.parent_id)
        visiting.remove(nid)

        p_sx, p_sy = _normalize_scale(parent.scale)
        c_sx, c_sy = _normalize_scale(node.scale)
        rad = math.radians(parent.rotation)
        cos_a, sin_a = math.cos(rad), math.sin(rad)

        lx = float(node.position[0]) * p_sx
        ly = float(node.position[1]) * p_sy
        wx = parent.position[0] + (lx * cos_a - ly * sin_a)
        wy = parent.position[1] + (lx * sin_a + ly * cos_a)

        out = TransformNode(
            node_id=node.node_id,
            parent_id=node.parent_id,
            position=(wx, wy),
            scale=(p_sx * c_sx, p_sy * c_sy),
            rotation=parent.rotation + float(node.rotation),
            opacity=clamp01(parent.opacity * float(node.opacity)),
            extra=dict(node.extra),
        )
        resolved[nid] = out
        return out

    for k in nodes:
        _compute(k)
    return resolved


# ==============================================================================
# 6. SMOOTH CAMERA INTERPOLATION (3D GLOBE / 2D MAP RIG)
# ==============================================================================
def interpolate_camera(
    cam_spec: Dict[str, Any],
    t: float,
    scene_start: float = 0.0,
    scene_end: float = 10.0,
) -> Dict[str, float]:
    """
    Mendukung format V2 ('from': [lon, lat, zoom], 'to': [lon, lat, zoom])
    sekaligus keyframe multi-titik V3 ('keyframes': [{'t': 0, 'lon': ..., 'lat': ..., 'zoom': ..., 'tilt': ..., 'orbit': ...}]).
    """
    default_cam = {"lon": 0.0, "lat": 0.0, "zoom": 100.0, "tilt": 0.0, "orbit": 0.0}
    if not isinstance(cam_spec, dict):
        return default_cam

    # Format V3: multi-keyframe camera
    kfs = cam_spec.get("keyframes")
    if isinstance(kfs, list) and len(kfs) > 0:
        for prop in ("lon", "lat", "zoom", "tilt", "orbit"):
            track = [
                {"t": float(k.get("t", 0.0)), "value": float(k[prop]), "easing": k.get("easing", "easeInOutCubic")}
                for k in kfs
                if prop in k
            ]
            if track:
                default_cam[prop] = float(evaluate_track(track, t=t, base_t=scene_start, default_value=default_cam[prop]))
        return default_cam

    # Format V2: from -> to
    f_arr = cam_spec.get("from") or cam_spec.get("to") or [0.0, 0.0, 100.0]
    t_arr = cam_spec.get("to") or f_arr
    span = max(1e-4, float(scene_end) - float(scene_start))
    raw_u = clamp01((float(t) - float(scene_start)) / span)
    eased_u = apply_easing(raw_u, easing=cam_spec.get("easing", "easeInOutCubic"), seg_duration=span)

    lon = float(f_arr[0]) + (float(t_arr[0]) - float(f_arr[0])) * eased_u
    lat = float(f_arr[1]) + (float(t_arr[1]) - float(f_arr[1])) * eased_u
    zoom = float(f_arr[2]) + (float(t_arr[2]) - float(f_arr[2])) * eased_u if len(f_arr) > 2 and len(t_arr) > 2 else 100.0
    tilt0 = float(cam_spec.get("tilt_from", cam_spec.get("tilt", 0.0)))
    tilt1 = float(cam_spec.get("tilt_to", tilt0))
    orbit0 = float(cam_spec.get("orbit_from", cam_spec.get("orbit", 0.0)))
    orbit1 = float(cam_spec.get("orbit_to", orbit0))

    return {
        "lon": lon,
        "lat": lat,
        "zoom": zoom,
        "tilt": tilt0 + (tilt1 - tilt0) * eased_u,
        "orbit": orbit0 + (orbit1 - orbit0) * eased_u,
    }


# ==============================================================================
# 7. VELOCITY-BASED MOTION BLUR
# ==============================================================================
def compute_velocity_px(
    animation_spec: Dict[str, Any],
    t: float,
    base_t: float,
    canvas_w: int,
    canvas_h: int,
    fps: float = 30.0,
) -> Tuple[float, float]:
    """Hitung vektor kecepatan (vx, vy) dalam satuan piksel/frame pada timestamp `t`."""
    dt = 0.5 / max(1.0, float(fps))
    p_prev = evaluate_animation(animation_spec, t - dt, base_t=base_t).get("position")
    p_next = evaluate_animation(animation_spec, t + dt, base_t=base_t).get("position")
    if not p_prev or not p_next or len(p_prev) < 2 or len(p_next) < 2:
        return (0.0, 0.0)

    # Konversi koordinat ternormalisasi (0..1) ke piksel
    dx_norm = float(p_next[0]) - float(p_prev[0])
    dy_norm = float(p_next[1]) - float(p_prev[1])
    vx = dx_norm * float(canvas_w)
    vy = dy_norm * float(canvas_h)
    return (vx, vy)


def apply_motion_blur(
    img: Image.Image,
    vx: float,
    vy: float,
    shutter_angle: float = 180.0,
    samples: int = 7,
) -> Image.Image:
    """
    Terapkan directional motion blur berbasis kecepatan vektor (vx, vy) piksel/frame.
    Otomatis dilewati jika kecepatan < 1.5 px/frame agar zero-overhead pada elemen diam.
    """
    scale = clamp01(float(shutter_angle) / 360.0)
    dx = float(vx) * scale
    dy = float(vy) * scale
    speed = math.hypot(dx, dy)

    if speed < 1.5 or samples <= 1:
        return img

    n_samples = max(3, min(15, int(samples)))
    arr = np.asarray(img, dtype=np.float32)
    h, w = arr.shape[:2]
    acc = np.zeros_like(arr, dtype=np.float32)

    for i in range(n_samples):
        frac = (i / (n_samples - 1)) - 0.5  # -0.5 .. +0.5 shutter window
        sx = int(round(dx * frac))
        sy = int(round(dy * frac))

        shifted = np.zeros_like(arr)
        src_x0 = max(0, -sx)
        src_x1 = min(w, w - sx)
        dst_x0 = max(0, sx)
        dst_x1 = dst_x0 + (src_x1 - src_x0)

        src_y0 = max(0, -sy)
        src_y1 = min(h, h - sy)
        dst_y0 = max(0, sy)
        dst_y1 = dst_y0 + (src_y1 - src_y0)

        if src_x1 > src_x0 and src_y1 > src_y0:
            shifted[dst_y0:dst_y1, dst_x0:dst_x1] = arr[src_y0:src_y1, src_x0:src_x1]
        acc += shifted

    out = np.clip(acc / float(n_samples), 0.0, 255.0).astype(np.uint8)
    return Image.fromarray(out)


# ==============================================================================
# 8. ADAPTOR KOMPATIBILITAS V2 <-> V3 UNTUK ELEMEN SCENE.JSON
# ==============================================================================
def resolve_element_transform(
    item: Dict[str, Any],
    t: float,
    scene_start: float = 0.0,
    canvas_w: int = 1920,
    canvas_h: int = 1080,
    fps: float = 30.0,
) -> Dict[str, Any]:
    """
    Satu titik masuk terpadu untuk elemen di render.py & plugins/:
    Membaca 'animation' keyframe V3 jika tersedia, dan jatuh kembali ke properti statis V2.
    """
    t0 = float(item.get("t", scene_start))
    raw_pos = item.get("pos", [0.5, 0.5])
    if isinstance(raw_pos, str):
        pos_map = {"left": [0.26, 0.5], "right": [0.74, 0.5], "center": [0.5, 0.5]}
        base_pos = pos_map.get(raw_pos.lower(), [0.5, 0.5])
    else:
        base_pos = [float(raw_pos[0]), float(raw_pos[1])]

    defaults: Dict[str, Any] = {
        "position": base_pos,
        "scale": float(item.get("scale", 1.0)),
        "rotation": float(item.get("rotation", item.get("tilt", 0.0))),
        "opacity": float(item.get("opacity", 1.0)),
        "color": item.get("color", "#ffd60a"),
        "blur": float(item.get("blur", 0.0)),
        "mask": float(item.get("mask", 1.0)),
        "stroke": float(item.get("stroke", 1.0)),
        "depth": float(item.get("z_depth", item.get("depth", 0.0))),
        "vx": 0.0,
        "vy": 0.0,
    }

    anim = item.get("animation")
    if isinstance(anim, dict) and anim:
        state = evaluate_animation(anim, t=t, base_t=t0, defaults=defaults)
        if anim.get("motion_blur", True):
            vx, vy = compute_velocity_px(anim, t=t, base_t=t0, canvas_w=canvas_w, canvas_h=canvas_h, fps=fps)
            state["vx"] = vx
            state["vy"] = vy
        return state

    return defaults
