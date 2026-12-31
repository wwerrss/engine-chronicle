# -*- coding: utf-8 -*-
"""Verification tests for Engine Chronicle v3.5.0 (integrated studio, hygiene, and CLI fixes)."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def test_no_demo_or_sample_artifacts_remain():
    forbidden = [
        "assets/demo",
        "assets/test_evidence",
        "batas_contoh.geojson",
        "scene_contoh.json",
        "test_v8_universal.json",
        "test_v9.json",
        "runtime_config.json",
        "plugins/_example_stickynote.py",
    ]
    for rel in forbidden:
        assert not os.path.exists(os.path.join(ROOT, rel)), f"Demo/legacy artifact still present: {rel}"
    dem_cache = os.path.join(ROOT, "assets/earth/dem_cache")
    if os.path.isdir(dem_cache):
        assert os.listdir(dem_cache) == [], "dem_cache must not contain committed tiles"


def test_cli_routes_use_cache_to_act_renderer():
    with open(os.path.join(ROOT, "cli.py"), "r", encoding="utf-8") as fh:
        src = fh.read()
    assert "scene_cache_renderer" not in src
    assert "from export.act_renderer import render_acts_resumable" in src


def test_studio_orchestrator_standalone_and_sanitized():
    from agents.studio_orchestrator import (
        AGENT_ROSTER,
        StudioBridge,
        StudioOrchestrator,
        StudioProjectConfig,
    )

    assert len(AGENT_ROSTER) == 8
    cfg = StudioProjectConfig(topic="Test Topic")
    assert "demo" not in cfg.work_dir.lower()

    bridge = StudioBridge(worker_url="", studio_token="")
    assert bridge.fetch_pending_projects() == []
    assert bridge.fetch_latest_editing_project() is None

    orch = StudioOrchestrator(bridge=bridge)
    assert orch is not None

    with open(os.path.join(ROOT, "agents", "studio_orchestrator.py"), "r", encoding="utf-8") as fh:
        src = fh.read()
    assert "najia" not in src.lower()


def test_effectcraft_exporters_generate_valid_outputs():
    from export.effectcraft_exporter import build_effectcraft_command_batch, build_effectcraft_jsx
    from export.effectcraft_hd_builder import build_word_timings_from_beats, group_word_subtitles

    doc = {
        "meta": {"title": "Arctic Cable", "width": 1920, "height": 1080, "fps": 30},
        "scenes": [
            {
                "start": 0.0,
                "end": 4.0,
                "bg": "editorial_slate",
                "chapterCard": [{"title": "Chapter One"}],
            }
        ],
    }
    jsx = build_effectcraft_jsx(doc)
    assert "addComp" in jsx
    assert "Arctic Cable" in jsx

    batch = build_effectcraft_command_batch(doc)
    assert isinstance(batch, list) and len(batch) > 0

    timings = build_word_timings_from_beats([{"start": 0.0, "end": 2.0, "text": "Subsea fiber routes matter"}])
    assert len(timings) == 4
    groups = group_word_subtitles(timings, max_words=2)
    assert len(groups) == 2


def test_light_media_curator_relevance_and_junk_filter():
    from media.light_media_curator import _relevance_score

    assert _relevance_score("Strait of Malacca shipping", "Aerial view of Strait of Malacca cargo shipping lane") >= 0.5
    assert _relevance_score("Strait of Malacca shipping", "shutterstock watermark logo icon") == 0.0
    assert _relevance_score("Arctic icebreaker", "unrelated laboratory spray dryer photo") == 0.0
