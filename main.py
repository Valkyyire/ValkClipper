from __future__ import annotations

import json
import queue
import shutil
import socket
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import Body, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from config import (
    BASE_DIR,
    ICON_PATH,
    OUTPUT_DIR,
    STATIC_DIR,
    TEMP_DIR,
    UPLOADS_DIR,
    detect_hardware,
    find_ffmpeg_bins,
    load_config,
    save_config,
)
from detector import build_timeline_assets, detect_webcam_box, find_audio_peaks
from presets import delete_preset, list_presets, save_preset
from subtitles import extract_wav, transcribe_clip
from video_processor import probe_video, render_clip
from youtube_clipper import download_video_by_url, find_viral_clips_llm

app = FastAPI(title="ValkClipper")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

# In-memory registries for uploaded files and background render queue
FILES_DB: dict[str, dict[str, Any]] = {}
QUEUE_DB: dict[str, dict[str, Any]] = {}
QUEUE_ORDER: list[str] = []
JOB_QUEUE: queue.Queue[str] = queue.Queue()
STATE_LOCK = threading.Lock()


def _sanitize_filename(name: str) -> str:
    keep = "".join(c if c.isalnum() or c in "._- ()абвгдеёжзийклмнопрстуфхцчшщъыьэюяАБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯіїєґІЇЄҐ" else "_" for c in name)
    return keep.strip() or f"clip_{uuid.uuid4().hex[:6]}"


def _worker_loop() -> None:
    while True:
        job_id = JOB_QUEUE.get()
        try:
            with STATE_LOCK:
                job = QUEUE_DB.get(job_id)
                if not job:
                    continue
                job["status"] = "running"
                job["stage"] = "Подготовка..."
                job["progress"] = 5

            file_info = FILES_DB.get(job["file_id"])
            if not file_info:
                raise RuntimeError("Исходный файл не найден в памяти сервера")

            video_path = Path(file_info["path"])
            meta = file_info["meta"]
            settings = job["settings"]
            sub_chunks = job.get("subtitles")

            # Auto-transcribe if subtitles are enabled and weren't pre-edited (e.g. batch mode)
            if settings.get("sub_enabled") and not sub_chunks and meta.get("has_audio"):
                with STATE_LOCK:
                    job["stage"] = "Извлечение аудио и Whisper..."
                    job["progress"] = 18

                wav_path = TEMP_DIR / f"batch_{job_id}.wav"
                try:
                    t_start = float(settings.get("trim_start", 0.0))
                    t_end = float(settings.get("trim_end", meta["duration"]))
                    if t_end <= t_start:
                        t_end = float(meta["duration"])
                    extract_wav(video_path, wav_path, t_start, t_end)

                    hw = detect_hardware()
                    model_name = str(settings.get("sub_model", hw["recommended_whisper"]))
                    sub_chunks = transcribe_clip(
                        wav_path,
                        model_size=model_name,
                        language="ru",
                        use_cuda=bool(hw["cuda_available"]),
                    )
                finally:
                    if wav_path.exists():
                        wav_path.unlink(missing_ok=True)

            out_dir = Path(job["output_dir"])
            out_dir.mkdir(parents=True, exist_ok=True)
            stem = _sanitize_filename(Path(file_info["filename"]).stem)
            out_name = f"{stem}_clip_{job_id[:6]}.mp4"
            out_path = out_dir / out_name

            def _on_progress(stage: str, pct: int) -> None:
                with STATE_LOCK:
                    if job_id in QUEUE_DB:
                        QUEUE_DB[job_id]["stage"] = stage
                        QUEUE_DB[job_id]["progress"] = pct

            render_clip(
                video_path=video_path,
                out_path=out_path,
                meta=meta,
                settings=settings,
                subtitles_chunks=sub_chunks,
                progress_cb=_on_progress,
            )

            with STATE_LOCK:
                job["status"] = "done"
                job["stage"] = "Готово"
                job["progress"] = 100
                job["out_file"] = str(out_path)
                job["out_name"] = out_name

        except Exception as exc:
            with STATE_LOCK:
                if job_id in QUEUE_DB:
                    QUEUE_DB[job_id]["status"] = "error"
                    QUEUE_DB[job_id]["stage"] = "Ошибка"
                    QUEUE_DB[job_id]["error"] = str(exc)
        finally:
            JOB_QUEUE.task_done()


_worker_started = False


