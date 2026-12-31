# -*- coding: utf-8 -*-
"""
export/publish_pack_builder.py — Pembuat Paket Upload Manual YouTube
=====================================================================
Mengemas hasil akhir ke satu folder terstruktur:
  publish_pack/<channel>/<timestamp>_<slug>/
    - 01_video_utama_16x9.mp4
    - 02_video_shorts_9x16.mp4 (opsional)
    - thumb_clean.png & thumb_hook_text.png
    - METADATA_YOUTUBE.txt (3 judul, deskripsi, chapter 00:00, kredit sumber, tags)
"""
from __future__ import annotations

import datetime
import os
import re
import shutil
from typing import Any, Dict, List, Optional

from PIL import Image, ImageDraw, ImageFont


def format_timestamp(seconds: float) -> str:
    sec = max(0, int(round(float(seconds))))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def _collect_source_credits(scene_data: Dict[str, Any]) -> List[str]:
    credits: List[str] = []
    seen = set()
    for sc in scene_data.get("scenes") or []:
        if not isinstance(sc, dict):
            continue
        for key in ("youtubeBroll", "videoOverlay", "archiveFrame", "image", "leaderCallout", "polaroidCard"):
            for it in sc.get(key) or []:
                if not isinstance(it, dict):
                    continue
                ch = str(it.get("source_channel") or it.get("source_label") or it.get("source") or "").strip()
                title = str(it.get("source_title") or it.get("query") or "").strip()
                url = str(it.get("url") or "").strip()
                if not ch and not url:
                    continue
                line = f"- {ch or 'Source'}"
                if title:
                    line += f" — {title}"
                if url:
                    line += f" ({url})"
                if line not in seen:
                    seen.add(line)
                    credits.append(line)
    return credits


def _extract_chapters(scene_data: Dict[str, Any]) -> List[str]:
    chapters: List[str] = []
    last_t = -999.0
    for idx, sc in enumerate(scene_data.get("scenes") or [], start=1):
        if not isinstance(sc, dict):
            continue
        t0 = float(sc.get("start", 0.0))
        if idx > 1 and (t0 - last_t) < 4.0:
            continue
        label = ""
        for k in ("chapterCard", "caption", "kineticSubtitle", "text"):
            items = sc.get(k)
            if isinstance(items, list) and items and isinstance(items[0], dict):
                label = str(items[0].get("title") or items[0].get("text") or "").strip()
                if label:
                    break
        if not label:
            label = f"Bagian {idx}"
        label = re.sub(r"\s+", " ", label)[:60]
        chapters.append(f"{format_timestamp(t0)} {label}")
        last_t = t0
    if not chapters:
        chapters.append("00:00 Pembuka")
    elif not chapters[0].startswith("00:00"):
        chapters[0] = "00:00 " + chapters[0].split(" ", 1)[-1]
    return chapters


def generate_youtube_metadata(
    scene_data: Dict[str, Any],
    channel: str = "GarisPetaID",
    title: Optional[str] = None,
) -> str:
    meta = scene_data.get("meta") or {}
    base_title = str(title or meta.get("title") or "Dokumenter Analisis Visual").strip()
    genre = str(meta.get("genre") or "documentary").strip()

    titles = [
        f"1. [Investigatif] {base_title}: Fakta di Balik Layar",
        f"2. [Rasa Ingin Tahu] Mengapa {base_title} Mengubah Segalanya?",
        f"3. [Berbasis Data] Bedah Tuntas {base_title} ({genre.title()})",
    ]
    chapters = _extract_chapters(scene_data)
    credits = _collect_source_credits(scene_data)
    tags = [
        channel, base_title.lower(), genre, "dokumenter", "analisis",
        "sejarah", "geopolitik", "edukasi", "storytelling",
    ]
    tags_str = ", ".join(dict.fromkeys(t for t in tags if t))

    lines = [
        f"=== METADATA YOUTUBE ({channel}) ===",
        "",
        "[3 OPSI JUDUL]",
        *titles,
        "",
        "[DESKRIPSI]",
        f"Video ini membedah secara mendalam topik: {base_title}.",
        f"Diproduksi untuk channel {channel} menggunakan Chronicle / ENGINES V2.",
        "",
        "CHAPTER / TIMESTAMPS:",
        *chapters,
        "",
        "KREDIT SUMBER & ARSIP:",
        *(credits if credits else ["- Arsip Visual Internal & Wikimedia Commons"]),
        "",
        "[TAGS SIAP TEMPEL]",
        tags_str,
        "",
    ]
    return "\n".join(lines)


