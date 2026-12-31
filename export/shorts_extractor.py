# -*- coding: utf-8 -*-
"""
export/shorts_extractor.py — Auto-Slicer 16:9 ke 9:16 Shorts
==============================================================
Menilai skor hook/statistik/kutipan pada setiap beat scene.json,
memilih jendela terbaik berdurasi 35-55 detik, melakukan reflow koordinat
melalui core/layout_engine.py ke 9:16, dan menghasilkan scene_shorts_9x16.json.
"""
from __future__ import annotations

import copy
import json
import os
import re
from typing import Any, Dict, List, Optional, Tuple

HOOK_KEYWORDS = (
    "mengapa", "kenapa", "rahasia", "ternyata", "fakta", "mengejutkan", "krisis",
    "why", "secret", "truth", "shocking", "crisis", "warning", "never", "how",
)


def _extract_scene_text(sc: Dict[str, Any]) -> str:
    parts: List[str] = []
    for k in ("caption", "captions", "kineticSubtitle", "text", "quoteCard", "kineticQuote"):
        items = sc.get(k)
        if isinstance(items, list):
            for it in items:
                if isinstance(it, dict) and it.get("text"):
                    parts.append(str(it["text"]))
        elif isinstance(items, str):
            parts.append(items)
    return " ".join(parts).strip()


def score_scene_beat(sc: Dict[str, Any]) -> float:
    """Beri skor hook (0..100+) berdasarkan kata kunci hook, angka statistik, dan kutipan."""
    txt = _extract_scene_text(sc).lower()
    score = 1.0
    for kw in HOOK_KEYWORDS:
        if kw in txt:
            score += 3.0
    if "?" in txt or "!" in txt:
        score += 2.5
    if re.search(r"\d+(?:[.,]\d+)?\s*(?:%|juta|miliar|triliun|million|billion|ribu)", txt):
        score += 4.5
    elif re.search(r"\d+", txt):
        score += 2.0
    if '"' in txt or sc.get("quoteCard") or sc.get("kineticQuote"):
        score += 3.0
    if sc.get("statCounter") or sc.get("barChart") or sc.get("donutChart"):
        score += 2.5
    return round(score, 2)


def _shift_scene_timestamps(sc: Dict[str, Any], offset: float) -> Dict[str, Any]:
    out = copy.deepcopy(sc)
    out["start"] = round(max(0.0, float(out.get("start", 0.0)) - offset), 3)
    out["end"] = round(max(out["start"] + 0.5, float(out.get("end", out["start"] + 4.0)) - offset), 3)
    for k, v in list(out.items()):
        if isinstance(v, list):
            for item in v:
                if isinstance(item, dict):
                    if "t" in item:
                        item["t"] = round(max(0.0, float(item["t"]) - offset), 3)
                    if "until" in item:
                        item["until"] = round(max(float(item.get("t", 0.0)) + 0.2, float(item["until"]) - offset), 3)
    return out


def extract_shorts_scene(
    scene_data: Dict[str, Any],
    min_dur: float = 35.0,
    max_dur: float = 55.0,
    out_json_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Pilih jendela 35-55 detik terbaik dari scene.json dan reflow ke format 9:16."""
    scenes = scene_data.get("scenes") or []
    if not scenes:
        return copy.deepcopy(scene_data)

    scores = [score_scene_beat(sc) for sc in scenes]
    durations = [max(0.5, float(sc.get("end", 0.0)) - float(sc.get("start", 0.0))) for sc in scenes]

    best_range: Tuple[int, int] = (0, len(scenes))
    best_score = -1.0

    for i in range(len(scenes)):
        acc_dur = 0.0
        acc_score = 0.0
        for j in range(i, len(scenes)):
            acc_dur += durations[j]
            acc_score += scores[j]
            if acc_dur >= min_dur or j == len(scenes) - 1:
                if acc_dur <= max_dur or j == i:
                    if acc_score > best_score:
                        best_score = acc_score
                        best_range = (i, j + 1)
                if acc_dur >= max_dur:
                    break

    i0, i1 = best_range
    selected = scenes[i0:i1]
    offset = float(selected[0].get("start", 0.0))
    shifted = [_shift_scene_timestamps(sc, offset) for sc in selected]
    total_dur = round(shifted[-1]["end"], 3) if shifted else 0.0

    shorts_doc = copy.deepcopy(scene_data)
    shorts_doc["scenes"] = shifted
    meta = shorts_doc.setdefault("meta", {})
    meta["duration"] = total_dur
    meta["aspect"] = "9:16"
    meta["width"] = 1080
    meta["height"] = 1920
    meta["shorts_source_score"] = round(best_score, 2)

    try:
        from core.layout_engine import adapt_scene_to_aspect

        adapted = adapt_scene_to_aspect(shorts_doc, "9:16")
        if isinstance(adapted, dict):
            shorts_doc = adapted
            shorts_doc.setdefault("meta", {})["width"] = 1080
            shorts_doc["meta"]["height"] = 1920
            shorts_doc["meta"]["aspect"] = "9:16"
    except Exception:
        pass

    # Perbesar subtitle kinetik agar terbaca jelas di 9:16
    for sc in shorts_doc.get("scenes", []):
        for key in ("kineticSubtitle", "caption"):
            for item in sc.get(key) or []:
                if isinstance(item, dict):
                    item["font_scale"] = max(1.2, float(item.get("font_scale", 1.0)))

    if out_json_path:
        parent = os.path.dirname(os.path.abspath(out_json_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(out_json_path, "w", encoding="utf-8") as f:
            json.dump(shorts_doc, f, indent=2, ensure_ascii=False)

    return shorts_doc
