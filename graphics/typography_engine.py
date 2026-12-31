from __future__ import annotations
import logging

import os
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PIL import Image, ImageDraw, ImageFont
logger = logging.getLogger(__name__)


# ==============================================================================
# 1. FONT PAIRING SYSTEM DOKUMENTER
# ==============================================================================
_LOCAL_FONTS_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "assets",
    "fonts",
)

_SYSTEM_FONT_CANDIDATES = {
    "sans_bold": [
        os.path.join(_LOCAL_FONTS_DIR, "Inter-Bold.ttf"),
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ],
    "sans": [
        os.path.join(_LOCAL_FONTS_DIR, "Inter-Regular.ttf"),
        os.path.join(_LOCAL_FONTS_DIR, "Inter-Bold.ttf"),
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ],
    "serif_bold": [
        os.path.join(_LOCAL_FONTS_DIR, "PlayfairDisplay-Bold.ttf"),
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
    ],
    "serif": [
        os.path.join(_LOCAL_FONTS_DIR, "PlayfairDisplay-Italic.ttf"),
        os.path.join(_LOCAL_FONTS_DIR, "PlayfairDisplay-Bold.ttf"),
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf",
    ],
    "mono_bold": [
        os.path.join(_LOCAL_FONTS_DIR, "JetBrainsMono-Bold.ttf"),
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf",
    ],
    "mono": [
        os.path.join(_LOCAL_FONTS_DIR, "JetBrainsMono-Bold.ttf"),
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
    ],
}

FONT_PAIRINGS: Dict[str, Dict[str, str]] = {
    "vox_editorial": {
        "heading": "sans_bold",
        "body": "sans",
        "mono": "mono_bold",
        "caption": "sans_bold",
    },
    "johnny_harris_map": {
        "heading": "mono_bold",
        "body": "sans",
        "mono": "mono",
        "caption": "sans_bold",
    },
    "archival_dossier": {
        "heading": "serif_bold",
        "body": "mono",
        "mono": "mono_bold",
        "caption": "sans_bold",
    },
    "data_journalism": {
        "heading": "sans_bold",
        "body": "sans",
        "mono": "mono",
        "caption": "sans",
    },
    "cinematic_serif": {
        "heading": "serif_bold",
        "body": "serif",
        "mono": "mono",
        "caption": "sans",
    },
}


def get_font_pairing(pairing_name: str = "vox_editorial") -> Dict[str, str]:
    key = str(pairing_name or "vox_editorial").strip().lower()
    return dict(FONT_PAIRINGS.get(key, FONT_PAIRINGS["vox_editorial"]))


def load_paired_font(role: str = "heading", size: int = 36, pairing_name: str = "vox_editorial") -> ImageFont.FreeTypeFont:
    pairing = get_font_pairing(pairing_name)
    family = pairing.get(role, role)
    sz = max(10, int(size))
    for path in _SYSTEM_FONT_CANDIDATES.get(family, _SYSTEM_FONT_CANDIDATES["sans_bold"]):
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, sz)
            except Exception as _exc:
                logger.warning("[load_paired_font] gagal memuat font: %s", _exc)
                pass
    try:
        from assets import get_font
        return get_font(family, sz)
    except Exception:
        return ImageFont.load_default()


# ==============================================================================
# 2. RICH TEXT TOKENIZER & AUTOMATIC PIXEL-AWARE LINE BREAKING
# ==============================================================================
_TOKEN_RE = re.compile(r"(==[^=]+==|\*[^*]+\*|~[^~]+~)")


