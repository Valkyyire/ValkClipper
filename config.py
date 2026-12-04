from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent
    BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", BASE_DIR))
else:
    BASE_DIR = Path(__file__).resolve().parent
    BUNDLE_DIR = BASE_DIR

MODELS_DIR = BUNDLE_DIR / "models"
CACHE_DIR = BASE_DIR / "cache"
WHISPER_CACHE_DIR = CACHE_DIR / "whisper"
HF_CACHE_DIR = CACHE_DIR / "huggingface"
UPLOADS_DIR = CACHE_DIR / "uploads"
TEMP_DIR = BASE_DIR / "temp"
OUTPUT_DIR = BASE_DIR / "output"
STATIC_DIR = BUNDLE_DIR / "static"

CONFIG_PATH = BASE_DIR / "config.json"
PRESETS_PATH = BASE_DIR / "presets.json"
YUNET_MODEL_PATH = MODELS_DIR / "face_detection_yunet_2023mar.onnx"
ICON_PATH = BUNDLE_DIR / "icon.ico"
RUBUP_BANNER_PATH = BUNDLE_DIR / "RubUP-Gifts-original-sound (2).mp4"

# Keep all model caches strictly on drive D: (inside workspace), never on C:
os.environ["HF_HOME"] = str(HF_CACHE_DIR)
os.environ["HUGGINGFACE_HUB_CACHE"] = str(HF_CACHE_DIR / "hub")
os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
os.environ["TORCH_HOME"] = str(CACHE_DIR / "torch")
os.environ["XDG_CACHE_HOME"] = str(CACHE_DIR)

for _d in (
    MODELS_DIR,
    CACHE_DIR,
    WHISPER_CACHE_DIR,
    HF_CACHE_DIR,
    UPLOADS_DIR,
    TEMP_DIR,
    OUTPUT_DIR,
    STATIC_DIR,
):
    _d.mkdir(parents=True, exist_ok=True)


DEFAULT_CENSOR_PATTERNS = [
    r"\b[хx][уy][йяеёию]\w*",
    r"\b[пp][иi][зz][дd]\w*",
    r"\b[бb][лl][яя]\w*",
    r"\b(?:[нn][аa]|[пp][оo]|[зz][аa]|[оo][тt]|[вv]|[сc]|[уy]|[пp][еe][рp][еe]|[дd][оo]|[рp][аa][зz]|[иi][зz])?[еeё][бb]\w*",
    r"\b[сc][уy][кk](?:[аaиуе]|о[йм]|ч[а-я]+)\b",
    r"\b[пp][иi][дd][оoаa]?[рr]\w*",
    r"\b[мm][уy][дd][аa][кkч]\w*",
    r"\b[гg][аaоo][нn][дd][оo][нn]\w*",
    r"\b[шщ][лl][юy][хx]\w*",
    r"\b[жj][оo][пp][ауеы]\w*",
]

DEFAULT_CONFIG: dict[str, Any] = {
    "output_dir": str(OUTPUT_DIR),
    "default_whisper_model": "base",
    "default_language": "ru",
    "censor_patterns": DEFAULT_CENSOR_PATTERNS,
    "peak_pre_seconds": 12.0,
    "peak_post_seconds": 18.0,
    "peak_min_gap_seconds": 20.0,
}


def load_config() -> dict[str, Any]:
    if not CONFIG_PATH.exists():
        save_config(DEFAULT_CONFIG)
        return dict(DEFAULT_CONFIG)
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        merged = {**DEFAULT_CONFIG, **data}
        return merged
    except Exception:
        return dict(DEFAULT_CONFIG)


def save_config(cfg: dict[str, Any]) -> None:
    CONFIG_PATH.write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def find_ffmpeg_bins() -> tuple[str, str]:
    local_ff = BASE_DIR / "ffmpeg.exe"
    local_fp = BASE_DIR / "ffprobe.exe"
    ffmpeg_bin = str(local_ff) if local_ff.exists() else shutil.which("ffmpeg")
    ffprobe_bin = str(local_fp) if local_fp.exists() else shutil.which("ffprobe")
    if not ffmpeg_bin or not ffprobe_bin:
        raise RuntimeError(
            "FFmpeg или ffprobe не найдены в PATH и рядом с ValkClipper.exe."
        )
    return ffmpeg_bin, ffprobe_bin


def run_hidden(
    cmd: list[str],
    *,
    cwd: str | None = None,
    timeout: float | None = None,
) -> subprocess.CompletedProcess[bytes]:
    """Runs subprocess on Windows with completely hidden console window."""
    kwargs: dict[str, Any] = {"capture_output": True}
    if cwd is not None:
        kwargs["cwd"] = cwd
    if timeout is not None:
        kwargs["timeout"] = timeout
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = subprocess.SW_HIDE
        kwargs["startupinfo"] = si
    return subprocess.run(cmd, **kwargs)


def _test_encoder(ffmpeg_bin: str, encoder: str) -> bool:
    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        "nullsrc=s=640x360:d=0.3",
        "-c:v",
        encoder,
        "-f",
        "null",
        "-",
    ]
    try:
        res = run_hidden(cmd, timeout=12)
        return res.returncode == 0
    except Exception:
        return False


_HW_LOCK = threading.Lock()
_HW_CACHE: dict[str, Any] | None = None


def detect_hardware() -> dict[str, Any]:
    global _HW_CACHE
    with _HW_LOCK:
        if _HW_CACHE is not None:
            return _HW_CACHE

        ffmpeg_bin, _ = find_ffmpeg_bins()

        cuda_available = False
        try:
            import ctranslate2

            cuda_available = ctranslate2.get_cuda_device_count() > 0
        except Exception:
            cuda_available = False

        selected_encoder = "libx264"
        available_encoders = ["libx264"]
        candidates = ("h264_nvenc", "h264_qsv", "h264_amf") if cuda_available else ("h264_qsv", "h264_amf")
        for enc in candidates:
            if _test_encoder(ffmpeg_bin, enc):
                available_encoders.append(enc)
                if selected_encoder == "libx264":
                    selected_encoder = enc

        recommended_whisper = "large-v3-turbo" if cuda_available else "base"

        _HW_CACHE = {
            "cuda_available": cuda_available,
            "selected_encoder": selected_encoder,
            "available_encoders": available_encoders,
            "recommended_whisper": recommended_whisper,
            "yunet_ready": YUNET_MODEL_PATH.exists(),
        }
        return _HW_CACHE
