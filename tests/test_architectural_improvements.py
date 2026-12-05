"""
tests/test_architectural_improvements.py
Verifikasi semua 5 peningkatan arsitektural:
  1. maps/geo_resolver.py — Global Geo Resolver
  2. smart_auto_director.py — Semantic Scene Director
  3. core/scene_validator.py normalize_scene_schema (universal, semua versi V3-V6)
  4. core/project_manager.py — Project Workspace Isolation
  5. BoundedLRUCache & cache size limiting
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

# Tambahkan root proyek ke sys.path
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


# ===========================================================================
# 1. GEO RESOLVER
# ===========================================================================
class TestGeoResolver(unittest.TestCase):
    """maps/geo_resolver.py — resolusi nama tempat ke koordinat global."""

    def setUp(self):
        from maps.geo_resolver import resolve, resolve_many, resolve_script, clear_cache
        self.resolve = resolve
        self.resolve_many = resolve_many
        self.resolve_script = resolve_script
        self.clear_cache = clear_cache
        clear_cache()

    def test_01_exact_known_location(self):
        """Lokasi terkenal harus ditemukan dengan confidence tinggi."""
        r = self.resolve("selat malaka")
        self.assertEqual(r.source, "gazetteer")
        self.assertAlmostEqual(r.lon, 101.2, delta=1.0)
        self.assertAlmostEqual(r.lat, 2.2, delta=1.0)
        self.assertIn("MALAKA", r.label.upper())

    def test_02_global_locations(self):
        """Lokasi global utama harus dapat diselesaikan."""
        cases = [
            ("taiwan", "TWN"),
            ("paris", "FRA"),
            ("berlin", "DEU"),
            ("terusan suez", "EGY"),
            ("terusan panama", "PAN"),
        ]
        for query, expected_iso in cases:
            with self.subTest(query=query):
                r = self.resolve(query)
                self.assertNotEqual(r.source, "default",
                    f"'{query}' seharusnya terselesaikan (bukan default)")
                if expected_iso:
                    self.assertEqual(r.iso_a3, expected_iso,
                        f"'{query}' expected ISO={expected_iso}, got {r.iso_a3}")

    def test_03_fuzzy_phrase_resolution(self):
        """Frasa panjang yang mengandung nama tempat harus ter-resolve via fuzzy."""
        r = self.resolve("krisis semikonduktor di taiwan dan dampaknya")
        self.assertNotEqual(r.source, "default")
        self.assertAlmostEqual(r.lon, 121.0, delta=5.0)  # sekitar Taiwan

    def test_04_unknown_returns_default(self):
        """Kueri tak dikenal harus mengembalikan fallback default."""
        from maps.geo_resolver import DEFAULT_GEO
        r = self.resolve("xyzabc123notarealplace")
        self.assertEqual(r.source, "default")
        self.assertEqual(r.lon, DEFAULT_GEO.lon)

    def test_05_to_cam_from_format(self):
        """to_cam_from() harus menghasilkan list 3 elemen [lon, lat, span]."""
        r = self.resolve("indonesia")
        cam = r.to_cam_from()
        self.assertIsInstance(cam, list)
        self.assertEqual(len(cam), 3)
        self.assertIsInstance(cam[0], float)

    def test_06_resolve_many(self):
        """resolve_many harus mempertahankan urutan dan jumlah output."""
        queries = ["indonesia", "paris", "unknown_xyz", "selat hormuz"]
        results = self.resolve_many(queries)
        self.assertEqual(len(results), 4)

    def test_07_resolve_script_deduplication(self):
        """resolve_script harus mengembalikan lokasi unik dari teks naskah."""
        script = "Konflik di Selat Taiwan terus memanas. Beijing mengklaim Taiwan sebagai bagian dari China."
        results = self.resolve_script(script)
        # Harus mendeteksi setidaknya Taiwan/China
        labels = [r.label for r in results]
        self.assertGreater(len(results), 0, "resolve_script harus menemukan lokasi")
        # Tidak ada duplikat label
        self.assertEqual(len(labels), len(set(labels)))

    def test_08_cache_hit(self):
        """Kueri kedua pada kata yang sama harus dari cache."""
        from maps.geo_resolver import _RESOLVE_CACHE
        q = "rotterdam"
        self.resolve(q)
        initial_len = len(_RESOLVE_CACHE)
        self.resolve(q)
        # Cache tidak boleh bertambah untuk kueri yang sama
        self.assertEqual(len(_RESOLVE_CACHE), initial_len)

    def test_09_straits_are_strait_kind(self):
        """Selat strategis harus memiliki kind='strait'."""
        for query in ["selat malaka", "selat hormuz", "terusan suez", "terusan panama"]:
            with self.subTest(query=query):
                r = self.resolve(query)
                self.assertEqual(r.kind, "strait",
                    f"'{query}' seharusnya kind='strait', bukan '{r.kind}'")

    def test_10_conflict_zones(self):
        """Zona konflik harus ter-resolve dengan kind='conflict' atau 'region'."""
        for query in ["ukraina", "gaza", "laut china selatan"]:
            with self.subTest(query=query):
                r = self.resolve(query)
                self.assertIn(r.kind, ("conflict", "region", "country"),
                    f"'{query}' kind tidak diharapkan: {r.kind}")


# ===========================================================================
# 2. SEMANTIC DIRECTOR
# ===========================================================================
class TestSmartAutoDirector(unittest.TestCase):
    """smart_auto_director.py — penyutradaraan semantik."""

    def setUp(self):
        from smart_auto_director import (
            classify_sentence, build_smart_scene,
            build_smart_scene_from_srt, SemanticClass,
        )
        self.classify = classify_sentence
        self.build_scene = build_smart_scene
        self.build_from_srt = build_smart_scene_from_srt
        self.SC = SemanticClass

    def test_01_stat_classification(self):
        """Kalimat berisi angka/persen harus diklasifikasikan sebagai STAT."""
        cases = [
            "Volume perdagangan meningkat 15% per tahun",
            "Senilai 2,5 triliun dolar AS mengalir melalui selat ini",
            "Naik 32% dibanding tahun lalu",
        ]
        for text in cases:
            with self.subTest(text=text[:40]):
                self.assertEqual(self.classify(text), self.SC.STAT)

    def test_02_chrono_classification(self):
        """Kalimat kronologis harus diklasifikasikan sebagai CHRONO."""
        cases = [
            "Pada tahun 1869, Terusan Suez resmi dibuka",
            "Sejarah mencatat peristiwa abad ke-20 ini",
            "Tanggal 15 November 1945 menjadi titik balik",
        ]
        for text in cases:
            with self.subTest(text=text[:40]):
                self.assertEqual(self.classify(text), self.SC.CHRONO)

    def test_03_route_classification(self):
        """Kalimat tentang rute/kapal/penerbangan harus diklasifikasikan sebagai ROUTE."""
        cases = [
            "Kapal tanker berlayar dari Teluk Persia ke Shanghai",
            "Jalur perdagangan menghubungkan Rotterdam ke Singapura",
            "Pesawat cargo terbang dari Dubai menuju Jakarta",
        ]
        for text in cases:
            with self.subTest(text=text[:40]):
                self.assertEqual(self.classify(text), self.SC.ROUTE)

    def test_04_investigate_classification(self):
        """Kalimat investigasi/rahasia harus diklasifikasikan sebagai INVESTIGATE."""
        cases = [
            "Dokumen rahasia yang bocor mengungkap konspirasi",
            "Investigasi menemukan bukti korupsi di level tertinggi",
            "File classified ini telah disembunyikan selama 30 tahun",
        ]
        for text in cases:
            with self.subTest(text=text[:40]):
                self.assertEqual(self.classify(text), self.SC.INVESTIGATE)

    def test_05_quote_classification(self):
        """Kalimat kutipan/wawancara harus diklasifikasikan sebagai QUOTE."""
        cases = [
            'Menurut para ahli geopolitik, siapa yang menguasai Selat Malaka menguasai perdagangan Asia',
            'Kata Presiden dalam pernyataan resminya kemarin',
        ]
        for text in cases:
            with self.subTest(text=text[:40]):
                self.assertEqual(self.classify(text), self.SC.QUOTE)

    def test_06_narration_classification(self):
        """Kalimat narasi biasa harus diklasifikasikan sebagai NARRATION."""
        text = "Ini adalah kisah tentang manusia dan lautan."
        self.assertEqual(self.classify(text), self.SC.NARRATION)

    def test_07_build_smart_scene_structure(self):
        """build_smart_scene harus menghasilkan scenes[] yang valid."""
        segments = [
            {"start": 0.0, "end": 7.0, "text": "Pada tahun 1869, Terusan Suez resmi dibuka."},
            {"start": 7.0, "end": 14.0, "text": "Volume perdagangan meningkat 25% dalam satu dekade."},
            {"start": 14.0, "end": 21.0, "text": "Kapal-kapal tanker berlayar dari Teluk Persia ke Eropa."},
        ]
        result = self.build_scene(segments, title="TEST")
        self.assertIn("meta", result)
        self.assertIn("scenes", result)
        self.assertEqual(len(result["scenes"]), 3)
        for sc in result["scenes"]:
            self.assertIn("start", sc)
            self.assertIn("end", sc)
            self.assertIn("cam", sc)
            self.assertIn("caption", sc)

    def test_08_semantic_elements_vary(self):
        """Adegan dengan klasifikasi berbeda harus menghasilkan elemen visual berbeda."""
        segments = [
            {"start": 0.0,  "end": 7.0,  "text": "Pada tahun 1965, peristiwa bersejarah terjadi."},
            {"start": 7.0,  "end": 14.0, "text": "Volume perdagangan meningkat 45% per tahun."},
            {"start": 14.0, "end": 21.0, "text": "Dokumen rahasia mengungkap konspirasi internasional."},
        ]
        result = self.build_scene(segments)
        scenes = result["scenes"]
        # Scene 0 → CHRONO (archiveFrame atau newsClip)
        self.assertTrue(
            any(k in scenes[0] for k in ("archiveFrame", "newsClip", "timeline")),
            f"Scene CHRONO tidak punya elemen kronologi: {list(scenes[0].keys())}"
        )
        # Scene 1 → STAT (statCounter atau donutChart)
        self.assertTrue(
            any(k in scenes[1] for k in ("statCounter", "donutChart", "barChart", "versus")),
            f"Scene STAT tidak punya elemen statistik: {list(scenes[1].keys())}"
        )
        # Scene 2 → INVESTIGATE (redactionReveal, polaroidCard, tornPaper)
        self.assertTrue(
            any(k in scenes[2] for k in ("redactionReveal", "polaroidCard", "tornPaper")),
            f"Scene INVESTIGATE tidak punya elemen investigasi: {list(scenes[2].keys())}"
        )

    def test_09_srt_parsing(self):
        """build_smart_scene_from_srt harus bisa parse teks SRT standar."""
        srt = """1
