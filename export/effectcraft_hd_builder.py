# -*- coding: utf-8 -*-
"""
export/effectcraft_hd_builder.py — Agent 7 (Lumi v3.4.0): Native .ecproj + 1-Click Launcher Builder
====================================================================================================
Menghasilkan paket proyek EffectCraft HD Native standalone:
  1. Project_HD_NATIVE.ecproj  -> file proyek EffectCraft v0.26.0 asli (schema 2):
                                  - Foto/video HD asli dari media/ (0% animatic 360p, 0% blur berat)
                                  - Animasi Bezier easyEase Ken Burns + crossfade halus 0.30 dtk
                                  - Audio uncompressed 48kHz VO.wav aktif + MASTER.wav backup muted
                                  - Header Editorial Dara (Georgia Bold + Inter Bold, 0 kata sambung)
                                  - Word-Level Gold-Highlighted Subtitles (runs aktif emas #FFD54F!)
  2. BUKA_DI_EFFECTCRAFT.bat   -> launcher 1-klik Windows: otomatis mengarahkan path media ke folder
                                  ekstrak lokal & langsung membuka Project_HD_NATIVE.ecproj di EffectCraft!
  3. effectcraft_hd_spec.json  -> spesifikasi terstruktur adegan & subtitle.
  4. effectcraft_hd_native.jsx -> skrip ExtendScript cadangan.
  5. EDIT_GUIDE_HD_NATIVE.txt  -> panduan ringkas 2 langkah.
"""
from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List, Optional, Tuple

TICKS_PER_SEC = 254_016_000_000


def _ticks(sec: float, fps: int = 30) -> int:
    frames = max(0, int(round(float(sec or 0.0) * fps)))
    return int(round(frames * (TICKS_PER_SEC / float(fps))))


def _hex_rgb(hex_str: str) -> List[float]:
    h = str(hex_str or "#D4AF37").lstrip("#")
    if len(h) != 6:
        return [0.83137256, 0.6862745, 0.21568628]
    return [round(int(h[i:i + 2], 16) / 255.0, 6) for i in (0, 2, 4)]


def _hex_rgba(hex_str: str, alpha: float = 1.0) -> List[float]:
    return _hex_rgb(hex_str) + [float(alpha)]


def _probe_image_size(path: str) -> Optional[List[int]]:
    if not path or not os.path.isfile(path):
        return None
    try:
        from PIL import Image
        with Image.open(path) as im:
            return [int(im.width), int(im.height)]
    except Exception:
        return None


