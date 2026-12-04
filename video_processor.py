from __future__ import annotations

import json
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Any, Callable

from config import RUBUP_BANNER_PATH, STATIC_DIR, TEMP_DIR, detect_hardware, find_ffmpeg_bins, run_hidden
from retention_gen import generate_retention_video
from subtitles import (
    detect_speech_intervals,
    generate_ass,
    render_hook_overlay,
)


def _even(val: float | int, minimum: int = 2) -> int:
    iv = int(round(val))
    iv = iv - (iv % 2)
    return max(minimum, iv)


def probe_video(video_path: Path) -> dict[str, Any]:
    _, ffprobe_bin = find_ffmpeg_bins()
    cmd = [
        ffprobe_bin,
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(video_path),
    ]
    res = run_hidden(cmd)
    if res.returncode != 0:
        err = res.stderr.decode("utf-8", errors="replace")
        raise RuntimeError(f"Ошибка ffprobe: {err}")

    info = json.loads(res.stdout.decode("utf-8", errors="replace"))
    streams = info.get("streams", [])
    fmt = info.get("format", {})

    vstream = next((s for s in streams if s.get("codec_type") == "video"), None)
    if not vstream:
        raise RuntimeError("В файле не найдена видеодорожка")

    astream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    width = int(vstream["width"])
    height = int(vstream["height"])
    fps_raw = vstream.get("r_frame_rate", "30/1")
    try:
        num, den = fps_raw.split("/")
        fps = round(float(num) / max(1.0, float(den)), 3)
    except Exception:
        fps = 30.0

    dur_str = vstream.get("duration") or fmt.get("duration") or "0"
    duration = round(float(dur_str), 3)

    return {
        "width": width,
        "height": height,
        "fps": fps,
        "duration": duration,
        "has_audio": astream is not None,
    }


def _box_to_px(
    box: dict[str, Any],
    src_w: int,
    src_h: int,
    zoom_pct: float = 100.0,
) -> tuple[int, int, int, int]:
    nx = max(0.0, min(0.98, float(box.get("x", 0.0))))
    ny = max(0.0, min(0.98, float(box.get("y", 0.0))))
    nw = max(0.04, min(1.0 - nx, float(box.get("w", 0.25))))
    nh = max(0.04, min(1.0 - ny, float(box.get("h", 0.25))))

    # Apply zoom centered inside the selected crop box
    zoom = max(1.0, float(zoom_pct) / 100.0)
    if zoom > 1.01:
        cx = nx + nw / 2.0
        cy = ny + nh / 2.0
        nw = nw / zoom
        nh = nh / zoom
        nx = max(0.0, min(1.0 - nw, cx - nw / 2.0))
        ny = max(0.0, min(1.0 - nh, cy - nh / 2.0))

    w = _even(nw * src_w, 16)
    h = _even(nh * src_h, 16)
    x = _even(nx * src_w, 0)
    y = _even(ny * src_h, 0)

    if x + w > src_w:
        w = _even(src_w - x, 16)
    if y + h > src_h:
        h = _even(src_h - y, 16)
    return x, y, w, h