def parse_rich_tokens(text: str) -> List[Tuple[str, str]]:
    """
    Pecah teks bermarkup menjadi list (kata/frasa, style):
      *kata*   -> 'hl'   (stabilo kuning)
      ==kata== -> 'inv'  (kotak hitam teks terang)
      ~kata~   -> 'wave' (garis bawah merah)
      biasa    -> 'plain'
    """
    tokens: List[Tuple[str, str]] = []
    pos = 0
    raw = str(text or "")
    for m in _TOKEN_RE.finditer(raw):
        if m.start() > pos:
            tokens.append((raw[pos:m.start()], "plain"))
        seg = m.group(0)
        if seg.startswith("==") and seg.endswith("=="):
            tokens.append((seg[2:-2], "inv"))
        elif seg.startswith("*") and seg.endswith("*"):
            tokens.append((seg[1:-1], "hl"))
        elif seg.startswith("~") and seg.endswith("~"):
            tokens.append((seg[1:-1], "wave"))
        pos = m.end()
    if pos < len(raw):
        tokens.append((raw[pos:], "plain"))
    return tokens


def wrap_rich_text(
    text: str,
    max_width_px: int,
    font: ImageFont.FreeTypeFont,
) -> List[List[Tuple[str, str]]]:
    """
    Pemecahan baris otomatis berbasis lebar piksel aktual dengan tetap menjaga
    gaya highlight per-kata di setiap baris.
    """
    dummy = Image.new("L", (16, 16), 0)
    draw = ImageDraw.Draw(dummy)

    def _measure(s: str) -> float:
        bbox = draw.textbbox((0, 0), s, font=font)
        return float(bbox[2] - bbox[0])

    # Pecah token menjadi unit kata individual agar wrapping presisi
    word_units: List[Tuple[str, str]] = []
    for chunk, style in parse_rich_tokens(text):
        parts = chunk.split(" ")
        for idx, p in enumerate(parts):
            if p != "":
                word_units.append((p, style))
            if idx < len(parts) - 1:
                word_units.append((" ", style))

    lines: List[List[Tuple[str, str]]] = []
    curr_line: List[Tuple[str, str]] = []
    curr_w = 0.0
    limit = max(80.0, float(max_width_px))

    for word, style in word_units:
        if word == " " and not curr_line:
            continue
        w_px = _measure(word)
        if curr_line and (curr_w + w_px > limit) and word != " ":
            # Hapus spasi di ujung baris sebelum pindah baris
            if curr_line and curr_line[-1][0] == " ":
                curr_line.pop()
            lines.append(curr_line)
            curr_line = [(word, style)]
            curr_w = w_px
        else:
            curr_line.append((word, style))
            curr_w += w_px

    if curr_line:
        if curr_line[-1][0] == " ":
            curr_line.pop()
        lines.append(curr_line)

    return lines if lines else [[]]


# ==============================================================================
# 3. NATURAL WORD-BY-WORD & TYPEWRITER TIMING ENGINE
# ==============================================================================
def compute_word_timings(
    text: str,
    start_t: float,
    end_t: float,
    pause_punctuation: bool = True,
) -> List[Dict[str, Any]]:
    """
    Hitung timestamp kemunculan tiap kata secara natural (memperhitungkan panjang kata
    serta jeda mikro pada tanda baca koma/titik).
    """
    tokens = parse_rich_tokens(text)
    words_meta: List[Tuple[str, str]] = []
    for chunk, style in tokens:
        for w in chunk.split():
            if w:
                words_meta.append((w, style))

    if not words_meta:
        return []

    total_dur = max(0.15, float(end_t) - float(start_t))
    weights: List[float] = []
    for w, _ in words_meta:
        base_w = max(2.0, float(len(re.sub(r"[^\w]", "", w))))
        if pause_punctuation:
            if w.endswith((".", "!", "?")):
                base_w += 4.5
            elif w.endswith((",", ";", ":")):
                base_w += 2.2
        weights.append(base_w)

    sum_w = sum(weights)
    cursor = float(start_t)
    schedule: List[Dict[str, Any]] = []

    for (w, style), wt in zip(words_meta, weights):
        dur = total_dur * (wt / sum_w)
        schedule.append({
            "word": w,
            "style": style,
            "t_start": round(cursor, 4),
            "t_end": round(cursor + dur, 4),
        })
        cursor += dur

    return schedule


