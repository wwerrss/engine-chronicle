from __future__ import annotations
# -*- coding: utf-8 -*-
"""
export/nle_exporter.py — NLE Timeline Export: FCPXML & Premiere XML
====================================================================
Ekspor timeline scene.json ke format yang dapat dibuka di:
  • Final Cut Pro X (FCPXML 1.9)
  • Adobe Premiere Pro (via EDL-XML / XML Exchange)

Penggunaan:
    from export.nle_exporter import export_fcpxml, export_premiere_xml

    export_fcpxml(scene_doc, stems_dir="stems/", out_path="timeline.fcpxml")
    export_premiere_xml(scene_doc, stems_dir="stems/", out_path="timeline.xml")

Catatan: file video per-adegan harus tersedia di output/<slug>/scenes/scene_NNN.mp4
         (dihasilkan oleh scene_cache_renderer.py). Jika tidak ada, slot diisi
         sebagai "clip berwarna" (offline clip marker) agar timeline tetap valid.
"""

import math
import os
import re
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional
from xml.dom import minidom


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _slug(text: str) -> str:
    return re.sub(r"[^\w\-]", "_", str(text))


def _frames(sec: float, fps: int) -> int:
    return max(0, int(math.floor(float(sec) * float(fps))))


def _tc(sec: float, fps: int) -> str:
    """Timecode HH:MM:SS:FF (non-drop-frame)."""
    total_f = _frames(sec, fps)
    ff = total_f % fps
    total_s = total_f // fps
    ss = total_s % 60
    mm = (total_s // 60) % 60
    hh = total_s // 3600
    return f"{hh:02d}:{mm:02d}:{ss:02d}:{ff:02d}"


def _rational(sec: float, fps: int) -> str:
    """Frame-exact rational timecode untuk FCPXML, e.g. '900/30s'."""
    frames = _frames(sec, fps)
    return f"{frames * 1}/{fps}s"  # FCPXML asset-clip form: Nframes/fps seconds


def _prettify(elem: ET.Element) -> str:
    raw = ET.tostring(elem, encoding="unicode")
    reparsed = minidom.parseString(raw)
    return reparsed.toprettyxml(indent="  ", encoding=None)


# ---------------------------------------------------------------------------
# FCPXML 1.9 export
# ---------------------------------------------------------------------------

def export_fcpxml(
    scene_doc: Dict[str, Any],
    stems_dir: str = "stems/",
    out_path: str = "timeline.fcpxml",
    scenes_dir: str = "output/scenes/",
) -> str:
    """
    Ekspor scene.json ke FCPXML 1.9 (Final Cut Pro X).

    Setiap adegan menjadi satu AssetClip di sequence utama. Stem audio (VO,
    BGM, SFX) dipasang sebagai track audio terpisah.

    Returns path file yang ditulis.
    """
    meta = scene_doc.get("meta", {})
    fps = int(meta.get("fps", 30))
    W = int(meta.get("width", 1920))
    H = int(meta.get("height", 1080))
    title = str(meta.get("title", meta.get("out", "Documentary")))
    scenes = scene_doc.get("scenes", [])
    if not scenes:
        scenes = [{}]

    # Hitung total durasi
    total_dur = max(
        [float(s.get("end", float(s.get("start", 0.0)) + 5.0)) for s in scenes] + [5.0]
    )

    # Pastikan folder output tersedia
    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)

    # Root
    root = ET.Element("fcpxml", version="1.9")

    # Resources
    resources = ET.SubElement(root, "resources")
    fmt_id = "r1"
    ET.SubElement(resources, "format",
                  id=fmt_id,
                  name=f"FFVideoFormat{H}p{fps}",
                  frameDuration=f"1/{fps}s",
                  width=str(W),
                  height=str(H),
                  colorSpace="1-1-1 (Rec. 709)")

    # Register asset per scene + audio stems
    asset_ids = {}
    for idx, sc in enumerate(scenes):
        sc_start = float(sc.get("start", 0.0))
        sc_end = float(sc.get("end", sc_start + 5.0))
        sc_dur = max(0.1, sc_end - sc_start)
        vid_path = os.path.abspath(os.path.join(scenes_dir, f"scene_{idx:03d}.mp4"))
        exists = os.path.isfile(vid_path)
        a_id = f"r_sc{idx}"
        asset_ids[idx] = a_id
        asset = ET.SubElement(resources, "asset",
                               id=a_id,
                               name=f"scene_{idx:03d}",
                               start="0s",
                               duration=_rational(sc_dur, fps),
                               hasVideo="1",
                               hasAudio="0",
                               format=fmt_id)
        if exists:
            ET.SubElement(asset, "media-rep",
                           kind="original-media",
                           src=f"file://{vid_path.replace(os.sep, '/')}")
        # Offline clip marker untuk adegan yang belum dirender
        else:
            asset.set("offline", "1")

    # Stem audio assets
    stem_names = ["VO", "BGM_ducked", "SFX", "MASTER"]
    stem_ids = {}
    for sn in stem_names:
        wav_path = os.path.abspath(os.path.join(stems_dir, f"{sn}.wav"))
        a_id = f"r_stem_{sn}"
        stem_ids[sn] = a_id
        asset = ET.SubElement(resources, "asset",
                               id=a_id,
                               name=sn,
                               start="0s",
                               duration=_rational(total_dur, fps),
                               hasVideo="0",
                               hasAudio="1")
        if os.path.isfile(wav_path):
            ET.SubElement(asset, "media-rep",
                           kind="original-media",
                           src=f"file://{wav_path.replace(os.sep, '/')}")
        else:
            asset.set("offline", "1")

    # Library → Event → Project → Sequence
    library = ET.SubElement(root, "library")
    event = ET.SubElement(library, "event", name=title)
    project = ET.SubElement(event, "project", name=title)
    sequence = ET.SubElement(project, "sequence",
                              format=fmt_id,
                              duration=_rational(total_dur, fps),
                              tcStart="0s",
                              tcFormat="NDF",
                              audioLayout="stereo",
                              audioRate="48k")

    # Spine = video track
    spine = ET.SubElement(sequence, "spine")
    for idx, sc in enumerate(scenes):
        sc_start = float(sc.get("start", 0.0))
        sc_end = float(sc.get("end", sc_start + 5.0))
        sc_dur = max(0.1, sc_end - sc_start)
        sc_label = str(sc.get("label", sc.get("title", f"Scene {idx + 1}")))
        ET.SubElement(spine, "asset-clip",
                       name=sc_label,
                       ref=asset_ids[idx],
                       offset=_rational(sc_start, fps),
                       duration=_rational(sc_dur, fps),
                       start="0s",
                       format=fmt_id)

    # Audio tracks (attached to sequence)
    track_roles = {"VO": "dialogue", "BGM_ducked": "music", "SFX": "effects", "MASTER": "mixed"}
    for sn in stem_names:
        aud_clip = ET.SubElement(sequence, "asset-clip",
                                  name=sn,
                                  ref=stem_ids[sn],
                                  offset="0s",
                                  duration=_rational(total_dur, fps),
                                  start="0s",
                                  audioRole=track_roles.get(sn, "music"))
        aud_clip.set("lane", str(-(stem_names.index(sn) + 1)))  # negative lane = audio-only

    # Tulis file
    xml_str = '<?xml version="1.0" encoding="UTF-8"?>\n'
    xml_str += '<!DOCTYPE fcpxml PUBLIC "-//Apple//DTD FCPXML 1.9//EN" '
    xml_str += '"http://www.apple.com/fr/dtds/fcpxml_1_9.dtd">\n'
    xml_str += ET.tostring(root, encoding="unicode")

    with open(out_path, "w", encoding="utf-8") as f:
        f.write(xml_str)

    return out_path


