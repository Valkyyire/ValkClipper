from __future__ import annotations

import gc
import re
import wave
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from config import STATIC_DIR, WHISPER_CACHE_DIR, find_ffmpeg_bins, load_config, run_hidden


def extract_wav(
    video_path: Path,
    wav_path: Path,
    start: float,
    end: float,
) -> None:
    ffmpeg_bin, _ = find_ffmpeg_bins()
    duration = max(0.5, float(end) - float(start))
    cmd = [
        ffmpeg_bin,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-ss",
        f"{max(0.0, float(start)):.3f}",
        "-t",
        f"{duration:.3f}",
        "-i",
        str(video_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(wav_path),
    ]
    res = run_hidden(cmd)
    if res.returncode != 0:
        err = res.stderr.decode("utf-8", errors="replace")
        raise RuntimeError(f"Ошибка извлечения аудио: {err}")


def detect_speech_intervals(
    video_path: Path,
    start: float,
    end: float,
    noise_db: int = -35,
    min_silence_dur: float = 0.7,
) -> list[tuple[float, float]]:
    """
    Runs FFmpeg silencedetect on [start, end] and returns kept speech intervals
    relative to `start` (0.0 .. end-start).
    """
    ffmpeg_bin, _ = find_ffmpeg_bins()
    clip_dur = max(0.5, float(end) - float(start))
    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-ss",
        f"{max(0.0, float(start)):.3f}",
        "-t",
        f"{clip_dur:.3f}",
        "-i",
        str(video_path),
        "-af",
        f"silencedetect=noise={int(noise_db)}dB:d={float(min_silence_dur):.2f}",
        "-f",
        "null",
        "-",
    ]
    res = run_hidden(cmd)
    stderr = res.stderr.decode("utf-8", errors="replace")

    silence_starts = [float(m) for m in re.findall(r"silence_start:\s*([\d.]+)", stderr)]
    silence_ends = [float(m) for m in re.findall(r"silence_end:\s*([\d.]+)", stderr)]

    silences: list[tuple[float, float]] = []
    for i, s_start in enumerate(silence_starts):
        s_end = silence_ends[i] if i < len(silence_ends) else clip_dur
        s_start = max(0.0, min(clip_dur, s_start))
        s_end = max(s_start, min(clip_dur, s_end))
        if s_end - s_start > 0.08:
            silences.append((s_start, s_end))

    if not silences:
        return [(0.0, clip_dur)]

    # Keep small natural breathing padding (0.08s) around speech
    pad = 0.08
    kept: list[tuple[float, float]] = []
    cursor = 0.0
    for s_start, s_end in silences:
        seg_end = min(clip_dur, s_start + pad)
        if seg_end - cursor >= 0.15:
            kept.append((round(cursor, 3), round(seg_end, 3)))
        cursor = max(cursor, s_end - pad)

    if clip_dur - cursor >= 0.15:
        kept.append((round(cursor, 3), round(clip_dur, 3)))

    return kept if kept else [(0.0, clip_dur)]


def remap_timestamp_for_intervals(
    t: float, intervals: list[tuple[float, float]]
) -> float | None:
    """Maps a clip-relative timestamp onto concatenated non-silent timeline."""
    accum = 0.0
    for seg_start, seg_end in intervals:
        if t < seg_start:
            # Dropped inside silence: snap to start of this speech block
            return round(accum, 3)
        if seg_start <= t <= seg_end:
            return round(accum + (t - seg_start), 3)
        accum += seg_end - seg_start
    return round(accum, 3)


def censor_word(word: str, compiled_patterns: list[re.Pattern[str]]) -> str:
    cleaned = word
    for pat in compiled_patterns:
        def _mask(m: re.Match[str]) -> str:
            tok = m.group(0)
            if len(tok) <= 2:
                return "*" * len(tok)
            return tok[0] + ("*" * (len(tok) - 2)) + tok[-1]

        cleaned = pat.sub(_mask, cleaned)
    return cleaned


def _compile_censor_patterns() -> list[re.Pattern[str]]:
    cfg = load_config()
    patterns = cfg.get("censor_patterns", [])
    compiled: list[re.Pattern[str]] = []
    for p in patterns:
        try:
            compiled.append(re.compile(p, re.IGNORECASE | re.UNICODE))
        except re.error:
            pass
    return compiled


