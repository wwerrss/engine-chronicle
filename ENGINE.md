# ENGINE.md — `ENGINE.v2.2` (Investigative Documentary Edition)

Dokumentasi skema, elemen baru/diperbarui, akselerasi GPU Tesla T4, dan alat QA/review hasil peningkatan Tahap 0B.

## 1. Struktur Ringan vs Aset Berat
- **Kode engine (`engine_dev/`, ~3,1 MB):** seluruh file `.py` + `tests/` + `ENGINE.md`.
- **Aset berat (`assets/`, ~735 MB unpacked):** dipisahkan di luar repo kode (symlink ke `/content/engine_assets` / Drive `engine_assets/`), berisi `earth/dem_cache` (688 MB), `bgm/`, `textures/`, `fonts/`, `motion_bro/`, `vintage_dossier/`.

## 2. Tema Bawaan & Color Grading (`core/style_bible.py`)
Aktifkan pada blok `meta` di `scene.json`:
```json
"meta": {
  "theme": "investigative_arctic",
  "cinema_grade": true,
  "gpu_map_cache": true,
  "width": 1920,
  "height": 1080,
  "fps": 30,
  "locale": "en"
}
```
- Latar non-peta yang disarankan: `"editorial_slate"`, `"archival_desk"`, `"blueprint_dark"` (bila `"bg": "black"` dipakai bersama `"theme"`, engine otomatis meningkatkannya ke `"editorial_slate"` agar tidak pernah hitam datar `#000000`; gunakan `"pure_black"` jika benar-benar ingin hitam polos).
- Color grade `investigative_arctic` berjalan di GPU Tesla T4 (`core/gpu_compositor.py`): S-curve contrast `1.07`, saturasi `0.93`, cool-slate shadow split-tone, warm-ivory highlights, radial vignette `0.28`, dan film grain halus `0.022`.

## 3. Elemen Baru & Diperbarui (P0 + P1)

### `docScan` (`plugins/document_scanner_fx.py`)
Penampil scan dokumen asli dengan zoom/pan GPU sub-piksel, stabilo animasi multiply (terkunci ke koordinat scan), redaction bar tersibak, stempel non-overlapping, lencana wajib `RECONSTRUCTION`/`ILLUSTRATION`, dan lower-third `SOURCE:`.
```json
"docScan": [{
  "t": 8.2, "until": 13.5, "src": "path/to/scan.png",
  "title": "DECLASSIFIED BRIEF // PROJECT ICEWORM",
  "source": "NARA Record Group 77 (1960)",
  "stamp": "DECLASSIFIED", "stamp_at": 8.7,
  "is_reconstruction": false,
  "focus_from": [0.50, 0.48, 1.00], "focus_to": [0.50, 0.52, 1.18],
  "highlights": [{"box": [0.06, 0.42, 0.90, 0.50], "t": 9.2, "dur": 0.65, "color": "#F6C945"}],
  "redactions": [{"box": [0.06, 0.50, 0.86, 0.58], "reveal_at": 10.1, "dur": 0.55}]
}]
```

### `actorGraph` (`plugins/investigative_data_fx.py`)
Diagram hubungan antar-institusi/aktor/aliran kebijakan dengan panah animasi & label posisi bebas tabrakan (`label_frac`, `label_dy`).

### `dataTable` (`plugins/investigative_data_fx.py`)
Tabel data investigatif dengan animasi masuk per baris dan sorotan baris kunci (`highlight_row`, `highlight_at`).

### Perbaikan Elemen Lama (P0.3)
- `barChart`: `orient: "horizontal"` kini bekerja benar dengan auto-scaling cerdas dan tipografi mobile-safe.
- `image`: auto-fit aman dalam kanvas 16:9 (foto 1:1 / potret tidak terpotong) + mendukung `kenBurns: true` di GPU T4.
- `sourceCard`, `cityPin`, `timeline`, `lineChart`, `quoteCard`, `archivalHeadline`: skala font dinaikkan ke standar keterbacaan ponsel (`>= 22–28 px` pada 1080p) dan `sourceCard` otomatis memakai prefiks `SOURCE:` untuk `locale: "en"`.
- **Catatan Framing Lintang Tinggi (Greenland 77°N):** Karena proyeksi Web Mercator meregangkan lintang tinggi (~4,4× di 77°N), pusatkan kamera di `lat=76.8..77.5` dengan `span=45..55` agar pin di Thule/Camp Century tetap di tengah layar dan tidak ter-fade di tepi atas.

## 4. Transisi Sinematik (`postfx_transitions.py`)
Mendukung: `crossfade` (dengan preroll scene B agar tidak dip hitam), `dip_to_black`, `wipe`, `zoom_through`, `whip_pan` (dengan directional motion blur), `slide_push`, dan `ink_wipe`.

## 5. Pipeline Review, Resume Per-Babak & QA Otomatis
- `export/act_renderer.py`: `render_single_frame()`, `render_single_scene()`, `render_act_contact_sheet()`, `render_animatic()` (640×360 @ 15fps + audio), dan `render_acts_resumable()` (simpan per babak ke Drive + `render_state.json`).
- `core/qa_inspector.py`: `inspect_scene_qa()` (anti-caption guard, kontinuitas waktu, durasi statis >8s, resolusi aset, margin aman) dan `inspect_rendered_video()` (ffprobe + scan frame hitam PyAV).

---

## CinemaMap V10 — Precision 3D Relief Documentary Map (`v3.0`)

Use either `"bg": "map_3d"` (with `"map3d_cfg"`) OR the `"cinemaMap"` plugin element in any `scene.json`:

```json
{
  "start": 0.0,
  "end": 6.0,
  "bg": "map_3d",
  "map3d_cfg": {
    "cam_from": [35.5, 13.5, 29.0, 14.0, -3.0],
    "cam_to":   [35.2, 16.5, 22.0, 52.0,  2.0],
    "easing": "easeInOutSine",
    "style": "relief_3d_golden",
    "sun_az": 285.0,
    "sun_alt": 19.0,
    "relief_exag": 12.5,
    "city_lights": 1.40,
    "clouds": true,
    "storm_clouds": [
      {"lon": 40.2, "lat": 9.8, "size_deg": 8.0, "slices": 6, "rain": true, "lightning": true, "lightning_times": [4.65]}
    ],
    "glow_rivers": [
      {"names": ["Nile", "Blue Nile", "White Nile"], "t": 0.4, "dur": 3.8, "width": 4.4}
    ],
    "glow_routes": [
      {"follow_river": "Nile", "lat_min": 15.6, "lat_max": 30.1, "t": 0.0, "dur": 2.5, "width": 11.5, "origin_glow": true}
    ],
    "dof_strength": 0.78,
    "haze_strength": 0.44
  }
}
```
> Note: Always pass `--workers 1` when rendering `bg: "map_3d"` / `cinemaMap` on GPU Colab so PyTorch CUDA renders directly inside the main process without multiprocessing CUDA fork overhead.