def _create_thumbnails(
    scene_data: Dict[str, Any],
    out_dir: str,
    storyboard_png: Optional[str] = None,
    hook_text: str = "FAKTA TERSEMBUNYI",
) -> Dict[str, str]:
    clean_path = os.path.join(out_dir, "thumb_clean.png")
    hook_path = os.path.join(out_dir, "thumb_hook_text.png")

    base_img: Optional[Image.Image] = None
    if storyboard_png and os.path.isfile(storyboard_png):
        try:
            sb = Image.open(storyboard_png).convert("RGB")
            base_img = sb.resize((1280, 720), Image.Resampling.LANCZOS)
        except Exception:
            base_img = None

    if base_img is None:
        try:
            from export.storyboard_generator import render_storyboard_sheet

            tmp_sb = os.path.join(out_dir, "_tmp_sb.png")
            render_storyboard_sheet(scene_data, out_png_path=tmp_sb)
            if os.path.isfile(tmp_sb):
                base_img = Image.open(tmp_sb).convert("RGB").resize((1280, 720), Image.Resampling.LANCZOS)
                os.remove(tmp_sb)
        except Exception:
            base_img = None

    if base_img is None:
        base_img = Image.new("RGB", (1280, 720), (18, 24, 38))

    base_img.save(clean_path, "PNG")

    hook_img = base_img.copy().convert("RGBA")
    overlay = Image.new("RGBA", (1280, 720), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay, "RGBA")
    draw.rectangle([0, 440, 1280, 720], fill=(8, 12, 20, 175))
    font = ImageFont.load_default()
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for rel in ("assets/fonts/Inter-Bold.ttf", "assets/motion_bro/fonts/Montserrat-Bold.ttf"):
        fp = os.path.join(root, rel)
        if os.path.isfile(fp):
            try:
                font = ImageFont.truetype(fp, 78)
                break
            except Exception:
                pass
    words = " ".join(str(hook_text or "FAKTA TERSEMBUNYI").upper().split()[:4])
    draw.text((640, 580), words, font=font, fill=(251, 191, 36, 255), anchor="mm", stroke_width=4, stroke_fill=(0, 0, 0, 255))
    hook_img.alpha_composite(overlay)
    hook_img.convert("RGB").save(hook_path, "PNG")
    return {"thumb_clean": clean_path, "thumb_hook_text": hook_path}


def build_publish_pack(
    scene_data: Dict[str, Any],
    main_mp4: Optional[str] = None,
    shorts_mp4: Optional[str] = None,
    storyboard_png: Optional[str] = None,
    channel: str = "GarisPetaID",
    out_root: str = "publish_pack",
    title: Optional[str] = None,
) -> Dict[str, Any]:
    """Rakit folder Publish Pack manual lengkap beserta video, thumbnail, dan METADATA_YOUTUBE.txt."""
    meta = scene_data.get("meta") or {}
    raw_title = str(title or meta.get("title") or "project").strip()
    slug = re.sub(r"[^a-z0-9]+", "_", raw_title.lower()).strip("_")[:40] or "project"
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    pack_dir = os.path.join(out_root, str(channel), f"{ts}_{slug}")
    os.makedirs(pack_dir, exist_ok=True)

    out_files: Dict[str, Optional[str]] = {
        "pack_dir": pack_dir,
        "video_main": None,
        "video_shorts": None,
    }
    if main_mp4 and os.path.isfile(main_mp4):
        dst_main = os.path.join(pack_dir, "01_video_utama_16x9.mp4")
        shutil.copy2(main_mp4, dst_main)
        out_files["video_main"] = dst_main

    if shorts_mp4 and os.path.isfile(shorts_mp4):
        dst_shorts = os.path.join(pack_dir, "02_video_shorts_9x16.mp4")
        shutil.copy2(shorts_mp4, dst_shorts)
        out_files["video_shorts"] = dst_shorts

    thumbs = _create_thumbnails(scene_data, pack_dir, storyboard_png=storyboard_png, hook_text=raw_title)
    out_files.update(thumbs)

    meta_txt = generate_youtube_metadata(scene_data, channel=channel, title=raw_title)
    meta_path = os.path.join(pack_dir, "METADATA_YOUTUBE.txt")
    with open(meta_path, "w", encoding="utf-8") as f:
        f.write(meta_txt)
    out_files["metadata_txt"] = meta_path
    return out_files
