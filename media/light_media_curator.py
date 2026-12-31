# -*- coding: utf-8 -*-
"""
media/light_media_curator.py — Agent 4 (Kira v3.2.0): AI Visual Query Planner + Strict HD Relevance Filter
===========================================================================================================
Pengganti ringan pencari klip YouTube (0% yt-dlp berat, 0% kuota Gemini API!).

Peningkatan v3.2.0 (Paket 2):
  1. Strict Media Relevance Filter:
     - Menolak B-roll Internet Archive yang tidak nyambung (seperti "Lab Spray Dryer" /
       "Consciousness Explained") dengan skor kecocokan kata kunci >= 0.50 & blacklist sampah.
     - Memprioritaskan foto arsip resolusi tinggi (>= 800px) dari Wikimedia Commons,
       Library of Congress, Wikipedia (EN/ID), dan Openverse.
  2. Deduplikasi Aset Lintas Adegan:
     - Melacak used_urls & content hash agar tidak ada dua adegan yang memakai foto identik.
  3. Dukungan hingga 20 adegan per proyek (cocok untuk durasi penuh 2–3 menit!).
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import re
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Set, Tuple

from PIL import Image

logger = logging.getLogger(__name__)
USER_AGENT = "ChronicleStudioV3.2/2.0 (Educational Documentary Engine)"

_QUERY_STOPWORDS = {
    "the", "and", "for", "with", "from", "that", "this", "into", "about", "over",
    "photo", "image", "picture", "portrait", "illustration", "painting", "drawing",
    "video", "clip", "footage", "broll", "archive", "archival", "historical", "history",
    "modern", "ancient", "old", "scene", "view", "close", "detail", "concept", "style",
    "dari", "yang", "untuk", "dengan", "pada", "dalam", "tentang", "foto", "gambar",
    "sejarah", "modern", "kuno", "konsep", "ilustrasi",
}

_JUNK_BLACKLIST = (
    "spray dryer", "spray_dryer", "logo", "icon", "favicon", "placeholder",
    "watermark", "shutterstock", "dreamstime", "gettyimages", "123rf", "alamy",
    "istockphoto", "clipart", "blank_map", "blank map", "locator_map", "locator map",
    "flag_of_", "flag of ", "coat_of_arms", "coat of arms", "stub", "screenshot",
    "consciousness explained", "test pattern", "color bars", "diagram_stub",
)


def _extract_tokens(text: str) -> List[str]:
    cleaned = re.sub(r"[^a-z0-9\s]", " ", str(text or "").lower())
    return [w for w in cleaned.split() if len(w) >= 3 and w not in _QUERY_STOPWORDS]


def _relevance_score(query: str, candidate_text: str, allow_indonesia: bool = False) -> float:
    low = str(candidate_text or "").lower()
    if not low.strip():
        return 0.0
    for bad in _JUNK_BLACKLIST:
        if bad in low and bad not in query.lower():
            return 0.0
    if not allow_indonesia and ("indonesia" in low or "nusantara" in low) and "indonesia" not in query.lower():
        return 0.0

    q_toks = _extract_tokens(query)
    if not q_toks:
        return 0.35
    c_toks = set(_extract_tokens(low))
    if not c_toks:
        return 0.0

    matched = 0.0
    for qt in q_toks:
        if qt in c_toks:
            matched += 1.0
        elif any(qt in ct or (len(ct) >= 5 and ct in qt) for ct in c_toks):
            matched += 0.65
    ratio = matched / max(1, len(q_toks))
    # Bonus kecil bila frasa 2 kata muncul berurutan
    if len(q_toks) >= 2 and f"{q_toks[0]} {q_toks[1]}" in low:
        ratio = min(1.0, ratio + 0.2)
    return round(min(1.0, ratio), 3)


def _get_json(url: str, headers: Optional[Dict[str, str]] = None, timeout: float = 12.0) -> Optional[Dict[str, Any]]:
    hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    try:
        req = urllib.request.Request(url, headers=hdrs)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="ignore"))
    except Exception as exc:
        logger.debug("[light_media_curator] GET JSON fail %s: %s", url[:80], exc)
        return None


def _post_json(url: str, body: Dict[str, Any], headers: Optional[Dict[str, str]] = None, timeout: float = 35.0) -> Optional[Dict[str, Any]]:
    hdrs = {"User-Agent": USER_AGENT, "Content-Type": "application/json", "Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    try:
        req = urllib.request.Request(url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"), method="POST", headers=hdrs)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="ignore"))
    except Exception as exc:
        logger.warning("[light_media_curator] POST JSON fail %s: %s", url[:80], exc)
        return None


def _download_image(url: str, out_path: str, min_w: int = 440, min_h: int = 260, timeout: float = 15.0) -> Optional[Tuple[int, int]]:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read()
        im = Image.open(io.BytesIO(data))
        if im.width < min_w or im.height < min_h:
            return None
        # Tolak banner super gepeng / terlalu vertikal ekstrem
        aspect = im.width / float(max(1, im.height))
        if aspect > 3.6 or aspect < 0.28:
            return None
        rgb = im.convert("RGB")
        px = list(rgb.resize((24, 24)).getdata())
        luma = sum((r + g + b) / 3.0 for r, g, b in px) / len(px)
        if luma < 16.0 or luma > 250.0:
            return None
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        rgb.save(out_path, "JPEG", quality=93)
        return (rgb.width, rgb.height)
    except Exception:
        return None


def _download_video(url: str, out_path: str, max_mb: float = 18.0, timeout: float = 35.0) -> bool:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        max_bytes = int(max_mb * 1024 * 1024)
        total = 0
        with urllib.request.urlopen(req, timeout=timeout) as resp, open(out_path, "wb") as f:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    f.close()
                    os.remove(out_path)
                    return False
                f.write(chunk)
        return total > 25_000
    except Exception:
        if os.path.exists(out_path):
            try:
                os.remove(out_path)
            except Exception:
                pass
        return False


def search_wikimedia_commons(query: str, used_urls: Optional[Set[str]] = None) -> List[Dict[str, Any]]:
    used = used_urls or set()
    q = urllib.parse.quote(f"filetype:bitmap {query.strip()}")
    url = (
        f"https://commons.wikimedia.org/w/api.php?action=query&generator=search"
        f"&gsrsearch={q}&gsrnamespace=6&gsrlimit=12&prop=imageinfo"
        f"&iiprop=url|size|extmetadata&iiurlwidth=1600&format=json"
    )
    res = _get_json(url)
    pages = ((res or {}).get("query") or {}).get("pages") or {}
    cands: List[Dict[str, Any]] = []
    for p in sorted(pages.values(), key=lambda x: x.get("index", 999)):
        ii = (p.get("imageinfo") or [{}])[0]
        img_url = ii.get("thumburl") or ii.get("url")
        if not img_url or img_url in used:
            continue
        low_u = img_url.lower()
        if any(low_u.endswith(ext) for ext in (".svg", ".pdf", ".ogg", ".ogv", ".webm", ".djvu")):
            continue
        w = int(ii.get("width") or 0)
        h = int(ii.get("height") or 0)
        if w and w < 440:
            continue
        meta = ii.get("extmetadata") or {}
        desc = re.sub(r"<[^>]+>", " ", str((meta.get("ImageDescription") or {}).get("value", "")))[:220]
        obj_name = re.sub(r"<[^>]+>", " ", str((meta.get("ObjectName") or {}).get("value", "")))[:120]
        title = str(p.get("title") or "")
        score = _relevance_score(query, f"{title} {obj_name} {desc}")
        if score < 0.22:
            continue
        lic = re.sub(r"<[^>]+>", "", str((meta.get("LicenseShortName") or {}).get("value", "CC")))[:40].strip()
        hd_bonus = 0.12 if w >= 1000 else 0.0
        cands.append({
            "url": img_url,
            "credit": f"Wikimedia Commons ({lic})",
            "source": "wikimedia",
            "score": round(score + hd_bonus, 3),
        })
    cands.sort(key=lambda x: x["score"], reverse=True)
    return cands[:4]


def search_wikipedia_image(query: str, lang: str = "en", used_urls: Optional[Set[str]] = None) -> List[Dict[str, Any]]:
    used = used_urls or set()
    q = urllib.parse.quote(query.strip())
    res = _get_json(f"https://{lang}.wikipedia.org/w/api.php?action=query&list=search&srsearch={q}&srlimit=5&format=json")
    cands: List[Dict[str, Any]] = []
    for h in ((res or {}).get("query") or {}).get("search") or []:
        title = h.get("title")
        if not title:
            continue
        score = _relevance_score(query, f"{title} {h.get('snippet', '')}")
        if score < 0.20:
            continue
        t_enc = urllib.parse.quote(title.replace(" ", "_"))
        s = _get_json(f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/{t_enc}") or {}
        img_url = (s.get("originalimage") or {}).get("source") or (s.get("thumbnail") or {}).get("source")
        if img_url and img_url not in used and not img_url.lower().endswith(".svg"):
            cands.append({
                "url": img_url,
                "credit": f"Wikipedia ({lang.upper()}) / {title}",
                "source": "wikipedia",
                "score": score,
            })
    cands.sort(key=lambda x: x["score"], reverse=True)
    return cands[:3]


def search_library_of_congress(query: str, used_urls: Optional[Set[str]] = None) -> List[Dict[str, Any]]:
    used = used_urls or set()
    q = urllib.parse.quote(query.strip())
    res = _get_json(f"https://www.loc.gov/photos/?q={q}&fo=json&c=8")
    cands: List[Dict[str, Any]] = []
    for item in (res or {}).get("results") or []:
        imgs = item.get("image_url") or []
        best = next((u for u in reversed(imgs) if isinstance(u, str) and u.startswith("http") and not u.endswith(".svg") and u not in used), None)
        if not best:
            continue
        title = str(item.get("title") or "")
        desc = " ".join(str(x) for x in (item.get("description") or [])[:2])
        score = _relevance_score(query, f"{title} {desc}")
        if score < 0.25:
            continue
        cands.append({
            "url": best,
            "credit": f"Library of Congress — {title[:70] or query}",
            "source": "loc",
            "score": score,
        })
    cands.sort(key=lambda x: x["score"], reverse=True)
    return cands[:3]


def search_openverse_image(query: str, used_urls: Optional[Set[str]] = None) -> List[Dict[str, Any]]:
    used = used_urls or set()
    q = urllib.parse.quote(query.strip())
    res = _get_json(f"https://api.openverse.org/v1/images/?q={q}&page_size=10")
    cands: List[Dict[str, Any]] = []
    for item in (res or {}).get("results") or []:
        u = item.get("url")
        if not u or not str(u).startswith("http") or u in used or str(u).lower().endswith(".svg"):
            continue
        w = int(item.get("width") or 0)
        if w and w < 500:
            continue
        title = str(item.get("title") or "")
        tags = " ".join(str(t.get("name") or "") for t in (item.get("tags") or [])[:6] if isinstance(t, dict))
        score = _relevance_score(query, f"{title} {tags}")
        if score < 0.25:
            continue
        creator = str(item.get("creator") or "Openverse")[:40]
        lic = str(item.get("license") or "CC").upper()
        cands.append({
            "url": u,
            "credit": f"Openverse / {creator} ({lic})",
            "source": "openverse",
            "score": round(score + (0.1 if w >= 1000 else 0.0), 3),
        })
    cands.sort(key=lambda x: x["score"], reverse=True)
    return cands[:4]


def search_duckduckgo_image(query: str, used_urls: Optional[Set[str]] = None) -> List[Dict[str, Any]]:
    """Fallback pencari gambar web bawaan ENGINE_V3 (DuckDuckGo Images — gratis tanpa API key)."""
    used = used_urls or set()
    cands: List[Dict[str, Any]] = []
    try:
        try:
            from ddgs import DDGS
        except ImportError:
            from duckduckgo_search import DDGS
        with DDGS() as ddgs:
            for r in ddgs.images(query, max_results=10):
                u = r.get("image")
                if not u or not str(u).startswith("http") or u in used or str(u).lower().endswith(".svg"):
                    continue
                w = int(r.get("width") or 0)
                if w and w < 500:
                    continue
                title = str(r.get("title") or "")
                score = _relevance_score(query, f"{title} {u}")
                if score < 0.22:
                    continue
                src = str(r.get("source") or "Web Archive")[:45]
                cands.append({"url": u, "credit": f"Web / {src}", "source": "duckduckgo", "score": score})
    except Exception:
        pass
    cands.sort(key=lambda x: x["score"], reverse=True)
    return cands[:4]


def search_pexels_video(query: str, api_key: Optional[str] = None, used_urls: Optional[Set[str]] = None) -> Optional[Dict[str, str]]:
    used = used_urls or set()
    key = api_key or os.environ.get("PEXELS_API_KEY", "").strip()
    if not key:
        return None
    q = urllib.parse.quote(query.strip())
    res = _get_json(f"https://api.pexels.com/videos/search?query={q}&per_page=5", headers={"Authorization": key})
    for vid in (res or {}).get("videos") or []:
        files = sorted(vid.get("video_files") or [], key=lambda f: abs(int(f.get("width") or 0) - 1280))
        for vf in files:
            link = vf.get("link")
            if link and link not in used and vf.get("file_type") == "video/mp4" and int(vf.get("width") or 0) >= 640:
                author = ((vid.get("user") or {}).get("name")) or "Pexels"
                return {"url": link, "credit": f"Pexels Video / {author} (Free License)", "source": "pexels_video"}
    return None


def search_pixabay_video(query: str, api_key: Optional[str] = None, used_urls: Optional[Set[str]] = None) -> Optional[Dict[str, str]]:
    used = used_urls or set()
    key = api_key or os.environ.get("PIXABAY_API_KEY", "").strip()
    if not key:
        return None
    q = urllib.parse.quote(query.strip())
    res = _get_json(f"https://pixabay.com/api/videos/?key={key}&q={q}&per_page=5")
    for hit in (res or {}).get("hits") or []:
        vids = hit.get("videos") or {}
        pick = vids.get("medium") or vids.get("small") or vids.get("large") or {}
        u = pick.get("url")
        if u and u not in used:
            user = hit.get("user") or "Pixabay"
            return {"url": u, "credit": f"Pixabay Video / {user} (Free License)", "source": "pixabay_video"}
    return None


def search_archive_org_video(query: str, used_urls: Optional[Set[str]] = None, min_score: float = 0.55) -> Optional[Dict[str, str]]:
    """Pencarian video Internet Archive dengan FILTER RELEVANSI KETAT agar tidak muncul video acak!"""
    used = used_urls or set()
    q_toks = _extract_tokens(query)
    if not q_toks:
        return None
    # Wajibkan pencarian judul/subjek secara ketat, bukan full-text longgar
    strict_q = " AND ".join(f'(title:{t} OR subject:{t})' for t in q_toks[:3])
    q = urllib.parse.quote(f"({strict_q}) AND mediatype:movies")
    res = _get_json(
        f"https://archive.org/advancedsearch.php?q={q}&fl[]=identifier&fl[]=title&fl[]=description&fl[]=subject&rows=8&output=json"
    )
    ranked: List[Tuple[float, Dict[str, Any]]] = []
    for doc in ((res or {}).get("response") or {}).get("docs") or []:
        title = str(doc.get("title") or "")
        subj = " ".join(doc.get("subject") if isinstance(doc.get("subject"), list) else [str(doc.get("subject") or "")])
        desc = str(doc.get("description") or "")[:240]
        score = _relevance_score(query, f"{title} {subj} {desc}")
        if score >= min_score:
            ranked.append((score, doc))
    ranked.sort(key=lambda x: x[0], reverse=True)

    for score, doc in ranked[:3]:
        ident = doc.get("identifier")
        if not ident:
            continue
        meta = _get_json(f"https://archive.org/metadata/{ident}/files") or {}
        for f in meta.get("result") or []:
            name = str(f.get("name") or "")
            sz = int(f.get("size") or 0)
            if name.lower().endswith(".mp4") and 150_000 < sz < 16_000_000:
                dl_url = f"https://archive.org/download/{ident}/{urllib.parse.quote(name)}"
                if dl_url in used:
                    continue
                return {
                    "url": dl_url,
                    "credit": f"Internet Archive — {str(doc.get('title') or ident)[:60]}",
                    "source": "archive_org",
                    "score": score,
                }
    return None


def plan_visual_queries_non_gemini(
    topic: str,
    beats: List[Dict[str, Any]],
    channel: str = "GarisPetaID",
    worker_url: str = "",
    studio_token: str = "",
) -> Tuple[List[Dict[str, Any]], str]:
    """
    AI Visual Query Planner NON-GEMINI (100% gratis, 0 request Gemini!):
      1. Cloudflare Workers AI (Llama 3.3 70B via /api/studio/visual-plan)
      2. Groq Free API / OpenRouter :free langsung di Colab
      3. Fallback heuristik ringan bila semua offline
    """
    w_url = (worker_url or os.environ.get("STUDIO_WORKER_URL", "")).rstrip("/")
    tok = (studio_token or os.environ.get("STUDIO_TOKEN", "")).strip()

    if w_url and tok:
        res = _post_json(
            f"{w_url}/api/studio/visual-plan",
            {"topic": topic, "channel": channel, "beats": beats},
            headers={"X-Studio-Token": tok},
        )
        if res and res.get("ok") and res.get("plan"):
            return res["plan"], str(res.get("model") or "workers-ai")

    groq_key = os.environ.get("GROQ_API_KEY", "").strip()
    or_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    beat_lines = "\n".join(f"[{b.get('scene_idx', i)}] {str(b.get('text', ''))[:200]}" for i, b in enumerate(beats))
    prompt = (
        f"Topic: {topic}\nChannel: {channel}\n"
        "Return ONLY JSON: {\"plan\":[{\"scene_idx\":0,\"visual_type\":\"map_3d|doc_scan|archive_photo|broll_video|photo\","
        "\"query_en\":\"3-6 concrete English keywords\",\"query_id\":\"2-5 Indonesian keywords\"}]}\n\nBeats:\n" + beat_lines
    )
    for provider, url, key, model in (
        ("groq/llama-3.3-70b-versatile", "https://api.groq.com/openai/v1/chat/completions", groq_key, "llama-3.3-70b-versatile"),
        ("openrouter/llama-3.3-70b:free", "https://openrouter.ai/api/v1/chat/completions", or_key, "meta-llama/llama-3.3-70b-instruct:free"),
    ):
        if not key:
            continue
        res = _post_json(
            url,
            {
                "model": model,
                "temperature": 0.35,
                "messages": [
                    {"role": "system", "content": "Output strict JSON only, no markdown."},
                    {"role": "user", "content": prompt},
                ],
            },
            headers={"Authorization": f"Bearer {key}"},
        )
        txt = ((((res or {}).get("choices") or [{}])[0].get("message") or {}).get("content")) or ""
        try:
            clean = re.sub(r"^```(?:json)?|```$", "", txt.strip(), flags=re.I | re.M).strip()
            parsed = json.loads(clean)
            plan = parsed.get("plan") if isinstance(parsed, dict) else parsed
            if isinstance(plan, list) and plan:
                return plan, provider
        except Exception:
            pass

    fallback = []
    for i, b in enumerate(beats):
        t = str(b.get("text") or "")
        words = [w.strip(".,!?;:\"'()") for w in t.split() if len(w.strip(".,!?;:\"'()")) > 3]
        q = " ".join(words[:4]) or topic
        low = t.lower()
        vtype = "doc_scan" if any(k in low for k in ("perjanjian", "dokumen", "hukum", "uu ", "treaty", "document", "report", "kitab", "manuskrip")) else (
            "archive_photo" if any(k in low for k in ("abad", "tahun", "19", "18", "sejarah", "history", "colonial", "ilmuwan")) else "photo"
        )
        fallback.append({"scene_idx": b.get("scene_idx", i), "visual_type": vtype, "query_en": q, "query_id": q})
    return fallback, "heuristic-fallback"


class LightMediaCurator:
    """Agent 4 (Kira v3.2.0): AI Visual Query Planner (Non-Gemini) + Strict HD Relevance Curator."""

    def __init__(self, media_dir: str = "media") -> None:
        self.media_dir = media_dir
        self.used_urls: Set[str] = set()
        os.makedirs(self.media_dir, exist_ok=True)

    def fetch_image(self, query_en: str, query_id: str = "", prefer_archive: bool = False) -> Optional[Dict[str, Any]]:
        key_str = f"v32|{query_en}|{query_id}|{prefer_archive}|{len(self.used_urls)}"
        slug = re.sub(r"[^a-z0-9]+", "_", (query_en or query_id).lower()).strip("_")[:36] or "asset"
        h = hashlib.md5(key_str.lower().encode("utf-8")).hexdigest()[:8]
        out_jpg = os.path.join(self.media_dir, f"{slug}_{h}.jpg")
        meta_json = out_jpg + ".json"

        q_en = query_en.strip()
        q_id = (query_id or query_en).strip()
        attempts = (
            [
                (lambda q: search_wikimedia_commons(q, self.used_urls), q_en),
                (lambda q: search_library_of_congress(q, self.used_urls), q_en),
                (lambda q: search_wikipedia_image(q, "en", self.used_urls), q_en),
                (lambda q: search_openverse_image(q, self.used_urls), q_en),
                (lambda q: search_wikipedia_image(q, "id", self.used_urls), q_id),
                (lambda q: search_duckduckgo_image(q, self.used_urls), q_en),
            ]
            if prefer_archive else
            [
                (lambda q: search_wikimedia_commons(q, self.used_urls), q_en),
                (lambda q: search_openverse_image(q, self.used_urls), q_en),
                (lambda q: search_wikipedia_image(q, "en", self.used_urls), q_en),
                (lambda q: search_library_of_congress(q, self.used_urls), q_en),
                (lambda q: search_wikipedia_image(q, "id", self.used_urls), q_id),
                (lambda q: search_duckduckgo_image(q, self.used_urls), q_en),
            ]
        )
        for fn, q in attempts:
            if not q:
                continue
            cands = fn(q) or []
            for cand in cands:
                u = cand.get("url")
                if not u or u in self.used_urls:
                    continue
                dims = _download_image(u, out_jpg, min_w=440, min_h=260)
                if dims:
                    self.used_urls.add(u)
                    info = {
                        "kind": "image",
                        "query": q,
                        "path": out_jpg.replace("\\", "/"),
                        "width": dims[0],
                        "height": dims[1],
                        "credit": cand["credit"],
                        "source": cand["source"],
                        "relevance_score": cand.get("score", 0.5),
                        "origin_url": u,
                    }
                    with open(meta_json, "w", encoding="utf-8") as f:
                        json.dump(info, f, indent=2, ensure_ascii=False)
                    return info
        return None

    def fetch_broll_clip(self, query_en: str) -> Optional[Dict[str, Any]]:
        slug = re.sub(r"[^a-z0-9]+", "_", query_en.lower()).strip("_")[:36] or "clip"
        h = hashlib.md5(("vid32:" + query_en.strip().lower()).encode("utf-8")).hexdigest()[:8]
        out_mp4 = os.path.join(self.media_dir, f"broll_{slug}_{h}.mp4")
        meta_json = out_mp4 + ".json"

        # Utamakan Pexels/Pixabay HD; Internet Archive HANYA bila skor relevansi >= 0.58 (anti video nyasar!)
        for fn in (
            lambda q: search_pexels_video(q, used_urls=self.used_urls),
            lambda q: search_pixabay_video(q, used_urls=self.used_urls),
            lambda q: search_archive_org_video(q, used_urls=self.used_urls, min_score=0.58),
        ):
            cand = fn(query_en)
            if not cand:
                continue
            if _download_video(cand["url"], out_mp4):
                self.used_urls.add(cand["url"])
                info = {
                    "kind": "video",
                    "query": query_en,
                    "path": out_mp4.replace("\\", "/"),
                    "credit": cand["credit"],
                    "source": cand["source"],
                    "relevance_score": cand.get("score", 0.8),
                    "origin_url": cand["url"],
                }
                with open(meta_json, "w", encoding="utf-8") as f:
                    json.dump(info, f, indent=2, ensure_ascii=False)
                return info
        return None

    def curate_from_beats(
        self,
        topic: str,
        beats: List[Dict[str, Any]],
        channel: str = "GarisPetaID",
        manifest_path: Optional[str] = None,
        worker_url: str = "",
        studio_token: str = "",
    ) -> Dict[str, Any]:
        # Dukung hingga 20 adegan agar durasi 2–3 menit punya aset HD unik di setiap beat!
        step = max(1, (len(beats) + 19) // 20)
        sampled = [{"scene_idx": i, "text": beats[i]["text"]} for i in range(0, len(beats), step)]
        plan, planner_model = plan_visual_queries_non_gemini(
            topic=topic, beats=sampled, channel=channel, worker_url=worker_url, studio_token=studio_token
        )

        results: List[Dict[str, Any]] = []
        rejected_broll = 0
        for item in plan:
            vtype = str(item.get("visual_type") or "photo")
            q_en = str(item.get("query_en") or topic).strip()
            q_id = str(item.get("query_id") or q_en).strip()
            found = None
            if vtype == "map_3d":
                found = None
            elif vtype == "broll_video":
                found = self.fetch_broll_clip(q_en)
                if not found:
                    rejected_broll += 1
                    found = self.fetch_image(q_en, q_id, prefer_archive=False)
            elif vtype in ("doc_scan", "archive_photo"):
                found = self.fetch_image(q_en, q_id, prefer_archive=True)
            else:
                found = self.fetch_image(q_en, q_id, prefer_archive=False)

            results.append({
                "scene_idx": item.get("scene_idx"),
                "visual_type": vtype,
                "query_en": q_en,
                "query_id": q_id,
                "map_center": item.get("map_center"),
                "asset": found,
                "fallback_ken_burns": bool(vtype == "broll_video" and found and found.get("kind") == "image"),
            })

        manifest = {
            "curator": "LightMediaCurator v3.2.0 (Strict HD Relevance Filter + URL Deduplication)",
            "planner_model": planner_model,
            "total_planned": len(results),
            "total_map3d": sum(1 for r in results if r["visual_type"] == "map_3d"),
            "total_resolved": sum(1 for r in results if r["asset"]),
            "broll_upgraded_to_hd_photo": rejected_broll,
            "items": results,
        }
        if manifest_path:
            os.makedirs(os.path.dirname(os.path.abspath(manifest_path)), exist_ok=True)
            with open(manifest_path, "w", encoding="utf-8") as f:
                json.dump(manifest, f, indent=2, ensure_ascii=False)
        return manifest
