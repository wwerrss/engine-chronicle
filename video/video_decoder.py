from __future__ import annotations
import logging

import os
import atexit
import shutil
import threading
import subprocess
from collections import OrderedDict
from typing import Dict, Optional, Tuple

import numpy as np
from PIL import Image
logger = logging.getLogger(__name__)

try:
    import av
    HAS_PYAV = True
except Exception as _exc:
    logger.warning("[module_init] gagal memuat modul opsional (av): %s", _exc)
    av = None
    HAS_PYAV = False


_CONFIG = {
    "proxy_mode": False,
    "proxy_scale": 0.5,
    "cache_budget_mb": 256.0,
    "preload_ahead": 10,
    "sequential_step_limit": 24,
}

_REGISTRY_LOCK = threading.Lock()
_DECODERS: Dict[Tuple[int, str, int, int], "PersistentVideoStream"] = {}


def configure_decoder(
    proxy_mode: Optional[bool] = None,
    proxy_scale: Optional[float] = None,
    cache_budget_mb: Optional[float] = None,
    preload_ahead: Optional[int] = None,
    sequential_step_limit: Optional[int] = None,
) -> None:
    if proxy_mode is not None:
        _CONFIG["proxy_mode"] = bool(proxy_mode)
    if proxy_scale is not None:
        _CONFIG["proxy_scale"] = max(0.15, min(1.0, float(proxy_scale)))
    if cache_budget_mb is not None:
        _CONFIG["cache_budget_mb"] = max(32.0, float(cache_budget_mb))
    if preload_ahead is not None:
        _CONFIG["preload_ahead"] = max(0, int(preload_ahead))
    if sequential_step_limit is not None:
        _CONFIG["sequential_step_limit"] = max(1, int(sequential_step_limit))


def set_proxy_mode(enabled: bool, scale: float = 0.5) -> None:
    configure_decoder(proxy_mode=enabled, proxy_scale=scale)


class SmartFrameCache:
    """LRU cache berbasis anggaran byte aktual."""

    def __init__(self, max_bytes: int):
        self.max_bytes = max(8 * 1024 * 1024, int(max_bytes))
        self.current_bytes = 0
        self._store: OrderedDict[int, Tuple[Image.Image, int]] = OrderedDict()
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    def has(self, frame_idx: int) -> bool:
        with self._lock:
            return frame_idx in self._store

    def get(self, frame_idx: int) -> Optional[Image.Image]:
        with self._lock:
            item = self._store.get(frame_idx)
            if item is None:
                self.misses += 1
                return None
            self._store.move_to_end(frame_idx)
            self.hits += 1
            return item[0]

    def put(self, frame_idx: int, img: Image.Image) -> None:
        channels = 4 if img.mode == "RGBA" else 3
        size_bytes = img.width * img.height * channels
        with self._lock:
            if frame_idx in self._store:
                _, old_size = self._store.pop(frame_idx)
                self.current_bytes -= old_size

            while self._store and (self.current_bytes + size_bytes > self.max_bytes):
                _, (_, evicted_size) = self._store.popitem(last=False)
                self.current_bytes -= evicted_size

            self._store[frame_idx] = (img, size_bytes)
            self.current_bytes += size_bytes

    def clear(self) -> None:
        with self._lock:
            self._store.clear()
            self.current_bytes = 0