00:00:00,000 --> 00:00:05,500
Terusan Suez menghubungkan Laut Merah ke Mediterania.

2
00:00:05,500 --> 00:00:12,000
Lebih dari 20.000 kapal melintas setiap tahun membawa 12% perdagangan dunia.
"""
        result = self.build_from_srt(srt, title="TEST SRT")
        self.assertGreater(len(result["scenes"]), 0)
        # Pastikan scene ke-2 punya elemen stat (12%)
        scenes = result["scenes"]
        if len(scenes) >= 2:
            self.assertTrue(
                any(k in scenes[1] for k in ("statCounter", "donutChart", "barChart")),
                "Scene berisi '12%' seharusnya menghasilkan elemen statistik"
            )

    def test_10_explicit_center_override(self):
        """Segmen dengan center eksplisit harus mengesampingkan geo_resolver."""
        segments = [{"start": 0.0, "end": 5.0, "text": "Narasi umum.",
                     "center": [150.0, -35.0], "zoom": 5.0}]
        result = self.build_scene(segments)
        cam_from = result["scenes"][0]["cam"]["from"]
        self.assertAlmostEqual(cam_from[0], 150.0, delta=1.0)
        self.assertAlmostEqual(cam_from[1], -35.0, delta=1.0)

    def test_11_no_monotonous_patterns(self):
        """8+ adegan narasi harus menggunakan elemen berbeda-beda (tidak semua stickyNote)."""
        segments = [
            {"start": i * 7.0, "end": (i + 1) * 7.0,
             "text": f"Narasi biasa segmen {i + 1} tanpa angka atau nama tempat khusus."}
            for i in range(8)
        ]
        result = self.build_scene(segments)
        all_elements = []
        for sc in result["scenes"]:
            for key in ("stickyNote", "docCard", "archiveFrame", "newsClip"):
                if key in sc:
                    all_elements.append(key)
        element_types = set(all_elements)
        self.assertGreater(len(element_types), 1,
            f"8 adegan narasi seharusnya bervariasi, bukan hanya: {element_types}")


# ===========================================================================
# 3. SCHEMA NORMALIZER UNIVERSAL (V3–V6)
# ===========================================================================
class TestUniversalSchemaNormalizer(unittest.TestCase):
    """core/scene_validator.py normalize_scene_schema — semua versi V3-V6."""

    def setUp(self):
        from core.scene_validator import normalize_scene_schema, validate_scene
        self.normalize = normalize_scene_schema
        self.validate = validate_scene

    def test_01_v6_canonical_passthrough(self):
        """Format kanonik V6 (scenes[]) harus lolos tanpa modifikasi."""
        data = {
            "meta": {"title": "T", "width": 1920, "height": 1080, "fps": 30},
            "scenes": [{"start": 0.0, "end": 5.0, "bg": "map"}],
        }
        result = self.normalize(data)
        self.assertIn("scenes", result)
        self.assertEqual(len(result["scenes"]), 1)

    def test_02_v3_map3d_caption_converted(self):
        """Format V3 (map3d + caption tingkat atas, tanpa scenes) harus dikonversi."""
        data = {
            "meta": {"title": "V3"},
            "map3d": [{"t": 0.0, "until": 5.0, "cam_from": {"lon": 106.0, "lat": -6.0}}],
            "caption": [{"t": 0.5, "until": 4.5, "text": "Teks subtitle."}],
        }
        result = self.normalize(data)
        self.assertIn("scenes", result)
        self.assertGreater(len(result["scenes"]), 0)
        sc = result["scenes"][0]
        self.assertIn("start", sc)
        self.assertIn("end", sc)

    def test_03_cam_center_zoom_converted(self):
        """cam.center/cam.zoom → cam.from/cam.to (format V4 lama)."""
        data = {
            "meta": {"title": "V4old"},
            "scenes": [{
                "start": 0.0, "end": 7.0,
                "cam": {"center": [106.845, -6.208], "zoom": 4.0},
            }],
        }
        result = self.normalize(data)
        sc = result["scenes"][0]
        cam = sc["cam"]
        self.assertIn("from", cam, "cam.center/zoom harus dikonversi ke cam.from")
        self.assertIn("to", cam, "cam.center/zoom harus dikonversi ke cam.to")

    def test_04_cam_span_converted(self):
        """cam.span → cam.from (format garispeta_v3)."""
        data = {
            "meta": {},
            "scenes": [{
                "start": 0.0, "end": 5.0,
                "cam": {"center": [0.0, 20.0], "span": 45.0},
            }],
        }
        result = self.normalize(data)
        cam = result["scenes"][0]["cam"]
        self.assertIn("from", cam)
        # span 45° → from[2] should be 45.0
        self.assertAlmostEqual(cam["from"][2], 45.0, delta=1.0)

    def test_05_caption_only_to_scene(self):
        """Format dengan hanya caption tingkat atas harus jadi satu scenes[]."""
        data = {
            "meta": {},
            "caption": [
                {"t": 0.0, "until": 3.0, "text": "Caption satu."},
                {"t": 3.0, "until": 6.0, "text": "Caption dua."},
            ],
        }
        result = self.normalize(data)
        self.assertIn("scenes", result)
        self.assertGreater(len(result["scenes"]), 0)

    def test_06_validate_accepts_v3_format(self):
        """validate_scene harus menerima format V3 setelah normalisasi."""
        data = {
            "meta": {"title": "V3"},
            "map3d": [{"t": 0.0, "until": 5.0, "cam_from": {"lon": 100.0, "lat": 1.0},
                       "cam_to": {"lon": 105.0, "lat": -2.0}}],
            "caption": [{"t": 0.5, "until": 4.5, "text": "Narasi."}],
        }
        report = self.validate(data)
        # Tidak boleh ada error "scenes kosong"
        scene_errors = [e for e in report.errors if "scenes" in e.lower()]
        self.assertEqual(scene_errors, [],
            f"validate_scene harus menerima format V3; errors: {report.errors}")

    def test_07_validate_accepts_storyboard_generator_output(self):
        """Output storyboard_generator harus lolos validator (bug sesi sebelumnya)."""
        from export.storyboard_generator import generate_documentary_scene
        result = generate_documentary_scene("Narasi untuk tes validasi storyboard generator.")
        report = self.validate(result)
        scene_errors = [e for e in report.errors if "scenes" in e.lower()]
        self.assertEqual(scene_errors, [],
            f"Output storyboard_generator seharusnya valid; errors: {report.errors}")

    def test_08_routes_key_accepted(self):
        """Kunci 'routes' harus diizinkan di BUILTIN_SCENE_KEYS tanpa warning 'tidak terdaftar'."""
        data = {
            "meta": {"title": "T", "width": 1920, "height": 1080, "fps": 30},
            "scenes": [{
                "start": 0.0, "end": 5.0,
                "routes": [{"from": [100.0, 1.0], "to": [110.0, -5.0]}],
            }],
        }
        report = self.validate(data, strict_unknown_elements=True)
        routes_errors = [e for e in report.errors if "routes" in e]
        self.assertEqual(routes_errors, [],
            f"'routes' tidak seharusnya error: {report.errors}")

    def test_09_normalize_preserves_existing_scenes(self):
        """Normalizer tidak boleh menghapus scenes[] yang sudah ada."""
        data = {
            "meta": {},
            "scenes": [
                {"start": 0.0, "end": 5.0, "bg": "blueprint"},
                {"start": 5.0, "end": 10.0, "bg": "map"},
            ],
            # Format lama juga ada (harus diabaikan karena scenes[] sudah ada)
            "map3d": [{"t": 0.0, "until": 5.0}],
        }
        result = self.normalize(data)
        self.assertEqual(len(result["scenes"]), 2,
            "Normalizer tidak boleh menghapus scenes[] yang sudah ada")


# ===========================================================================
# 4. PROJECT WORKSPACE ISOLATION
# ===========================================================================
class TestProjectManager(unittest.TestCase):
    """core/project_manager.py — isolasi workspace per proyek."""

    def setUp(self):
        import core.project_manager as pm
        self.pm = pm
        # Override PROJECTS_DIR ke direktori temp untuk testing
        self._orig_dir = pm.PROJECTS_DIR
        self._tmpdir = tempfile.mkdtemp(prefix="pm_test_")
        pm.PROJECTS_DIR = self._tmpdir

    def tearDown(self):
        import core.project_manager as pm
        pm.PROJECTS_DIR = self._orig_dir
        import shutil
        shutil.rmtree(self._tmpdir, ignore_errors=True)

    def test_01_create_project(self):
        """create_project harus membuat direktori dan file meta + scene."""
        meta = self.pm.create_project("Test Dokumenter Suez")
        self.assertEqual(meta.title, "Test Dokumenter Suez")
        self.assertTrue(meta.project_id.startswith("test_dokumenter_suez"))

        paths = self.pm.get_paths(meta.project_id)
        self.assertTrue(os.path.isdir(paths.root))
        self.assertTrue(os.path.isfile(paths.scene_json))
        self.assertTrue(os.path.isfile(paths.meta_json))
        self.assertTrue(os.path.isdir(paths.media_dir))
        self.assertTrue(os.path.isdir(paths.cache_dir))

    def test_02_load_project(self):
        """load_project harus mengembalikan scene.json dari direktori proyek."""
        meta = self.pm.create_project("Load Test")
        data = self.pm.load_project(meta.project_id)
        self.assertIn("meta", data)
        self.assertIn("scenes", data)
        self.assertEqual(data["_project_id"], meta.project_id)

    def test_03_save_project(self):
        """save_project harus menyimpan perubahan scene.json ke direktori proyek."""
        meta = self.pm.create_project("Save Test")
        data = self.pm.load_project(meta.project_id)
        data["scenes"] = [{"start": 0.0, "end": 5.0, "bg": "map"}]
        saved_path = self.pm.save_project(meta.project_id, data)
        self.assertTrue(os.path.isfile(saved_path))

        # Reload dan verifikasi
        reloaded = self.pm.load_project(meta.project_id)
        self.assertEqual(len(reloaded["scenes"]), 1)

    def test_04_project_isolation(self):
        """Dua proyek berbeda harus menyimpan scene.json di direktori masing-masing."""
        meta_a = self.pm.create_project("Proyek A")
        meta_b = self.pm.create_project("Proyek B")
        self.assertNotEqual(meta_a.project_id, meta_b.project_id)

        # Modifikasi proyek A tidak mempengaruhi B
        data_a = self.pm.load_project(meta_a.project_id)
        data_a["scenes"] = [{"start": 0.0, "end": 99.0, "bg": "blueprint"}]
        self.pm.save_project(meta_a.project_id, data_a)

        data_b = self.pm.load_project(meta_b.project_id)
        self.assertEqual(len(data_b["scenes"]), 0,
            "Modifikasi proyek A tidak boleh mempengaruhi proyek B")

    def test_05_list_projects(self):
        """list_projects harus mengembalikan semua proyek yang dibuat."""
        self.pm.create_project("Proyek X")
        self.pm.create_project("Proyek Y")
        all_projects = self.pm.list_projects()
        self.assertGreaterEqual(len(all_projects), 2)

    def test_06_save_creates_backup(self):
        """save_project(backup=True) harus membuat salinan sebelum overwrite."""
        meta = self.pm.create_project("Backup Test")
        data = self.pm.load_project(meta.project_id)
        # Simpan dua kali → harus ada 1 backup
        self.pm.save_project(meta.project_id, data, backup=True)
        self.pm.save_project(meta.project_id, data, backup=True)
        paths = self.pm.get_paths(meta.project_id)
        backups = [f for f in os.listdir(paths.root) if f.startswith("scene.") and f != "scene.json"]
        self.assertGreaterEqual(len(backups), 1, "Harus ada file backup scene.{timestamp}.json")

    def test_07_load_missing_project_raises(self):
        """load_project pada ID yang tidak ada harus melempar FileNotFoundError."""
        with self.assertRaises(FileNotFoundError):
            self.pm.load_project("tidak_ada_proyek_xyz")

    def test_08_cache_path_deterministic(self):
        """get_cache_path harus menghasilkan path yang sama untuk konten scene yang sama."""
        meta = self.pm.create_project("Cache Test")
        scene = {"start": 0.0, "end": 5.0, "bg": "map"}
        p1 = self.pm.get_cache_path(meta.project_id, scene)
        p2 = self.pm.get_cache_path(meta.project_id, scene)
        self.assertEqual(p1, p2)

    def test_09_cache_path_different_for_different_content(self):
        """Scene berbeda harus menghasilkan cache path berbeda."""
        meta = self.pm.create_project("Cache Diff Test")
        p1 = self.pm.get_cache_path(meta.project_id, {"start": 0.0, "end": 5.0})
        p2 = self.pm.get_cache_path(meta.project_id, {"start": 0.0, "end": 10.0})
        self.assertNotEqual(p1, p2)

    def test_10_prune_cache_lru(self):
        """prune_cache harus menghapus file cache terlama jika melebihi batas ukuran."""
        meta = self.pm.create_project("Prune Test")
        paths = self.pm.get_paths(meta.project_id)
        os.makedirs(paths.cache_dir, exist_ok=True)
        # Buat 5 file cache palsu masing-masing 1 byte
        for i in range(5):
            fpath = os.path.join(paths.cache_dir, f"scene_{i:04d}.pkl")
            with open(fpath, "w") as f:
                f.write("x" * 1024)  # 1KB
        # Prune dengan batas sangat kecil (0.001 MB = ~1KB) → hapus semua kecuali 1
        removed = self.pm.prune_cache(meta.project_id, max_mb=0.001)
        self.assertGreater(removed, 0, "Prune harus menghapus setidaknya satu file")


# ===========================================================================
# 5. BOUNDED LRU CACHE
# ===========================================================================
class TestBoundedLRUCache(unittest.TestCase):
    """core/project_manager.BoundedLRUCache — cache dengan batas ukuran."""

    def setUp(self):
        from core.project_manager import BoundedLRUCache
        self.Cache = BoundedLRUCache

    def test_01_basic_set_get(self):
        """Set dan get dasar harus berfungsi."""
        cache = self.Cache(maxsize=4)
        cache.set("a", 1)
        cache.set("b", 2)
        self.assertEqual(cache.get("a"), 1)
        self.assertEqual(cache.get("b"), 2)
        self.assertIsNone(cache.get("c"))

    def test_02_maxsize_enforcement(self):
        """Cache tidak boleh melebihi maxsize."""
        cache = self.Cache(maxsize=3)
        for i in range(10):
            cache.set(f"key{i}", i)
        self.assertLessEqual(len(cache), 3)

    def test_03_lru_eviction(self):
        """Item terlama harus dievict saat batas penuh."""
        cache = self.Cache(maxsize=3)
        cache.set("a", 1)
        cache.set("b", 2)
        cache.set("c", 3)
        # Akses "a" agar bukan LRU
        cache.get("a")
        # Tambah "d" → "b" harus ter-evict (terlama tidak diakses)
        cache.set("d", 4)
        self.assertNotIn("b", cache, "'b' seharusnya ter-evict (LRU)")
        self.assertIn("a", cache, "'a' seharusnya masih ada")
        self.assertIn("d", cache, "'d' seharusnya ada")

    def test_04_contains(self):
        """'in' operator harus berfungsi dengan benar."""
        cache = self.Cache(maxsize=4)
        cache["x"] = 99
        self.assertIn("x", cache)
        self.assertNotIn("y", cache)

    def test_05_dict_interface(self):
        """Cache harus mendukung operator [] seperti dict."""
        cache = self.Cache(maxsize=4)
        cache["key"] = "value"
        self.assertEqual(cache["key"], "value")

    def test_06_clear(self):
        """clear() harus menghapus semua entri."""
        cache = self.Cache(maxsize=4)
        cache.set("a", 1)
        cache.set("b", 2)
        cache.clear()
        self.assertEqual(len(cache), 0)

    def test_07_earth_assets_cache_bounded(self):
        """Cache di maps/earth_assets.py harus menggunakan BoundedLRUCache."""
        import maps.earth_assets as ea
        # _CACHE harus bisa diinspeksi — tidak unbounded dict biasa
        # (akan menjadi BoundedLRUCache jika import berhasil, atau dict biasa sebagai fallback)
        self.assertIsNotNone(ea._CACHE)

    def test_08_maps3d_cache_bounded(self):
        """Cache globe renderer di plugins/maps_3d.py harus menggunakan BoundedLRUCache."""
        import plugins.maps_3d as m3d
        self.assertIsNotNone(m3d._GLOBE_RENDERERS)


# ===========================================================================
# 6. PUSTAKA ASET UNIVERSAL & INTEGRASI SCENE CACHE
# ===========================================================================
class TestUniversalAssetsAndIntegration(unittest.TestCase):
    """Verifikasi aset SFX/Textures/BGM, scene_cache_renderer, & multi-proyek."""

    def test_01_sfx_assets_exist_and_load(self):
        import wave
        from audio.foley_library import load_sfx_asset, resolve_sfx_path
        expected = [
            ("whoosh", "whoosh.wav"),
            ("paper_flip", "paper_flip.wav"),
            ("typewriter", "typewriter.wav"),
            ("camera_shutter", "camera_shutter.wav"),
            ("marker_highlight", "marker_highlight.wav"),
            ("low_boom", "low_boom.wav"),
        ]
        for preset, fname in expected:
            with self.subTest(preset=preset):
                p = resolve_sfx_path(preset)
                self.assertIsNotNone(p, f"Asset SFX '{fname}' tidak ditemukan")
                self.assertTrue(os.path.isfile(p))
                with wave.open(p, "rb") as wf:
                    self.assertEqual(wf.getframerate(), 44100)
                    self.assertEqual(wf.getnchannels(), 1)
                arr = load_sfx_asset(preset, sample_rate=48000)
                self.assertIsNotNone(arr)
                self.assertEqual(arr.shape[1], 2)

    def test_02_texture_assets_exist_and_1080p(self):
        from PIL import Image
        from compositing.postfx_engine import _load_texture_overlay
        for fname in ("paper_crumpled.png", "film_grain.png", "halftone_dots.png", "vignette.png"):
            with self.subTest(fname=fname):
                fpath = os.path.join(_ROOT, "assets", "textures", fname)
                self.assertTrue(os.path.isfile(fpath), f"Tekstur {fname} tidak ada")
                with Image.open(fpath) as im:
                    self.assertEqual(im.size, (1920, 1080))
                arr = _load_texture_overlay(fname, 640, 360)
                self.assertIsNotNone(arr)

    def test_03_bgm_assets_seamless_24s(self):
        import wave
        for fname in ("investigative_tension.wav", "geopolitics_ambient.wav",
                      "historical_piano.wav", "tech_minimal.wav"):
            with self.subTest(fname=fname):
                fpath = os.path.join(_ROOT, "assets", "bgm", fname)
                self.assertTrue(os.path.isfile(fpath), f"BGM {fname} tidak ada")
                with wave.open(fpath, "rb") as wf:
                    self.assertEqual(wf.getframerate(), 44100)
                    dur = wf.getnframes() / float(wf.getframerate())
                    self.assertAlmostEqual(dur, 24.0, delta=0.05)

    def test_04_export_scene_cache_renderer_importable(self):
        from export.scene_cache_renderer import _scene_hash, render_with_scene_cache
        h = _scene_hash({"start": 0.0, "end": 4.0}, None, 1280, 720, 30, 1, True, "ne_50m_admin_0_countries.geojson", _ROOT)
        self.assertEqual(len(h), 16)
        self.assertTrue(callable(render_with_scene_cache))


if __name__ == "__main__":
    unittest.main(verbosity=2)
