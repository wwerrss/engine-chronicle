#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""render.py - Facade kompatibilitas mundur (easing.py, assets.py, renderer.py, cli.py)."""
from __future__ import annotations

import logging
import os as _os
import sys as _sys
logger = logging.getLogger(__name__)

_BASE_DIR = _os.path.dirname(_os.path.abspath(__file__))
if _BASE_DIR not in _sys.path:
    _sys.path.insert(0, _BASE_DIR)

if __name__ in ("__main__", "__mp_main__"):
    _sys.modules.setdefault("render", _sys.modules[__name__])

from easing import *  # noqa: F401,F403
from assets import *  # noqa: F401,F403
from renderer import *  # noqa: F401,F403
from cli import *  # noqa: F401,F403

if __name__ == "__main__":
    main()

try:
    from video.video_decoder import shutdown_decoders as _sd_cleanup
    import atexit as _atexit_r
    _atexit_r.register(_sd_cleanup)
except Exception as _exc:
    logger.warning("[module_init] gagal memuat modul opsional (video.video_decoder, atexit): %s", _exc)