class PersistentVideoStream:
    """Decoder video persisten dengan smart seeking, LRU cache, dan EOF-safe preloader."""

    def __init__(self, path: str, out_w: int, out_h: int, cache_bytes: int):
        self.path = os.path.abspath(path)
        self.out_w = int(out_w)
        self.out_h = int(out_h)
        self.lock = threading.Lock()
        self.cache = SmartFrameCache(cache_bytes)

        self.fps = 30.0
        self.duration = 0.0
        self.total_frames = 0
        self.current_frame_idx = -1
        self._eof_reached = False
        self._last_img: Optional[Image.Image] = None

        self.backend = "pyav" if HAS_PYAV else "ffmpeg_pipe"
        self._container = None
        self._stream = None
        self._frame_iter = None
        self._proc: Optional[subprocess.Popen] = None

        self._preload_target_until = -1
        self._preload_event = threading.Event()
        self._closed = False

        self._open_backend(start_sec=0.0)

        self._preloader_thread = threading.Thread(
            target=self._preload_worker,
            name=f"VideoPreloader-{os.path.basename(self.path)}",
            daemon=True,
        )
        self._preloader_thread.start()

    def _open_backend(self, start_sec: float = 0.0) -> None:
        self._eof_reached = False
        if self.backend == "pyav":
            self._open_pyav(start_sec)
        else:
            self._open_ffmpeg_pipe(start_sec)

    def _open_pyav(self, start_sec: float = 0.0) -> None:
        self._close_backend()
        self._container = av.open(self.path)
        self._stream = self._container.streams.video[0]
        self._stream.thread_type = "AUTO"

        if self._stream.average_rate:
            self.fps = float(self._stream.average_rate)
        elif self._stream.base_rate:
            self.fps = float(self._stream.base_rate)
        else:
            self.fps = 30.0

        if self._stream.duration and self._stream.time_base:
            self.duration = float(self._stream.duration * self._stream.time_base)
        elif self._container.duration:
            self.duration = float(self._container.duration / av.time_base)
        else:
            self.duration = 0.0

        self.total_frames = max(1, int(round(self.duration * self.fps))) if self.duration > 0 else 0
        self.current_frame_idx = -1

        if start_sec > 0.0:
            self._seek_pyav(start_sec)
        else:
            self._frame_iter = self._container.decode(self._stream)

    def _seek_pyav(self, target_sec: float) -> None:
        if self._container is None or self._stream is None:
            self._open_pyav(target_sec)
            return
        self._eof_reached = False
        pts = int(max(0.0, target_sec) / float(self._stream.time_base))
        self._container.seek(pts, stream=self._stream, backward=True, any_frame=False)
        self._frame_iter = self._container.decode(self._stream)
        self.current_frame_idx = -1

    def _read_next_pyav(self) -> Optional[Image.Image]:
        if self._frame_iter is None:
            return None
        try:
            frame = next(self._frame_iter)
            if frame.pts is not None and self._stream.time_base is not None:
                pts_sec = float(frame.pts * self._stream.time_base)
                self.current_frame_idx = max(0, int(round(pts_sec * self.fps)))
            else:
                self.current_frame_idx += 1

            rgb_arr = frame.to_ndarray(
                format="rgb24",
                width=self.out_w,
                height=self.out_h,
            )
            img = Image.fromarray(rgb_arr)
            self._last_img = img
            self.cache.put(self.current_frame_idx, img)
            return img
        except StopIteration as _exc:
            logger.warning("[PersistentVideoStream._read_next_pyav] gagal menjalankan next(): %s", _exc)
            self._eof_reached = True
            return None

    def _probe_ffmpeg_meta(self) -> None:
        if self.duration > 0:
            return
        ffprobe = shutil.which("ffprobe")
        if not ffprobe:
            return
        cmd = [
            ffprobe, "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=r_frame_rate,duration:format=duration",
            "-of", "default=noprint_wrappers=1",
            self.path,
        ]
        try:
            out = subprocess.check_output(cmd, text=True, stderr=subprocess.DEVNULL)
            for line in out.splitlines():
                if line.startswith("r_frame_rate=") and "/" in line:
                    num, den = line.split("=", 1)[1].split("/")
                    if float(den) > 0:
                        self.fps = float(num) / float(den)
                elif line.startswith("duration="):
                    val = line.split("=", 1)[1]
                    if val != "N/A":
                        self.duration = max(self.duration, float(val))
            if self.duration > 0:
                self.total_frames = max(1, int(round(self.duration * self.fps)))
        except Exception as _exc:
            logger.warning("[PersistentVideoStream._probe_ffmpeg_meta] gagal menjalankan/menghentikan subproses: %s", _exc)
            pass

    def _open_ffmpeg_pipe(self, start_sec: float = 0.0) -> None:
        self._close_backend()
        self._eof_reached = False
        self._probe_ffmpeg_meta()
        ffmpeg_bin = shutil.which("ffmpeg")
        if not ffmpeg_bin:
            try:
                import imageio_ffmpeg
                ffmpeg_bin = imageio_ffmpeg.get_ffmpeg_exe()
            except Exception as _exc:
                logger.warning("[PersistentVideoStream._open_ffmpeg_pipe] gagal memuat modul opsional (imageio_ffmpeg): %s", _exc)
                ffmpeg_bin = "ffmpeg"
        cmd = [ffmpeg_bin, "-hide_banner", "-loglevel", "error"]
        if start_sec > 0.0:
            cmd += ["-ss", f"{start_sec:.4f}"]
        cmd += [
            "-i", self.path,
            "-vf", f"scale={self.out_w}:{self.out_h}",
            "-f", "rawvideo",
            "-pix_fmt", "rgb24",
            "pipe:1",
        ]
        self._proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            bufsize=self.out_w * self.out_h * 3 * 4,
        )
        self.current_frame_idx = int(round(start_sec * self.fps)) - 1

    def _read_next_ffmpeg(self) -> Optional[Image.Image]:
        if self._proc is None or self._proc.stdout is None:
            return None
        frame_bytes = self.out_w * self.out_h * 3
        raw = self._proc.stdout.read(frame_bytes)
        if len(raw) < frame_bytes:
            self._eof_reached = True
            return None
        self.current_frame_idx += 1
        arr = np.frombuffer(raw, dtype=np.uint8).reshape((self.out_h, self.out_w, 3))
        img = Image.fromarray(arr)
        self._last_img = img
        self.cache.put(self.current_frame_idx, img)
        return img

    def _decode_to_frame(self, target_idx: int) -> Optional[Image.Image]:
        """Harus dijalankan di dalam self.lock setelah cache miss dikonfirmasi."""
        step_limit = _CONFIG["sequential_step_limit"]
        delta = target_idx - self.current_frame_idx

        # Jika posisi belum aktif, mundur, atau melompat jauh -> seek
        if self.current_frame_idx < 0 or delta <= 0 or delta > step_limit:
            target_sec = max(0.0, target_idx / self.fps)
            if self.backend == "pyav":
                self._seek_pyav(target_sec)
            else:
                self._open_ffmpeg_pipe(target_sec)

        best_img: Optional[Image.Image] = None
        max_steps = step_limit + 90
        steps = 0

        while steps < max_steps and not self._eof_reached:
            steps += 1
            img = self._read_next_pyav() if self.backend == "pyav" else self._read_next_ffmpeg()
            if img is None:
                break
            best_img = img
            if self.current_frame_idx >= target_idx:
                break

        if best_img is not None:
            self.cache.put(target_idx, best_img)
            return best_img
        if self._last_img is not None:
            self.cache.put(target_idx, self._last_img)
        return self._last_img

    def get_frame(self, timestamp_sec: float, loop: bool = True, trigger_preload: bool = True) -> Image.Image:
        with self.lock:
            t = max(0.0, float(timestamp_sec))
            if self.duration > 0:
                if loop:
                    t = t % self.duration
                else:
                    t = min(t, max(0.0, self.duration - (1.0 / self.fps)))

            target_idx = max(0, int(round(t * self.fps)))

            cached = self.cache.get(target_idx)
            if cached is not None:
                img = cached
            else:
                img = self._decode_to_frame(target_idx)

            if img is None:
                img = Image.new("RGB", (self.out_w, self.out_h), (18, 19, 22))

            if trigger_preload and _CONFIG["preload_ahead"] > 0 and not self._eof_reached:
                max_idx = (self.total_frames - 1) if self.total_frames > 0 else (target_idx + _CONFIG["preload_ahead"])
                self._preload_target_until = min(max_idx, target_idx + _CONFIG["preload_ahead"])
                if self.current_frame_idx < self._preload_target_until:
                    self._preload_event.set()

            return img

    def request_preload(self, start_sec: float, num_frames: int = 15) -> None:
        with self.lock:
            start_idx = max(0, int(round(max(0.0, start_sec) * self.fps)))
            max_idx = (self.total_frames - 1) if self.total_frames > 0 else (start_idx + num_frames)
            self._preload_target_until = min(max_idx, max(self._preload_target_until, start_idx + num_frames))
            if not self._eof_reached:
                self._preload_event.set()

    def _preload_worker(self) -> None:
        while not self._closed:
            self._preload_event.wait(timeout=0.25)
            self._preload_event.clear()
            if self._closed:
                break

            with self.lock:
                if self._closed or self._eof_reached:
                    continue
                if 0 <= self.current_frame_idx < self._preload_target_until:
                    nxt = self.current_frame_idx + 1
                    if not self.cache.has(nxt):
                        self._decode_to_frame(nxt)
                    if not self._eof_reached and self.current_frame_idx < self._preload_target_until:
                        self._preload_event.set()

    def _close_backend(self) -> None:
        if self._container is not None:
            try:
                self._container.close()
            except Exception as _exc:
                logger.warning("[PersistentVideoStream._close_backend] gagal menjalankan close(): %s", _exc)
                pass
            self._container = None
            self._stream = None
            self._frame_iter = None

        if self._proc is not None:
            try:
                if self._proc.stdout:
                    self._proc.stdout.close()
                self._proc.terminate()
                self._proc.wait(timeout=1.0)
            except Exception as _exc:
                logger.warning("[PersistentVideoStream._close_backend] gagal menjalankan/menghentikan subproses: %s", _exc)
                try:
                    self._proc.kill()
                except Exception as _exc:
                    logger.warning("[PersistentVideoStream._close_backend] gagal menjalankan/menghentikan subproses: %s", _exc)
                    pass
            self._proc = None

    def close(self) -> None:
        self._closed = True
        self._preload_event.set()
        with self.lock:
            self._close_backend()
            self.cache.clear()


