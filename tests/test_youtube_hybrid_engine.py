# -*- coding: utf-8 -*-
import json
import os
import sys
from unittest.mock import MagicMock

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def test_scene_validator_youtube_broll(tmp_path):
    from core.scene_validator import validate_scene

    clip = tmp_path / "sample.mp4"
    clip.write_bytes(b"fake_mp4_bytes")

    valid_scene = {
        "meta": {"fps": 30, "width": 1920, "height": 1080, "duration": 6.0},
        "scenes": [
            {
                "start": 0.0,
                "end": 6.0,
                "bg": "black",
                "youtubeBroll": [
                    {"t": 0.0, "until": 6.0, "path": str(clip), "mode": "archival_pip", "source_label": "BBC News"}
                ],
                "videoOverlay": [
                    {"t": 0.0, "until": 6.0, "query": "cargo ship strait", "mode": "full_bleed_dim", "dim_alpha": 0.5}
                ],
            }
        ],
    }
    rep = validate_scene(valid_scene, base_dir=str(tmp_path))
    assert len(rep.errors) == 0, f"Expected valid scene, got errors: {rep.errors}"

    invalid_scene = {
        "meta": {"fps": 30, "width": 1920, "height": 1080, "duration": 6.0},
        "scenes": [
            {
                "start": 0.0,
                "end": 6.0,
                "youtubeBroll": [{"t": 0.0, "until": 6.0, "mode": "archival_pip"}],
            }
        ],
    }
    rep_bad = validate_scene(invalid_scene, base_dir=str(tmp_path))
    assert len(rep_bad.errors) > 0
    assert any("youtubeBroll" in e for e in rep_bad.errors)


def test_youtube_intel_keyword_timestamps():
    from media.youtube_intel import YouTubeIntel

    intel = YouTubeIntel()
    transcript = [
        {"text": "Welcome back to the channel", "start": 2.0, "duration": 3.0},
        {"text": "The Strait of Malacca handles massive tanker traffic", "start": 24.5, "duration": 4.0},
        {"text": "Subscribe for more updates", "start": 50.0, "duration": 2.0},
    ]
    windows = intel.find_keyword_timestamps(transcript, ["malacca", "tanker"], clip_dur=6.0)
    assert len(windows) == 1
    assert windows[0] == (23.0, 29.0)


def test_youtube_clip_fetcher_cache_deduplication(tmp_path, monkeypatch):
    from media.youtube_clip_fetcher import YouTubeClipFetcher

    mock_intel = MagicMock()
    mock_intel.search_videos.return_value = [
        {
            "video_id": "abc12345678",
            "title": "Malacca Strait Tankers",
            "channel": "Reuters",
            "url": "https://www.youtube.com/watch?v=abc12345678",
            "duration": 120.0,
        }
    ]
    mock_intel.get_transcript.return_value = [
        {"text": "Tanker ships cross the strait", "start": 20.0, "duration": 3.0}
    ]
    mock_intel.find_keyword_timestamps.return_value = [(18.5, 24.5)]

    fetcher = YouTubeClipFetcher(cache_dir=str(tmp_path), intel=mock_intel)
    download_calls = {"count": 0}

    def fake_download(url, start, end, tmp_dir, audio_only=False):
        download_calls["count"] += 1
        raw = os.path.join(tmp_dir, "raw.mp4")
        with open(raw, "wb") as f:
            f.write(b"raw")
        return raw

    def fake_run(cmd, **kwargs):
        out_path = cmd[-1]
        with open(out_path, "wb") as f:
            f.write(b"transcoded_h264")
        m = MagicMock()
        m.returncode = 0
        m.stderr = ""
        return m

    monkeypatch.setattr(fetcher, "_download_section", fake_download)
    monkeypatch.setattr("media.youtube_clip_fetcher.subprocess.run", fake_run)

    res1 = fetcher.fetch_video_segment("Malacca tanker", keywords=["tanker"], duration=6.0)
    assert res1["source_channel"] == "Reuters"
    assert os.path.isfile(res1["path"])
    assert download_calls["count"] == 1

    # Second call with same video & window must hit cache_index.json without downloading
    res2 = fetcher.fetch_video_segment("Malacca tanker", keywords=["tanker"], duration=6.0)
    assert res2["path"] == res1["path"]
    assert download_calls["count"] == 1

    idx_file = tmp_path / "cache_index.json"
    assert idx_file.is_file()
    idx_data = json.loads(idx_file.read_text(encoding="utf-8"))
    assert "abc12345678:18:24" in idx_data