def _load_wav_float32(wav_path: Path) -> np.ndarray:
    """Reads 16kHz mono PCM16 WAV into float32 numpy array without PyAV."""
    with wave.open(str(wav_path), "rb") as wf:
        raw = wf.readframes(wf.getnframes())
    if not raw:
        return np.zeros(0, dtype=np.float32)
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def transcribe_clip(
    wav_path: Path,
    model_size: str = "base",
    language: str = "ru",
    use_cuda: bool = False,
) -> list[dict[str, Any]]:
    """
    Transcribes WAV with faster-whisper and returns phrase chunks (1-3 words)
    with per-word timestamps, freeing model memory right after.
    """
    from faster_whisper import WhisperModel

    audio_arr = _load_wav_float32(wav_path)
    if audio_arr.size == 0:
        return []

    device = "cuda" if use_cuda else "cpu"
    compute_type = "float16" if use_cuda else "int8"

    model = None
    try:
        model = WhisperModel(
            model_size,
            device=device,
            compute_type=compute_type,
            download_root=str(WHISPER_CACHE_DIR),
        )
        segments, _ = model.transcribe(
            audio_arr,
            language=language,
            vad_filter=True,
            word_timestamps=True,
        )

        raw_words: list[dict[str, Any]] = []
        for seg in segments:
            if seg.words:
                for w in seg.words:
                    text = (w.word or "").strip()
                    if not text:
                        continue
                    raw_words.append(
                        {
                            "word": text,
                            "start": round(float(w.start), 3),
                            "end": round(float(w.end), 3),
                        }
                    )
            else:
                text = (seg.text or "").strip()
                if text:
                    raw_words.append(
                        {
                            "word": text,
                            "start": round(float(seg.start), 3),
                            "end": round(float(seg.end), 3),
                        }
                    )

        # Group words into punchy 1..3 word TikTok chunks
        chunks: list[dict[str, Any]] = []
        buf: list[dict[str, Any]] = []
        for item in raw_words:
            buf.append(item)
            ends_sentence = item["word"][-1:] in ".!?,;:"
            long_phrase = len(buf) >= 3 or sum(len(x["word"]) for x in buf) >= 18
            gap_break = (
                len(buf) > 1 and (item["start"] - buf[-2]["end"]) > 0.45
            )
            if gap_break and len(buf) > 1:
                last = buf.pop()
                chunks.append(_pack_chunk(buf))
                buf = [last]
            elif ends_sentence or long_phrase:
                chunks.append(_pack_chunk(buf))
                buf = []
        if buf:
            chunks.append(_pack_chunk(buf))

        return chunks
    finally:
        if model is not None:
            del model
        gc.collect()


def _pack_chunk(words: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "start": words[0]["start"],
        "end": max(words[-1]["end"], words[0]["start"] + 0.12),
        "text": " ".join(w["word"] for w in words),
        "words": words,
    }


def _hex_to_ass_bgr(hex_color: str) -> str:
    h = hex_color.strip().lstrip("#")
    if len(h) != 6:
        return "&H0000E6FF&"
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H00{b.upper()}{g.upper()}{r.upper()}&"