def _resolve_dimensions(target_size: Optional[Tuple[int, int]], proxy: Optional[bool]) -> Tuple[int, int]:
    use_proxy = _CONFIG["proxy_mode"] if proxy is None else bool(proxy)
    scale = _CONFIG["proxy_scale"] if use_proxy else 1.0

    if target_size and target_size[0] > 0 and target_size[1] > 0:
        w, h = int(target_size[0]), int(target_size[1])
    else:
        w, h = 1280, 720

    out_w = max(64, int(round(w * scale)))
    out_h = max(64, int(round(h * scale)))
    out_w += out_w % 2
    out_h += out_h % 2
    return out_w, out_h


def _get_or_create_stream(
    path: str,
    target_size: Optional[Tuple[int, int]] = None,
    proxy: Optional[bool] = None,
) -> PersistentVideoStream:
    abs_path = os.path.abspath(path)
    out_w, out_h = _resolve_dimensions(target_size, proxy)
    pid = os.getpid()
    key = (pid, abs_path, out_w, out_h)

    with _REGISTRY_LOCK:
        stream = _DECODERS.get(key)
        if stream is None:
            active_count = max(1, sum(1 for k in _DECODERS if k[0] == pid) + 1)
            budget_bytes = int((_CONFIG["cache_budget_mb"] * 1024 * 1024) / min(active_count, 4))
            stream = PersistentVideoStream(abs_path, out_w, out_h, cache_bytes=budget_bytes)
            _DECODERS[key] = stream
        return stream