@app.on_event("startup")
def _startup() -> None:
    global _worker_started
    find_ffmpeg_bins()
    threading.Thread(target=detect_hardware, daemon=True).start()
    if not _worker_started:
        t = threading.Thread(target=_worker_loop, daemon=True)
        t.start()
        _worker_started = True


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    html_file = STATIC_DIR / "index.html"
    return HTMLResponse(html_file.read_text(encoding="utf-8"))


@app.get("/api/system")
def api_system() -> dict[str, Any]:
    cfg = load_config()
    hw = detect_hardware()
    return {
        **hw,
        "output_dir": cfg.get("output_dir", str(OUTPUT_DIR)),
        "censor_patterns": cfg.get("censor_patterns", []),
    }


@app.post("/api/upload")
async def api_upload(file: UploadFile = File(...)) -> dict[str, Any]:
    orig_name = file.filename or "video.mp4"
    ext = Path(orig_name).suffix.lower() or ".mp4"
    file_id = uuid.uuid4().hex[:12]
    dest = UPLOADS_DIR / f"{file_id}{ext}"

    with dest.open("wb") as out_f:
        shutil.copyfileobj(file.file, out_f)

    try:
        meta = probe_video(dest)
    except Exception as exc:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=str(exc))

    FILES_DB[file_id] = {
        "file_id": file_id,
        "filename": orig_name,
        "path": str(dest),
        "meta": meta,
    }
    return {
        "file_id": file_id,
        "filename": orig_name,
        "meta": meta,
        "video_url": f"/api/video/{file_id}",
    }


@app.get("/api/video/{file_id}")
def api_stream_video(file_id: str) -> FileResponse:
    info = FILES_DB.get(file_id)
    if not info:
        raise HTTPException(status_code=404, detail="Файл не найден")
    return FileResponse(info["path"])


@app.get("/api/timeline-data/{file_id}")
def api_timeline_data(file_id: str) -> dict[str, Any]:
    info = FILES_DB.get(file_id)
    if not info:
        raise HTTPException(status_code=404, detail="Файл не найден")
    meta = info["meta"]
    return build_timeline_assets(
        Path(info["path"]),
        duration=float(meta["duration"]),
        has_audio=bool(meta["has_audio"]),
    )


