from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from config import find_ffmpeg_bins


def download_video_by_url(url: str, out_path: Path, progress_cb: Any = None) -> str:
    """Downloads video from YouTube/Twitch/Kick via yt-dlp into `out_path`."""
    import yt_dlp

    ffmpeg_bin, _ = find_ffmpeg_bins()
    clean_url = url.strip()
    if not clean_url:
        raise ValueError("Укажите ссылку на видео")

    def _hook(d: dict[str, Any]) -> None:
        if not progress_cb:
            return
        st = d.get("status")
        if st == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            done = d.get("downloaded_bytes") or 0
            if total > 0:
                pct = min(100, int(done * 100 / total))
                mb_done = done / (1024 * 1024)
                mb_tot = total / (1024 * 1024)
                progress_cb(pct, f"Скачивание видео: {pct}% ({mb_done:.1f} / {mb_tot:.1f} МБ)")
            else:
                mb_done = done / (1024 * 1024)
                progress_cb(0, f"Скачивание видео: {mb_done:.1f} МБ")
        elif st == "finished":
            progress_cb(100, "Скачивание завершено, сборка MP4...")

    ydl_opts: dict[str, Any] = {
        "format": "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[height<=1080][ext=mp4]/b[ext=mp4]/b",
        "outtmpl": str(out_path.with_suffix(".%(ext)s")),
        "merge_output_format": "mp4",
        "ffmpeg_location": str(Path(ffmpeg_bin).parent),
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "progress_hooks": [_hook],
    }

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(clean_url, download=True)
        title = str(info.get("title") or "youtube_video")

    if not out_path.exists():
        # Check if yt-dlp wrote a slightly different extension before merge
        candidates = list(out_path.parent.glob(f"{out_path.stem}.*"))
        if candidates:
            candidates[0].rename(out_path)
        else:
            raise RuntimeError("Не удалось сохранить скачанное видео")

    return title


def _extract_json_array(text: str | None) -> list[dict[str, Any]]:
    cleaned = (text or "").strip()
    if not cleaned:
        raise RuntimeError("ИИ вернул пустой ответ, попробуйте ещё раз")
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    m = re.search(r"\[.*\]", cleaned, re.DOTALL)
    if m:
        cleaned = m.group(0)
    data = json.loads(cleaned)
    if not isinstance(data, list):
        raise ValueError("LLM вернула не список клипов")
    return data


def find_viral_clips_llm(
    chunks: list[dict[str, Any]],
    duration: float,
    clip_count: int,
    provider: str,
    api_key: str,
) -> list[dict[str, Any]]:
    """
    SupoClip-style LLM viral moment finder.
    API key is used strictly in-memory for this request and never persisted.
    """
    key = api_key.strip()
    if not key:
        raise ValueError("Введите API-ключ")

    count = max(1, min(10, int(clip_count)))

    # Format compact transcript lines (cap at ~18k chars to fit any free tier context)
    lines: list[str] = []
    total_chars = 0
    for ch in chunks:
        line = f"[{ch['start']:.1f}s - {ch['end']:.1f}s] {ch['text']}"
        if total_chars + len(line) > 18000:
            break
        lines.append(line)
        total_chars += len(line) + 1
    transcript_txt = "\n".join(lines) if lines else "(Речь не распознана)"

    prompt = (
        f"Ты — опытный режиссёр нарезки Shorts/TikTok (как SupoClip/OpusClip).\n"
        f"Длительность видео: {duration:.1f} сек.\n"
        f"Найди ровно {count} самых смешных, эмоциональных или вирусных фрагментов из расшифровки ниже.\n"
        f"Каждый клип должен быть длиной от 18 до 65 секунд и не выходить за пределы 0..{duration:.1f}.\n"
        f"Верни СТРОГО JSON-массив без пояснений, формата:\n"
        f'[{{"start": 12.0, "end": 45.0, "title": "КОРОТКИЙ ЗАГОЛОВОК КАПСОМ", "reason": "Почему зайдёт", "score": 95}}]\n\n'
        f"Расшифровка:\n{transcript_txt}"
    )

    if provider == "gemini":
        url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={key}"
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.4},
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Ошибка Gemini API ({e.code}): {err_body[:300]}")
        raw_text = body["candidates"][0]["content"]["parts"][0]["text"]
    else:
        if provider == "orcarouter":
            url = "https://api.orcarouter.ai/v1/chat/completions"
            model = "z-ai/glm-5.3-flash-free"
        elif provider == "openrouter":
            url = "https://openrouter.ai/api/v1/chat/completions"
            model = "openrouter/free"
        else:
            url = "https://api.openai.com/v1/chat/completions"
            model = "gpt-4o-mini"

        payload = {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.4,
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {key}",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Ошибка API ({e.code}): {err_body[:300]}")
        msg = body["choices"][0]["message"]
        raw_text = msg.get("content") or msg.get("reasoning") or ""

    clips = _extract_json_array(raw_text)[:count]
    normalized: list[dict[str, Any]] = []
    for c in clips:
        s = max(0.0, min(duration - 5.0, float(c.get("start", 0.0))))
        e = max(s + 5.0, min(duration, float(c.get("end", min(duration, s + 35.0)))))
        normalized.append(
            {
                "start": round(s, 1),
                "end": round(e, 1),
                "title": str(c.get("title") or "ЛУЧШИЙ МОМЕНТ").strip().upper(),
                "reason": str(c.get("reason") or "").strip(),
                "score": int(c.get("score") or 90),
            }
        )
    return normalized