def get_video_frame(
    path: str,
    t: float,
    target_size: Optional[Tuple[int, int]] = None,
    proxy: Optional[bool] = None,
    loop: bool = True,
) -> Image.Image:
    if not os.path.exists(path):
        w, h = target_size if target_size else (640, 360)
        return Image.new("RGB", (max(16, int(w)), max(16, int(h))), (24, 26, 32))

    stream = _get_or_create_stream(path, target_size=target_size, proxy=proxy)
    img = stream.get_frame(t, loop=loop, trigger_preload=True)

    if target_size and (img.width != int(target_size[0]) or img.height != int(target_size[1])):
        use_proxy = _CONFIG["proxy_mode"] if proxy is None else bool(proxy)
        resample = Image.Resampling.BILINEAR if use_proxy else Image.Resampling.LANCZOS
        img = img.resize((int(target_size[0]), int(target_size[1])), resample)

    return img


def preload_video(
    path: str,
    start_t: float = 0.0,
    target_size: Optional[Tuple[int, int]] = None,
    proxy: Optional[bool] = None,
    num_frames: int = 15,
) -> None:
    if not os.path.exists(path):
        return
    stream = _get_or_create_stream(path, target_size=target_size, proxy=proxy)
    stream.request_preload(start_t, num_frames=num_frames)


def get_decoder_stats() -> dict:
    with _REGISTRY_LOCK:
        return {
            "active_streams": len(_DECODERS),
            "proxy_mode": _CONFIG["proxy_mode"],
            "streams": {
                f"{os.path.basename(k[1])}@{k[2]}x{k[3]}": {
                    "backend": s.backend,
                    "hits": s.cache.hits,
                    "misses": s.cache.misses,
                    "ram_mb": round(s.cache.current_bytes / (1024 * 1024), 2),
                }
                for k, s in _DECODERS.items()
            },
        }


def shutdown_decoders() -> None:
    with _REGISTRY_LOCK:
        for stream in _DECODERS.values():
            stream.close()
        _DECODERS.clear()


atexit.register(shutdown_decoders)
