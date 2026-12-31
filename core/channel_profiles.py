# -*- coding: utf-8 -*-
"""
core/channel_profiles.py — Router Multi-Channel & Mode Konten
===============================================================
Menyimpan profil preset per channel (sociopia, GarisPetaID, MotivatebyM, SoundifyHQ)
untuk mode `documentary` maupun `non_documentary`.
"""
from __future__ import annotations

import copy
from dataclasses import asdict, dataclass
from typing import Any, Dict, Optional


@dataclass(frozen=True)
class ChannelProfile:
    name: str
    mode: str                 # "documentary" | "non_documentary"
    style: str                # v4_presets / archetype
    aspect: str               # "16:9" | "9:16" | "1:1"
    bgm: str
    font_family: str
    clip_pacing: float        # rata-rata durasi klip B-roll (detik)
    broll_mode: str = "archival_pip"   # "archival_pip" | "crt_monitor" | "full_bleed_dim"
    lumetri_preset: str = "warm_golden"
    accent: str = "#F59E0B"
    dim_alpha: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


CHANNEL_PROFILES: Dict[str, ChannelProfile] = {
    "sociopia": ChannelProfile(
        name="sociopia",
        mode="documentary",
        style="vox",
        aspect="16:9",
        bgm="assets/bgm/investigative_tension.wav",
        font_family="Inter",
        clip_pacing=6.0,
        broll_mode="archival_pip",
        lumetri_preset="cold",
        accent="#38BDF8",
        dim_alpha=0.0,
    ),
    "garispetaid": ChannelProfile(
        name="GarisPetaID",
        mode="documentary",
        style="johnny_harris",
        aspect="16:9",
        bgm="assets/bgm/geopolitics_ambient.wav",
        font_family="PlayfairDisplay",
        clip_pacing=6.5,
        broll_mode="archival_pip",
        lumetri_preset="warm_golden",
        accent="#F59E0B",
        dim_alpha=0.0,
    ),
    "motivatebym": ChannelProfile(
        name="MotivatebyM",
        mode="non_documentary",
        style="cinematic_broll",
        aspect="9:16",
        bgm="assets/bgm/historical_piano.wav",
        font_family="Montserrat",
        clip_pacing=4.5,
        broll_mode="full_bleed_dim",
        lumetri_preset="moody_warm",
        accent="#FBBF24",
        dim_alpha=0.50,
    ),
    "soundifyhq": ChannelProfile(
        name="SoundifyHQ",
        mode="non_documentary",
        style="kinetic_minimal",
        aspect="16:9",
        bgm="assets/bgm/tech_minimal.wav",
        font_family="JetBrainsMono",
        clip_pacing=4.0,
        broll_mode="full_bleed_dim",
        lumetri_preset="teal_orange",
        accent="#22D3EE",
        dim_alpha=0.48,
    ),
}


def get_channel_profile(channel_name: Optional[str]) -> ChannelProfile:
    if not channel_name:
        return CHANNEL_PROFILES["garispetaid"]
    key = str(channel_name).strip().lower().replace(" ", "")
    if key in CHANNEL_PROFILES:
        return CHANNEL_PROFILES[key]
    return CHANNEL_PROFILES["garispetaid"]


def list_channel_profiles() -> Dict[str, Dict[str, Any]]:
    return {prof.name: prof.to_dict() for prof in CHANNEL_PROFILES.values()}


def apply_channel_profile(scene_data: Dict[str, Any], channel_name: Optional[str]) -> Dict[str, Any]:
    if not isinstance(scene_data, dict) or not channel_name:
        return scene_data
    prof = get_channel_profile(channel_name)
    out = copy.deepcopy(scene_data)
    meta = out.setdefault("meta", {})
    meta["channel"] = prof.name
    meta.setdefault("mode", prof.mode)
    meta.setdefault("style", prof.style)
    meta.setdefault("aspect", prof.aspect)
    if not meta.get("bgm"):
        meta["bgm"] = prof.bgm
    meta.setdefault("font_heading", prof.font_family)
    meta.setdefault("clip_pacing", prof.clip_pacing)
    return out