# ==============================================================================
# 4. RENDERER BLOK TIPOGRAFI DOKUMENTER (RGBA)
# ==============================================================================
def render_rich_text_block(
    text: str,
    max_width_px: int = 860,
    font_size: int = 44,
    pairing_name: str = "vox_editorial",
    role: str = "heading",
    text_color: Tuple[int, int, int, int] = (245, 245, 245, 255),
    hl_color: Tuple[int, int, int, int] = (255, 214, 10, 235),
    hl_ink: Tuple[int, int, int, int] = (20, 22, 25, 255),
    reveal_ratio: float = 1.0,
    active_word_idx: Optional[int] = None,
    align: str = "center",
    line_spacing: float = 1.28,
) -> Image.Image:
    """
    Render blok teks kaya gaya Vox/Johnny Harris ke kanvas RGBA transparan.
    Mendukung animasi word-by-word (reveal_ratio 0..1) dan sorotan kata aktif.
    """
    font = load_paired_font(role=role, size=font_size, pairing_name=pairing_name)
    wrapped_lines = wrap_rich_text(text, max_width_px=max_width_px, font=font)

    dummy = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
    d0 = ImageDraw.Draw(dummy)
    ascent, descent = font.getmetrics()
    line_h = int((ascent + descent) * line_spacing)
    pad_x, pad_y = 24, 16

    # Hitung ukuran tiap baris & total kata
    line_widths: List[float] = []
    total_words = 0
    for line in wrapped_lines:
        lw = 0.0
        for tok, _ in line:
            bb = d0.textbbox((0, 0), tok, font=font)
            lw += float(bb[2] - bb[0])
            if tok.strip():
                total_words += 1
        line_widths.append(lw)

    canvas_w = max(64, int(max(line_widths, default=120) + pad_x * 2))
    canvas_h = max(48, int(len(wrapped_lines) * line_h + pad_y * 2))
    canvas = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)

    visible_word_limit = int(round(max(0.0, min(1.0, reveal_ratio)) * total_words))
    word_counter = 0

    for row_idx, line in enumerate(wrapped_lines):
        lw = line_widths[row_idx]
        if align == "left":
            cursor_x = float(pad_x)
        elif align == "right":
            cursor_x = float(canvas_w - pad_x - lw)
        else:
            cursor_x = float((canvas_w - lw) * 0.5)

        cursor_y = float(pad_y + row_idx * line_h)

        for tok, style in line:
            bb = draw.textbbox((0, 0), tok, font=font)
            tw = float(bb[2] - bb[0])
            is_word = bool(tok.strip())

            if is_word:
                if word_counter >= visible_word_limit:
                    cursor_x += tw
                    word_counter += 1
                    continue
                is_active = (active_word_idx is not None and word_counter == active_word_idx)
                word_counter += 1
            else:
                is_active = False

            eff_style = "hl" if is_active else style

            if eff_style == "hl" and is_word:
                draw.rounded_rectangle(
                    [cursor_x - 6, cursor_y - 2, cursor_x + tw + 6, cursor_y + ascent + 4],
                    radius=6,
                    fill=hl_color,
                )
                draw.text((cursor_x, cursor_y), tok, font=font, fill=hl_ink)
            elif eff_style == "inv" and is_word:
                draw.rectangle(
                    [cursor_x - 5, cursor_y - 2, cursor_x + tw + 5, cursor_y + ascent + 4],
                    fill=(18, 20, 24, 245),
                )
                draw.text((cursor_x, cursor_y), tok, font=font, fill=(255, 255, 255, 255))
            else:
                draw.text((cursor_x, cursor_y), tok, font=font, fill=text_color)
                if eff_style == "wave" and is_word:
                    wy = cursor_y + ascent + 4
                    draw.line([(cursor_x, wy), (cursor_x + tw, wy)], fill=(230, 57, 70, 255), width=3)

            cursor_x += tw

    return canvas
