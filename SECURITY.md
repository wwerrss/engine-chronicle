# Security Policy

## Supported Versions

| Version | Supported |
|---|---|
| `3.5.x` | Yes |
| `< 3.5` | No (upgrade to `main` / `v3.5.0`) |

## Security & Privacy Design

- **Zero hardcoded secrets:** Optional bridge, Telegram, and stock-media credentials are read solely from environment variables (see `.env.example`).
- **Offline-first rendering:** All core rendering, 3D relief fallback maps, audio mastering, QA inspection, and exports operate locally without requiring external API keys.
- **No bundled personal/demo artifacts:** Sample/demo files and personal identifiers have been removed from the public repository.
- **Safe media curation:** `media/light_media_curator.py` filters out watermarks and unrelated low-relevance results before saving any asset.

## Reporting a Vulnerability

Please do **not** open a public issue for security vulnerabilities.
Report privately via GitHub Security Advisories:
<https://github.com/wwerrss/engine-chronicle/security/advisories/new>
