from __future__ import annotations

import colorsys
import math
import os
import random
import subprocess
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from config import find_ffmpeg_bins


def _hex_to_bgr(hex_color: str) -> tuple[int, int, int]:
    h = (hex_color or "#FF3B1F").strip().lstrip("#")
    if len(h) != 6:
        return (31, 59, 255)
    r = int(h[0:2], 16)
    g = int(h[2:4], 16)
    b = int(h[4:6], 16)
    return (b, g, r)


def _hsv_bgr(h_deg: float, s: float = 0.92, v: float = 1.0) -> tuple[int, int, int]:
    r, g, b = colorsys.hsv_to_rgb((h_deg % 360.0) / 360.0, s, v)
    return (int(b * 255), int(g * 255), int(r * 255))


def _angle_diff(a: float, b: float) -> float:
    d = (a - b + math.pi) % (2.0 * math.pi) - math.pi
    return abs(d)


def _polygon_segments_perimeter(
    cx: float,
    cy: float,
    radius: float,
    sides: int,
    shape_rot: float,
    gap_u: float,
    gap_frac_total: float,
) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    """
    Generates aligned polygon edge segments around (cx, cy) with a smooth
    perimeter gap centered at normalized position `gap_u` in [0, 1).
    Because all concentric layers share `shape_rot`, polygons NEVER intersect.
    """
    # Center base orientation nicely (square flat, triangle pointing up)
    base_offset = -math.pi / 2.0 if sides == 3 else (-math.pi / 4.0 if sides == 4 else 0.0)
    verts = []
    for k in range(sides):
        ang = shape_rot + base_offset + (2.0 * math.pi * k) / sides
        verts.append((cx + radius * math.cos(ang), cy + radius * math.sin(ang)))

    g_center = gap_u % 1.0
    g_half = max(0.02, min(0.35, gap_frac_total * 0.5))

    # Build cut intervals in [0, 1)
    g0 = g_center - g_half
    g1 = g_center + g_half
    cuts: list[tuple[float, float]] = []
    if g0 < 0.0:
        cuts.append((0.0, g1))
        cuts.append((1.0 + g0, 1.0))
    elif g1 > 1.0:
        cuts.append((0.0, g1 - 1.0))
        cuts.append((g0, 1.0))
    else:
        cuts.append((g0, g1))

    segs: list[tuple[tuple[float, float], tuple[float, float]]] = []
    edge_u_span = 1.0 / sides

    for k in range(sides):
        p1 = verts[k]
        p2 = verts[(k + 1) % sides]
        eu0 = k * edge_u_span
        eu1 = (k + 1) * edge_u_span

        # Subtract cuts from [eu0, eu1]
        pieces = [(eu0, eu1)]
        for c0, c1 in cuts:
            next_pieces: list[tuple[float, float]] = []
            for a, b in pieces:
                if c1 <= a or c0 >= b:
                    next_pieces.append((a, b))
                else:
                    if c0 > a:
                        next_pieces.append((a, c0))
                    if c1 < b:
                        next_pieces.append((c1, b))
            pieces = next_pieces

        for a, b in pieces:
            if b - a < 1e-4:
                continue
            t0 = (a - eu0) / edge_u_span
            t1 = (b - eu0) / edge_u_span
            q1 = (p1[0] + (p2[0] - p1[0]) * t0, p1[1] + (p2[1] - p1[1]) * t0)
            q2 = (p1[0] + (p2[0] - p1[0]) * t1, p1[1] + (p2[1] - p1[1]) * t1)
            segs.append((q1, q2))

    return segs