# ---------------------------------------------------------------------------
# Adobe Premiere Pro XML (via Final Cut Pro 7 XML interchange format)
# ---------------------------------------------------------------------------

def export_premiere_xml(
    scene_doc: Dict[str, Any],
    stems_dir: str = "stems/",
    out_path: str = "timeline.xml",
    scenes_dir: str = "output/scenes/",
) -> str:
    """
    Ekspor scene.json ke FCP7 XML yang dapat diimpor di Adobe Premiere Pro
    via File → Import (atau Media Browser → XML).

    Setiap adegan menjadi satu clipitem di video track V1.
    Stem audio VO/BGM/SFX masing-masing pada track A1/A2/A3.

    Returns path file yang ditulis.
    """
    meta = scene_doc.get("meta", {})
    fps = int(meta.get("fps", 30))
    W = int(meta.get("width", 1920))
    H = int(meta.get("height", 1080))
    title = str(meta.get("title", meta.get("out", "Documentary")))
    scenes = scene_doc.get("scenes", [])
    total_dur = max(
        [float(s.get("end", float(s.get("start", 0.0)) + 5.0)) for s in scenes] + [5.0]
    )

    root = ET.Element("xmeml", version="4")
    seq = ET.SubElement(root, "sequence")
    ET.SubElement(seq, "name").text = title
    ET.SubElement(seq, "duration").text = str(_frames(total_dur, fps))

    rate_el = ET.SubElement(seq, "rate")
    ET.SubElement(rate_el, "timebase").text = str(fps)
    ET.SubElement(rate_el, "ntsc").text = "FALSE"

    # Timecode reference
    tc_el = ET.SubElement(seq, "timecode")
    tc_rate = ET.SubElement(tc_el, "rate")
    ET.SubElement(tc_rate, "timebase").text = str(fps)
    ET.SubElement(tc_rate, "ntsc").text = "FALSE"
    ET.SubElement(tc_el, "string").text = "00:00:00:00"
    ET.SubElement(tc_el, "frame").text = "0"
    ET.SubElement(tc_el, "displayformat").text = "NDF"

    media_el = ET.SubElement(seq, "media")

    # === VIDEO TRACK ===
    vid_el = ET.SubElement(media_el, "video")
    vfmt = ET.SubElement(vid_el, "format")
    vchars = ET.SubElement(vfmt, "samplecharacteristics")
    ET.SubElement(vchars, "width").text = str(W)
    ET.SubElement(vchars, "height").text = str(H)
    ET.SubElement(vchars, "anamorphic").text = "FALSE"
    ET.SubElement(vchars, "pixelaspectratio").text = "square"
    ET.SubElement(vchars, "fielddominance").text = "none"
    vrate = ET.SubElement(vchars, "rate")
    ET.SubElement(vrate, "timebase").text = str(fps)
    ET.SubElement(vrate, "ntsc").text = "FALSE"

    vtrack = ET.SubElement(vid_el, "track")
    for idx, sc in enumerate(scenes):
        sc_start = float(sc.get("start", 0.0))
        sc_end = float(sc.get("end", sc_start + 5.0))
        sc_dur = max(0.1, sc_end - sc_start)
        sc_label = str(sc.get("label", sc.get("title", f"Scene {idx + 1}")))
        vid_path = os.path.abspath(os.path.join(scenes_dir, f"scene_{idx:03d}.mp4"))

        ci = ET.SubElement(vtrack, "clipitem", id=f"clipitem_v_{idx}")
        ET.SubElement(ci, "name").text = sc_label
        ET.SubElement(ci, "enabled").text = "TRUE"
        ET.SubElement(ci, "duration").text = str(_frames(sc_dur, fps))
        ci_rate = ET.SubElement(ci, "rate")
        ET.SubElement(ci_rate, "timebase").text = str(fps)
        ET.SubElement(ci_rate, "ntsc").text = "FALSE"
        ET.SubElement(ci, "start").text = str(_frames(sc_start, fps))
        ET.SubElement(ci, "end").text = str(_frames(sc_end, fps))
        ET.SubElement(ci, "in").text = "0"
        ET.SubElement(ci, "out").text = str(_frames(sc_dur, fps))

        file_el = ET.SubElement(ci, "file", id=f"file_v_{idx}")
        ET.SubElement(file_el, "name").text = f"scene_{idx:03d}.mp4"
        if os.path.isfile(vid_path):
            ET.SubElement(file_el, "pathurl").text = \
                f"file://localhost{vid_path.replace(os.sep, '/')}"

    # === AUDIO TRACKS ===
    aud_el = ET.SubElement(media_el, "audio")
    afmt = ET.SubElement(aud_el, "format")
    achars = ET.SubElement(afmt, "samplecharacteristics")
    ET.SubElement(achars, "depth").text = "16"
    ET.SubElement(achars, "samplerate").text = "48000"

    stem_map = [("VO", "A1"), ("BGM_ducked", "A2"), ("SFX", "A3"), ("MASTER", "A4")]
    for sn, track_name in stem_map:
        wav_path = os.path.abspath(os.path.join(stems_dir, f"{sn}.wav"))
        atrack = ET.SubElement(aud_el, "track")
        ci = ET.SubElement(atrack, "clipitem", id=f"clipitem_a_{sn}")
        ET.SubElement(ci, "name").text = sn
        ET.SubElement(ci, "enabled").text = "TRUE"
        ET.SubElement(ci, "duration").text = str(_frames(total_dur, fps))
        ci_rate = ET.SubElement(ci, "rate")
        ET.SubElement(ci_rate, "timebase").text = str(fps)
        ET.SubElement(ci_rate, "ntsc").text = "FALSE"
        ET.SubElement(ci, "start").text = "0"
        ET.SubElement(ci, "end").text = str(_frames(total_dur, fps))
        ET.SubElement(ci, "in").text = "0"
        ET.SubElement(ci, "out").text = str(_frames(total_dur, fps))
        file_el = ET.SubElement(ci, "file", id=f"file_a_{sn}")
        ET.SubElement(file_el, "name").text = f"{sn}.wav"
        if os.path.isfile(wav_path):
            ET.SubElement(file_el, "pathurl").text = \
                f"file://localhost{wav_path.replace(os.sep, '/')}"
        ET.SubElement(ci, "trackindex").text = track_name

    # Tulis file
    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    xml_str = '<?xml version="1.0" encoding="UTF-8"?>\n'
    xml_str += '<!DOCTYPE xmeml>\n'
    xml_str += ET.tostring(root, encoding="unicode")

    with open(out_path, "w", encoding="utf-8") as f:
        f.write(xml_str)

    return out_path
