# Engine Chronicle

[![CI](https://github.com/wwerrss/engine-chronicle/actions/workflows/ci.yml/badge.svg)](https://github.com/wwerrss/engine-chronicle/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB.svg)](requirements.txt)

**Open-source automated documentary & investigative video production engine in Python — GPU 3D relief maps, document scanning, motion graphics, broadcast audio mastering, NLE/EffectCraft export, and an 8-agent studio orchestrator.**

> **2026 Public Open-Source Dedication:** Built and released freely under the MIT License for journalists, educators, researchers, students, and independent creators everywhere.
>
> *Dedikasi terbuka 2026 oleh [Wwerrss](https://github.com/wwerrss) untuk masyarakat luas — gratis dipakai, dipelajari, dan dikembangkan bersama.*

---

## Highlights (v3.5.0)

- **CinemaMap V10 — 3D Relief Map Engine (`maps/relief_3d_engine.py`):**
  GPU-accelerated (PyTorch CUDA) 3D terrain raycasting, mountain cast shadows, Parallax Occlusion Mapping, animated glowing rivers & highway routes, volumetric clouds/lightning, and Natural Earth 50m coastlines — with **offline fallback** using bundled `assets/earth/` data.
- **Investigative Visual Suite (`plugins/` — 24 plugins, 120+ elements):**
  - `docScan` (`plugins/document_scanner_fx.py`): real document scan viewer with sub-pixel zoom/pan, animated highlighter sweeps, redaction reveals, and safe-zone source cards.
  - `actorGraph` & `dataTable` (`plugins/investigative_data_fx.py`): institutional relationship graphs and animated data tables.
  - Editorial & documentary packs: `vox_netflix_fx`, `johnny_harris_map`, `vintage_dossier_fx`, `tactile_desk_fx`, `evidence_board_v6`, `motion_bro_fx`, `vehicle_vfx_v4`, `youtube_broll_stylizer`, and more.
- **GPU Compositing & Style Bible (`core/gpu_compositor.py`, `core/style_bible.py`):**
  Consistent themes (`investigative_arctic`, `editorial_slate`, `archival_desk`, `blueprint_dark`), Ken Burns GPU warp, ACES-style grading, and 7 cinematic transitions (`crossfade`, `dip_to_black`, `wipe`, `zoom_through`, `whip_pan`, `slide_push`, `ink_wipe`).
- **Broadcast Audio Mastering (`audio/`):**
  ITU-R BS.1770 LUFS loudness normalization, sidechain auto-ducking, true-peak limiting (`-1.0 dBTP`), voice mastering chain, procedural SFX & BGM loops (`assets/generate_assets.py`).
- **Resumable Act Renderer & QA (`export/act_renderer.py`, `core/qa_inspector.py`):**
  Per-act local-SSD rendering with atomic checkpointing, `ffprobe` validation, single-pass `bt709` + AAC `192k 48kHz +faststart` muxing, and automated scene QA checks.
- **8-Agent Studio Orchestrator (`agents/studio_orchestrator.py`):**
  End-to-end orchestration (Research → Voiceover → Beat Alignment → Asset Curation → Direction → QA → NLE/EffectCraft Export → Render & Publish Pack). Runs standalone or with optional env-configured webhooks/Telegram delivery.
- **Zero-API-Key Media Curator (`media/light_media_curator.py`):**
  Pulls high-resolution archival images from Wikimedia Commons, Library of Congress, Wikipedia (EN/ID), and Openverse with strict keyword relevance filtering and cross-scene deduplication.
- **NLE & EffectCraft Native Export (`export/`):**
  Exports FCPXML, Premiere XML, ExtendScript (`.jsx`), MCP command batches, and standalone HD `.ecproj` packages with word-level highlighted subtitles.

---

## Clean Repository Structure

```text
engine-chronicle/
├── render.py                   # Main CLI entry point
├── cli.py                      # Pipeline runner, FFmpeg pipe, resumable --use-cache
├── renderer.py                 # Core frame renderer, GeoJSON World & plugin registry
├── assets.py                   # LRU AssetManager (fonts, textures, images)
├── easing.py                   # 21 easing functions + spring/bezier curves
├── postfx_transitions.py       # 7 cinematic scene transitions & post-FX
├── audio_engine.py             # Audio synthesis, spatial panning & muxing
├── auto_media_fetcher.py       # Offline-capable asset waterfall resolver
├── colab_setup.py              # Google Colab T4 environment bootstrapper
├── agents/                     # 8-agent studio orchestrator (v3.5.0)
├── audio/                      # BS.1770 mixer, voice mastering, foley, viral doc audio
├── compositing/                # Blend modes, color engine, post-FX engine
├── core/                       # Style bible, GPU compositor, QA, validator, director
├── export/                     # Resumable acts, NLE XML, EffectCraft HD, Shorts, packs
├── graphics/                   # Typography & caption engines
├── maps/                       # CinemaMap V10 3D relief, globe, routes, geo resolver
├── media/                      # Light archival curator & YouTube hybrid fetcher
├── plugins/                    # 24 modular visual element plugins
├── video/                      # Persistent video stream decoder (PyAV / FFmpeg)
├── assets/                     # Clean bundled fonts, icons, textures, SFX, BGM, Earth
│   └── generate_assets.py      # Procedural regenerator for SFX/BGM/textures
└── tests/                      # Automated offline verification suite (pytest)
```

> **Note:** All demo/sample files and the 677 MB `assets/earth/dem_cache/` elevation cache are excluded from the repository to keep cloning fast and clean. Terrain tiles are fetched/cached automatically when online mode is enabled (`allow_online=True`), and bundled `assets/earth/` files provide instant offline fallback.

---

## Quick Start

### 1. Install Dependencies

Requires **Python 3.10+** and **FFmpeg** on `PATH`.

```bash
git clone https://github.com/wwerrss/engine-chronicle.git
cd engine-chronicle
pip install -r requirements.txt
```

For the **3D Relief Map Engine (`CinemaMap V10`)**, also install PyTorch (CPU or CUDA — e.g. GPU Tesla T4 on Google Colab):

```bash
# CPU-only
pip install --index-url https://download.pytorch.org/whl/cpu torch
# Or CUDA (recommended for fast 1080p/1440p rendering)
pip install torch
```

### 2. Render a Scene JSON

```bash
# Full HD render (auto-detects h264_nvenc or libx264)
python render.py --scene path/to/scene.json --out output.mp4

# Resumable per-scene rendering with checkpoints (uses export/act_renderer.py)
python render.py --scene path/to/scene.json --out output.mp4 --use-cache

# Fast preview frame
python render.py --scene path/to/scene.json --preview 2.5 --out preview_dir

# Export storyboard or NLE timeline
python render.py --scene path/to/scene.json --storyboard board.jpg
python render.py --scene path/to/scene.json --export-nle fcpxml
```

### 3. Regenerate Audio/Texture Assets (Optional)

```bash
python assets/generate_assets.py
```

### 4. Run Tests

```bash
python -m compileall -q .
pytest -v
```

### 5. Optional Environment Variables

Copy `.env.example` to `.env` only if you want to connect an external studio bridge or Telegram delivery bot. Core rendering and curation work with **zero API keys**.

---

## Documentation

- [ENGINE.md](ENGINE.md) — Schema reference, visual themes, `docScan`, `actorGraph`, `dataTable`, GPU notes.
- [CHANGELOG.md](CHANGELOG.md) — Version history from v2.2.1 through v3.5.0.
- [SECURITY.md](SECURITY.md) — Security model & private vulnerability reporting.
- [CONTRIBUTING.md](CONTRIBUTING.md) — How to contribute cleanly.

---

## License

Released under the [MIT License](LICENSE) — Copyright (c) 2026 Wwerrss.
