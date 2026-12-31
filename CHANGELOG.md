# Changelog

## v3.5.0 (2026-12-31) — DocuPress Public Open-Source Release & Unified Studio Integration

Renamed publicly from **Engine Chronicle** to **DocuPress** (wwerrss/docupress).

**2026 Public Dedication:** Unified release combining the `ENGINE_V3` core (CinemaMap V10 3D Relief + GPU T4 compositor), the `ENGINE_V3.1 / v3.4` 8-Agent Studio orchestration layer, EffectCraft HD Native & NLE exporters, Light Media Curator, and clean lightweight assets — released publicly under the MIT License for creators, educators, journalists, and students worldwide.

### Added
- **Multi-Agent Studio Orchestrator (`agents/studio_orchestrator.py`):** 8-role end-to-end documentary workflow (Research, Voiceover/Mastering, Timestamp Alignment, Asset Curation, Scene Direction, QA Inspection, NLE/EffectCraft Export, GPU Render & Publish Pack) with optional env-configured bridge & Telegram delivery.
- **EffectCraft Native & Bridge Exporters (`export/effectcraft_exporter.py`, `export/effectcraft_hd_builder.py`):** Generates FCPXML, Premiere XML, ExtendScript (`.jsx`), MCP command batches, and standalone HD `.ecproj` packages with word-level gold-highlighted subtitles.
- **Light Media Curator (`media/light_media_curator.py`):** Zero-API-key archival image curator (Wikimedia Commons, Library of Congress, Wikipedia EN/ID, Openverse) with strict keyword relevance scoring, watermark blacklist, and cross-scene deduplication.
- **Asset Generator (`assets/generate_assets.py`):** Restored procedural generator for SFX, BGM loops, and textures alongside clean bundled assets (fonts, icons, textures, audio, Natural Earth GeoJSON).
- **Open-Source Standards & CI:** Added `LICENSE` (MIT), `SECURITY.md`, `CONTRIBUTING.md`, `.env.example`, GitHub Actions CI (`.github/workflows/ci.yml`), and `tests/test_studio_v35.py`.

### Fixed
- **`cli.py` `--use-cache`:** Fixed stale import referencing the removed `export.scene_cache_renderer` module; now cleanly routes to `export.act_renderer.render_acts_resumable()`.
- **Public Privacy & Sanitization:** Removed hardcoded personal bot handles and editor-specific wording from `agents/studio_orchestrator.py` and `export/effectcraft_hd_builder.py`; changed default `work_dir` to `studio_runs/project`.

### Removed
- **All demo, sample, and cached artifacts:** Removed `assets/demo/`, `assets/test_evidence/`, `assets/earth/dem_cache/` (677 MB cache — now gitignored and fetched on demand), `batas_contoh.geojson`, `scene_contoh.json`, `test_v8_universal.json`, `test_v9.json`, `runtime_config.json`, and `plugins/_example_stickynote.py`.
- **Legacy duplicate modules** superseded in v3.0: `smart_auto_director.py`, `maps/globe_engine.py`, `plugins/natgeo_cartography.py`, `plugins/cinema_postfx.py`, `plugins/maps_3d.py`, `docu_studio.py`, `export/scene_cache_renderer.py`.

---

## v3.0.0 — Precision 3D Relief Documentary Map Engine (CinemaMap V10)
- Added `maps/relief_3d_engine.py` (GPU PyTorch CUDA 3D Relief Map Engine with offline Natural Earth fallback).
- Added `core/style_bible.py`, `core/gpu_compositor.py`, `core/qa_inspector.py`, `export/act_renderer.py`, `plugins/document_scanner_fx.py`, `plugins/investigative_data_fx.py`, and `audio/viral_doc_audio.py`.
- Upgraded `postfx_transitions.py` with 7 cinematic transitions (`crossfade`, `dip_to_black`, `wipe`, `zoom_through`, `whip_pan`, `slide_push`, `ink_wipe`).

## v2.2.1 — Hardening
- Fixed `--no-audio` handling and added explicit `bt709` color metadata in `cli.py`.
- Upgraded resumable act rendering with local-SSD concat + single-pass AAC `192k 48kHz +faststart` muxing.
- Clamped `docScan` zoom/pan bounds, fixed 4-digit year formatting in `statCounter`, and upgraded mobile readability typography.