def test_broll_stylizer_renders_both_modes():
    from plugins.youtube_broll_stylizer import render_youtube_broll_item

    canvas = Image.new("RGBA", (640, 360), (15, 20, 30, 255))
    out_pip = render_youtube_broll_item(
        canvas,
        {"t": 0.0, "until": 5.0, "path": "nonexistent.mp4", "mode": "archival_pip", "source_label": "BBC"},
        t=1.0,
    )
    assert out_pip.size == (640, 360)

    out_full = render_youtube_broll_item(
        canvas,
        {"t": 0.0, "until": 5.0, "path": "nonexistent.mp4", "mode": "full_bleed_dim", "dim_alpha": 0.5},
        t=1.0,
    )
    assert out_full.size == (640, 360)


def test_channel_profiles_and_non_docu_director():
    from core.channel_profiles import get_channel_profile
    from core.smart_director_v2 import DirectorConfig, SmartDirectorV2

    prof = get_channel_profile("MotivatebyM")
    assert prof.mode == "non_documentary"
    assert prof.broll_mode == "full_bleed_dim"

    script = (
        "Why do 80% of people quit right before a breakthrough? "
        "Discipline compounds quietly every single morning when nobody is watching."
    )
    doc = SmartDirectorV2(DirectorConfig()).direct(script, mode="non_documentary", channel="MotivatebyM")
    assert doc["meta"]["mode"] == "non_documentary"
    assert doc["meta"]["channel"] == "MotivatebyM"
    assert any("youtubeBroll" in sc for sc in doc["scenes"])
    assert any("mbIconBadge" in sc for sc in doc["scenes"])


def test_shorts_extractor_and_publish_pack(tmp_path):
    from export.publish_pack_builder import build_publish_pack, generate_youtube_metadata
    from export.shorts_extractor import extract_shorts_scene

    scenes = []
    for i in range(10):
        t0, t1 = i * 6.0, (i + 1) * 6.0
        txt = f"Fakta ke-{i}: 45% perdagangan global melewati jalur ini!" if i in (2, 3, 4) else f"Narasi bagian {i}."
        scenes.append({
            "start": t0,
            "end": t1,
            "caption": [{"t": t0, "until": t1, "text": txt}],
            "youtubeBroll": [{
                "t": t0,
                "until": t1,
                "path": "clip.mp4",
                "source_channel": "Al Jazeera",
                "source_title": "Global Trade",
                "url": "https://youtube.com/watch?v=xyz",
            }],
        })
    scene_data = {"meta": {"title": "Rahasia Selat Malaka", "genre": "geopolitics", "duration": 60.0}, "scenes": scenes}

    shorts_json = tmp_path / "scene_shorts_9x16.json"
    shorts_doc = extract_shorts_scene(scene_data, min_dur=35.0, max_dur=55.0, out_json_path=str(shorts_json))
    assert shorts_json.is_file()
    assert shorts_doc["meta"]["width"] == 1080
    assert shorts_doc["meta"]["height"] == 1920
    assert 35.0 <= shorts_doc["meta"]["duration"] <= 55.0
    assert shorts_doc["scenes"][0]["start"] == 0.0

    meta_txt = generate_youtube_metadata(scene_data, channel="sociopia")
    assert "00:00" in meta_txt
    assert "Al Jazeera" in meta_txt
    assert "[3 OPSI JUDUL]" in meta_txt

    dummy_mp4 = tmp_path / "main.mp4"
    dummy_mp4.write_bytes(b"mp4")
    pack = build_publish_pack(
        scene_data=scene_data,
        main_mp4=str(dummy_mp4),
        channel="sociopia",
        out_root=str(tmp_path / "publish_pack"),
    )
    assert os.path.isfile(pack["video_main"])
    assert os.path.isfile(pack["thumb_clean"])
    assert os.path.isfile(pack["thumb_hook_text"])
    assert os.path.isfile(pack["metadata_txt"])


def test_auto_media_fetcher_waterfall(tmp_path):
    from auto_media_fetcher import resolve_asset_waterfall

    res = resolve_asset_waterfall(
        query="malacca strait",
        beat_type="news_broll",
        media_dir=str(tmp_path / "media"),
        youtube_cache_dir=str(tmp_path / "yt_cache"),
        allow_offline_fallback=True,
        fetcher=MagicMock(
            lookup_cached_by_query=MagicMock(return_value=None),
            fetch_video_segment=MagicMock(return_value={}),
        ),
    )
    assert res["kind"] == "procedural"
    assert os.path.isfile(res["path"])
