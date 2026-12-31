# Contributing to Engine Chronicle

Thank you for helping improve **Engine Chronicle** — an open-source gift dedicated to journalists, educators, students, and documentary creators in 2026!

## How to Contribute

1. Fork the repository and create a topic branch (`feat/...` or `fix/...`).
2. Keep changes focused, clean, and well-tested.
3. Never commit secrets, API keys, `.env` files, rendered `.mp4` videos, demo assets, or `assets/earth/dem_cache/` tiles.
4. Run verification locally before opening a PR:
   ```bash
   python -m compileall -q .
   pytest -q
   ```
5. Open a Pull Request describing what changed and why.

## Code Conventions

- Python 3.10+ (CI runs on Python 3.12 with FFmpeg).
- Prefer offline-safe unit tests (mock network requests; use `allow_online=False` for map tests).
- Keep all optional integrations gated cleanly behind environment variables so standalone mode stays zero-config.
