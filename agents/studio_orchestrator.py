# -*- coding: utf-8 -*-
"""
agents/studio_orchestrator.py — Orkestrator 8 AI Agent Produksi Dokumenter (ENGINE_V3.4.0)
==========================================================================================
Paket 4 (v3.5.0 — Standalone Studio + Optional Multi-Bot Telegram Delivery):
  - Workflow 'auto_video': Colab otomatis menjalankan Agent 2..8 penuh lalu Reno dapat
    mengirim video MP4 HD Ultra-Clean ke Telegram bila token dikonfigurasi lewat env vars.
  - Agent 7 (Lumi) menghasilkan native Project_HD_NATIVE.ecproj + BUKA_DI_EFFECTCRAFT.bat
    di dalam edit_package.zip (standalone, tinggal klik 2x buka di EffectCraft!).
  - Optional Multi-Bot Delivery: Lumi & Reno mengirim file/video langsung dari bot Telegram masing-masing
    (otomatis fallback ke default_token bila bot agent belum dihubungkan).
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

ENGINE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ENGINE_ROOT not in sys.path:
    sys.path.insert(0, ENGINE_ROOT)


AGENT_ROSTER = {
    1: ("Raka", "Riset & Penulis Naskah"),
    2: ("Sora", "Voiceover & Audio Mastering"),
    3: ("Timo", "Timestamp & Beat Aligner"),
    4: ("Kira", "Kurator Aset Ringan (AI Non-Gemini)"),
    5: ("Dara", "Sutradara scene.json"),
    6: ("Vero", "QA & Sync Inspector"),
    7: ("Lumi", "Bridge Exporter FilmCraft & EffectCraft"),
    8: ("Reno", "Colab GPU Render & Publish Pack"),
}

EDGE_VOICES = {
    "id_male": "id-ID-ArdiNeural",
    "id_female": "id-ID-GadisNeural",
    "en_male": "en-US-AndrewMultilingualNeural",
    "en_female": "en-US-AvaMultilingualNeural",
}


class StudioBridge:
    """Koneksi ringan antara Colab Runner dan Cloudflare Worker Dashboard + Telegram."""

    def __init__(self, worker_url: str = "", studio_token: str = "") -> None:
        self.worker_url = (worker_url or os.environ.get("STUDIO_WORKER_URL", "")).rstrip("/")
        self.token = (studio_token or os.environ.get("STUDIO_TOKEN", "")).strip()

    def _req(self, path: str, method: str = "GET", body: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
        if not self.worker_url or not self.token:
            return None
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        req = urllib.request.Request(
            f"{self.worker_url}{path}",
            data=data,
            method=method,
            headers={
                "Content-Type": "application/json",
                "X-Studio-Token": self.token,
                "User-Agent": "ChronicleColabRunner/3.4.0",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                return json.loads(resp.read().decode("utf-8", errors="ignore"))
        except Exception as exc:
            print(f"[Bridge] warning {path}: {exc}")
            return None

    def fetch_pending_projects(self) -> List[Dict[str, Any]]:
        res = self._req("/api/studio/pending")
        return (res or {}).get("projects") or []

    def fetch_latest_editing_project(self) -> Optional[Dict[str, Any]]:
        res = self._req("/api/studio/latest-editing")
        return (res or {}).get("project")

    def direct_scenes(self, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        return self._req("/api/studio/direct-scenes", method="POST", body=payload)

    def get_bot_delivery(self) -> Optional[Dict[str, Any]]:
        return self._req("/api/studio/bot-delivery")

    def fetch_agent_skills(self) -> Optional[Dict[str, Any]]:
        """Ambil Living Skill Playbooks & Dynamic Engine Tuning terbaru dari Cloudflare!"""
        return self._req("/api/studio/agent-skills")

    def send_telegram_file(
        self,
        agent_slug: str,
        method: str,
        field_name: str,
        file_path: str,
        caption: str = "",
        extra_fields: Optional[Dict[str, str]] = None,
    ) -> bool:
        """Kirim file (MP4 video / edit_package.zip) dari runner ke Telegram bila token dikonfigurasi."""
        if not file_path or not os.path.isfile(file_path):
            return False
        if os.path.getsize(file_path) > 49 * 1024 * 1024:
            print(f"[Bridge] File terlalu besar untuk upload Telegram langsung (>49MB): {os.path.basename(file_path)}")
            return False
        info = self.get_bot_delivery() or {}
        chat_id = str(info.get("chat_id") or "").strip()
        tokens = info.get("tokens") or {}
        default_tok = str(info.get("default_token") or "").strip()
        primary_tok = str(tokens.get(agent_slug.lower()) or "").strip()
        if not chat_id:
            return False

        cand_tokens = [t for t in [primary_tok, default_tok] if t]
        seen = set()
        for tok in cand_tokens:
            if tok in seen:
                continue
            seen.add(tok)
            try:
                boundary = "----ChronicleStudioBoundary34"
                chunks: List[bytes] = []

                def _add_field(k: str, v: str) -> None:
                    chunks.append(
                        f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode("utf-8")
                    )

                _add_field("chat_id", chat_id)
                if caption:
                    _add_field("caption", caption[:1000])
                    _add_field("parse_mode", "HTML")
                for ek, ev in (extra_fields or {}).items():
                    _add_field(ek, str(ev))

                fname = os.path.basename(file_path)
                ctype = "video/mp4" if fname.lower().endswith(".mp4") else "application/zip"
                chunks.append(
                    f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field_name}\"; filename=\"{fname}\"\r\n"
                    f"Content-Type: {ctype}\r\n\r\n".encode("utf-8")
                )
                with open(file_path, "rb") as fh:
                    chunks.append(fh.read())
                chunks.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
                payload = b"".join(chunks)

                req = urllib.request.Request(
                    f"https://api.telegram.org/bot{tok}/{method}",
                    data=payload,
                    method="POST",
                    headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
                )
                with urllib.request.urlopen(req, timeout=180) as resp:
                    rj = json.loads(resp.read().decode("utf-8", errors="ignore"))
                    if rj.get("ok"):
                        print(f"[Telegram Direct] ✅ {fname} terkirim via {agent_slug if tok == primary_tok else 'default'}!")
                        return True
                    print(f"[Telegram Direct] fallback note: {rj.get('description')}")
            except Exception as exc:
                print(f"[Telegram Direct] warning ({agent_slug}): {exc}")
        return False

    def heartbeat(
        self,
        project_id: Optional[int],
        agent_num: int,
        status: str,
        note: str,
        notify_telegram: bool = False,
        drive_folder: Optional[str] = None,
    ) -> None:
        name, _ = AGENT_ROSTER.get(agent_num, ("Agent", ""))
        print(f"[Agent {agent_num} · {name}] ({status}) {note}")
        if not self.worker_url or not self.token:
            return
        self._req(
            "/api/studio/heartbeat",
            method="POST",
            body={
                "project_id": project_id,
                "agent_num": agent_num,
                "agent_name": name,
                "status": status,
                "note": note[:500],
                "notify_telegram": notify_telegram,
                "drive_folder": drive_folder,
            },
        )


def _fmt_srt_time(sec: float) -> str:
    ms_total = max(0, int(round(sec * 1000)))
    h, rem = divmod(ms_total, 3600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _probe_wav_duration(path: str) -> float:
    try:
        import wave
        with wave.open(path, "rb") as w:
            return w.getnframes() / float(w.getframerate() or 48000)
    except Exception:
        pass
    try:
        out = subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", path],
            text=True,
        ).strip()
        return float(out)
    except Exception:
        return 0.0


@dataclass
class StudioProjectConfig:
    topic: str
    title: str = ""
    channel: str = "GarisPetaID"
    lang: str = "id"
    workflow: str = "pola_b"
    vo_mode: str = "edge_tts"
    voice_gender: str = "male"
    custom_vo_wav: Optional[str] = None
    existing_script: Optional[str] = None
    project_id: Optional[int] = None
    work_dir: str = "studio_runs/project"
    drive_out_dir: Optional[str] = None
    target_minutes: float = 1.5
    run_final_render: bool = False
    with_shorts: bool = True


class StudioOrchestrator:
    """Orkestrator penuh 8 Agent untuk ENGINE_V3.1.1."""

    def __init__(self, bridge: Optional[StudioBridge] = None) -> None:
        self.bridge = bridge or StudioBridge()
        self.live_tuning: Dict[str, Any] = {}
        self.live_skills: Dict[str, Any] = {}

    def _load_live_skills_and_sync_drive(self, cfg: StudioProjectConfig) -> None:
        """Tarik skill & tuning terbaru dari Cloudflare dan cerminkan ke Google Drive bila terpasang."""
        bundle = self.bridge.fetch_agent_skills() or {}
        self.live_tuning = bundle.get("tuning") or {}
        self.live_skills = bundle.get("skillsByAgent") or {}
        if self.live_tuning:
            print(f"[Skills v4.2] Live tuning aktif: voice={self.live_tuning.get('sora_voice_rate','+0%')} zoom={self.live_tuning.get('lumi_ken_burns_zoom',1.08)} crf={self.live_tuning.get('reno_video_crf',18)}")
        try:
            snap_path = os.path.join(cfg.work_dir, "agent_skills_snapshot.json")
            with open(snap_path, "w", encoding="utf-8") as sf:
                json.dump(bundle, sf, ensure_ascii=False, indent=2)
            drive_sync = "/content/drive/MyDrive/ENGINE_V3_STUDIO_SYNC"
            if os.path.isdir("/content/drive/MyDrive"):
                os.makedirs(drive_sync, exist_ok=True)
                shutil.copyfile(snap_path, os.path.join(drive_sync, "agent_skills_snapshot.json"))
                for rel in ("agents/studio_orchestrator.py", "media/light_media_curator.py", "export/effectcraft_hd_builder.py"):
                    src_f = os.path.join(ENGINE_ROOT, rel)
                    if os.path.isfile(src_f):
                        dst_f = os.path.join(drive_sync, rel)
                        os.makedirs(os.path.dirname(dst_f), exist_ok=True)
                        shutil.copyfile(src_f, dst_f)
                print(f"[Drive Sync] Skill & modul Engine terbaru tersimpan ke {drive_sync}")
        except Exception as exc:
            print(f"[Skills] info sync Drive: {exc}")

    # -------------------- AGENT 1: RISET & PENULIS NASKAH --------------------
    def run_agent1_research_script(self, cfg: StudioProjectConfig) -> Tuple[str, str]:
        os.makedirs(cfg.work_dir, exist_ok=True)
        script_path = os.path.join(cfg.work_dir, "script.txt")
        dossier_path = os.path.join(cfg.work_dir, "research_dossier.md")

        if cfg.existing_script and cfg.existing_script.strip():
            self.bridge.heartbeat(cfg.project_id, 1, "working", "Memakai naskah yang sudah disiapkan dari Cloud/Telegram...")
            with open(script_path, "w", encoding="utf-8") as f:
                f.write(cfg.existing_script.strip())
            if not os.path.exists(dossier_path):
                with open(dossier_path, "w", encoding="utf-8") as f:
                    f.write(f"# Research Dossier: {cfg.topic}\n\nNaskah disiapkan langsung oleh Agent 1 Cloud.\n")
            self.bridge.heartbeat(cfg.project_id, 1, "done", f"Naskah siap ({len(cfg.existing_script.split())} kata)")
            return script_path, dossier_path

        self.bridge.heartbeat(cfg.project_id, 1, "working", f"Meriset topik '{cfg.topic}' via Wikipedia...")
        snippets: List[str] = []
        for lang in (("id", "en") if cfg.lang == "id" else ("en",)):
            try:
                q = urllib.parse.quote(cfg.topic)
                req = urllib.request.Request(
                    f"https://{lang}.wikipedia.org/w/api.php?action=query&list=search&srsearch={q}&srlimit=2&format=json",
                    headers={"User-Agent": "ChronicleStudioV3.1/1.1"},
                )
                with urllib.request.urlopen(req, timeout=10) as r:
                    hits = (json.loads(r.read()).get("query") or {}).get("search") or []
                for h in hits[:2]:
                    t_enc = urllib.parse.quote(h["title"].replace(" ", "_"))
                    sreq = urllib.request.Request(
                        f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/{t_enc}",
                        headers={"User-Agent": "ChronicleStudioV3.1/1.1"},
                    )
                    with urllib.request.urlopen(sreq, timeout=10) as sr:
                        sd = json.loads(sr.read())
                    if sd.get("extract"):
                        snippets.append(f"[Wikipedia {lang.upper()}: {h['title']}]\n{sd['extract']}")
            except Exception:
                pass

        script = (
            f"{cfg.topic} adalah kisah penting yang membentuk peta kekuatan dan kehidupan modern kita hari ini. "
            + (" ".join(s.split("\n", 1)[-1] for s in snippets[:2])[:900] if snippets else
               "Melalui data sejarah, geografi, dan dokumen resmi, kita bisa melihat bagaimana keputusan besar berdampak hingga sekarang.")
        )
        with open(script_path, "w", encoding="utf-8") as f:
            f.write(script.strip())
        with open(dossier_path, "w", encoding="utf-8") as f:
            f.write(f"# Research Dossier — {cfg.topic}\n\n" + ("\n\n".join(snippets) or "- Referensi umum") + "\n")

        self.bridge.heartbeat(cfg.project_id, 1, "done", f"Naskah & dossier selesai ({len(script.split())} kata)")
        return script_path, dossier_path

    # -------------------- AGENT 2 & 3: VOICEOVER + AUDIO + TIMESTAMP --------------------
    def run_agent2_and_3_voice_and_srt(self, cfg: StudioProjectConfig, script_path: str) -> Tuple[str, str, str]:
        vo_wav = os.path.join(cfg.work_dir, "vo.wav")
        srt_path = os.path.join(cfg.work_dir, "narasi.srt")
        beats_path = os.path.join(cfg.work_dir, "beats.json")
        stems_dir = os.path.join(cfg.work_dir, "stems")
        os.makedirs(stems_dir, exist_ok=True)

        script_text = open(script_path, encoding="utf-8").read().strip()
        word_timings: List[Dict[str, Any]] = []

        self.bridge.heartbeat(cfg.project_id, 2, "working", f"Membuat voiceover ({cfg.vo_mode}) & mastering audio -14 LUFS...")
        if cfg.vo_mode == "upload" and cfg.custom_vo_wav and os.path.isfile(cfg.custom_vo_wav):
            subprocess.run(["ffmpeg", "-y", "-i", cfg.custom_vo_wav, "-ar", "48000", "-ac", "2", vo_wav], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            voice_key = f"{'id' if cfg.lang == 'id' else 'en'}_{'female' if cfg.voice_gender == 'female' else 'male'}"
            voice_name = EDGE_VOICES.get(voice_key, EDGE_VOICES["id_male"])
            raw_mp3 = os.path.join(cfg.work_dir, "vo_raw.mp3")
            import edge_tts

            async def _synth() -> List[Dict[str, Any]]:
                v_rate = str(self.live_tuning.get("sora_voice_rate") or "-2%")
                v_pitch = str(self.live_tuning.get("sora_voice_pitch") or "+0Hz")
                comm = edge_tts.Communicate(script_text, voice=voice_name, rate=v_rate, pitch=v_pitch)
                subs: List[Dict[str, Any]] = []
                with open(raw_mp3, "wb") as audio_f:
                    async for chunk in comm.stream():
                        if chunk["type"] == "audio":
                            audio_f.write(chunk["data"])
                        elif chunk["type"] in ("WordBoundary", "SentenceBoundary"):
                            subs.append({
                                "text": chunk.get("text", ""),
                                "start": chunk.get("offset", 0) / 10_000_000.0,
                                "dur": chunk.get("duration", 0) / 10_000_000.0,
                            })
                return subs

            try:
                asyncio.get_running_loop()
                import concurrent.futures
                with concurrent.futures.ThreadPoolExecutor() as ex:
                    word_timings = ex.submit(lambda: asyncio.run(_synth())).result()
            except RuntimeError:
                word_timings = asyncio.run(_synth())

            subprocess.run(["ffmpeg", "-y", "-i", raw_mp3, "-ar", "48000", "-ac", "2", vo_wav], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        vo_mastered = os.path.join(stems_dir, "VO.wav")
        try:
            from audio.voice_mastering import process_voice_stem
            process_voice_stem(vo_wav, vo_mastered)
            shutil.copyfile(vo_mastered, vo_wav)
        except Exception:
            shutil.copyfile(vo_wav, vo_mastered)

        dur = _probe_wav_duration(vo_wav)
        self.bridge.heartbeat(cfg.project_id, 2, "done", f"Voiceover selesai ({dur:.1f} detik, 48kHz stereo)")

        self.bridge.heartbeat(cfg.project_id, 3, "working", "Menyusun timestamp .srt & beats.json sinkron 100% dengan VO...")
        beats: List[Dict[str, Any]] = []

        if word_timings:
            cur_words: List[str] = []
            seg_start = word_timings[0]["start"]
            seg_end = seg_start
            for wt in word_timings:
                wtxt = str(wt["text"]).strip()
                if not wtxt:
                    continue
                if not cur_words:
                    seg_start = wt["start"]
                cur_words.append(wtxt)
                seg_end = wt["start"] + wt["dur"]
                is_punct = wtxt.endswith((".", "!", "?", ";"))
                if (is_punct and (seg_end - seg_start) >= 3.0) or (seg_end - seg_start) >= 6.8 or len(cur_words) >= 18:
                    beats.append({"start": round(seg_start, 3), "end": round(seg_end, 3), "text": " ".join(cur_words)})
                    cur_words = []
            if cur_words:
                beats.append({"start": round(seg_start, 3), "end": round(max(seg_end, dur), 3), "text": " ".join(cur_words)})
            orig_words = script_text.split()
            got_count = sum(len(b["text"].split()) for b in beats)
            if beats and got_count < len(orig_words):
                beats[-1]["text"] = (beats[-1]["text"] + " " + " ".join(orig_words[got_count:])).strip()
        elif cfg.vo_mode == "upload":
            try:
                from faster_whisper import WhisperModel
                model = WhisperModel("small", device="auto", compute_type="int8")
                segs, _ = model.transcribe(vo_wav, language=cfg.lang)
                for seg in segs:
                    beats.append({"start": round(seg.start, 3), "end": round(seg.end, 3), "text": seg.text.strip()})
            except Exception:
                pass

        if not beats:
            sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", script_text) if s.strip()]
            total_w = max(1, sum(len(s.split()) for s in sents))
            t_cur = 0.0
            for idx, s in enumerate(sents):
                d_seg = (len(s.split()) / total_w) * max(dur, 5.0)
                t_end = dur if idx == len(sents) - 1 else round(t_cur + d_seg, 3)
                beats.append({"start": round(t_cur, 3), "end": round(max(t_cur + 0.5, t_end), 3), "text": s})
                t_cur = t_end

        if beats:
            beats[0]["start"] = 0.0
            for i in range(1, len(beats)):
                beats[i]["start"] = beats[i - 1]["end"]
            if dur > 0.5:
                beats[-1]["end"] = round(dur, 3)

        srt_lines = [f"{idx}\n{_fmt_srt_time(b['start'])} --> {_fmt_srt_time(b['end'])}\n{b['text']}\n" for idx, b in enumerate(beats, start=1)]
        with open(srt_path, "w", encoding="utf-8") as f:
            f.write("\n".join(srt_lines))
        with open(beats_path, "w", encoding="utf-8") as f:
            json.dump({"duration": round(dur, 3), "beats": beats}, f, indent=2, ensure_ascii=False)

        # Simpan word_timings.json presisi kata-per-kata (untuk EffectCraft Word-Level Animated Subtitles!)
        exact_words: List[Dict[str, Any]] = []
        raw_wb = [wt for wt in word_timings if str(wt.get("text") or "").strip() and " " not in str(wt.get("text") or "").strip()]
        if len(raw_wb) >= max(5, int(len(script_text.split()) * 0.6)):
            for wt in raw_wb:
                s0 = round(float(wt["start"]), 3)
                s1 = round(max(s0 + 0.08, s0 + float(wt.get("dur") or 0.22)), 3)
                exact_words.append({"text": str(wt["text"]).strip(), "start": s0, "end": s1})
        else:
            for b in beats:
                b0, b1 = float(b["start"]), float(b["end"])
                toks = [t.strip() for t in str(b.get("text") or "").split() if t.strip()]
                if not toks:
                    continue
                wts = [max(2, len(re.sub(r"[^a-zA-Z0-9]", "", t))) for t in toks]
                tw = float(max(1, sum(wts)))
                cur = b0
                for ti, (tok, wt_len) in enumerate(zip(toks, wts)):
                    nxt = b1 if ti == len(toks) - 1 else round(cur + (b1 - b0) * (wt_len / tw), 3)
                    exact_words.append({"text": tok, "start": round(cur, 3), "end": round(max(cur + 0.08, nxt), 3)})
                    cur = nxt
        wt_path = os.path.join(cfg.work_dir, "word_timings.json")
        with open(wt_path, "w", encoding="utf-8") as f:
            json.dump({"duration": round(dur, 3), "words": exact_words}, f, indent=2, ensure_ascii=False)

        self.bridge.heartbeat(cfg.project_id, 3, "done", f"{len(beats)} beat & {len(exact_words)} kata timestamp sinkron ({dur:.1f} dtk)")
        return vo_wav, srt_path, beats_path

    # -------------------- AGENT 4: KURATOR ASET RINGAN + AI VISUAL QUERY PLANNER (NON-GEMINI!) --------------------
    def run_agent4_light_media(self, cfg: StudioProjectConfig, beats_path: str) -> str:
        from media.light_media_curator import LightMediaCurator

        self.bridge.heartbeat(cfg.project_id, 4, "working", "AI Visual Planner (Non-Gemini) merancang query & mencari foto/dokumen/B-roll...")
        beats = json.load(open(beats_path, encoding="utf-8")).get("beats") or []
        media_dir = os.path.join(cfg.work_dir, "media")
        manifest_path = os.path.join(cfg.work_dir, "media_manifest.json")

        curator = LightMediaCurator(media_dir=media_dir)
        manifest = curator.curate_from_beats(
            topic=cfg.topic,
            beats=beats,
            channel=cfg.channel,
            manifest_path=manifest_path,
            worker_url=self.bridge.worker_url,
            studio_token=self.bridge.token,
        )
        self.bridge.heartbeat(
            cfg.project_id, 4, "done",
            f"Kira ({manifest.get('planner_model')}): {manifest['total_resolved']} aset + {manifest.get('total_map3d', 0)} scene Peta 3D",
        )
        return manifest_path

    # -------------------- AGENT 5: SUTRADARA EDITORIAL AI (DARA v3.2.0 — NON-GEMINI!) --------------------
    def run_agent5_scene_director(self, cfg: StudioProjectConfig, srt_path: str, manifest_path: str, vo_wav: str) -> str:
        from core.smart_director_v2 import SmartDirectorV2, DirectorConfig
        from core.channel_profiles import apply_channel_profile, get_channel_profile

        self.bridge.heartbeat(cfg.project_id, 5, "working", f"Dara AI Editorial Director menyusun scene.json ({cfg.channel})...")
        srt_text = open(srt_path, encoding="utf-8").read()
        prof = get_channel_profile(cfg.channel)
        wants_vertical = bool(re.search(r"9\s*:\s*16|vertical|vertikal|shorts|reels|tiktok", f"{cfg.topic} {cfg.title}", re.I))
        is_vertical = wants_vertical or (prof.aspect == "9:16")
        w, h = (1080, 1920) if is_vertical else (1920, 1080)

        dcfg = DirectorConfig(fps=30, output_width=w, output_height=h, mode=prof.mode, channel=prof.name)
        doc = SmartDirectorV2(dcfg).direct(srt_text, genre="auto", style_preset=prof.style, mode=prof.mode, channel=prof.name)
        doc = apply_channel_profile(doc, prof.name)

        meta = doc.setdefault("meta", {})
        meta["title"] = cfg.title or cfg.topic
        meta["width"] = w
        meta["height"] = h
        meta["aspect"] = "9:16" if is_vertical else "16:9"
        meta["locale"] = cfg.lang
        meta["theme"] = "investigative_arctic" if prof.name.lower() == "sociopia" else meta.get("theme", "investigative_arctic")
        # Default jernih tanpa noise / film grain buatan!
        meta["cinema_grade"] = False
        meta["grade"] = "clean"
        meta["film_grain"] = 0.0
        meta["grain"] = 0.0
        meta["noise"] = 0.0
        meta["paper_grain"] = 0.0
        meta["vignette"] = 0.0
        if isinstance(meta.get("tracked_vignette"), dict):
            meta["tracked_vignette"]["enabled"] = False
            meta["tracked_vignette"]["intensity"] = 0.0
        meta["gpu_map_cache"] = True
        meta["audio"] = vo_wav
        vo_dur = _probe_wav_duration(vo_wav)
        if vo_dur > 0.5:
            meta["duration"] = round(vo_dur, 3)

        # Bersihkan locations_detected dari kata sambung Indonesia
        bad_words = {
            "DALAM", "KARENA", "YANG", "DENGAN", "OLEH", "UNTUK", "PADA", "DARI",
            "SEBERAPA", "MEMBERIKAN", "BERBAGAI", "KARYANYA", "KONTRIBUSINYA",
            "SEBAGAI", "ADALAH", "YAITU", "BAHWA", "SEHINGGA", "NAMUN", "TETAPI",
        }
        if isinstance(meta.get("locations_detected"), list):
            meta["locations_detected"] = [
                loc for loc in meta["locations_detected"]
                if str(loc).strip().upper() not in bad_words
            ]

        manifest = json.load(open(manifest_path, encoding="utf-8")) if os.path.isfile(manifest_path) else {"items": []}
        plan_by_idx = {it.get("scene_idx"): it for it in manifest.get("items") or []}
        beats_file = os.path.join(cfg.work_dir, "beats.json")
        beats_list = (json.load(open(beats_file, encoding="utf-8")).get("beats") or []) if os.path.isfile(beats_file) else []

        scenes = doc.get("scenes") or []
        dir_req_scenes = []
        for idx, sc in enumerate(scenes):
            s0 = 0.0 if idx == 0 else float(scenes[idx - 1]["end"])
            s1 = round(vo_dur, 3) if (idx == len(scenes) - 1 and vo_dur > 0.5) else float(sc.get("end") or (s0 + 4.0))
            sc["start"] = s0
            sc["end"] = s1
            pi = plan_by_idx.get(idx) or {}
            b_txt = beats_list[idx]["text"] if idx < len(beats_list) else ""
            dir_req_scenes.append({
                "scene_idx": idx,
                "start": s0,
                "end": s1,
                "text": b_txt,
                "visual_type": pi.get("visual_type") or "photo",
                "query_en": pi.get("query_en") or "",
            })

        # Panggil Dara AI Editorial Director (Cloudflare Workers AI Llama 3.3 70B — 0% Gemini!)
        dir_resp = self.bridge.direct_scenes({
            "topic": cfg.topic,
            "title": meta["title"],
            "channel": cfg.channel,
            "lang": cfg.lang,
            "aspect": meta["aspect"],
            "scenes": dir_req_scenes,
        })
        dir_by_idx: Dict[int, Dict[str, Any]] = {}
        director_model = "dara-clean-fallback"
        if dir_resp and dir_resp.get("ok") and dir_resp.get("scenes"):
            director_model = str(dir_resp.get("model") or "workers-ai/llama-3.3-70b")
            meta["hook_title"] = str(dir_resp.get("hook_title") or meta["title"])
            meta["hook_subtitle"] = str(dir_resp.get("hook_subtitle") or f"{cfg.channel} · Dokumenter Editorial")
            for item in dir_resp["scenes"]:
                dir_by_idx[int(item.get("scene_idx", 0))] = item
        else:
            meta["hook_title"] = meta["title"]
            meta["hook_subtitle"] = f"{cfg.channel} · Dokumenter Editorial"
        meta["director_model"] = director_model

        for idx, sc in enumerate(scenes):
            # Hapus SEMUA elemen heuristik bodoh dari SmartDirectorV2 (yang dulu memunculkan "KARENA"/"DALAM")
            for junk_k in (
                "caption", "captions", "kineticSubtitle", "subtitle", "subtitles",
                "systemDiagram", "anatomyCallout", "processSteps", "statCard", "cinemaShotArchetype",
            ):
                sc.pop(junk_k, None)

            s0, s1 = float(sc["start"]), float(sc["end"])
            plan_item = plan_by_idx.get(idx) or {}
            vtype = plan_item.get("visual_type") or "photo"
            asset = plan_item.get("asset")
            map_center = plan_item.get("map_center")

            # Ambil arahan Dara (atau fallback bersih bebas kata sambung)
            ed = dir_by_idx.get(idx) or {
                "scene_idx": idx,
                "chapter_badge": f"BAB {idx + 1}",
                "headline": meta["title"][:56],
                "overlay_mode": "clean_hero",
                "ken_burns": "portrait_focus" if idx == 0 else "zoom_in_slow",
                "accent": "#D4AF37",
            }
            sc["editorial"] = ed
            accent = str(ed.get("accent") or "#D4AF37")
            ov_mode = str(ed.get("overlay_mode") or "clean_hero")

            # Terapkan overlay HANYA saat Dara benar-benar memilihnya (mayoritas clean_hero agar foto HD jernih!)
            if ov_mode == "callout" and ed.get("callout_body"):
                sc["anatomyCallout"] = [{
                    "t": round(s0 + 0.30, 3),
                    "until": round(max(s0 + 0.8, s1 - 0.20), 3),
                    "target": [0.38, 0.48],
                    "pos": [0.66, 0.42],
                    "badge": str(ed.get("chapter_badge") or "INTISARI")[:26],
                    "title": str(ed.get("callout_title") or ed.get("headline") or "POIN KUNCI")[:40],
                    "body": str(ed.get("callout_body") or "")[:150],
                    "accent": accent,
                }]
            elif ov_mode == "process_steps" and isinstance(ed.get("steps"), list) and len(ed["steps"]) >= 2:
                sc["processSteps"] = [{
                    "t": round(s0 + 0.30, 3),
                    "until": round(max(s0 + 0.8, s1 - 0.20), 3),
                    "steps": ed["steps"][:3],
                    "pos": [0.5, 0.46],
                    "accent": accent,
                }]
            elif ov_mode == "system_diagram" and isinstance(ed.get("nodes"), list) and len(ed["nodes"]) >= 2:
                xs = [0.22, 0.50, 0.78]
                nodes = []
                for ni, nd in enumerate(ed["nodes"][:3]):
                    nodes.append({
                        "id": f"n{ni + 1}",
                        "label": str(nd.get("label") or f"POIN {ni + 1}")[:24],
                        "sub": str(nd.get("sub") or "Faktor kunci")[:46],
                        "x": xs[ni],
                        "y": 0.48,
                    })
                sc["systemDiagram"] = [{
                    "t": round(s0 + 0.30, 3),
                    "until": round(max(s0 + 0.8, s1 - 0.20), 3),
                    "title": str(ed.get("headline") or "ALUR KONSEP").upper()[:44],
                    "nodes": nodes,
                    "accent": accent,
                }]
            elif ov_mode == "stat_card" and ed.get("stat_value"):
                sc["anatomyCallout"] = [{
                    "t": round(s0 + 0.25, 3),
                    "until": round(max(s0 + 0.8, s1 - 0.20), 3),
                    "target": [0.42, 0.48],
                    "pos": [0.65, 0.40],
                    "badge": str(ed.get("chapter_badge") or "FAKTA KUNCI")[:26],
                    "title": str(ed.get("stat_value"))[:22],
                    "body": str(ed.get("stat_label") or ed.get("headline") or "")[:90],
                    "accent": accent,
                }]

            if vtype == "map_3d":
                if isinstance(map_center, list) and len(map_center) == 2:
                    lon, lat = float(map_center[0]), float(map_center[1])
                    sc["bg"] = "map"
                    sc["cam"] = {"from": [lon, lat, 18.0], "to": [lon, lat, 13.5]}
                elif not re.search(r"indonesia|nusantara|jawa|sumatra|malaka|jakarta|kalimantan|sulawesi|papua", f"{cfg.topic} {cfg.title}", re.I):
                    sc["bg"] = "dark_grid"
                    for mk in ("natgeoTerrain", "riversLayer", "mapLegend", "mapPin3D", "zones", "cam", "map3d_cfg"):
                        sc.pop(mk, None)
                continue

            sc["bg"] = "dark_grid"
            for mk in ("natgeoTerrain", "riversLayer", "mapLegend", "mapPin3D", "zones", "cam", "map3d_cfg"):
                sc.pop(mk, None)

            if asset and asset.get("path") and os.path.isfile(asset["path"]):
                rel_p = os.path.relpath(asset["path"], cfg.work_dir).replace("\\", "/")
                if asset.get("kind") == "video":
                    sc.setdefault("video", []).append({"t": s0, "until": s1, "src": rel_p, "source": asset.get("credit", "")})
                elif vtype == "doc_scan":
                    aw = int(asset.get("width") or 1280)
                    safe_frac = round(min(0.62, max(0.32, (aw * 1.15) / float(w))), 3)
                    sc.setdefault("docScan", []).append({
                        "t": s0, "until": s1, "src": rel_p, "w_frac": safe_frac,
                        "title": str(ed.get("chapter_badge") or plan_item.get("query_en") or cfg.topic).upper()[:48],
                        "source": asset.get("credit", "Archival Record"),
                        "is_reconstruction": False,
                        "focus_from": [0.50, 0.48, 1.00],
                        "focus_to": [0.50, 0.51, 1.08],
                    })
                else:
                    aw = int(asset.get("width") or 1280)
                    safe_frac = round(min(0.62, max(0.32, (aw * 1.15) / float(w))), 3)
                    sc.setdefault("image", []).append({
                        "t": s0, "until": s1, "src": rel_p, "w_frac": safe_frac, "kenBurns": True,
                        "kenBurnsStyle": str(ed.get("ken_burns") or "zoom_in_slow"),
                        "source": asset.get("credit", ""),
                    })

        scene_path = os.path.join(cfg.work_dir, "scene.json")
        with open(scene_path, "w", encoding="utf-8") as f:
            json.dump(doc, f, indent=2, ensure_ascii=False)

        self.bridge.heartbeat(cfg.project_id, 5, "done", f"Dara ({director_model}): scene.json editorial siap ({len(scenes)} adegan, {meta.get('duration', 0)} dtk)")
        return scene_path

    # -------------------- AGENT 6: QA & SYNC INSPECTOR --------------------
    def run_agent6_qa_inspector(self, cfg: StudioProjectConfig, scene_path: str, script_path: str, vo_wav: str) -> Dict[str, Any]:
        from core.scene_validator import normalize_scene_schema
        from core.qa_inspector import inspect_scene_qa
        from export.storyboard_generator import render_storyboard_sheet

        self.bridge.heartbeat(cfg.project_id, 6, "working", "Memeriksa sinkronisasi VO, anti-caption, safe-zone & membuat storyboard...")
        doc = json.load(open(scene_path, encoding="utf-8"))
        doc = normalize_scene_schema(doc)
        script_txt = open(script_path, encoding="utf-8").read()
        vo_dur = _probe_wav_duration(vo_wav)

        for _ in range(2):
            rep = inspect_scene_qa(doc, base_dir=cfg.work_dir, script_text=script_txt, expected_audio_dur=vo_dur)
            if rep.passed:
                break
            scenes = doc.get("scenes") or []
            for i, sc in enumerate(scenes):
                for fk in ("caption", "captions", "kineticSubtitle", "subtitle", "subtitles"):
                    sc.pop(fk, None)
                sc["start"] = 0.0 if i == 0 else float(scenes[i - 1]["end"])
                if float(sc["end"]) <= float(sc["start"]) + 0.2:
                    sc["end"] = round(float(sc["start"]) + 2.0, 3)
            if scenes and vo_dur > 0.5:
                scenes[-1]["end"] = round(vo_dur, 3)

        with open(scene_path, "w", encoding="utf-8") as f:
            json.dump(doc, f, indent=2, ensure_ascii=False)

        qa_path = os.path.join(cfg.work_dir, "qa_report.json")
        with open(qa_path, "w", encoding="utf-8") as f:
            json.dump(rep.to_dict(), f, indent=2, ensure_ascii=False)

        sb_path = os.path.join(cfg.work_dir, "storyboard.png")
        try:
            render_storyboard_sheet(doc, out_png_path=sb_path)
        except Exception as exc:
            print(f"[Agent 6] storyboard note: {exc}")

        status_txt = f"QA {'LOLOS' if rep.passed else 'PERLU CEK'} (critical={len(rep.critical)}, major={len(rep.major)}, minor={len(rep.minor)})"
        self.bridge.heartbeat(cfg.project_id, 6, "done", status_txt)
        return {"qa_report": qa_path, "storyboard": sb_path if os.path.isfile(sb_path) else None, "passed": rep.passed, "report": rep.to_dict()}

    # -------------------- AGENT 7: BRIDGE EXPORTER (FILMCRAFT & EFFECTCRAFT) --------------------
    def run_agent7_bridge_exporter(self, cfg: StudioProjectConfig, scene_path: str) -> Dict[str, str]:
        from export.effectcraft_exporter import export_edit_package
        from audio_engine import render_broadcast_audio_track

        self.bridge.heartbeat(cfg.project_id, 7, "working", f"Menyiapkan paket edit FilmCraft (.fcpxml) & EffectCraft (.jsx) [{cfg.workflow}]...")
        doc = json.load(open(scene_path, encoding="utf-8"))
        stems_dir = os.path.join(cfg.work_dir, "stems")
        scenes_dir = os.path.join(cfg.work_dir, "scenes")
        edit_dir = os.path.join(cfg.work_dir, "edit_package")

        master_wav = os.path.join(stems_dir, "MASTER.wav")
        try:
            dur = float((doc.get("meta") or {}).get("duration", 10.0))
            render_broadcast_audio_track(scene_data=doc, duration_sec=dur, out_wav_path=master_wav, base_dir=cfg.work_dir)
        except Exception:
            pass

        if cfg.workflow == "pola_b":
            os.makedirs(scenes_dir, exist_ok=True)
            try:
                from export.act_renderer import render_animatic
                anim_path = os.path.join(edit_dir, "animatic_preview_360p.mp4")
                os.makedirs(edit_dir, exist_ok=True)
                vo_p = os.path.join(cfg.work_dir, "vo.wav")
                render_animatic(scene_path, out_mp4=anim_path, audio_path=vo_p if os.path.isfile(vo_p) else None)
            except Exception as exc:
                print(f"[Agent 7] animatic note: {exc}")

        out = export_edit_package(
            scene_doc=doc,
            out_dir=edit_dir,
            stems_dir=stems_dir,
            scenes_dir=scenes_dir,
            workflow_mode=cfg.workflow,
        )

        # Sertakan stem audio uncompressed (VO.wav & MASTER.wav) + timestamp + aset media HD
        os.makedirs(edit_dir, exist_ok=True)
        for src_file, dst_name in [
            (os.path.join(cfg.work_dir, "vo.wav"), "VO.wav"),
            (os.path.join(stems_dir, "MASTER.wav"), "MASTER.wav"),
            (os.path.join(cfg.work_dir, "beats.json"), "beats.json"),
            (os.path.join(cfg.work_dir, "narasi.srt"), "narasi.srt"),
            (os.path.join(cfg.work_dir, "word_timings.json"), "word_timings.json"),
        ]:
            if os.path.isfile(src_file):
                shutil.copyfile(src_file, os.path.join(edit_dir, dst_name))
        media_src = os.path.join(cfg.work_dir, "media")
        if os.path.isdir(media_src):
            media_dst = os.path.join(edit_dir, "media")
            if os.path.exists(media_dst):
                shutil.rmtree(media_dst)
            shutil.copytree(media_src, media_dst)

        # Bangun paket EffectCraft HD Native (foto HD asli + Ken Burns + Word-Level Animated Subtitles!)
        try:
            from export.effectcraft_hd_builder import build_effectcraft_hd_package
            hd_out = build_effectcraft_hd_package(
                scene_doc=doc,
                edit_dir=edit_dir,
                word_timings_path=os.path.join(edit_dir, "word_timings.json"),
                beats_path=os.path.join(edit_dir, "beats.json"),
            )
            out.update(hd_out)
        except Exception as exc:
            print(f"[Agent 7] EffectCraft HD Native builder note: {exc}")

        zip_file_path = ""
        if cfg.drive_out_dir:
            os.makedirs(cfg.drive_out_dir, exist_ok=True)
            dst_edit = os.path.join(cfg.drive_out_dir, "edit_package")
            if os.path.exists(dst_edit):
                shutil.rmtree(dst_edit)
            shutil.copytree(edit_dir, dst_edit)
            # Bundel 1 file edit_package.zip (berisi Project_HD_NATIVE.ecproj + BUKA_DI_EFFECTCRAFT.bat + media HD + VO.wav!)
            try:
                zip_base = os.path.join(cfg.drive_out_dir, "edit_package")
                if os.path.isfile(zip_base + ".zip"):
                    os.remove(zip_base + ".zip")
                zip_file_path = shutil.make_archive(zip_base, "zip", edit_dir)
            except Exception as exc:
                print(f"[Agent 7] zip bundle note: {exc}")

        will_auto_render = bool(cfg.run_final_render or cfg.workflow == "auto_video")
        # Bila mode Edit EffectCraft (pola_b) & zip <= 47 MB, kirim edit_package.zip langsung ke Telegram!
        sent_zip = False
        if not will_auto_render and zip_file_path and os.path.isfile(zip_file_path) and os.path.getsize(zip_file_path) <= 47 * 1024 * 1024:
            sent_zip = self.bridge.send_telegram_file(
                agent_slug="lumi",
                method="sendDocument",
                field_name="document",
                file_path=zip_file_path,
                caption=(
                    f"✂️ <b>Lumi (Agent 7) — Paket EffectCraft HD Native Siap!</b>\n"
                    f"📌 <b>{cfg.title or cfg.topic}</b>\n\n"
                    f"<b>Cara buka (Standalone):</b>\n"
                    f"1. Ekstrak file ZIP ini ke folder mana saja\n"
                    f"2. Klik 2× <code>BUKA_DI_EFFECTCRAFT.bat</code> → langsung terbuka di EffectCraft lengkap dengan foto HD, Ken Burns, subtitle emas, &amp; VO 48kHz!"
                ),
            )

        self.bridge.heartbeat(
            cfg.project_id, 7, "editing" if not will_auto_render else "rendering",
            "Paket EffectCraft HD Native (.ecproj + BUKA_DI_EFFECTCRAFT.bat) siap!" + (" (ZIP dikirim ke Telegram!)" if sent_zip else ""),
            notify_telegram=(not will_auto_render and not sent_zip),
            drive_folder=cfg.drive_out_dir,
        )
        return out

    # -------------------- AGENT 8: COLAB GPU RENDER ULTRA-CLEAN (0% NOISE) & PUBLISH PACK --------------------
    def run_agent8_render_publish(
        self,
        cfg: StudioProjectConfig,
        scene_path: str,
        vo_wav: str,
        ultra_clean: bool = True,
        use_bgm: bool = False,
    ) -> Dict[str, Any]:
        from export.act_renderer import render_acts_resumable
        from export.shorts_extractor import extract_shorts_scene
        from export.publish_pack_builder import build_publish_pack
        from core.qa_inspector import inspect_rendered_video

        self.bridge.heartbeat(cfg.project_id, 8, "rendering", "Memulai render GPU HD Ultra-Clean (0% noise, audio jernih 320kbps)...")
        doc = json.load(open(scene_path, encoding="utf-8"))
        meta = doc.setdefault("meta", {})

        # 1. Pastikan 100% bebas noise / grain / vignette gelap!
        if ultra_clean:
            meta["cinema_grade"] = False
            meta["grade"] = "clean"
            meta["film_grain"] = 0.0
            meta["grain"] = 0.0
            meta["noise"] = 0.0
            meta["paper_grain"] = 0.0
            meta["dust"] = 0.0
            meta["vignette"] = 0.0
            if isinstance(meta.get("tracked_vignette"), dict):
                meta["tracked_vignette"]["enabled"] = False
                meta["tracked_vignette"]["intensity"] = 0.0
            if not use_bgm:
                meta["bgm"] = ""
                if isinstance(meta.get("sfx"), dict):
                    meta["sfx"]["enabled"] = False
            # Bersihkan kata sambung yang nyasar di judul kotak diagram/callout
            bad_labels = {"DALAM", "KARENA", "YANG", "DENGAN", "OLEH", "UNTUK", "PADA", "DARI", "SEBERAPA", "MEMBERIKAN", "BERBAGAI"}
            for sc in (doc.get("scenes") or []):
                for d_item in (sc.get("systemDiagram") or []):
                    for nd in (d_item.get("nodes") or []):
                        if str(nd.get("label", "")).upper() in bad_labels:
                            nd["label"] = "POIN KUNCI"
                for c_item in (sc.get("anatomyCallout") or []):
                    if str(c_item.get("title", "")).upper() in bad_labels:
                        c_item["title"] = "INTISARI"
                for p_item in (sc.get("processSteps") or []):
                    for st in (p_item.get("steps") or []):
                        if str(st.get("title", "")).upper() in bad_labels:
                            st["title"] = "TAHAP UTAMA"

        # 2. Pastikan aset media/ dan audio tersedia (fallback dari Drive edit_package bila runtime Colab baru!)
        work_media = os.path.join(cfg.work_dir, "media")
        drive_edit = os.path.join(cfg.drive_out_dir, "edit_package") if cfg.drive_out_dir else ""
        if drive_edit and os.path.isdir(os.path.join(drive_edit, "media")) and not os.path.isdir(work_media):
            shutil.copytree(os.path.join(drive_edit, "media"), work_media)

        audio_pick = None
        candidates = [
            os.path.join(cfg.work_dir, "stems", "MASTER.wav") if use_bgm else vo_wav,
            os.path.join(drive_edit, "MASTER.wav") if (use_bgm and drive_edit) else (os.path.join(drive_edit, "VO.wav") if drive_edit else ""),
            vo_wav,
            os.path.join(drive_edit, "VO.wav") if drive_edit else "",
            os.path.join(drive_edit, "MASTER.wav") if drive_edit else "",
        ]
        for cand in candidates:
            if cand and os.path.isfile(cand):
                audio_pick = cand
                break

        if audio_pick:
            meta["audio"] = audio_pick
            # Salin ke work_dir agar path relatif selalu valid
            local_aud = os.path.join(cfg.work_dir, "final_audio_clean.wav")
            os.makedirs(cfg.work_dir, exist_ok=True)
            if os.path.abspath(audio_pick) != os.path.abspath(local_aud):
                shutil.copyfile(audio_pick, local_aud)
            audio_pick = local_aud

        # Tulis scene_clean.json di work_dir (tempat folder media/ berada!)
        clean_scene_path = os.path.join(cfg.work_dir, "scene_ultra_clean.json")
        with open(clean_scene_path, "w", encoding="utf-8") as f:
            json.dump(doc, f, indent=2, ensure_ascii=False)

        is_vert = int(meta.get("height") or 1080) > int(meta.get("width") or 1920)
        tag = "9x16_1080x1920" if is_vert else "16x9_1920x1080"
        raw_mp4 = os.path.join(cfg.work_dir, f"raw_{tag}.mp4")
        final_mp4 = os.path.join(cfg.work_dir, f"FINAL_{tag}_ULTRA_CLEAN.mp4")
        drive_ckpt = os.path.join(cfg.drive_out_dir, "render_chunks_clean") if cfg.drive_out_dir else os.path.join(cfg.work_dir, "render_chunks_clean")
        if os.path.exists(drive_ckpt):
            shutil.rmtree(drive_ckpt)

        # Minta encoder kualitas tertinggi (CRF dari live tuning atau default 15 ultra-clean)
        tuned_crf = str(int(self.live_tuning.get("reno_video_crf") or 15))
        os.environ["FFMPEG_CRF"] = tuned_crf
        os.environ["CHRONICLE_CRF"] = tuned_crf
        os.environ["CHRONICLE_NO_GRAIN"] = "1"

        render_acts_resumable(
            scene_path=clean_scene_path,
            out_mp4=raw_mp4,
            drive_dir=drive_ckpt,
            audio_path=audio_pick,
            workers=1,
        )

        # 3. Mastering Pass FFmpeg: H.264 High Profile CRF 15 (near-lossless), 0 noise, audio studio jernih 320kbps 48kHz + faststart!
        if os.path.isfile(raw_mp4):
            cmd = ["ffmpeg", "-y", "-i", raw_mp4]
            if audio_pick and os.path.isfile(audio_pick):
                cmd += ["-i", audio_pick, "-map", "0:v:0", "-map", "1:a:0"]
            else:
                cmd += ["-map", "0:v:0", "-map", "0:a?"]
            cmd += [
                "-c:v", "libx264", "-preset", "slow", "-crf", "15",
                "-profile:v", "high", "-level", "4.2", "-pix_fmt", "yuv420p",
                "-vf", "hqdn3d=1.2:1.2:2.5:2.5",
                "-c:a", "aac", "-b:a", "320k", "-ar", "48000", "-ac", "2",
                "-af", "highpass=f=75,alimiter=limit=0.95",
                "-movflags", "+faststart", "-shortest", final_mp4,
            ]
            r = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
            if r.returncode != 0 or not os.path.isfile(final_mp4):
                print("[Agent 8] mastering fallback:", (r.stderr or "")[-240:])
                shutil.copyfile(raw_mp4, final_mp4)
        out_mp4 = final_mp4 if os.path.isfile(final_mp4) else raw_mp4

        # Salin langsung ke root drive_out_dir agar langsung terlihat di Google Drive!
        drive_final_path = out_mp4
        if cfg.drive_out_dir and os.path.isfile(out_mp4):
            os.makedirs(cfg.drive_out_dir, exist_ok=True)
            drive_final_path = os.path.join(cfg.drive_out_dir, os.path.basename(out_mp4))
            shutil.copyfile(out_mp4, drive_final_path)

        qc_res = {}
        try:
            qc_res = inspect_rendered_video(out_mp4)
        except Exception as exc:
            qc_res = {"warning": str(exc)}

        shorts_mp4 = None
        if cfg.with_shorts and not is_vert:
            shorts_json = os.path.join(cfg.work_dir, "scene_shorts_9x16.json")
            extract_shorts_scene(doc, out_json_path=shorts_json)

        pack_dir = os.path.join(cfg.drive_out_dir or cfg.work_dir, "publish_pack")
        pack = build_publish_pack(
            scene_data=doc,
            main_mp4=out_mp4 if os.path.isfile(out_mp4) else None,
            shorts_mp4=shorts_mp4,
            storyboard_png=os.path.join(cfg.work_dir, "storyboard.png") if os.path.isfile(os.path.join(cfg.work_dir, "storyboard.png")) else None,
            channel=cfg.channel,
            out_root=pack_dir,
            title=cfg.title or cfg.topic,
        )

        # 4. Kirim video MP4 HD jadi ke Telegram bila bridge & bot dikonfigurasi
        tg_video_path = drive_final_path
        if os.path.isfile(tg_video_path) and os.path.getsize(tg_video_path) > 48 * 1024 * 1024:
            # Buat salinan Telegram HD <= 45MB bila master CRF 15 > 48MB (master asli CRF 15 tetap aman di Drive!)
            tg_copy = os.path.join(cfg.work_dir, f"TELEGRAM_{tag}.mp4")
            subprocess.run([
                "ffmpeg", "-y", "-i", tg_video_path,
                "-c:v", "libx264", "-preset", "medium", "-crf", "22", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", tg_copy,
            ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if os.path.isfile(tg_copy) and os.path.getsize(tg_copy) <= 48 * 1024 * 1024:
                tg_video_path = tg_copy

        sent_mp4 = False
        if os.path.isfile(tg_video_path) and os.path.getsize(tg_video_path) <= 48 * 1024 * 1024:
            sent_mp4 = self.bridge.send_telegram_file(
                agent_slug="reno",
                method="sendVideo",
                field_name="video",
                file_path=tg_video_path,
                caption=(
                    f"🚀 <b>Reno (Agent 8) — Video HD Ultra-Clean Selesai!</b>\n"
                    f"📌 <b>{cfg.title or cfg.topic}</b>\n"
                    f"🎬 {tag} · 0% noise · Audio 320kbps 48kHz\n"
                    f"📁 Master &amp; EffectCraft (.ecproj) juga tersimpan aman di Google Drive!"
                ),
                extra_fields={"supports_streaming": "true", "width": str(int(meta.get("width") or 1080)), "height": str(int(meta.get("height") or 1920))},
            )

        self.bridge.heartbeat(
            cfg.project_id, 8, "done",
            f"Render ULTRA-CLEAN HD ({tag}, CRF 15, 0% noise) selesai! {'Video MP4 terkirim ke Telegram ✅' if sent_mp4 else 'File: ' + os.path.basename(drive_final_path)}",
            notify_telegram=not sent_mp4,
            drive_folder=drive_final_path,
        )
        return {"final_mp4": drive_final_path, "sent_to_telegram": sent_mp4, "qc": qc_res, "publish_pack": pack}

    def run_pipeline(self, cfg: StudioProjectConfig) -> Dict[str, Any]:
        os.makedirs(cfg.work_dir, exist_ok=True)
        self._load_live_skills_and_sync_drive(cfg)
        script_path, dossier_path = self.run_agent1_research_script(cfg)
        vo_wav, srt_path, beats_path = self.run_agent2_and_3_voice_and_srt(cfg, script_path)
        manifest_path = self.run_agent4_light_media(cfg, beats_path)
        scene_path = self.run_agent5_scene_director(cfg, srt_path, manifest_path, vo_wav)
        qa_out = self.run_agent6_qa_inspector(cfg, scene_path, script_path, vo_wav)
        edit_out = self.run_agent7_bridge_exporter(cfg, scene_path)

        final_out = None
        if cfg.run_final_render or cfg.workflow == "auto_video":
            final_out = self.run_agent8_render_publish(cfg, scene_path, vo_wav, ultra_clean=True, use_bgm=False)

        return {
            "script": script_path,
            "dossier": dossier_path,
            "vo_wav": vo_wav,
            "srt": srt_path,
            "media_manifest": manifest_path,
            "scene_json": scene_path,
            "qa": qa_out,
            "edit_package": edit_out,
            "final": final_out,
        }
