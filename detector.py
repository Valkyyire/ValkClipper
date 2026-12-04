from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from config import YUNET_MODEL_PATH, find_ffmpeg_bins, run_hidden


def extract_frame_bgr(video_path: Path, timestamp: float = 2.0) -> np.ndarray:
    """Extracts a single BGR frame via FFmpeg stdout pipe (safe for Cyrillic paths)."""
    ffmpeg_bin, _ = find_ffmpeg_bins()
    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "error",
        "-ss",
        f"{max(0.0, float(timestamp)):.3f}",
        "-i",
        str(video_path),
        "-frames:v",
        "1",
        "-f",
        "image2pipe",
        "-vcodec",
        "png",
        "pipe:1",
    ]
    res = run_hidden(cmd)
    if res.returncode != 0 or not res.stdout:
        # Retry at t=0 if timestamp was beyond duration
        cmd[6] = "0.000"
        res = run_hidden(cmd)
        if res.returncode != 0 or not res.stdout:
            stderr = res.stderr.decode("utf-8", errors="replace")
            raise RuntimeError(f"Не удалось извлечь кадр: {stderr}")
    arr = np.frombuffer(res.stdout, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise RuntimeError("Не удалось декодировать кадр из видео")
    return img


def _create_yunet(width: int, height: int):
    if not YUNET_MODEL_PATH.exists():
        raise RuntimeError(
            f"Модель YuNet не найдена: {YUNET_MODEL_PATH}"
        )
    model_bytes = YUNET_MODEL_PATH.read_bytes()
    # Passing raw buffer avoids OpenCV C++ fopen failure on Cyrillic Windows paths
    try:
        return cv2.FaceDetectorYN.create(
            "onnx",
            model_bytes,
            b"",
            (width, height),
            0.55,
            0.3,
            5000,
        )
    except Exception:
        return cv2.FaceDetectorYN.create(
            str(YUNET_MODEL_PATH),
            "",
            (width, height),
            0.55,
            0.3,
            5000,
        )


def detect_webcam_box(video_path: Path, timestamp: float = 2.0) -> dict[str, Any]:
    """
    Detects streamer face using YuNet ONNX and returns a normalized webcam bounding box.
    Slightly prioritizes faces positioned near screen edges/corners (typical streamer cam).
    """
    img = extract_frame_bgr(video_path, timestamp)
    h, w = img.shape[:2]

    detector = _create_yunet(w, h)
    detector.setInputSize((w, h))
    _, faces = detector.detect(img)

    if faces is None or len(faces) == 0:
        return {"found": False, "box": None, "message": "Лицо в кадре не найдено"}

    best_score = -1.0
    best_face = None
    for f in faces:
        fx, fy, fw, fh = float(f[0]), float(f[1]), float(f[2]), float(f[3])
        conf = float(f[-1])
        cx = (fx + fw / 2.0) / w
        cy = (fy + fh / 2.0) / h
        # Streamer webcams usually sit near left/right/top edges rather than dead-center
        edge_bonus = 0.12 if (cx < 0.35 or cx > 0.65 or cy < 0.35) else 0.0
        size_ratio = (fw * fh) / (w * h)
        # Filter out tiny background faces
        if size_ratio < 0.0015:
            continue
        score = conf + edge_bonus
        if score > best_score:
            best_score = score
            best_face = (fx, fy, fw, fh, conf)

    if best_face is None:
        fx, fy, fw, fh = float(faces[0][0]), float(faces[0][1]), float(faces[0][2]), float(faces[0][3])
        conf = float(faces[0][-1])
    else:
        fx, fy, fw, fh, conf = best_face

    # Expand face rectangle into a natural 16:9-ish webcam frame
    cam_w = max(fw * 3.0, w * 0.16)
    cam_h = max(fh * 2.3, cam_w * 0.68)
    cx = fx + fw * 0.5
    cy = fy + fh * 0.56

    x0 = max(0.0, (cx - cam_w * 0.5) / w)
    y0 = max(0.0, (cy - cam_h * 0.5) / h)
    nw = min(1.0 - x0, cam_w / w)
    nh = min(1.0 - y0, cam_h / h)

    # Shift inside bounds if clipped on right/bottom
    if x0 + nw > 1.0:
        x0 = max(0.0, 1.0 - nw)
    if y0 + nh > 1.0:
        y0 = max(0.0, 1.0 - nh)

    return {
        "found": True,
        "confidence": round(conf, 3),
        "box": {
            "x": round(x0, 4),
            "y": round(y0, 4),
            "w": round(nw, 4),
            "h": round(nh, 4),
        },
        "message": f"Вебка найдена (уверенность {int(conf * 100)}%)",
    }


def find_audio_peaks(
    video_path: Path,
    duration: float,
    has_audio: bool,
    top_n: int = 8,
    pre_seconds: float = 12.0,
    post_seconds: float = 18.0,
    min_gap_seconds: float = 20.0,
) -> list[dict[str, Any]]:
    """
    Scans audio track loudness in 0.5s buckets via FFmpeg pipe and returns top loud moments.
    """
    if not has_audio or duration <= 1.0:
        return []

    ffmpeg_bin, _ = find_ffmpeg_bins()
    sr = 8000
    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(video_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(sr),
        "-f",
        "s16le",
        "pipe:1",
    ]
    res = run_hidden(cmd)
    if res.returncode != 0 or not res.stdout:
        return []

    samples = np.frombuffer(res.stdout, dtype=np.int16).astype(np.float32)
    if samples.size < sr:
        return []

    win = sr // 2  # 0.5s window
    usable = (samples.size // win) * win
    if usable == 0:
        return []

    buckets = samples[:usable].reshape(-1, win)
    rms = np.sqrt(np.mean(buckets * buckets, axis=1))
    if rms.size == 0 or float(np.max(rms)) <= 1.0:
        return []

    # Local contrast + absolute loudness favors sudden screams/laughs over constant music
    median_rms = float(np.median(rms)) + 1.0
    norm = rms / (float(np.max(rms)) + 1e-6)
    spike = np.maximum(0.0, (rms - median_rms) / (float(np.max(rms)) + 1e-6))
    scores = 0.55 * norm + 0.45 * spike

    ranked_indices = np.argsort(scores)[::-1]
    selected: list[dict[str, Any]] = []
    chosen_peaks: list[float] = []

    for idx in ranked_indices:
        peak_t = float(idx) * 0.5 + 0.25
        if any(abs(peak_t - prev) < min_gap_seconds for prev in chosen_peaks):
            continue
        chosen_peaks.append(peak_t)
        start = max(0.0, round(peak_t - pre_seconds, 1))
        end = min(round(duration, 1), round(peak_t + post_seconds, 1))
        if end - start < 5.0:
            end = min(round(duration, 1), start + 10.0)
        selected.append(
            {
                "peak_time": round(peak_t, 1),
                "start": start,
                "end": end,
                "score": round(float(scores[idx]) * 100),
            }
        )
        if len(selected) >= top_n:
            break

    selected.sort(key=lambda x: x["peak_time"])
    return selected


def build_timeline_assets(
    video_path: Path,
    duration: float,
    has_audio: bool,
    num_thumbs: int = 14,
    num_bars: int = 96,
) -> dict[str, Any]:
    """
    Extracts lightweight filmstrip JPEG thumbnails and audio waveform bars
    for the After Effects-style multi-track timeline.
    """
    ffmpeg_bin, _ = find_ffmpeg_bins()
    dur = max(0.5, float(duration))
    fps_expr = f"{num_thumbs / dur:.6f}"

    thumbs: list[str] = []
    cmd_v = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(video_path),
        "-vf",
        f"fps={fps_expr},scale=112:64:force_original_aspect_ratio=increase,crop=112:64",
        "-frames:v",
        str(num_thumbs),
        "-q:v",
        "7",
        "-f",
        "image2pipe",
        "-vcodec",
        "mjpeg",
        "pipe:1",
    ]
    res_v = run_hidden(cmd_v)
    if res_v.returncode == 0 and res_v.stdout:
        raw = res_v.stdout
        pos = 0
        while len(thumbs) < num_thumbs:
            s_idx = raw.find(b"\xff\xd8", pos)
            if s_idx == -1:
                break
            e_idx = raw.find(b"\xff\xd9", s_idx + 2)
            if e_idx == -1:
                break
            jpg = raw[s_idx : e_idx + 2]
            thumbs.append("data:image/jpeg;base64," + base64.b64encode(jpg).decode("ascii"))
            pos = e_idx + 2

    waveform: list[float] = []
    if has_audio:
        cmd_a = [
            ffmpeg_bin,
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(video_path),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "4000",
            "-f",
            "s16le",
            "pipe:1",
        ]
        res_a = run_hidden(cmd_a)
        if res_a.returncode == 0 and res_a.stdout:
            samples = np.frombuffer(res_a.stdout, dtype=np.int16).astype(np.float32)
            if samples.size >= num_bars:
                chunks = np.array_split(np.abs(samples), num_bars)
                peaks = np.array([float(np.mean(c)) for c in chunks], dtype=np.float32)
                mx = float(np.max(peaks)) or 1.0
                waveform = [round(min(1.0, float(v / mx)), 3) for v in peaks]

    return {"thumbs": thumbs, "waveform": waveform}