def _fmt_ass_time(seconds: float) -> str:
    s = max(0.0, float(seconds))
    hrs = int(s // 3600)
    mins = int((s % 3600) // 60)
    secs = int(s % 60)
    cs = int(round((s - int(s)) * 100))
    if cs >= 100:
        cs = 99
    return f"{hrs}:{mins:02d}:{secs:02d}.{cs:02d}"


FONT_CATALOG: dict[str, tuple[str, str]] = {
    "montserrat": ("Montserrat ExtraBold", "Montserrat-ExtraBold.ttf"),
    "dela": ("Dela Gothic One", "DelaGothicOne-Regular.ttf"),
    "russo": ("Russo One", "RussoOne-Regular.ttf"),
    "bebas": ("Bebas Neue", "BebasNeue-Regular.ttf"),
    "impact": ("Impact", r"C:\Windows\Fonts\impact.ttf"),
    "arial_black": ("Arial Black", r"C:\Windows\Fonts\ariblk.ttf"),
}


def _resolve_ass_font(font_key: str) -> str:
    ass_name, rel_or_abs = FONT_CATALOG.get(font_key, FONT_CATALOG["montserrat"])
    p = Path(rel_or_abs)
    if not p.is_absolute():
        p = STATIC_DIR / "fonts" / rel_or_abs
    if p.exists():
        return ass_name
    return _pick_system_font()


def _pick_system_font() -> str:
    bundled = STATIC_DIR / "fonts" / "Montserrat-ExtraBold.ttf"
    if bundled.exists():
        return "Montserrat ExtraBold"
    candidates = [
        Path(r"C:\Windows\Fonts\montserrat-extrabold.ttf"),
        Path(r"C:\Windows\Fonts\impact.ttf"),
        Path(r"C:\Windows\Fonts\ariblk.ttf"),
        Path(r"C:\Windows\Fonts\arialbd.ttf"),
    ]
    for p in candidates:
        if p.exists():
            if "impact" in p.name.lower():
                return "Impact"
            if "ariblk" in p.name.lower():
                return "Arial Black"
            if "montserrat" in p.name.lower():
                return "Montserrat ExtraBold"
    return "Arial"


def generate_ass(
    chunks: list[dict[str, Any]],
    ass_path: Path,
    font_size: int = 62,
    y_pct: float = 31.0,
    highlight_hex: str = "#FFE600",
    censor: bool = True,
    speech_intervals: list[tuple[float, float]] | None = None,
    font_key: str = "montserrat",
) -> Path:
    """
    Generates an ASS subtitle file for 1080x1920 vertical canvas with
    word-by-word active color highlighting.
    """
    font_name = _resolve_ass_font(font_key)
    hl_bgr = _hex_to_ass_bgr(highlight_hex)
    white_bgr = "&H00FFFFFF&"
    y_px = int(max(60, min(1860, round((float(y_pct) / 100.0) * 1920))))
    patterns = _compile_censor_patterns() if censor else []

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font_name},{int(font_size)},{white_bgr},{hl_bgr},&H00000000&,&H96000000&,-1,0,0,0,100,100,0,0,1,4.5,2,5,40,40,20,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

    lines: list[str] = []
    for chunk in chunks:
        edited_text = (chunk.get("text") or "").strip()
        if not edited_text:
            continue

        orig_words = chunk.get("words") or []
        edited_tokens = edited_text.split()

        # Re-sync word list if user edited text manually in UI
        word_entries: list[dict[str, Any]] = []
        if len(edited_tokens) == len(orig_words) and orig_words:
            for tok, ow in zip(edited_tokens, orig_words):
                word_entries.append(
                    {
                        "word": tok,
                        "start": float(ow["start"]),
                        "end": float(ow["end"]),
                    }
                )
        else:
            c_start = float(chunk.get("start", 0.0))
            c_end = max(c_start + 0.15, float(chunk.get("end", c_start + 0.5)))
            step = (c_end - c_start) / max(1, len(edited_tokens))
            for idx, tok in enumerate(edited_tokens):
                word_entries.append(
                    {
                        "word": tok,
                        "start": c_start + idx * step,
                        "end": c_start + (idx + 1) * step,
                    }
                )

        if speech_intervals:
            remapped: list[dict[str, Any]] = []
            for we in word_entries:
                ns = remap_timestamp_for_intervals(we["start"], speech_intervals)
                ne = remap_timestamp_for_intervals(we["end"], speech_intervals)
                if ns is None or ne is None:
                    continue
                if ne <= ns:
                    ne = ns + 0.12
                remapped.append({"word": we["word"], "start": ns, "end": ne})
            word_entries = remapped

        if not word_entries:
            continue

        # Apply profanity censoring and uppercase
        display_words = []
        for we in word_entries:
            w_txt = we["word"]
            if censor and patterns:
                w_txt = censor_word(w_txt, patterns)
            display_words.append(w_txt.upper())

        # Emit one ASS event per active word so the spoken word lights up cleanly
        for active_idx, we in enumerate(word_entries):
            ev_start = float(we["start"])
            if active_idx + 1 < len(word_entries):
                ev_end = max(ev_start + 0.06, float(word_entries[active_idx + 1]["start"]))
            else:
                ev_end = max(ev_start + 0.12, float(we["end"]))

            parts: list[str] = []
            for j, dw in enumerate(display_words):
                safe_dw = dw.replace("{", "(").replace("}", ")")
                if j == active_idx:
                    parts.append(f"{{\\c{hl_bgr}\\fscx108\\fscy108}}{safe_dw}{{\\c{white_bgr}\\fscx100\\fscy100}}")
                else:
                    parts.append(safe_dw)
            joined = " ".join(parts)
            lines.append(
                f"Dialogue: 0,{_fmt_ass_time(ev_start)},{_fmt_ass_time(ev_end)},Default,,0,0,0,,{{\\pos(540,{y_px})}}{joined}"
            )

    ass_path.write_text(header + "\n".join(lines) + "\n", encoding="utf-8-sig")
    return ass_path


def _load_pil_font(size: int, font_key: str = "montserrat") -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    _, rel_or_abs = FONT_CATALOG.get(font_key, FONT_CATALOG["montserrat"])
    chosen = Path(rel_or_abs)
    if not chosen.is_absolute():
        chosen = STATIC_DIR / "fonts" / rel_or_abs
    bundled = STATIC_DIR / "fonts" / "Montserrat-ExtraBold.ttf"
    for path in (
        str(chosen),
        str(bundled),
        r"C:\Windows\Fonts\ariblk.ttf",
        r"C:\Windows\Fonts\arialbd.ttf",
        r"C:\Windows\Fonts\impact.ttf",
        r"C:\Windows\Fonts\segoeui.ttf",
    ):
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                pass
    return ImageFont.load_default()


def render_hook_overlay(
    text: str,
    out_png: Path,
    style: str = "white_box",
    font_size: int = 44,
    font_key: str = "montserrat",
) -> tuple[Path, int, int]:
    """
    Renders TikTok-style top hook header (white/black rounded pill blocks or outlined text)
    into a transparent RGBA PNG for reliable FFmpeg overlay.
    """
    clean_text = text.strip().upper()
    if not clean_text:
        raise ValueError("Пустой текст заголовка")

    font = _load_pil_font(int(font_size), font_key=font_key)
    max_line_w = 920
    pad_x = 26
    pad_y = 12
    line_gap = 6

    dummy = Image.new("RGBA", (1080, 400), (0, 0, 0, 0))
    draw = ImageDraw.Draw(dummy)

    # Word wrap
    words = clean_text.split()
    lines: list[str] = []
    cur = ""
    for w in words:
        trial = (cur + " " + w).strip()
        bbox = draw.textbbox((0, 0), trial, font=font)
        if bbox[2] - bbox[0] <= max_line_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)

    line_metrics: list[tuple[str, int, int]] = []
    max_w = 0
    total_h = 0
    for line in lines:
        bbox = draw.textbbox((0, 0), line, font=font)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]
        box_w = tw + pad_x * 2
        box_h = th + pad_y * 2
        line_metrics.append((line, box_w, box_h))
        max_w = max(max_w, box_w)
        total_h += box_h + line_gap
    total_h = max(10, total_h - line_gap + 12)
    canvas_w = min(1040, max(100, max_w + 16))

    img = Image.new("RGBA", (canvas_w, total_h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    y_cur = 4
    for line, box_w, box_h in line_metrics:
        x0 = (canvas_w - box_w) // 2
        if style in ("white_box", "black_box"):
            bg = (255, 255, 255, 245) if style == "white_box" else (15, 16, 20, 235)
            fg = (15, 16, 20, 255) if style == "white_box" else (255, 255, 255, 255)
            d.rounded_rectangle([x0, y_cur, x0 + box_w, y_cur + box_h], radius=14, fill=bg)
            bbox = d.textbbox((0, 0), line, font=font)
            tx = x0 + (box_w - (bbox[2] - bbox[0])) // 2 - bbox[0]
            ty = y_cur + (box_h - (bbox[3] - bbox[1])) // 2 - bbox[1]
            d.text((tx, ty), line, font=font, fill=fg)
        else:
            bbox = d.textbbox((0, 0), line, font=font)
            tx = (canvas_w - (bbox[2] - bbox[0])) // 2 - bbox[0]
            ty = y_cur + pad_y - bbox[1]
            d.text(
                (tx, ty),
                line,
                font=font,
                fill=(255, 255, 255, 255),
                stroke_width=4,
                stroke_fill=(0, 0, 0, 255),
            )
        y_cur += box_h + line_gap

    img.save(out_png, "PNG")
    return out_png, canvas_w, total_h