def build_word_timings_from_beats(beats: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    words_out: List[Dict[str, Any]] = []
    for b in beats or []:
        t0 = float(b.get("start") or 0.0)
        t1 = float(b.get("end") or (t0 + 2.5))
        dur = max(0.2, t1 - t0)
        tokens = [w.strip() for w in str(b.get("text") or "").split() if w.strip()]
        if not tokens:
            continue
        weights = [max(2, len(re.sub(r"[^a-zA-Z0-9]", "", tok))) for tok in tokens]
        total_w = float(max(1, sum(weights)))
        cur = t0
        for idx, (tok, wt) in enumerate(zip(tokens, weights)):
            seg = dur * (wt / total_w)
            nxt = t1 if idx == len(tokens) - 1 else round(cur + seg, 3)
            words_out.append({
                "text": tok,
                "start": round(cur, 3),
                "end": round(max(cur + 0.08, nxt), 3),
            })
            cur = nxt
    return words_out


def group_word_subtitles(
    word_timings: List[Dict[str, Any]],
    max_words: int = 4,
    max_chars: int = 24,
    max_dur: float = 2.4,
) -> List[Dict[str, Any]]:
    groups: List[Dict[str, Any]] = []
    cur: List[Dict[str, Any]] = []
    cur_chars = 0

    def _flush() -> None:
        nonlocal cur, cur_chars
        if not cur:
            return
        groups.append({
            "start": round(float(cur[0]["start"]), 3),
            "end": round(float(cur[-1]["end"]), 3),
            "text": " ".join(w["text"] for w in cur),
            "words": [
                {"text": w["text"], "start": round(float(w["start"]), 3), "end": round(float(w["end"]), 3)}
                for w in cur
            ],
        })
        cur = []
        cur_chars = 0

    for w in word_timings or []:
        txt = str(w.get("text") or "").strip()
        if not txt:
            continue
        w_start = float(w.get("start") or 0.0)
        w_end = float(w.get("end") or (w_start + float(w.get("dur") or 0.25)))
        if w_end <= w_start:
            w_end = round(w_start + 0.14, 3)
        entry = {"text": txt, "start": w_start, "end": w_end}
        if cur:
            span = w_end - float(cur[0]["start"])
            if len(cur) >= max_words or (cur_chars + len(txt) + 1) > max_chars or span > max_dur:
                _flush()
        cur.append(entry)
        cur_chars += len(txt) + 1
        if txt.endswith((".", "!", "?", ";", ":")):
            _flush()
    _flush()

    for i in range(len(groups) - 1):
        if groups[i]["end"] > groups[i + 1]["start"]:
            groups[i]["end"] = round(max(groups[i]["start"] + 0.1, groups[i + 1]["start"] - 0.02), 3)
    return groups


# ==================== NATIVE EFFECTCRAFT v0.26.0 (.ecproj) BUILDER ====================
class _EcProjBuilder:
    def __init__(self, width: int, height: int, fps: int, duration: float, comp_name: str, base_token: str = "__PROJECT_DIR__") -> None:
        self.w = int(width)
        self.h = int(height)
        self.fps = int(fps)
        self.dur = max(5.0, float(duration))
        self.dur_ticks = _ticks(self.dur, self.fps)
        self.base_token = base_token.rstrip("/\\")
        self._id = 1
        self.comp_id = self._next()  # 1
        self.solids_folder_id = self._next()  # 2
        self.items: Dict[str, Dict[str, Any]] = {}
        self.layers_bottom_up: List[Dict[str, Any]] = []

        self.items[str(self.solids_folder_id)] = {
            "id": self.solids_folder_id,
            "name": "Solids",
            "label": "None",
            "comment": "",
            "parent": None,
            "kind": {"type": "Folder"},
        }
        self.comp_name = comp_name

    def _next(self) -> int:
        val = self._id
        self._id += 1
        return val

    def _prop(self, match: str, name: str, t: str, v: Any, ui: Dict[str, Any], spatial: bool = False,
              hold_only: bool = False, three_d_only: bool = False, shown_dims: int = 0,
              static_only: bool = False, keys: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        node: Dict[str, Any] = {
            "node": "Prop",
            "uid": self._next(),
            "match": match,
            "name": name,
            "value": {"t": t, "v": v},
            "ui": ui,
            "spatial": spatial,
            "hold_only": hold_only,
            "three_d_only": three_d_only,
            "two_d_only": False,
            "shown_dims": shown_dims,
            "static_only": static_only,
        }
        if keys:
            node["keys"] = keys
        return node

    def _key(self, local_sec: float, t: str, v: Any, interp: str = "Linear", ease_dims: int = 0) -> Dict[str, Any]:
        ease = [{"speed": 0, "influence": 0.3333333333333333} for _ in range(ease_dims)] if interp == "Bezier" else []
        return {
            "time": _ticks(local_sec, self.fps),
            "value": {"t": t, "v": v},
            "in_interp": interp,
            "out_interp": interp,
            "in_ease": ease,
            "out_ease": ease,
            "continuous": False,
            "auto_bezier": False,
            "spatial_in": [0, 0, 0],
            "spatial_out": [0, 0, 0],
            "spatial_auto": True,
            "spatial_continuous": False,
            "roving": False,
        }

    def _group(self, match: str, name: str, children: List[Dict[str, Any]]) -> Dict[str, Any]:
        return {
            "node": "Group",
            "uid": self._next(),
            "match": match,
            "name": name,
            "kind": {"kind": "Plain"},
            "enabled": True,
            "children": children,
        }

    def _material_group(self) -> Dict[str, Any]:
        return self._group("materialOptions", "Material Options", [
            self._prop("castsShadows", "Casts Shadows", "Enum", 0, {"kind": "Popup", "options": ["Off", "On", "Only"]}, hold_only=True),
            self._prop("lightTransmission", "Light Transmission", "Scalar", 0, {"kind": "Percent"}),
            self._prop("acceptsShadows", "Accepts Shadows", "Enum", 1, {"kind": "Popup", "options": ["Off", "On", "Only"]}, hold_only=True),
            self._prop("acceptsLights", "Accepts Lights", "Bool", True, {"kind": "Checkbox"}, hold_only=True),
            self._prop("ambient", "Ambient", "Scalar", 100, {"kind": "Percent"}),
            self._prop("diffuse", "Diffuse", "Scalar", 50, {"kind": "Percent"}),
            self._prop("specularIntensity", "Specular Intensity", "Scalar", 50, {"kind": "Percent"}),
            self._prop("specularShininess", "Specular Shininess", "Scalar", 5, {"kind": "Percent"}),
            self._prop("metal", "Metal", "Scalar", 100, {"kind": "Percent"}),
        ])

    def _transform_group(
        self,
        anchor: List[float],
        position: List[float],
        scale: List[float],
        opacity: float = 100.0,
        pos_keys: Optional[List[Dict[str, Any]]] = None,
        scale_keys: Optional[List[Dict[str, Any]]] = None,
        opa_keys: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        return self._group("transform", "Transform", [
            self._prop("anchor", "Anchor Point", "Vec3", [anchor[0], anchor[1], 0], {"kind": "Point"}, spatial=True, shown_dims=2),
            self._prop("position", "Position", "Vec3", [position[0], position[1], 0], {"kind": "Point"}, spatial=True, shown_dims=2, keys=pos_keys),
            self._prop("scale", "Scale", "Vec3", [scale[0], scale[1], 100], {"kind": "Percent"}, shown_dims=2, keys=scale_keys),
            self._prop("orientation", "Orientation", "Vec3", [0, 0, 0], {"kind": "Angle"}, three_d_only=True),
            self._prop("rotationX", "X Rotation", "Scalar", 0, {"kind": "Angle"}, three_d_only=True),
            self._prop("rotationY", "Y Rotation", "Scalar", 0, {"kind": "Angle"}, three_d_only=True),
            self._prop("rotation", "Rotation", "Scalar", 0, {"kind": "Angle"}),
            self._prop("opacity", "Opacity", "Scalar", opacity, {"kind": "Slider", "min": 0, "max": 100, "slider_min": 0, "slider_max": 100, "decimals": 0}, keys=opa_keys),
        ])

    def _base_layer(self, name: str, source: Dict[str, Any], label: str, start_sec: float, in_sec: float, out_sec: float,
                    children: List[Dict[str, Any]], audio_enabled: bool = True, locked: bool = False) -> Dict[str, Any]:
        lid = self._next()
        return {
            "id": lid,
            "name": name,
            "source": source,
            "label": label,
            "comment": "",
            "start_time": _ticks(start_sec, self.fps),
            "in_point": _ticks(in_sec, self.fps),
            "out_point": _ticks(out_sec, self.fps),
            "stretch": 100,
            "switches": {
                "video": True,
                "audio": bool(audio_enabled),
                "solo": False,
                "locked": bool(locked),
                "shy": False,
                "collapse": False,
                "quality": "Best",
                "sampling": "Bilinear",
                "effects": True,
                "frame_blend": "Off",
                "motion_blur": False,
                "adjustment": False,
                "three_d": False,
                "guide": False,
            },
            "blend_mode": "Normal",
            "preserve_transparency": False,
            "track_matte": None,
            "parent": None,
            "markers": [],
            "auto_orient": "Off",
            "props": {
                "uid": self._next(),
                "match": "layer",
                "name": name,
                "kind": {"kind": "Plain"},
                "enabled": True,
                "children": children,
            },
        }

    def add_solid(self, name: str, color_hex: str, width: int, height: int, pos: List[float],
                  in_sec: float = 0.0, out_sec: Optional[float] = None, opacity: float = 100.0, locked: bool = False) -> None:
        item_id = self._next()
        self.items[str(item_id)] = {
            "id": item_id,
            "name": name,
            "label": "Red",
            "comment": "",
            "parent": self.solids_folder_id,
            "kind": {"type": "Solid", "color": _hex_rgb(color_hex), "width": int(width), "height": int(height), "pixel_aspect": 1},
        }
        children = [
            self._group("masks", "Masks", []),
            self._group("effects", "Effects", []),
            self._transform_group([width / 2.0, height / 2.0], pos, [100, 100], opacity=opacity),
            self._material_group(),
        ]
        layer = self._base_layer(name, {"type": "Solid", "item": item_id}, "Red", 0.0, in_sec, out_sec if out_sec is not None else self.dur, children, locked=locked)
        self.layers_bottom_up.append(layer)

    def add_audio(self, rel_path: str, name: str, audio_enabled: bool = True) -> None:
        item_id = self._next()
        full_p = f"{self.base_token}/{rel_path.lstrip('/')}"
        self.items[str(item_id)] = {
            "id": item_id,
            "name": name,
            "label": "SeaFoam",
            "comment": "",
            "parent": None,
            "kind": {
                "type": "Footage", "path": full_p, "kind": "Audio",
                "width": 0, "height": 0, "pixel_aspect": 1,
                "frame_rate": {"num": self.fps, "den": 1}, "native_rate": None,
                "duration": self.dur_ticks, "has_video": False, "has_audio": True,
                "alpha": "Ignore", "premul_color": [0, 0, 0], "loop_count": 1,
                "codec": "PCM", "missing": False,
            },
        }
        audio_grp = self._group("audio", "Audio", [
            self._prop("levels", "Audio Levels", "Vec2", [0, 0], {"kind": "Number"}),
        ])
        children = [
            self._group("masks", "Masks", []),
            self._group("effects", "Effects", []),
            self._transform_group([0, 0], [self.w / 2.0, self.h / 2.0], [100, 100]),
            self._material_group(),
            audio_grp,
        ]
        layer = self._base_layer(name, {"type": "Footage", "item": item_id}, "SeaFoam", 0.0, 0.0, self.dur, children, audio_enabled=audio_enabled)
        self.layers_bottom_up.append(layer)

    def add_still_ken_burns(
        self,
        name: str,
        rel_path: str,
        mw: int,
        mh: int,
        s0: float,
        s1: float,
        kb: str,
        vp_w: int,
        vp_h: int,
        vp_cy: float,
        is_first: bool,
        is_last: bool,
    ) -> None:
        item_id = self._next()
        full_p = f"{self.base_token}/{rel_path.lstrip('/')}"
        ext = os.path.splitext(rel_path)[1].lstrip(".").upper() or "JPG"
        self.items[str(item_id)] = {
            "id": item_id,
            "name": os.path.basename(rel_path),
            "label": "Lavender",
            "comment": "",
            "parent": None,
            "kind": {
                "type": "Footage", "path": full_p, "kind": "Still",
                "width": int(mw), "height": int(mh), "pixel_aspect": 1,
                "frame_rate": {"num": self.fps, "den": 1}, "native_rate": None,
                "duration": 0, "has_video": True, "has_audio": False,
                "alpha": "Ignore", "premul_color": [0, 0, 0], "loop_count": 1,
                "codec": ext, "missing": False,
            },
        }
        fade = min(0.30, max(0.12, (s1 - s0) * 0.12))
        out_t = self.dur if is_last else min(self.dur, s1 + fade)
        local_dur = max(0.3, out_t - s0)

        base_scale = max((vp_w * 1.01) / max(1, mw), (vp_h * 1.01) / max(1, mh)) * 100.0
        base_scale = max(25.0, min(280.0, base_scale))

        sc_a, sc_b = base_scale, base_scale * 1.10
        x_a, x_b = self.w / 2.0, self.w / 2.0
        y_a, y_b = vp_cy, vp_cy

        if kb == "zoom_out_reveal":
            sc_a, sc_b = base_scale * 1.12, base_scale * 1.01
        elif kb == "pan_right":
            sc_a, sc_b = base_scale * 1.06, base_scale * 1.11
            x_a, x_b = self.w * 0.472, self.w * 0.528
        elif kb == "pan_left":
            sc_a, sc_b = base_scale * 1.06, base_scale * 1.11
            x_a, x_b = self.w * 0.528, self.w * 0.472
        elif kb == "portrait_focus":
            sc_a, sc_b = base_scale * 1.01, base_scale * 1.09
            y_a, y_b = vp_cy + self.h * 0.018, vp_cy - self.h * 0.012

        pos_keys = [
            self._key(0.0, "Vec3", [round(x_a, 2), round(y_a, 2), 0], "Bezier", 3),
            self._key(local_dur, "Vec3", [round(x_b, 2), round(y_b, 2), 0], "Bezier", 3),
        ]
        scale_keys = [
            self._key(0.0, "Vec3", [round(sc_a, 2), round(sc_a, 2), 100], "Bezier", 3),
            self._key(local_dur, "Vec3", [round(sc_b, 2), round(sc_b, 2), 100], "Bezier", 3),
        ]
        opa_keys: List[Dict[str, Any]] = []
        if is_first:
            opa_keys.append(self._key(0.0, "Scalar", 100, "Linear"))
        else:
            opa_keys.append(self._key(0.0, "Scalar", 0, "Linear"))
            opa_keys.append(self._key(fade, "Scalar", 100, "Linear"))
        if is_last:
            opa_keys.append(self._key(local_dur, "Scalar", 100, "Linear"))
        else:
            opa_keys.append(self._key(max(fade + 0.05, local_dur - fade), "Scalar", 100, "Linear"))
            opa_keys.append(self._key(local_dur, "Scalar", 0, "Linear"))

        children = [
            self._group("masks", "Masks", []),
            self._group("effects", "Effects", []),
            self._transform_group([mw / 2.0, mh / 2.0], [self.w / 2.0, vp_cy], [round(sc_a, 2), round(sc_a, 2)],
                                  opacity=100.0, pos_keys=pos_keys, scale_keys=scale_keys, opa_keys=opa_keys),
            self._material_group(),
        ]
        layer = self._base_layer(name, {"type": "Footage", "item": item_id}, "Lavender", s0, s0, out_t, children, audio_enabled=False)
        self.layers_bottom_up.append(layer)

    def add_text(
        self,
        name: str,
        text: str,
        in_sec: float,
        out_sec: float,
        font: str = "Inter",
        style: str = "Bold",
        size: float = 44.0,
        fill_hex: str = "#F8FAFC",
        justify: str = "Left",
        leading: Optional[float] = None,
        tracking: float = 0.0,
        all_caps: bool = False,
        pos: Optional[List[float]] = None,
        box: Optional[List[float]] = None,
        highlight_range: Optional[Tuple[int, int]] = None,
        highlight_hex: str = "#FFD54F",
        highlight_size: Optional[float] = None,
    ) -> None:
        base_fill = _hex_rgba(fill_hex, 1.0)
        if box:
            bx, by, bw, bh = box
            box_size: Any = [bw, bh]
            box_pos: List[float] = [-bw / 2.0, -bh / 2.0]
            layer_pos = [bx + bw / 2.0, by + bh / 2.0]
        else:
            box_size = None
            box_pos = [0, 0]
            layer_pos = pos or [self.w / 2.0, self.h / 2.0]

        def _run_style(fill_col: List[float], sz: float) -> Dict[str, Any]:
            return {
                "font": font, "style": style, "size": sz, "fill": fill_col,
                "stroke": [0, 0, 0, 1], "stroke_width": 0, "apply_fill": True, "apply_stroke": False,
                "tracking": tracking, "leading": leading, "baseline_shift": 0, "h_scale": 100, "v_scale": 100,
                "tsume": 0, "faux_bold": False, "faux_italic": False, "all_caps": all_caps, "small_caps": False,
                "baseline": "Normal", "kerning": "Metrics", "ligatures": True,
                "tate_chu_yoko": False, "vertical_roman_upright": False,
            }

        runs = None
        if highlight_range and 0 <= highlight_range[0] < highlight_range[1] <= len(text):
            cs, ce = highlight_range
            hl_fill = _hex_rgba(highlight_hex, 1.0)
            hl_sz = highlight_size if highlight_size is not None else size
            runs = []
            if cs > 0:
                runs.append({"len": cs, "style": _run_style(base_fill, size)})
            runs.append({"len": ce - cs, "style": _run_style(hl_fill, hl_sz)})
            if ce < len(text):
                runs.append({"len": len(text) - ce, "style": _run_style(base_fill, size)})

        text_val: Dict[str, Any] = {
            "text": text, "font": font, "style": style, "size": size,
            "fill": base_fill, "stroke": [0, 0, 0, 1], "stroke_width": 0,
            "apply_fill": True, "apply_stroke": False, "stroke_over_fill": True, "line_join": "Miter",
            "tracking": tracking, "leading": leading, "justify": justify, "baseline_shift": 0,
            "h_scale": 100, "v_scale": 100, "faux_bold": False, "faux_italic": False,
            "all_caps": all_caps, "small_caps": False, "box_size": box_size, "box_pos": box_pos,
            "tsume": 0, "baseline": "Normal", "kerning": "Metrics", "ligatures": True,
            "tate_chu_yoko": False, "vertical_roman_upright": False,
            "indent_left": 0, "indent_right": 0, "indent_first": 0, "space_before": 0, "space_after": 0,
            "direction": "Ltr", "composer": "EveryLine", "hanging_punctuation": False, "vertical": False,
        }
        if runs:
            text_val["runs"] = runs

        text_group = self._group("text", "Text", [
            self._prop("sourceText", "Source Text", "Text", text_val, {"kind": "Text"}, hold_only=True),
            self._group("pathOptions", "Path Options", [
                self._prop("path", "Path", "Enum", 0, {"kind": "Popup", "options": ["None"]}, hold_only=True),
                self._prop("reversePath", "Reverse Path", "Bool", False, {"kind": "Checkbox"}, hold_only=True),
                self._prop("perpendicular", "Perpendicular To Path", "Bool", True, {"kind": "Checkbox"}, hold_only=True),
                self._prop("forceAlignment", "Force Alignment", "Bool", False, {"kind": "Checkbox"}, hold_only=True),
                self._prop("firstMargin", "First Margin", "Scalar", 0, {"kind": "Pixels"}),
                self._prop("lastMargin", "Last Margin", "Scalar", 0, {"kind": "Pixels"}),
            ]),
            self._group("moreOptions", "More Options", [
                self._prop("anchorGrouping", "Anchor Point Grouping", "Enum", 0, {"kind": "Popup", "options": ["Character", "Word", "Line", "All"]}, hold_only=True, static_only=True),
                self._prop("groupingAlignment", "Grouping Alignment", "Vec2", [0, 0], {"kind": "Percent"}),
                self._prop("fillStroke", "Fill & Stroke", "Enum", 0, {"kind": "Popup", "options": ["Per Character Palette", "All Fills Over All Strokes", "All Strokes Over All Fills"]}, hold_only=True, static_only=True),
                self._prop("interCharBlend", "Inter-Character Blending", "Enum", 0, {"kind": "Popup", "options": ["Normal"]}, hold_only=True, static_only=True),
            ]),
            self._group("animators", "Animators", []),
        ])

        children = [
            self._group("masks", "Masks", []),
            self._group("effects", "Effects", []),
            text_group,
            self._transform_group([0, 0], layer_pos, [100, 100]),
            self._material_group(),
        ]
        layer = self._base_layer(name, {"type": "Text"}, "Red", 0.0, in_sec, out_sec, children)
        self.layers_bottom_up.append(layer)

    def to_dict(self) -> Dict[str, Any]:
        # EffectCraft stores comp layers TOP-TO-BOTTOM!
        layers_top_down = list(reversed(self.layers_bottom_up))
        self.items[str(self.comp_id)] = {
            "id": self.comp_id,
            "name": self.comp_name,
            "label": "Sandstone",
            "comment": "Generated natively by Lumi (Agent 7 · ENGINE_V3.4.0)",
            "parent": None,
            "kind": {
                "type": "Comp",
                "width": self.w,
                "height": self.h,
                "pixel_aspect": 1,
                "frame_rate": {"num": self.fps, "den": 1},
                "duration": self.dur_ticks,
                "display_start": 0,
                "background": _hex_rgb("#090D16"),
                "work_area": [0, self.dur_ticks],
                "layers": layers_top_down,
                "markers": [],
                "shutter_angle": 180,
                "shutter_phase": -90,
                "motion_blur_samples": 16,
                "motion_blur_adaptive_limit": 128,
                "renderer": "Classic3D",
                "hide_shy": False,
                "enable_motion_blur": True,
                "enable_frame_blending": True,
                "draft_3d": False,
                "preserve_frame_rate": False,
                "preserve_resolution": False,
                "poster_time": 0,
                "global_light": {
                    "angle": {"uid": 0, "match": "globalLightAngle", "name": "Global Light Angle", "value": {"t": "Scalar", "v": 120}, "ui": {"kind": "Angle"}, "spatial": False, "hold_only": False, "three_d_only": False, "two_d_only": False, "shown_dims": 0, "static_only": False},
                    "altitude": {"uid": 0, "match": "globalLightAltitude", "name": "Global Light Altitude", "value": {"t": "Scalar", "v": 30}, "ui": {"kind": "Angle"}, "spatial": False, "hold_only": False, "three_d_only": False, "two_d_only": False, "shown_dims": 0, "static_only": False},
                },
            },
        }
        return {
            "savedBy": "0.26.0",
            "activeComp": self.comp_id,
            "openComps": [self.comp_id],
            "schema": 2,
            "settings": {
                "bit_depth": "Bpc8", "linearize": False, "working_space": None, "blend_linear": False,
                "time_display": "Timecode", "frame_start": 0, "audio_sample_rate": 48000,
                "gpu_acceleration": True, "color_engine": "Adobe", "hdr": "Clip",
                "output_space": None, "working_gamma": 2.2,
            },
            "items": self.items,
            "next_id": self._id,
        }


def build_native_ecproj_dict(spec: Dict[str, Any], base_token: str = "__PROJECT_DIR__") -> Dict[str, Any]:
    proj = spec["project"]
    W = int(proj.get("width") or 1080)
    H = int(proj.get("height") or 1920)
    FPS = int(proj.get("fps") or 30)
    DUR = float(proj.get("duration") or 30.0)
    is_vert = H > W
    comp_name = "01_Shorts_9x16_HD_Native" if is_vert else "01_Main_16x9_HD_Native"

    ec = _EcProjBuilder(W, H, FPS, DUR, comp_name, base_token=base_token)

    # 1. Background Obsidian & Uncompressed 48kHz Audio
    ec.add_solid("00_BG_Obsidian", "#090D16", W, H, [W / 2.0, H / 2.0], locked=True)
    aud = spec.get("audio") or {}
    if aud.get("vo_wav"):
        ec.add_audio(aud["vo_wav"], "VO.wav", audio_enabled=True)
    if aud.get("master_wav"):
        ec.add_audio(aud["master_wav"], "MASTER.wav", audio_enabled=False)

    # 2. HD Photography Layers + Bezier Ken Burns + Crossfades
    vp_w = W
    vp_h = int(round(H * 0.557)) if is_vert else int(round(H * 0.72))
    vp_cy = round(H * 0.442, 1) if is_vert else round(H * 0.50, 1)

    scenes = spec.get("scenes") or []
    for i, sc in enumerate(scenes):
        rel = sc.get("media_rel") or ""
        if not rel or sc.get("media_kind") == "video":
            continue
        ec.add_still_ken_burns(
            name=f"SC{i + 1:02d}_{os.path.basename(rel)}",
            rel_path=rel,
            mw=int(sc.get("media_width") or 1280),
            mh=int(sc.get("media_height") or 960),
            s0=float(sc.get("start") or 0.0),
            s1=float(sc.get("end") or (DUR if i == len(scenes) - 1 else 4.0)),
            kb=str(sc.get("ken_burns") or ("portrait_focus" if i == 0 else "zoom_in_slow")),
            vp_w=vp_w, vp_h=vp_h, vp_cy=vp_cy,
            is_first=(i == 0), is_last=(i == len(scenes) - 1),
        )

    # 3. Clean Editorial Obsidian Mattes + Gold Rules + Subtitle Backing Card
    ch_label = str(proj.get("channel") or "GARISPETA.ID").upper()
    if is_vert:
        ec.add_solid("UI_Top_Matte", "#090D16", W, 314, [W / 2.0, 157])
        ec.add_solid("UI_Bottom_Matte", "#090D16", W, 536, [W / 2.0, H - 268])
        ec.add_solid("UI_Top_GoldRule", "#D4AF37", 928, 3, [W / 2.0, 313])
        ec.add_solid("UI_Bottom_GoldRule", "#D4AF37", 928, 3, [W / 2.0, 1385])
        ec.add_solid("UI_Sub_CardBg", "#111827", 948, 190, [W / 2.0, 1565], opacity=88.0)
        ec.add_solid("UI_Sub_GoldPill", "#D4AF37", 110, 4, [W / 2.0, 1471])
        ec.add_text("UI_Channel_Kicker", f"{ch_label}  ·  PERPUSTAKAAN BAITUL HIKMAH", 0.0, DUR,
                    font="JetBrains Mono", style="Regular", size=22, fill_hex="#CBD5E1", tracking=60, pos=[76, 108])
        ec.add_text("UI_Footer_Tag", "DOKUMENTER EDITORIAL  ·  ENGINE V3.4 HD NATIVE", 0.0, DUR,
                    font="JetBrains Mono", style="Regular", size=21, fill_hex="#94A3B8", justify="Center", tracking=50, pos=[W / 2.0, 1758])
    else:
        ec.add_solid("UI_Top_Matte", "#090D16", W, 142, [W / 2.0, 71])
        ec.add_solid("UI_Bottom_Matte", "#090D16", W, 160, [W / 2.0, H - 80])
        ec.add_solid("UI_Top_GoldRule", "#D4AF37", W - 160, 3, [W / 2.0, 142])
        ec.add_solid("UI_Bottom_GoldRule", "#D4AF37", W - 160, 3, [W / 2.0, H - 160])
        ec.add_solid("UI_Sub_CardBg", "#111827", 1280, 96, [W / 2.0, H - 84], opacity=88.0)
        ec.add_text("UI_Channel_Kicker", f"{ch_label}  ·  BAITUL HIKMAH", 0.0, DUR,
                    font="JetBrains Mono", style="Regular", size=19, fill_hex="#CBD5E1", tracking=60, pos=[84, 46])

    # 4. Dara AI Editorial Director Headers & Selective Callouts
    for i, sc in enumerate(scenes):
        s0 = float(sc.get("start") or 0.0)
        s1 = max(s0 + 0.4, float(sc.get("end") or (s0 + 4.0)))
        acc = str(sc.get("accent") or "#D4AF37")
        badge = f"{i + 1:02d} · {str(sc.get('chapter_badge') or 'KRONIK').upper()}"
        head = str(sc.get("headline") or proj.get("title") or "Dokumenter")

        if is_vert:
            ec.add_text(f"ED_{i + 1:02d}_Badge", badge, s0, s1,
                        font="Inter", style="Bold", size=27, fill_hex=acc, tracking=110, all_caps=True, pos=[76, 166])
            ec.add_text(f"ED_{i + 1:02d}_Headline", head, s0, s1,
                        font="Georgia", style="Bold", size=43, fill_hex="#F8FAFC", leading=48, box=[76, 192, 928, 108])
        else:
            ec.add_text(f"ED_{i + 1:02d}_Badge", badge, s0, s1,
                        font="Inter", style="Bold", size=22, fill_hex=acc, tracking=90, all_caps=True, pos=[84, 86])
            ec.add_text(f"ED_{i + 1:02d}_Headline", head, s0, s1,
                        font="Georgia", style="Bold", size=34, fill_hex="#F8FAFC", leading=40, box=[84, 96, 1400, 46])

        if sc.get("overlay_mode") == "callout" and sc.get("callout_body"):
            c0 = round(s0 + 0.25, 3)
            c1 = round(max(c0 + 0.6, s1 - 0.15), 3)
            if is_vert:
                ec.add_solid(f"ED_{i + 1:02d}_Callout_Bg", "#0B1120", 948, 172, [W / 2.0, 1272], in_sec=c0, out_sec=c1, opacity=88.0)
                ec.add_solid(f"ED_{i + 1:02d}_Callout_Bar", acc, 8, 132, [84, 1272], in_sec=c0, out_sec=c1)
                ec.add_text(f"ED_{i + 1:02d}_Callout_Title", str(sc.get("callout_title") or "INTISARI").upper(), c0, c1,
                            font="Inter", style="Bold", size=22, fill_hex=acc, tracking=90, all_caps=True, pos=[114, 1224])
                ec.add_text(f"ED_{i + 1:02d}_Callout_Body", str(sc.get("callout_body")), c0, c1,
                            font="Inter", style="Medium", size=28, fill_hex="#F1F5F9", leading=36, box=[114, 1244, 864, 102])

    # 5. Word-Level Gold-Highlighted Subtitles (Pro Editorial Shorts Style!)
    sub_box = [92, 1510, 896, 148] if is_vert else [320, H - 122, 1280, 88]
    sub_sz = 52 if is_vert else 40
    hl_sz = 58 if is_vert else 45
    sub_lead = 64 if is_vert else 50

    cue_idx = 0
    for grp in (spec.get("subtitle_groups") or []):
        txt = str(grp.get("text") or "").strip()
        words = grp.get("words") or []
        pos_c = 0
        for wi, wobj in enumerate(words):
            wtxt = str(wobj.get("text") or "").strip()
            if not wtxt:
                continue
            cs = txt.find(wtxt, pos_c)
            if cs < 0:
                cs = pos_c
            ce = min(len(txt), cs + len(wtxt))
            pos_c = ce + 1
            wt0 = float(wobj.get("start") or 0.0)
            wt1 = float(words[wi + 1]["start"]) if wi + 1 < len(words) else float(grp.get("end") or (wt0 + 0.35))
            if wt1 <= wt0 + 0.05:
                wt1 = wt0 + 0.14
            cue_idx += 1
            ec.add_text(
                name=f"SUB_{cue_idx:03d}",
                text=txt,
                in_sec=wt0,
                out_sec=wt1,
                font="Inter",
                style="Bold",
                size=sub_sz,
                fill_hex="#F8FAFC",
                justify="Center",
                leading=sub_lead,
                box=sub_box,
                highlight_range=(cs, ce),
                highlight_hex="#FFD54F",
                highlight_size=hl_sz,
            )

    return ec.to_dict()


def _build_windows_launcher_bat(ecproj_name: str) -> str:
    return (
        "@echo off\r\n"
        "chcp 65001 >nul\r\n"
        "setlocal\r\n"
        "set \"DIR=%~dp0\"\r\n"
        "set \"DIR=%DIR:~0,-1%\"\r\n"
        f"set \"TPL=%DIR%\\{ecproj_name}.template.json\"\r\n"
        f"set \"OUT=%DIR%\\{ecproj_name}\"\r\n"
        "echo Menyiapkan jalur foto HD & VO.wav untuk EffectCraft...\r\n"
        "powershell -NoProfile -Command \"$d = ($env:DIR -replace '\\\\','/'); "
        "$src = if (Test-Path $env:TPL) { $env:TPL } else { $env:OUT }; "
        "$raw = [IO.File]::ReadAllText($src, [Text.UTF8Encoding]::new($false)); "
        "$fixed = $raw.Replace('__PROJECT_DIR__', $d); "
        "[IO.File]::WriteAllText($env:OUT, $fixed, [Text.UTF8Encoding]::new($false))\"\r\n"
        f"echo Membuka {ecproj_name} di EffectCraft...\r\n"
        "start \"\" \"%OUT%\"\r\n"
    )


def build_effectcraft_hd_package(
    scene_doc: Dict[str, Any],
    edit_dir: str,
    word_timings_path: Optional[str] = None,
    beats_path: Optional[str] = None,
) -> Dict[str, str]:
    """Bangun Project_HD_NATIVE.ecproj + BUKA_DI_EFFECTCRAFT.bat + spec + panduan (standalone)."""
    os.makedirs(edit_dir, exist_ok=True)
    meta = scene_doc.get("meta") or {}
    scenes_in = scene_doc.get("scenes") or []
    w = int(meta.get("width") or 1080)
    h = int(meta.get("height") or 1920)
    fps = int(meta.get("fps") or 30)
    dur = float(meta.get("duration") or (scenes_in[-1].get("end") if scenes_in else 30.0))

    word_timings: List[Dict[str, Any]] = []
    if word_timings_path and os.path.isfile(word_timings_path):
        try:
            raw_wt = json.load(open(word_timings_path, encoding="utf-8"))
            word_timings = raw_wt.get("words") if isinstance(raw_wt, dict) else (raw_wt if isinstance(raw_wt, list) else [])
        except Exception:
            word_timings = []
    if not word_timings and beats_path and os.path.isfile(beats_path):
        try:
            bdoc = json.load(open(beats_path, encoding="utf-8"))
            word_timings = build_word_timings_from_beats(bdoc.get("beats") or [])
        except Exception:
            word_timings = []

    subtitle_groups = group_word_subtitles(word_timings, max_words=4 if h > w else 6, max_chars=24 if h > w else 40)

    hd_scenes: List[Dict[str, Any]] = []
    for idx, sc in enumerate(scenes_in):
        s0 = float(sc.get("start") or 0.0)
        s1 = float(sc.get("end") or (s0 + 4.0))
        ed = sc.get("editorial") or {}
        media_rel, media_kind, credit = "", "image", ""
        if sc.get("image"):
            it = sc["image"][0]
            media_rel, credit = str(it.get("src") or ""), str(it.get("source") or "")
        elif sc.get("docScan"):
            it = sc["docScan"][0]
            media_rel, credit = str(it.get("src") or ""), str(it.get("source") or "")
        elif sc.get("video"):
            it = sc["video"][0]
            media_rel, media_kind, credit = str(it.get("src") or ""), "video", str(it.get("source") or "")

        dims = _probe_image_size(os.path.join(edit_dir, media_rel)) if (media_rel and media_kind == "image") else None
        hd_scenes.append({
            "scene_idx": idx,
            "start": round(s0, 3),
            "end": round(s1, 3),
            "media_rel": media_rel.replace("\\", "/"),
            "media_kind": media_kind,
            "media_width": dims[0] if dims else 1280,
            "media_height": dims[1] if dims else 960,
            "credit": credit,
            "chapter_badge": str(ed.get("chapter_badge") or f"BAB {idx + 1}"),
            "headline": str(ed.get("headline") or meta.get("title") or "Dokumenter"),
            "overlay_mode": str(ed.get("overlay_mode") or "clean_hero"),
            "ken_burns": str(ed.get("ken_burns") or ("portrait_focus" if idx == 0 else "zoom_in_slow")),
            "accent": str(ed.get("accent") or "#D4AF37"),
            "callout_title": str(ed.get("callout_title") or ""),
            "callout_body": str(ed.get("callout_body") or ""),
        })

    spec = {
        "schema": "effectcraft_hd_native_v3.4",
        "project": {
            "title": str(meta.get("title") or "Dokumenter"),
            "channel": str(meta.get("channel") or "GarisPetaID"),
            "aspect": "9:16" if h > w else "16:9",
            "width": w,
            "height": h,
            "fps": fps,
            "duration": round(dur, 3),
            "hook_title": str(meta.get("hook_title") or meta.get("title") or ""),
            "hook_subtitle": str(meta.get("hook_subtitle") or ""),
            "director_model": str(meta.get("director_model") or "dara-editorial"),
        },
        "audio": {"vo_wav": "VO.wav", "master_wav": "MASTER.wav"},
        "scenes": hd_scenes,
        "subtitle_groups": subtitle_groups,
    }

    safe_title = re.sub(r"[^A-Za-z0-9]+", "_", str(meta.get("title") or "Proyek")).strip("_")[:42] or "Proyek"
    ecproj_name = f"{safe_title}_HD_NATIVE.ecproj"
    ecproj_path = os.path.join(edit_dir, ecproj_name)
    ecproj_tpl = os.path.join(edit_dir, ecproj_name + ".template.json")
    bat_path = os.path.join(edit_dir, "BUKA_DI_EFFECTCRAFT.bat")
    spec_path = os.path.join(edit_dir, "effectcraft_hd_spec.json")
    guide_path = os.path.join(edit_dir, "EDIT_GUIDE_HD_NATIVE.txt")

    ec_dict = build_native_ecproj_dict(spec, base_token="__PROJECT_DIR__")
    ec_str = json.dumps(ec_dict, ensure_ascii=False, indent=2)
    with open(ecproj_tpl, "w", encoding="utf-8") as f:
        f.write(ec_str)
    with open(ecproj_path, "w", encoding="utf-8") as f:
        f.write(ec_str)
    with open(bat_path, "w", encoding="utf-8", newline="") as f:
        f.write(_build_windows_launcher_bat(ecproj_name))
    with open(spec_path, "w", encoding="utf-8") as f:
        json.dump(spec, f, indent=2, ensure_ascii=False)
    with open(guide_path, "w", encoding="utf-8") as f:
        f.write(
            f"=== EFFECTCRAFT HD NATIVE SIAP BUKA (STANDALONE) ===\n"
            f"Judul   : {spec['project']['title']}\n"
            f"Format  : {spec['project']['aspect']} ({w}x{h} @ {fps}fps · {round(dur, 1)} dtk)\n"
            f"Aset    : {len(hd_scenes)} foto HD asli + Ken Burns + {len(subtitle_groups)} grup subtitle emas\n\n"
            f"CARA BUKA (2 KLIK SAJA):\n"
            f"1. Ekstrak edit_package.zip ke folder mana saja di laptop.\n"
            f"2. Klik 2x file: BUKA_DI_EFFECTCRAFT.bat\n"
            f"   -> Otomatis menyambungkan semua foto HD & VO.wav dan langsung membuka {ecproj_name} di EffectCraft!\n"
        )

    return {
        "hd_ecproj": ecproj_path,
        "hd_launcher_bat": bat_path,
        "hd_spec": spec_path,
        "hd_guide": guide_path,
    }