def _fast_blur_branch(
    in_label: str,
    out_label: str,
    target_w: int,
    target_h: int,
    blur_strength: int,
) -> str:
    """
    Fast blur via 4x downscale -> boxblur -> bilinear upscale.
    Produces smooth bokeh backdrop ~10x faster than full-res gblur on CPU.
    """
    dw = _even(target_w // 4, 32)
    dh = _even(target_h // 4, 32)
    strength = max(0, min(100, int(blur_strength)))
    if strength == 0:
        return (
            f"[{in_label}]scale={target_w}:{target_h}:force_original_aspect_ratio=increase,"
            f"crop={target_w}:{target_h},setsar=1[{out_label}]"
        )
    radius = max(2, int(round((strength / 100.0) * 24)))
    return (
        f"[{in_label}]scale={dw}:{dh}:force_original_aspect_ratio=increase,"
        f"crop={dw}:{dh},boxblur={radius}:2,"
        f"scale={target_w}:{target_h}:flags=bilinear,setsar=1[{out_label}]"
    )


def _encoder_args(encoder: str) -> list[str]:
    if encoder == "h264_nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "23", "-pix_fmt", "yuv420p"]
    if encoder == "h264_qsv":
        return ["-c:v", "h264_qsv", "-preset", "faster", "-global_quality", "23", "-pix_fmt", "yuv420p"]
    if encoder == "h264_amf":
        return ["-c:v", "h264_amf", "-quality", "balanced", "-qp_i", "23", "-qp_p", "23", "-pix_fmt", "yuv420p"]
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p"]


def render_clip(
    video_path: Path,
    out_path: Path,
    meta: dict[str, Any],
    settings: dict[str, Any],
    subtitles_chunks: list[dict[str, Any]] | None = None,
    progress_cb: Callable[[str, int], None] | None = None,
) -> Path:
    """
    Renders final 1080x1920 vertical clip with FFmpeg.
    """
    ffmpeg_bin, _ = find_ffmpeg_bins()
    src_w = int(meta["width"])
    src_h = int(meta["height"])
    total_dur = float(meta["duration"])
    has_audio = bool(meta["has_audio"])

    start = max(0.0, float(settings.get("trim_start", 0.0)))
    end = float(settings.get("trim_end", total_dur))
    if end <= start or end > total_dur:
        end = total_dur
    clip_dur = max(0.5, end - start)

    job_id = uuid.uuid4().hex[:10]
    temp_files: list[Path] = []

    try:
        # 1) Optional silence removal intervals
        speech_intervals: list[tuple[float, float]] | None = None
        effective_dur = clip_dur
        if settings.get("silence_remove") and has_audio:
            if progress_cb:
                progress_cb("Анализ тишины...", 15)
            speech_intervals = detect_speech_intervals(
                video_path,
                start,
                end,
                noise_db=int(settings.get("silence_db", -35)),
                min_silence_dur=float(settings.get("silence_min_dur", 0.7)),
            )
            effective_dur = max(
                0.5, sum(e - s for s, e in speech_intervals)
            )

        # 2) Subtitles ASS file (stored in TEMP_DIR with ASCII name for libass safety)
        ass_filename: str | None = None
        if settings.get("sub_enabled") and subtitles_chunks:
            if progress_cb:
                progress_cb("Подготовка субтитров...", 35)
            ass_filename = f"subs_{job_id}.ass"
            ass_path = TEMP_DIR / ass_filename
            generate_ass(
                chunks=subtitles_chunks,
                ass_path=ass_path,
                font_size=int(settings.get("sub_font_size", 62)),
                y_pct=float(settings.get("sub_y_pct", 31)),
                highlight_hex=str(settings.get("sub_highlight_color", "#FFE600")),
                censor=bool(settings.get("sub_censor", True)),
                speech_intervals=speech_intervals,
                font_key=str(settings.get("sub_font", "montserrat")),
            )
            temp_files.append(ass_path)

        # 3) Optional top hook title PNG overlay
        hook_png: Path | None = None
        hook_text = (settings.get("hook_text") or "").strip()
        if settings.get("hook_enabled") and hook_text:
            hook_png = TEMP_DIR / f"hook_{job_id}.png"
            render_hook_overlay(
                text=hook_text,
                out_png=hook_png,
                style=str(settings.get("hook_style", "white_box")),
                font_size=int(settings.get("hook_font_size", 44)),
                font_key=str(settings.get("sub_font", "montserrat")),
            )
            temp_files.append(hook_png)

        frame_mode = str(settings.get("frame_mode", "webcam_top"))

        # 3b) Optional Retention Ball animation bottom video
        ret_mp4: Path | None = None
        ret_top_h = 0
        ret_bot_h = 0
        if frame_mode == "retention_ball":
            ret_ratio = max(20, min(65, int(settings.get("ret_top_ratio", 35))))
            ret_top_h = _even(1920 * (ret_ratio / 100.0), 120)
            ret_bot_h = 1920 - ret_top_h
            if progress_cb:
                progress_cb("Генерация анимации шарика...", 42)
            ret_mp4 = TEMP_DIR / f"ret_{job_id}.mp4"
            generate_retention_video(
                out_mp4=ret_mp4,
                width=1080,
                height=ret_bot_h,
                duration=effective_dur,
                cfg=settings,
                fps=30,
            )
            temp_files.append(ret_mp4)

        if progress_cb:
            progress_cb("Сборка видео в FFmpeg...", 55)

        extra_inputs: list[str] = []
        next_in_idx = 1
        ret_in_idx: int | None = None
        if ret_mp4 is not None:
            extra_inputs.extend(["-i", str(ret_mp4)])
            ret_in_idx = next_in_idx
            next_in_idx += 1
        hook_in_idx: int | None = None
        if hook_png is not None:
            extra_inputs.extend(["-i", str(hook_png)])
            hook_in_idx = next_in_idx
            next_in_idx += 1

        # 4) Build FFmpeg filter_complex graph
        fc: list[str] = []

        # Base timeline (silence trim or normal single clip)
        if speech_intervals and len(speech_intervals) > 1:
            v_parts = []
            a_parts = []
            for idx, (seg_s, seg_e) in enumerate(speech_intervals):
                fc.append(
                    f"[0:v]trim=start={seg_s:.3f}:end={seg_e:.3f},setpts=PTS-STARTPTS[vs{idx}]"
                )
                fc.append(
                    f"[0:a]atrim=start={seg_s:.3f}:end={seg_e:.3f},asetpts=PTS-STARTPTS[as{idx}]"
                )
                v_parts.append(f"[vs{idx}]")
                a_parts.append(f"[as{idx}]")
            fc.append(
                f"{''.join(v_parts)}concat=n={len(speech_intervals)}:v=1:a=0[vbase]"
            )
            fc.append(
                f"{''.join(a_parts)}concat=n={len(speech_intervals)}:v=0:a=1[abase]"
            )
            v_cur = "vbase"
            a_cur = "abase"
        elif speech_intervals and len(speech_intervals) == 1:
            seg_s, seg_e = speech_intervals[0]
            fc.append(
                f"[0:v]trim=start={seg_s:.3f}:end={seg_e:.3f},setpts=PTS-STARTPTS[vbase]"
            )
            v_cur = "vbase"
            if has_audio:
                fc.append(
                    f"[0:a]atrim=start={seg_s:.3f}:end={seg_e:.3f},asetpts=PTS-STARTPTS[abase]"
                )
                a_cur = "abase"
            else:
                a_cur = None
        else:
            fc.append("[0:v]setpts=PTS-STARTPTS[vbase]")
            v_cur = "vbase"
            a_cur = "0:a" if has_audio else None

        blur_enabled = bool(settings.get("blur_enabled", True))
        blur_strength = int(settings.get("blur_strength", 55))
        no_blur_fit = str(settings.get("no_blur_fit", "crop"))
        game_zoom = float(settings.get("game_zoom", 100))

        gx, gy, gw, gh = _box_to_px(
            settings.get("game_box", {"x": 0.16, "y": 0.0, "w": 0.68, "h": 1.0}),
            src_w,
            src_h,
            zoom_pct=game_zoom,
        )

        if frame_mode == "retention_ball" and ret_in_idx is not None:
            ret_top_source = str(settings.get("ret_top_source", "crop"))
            if ret_top_source == "crop":
                cx, cy, cw, ch = _box_to_px(
                    settings.get("cam_box", {"x": 0.02, "y": 0.04, "w": 0.25, "h": 0.30}),
                    src_w,
                    src_h,
                    zoom_pct=100.0,
                )
                fc.append(
                    f"[{v_cur}]crop={cw}:{ch}:{cx}:{cy},"
                    f"scale=1080:{ret_top_h}:force_original_aspect_ratio=increase,"
                    f"crop=1080:{ret_top_h},setsar=1[top_zone]"
                )
            else:
                fx_x, fx_y, fx_w, fx_h = _box_to_px(
                    {"x": 0.0, "y": 0.0, "w": 1.0, "h": 1.0},
                    src_w,
                    src_h,
                    zoom_pct=game_zoom,
                )
                fc.append(f"[{v_cur}]crop={fx_w}:{fx_h}:{fx_x}:{fx_y}[rt_full]")
                if blur_enabled:
                    fc.append("[rt_full]split=2[rt_bg_in][rt_fg_in]")
                    fc.append(_fast_blur_branch("rt_bg_in", "rt_bg", 1080, ret_top_h, blur_strength))
                    fc.append(
                        f"[rt_fg_in]scale=1080:{ret_top_h}:force_original_aspect_ratio=decrease,setsar=1[rt_fg]"
                    )
                    fc.append("[rt_bg][rt_fg]overlay=(W-w)/2:(H-h)/2[top_zone]")
                else:
                    fc.append(
                        f"[rt_full]scale=1080:{ret_top_h}:force_original_aspect_ratio=decrease,"
                        f"pad=1080:{ret_top_h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1[top_zone]"
                    )

            fc.append(f"[{ret_in_idx}:v]scale=1080:{ret_bot_h},setsar=1[bot_zone]")
            fc.append("[top_zone][bot_zone]vstack=inputs=2[comp]")
            v_cur = "comp"
            if settings.get("seam_divider"):
                fc.append(
                    f"[{v_cur}]drawbox=x=0:y={ret_top_h - 2}:w=1080:h=3:color=white@0.85:t=fill[comp_div]"
                )
                v_cur = "comp_div"

        elif frame_mode == "webcam_top":
            ratio = max(20, min(45, int(settings.get("webcam_ratio", 30))))
            top_h = _even(1920 * (ratio / 100.0), 120)
            bot_h = 1920 - top_h

            cx, cy, cw, ch = _box_to_px(
                settings.get("cam_box", {"x": 0.02, "y": 0.04, "w": 0.25, "h": 0.30}),
                src_w,
                src_h,
                zoom_pct=100.0,
            )

            fc.append(f"[{v_cur}]split=2[vcam_in][vgame_in]")
            fc.append(
                f"[vcam_in]crop={cw}:{ch}:{cx}:{cy},"
                f"scale=1080:{top_h}:force_original_aspect_ratio=increase,"
                f"crop=1080:{top_h},setsar=1[top_zone]"
            )
            fc.append(f"[vgame_in]crop={gw}:{gh}:{gx}:{gy}[g_cropped]")

            if blur_enabled:
                fc.append("[g_cropped]split=2[g_bg_in][g_fg_in]")
                fc.append(_fast_blur_branch("g_bg_in", "g_bg", 1080, bot_h, blur_strength))
                fc.append(
                    f"[g_fg_in]scale=1080:{bot_h}:force_original_aspect_ratio=decrease,setsar=1[g_fg]"
                )
                fc.append("[g_bg][g_fg]overlay=(W-w)/2:(H-h)/2[bot_zone]")
            else:
                if no_blur_fit == "crop":
                    fc.append(
                        f"[g_cropped]scale=1080:{bot_h}:force_original_aspect_ratio=increase,"
                        f"crop=1080:{bot_h},setsar=1[bot_zone]"
                    )
                else:
                    fc.append(
                        f"[g_cropped]scale=1080:{bot_h}:force_original_aspect_ratio=decrease,"
                        f"pad=1080:{bot_h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1[bot_zone]"
                    )

            fc.append("[top_zone][bot_zone]vstack=inputs=2[comp]")
            v_cur = "comp"
            if settings.get("seam_divider"):
                fc.append(
                    f"[{v_cur}]drawbox=x=0:y={top_h - 2}:w=1080:h=3:color=white@0.85:t=fill[comp_div]"
                )
                v_cur = "comp_div"

        elif frame_mode == "no_webcam":
            fc.append(f"[{v_cur}]crop={gw}:{gh}:{gx}:{gy}[g_cropped]")
            if blur_enabled:
                fc.append("[g_cropped]split=2[g_bg_in][g_fg_in]")
                fc.append(_fast_blur_branch("g_bg_in", "g_bg", 1080, 1920, blur_strength))
                fc.append(
                    "[g_fg_in]scale=1080:1920:force_original_aspect_ratio=decrease,setsar=1[g_fg]"
                )
                fc.append("[g_bg][g_fg]overlay=(W-w)/2:(H-h)/2[comp]")
            else:
                if no_blur_fit == "crop":
                    fc.append(
                        "[g_cropped]scale=1080:1920:force_original_aspect_ratio=increase,"
                        "crop=1080:1920,setsar=1[comp]"
                    )
                else:
                    fc.append(
                        "[g_cropped]scale=1080:1920:force_original_aspect_ratio=decrease,"
                        "pad=1080:1920:(ow-iw)/2:(oh-ih)/2:black,setsar=1[comp]"
                    )
            v_cur = "comp"

        else:
            # full_frame: whole 16:9 centered on 1080x1920 with blurred or black bars
            fx_x, fx_y, fx_w, fx_h = _box_to_px(
                {"x": 0.0, "y": 0.0, "w": 1.0, "h": 1.0},
                src_w,
                src_h,
                zoom_pct=game_zoom,
            )
            fc.append(f"[{v_cur}]crop={fx_w}:{fx_h}:{fx_x}:{fx_y}[f_cropped]")
            if blur_enabled:
                fc.append("[f_cropped]split=2[f_bg_in][f_fg_in]")
                fc.append(_fast_blur_branch("f_bg_in", "f_bg", 1080, 1920, blur_strength))
                fc.append(
                    "[f_fg_in]scale=1080:1920:force_original_aspect_ratio=decrease,setsar=1[f_fg]"
                )
                fc.append("[f_bg][f_fg]overlay=(W-w)/2:(H-h)/2[comp]")
            else:
                fc.append(
                    "[f_cropped]scale=1080:1920:force_original_aspect_ratio=decrease,"
                    "pad=1080:1920:(ow-iw)/2:(oh-ih)/2:black,setsar=1[comp]"
                )
            v_cur = "comp"

        # 5) Retention & Uniqueness FX
        if settings.get("fx_zoom"):
            fc.append(
                f"[{v_cur}]scale=w='trunc(iw*(1+0.045*min(1,t/{effective_dur:.3f}))/2)*2':"
                f"h=-2:eval=frame,crop=1080:1920:(iw-1080)/2:(ih-1920)/2[v_fxz]"
            )
            v_cur = "v_fxz"
        if settings.get("fx_sharpen"):
            fc.append(f"[{v_cur}]unsharp=5:5:0.75:5:5:0.0[v_fxs]")
            v_cur = "v_fxs"
        if settings.get("fx_vignette"):
            fc.append(f"[{v_cur}]vignette=PI/5[v_fxv]")
            v_cur = "v_fxv"
        if settings.get("fx_grain"):
            fc.append(f"[{v_cur}]noise=alls=7:allf=t+u[v_fxg]")
            v_cur = "v_fxg"

        # 6) Progress bar at bottom
        if settings.get("fx_progress"):
            fc.append(f"color=c=#FF4D5A:s=1080x6:d={effective_dur:.3f}[pbar]")
            fc.append(
                f"[{v_cur}][pbar]overlay=x='-1080*(1-min(1,t/{effective_dur:.3f}))':y=1914:shortest=1[v_pbar]"
            )
            v_cur = "v_pbar"

        # 7) Top hook PNG overlay
        if hook_in_idx is not None:
            hook_y = int(
                max(24, min(1700, round((float(settings.get("hook_y_pct", 12)) / 100.0) * 1920)))
            )
            fc.append(
                f"[{v_cur}][{hook_in_idx}:v]overlay=(W-w)/2:{hook_y}[v_hook]"
            )
            v_cur = "v_hook"

        # 8) Subtitles ASS (bare filename + relative fontsdir inside cwd=TEMP_DIR avoids Windows colon/Cyrillic bugs)
        if ass_filename is not None:
            fonts_dir = TEMP_DIR / "fonts"
            fonts_dir.mkdir(parents=True, exist_ok=True)
            src_fonts_dir = STATIC_DIR / "fonts"
            if src_fonts_dir.exists():
                for tf in src_fonts_dir.glob("*.ttf"):
                    dst = fonts_dir / tf.name
                    if not dst.exists():
                        shutil.copy2(tf, dst)
            fc.append(f"[{v_cur}]ass={ass_filename}:fontsdir=fonts[v_sub]")
            v_cur = "v_sub"

        fc.append(f"[{v_cur}]format=yuv420p[vout]")

        hw = detect_hardware()
        chosen_enc = str(settings.get("encoder") or hw["selected_encoder"])
        if chosen_enc not in hw["available_encoders"]:
            chosen_enc = hw["selected_encoder"]

        out_path.parent.mkdir(parents=True, exist_ok=True)
        filter_script = ";".join(fc)

        rubup_enabled = bool(settings.get("rubup_enabled", False)) and RUBUP_BANNER_PATH.exists()
        render_target = (TEMP_DIR / f"pre_rubup_{job_id}.mp4") if rubup_enabled else out_path
        if rubup_enabled:
            temp_files.append(render_target)

        def _run_ffmpeg(enc: str, target_file: Path) -> subprocess.CompletedProcess[bytes]:
            cmd = [
                ffmpeg_bin,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-ss",
                f"{start:.3f}",
                "-t",
                f"{clip_dur:.3f}",
                "-i",
                str(video_path),
                *extra_inputs,
                "-filter_complex",
                filter_script,
                "-map",
                "[vout]",
            ]
            if a_cur is not None:
                map_a = f"[{a_cur}]" if "[" not in a_cur and ":" not in a_cur else a_cur
                cmd.extend(["-map", map_a, "-c:a", "aac", "-ar", "44100", "-ac", "2", "-b:a", "192k"])
            else:
                cmd.append("-an")

            cmd.extend(_encoder_args(enc))
            cmd.extend(["-movflags", "+faststart", str(target_file)])
            return run_hidden(cmd, cwd=str(TEMP_DIR))

        res = _run_ffmpeg(chosen_enc, render_target)
        if res.returncode != 0 and chosen_enc != "libx264":
            # Automatic fallback to reliable CPU libx264 if hardware encoder hits driver issue
            res = _run_ffmpeg("libx264", render_target)

        if res.returncode != 0:
            err = res.stderr.decode("utf-8", errors="replace")
            raise RuntimeError(f"Ошибка FFmpeg при рендере:\n{err}")

        if rubup_enabled:
            if progress_cb:
                progress_cb("Вставка баннера RubUP...", 85)
            _insert_rubup_banner(
                ffmpeg_bin=ffmpeg_bin,
                main_mp4=render_target,
                banner_mp4=RUBUP_BANNER_PATH,
                out_mp4=out_path,
                insert_at=float(settings.get("rubup_time", 2.0)),
                encoder=chosen_enc,
            )

        if progress_cb:
            progress_cb("Готово!", 100)

        return out_path
    finally:
        for tf in temp_files:
            try:
                if tf.exists():
                    tf.unlink()
            except Exception:
                pass


def _insert_rubup_banner(
    ffmpeg_bin: str,
    main_mp4: Path,
    banner_mp4: Path,
    out_mp4: Path,
    insert_at: float,
    encoder: str,
) -> None:
    """
    Freezes `main_mp4` at `insert_at`, overlays `banner_mp4` centered on top
    with its own audio, and then resumes `main_mp4` from `insert_at`.
    """
    m_meta = probe_video(main_mp4)
    b_meta = probe_video(banner_mp4)
    m_dur = max(0.5, float(m_meta["duration"]))
    b_dur = max(0.5, float(b_meta["duration"]))
    m_has_a = bool(m_meta["has_audio"])
    b_has_a = bool(b_meta["has_audio"])

    t_split = max(0.1, min(m_dur - 0.1, float(insert_at)))

    # Build freeze frame + banner overlay middle segment, then concat [part1][mid][part2]
    fc: list[str] = [
        f"[0:v]trim=start=0:end={t_split:.3f},setpts=PTS-STARTPTS[v1]",
        f"[0:v]trim=start={t_split:.3f},setpts=PTS-STARTPTS[v2]",
        f"[0:v]trim=start={t_split:.3f}:duration=0.08,setpts=PTS-STARTPTS,"
        f"tpad=stop_mode=clone:stop_duration={b_dur:.3f},trim=duration={b_dur:.3f},setpts=PTS-STARTPTS[vfreeze]",
        "[1:v]scale=980:-2:force_original_aspect_ratio=decrease,setsar=1[vban]",
        "[vfreeze][vban]overlay=(W-w)/2:(H-h)/2:shortest=1[vmid]",
    ]

    if m_has_a or b_has_a:
        if m_has_a:
            fc.append(f"[0:a]atrim=start=0:end={t_split:.3f},asetpts=PTS-STARTPTS,aformat=sample_rates=44100:channel_layouts=stereo[a1]")
            fc.append(f"[0:a]atrim=start={t_split:.3f},asetpts=PTS-STARTPTS,aformat=sample_rates=44100:channel_layouts=stereo[a2]")
        else:
            fc.append(f"anullsrc=r=44100:cl=stereo:d={t_split:.3f}[a1]")
            fc.append(f"anullsrc=r=44100:cl=stereo:d={max(0.1, m_dur - t_split):.3f}[a2]")

        if b_has_a:
            fc.append(f"[1:a]atrim=start=0:end={b_dur:.3f},asetpts=PTS-STARTPTS,aformat=sample_rates=44100:channel_layouts=stereo[amid]")
        else:
            fc.append(f"anullsrc=r=44100:cl=stereo:d={b_dur:.3f}[amid]")

        fc.append("[v1][a1][vmid][amid][v2][a2]concat=n=3:v=1:a=1[vout][aout]")
        map_args = ["-map", "[vout]", "-map", "[aout]", "-c:a", "aac", "-b:a", "192k"]
    else:
        fc.append("[v1][vmid][v2]concat=n=3:v=1:a=0[vout]")
        map_args = ["-map", "[vout]", "-an"]

    filter_script = ";".join(fc)

    def _run(enc: str) -> subprocess.CompletedProcess[bytes]:
        cmd = [
            ffmpeg_bin,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(main_mp4),
            "-i",
            str(banner_mp4),
            "-filter_complex",
            filter_script,
            *map_args,
            *_encoder_args(enc),
            "-movflags",
            "+faststart",
            str(out_mp4),
        ]
        return run_hidden(cmd, cwd=str(TEMP_DIR))

    res = _run(encoder)
    if res.returncode != 0 and encoder != "libx264":
        res = _run("libx264")
    if res.returncode != 0:
        err = res.stderr.decode("utf-8", errors="replace")
        raise RuntimeError(f"Ошибка вставки баннера RubUP:\n{err}")