def generate_retention_video(
    out_mp4: Path,
    width: int,
    height: int,
    duration: float,
    cfg: dict[str, Any],
    fps: int = 30,
) -> Path:
    """
    Renders satisfying concentric-layers + bouncing-ball animation directly
    into an MP4 file via OpenCV + FFmpeg rawvideo pipe.
    """
    ffmpeg_bin, _ = find_ffmpeg_bins()

    shape = str(cfg.get("ret_shape", "circle"))  # circle | square | hexagon | triangle
    num_layers = max(3, min(24, int(cfg.get("ret_layers", 12))))
    line_w = max(2, min(20, int(cfg.get("ret_line_width", 6))))
    rot_speed = float(cfg.get("ret_rot_speed", 1.4))
    alt_dir = bool(cfg.get("ret_alt_dir", False))
    reverse_on_break = bool(cfg.get("ret_reverse_on_break", False))
    gap_deg = max(18.0, min(120.0, float(cfg.get("ret_gap_deg", 52.0))))
    ball_speed = max(0.3, min(3.5, float(cfg.get("ret_ball_speed", 1.3))))
    gravity_val = max(0.1, min(2.5, float(cfg.get("ret_gravity", 0.85))))
    ball_r = max(6, min(36, int(cfg.get("ret_ball_size", 16))))
    trail_on = bool(cfg.get("ret_trail", True))
    glow_on = bool(cfg.get("ret_glow", True))
    rainbow = bool(cfg.get("ret_rainbow", False))
    layer_bgr = _hex_to_bgr(str(cfg.get("ret_layer_color", "#FF3B1F")))
    ball_bgr = _hex_to_bgr(str(cfg.get("ret_ball_color", "#FFFFFF")))

    cx = width * 0.5
    cy = height * 0.5
    max_r = min(width, height) * 0.44
    sides_map = {"square": 4, "hexagon": 6, "triangle": 3}

    # For polygons, ensure inner radius respects inradius so ball fits comfortably inside layer 0
    if shape == "circle":
        min_r = max(ball_r * 2.8, max_r * 0.18)
    else:
        sides = sides_map.get(shape, 4)
        inradius_ratio = math.cos(math.pi / sides)
        min_r = max((ball_r * 2.8) / max(0.45, inradius_ratio), max_r * 0.24)
        min_r = min(min_r, max_r * 0.65)

    rng = random.SystemRandom()

    def _spawn_ball_and_layers() -> tuple[list[dict[str, Any]], float, float, float, float]:
        # Keep the iconic smooth spiral gap alignment across all layers (like the photo)
        base_ang = -math.pi * 0.25
        base_u = 0.15

        # Randomize ONLY the ball spawn & launch direction (aimed away from layer 0 gap)
        launch_ang = base_ang + math.pi + rng.uniform(-1.2, 1.2)
        base_spd = rng.uniform(220.0, 310.0) * ball_speed
        s_vx = math.cos(launch_ang) * base_spd
        s_vy = math.sin(launch_ang) * base_spd
        s_bx = cx + rng.uniform(-min_r * 0.22, min_r * 0.22)
        s_by = cy + rng.uniform(-min_r * 0.22, min_r * 0.22)

        lyrs = []
        for i in range(num_layers):
            frac = i / max(1, num_layers - 1)
            r = min_r + (max_r - min_r) * frac
            direction = -1.0 if (alt_dir and i % 2 == 1) else 1.0
            lyrs.append(
                {
                    "r": r,
                    "angle": base_ang + i * 0.14,
                    "gap_u": (base_u + i * 0.025) % 1.0,
                    "dir": direction,
                    "alive": True,
                }
            )
        return lyrs, s_bx, s_by, s_vx, s_vy

    def _perturb_vel(vx_in: float, vy_in: float) -> tuple[float, float]:
        jitter = rng.uniform(-0.11, 0.11)  # ~ +/- 6 deg organic variation
        c_j = math.cos(jitter)
        s_j = math.sin(jitter)
        return (vx_in * c_j - vy_in * s_j, vx_in * s_j + vy_in * c_j)

    layers, bx, by, vx, vy = _spawn_ball_and_layers()
    shape_rot = 0.0
    spin_sign = 1.0

    grav = 980.0 * gravity_val
    max_vel = 880.0 * ball_speed
    min_vel = 260.0 * ball_speed
    gap_half = math.radians(gap_deg) * 0.5
    gap_frac_total = gap_deg / 360.0

    trail: list[tuple[float, float]] = []
    total_frames = max(15, int(math.ceil(duration * fps)))
    dt_frame = 1.0 / fps
    substeps = 4
    dt = dt_frame / substeps

    cmd = [
        ffmpeg_bin,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "-s",
        f"{width}x{height}",
        "-r",
        str(fps),
        "-i",
        "pipe:0",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-crf",
        "17",
        "-pix_fmt",
        "yuv420p",
        str(out_mp4),
    ]

    popen_kwargs: dict[str, Any] = {
        "stdin": subprocess.PIPE,
        "stderr": subprocess.PIPE,
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = subprocess.SW_HIDE
        popen_kwargs["startupinfo"] = si

    proc = subprocess.Popen(cmd, **popen_kwargs)
    assert proc.stdin is not None

    try:
        for f_idx in range(total_frames):
            for _ in range(substeps):
                if shape == "circle":
                    for lyr in layers:
                        if lyr["alive"]:
                            lyr["angle"] += rot_speed * lyr["dir"] * spin_sign * dt
                else:
                    # Keep all polygon layers aligned (never crossing), rotate whole tunnel + slide gap along perimeter
                    shape_rot += rot_speed * 0.38 * spin_sign * dt
                    for lyr in layers:
                        if lyr["alive"]:
                            lyr["gap_u"] = (lyr["gap_u"] + rot_speed * 0.14 * lyr["dir"] * spin_sign * dt) % 1.0

                vy += grav * dt
                bx += vx * dt
                by += vy * dt

                active_idx = next((idx for idx, lyr in enumerate(layers) if lyr["alive"]), None)
                if active_idx is None:
                    layers, bx, by, vx, vy = _spawn_ball_and_layers()
                    shape_rot = 0.0
                    spin_sign = 1.0
                    trail.clear()
                    continue

                lyr = layers[active_idx]
                r_cur = lyr["r"]
                broke_layer = False

                if shape == "circle":
                    dx = bx - cx
                    dy = by - cy
                    dist = math.hypot(dx, dy)
                    if dist + ball_r >= r_cur:
                        theta = math.atan2(dy, dx)
                        if _angle_diff(theta, lyr["angle"]) <= gap_half:
                            lyr["alive"] = False
                            broke_layer = True
                        elif dist > 1e-4:
                            nx = -dx / dist
                            ny = -dy / dist
                            dot = vx * nx + vy * ny
                            if dot < 0:
                                vx = (vx - 2.0 * dot * nx) * 1.01
                                vy = (vy - 2.0 * dot * ny) * 1.01
                                vx, vy = _perturb_vel(vx, vy)
                            overlap = (dist + ball_r) - r_cur
                            bx += nx * overlap
                            by += ny * overlap
                else:
                    sides = sides_map.get(shape, 4)
                    inradius = r_cur * math.cos(math.pi / sides)
                    dist = math.hypot(bx - cx, by - cy)
                    if dist > inradius + ball_r * 1.25:
                        segs = _polygon_segments_perimeter(
                            cx, cy, r_cur, sides, shape_rot, lyr["gap_u"], gap_frac_total
                        )
                        hit = False
                        for p1, p2 in segs:
                            ex = p2[0] - p1[0]
                            ey = p2[1] - p1[1]
                            seg_len2 = ex * ex + ey * ey
                            if seg_len2 < 1e-4:
                                continue
                            t = max(0.0, min(1.0, ((bx - p1[0]) * ex + (by - p1[1]) * ey) / seg_len2))
                            closest_x = p1[0] + t * ex
                            closest_y = p1[1] + t * ey
                            cdx = bx - closest_x
                            cdy = by - closest_y
                            cdist = math.hypot(cdx, cdy)
                            if cdist < ball_r and cdist > 1e-4:
                                hit = True
                                nx = cdx / cdist
                                ny = cdy / cdist
                                dot = vx * nx + vy * ny
                                if dot < 0:
                                    vx = (vx - 2.0 * dot * nx) * 1.01
                                    vy = (vy - 2.0 * dot * ny) * 1.01
                                    vx, vy = _perturb_vel(vx, vy)
                                bx += nx * (ball_r - cdist)
                                by += ny * (ball_r - cdist)
                        if not hit and dist > r_cur * 0.96:
                            lyr["alive"] = False
                            broke_layer = True
                    else:
                        segs = _polygon_segments_perimeter(
                            cx, cy, r_cur, sides, shape_rot, lyr["gap_u"], gap_frac_total
                        )
                        for p1, p2 in segs:
                            ex = p2[0] - p1[0]
                            ey = p2[1] - p1[1]
                            seg_len2 = ex * ex + ey * ey
                            if seg_len2 < 1e-4:
                                continue
                            t = max(0.0, min(1.0, ((bx - p1[0]) * ex + (by - p1[1]) * ey) / seg_len2))
                            closest_x = p1[0] + t * ex
                            closest_y = p1[1] + t * ey
                            cdx = bx - closest_x
                            cdy = by - closest_y
                            cdist = math.hypot(cdx, cdy)
                            if cdist < ball_r and cdist > 1e-4:
                                nx = cdx / cdist
                                ny = cdy / cdist
                                dot = vx * nx + vy * ny
                                if dot < 0:
                                    vx = (vx - 2.0 * dot * nx) * 1.01
                                    vy = (vy - 2.0 * dot * ny) * 1.01
                                    vx, vy = _perturb_vel(vx, vy)
                                bx += nx * (ball_r - cdist)
                                by += ny * (ball_r - cdist)

                if broke_layer and reverse_on_break:
                    spin_sign *= -1.0

                spd = math.hypot(vx, vy)
                if spd > max_vel:
                    vx = (vx / spd) * max_vel
                    vy = (vy / spd) * max_vel
                elif spd < min_vel and spd > 1e-3:
                    vx = (vx / spd) * min_vel
                    vy = (vy / spd) * min_vel

            if trail_on:
                trail.append((bx, by))
                if len(trail) > 18:
                    trail.pop(0)

            frame = np.zeros((height, width, 3), dtype=np.uint8)

            for i, lyr in enumerate(layers):
                if not lyr["alive"]:
                    continue
                col = _hsv_bgr((i * 22 + f_idx * 1.5), 0.9, 1.0) if rainbow else layer_bgr
                r_i = int(round(lyr["r"]))
                if shape == "circle":
                    ang_deg = math.degrees(lyr["angle"])
                    start_deg = ang_deg + gap_deg * 0.5
                    end_deg = ang_deg + 360.0 - gap_deg * 0.5
                    cv2.ellipse(
                        frame,
                        (int(cx), int(cy)),
                        (r_i, r_i),
                        0.0,
                        start_deg,
                        end_deg,
                        col,
                        line_w,
                        cv2.LINE_AA,
                    )
                else:
                    sides = sides_map.get(shape, 4)
                    segs = _polygon_segments_perimeter(
                        cx, cy, lyr["r"], sides, shape_rot, lyr["gap_u"], gap_frac_total
                    )
                    for p1, p2 in segs:
                        cv2.line(
                            frame,
                            (int(round(p1[0])), int(round(p1[1]))),
                            (int(round(p2[0])), int(round(p2[1]))),
                            col,
                            line_w,
                            cv2.LINE_AA,
                        )

            if trail_on and len(trail) > 1:
                t_len = len(trail)
                for idx, (tx, ty) in enumerate(trail):
                    alpha = (idx + 1) / t_len
                    tr_r = max(2, int(round(ball_r * 0.72 * alpha)))
                    tr_col = (
                        int(ball_bgr[0] * alpha * 0.55),
                        int(ball_bgr[1] * alpha * 0.55),
                        int(ball_bgr[2] * alpha * 0.55),
                    )
                    cv2.circle(frame, (int(round(tx)), int(round(ty))), tr_r, tr_col, -1, cv2.LINE_AA)

            cv2.circle(frame, (int(round(bx)), int(round(by))), ball_r, ball_bgr, -1, cv2.LINE_AA)

            if glow_on:
                small = cv2.resize(frame, (width // 4, height // 4), interpolation=cv2.INTER_LINEAR)
                blur_small = cv2.GaussianBlur(small, (0, 0), sigmaX=5.5)
                bloom = cv2.resize(blur_small, (width, height), interpolation=cv2.INTER_LINEAR)
                frame = cv2.addWeighted(frame, 1.0, bloom, 0.85, 0)

            proc.stdin.write(frame.tobytes())

        proc.stdin.close()
        stderr = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
        rc = proc.wait()
        if rc != 0:
            raise RuntimeError(f"Ошибка генерации анимации шарика:\n{stderr}")
        return out_mp4
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
        raise