@app.post("/api/detect-webcam")
def api_detect_webcam(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    file_id = payload.get("file_id", "")
    timestamp = float(payload.get("timestamp", 2.0))
    info = FILES_DB.get(file_id)
    if not info:
        raise HTTPException(status_code=404, detail="Видео не загружено")
    try:
        return detect_webcam_box(Path(info["path"]), timestamp=timestamp)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/find-peaks")
def api_find_peaks(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    file_id = payload.get("file_id", "")
    info = FILES_DB.get(file_id)
    if not info:
        raise HTTPException(status_code=404, detail="Видео не загружено")
    cfg = load_config()
    peaks = find_audio_peaks(
        Path(info["path"]),
        duration=float(info["meta"]["duration"]),
        has_audio=bool(info["meta"]["has_audio"]),
        top_n=int(payload.get("top_n", 8)),
        pre_seconds=float(payload.get("pre_seconds", cfg.get("peak_pre_seconds", 12.0))),
        post_seconds=float(payload.get("post_seconds", cfg.get("peak_post_seconds", 18.0))),
        min_gap_seconds=float(payload.get("min_gap_seconds", cfg.get("peak_min_gap_seconds", 20.0))),
    )
    return {"peaks": peaks}


@app.post("/api/transcribe")
def api_transcribe(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    file_id = payload.get("file_id", "")
    info = FILES_DB.get(file_id)
    if not info:
        raise HTTPException(status_code=404, detail="Видео не загружено")
    meta = info["meta"]
    if not meta.get("has_audio"):
        raise HTTPException(status_code=400, detail="В этом видео нет аудиодорожки")

    start = max(0.0, float(payload.get("trim_start", 0.0)))
    end = float(payload.get("trim_end", meta["duration"]))
    if end <= start:
        end = float(meta["duration"])

    hw = detect_hardware()
    model_size = str(payload.get("model", hw["recommended_whisper"]))
    wav_path = TEMP_DIR / f"sub_{uuid.uuid4().hex[:8]}.wav"

    try:
        extract_wav(Path(info["path"]), wav_path, start, end)
        chunks = transcribe_clip(
            wav_path,
            model_size=model_size,
            language="ru",
            use_cuda=bool(hw["cuda_available"]),
        )
        return {"chunks": chunks}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    finally:
        wav_path.unlink(missing_ok=True)


@app.post("/api/yt/analyze")
def api_yt_analyze(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    url = str(payload.get("url", "")).strip()
    provider = str(payload.get("provider", "gemini")).strip()
    api_key = str(payload.get("api_key", "")).strip()
    clip_count = max(1, min(3, int(payload.get("clip_count", 2))))
    model_size = str(payload.get("model", "base")).strip()

    if not url:
        raise HTTPException(status_code=400, detail="Укажите ссылку на видео")
    if not api_key:
        raise HTTPException(status_code=400, detail="Введите API-ключ")

    file_id = uuid.uuid4().hex[:12]
    dest = UPLOADS_DIR / f"{file_id}.mp4"
    wav_path = TEMP_DIR / f"yt_{file_id}.wav"

    try:
        _set_yt_status(0, "Подготовка к скачиванию...")
        title = download_video_by_url(url, dest, progress_cb=_set_yt_status)
        _set_yt_status(100, "Анализ видео (ffprobe)...")
        meta = probe_video(dest)
        FILES_DB[file_id] = {
            "file_id": file_id,
            "filename": f"{title}.mp4",
            "path": str(dest),
            "meta": meta,
        }
        if not meta.get("has_audio"):
            raise HTTPException(status_code=400, detail="В скачанном видео нет аудиодорожки")

        hw = detect_hardware()
        _set_yt_status(100, "Извлечение аудиодорожки...")
        extract_wav(dest, wav_path, 0.0, float(meta["duration"]))
        _set_yt_status(100, f"Транскрибация речи (Whisper {model_size})...")
        chunks = transcribe_clip(
            wav_path,
            model_size=model_size,
            language="ru",
            use_cuda=bool(hw["cuda_available"]),
        )
        _set_yt_status(100, "Поиск лучших моментов через ИИ...")
        clips = find_viral_clips_llm(
            chunks=chunks,
            duration=float(meta["duration"]),
            clip_count=clip_count,
            provider=provider,
            api_key=api_key,
        )
        saved_items = _load_yt_clips()
        new_records = []
        for c in clips:
            cid = uuid.uuid4().hex[:10]
            rel_chunks = [
                ch for ch in chunks
                if ch.get("end", 0) >= c["start"] and ch.get("start", 0) <= c["end"]
            ]
            rec = {
                "id": cid,
                "file_id": file_id,
                "filename": f"{title}.mp4",
                "video_path": str(dest),
                "video_url": f"/api/video/{file_id}",
                "meta": meta,
                "start": c["start"],
                "end": c["end"],
                "title": c["title"],
                "reason": c.get("reason", ""),
                "chunks": rel_chunks,
                "created_at": time.time(),
            }
            new_records.append(rec)
        _save_yt_clips(new_records + saved_items)
        return {
            "file_id": file_id,
            "filename": f"{title}.mp4",
            "video_url": f"/api/video/{file_id}",
            "meta": meta,
            "clips": new_records,
            "chunks": chunks,
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    finally:
        wav_path.unlink(missing_ok=True)


YT_CLIPS_FILE = BASE_DIR / "cache" / "yt_clips.json"


def _load_yt_clips() -> list[dict]:
    """Load saved YouTube clips from disk and re-register existing video files."""
    if not YT_CLIPS_FILE.exists():
        return []
    try:
        items = json.loads(YT_CLIPS_FILE.read_text(encoding="utf-8"))
        if not isinstance(items, list):
            return []
        for item in items:
            fid = item.get("file_id")
            vpath = item.get("video_path")
            if fid and vpath and Path(vpath).exists() and fid not in FILES_DB:
                FILES_DB[fid] = {
                    "file_id": fid,
                    "filename": item.get("filename", f"{fid}.mp4"),
                    "path": vpath,
                    "meta": item.get("meta", {}),
                }
        return items
    except Exception:
        return []


def _save_yt_clips(items: list[dict]) -> None:
    """Persist YouTube clips list to disk."""
    YT_CLIPS_FILE.parent.mkdir(parents=True, exist_ok=True)
    YT_CLIPS_FILE.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")


@app.get("/api/yt/clips")
def get_yt_clips():
    """Return all saved YouTube clips."""
    return {"clips": _load_yt_clips()}


@app.patch("/api/yt/clips/{clip_id}")
async def update_yt_clip(clip_id: str, request: Request):
    """Update title or trim bounds of a saved YouTube clip."""
    body = await request.json()
    items = _load_yt_clips()
    updated = None
    for item in items:
        if item.get("id") == clip_id:
            if "title" in body and isinstance(body["title"], str):
                item["title"] = body["title"].strip() or item["title"]
            if "start" in body:
                item["start"] = float(body["start"])
            if "end" in body:
                item["end"] = float(body["end"])
            updated = item
            break
    if not updated:
        raise HTTPException(status_code=404, detail="Клип не найден")
    _save_yt_clips(items)
    return {"clip": updated}


@app.delete("/api/yt/clips/{clip_id}")
def delete_yt_clip(clip_id: str):
    """Delete a saved YouTube clip from the list."""
    items = _load_yt_clips()
    new_items = [item for item in items if item.get("id") != clip_id]
    if len(new_items) == len(items):
        raise HTTPException(status_code=404, detail="Клип не найден")
    _save_yt_clips(new_items)
    return {"ok": True}


YT_STATUS: dict[str, Any] = {"percent": 0, "message": ""}


def _set_yt_status(pct: int, msg: str) -> None:
    YT_STATUS["percent"] = pct
    YT_STATUS["message"] = msg


@app.get("/api/yt/progress")
def get_yt_progress():
    """Return live progress for YouTube download/transcription/AI analysis."""
    return YT_STATUS


@app.get("/api/presets")
def api_get_presets() -> dict[str, Any]:
    return {"presets": list_presets()}


@app.post("/api/presets")
def api_save_preset(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    name = str(payload.get("name", "")).strip()
    settings = payload.get("settings", {})
    if not name:
        raise HTTPException(status_code=400, detail="Укажите имя пресета")
    return {"presets": save_preset(name, settings)}


@app.delete("/api/presets/{name}")
def api_delete_preset(name: str) -> dict[str, Any]:
    return {"presets": delete_preset(name)}


@app.post("/api/config")
def api_update_config(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    cfg = load_config()
    if "output_dir" in payload and str(payload["output_dir"]).strip():
        out_p = Path(str(payload["output_dir"]).strip())
        out_p.mkdir(parents=True, exist_ok=True)
        cfg["output_dir"] = str(out_p)
    if "censor_patterns" in payload and isinstance(payload["censor_patterns"], list):
        cfg["censor_patterns"] = payload["censor_patterns"]
    save_config(cfg)
    return cfg


@app.post("/api/choose-folder")
def api_choose_folder() -> dict[str, Any]:
    try:
        import webview

        if webview.windows:
            folder_mode = getattr(getattr(webview, "FileDialog", None), "FOLDER", None) or webview.FOLDER_DIALOG
            result = webview.windows[0].create_file_dialog(folder_mode)
            if result and len(result) > 0:
                folder = str(result[0])
                cfg = load_config()
                cfg["output_dir"] = folder
                save_config(cfg)
                return {"output_dir": folder}
            return {"output_dir": load_config().get("output_dir", str(OUTPUT_DIR))}
    except Exception:
        pass

    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        folder = filedialog.askdirectory(title="Выберите папку для сохранения клипов")
        root.destroy()
        if folder:
            cfg = load_config()
            cfg["output_dir"] = folder
            save_config(cfg)
            return {"output_dir": folder}
        return {"output_dir": load_config().get("output_dir", str(OUTPUT_DIR))}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Не удалось открыть диалог папки: {exc}")


@app.post("/api/open-output")
def api_open_output(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    import os

    cfg = load_config()
    target = Path(str(payload.get("path") or cfg.get("output_dir") or OUTPUT_DIR))
    if target.is_file():
        target = target.parent
    target.mkdir(parents=True, exist_ok=True)
    os.startfile(str(target))
    return {"opened": str(target)}


@app.post("/api/queue/add")
def api_queue_add(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    items = payload.get("items")
    if not items:
        items = [payload]

    cfg = load_config()
    out_dir = str(payload.get("output_dir") or cfg.get("output_dir") or OUTPUT_DIR)
    created_ids: list[str] = []

    for item in items:
        file_id = item.get("file_id", "")
        info = FILES_DB.get(file_id)
        if not info:
            raise HTTPException(status_code=404, detail=f"Файл {file_id} не найден")

        job_id = uuid.uuid4().hex[:10]
        job = {
            "id": job_id,
            "file_id": file_id,
            "filename": info["filename"],
            "settings": item.get("settings", {}),
            "subtitles": item.get("subtitles"),
            "output_dir": out_dir,
            "status": "queued",
            "stage": "В очереди",
            "progress": 0,
            "out_file": None,
            "out_name": None,
            "error": None,
        }
        with STATE_LOCK:
            QUEUE_DB[job_id] = job
            QUEUE_ORDER.append(job_id)
        JOB_QUEUE.put(job_id)
        created_ids.append(job_id)

    return {"added": created_ids}


@app.get("/api/queue")
def api_queue_list() -> dict[str, Any]:
    with STATE_LOCK:
        jobs = [QUEUE_DB[jid] for jid in QUEUE_ORDER if jid in QUEUE_DB]
    return {"jobs": list(reversed(jobs))}


@app.post("/api/queue/clear")
def api_queue_clear() -> dict[str, Any]:
    with STATE_LOCK:
        keep = [
            jid
            for jid in QUEUE_ORDER
            if QUEUE_DB.get(jid, {}).get("status") in ("queued", "running")
        ]
        for jid in list(QUEUE_DB.keys()):
            if jid not in keep:
                del QUEUE_DB[jid]
        QUEUE_ORDER[:] = keep
    return {"ok": True}


def _pick_free_port(preferred: int = 8765) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", preferred))
            return preferred
        except OSError:
            s.bind(("127.0.0.1", 0))
            return int(s.getsockname()[1])


def _wait_for_port(port: int, timeout: float = 10.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.1)


def _apply_dark_titlebar(window_title: str) -> None:
    """Applies Windows 10/11 dark/black DWM titlebar and custom icon."""
    try:
        import ctypes

        user32 = ctypes.windll.user32
        dwmapi = ctypes.windll.dwmapi

        hwnd = 0
        for _ in range(30):
            hwnd = user32.FindWindowW(None, window_title)
            if hwnd:
                break
            time.sleep(0.1)
        if not hwnd:
            return

        # Immersive dark mode (Windows 10 20H1+ & Windows 11)
        dark = ctypes.c_int(1)
        dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark), ctypes.sizeof(dark))
        dwmapi.DwmSetWindowAttribute(hwnd, 19, ctypes.byref(dark), ctypes.sizeof(dark))

        # Windows 11 explicit black caption (#0c0d10 -> COLORREF 0x00100D0C)
        caption_color = ctypes.c_int(0x00100D0C)
        text_color = ctypes.c_int(0x00F3F4F8)
        border_color = ctypes.c_int(0x0026201B)
        dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(caption_color), ctypes.sizeof(caption_color))
        dwmapi.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(text_color), ctypes.sizeof(text_color))
        dwmapi.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(border_color), ctypes.sizeof(border_color))

        # Apply custom icon to titlebar & taskbar
        if ICON_PATH.exists():
            IMAGE_ICON = 1
            LR_LOADFROMFILE = 0x0010
            WM_SETICON = 0x0080
            hicon_big = user32.LoadImageW(0, str(ICON_PATH), IMAGE_ICON, 32, 32, LR_LOADFROMFILE)
            hicon_small = user32.LoadImageW(0, str(ICON_PATH), IMAGE_ICON, 16, 16, LR_LOADFROMFILE)
            if hicon_big:
                user32.SendMessageW(hwnd, WM_SETICON, 1, hicon_big)
            if hicon_small:
                user32.SendMessageW(hwnd, WM_SETICON, 0, hicon_small)
    except Exception:
        pass


if __name__ == "__main__":
    # In PyInstaller --windowed builds stdout/stderr are None; redirect to log file
    if sys.stdout is None or sys.stderr is None:
        log_file = (BASE_DIR / "valkclipper.log").open("a", encoding="utf-8")
        if sys.stdout is None:
            sys.stdout = log_file
        if sys.stderr is None:
            sys.stderr = log_file

    import webview

    find_ffmpeg_bins()
    port = _pick_free_port(8765)

    uv_cfg = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=port,
        log_config=None,
        log_level="warning",
    )
    server = uvicorn.Server(uv_cfg)
    srv_thread = threading.Thread(target=server.run, daemon=True)
    srv_thread.start()

    _wait_for_port(port)

    win_title = "ValkClipper — Стрим-клиппер 9:16"
    webview.create_window(
        win_title,
        f"http://127.0.0.1:{port}",
        width=1420,
        height=880,
        min_size=(1100, 720),
        background_color="#0c0d10",
    )
    webview.start(_apply_dark_titlebar, (win_title,))
    server.should_exit = True
