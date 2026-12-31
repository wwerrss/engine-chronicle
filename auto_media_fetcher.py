# -*- coding: utf-8 -*-
"""
auto_media_fetcher.py - Pencari Otomatis Foto Tokoh, Dokumen, & Arsip Sejarah
"""
from __future__ import annotations
import logging

import argparse
import hashlib
import html
import io
import json
import os
import re
import urllib.parse
import urllib.request
from typing import Any, Dict, Optional, Tuple
from PIL import Image
logger = logging.getLogger(__name__)

USER_AGENT = "ChronicleDocumentaryEngine/4.0 (Educational Documentary Production)"


def _clean_html(raw: str) -> str:
    txt = re.sub(r"<[^>]+>", " ", str(raw or ""))
    txt = html.unescape(txt)
    return re.sub(r"\s+", " ", txt).strip()[:90]


def _http_get_json(url: str, timeout: float = 12.0) -> Optional[Dict[str, Any]]:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="ignore"))
    except Exception as _exc:
        logger.warning("[_http_get_json] gagal mengunduh/mengambil data jaringan: %s", _exc)
        return None


def _download_and_save_image(img_url: str, out_path: str, timeout: float = 15.0) -> bool:
    try:
        req = urllib.request.Request(img_url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read()
        im = Image.open(io.BytesIO(data))
        if im.width < 120 or im.height < 120:
            return False
        rgb_im = im.convert("RGB")
        # Tolak gambar/grafik siluet yang hampir seluruhnya hitam pekat
        px = list(rgb_im.resize((32, 32)).getdata())
        mean_luma = sum((r + g + b) / 3.0 for r, g, b in px) / len(px)
        if mean_luma < 22.0:
            return False
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        rgb_im.save(out_path, "JPEG", quality=92)
        return True
    except Exception as _exc:
        logger.warning("[_download_and_save_image] gagal mengunduh/mengambil data jaringan: %s", _exc)
        return False


def _search_wikipedia_portrait(query: str, lang: str = "id") -> Optional[Tuple[str, str]]:
    q_enc = urllib.parse.quote(query.strip())
    search_url = f"https://{lang}.wikipedia.org/w/api.php?action=query&list=search&srsearch={q_enc}&srlimit=3&format=json"
    res = _http_get_json(search_url)
    for h in ((res or {}).get("query") or {}).get("search") or []:
        title = h.get("title")
        if not title:
            continue
        t_enc = urllib.parse.quote(title.replace(" ", "_"))
        sdata = _http_get_json(f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/{t_enc}") or {}
        img_url = (sdata.get("originalimage") or {}).get("source") or (sdata.get("thumbnail") or {}).get("source")
        if img_url and not img_url.lower().endswith(".svg"):
            return (img_url, f"Wikipedia ({lang.upper()}) / {title}")
    return None


def _search_wikimedia_commons(query: str) -> Optional[Tuple[str, str]]:
    q_enc = urllib.parse.quote(f"filetype:bitmap {query.strip()}")
    api_url = (
        "https://commons.wikimedia.org/w/api.php?"
        f"action=query&generator=search&gsrsearch={q_enc}&gsrnamespace=6&gsrlimit=6"
        "&prop=imageinfo&iiprop=url|extmetadata&iiurlwidth=1280&format=json"
    )
    res = _http_get_json(api_url)
    pages = ((res or {}).get("query") or {}).get("pages") or {}
    for p in sorted(pages.values(), key=lambda x: x.get("index", 999)):
        iinfo = p.get("imageinfo") or []
        if not iinfo:
            continue
        ii = iinfo[0]
        img_url = ii.get("thumburl") or ii.get("url")
        if not img_url:
            continue
        meta = ii.get("extmetadata") or {}
        artist = _clean_html((meta.get("Artist") or {}).get("value", ""))
        lic = _clean_html((meta.get("LicenseShortName") or {}).get("value", "Wikimedia Commons"))
        parts = [x for x in (artist, lic) if x]
        credit = "Wikimedia Commons" + (f" ({' - '.join(parts)})" if parts else "")
        return (img_url, credit)
    return None


def _search_web_fallback(query: str) -> Optional[Tuple[str, str]]:
    try:
        try:
            from ddgs import DDGS
        except ImportError:
            from duckduckgo_search import DDGS
        with DDGS() as ddgs:
            for r in ddgs.images(query, max_results=5):
                u = r.get("image")
                if u and u.startswith("http"):
                    return (u, f"Web / {r.get('source') or 'Web Archive'}")
    except Exception as _exc:
        logger.warning("[_search_web_fallback] gagal memuat modul opsional (duckduckgo_search): %s", _exc)
        pass
    return None


def fetch_media_for_query(query: str, media_dir: str = "media", prefer_portrait: bool = False) -> Optional[Tuple[str, str]]:
    os.makedirs(media_dir, exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "_", query.lower()).strip("_")[:40]
    h = hashlib.md5(query.strip().lower().encode("utf-8")).hexdigest()[:8]
    out_file = os.path.join(media_dir, f"{slug}_{h}.jpg")
    meta_file = out_file + ".json"

    if os.path.isfile(out_file) and os.path.getsize(out_file) > 1024:
        credit = "Wikimedia Commons"
        if os.path.isfile(meta_file):
            try:
                credit = json.load(open(meta_file, encoding="utf-8")).get("credit", credit)
            except Exception as _exc:
                logger.warning("[fetch_media_for_query] gagal memproses data JSON: %s", _exc)
                pass
        return (out_file.replace("\\", "/"), credit)

    order = (
        [_search_wikipedia_portrait(query, "id"), _search_wikipedia_portrait(query, "en"), _search_wikimedia_commons(query), _search_web_fallback(query)]
        if prefer_portrait else
        [_search_wikimedia_commons(query), _search_wikipedia_portrait(query, "en"), _search_wikipedia_portrait(query, "id"), _search_web_fallback(query)]
    )
    for cand in order:
        if cand and _download_and_save_image(cand[0], out_file):
            with open(meta_file, "w", encoding="utf-8") as mf:
                json.dump({"query": query, "url": cand[0], "credit": cand[1]}, mf, ensure_ascii=False)
            return (out_file.replace("\\", "/"), cand[1])
    return None



def _generate_editorial_fallback(query: str, out_path: str) -> str:
    """Bangkitkan kartu arsip lokal beresolusi HD jika koneksi internet tidak tersedia."""
    from PIL import ImageDraw, ImageFont
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    im = Image.new("RGB", (800, 800), (28, 32, 42))
    d = ImageDraw.Draw(im)
    d.rectangle([28, 28, 772, 772], outline=(212, 175, 55), width=4)
    d.rectangle([44, 44, 756, 756], outline=(90, 100, 120), width=1)
    initials = "".join([w[0].upper() for w in query.split()[:2] if w]) or "AR"
    try:
        from assets import get_font
        font_big = get_font("serif_bold", 140)
        font_sm = get_font("sans_bold", 28)
    except Exception:
        font_big = ImageFont.load_default()
        font_sm = ImageFont.load_default()
    for fname, sz, target in [("PlayfairDisplay-Bold.ttf", 140, "big"), ("Inter-Bold.ttf", 28, "sm")]:
        fp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "fonts", fname)
        if os.path.isfile(fp):
            try:
                if target == "big":
                    font_big = ImageFont.truetype(fp, sz)
                else:
                    font_sm = ImageFont.truetype(fp, sz)
            except Exception as _exc:
                logger.warning("[_generate_editorial_fallback] gagal memuat font: %s", _exc)
                pass
    d.text((400, 340), initials, font=font_big, fill=(235, 195, 95), anchor="mm")
    d.text((400, 490), query.upper()[:34], font=font_sm, fill=(220, 226, 236), anchor="mm")
    d.text((400, 540), "CHRONICLE ARCHIVAL RECORD", font=font_sm, fill=(140, 155, 175), anchor="mm")
    im.save(out_path, "JPEG", quality=92)
    return out_path.replace("\\", "/")




def resolve_asset_waterfall(
    query: str,
    beat_type: str = "static_photo",
    media_dir: str = "media",
    youtube_cache_dir: str = "assets/youtube_cache",
    keywords: Optional[list] = None,
    duration: float = 6.0,
    allow_offline_fallback: bool = True,
    fetcher: Optional[Any] = None,
) -> Dict[str, Any]:
    """
    Waterfall Hybrid Asset Resolver:
      1. Cek cache YouTube (`assets/youtube_cache/cache_index.json`).
      2. Jika beat_type statis/historis (`biography`, `historical_doc`, `static_photo`) -> Wikimedia/Wikipedia.
      3. Jika beat_type dinamis (`news_broll`, `modern_event`, `non_docu_bg`, `youtube_broll`) atau static gagal -> YouTubeClipFetcher.
      4. Fallback prosedural/editorial lokal jika offline atau rate-limited.
    """
    q = str(query or "").strip()
    btype = str(beat_type or "static_photo").strip().lower()
    if not q:
        return {"kind": "procedural", "path": "", "source_channel": "Procedural", "source_title": ""}

    yt_fetcher = fetcher
    if yt_fetcher is None:
        try:
            from media.youtube_clip_fetcher import YouTubeClipFetcher
            yt_fetcher = YouTubeClipFetcher(cache_dir=youtube_cache_dir)
        except Exception as exc:
            logger.warning("[resolve_asset_waterfall] gagal memuat YouTubeClipFetcher: %s", exc)
            yt_fetcher = None

    # 1. Existing YouTube cache
    if yt_fetcher is not None:
        try:
            cached = yt_fetcher.lookup_cached_by_query(q, cache_dir=youtube_cache_dir, kind="video")
            if cached and cached.get("path") and os.path.isfile(cached["path"]):
                return {
                    "kind": "video",
                    "path": cached["path"],
                    "source_channel": cached.get("source_channel", "YouTube Cache"),
                    "source_title": cached.get("source_title", q),
                    "url": cached.get("url", ""),
                    "start": float(cached.get("start", 0.0)),
                    "end": float(cached.get("end", duration)),
                }
        except Exception as exc:
            logger.warning("[resolve_asset_waterfall] lookup cache gagal: %s", exc)

    # 2. Static archival photo if beat is static/historical
    static_types = {"biography", "historical_doc", "static_photo"}
    if btype in static_types:
        found_img = fetch_media_for_query(q, media_dir=media_dir, prefer_portrait=(btype == "biography"))
        if found_img:
            return {
                "kind": "image",
                "path": found_img[0],
                "source_channel": found_img[1],
                "source_title": q,
                "url": "",
            }

    # 3. Dynamic YouTube B-Roll
    dynamic_types = {"news_broll", "modern_event", "non_docu_bg", "youtube_broll"}
    if yt_fetcher is not None and (btype in dynamic_types or btype in static_types):
        try:
            seg = yt_fetcher.fetch_video_segment(
                q,
                keywords=keywords or [w for w in q.split() if len(w) > 2],
                duration=duration,
                cache_dir=youtube_cache_dir,
            )
            if seg and seg.get("path"):
                return {
                    "kind": "video",
                    "path": seg["path"],
                    "source_channel": seg.get("source_channel", "YouTube"),
                    "source_title": seg.get("source_title", q),
                    "url": seg.get("url", ""),
                    "start": float(seg.get("start", 0.0)),
                    "end": float(seg.get("end", duration)),
                }
        except Exception as exc:
            logger.warning("[resolve_asset_waterfall] YouTubeClipFetcher gagal: %s", exc)

    # 4. Procedural / Editorial fallback
    if allow_offline_fallback:
        slug = re.sub(r"[^a-z0-9]+", "_", q.lower()).strip("_")[:32] or "item"
        fb_path = os.path.join(media_dir, f"archive_{slug}.jpg")
        return {
            "kind": "procedural",
            "path": _generate_editorial_fallback(q, fb_path),
            "source_channel": "Chronicle Procedural Fallback",
            "source_title": q,
            "url": "",
        }
    return {"kind": "procedural", "path": "", "source_channel": "Procedural", "source_title": q}


def resolve_scene_media(
    scene_path: str,
    media_dir: str = "media",
    allow_offline_fallback: bool = True,
    doc: Optional[Dict[str, Any]] = None,
) -> int:
    if doc is None:
        with open(scene_path, "r", encoding="utf-8") as f:
            doc = json.load(f)

    fetched = 0
    changed = False
    for sc in doc.get("scenes", []) or []:
        for key in ("archiveFrame", "image", "leaderCallout", "polaroidCard", "profileDossier"):
            items = sc.get(key)
            if not isinstance(items, list):
                continue
            for it in items:
                if not isinstance(it, dict):
                    continue
                path_field = "photo" if key == "profileDossier" else "src"
                src = str(it.get(path_field, "")).strip()
                query = str(it.get("query") or it.get("search") or it.get("name") or "").strip()
                if (src and os.path.isfile(src)) or not query:
                    continue
                print(f"[AUTO-MEDIA] Mencari '{query}' ({key})...")
                found = fetch_media_for_query(query, media_dir=media_dir, prefer_portrait=(key in ("leaderCallout", "image", "profileDossier")))
                if found:
                    it[path_field] = found[0]
                    if not it.get("source"):
                        it["source"] = found[1]
                    fetched += 1
                    changed = True
                    print(f"             -> OK: {found[0]} | {found[1]}")
                elif allow_offline_fallback:
                    slug = re.sub(r"[^a-z0-9]+", "_", query.lower()).strip("_")[:32] or "item"
                    fb_path = os.path.join(media_dir, f"archive_{slug}.jpg")
                    it[path_field] = _generate_editorial_fallback(query, fb_path)
                    it.setdefault("source", "Chronicle Archival Generator")
                    fetched += 1
                    changed = True
                    print(f"             -> FALLBACK LOKAL: {it[path_field]}")

        for bkey in ("youtubeBroll", "videoOverlay"):
            bitems = sc.get(bkey)
            if not isinstance(bitems, list):
                continue
            for it in bitems:
                if not isinstance(it, dict):
                    continue
                bpath = str(it.get("path") or it.get("src") or "").strip()
                query = str(it.get("query") or it.get("search") or "").strip()
                if (bpath and os.path.isfile(bpath)) or not query:
                    continue
                btype = str(it.get("beat_type") or ("non_docu_bg" if it.get("mode") == "full_bleed_dim" else "news_broll"))
                dur = max(2.0, float(it.get("until", sc.get("end", 6.0)) or 6.0) - float(it.get("t", sc.get("start", 0.0)) or 0.0))
                res = resolve_asset_waterfall(
                    query,
                    beat_type=btype,
                    media_dir=media_dir,
                    keywords=it.get("keywords"),
                    duration=min(12.0, dur),
                    allow_offline_fallback=allow_offline_fallback,
                )
                if res.get("kind") == "video" and res.get("path"):
                    it["path"] = res["path"]
                    it.setdefault("source_label", res.get("source_channel", "YouTube"))
                    it.setdefault("source_channel", res.get("source_channel", "YouTube"))
                    it.setdefault("source_title", res.get("source_title", query))
                    if res.get("url"):
                        it.setdefault("url", res["url"])
                    fetched += 1
                    changed = True

    if changed:
        with open(scene_path, "w", encoding="utf-8") as f:
            json.dump(doc, f, indent=2, ensure_ascii=False)
    return fetched


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--scene", required=True)
    ap.add_argument("--media-dir", default="media")
    args = ap.parse_args()
    print(f"[SELESAI] {resolve_scene_media(args.scene, args.media_dir)} media disiapkan.")
